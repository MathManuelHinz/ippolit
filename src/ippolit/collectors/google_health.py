"""
Sync Google Health (Fitbit / Pixel Watch) data into ippolit.

Daily values (scalar entries in the main database, by local day):
  weight                   kg, first measurement of the day (a day starts at 04:00)
  steps                    steps of the day
  resting_heart_rate       bpm
  heart_rate_daily_avg     bpm, average of the day (only shown in charts)
  sleep_hours              hours asleep of the night (non-nap sleep), on the day you woke up
  sleep_hours_actual       the same, the sum of the sleep phases
  sleep_phase_deep/_light/_rem   hours in each phase
  sleep_start              bedtime as hours after the previous midnight (23.5 = 23:30, 24.5 = 00:30)
  sleep_end                wake-up time as hours after midnight (7.25 = 07:15)
Full resolution (timeseries database):
  heart_rate               every reading (about one every 2 s)

Values the sync wrote are updated when Google's data changes (e.g. today's
steps, or a night once it is processed). Values entered or changed by hand are
kept, unless --overwrite is given.

The TRMNL screen starts a sync on every refresh (see ippolit.trmnl.routes).

Needs an OAuth "Desktop app" client of a Google Cloud project with the Google
Health API enabled, saved as <config_dir>/google_client_secret.json
(~/.config/ippolit by default).

  python -m ippolit.collectors.google_health --login   # log in in the browser, then sync
  python -m ippolit.collectors.google_health [--since YYYY-MM-DD] [--overwrite] [--dry-run]
"""

import argparse
import json
import logging
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import requests
from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from ..config import settings
from ..database import db_manager, timeseries_db_manager
from ..models import DataKind
from ..services import EntryService, ScalarEntryService, TimeseriesService
from ..services.timeseries_service import Point, to_utc

log = logging.getLogger("ippolit.google_health")

HEALTH_BASE_URL = "https://health.googleapis.com/v4/users/me/dataTypes"
SCOPES = [
    "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly",
    "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
]
LIST_PAGE_SIZE = 10000
ROLLUP_MAX_DAYS = {"heart-rate": 14}  # API limit of a daily roll-up range, 90 days for other types
OWNERSHIP_KEEP_DAYS = 60
WEIGHT_DAY_START = timedelta(hours=4)  # weighing before 04:00 counts for the previous day

HEART_RATE_SERIES = {
    "name": "heart_rate",
    "description": "Heart rate (Google Health)",
    "unit": "bpm",
    "device_serial": "google_health",
    "field": "heart-rate",
    "cloud_field": "beatsPerMinute",
}

# Daily data types: name -> (description, unit), used to create those that don't exist yet
DAILY_TYPES = {
    "weight": ("Body weight", "kg"),
    "steps": ("Steps", "steps"),
    "resting_heart_rate": ("Resting heart rate", "bpm"),
    "heart_rate_daily_avg": ("Daily average: heart rate", "bpm"),
    "sleep_hours": ("Hours of sleep", "hours"),
    "sleep_hours_actual": ("Hours asleep", "hours"),
    "sleep_phase_deep": ("Deep sleep", "hours"),
    "sleep_phase_light": ("Light sleep", "hours"),
    "sleep_phase_rem": ("REM sleep", "hours"),
    "sleep_start": ("Bedtime, hours after the previous midnight (24.5 = 00:30)", "h"),
    "sleep_end": ("Wake-up time, hours after midnight", "h"),
}
SLEEP_STAGES = {"DEEP": "sleep_phase_deep", "LIGHT": "sleep_phase_light", "REM": "sleep_phase_rem"}

# data type name -> day -> value
Daily = Dict[str, Dict[date, float]]


class LoginRequired(Exception):
    """There is no valid Google login; run with --login."""


LOGIN_NEEDED = "Google login needed"


@dataclass
class SyncStatus:
    """Outcome of the last sync, shown on the TRMNL screen."""

    last_success: Optional[datetime] = None
    problem: Optional[str] = None  # problem of the latest sync, as it is
    problem_since: Optional[datetime] = None  # first sync with a problem since the last fully successful one

    def notice(self, now: Optional[datetime] = None) -> Optional[str]:
        """The problem to show on the screen, or None.

        Google sometimes fails a single request (e.g. a 503), and the next sync
        works again, so a connection problem is shown only once there has been
        no fully successful sync for notice_delay_minutes. A needed login is
        shown at once, since only the user can fix it.
        """
        if self.problem is None or self.problem == LOGIN_NEEDED:
            return self.problem
        since = self.last_success or self.problem_since
        if since is None:
            return self.problem
        now = now or datetime.now(timezone.utc)
        if now - since >= timedelta(minutes=settings.google.notice_delay_minutes):
            return self.problem
        return None

    def record(self, problems: List[str], now: Optional[datetime] = None) -> None:
        """Keep the outcome of a sync: its first problem, or the time of a sync without any."""
        now = now or datetime.now(timezone.utc)
        self.problem = problems[0] if problems else None
        if problems:
            if self.problem_since is None:
                self.problem_since = now
        else:
            self.last_success = now
            self.problem_since = None


@dataclass
class SyncResult:
    values: Daily = field(default_factory=dict)
    written: int = 0
    kept: int = 0
    removed: int = 0
    heart_rate_points: int = 0
    problems: List[str] = field(default_factory=list)


status = SyncStatus()
_sync_running = threading.Lock()


def _config_file(name: str) -> Path:
    return settings.google.config_dir / name


# Login

def load_session(interactive: bool = False, force_login: bool = False) -> AuthorizedSession:
    """Session with the stored Google login, refreshed if needed.

    Only an interactive call opens the browser, when the login is missing,
    expired or lacks one of SCOPES; otherwise LoginRequired is raised.
    """
    token_file = _config_file("google_health_token.json")
    creds = None
    if token_file.exists() and not force_login:
        creds = Credentials.from_authorized_user_file(str(token_file))
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:
                # Refresh tokens of apps in "Testing" mode expire after 7 days
                creds = None
    missing_scopes = creds is not None and not creds.has_scopes(SCOPES)
    if creds is None or not creds.valid or (interactive and missing_scopes):
        if not interactive:
            raise LoginRequired("No valid Google login")
        client_file = _config_file("google_client_secret.json")
        if not client_file.exists():
            raise SystemExit(f"Missing OAuth client file: {client_file}")
        flow = InstalledAppFlow.from_client_secrets_file(str(client_file), SCOPES)
        creds = flow.run_local_server(port=0, prompt="consent")
    token_file.write_text(creds.to_json())
    token_file.chmod(0o600)
    return AuthorizedSession(creds)


# API access

def _civil(day: date) -> Dict[str, Any]:
    return {"date": {"year": day.year, "month": day.month, "day": day.day}}


def _date(civil_date: Dict[str, int]) -> date:
    return date(civil_date["year"], civil_date["month"], civil_date["day"])


def _local_datetime(timestamp: str, utc_offset: str) -> datetime:
    """RFC-3339 timestamp plus a '7200s' style UTC offset -> naive local wall time."""
    utc = datetime.fromisoformat(timestamp).astimezone(timezone.utc).replace(tzinfo=None)
    return utc + timedelta(seconds=float(utc_offset.rstrip("s")))


def _utc_string(dt: datetime) -> str:
    return to_utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


class GoogleHealth:
    """Minimal client for the Google Health API."""

    def __init__(self, session: AuthorizedSession):
        self.session = session

    @staticmethod
    def _body(resp: requests.Response, data_type: str) -> Dict[str, Any]:
        if not resp.ok:
            raise requests.HTTPError(
                f"Google Health API error {resp.status_code} for '{data_type}': {resp.text[:300]}",
                response=resp
            )
        return resp.json()

    def list(self, data_type: str, filter_expr: Optional[str] = None) -> Iterator[Dict[str, Any]]:
        """All data points matching the filter, newest first."""
        params = {"pageSize": LIST_PAGE_SIZE}
        if filter_expr:
            params["filter"] = filter_expr
        while True:
            resp = self.session.get(f"{HEALTH_BASE_URL}/{data_type}/dataPoints", params=params, timeout=60)
            body = self._body(resp, data_type)
            yield from body.get("dataPoints", [])
            if not body.get("nextPageToken"):
                return
            params["pageToken"] = body["nextPageToken"]

    def daily_rollup(self, data_type: str, first: date, last: date) -> Iterator[Tuple[date, Dict[str, Any]]]:
        """(day, aggregate) for the local days first..last that have data."""
        max_days = ROLLUP_MAX_DAYS.get(data_type, 90)
        while first <= last:
            window_last = min(last, first + timedelta(days=max_days - 1))
            request = {
                "range": {"start": _civil(first), "end": _civil(window_last + timedelta(days=1))},
                "windowSizeDays": 1,
                "pageSize": max_days,
            }
            resp = self.session.post(
                f"{HEALTH_BASE_URL}/{data_type}/dataPoints:dailyRollUp", json=request, timeout=60
            )
            for point in self._body(resp, data_type).get("rollupDataPoints", []):
                yield _date(point["civilStartTime"]["date"]), point
            first = window_last + timedelta(days=1)


# Daily values

def fetch_weight(api: GoogleHealth, first: date) -> Daily:
    earliest: Dict[date, Tuple[datetime, float]] = {}
    for point in api.list("weight", f'weight.sample_time.civil_time >= "{first.isoformat()}"'):
        weight = point.get("weight")
        if not weight:
            continue
        sample_time = weight["sampleTime"]
        local = _local_datetime(sample_time["physicalTime"], sample_time.get("utcOffset", "0s"))
        kg = float(weight["weightGrams"]) / 1000
        day = (local - WEIGHT_DAY_START).date()
        # Before 04:00 on `first` belongs to a day whose earlier measurements weren't fetched
        if day >= first and (day not in earliest or local < earliest[day][0]):
            earliest[day] = (local, kg)
    return {"weight": {day: round(kg, 2) for day, (_, kg) in earliest.items()}}


def _minutes_asleep(sleep: Dict[str, Any], start: datetime, end: datetime) -> float:
    summary = sleep.get("summary", {})
    if "minutesAsleep" in summary:
        return float(summary["minutesAsleep"])
    # No summary (e.g. manually logged sleep): time in bed
    return (end - start).total_seconds() / 60


def fetch_sleep(api: GoogleHealth, first: date) -> Daily:
    """Sleep values of the nights ending on or after `first`, by wake-up day."""
    nights: Dict[date, List[Tuple[datetime, datetime, Dict[str, Any]]]] = defaultdict(list)
    for point in api.list("sleep", f'sleep.interval.civil_end_time >= "{first.isoformat()}"'):
        sleep = point.get("sleep")
        if not sleep or sleep.get("metadata", {}).get("nap"):
            continue
        interval = sleep["interval"]
        start = _local_datetime(interval["startTime"], interval.get("startUtcOffset", "0s"))
        end = _local_datetime(interval["endTime"], interval.get("endUtcOffset", "0s"))
        nights[end.date()].append((start, end, sleep))

    values: Daily = defaultdict(dict)
    for day, sessions in nights.items():
        hours_asleep = round(sum(_minutes_asleep(s, a, b) for a, b, s in sessions) / 60, 2)
        values["sleep_hours"][day] = values["sleep_hours_actual"][day] = hours_asleep

        midnight = datetime.combine(day, time())
        values["sleep_start"][day] = round(24 + (min(a for a, _, _ in sessions) - midnight).total_seconds() / 3600, 2)
        values["sleep_end"][day] = round((max(b for _, b, _ in sessions) - midnight).total_seconds() / 3600, 2)

        stage_minutes: Dict[str, float] = defaultdict(float)
        for _, _, sleep in sessions:
            for stage in sleep.get("summary", {}).get("stagesSummary", []):
                if stage.get("type") in SLEEP_STAGES:
                    stage_minutes[SLEEP_STAGES[stage["type"]]] += float(stage.get("minutes", 0))
        for name, minutes in stage_minutes.items():
            values[name][day] = round(minutes / 60, 2)
    return values


def fetch_steps(api: GoogleHealth, first: date, last: date) -> Daily:
    return {"steps": {
        day: float(point["steps"]["countSum"])
        for day, point in api.daily_rollup("steps", first, last) if "countSum" in point.get("steps", {})
    }}


def fetch_heart_rate_average(api: GoogleHealth, first: date, last: date) -> Daily:
    return {"heart_rate_daily_avg": {
        day: round(float(point["heartRate"]["beatsPerMinuteAvg"]), 1)
        for day, point in api.daily_rollup("heart-rate", first, last)
        if "beatsPerMinuteAvg" in point.get("heartRate", {})
    }}


def fetch_resting_heart_rate(api: GoogleHealth, first: date) -> Daily:
    values = {}
    for point in api.list("daily-resting-heart-rate", f'daily_resting_heart_rate.date >= "{first.isoformat()}"'):
        resting = point.get("dailyRestingHeartRate", {})
        if "beatsPerMinute" in resting:
            values[_date(resting["date"])] = float(resting["beatsPerMinute"])
    return {"resting_heart_rate": values}


class Ownership:
    """Daily values the sync wrote, so they can be told apart from values entered by hand."""

    def __init__(self) -> None:
        self.file = _config_file("google_health_sync.json")
        self.values: Dict[str, float] = json.loads(self.file.read_text()) if self.file.exists() else {}

    def owns(self, name: str, day: date, value: float) -> bool:
        written = self.values.get(f"{name}|{day.isoformat()}")
        return written is not None and abs(written - value) < 1e-6

    def set(self, name: str, day: date, value: float) -> None:
        self.values[f"{name}|{day.isoformat()}"] = value

    def drop(self, name: str, day: date) -> None:
        self.values.pop(f"{name}|{day.isoformat()}", None)

    def days(self, name: str, first: date, last: date) -> List[date]:
        """Days between first and last with a value of `name` written by the sync."""
        days = [date.fromisoformat(key.split("|")[1]) for key in self.values if key.split("|")[0] == name]
        return [day for day in days if first <= day <= last]

    def save(self) -> None:
        oldest = (datetime.now().date() - timedelta(days=OWNERSHIP_KEEP_DAYS)).isoformat()
        self.values = {k: v for k, v in self.values.items() if k.split("|")[1] >= oldest}
        self.file.write_text(json.dumps(self.values, indent=0, sort_keys=True))


def write_daily(values: Daily, first: date, last: date, overwrite: bool = False) -> Tuple[int, int, int]:
    """Write the daily values fetched for the days first..last.

    A value the sync wrote earlier for a day that no longer has one in Google
    (e.g. a weighing that now counts for the previous day) is removed.
    Returns (written, kept because entered by hand, removed).
    """
    ownership = Ownership()
    written = kept = removed = 0
    with db_manager.session_factory() as db:
        entries = EntryService(db)
        scalars = ScalarEntryService(db)
        for name, by_day in values.items():
            stale = [day for day in ownership.days(name, first, last) if day not in by_day]
            if not by_day and not stale:
                continue
            description, unit = DAILY_TYPES[name]
            data_type = entries.get_data_type_by_name(name) or entries.create_data_type(
                name=name, data_kind=DataKind.SCALAR, description=description, unit=unit
            )
            existing = {
                e.date: e.value
                for e in scalars.get_entries_range(data_type.id, first, last)
                if e.value is not None
            }
            for day in stale:
                current = existing.get(day)
                if current is not None and ownership.owns(name, day, current):
                    scalars.delete_entry(data_type.id, day)
                    removed += 1
                ownership.drop(name, day)
            for day, value in sorted(by_day.items()):
                current = existing.get(day)
                if current is not None and not overwrite and not ownership.owns(name, day, current):
                    kept += 1
                    continue
                if current != value:
                    scalars.create_or_update_entry(data_type.id, day, value)
                    written += 1
                ownership.set(name, day, value)
    ownership.save()
    return written, kept, removed


# Heart rate at full resolution

def sync_heart_rate(api: GoogleHealth, since: Optional[datetime] = None) -> int:
    """Store heart rate readings from `since`, by default from the newest stored one on."""
    with timeseries_db_manager.session_factory() as db:
        service = TimeseriesService(db)
        series_id = service.ensure_series([HEART_RATE_SERIES])[0].id
        last = service.get_last_timestamp(series_id)
    now = datetime.now(timezone.utc)
    start = since or last or now - timedelta(days=settings.google.heart_rate_initial_days)

    # One day at a time, oldest first and each written in one piece, so an
    # interrupted sync continues from the newest stored reading without holes
    written = 0
    while start < now:
        end = min(now, start + timedelta(days=1))
        filter_expr = (f'heart_rate.sample_time.physical_time >= "{_utc_string(start)}" AND '
                       f'heart_rate.sample_time.physical_time < "{_utc_string(end)}"')
        points: List[Point] = []
        for point in api.list("heart-rate", filter_expr):
            heart_rate = point.get("heartRate", {})
            try:
                points.append((to_utc(datetime.fromisoformat(heart_rate["sampleTime"]["physicalTime"])),
                               float(heart_rate["beatsPerMinute"])))
            except (KeyError, TypeError, ValueError):
                continue
        if points:
            with timeseries_db_manager.session_factory() as db:
                written += TimeseriesService(db).add_points(series_id, points)
        start = end
    return written


# Sync

def _problem(error: Exception) -> str:
    response = getattr(error, "response", None)
    if response is not None and response.status_code in (401, 403):
        return LOGIN_NEEDED  # e.g. a permission not granted yet
    return "Google not reachable"


def sync(since: Optional[date] = None, overwrite: bool = False, interactive: bool = False,
         dry_run: bool = False) -> SyncResult:
    """Fetch daily values from `since` (default: the last sync_days days) and new heart rate readings."""
    timeseries_db_manager.create_tables()
    api = GoogleHealth(load_session(interactive))
    today = datetime.now().date()
    first = since or today - timedelta(days=settings.google.sync_days - 1)
    result = SyncResult()

    sleep_types = [name for name in DAILY_TYPES if name.startswith("sleep_")]
    fetchers = [
        ("weight", ["weight"], lambda: fetch_weight(api, first)),
        ("sleep", sleep_types, lambda: fetch_sleep(api, first)),
        ("steps", ["steps"], lambda: fetch_steps(api, first, today)),
        ("resting heart rate", ["resting_heart_rate"], lambda: fetch_resting_heart_rate(api, first)),
        ("heart rate average", ["heart_rate_daily_avg"], lambda: fetch_heart_rate_average(api, first, today)),
    ]
    for label, names, fetch in fetchers:
        try:
            fetched = fetch()
        except requests.RequestException as e:
            log.warning("Fetching %s failed: %s", label, e)
            result.problems.append(_problem(e))
            continue
        # Also the types without values: their days had none in Google
        for name in names:
            result.values[name] = dict(fetched.get(name, {}))
    if dry_run:
        return result

    result.written, result.kept, result.removed = write_daily(result.values, first, today, overwrite)
    try:
        result.heart_rate_points = sync_heart_rate(
            api, datetime.combine(since, time()).astimezone() if since else None
        )
    except requests.RequestException as e:
        log.warning("Fetching heart rate failed: %s", e)
        result.problems.append(_problem(e))
    log.info("Google Health: %d daily values written, %d kept (entered by hand), %d removed, %d heart rate readings",
             result.written, result.kept, result.removed, result.heart_rate_points)
    return result


def run_sync(**kwargs: Any) -> Optional[SyncResult]:
    """sync() that records its outcome in `status` instead of raising."""
    result = None
    try:
        result = sync(**kwargs)
        problems = result.problems
    except (LoginRequired, RefreshError) as e:
        log.warning("%s, run: python -m ippolit.collectors.google_health --login", e)
        problems = [LOGIN_NEEDED]
    except (requests.RequestException, TransportError) as e:
        log.warning("Google Health sync failed: %s", e)
        problems = ["Google not reachable"]
    except Exception:
        log.exception("Google Health sync failed")
        problems = ["Google sync failed"]
    status.record(problems)
    return result


def start_sync() -> Optional[threading.Thread]:
    """Run a sync in the background, unless one is still running (e.g. the first heart rate download)."""
    if not _sync_running.acquire(blocking=False):
        return None

    def run() -> None:
        try:
            run_sync()
        finally:
            _sync_running.release()

    thread = threading.Thread(target=run, name="google-health-sync", daemon=True)
    thread.start()
    return thread


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync Google Health data into ippolit.")
    parser.add_argument("--login", action="store_true",
                        help="log in to Google in the browser first (also grants new permissions)")
    parser.add_argument("--since", type=date.fromisoformat,
                        help="fetch data from this date on (YYYY-MM-DD), including heart rate")
    parser.add_argument("--overwrite", action="store_true",
                        help="also replace daily values that were entered by hand")
    parser.add_argument("--dry-run", action="store_true",
                        help="fetch and print the daily values without writing anything")
    args = parser.parse_args()
    logging.basicConfig(level=settings.app.log_level, format="%(asctime)s %(levelname)s [google_health] %(message)s")

    if args.login:
        load_session(interactive=True, force_login=True)
        print("Logged in.")

    result = sync(since=args.since, overwrite=args.overwrite, interactive=True, dry_run=args.dry_run)
    for name in DAILY_TYPES:
        days = sorted(result.values.get(name, {}))
        span = f"{days[0]} .. {days[-1]}" if days else "-"
        print(f"  {name:<22} {len(days):>5} days  ({span})")
    if args.dry_run:
        for name, values in result.values.items():
            print(f"\nLast 7 days of {name}:")
            for day in sorted(values)[-7:]:
                print(f"  {day}  {values[day]}")
        return
    print(f"\n{result.written} daily values written, {result.kept} kept (entered by hand), {result.removed} removed, "
          f"{result.heart_rate_points} heart rate readings stored")
    for problem in dict.fromkeys(result.problems):
        print(f"Problem: {problem}")


if __name__ == "__main__":
    main()
