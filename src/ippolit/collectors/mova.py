"""
MOVA robot vacuum through the MOVAhome cloud (the robot has no local protocol).

The cloud only tells what the robot does right now. So while the API runs, a thread asks
it every POLL seconds and records every cleaning run in the vacuum database
(settings.mova.url), together with each change of state, task and error. From the runs it
writes daily values to the main database: vacuum_runs, vacuum_minutes and vacuum_area.

Only reading: this module can log in, list the robots and read properties. It contains no
way to start, pause or send the robot anywhere.

The protocol constants come from the community projects Gladys-Mova and
Tasshack/dreame-vacuum and were checked against the live EU cloud with a
mova.vacuum.r9540h (Z60 Ultra Roller). The cloud can change at any time and break this.

Setup (once):
    python -m ippolit.collectors.mova setup
  asks for the user name and password of the MOVAhome account (the password is hashed the
  way the app does it and never stored in clear), or with --from FILE takes the stored login
  of another tool, and writes settings.mova.config_file (mode 0600).
Print what the robot reports:        python -m ippolit.collectors.mova
Follow it in the foreground instead: python -m ippolit.collectors.mova watch
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import logging
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone
from datetime import time as dtime
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..database import vacuum_db_manager
from ..models import DataKind, VacuumRun, VacuumState, VacuumWatch
from .daily import write_daily_values

log = logging.getLogger("ippolit.mova")

# The MOVAhome cloud, as the iOS app talks to it
HOST_SUFFIX = ".iot.mova-tech.com"
PORT = 13267
TOKEN_PATH = "/dreame-auth/oauth/token"
DEVICE_LIST_PATH = "/dreame-user-iot/iotuserbind/device/listV2"
COMMAND_PREFIX, COMMAND_SUFFIX = "/dreame-iot-com", "/device/sendCommand"
USER_AGENT = "Mova_Smarthome/1.2.4 (iPhone; iOS 18.4.1; Scale/3.00)"
CLIENT_AUTHORIZATION = "Basic ZHJlYW1lX2FwcHYxOkFQXmR2QHpAU1FZVnhOODg="   # the app's OAuth client
PASSWORD_SALT = "RAylYC%fmSKp7%Tq"
DEFAULT_TENANT_ID = "000002"
CN_RLC_HEADER = "1c80b3787b2266776bcdc481f37d8fa42ba10a30af81a6df-1"
TIMEOUT = 15
TOKEN_MARGIN = 120

# Properties as (siid, piid)
PROPS = {
    "state": (2, 1), "error": (2, 2), "battery": (3, 1), "charging": (3, 2),
    "status": (4, 1), "cleaning_time": (4, 2), "cleaned_area": (4, 3), "task_status": (4, 7),
    "suction": (4, 4), "water": (4, 5),
    # lifetime counters
    "total_cleaning_time": (12, 2), "cleaning_count": (12, 3), "total_cleaned_area": (12, 4),
    # consumables, percent left
    "main_brush_left": (9, 2), "side_brush_left": (10, 2), "filter_left": (11, 1),
}
STATE = {1: "cleaning", 2: "idle", 3: "paused", 4: "error", 5: "going back to the dock",
         6: "charging", 7: "mopping", 8: "drying", 9: "washing the mop", 13: "fully charged"}
CLEANING_STATES = {1, 7}

# How often the cloud is asked, and how long to wait after it failed (doubling up to the maximum)
POLL = 60
RETRY_MIN, RETRY_MAX = 60, 600
DEVICES_EVERY = 3600

# Like a weighing, something before 04:00 counts for the previous day
DAY_START = timedelta(hours=4)
# A run counts with at least this much cleaning time or area (not a start by mistake)
MIN_MINUTES, MIN_AREA = 2, 1
# Without an update for this long, a run is closed at its last report
STALE = timedelta(minutes=15)
# A gap between two answers longer than this does not count as watched time
WATCH_GAP = timedelta(minutes=5)
WATCH_FULL_DAY = timedelta(hours=12)
WATCH_MINIMUM = timedelta(minutes=30)
NOT_SEEN = "not seen"

DAILY_TYPES = {
    "vacuum_runs": (DataKind.SCALAR, "Cleaning runs of the robot vacuum", "runs"),
    "vacuum_minutes": (DataKind.SCALAR, "Time the robot vacuum cleaned", "min"),
    "vacuum_area": (DataKind.SCALAR, "Area the robot vacuum cleaned", "m2"),
}

# Latest answer (device id -> {"received_at", "props", "device"}), for the API
current: Dict[str, Dict[str, Any]] = {}
link_state: Dict[str, Any] = {"configured": False, "connected": False, "problem": None}
_process_lock = threading.RLock()


class CloudError(Exception):
    """The cloud refused or could not be reached, or the robot did not answer."""


# The stored login

def load_config() -> Optional[Dict[str, Any]]:
    try:
        conf = json.loads(Path(settings.mova.config_file).read_text())
    except (OSError, ValueError):
        return None
    return conf if conf.get("username") and conf.get("password_hash") else None


def save_config(conf: Dict[str, Any]) -> Path:
    path = Path(settings.mova.config_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(conf, f, indent=1)
    os.replace(tmp, path)
    return path


def hash_password(password: str) -> str:
    """What the app sends instead of the password: md5(password + salt)."""
    return hashlib.md5((password + PASSWORD_SALT).encode("utf-8")).hexdigest()


# The cloud (reading only)

class Cloud:
    def __init__(self, conf: Dict[str, Any]):
        self.conf = conf
        self.region = conf.get("region") or "eu"
        self.base = os.environ.get("IPPOLIT_MOVA_BASE_URL") or f"https://{self.region}{HOST_SUFFIX}:{PORT}"
        self._id = int(time.time()) % 100 + 1

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Accept": "*/*", "Accept-Language": "en-US;q=0.8", "User-Agent": USER_AGENT,
            "Authorization": CLIENT_AUTHORIZATION,
            "Tenant-Id": self.conf.get("tenant_id") or DEFAULT_TENANT_ID,
        }
        if self.region == "cn":
            headers["Dreame-Rlc"] = CN_RLC_HEADER
        return headers

    def _request(self, path: str, headers: Dict[str, str], **body: Any) -> Dict[str, Any]:
        try:
            response = requests.post(self.base + path, headers=headers, timeout=TIMEOUT, **body)
        except requests.RequestException as error:
            raise CloudError(f"the MOVA cloud could not be reached: {type(error).__name__}")
        try:
            answer = response.json() if response.content else {}
        except ValueError:
            answer = {"message": response.text[:200]}
        if response.status_code >= 400:
            text = answer.get("error_description") or answer.get("message") or answer.get("error") or ""
            raise CloudError(f"{response.status_code}: {text}")
        return answer if isinstance(answer, dict) else {}

    def _token_request(self, grant: Dict[str, str]) -> None:
        answer = self._request(TOKEN_PATH, self._headers(), data={"platform": "IOS", "scope": "all", **grant})
        if not answer.get("access_token"):
            raise CloudError("the cloud sent no access token; the login was refused")
        lifetime = int(answer.get("expires_in") or 3600)
        self.conf.update({
            "access_token": answer["access_token"],
            "refresh_token": answer.get("refresh_token") or self.conf.get("refresh_token"),
            "tenant_id": answer.get("tenant_id") or self.conf.get("tenant_id") or DEFAULT_TENANT_ID,
            "expires_at": int(time.time()) + max(lifetime - TOKEN_MARGIN, lifetime // 2),
        })
        save_config(self.conf)

    def login(self) -> None:
        self._token_request({"grant_type": "password", "username": self.conf["username"],
                             "password": self.conf["password_hash"], "type": "account"})

    def refresh(self) -> None:
        token = self.conf.get("refresh_token")
        if not token:
            return self.login()
        try:
            self._token_request({"grant_type": "refresh_token", "refresh_token": token})
        except CloudError as error:
            if "token" not in str(error).lower():
                raise
            self.conf.pop("refresh_token", None)
            self.login()

    def post(self, path: str, body: Optional[Dict[str, Any]] = None, retry: bool = True) -> Dict[str, Any]:
        if not self.conf.get("access_token") or time.time() >= self.conf.get("expires_at", 0):
            self.refresh()
        headers = {**self._headers(), "Content-Type": "application/json", "Dreame-Auth": self.conf["access_token"]}
        data = json.dumps(body, separators=(",", ":")) if body is not None else ""
        try:
            return self._request(path, headers, data=data)
        except CloudError as error:
            if retry and ("401" in str(error) or "token" in str(error).lower()):
                self.refresh()
                return self.post(path, body, retry=False)
            raise

    def devices(self) -> List[Dict[str, Any]]:
        answer = self.post(DEVICE_LIST_PATH)
        records = ((answer.get("data") or {}).get("page") or {}).get("records") or []
        return [r for r in records if ".vacuum." in (r.get("model") or "")]

    def get_properties(self, device: Dict[str, Any], names: Optional[List[str]] = None) -> Dict[str, Any]:
        """The named properties; one the robot does not have is left out."""
        names = names or list(PROPS)
        node = str(device.get("bindDomain") or "").split(":")[0].split(".")[0]
        path = f"{COMMAND_PREFIX}{'-' + node if node else ''}{COMMAND_SUFFIX}"
        did = str(device["did"])
        out: Dict[str, Any] = {}
        for chunk in (names[i:i + 15] for i in range(0, len(names), 15)):
            self._id += 1
            params = [{"did": str(i), "siid": PROPS[n][0], "piid": PROPS[n][1]} for i, n in enumerate(chunk)]
            answer = self.post(path, {"did": did, "id": self._id,
                                      "data": {"did": did, "id": self._id, "method": "get_properties",
                                               "params": params}})
            data = answer.get("data") or {}
            if "result" not in data:
                raise CloudError("the robot did not answer (asleep or offline)")
            for item in data["result"] or []:
                if item.get("code") == 0 and "value" in item:
                    out[chunk[int(item["did"])]] = item["value"]
        return out


def device_name(device: Dict[str, Any]) -> str:
    info = device.get("deviceInfo") or {}
    return device.get("customName") or info.get("displayName") or device.get("model") or "robot"


# Reading the answer

def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _day(utc: datetime) -> date:
    """Local day of a naive UTC time, starting at 04:00."""
    return (utc.replace(tzinfo=timezone.utc).astimezone() - DAY_START).date()


def _whole(value: Any) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def state_text(props: Dict[str, Any]) -> Optional[str]:
    state = _whole(props.get("state"))
    return None if state is None else STATE.get(state, f"state {state}")


def is_cleaning(props: Dict[str, Any]) -> bool:
    """Whether a cleaning task is on: the robot cleans, or it has an unfinished task (it is
    then paused, washing the mop in between, or charging to go on)."""
    return _whole(props.get("state")) in CLEANING_STATES or bool(_whole(props.get("task_status")))


# Recording runs

def _store_state(db: Session, device_id: str, props: Dict[str, Any], now: datetime) -> None:
    values = dict(state=_whole(props.get("state")), state_text=state_text(props),
                  task=_whole(props.get("task_status")), error=_whole(props.get("error")) or None)
    last = (db.query(VacuumState).filter(VacuumState.device_id == device_id)
            .order_by(VacuumState.at.desc(), VacuumState.id.desc()).first())
    if last is None or any(getattr(last, k) != v for k, v in values.items()):
        db.add(VacuumState(device_id=device_id, at=now, raw=json.dumps(props), **values))


def _open_run(db: Session, device_id: str) -> Optional[VacuumRun]:
    return (db.query(VacuumRun).filter(VacuumRun.device_id == device_id, VacuumRun.ended_at.is_(None))
            .order_by(VacuumRun.started_at.desc()).first())


def _update_run(run: VacuumRun, props: Dict[str, Any], now: datetime) -> None:
    run.last_seen_at = now
    # The robot counts up during the run and shows 0 again some time after it
    for column, key in (("cleaning_minutes", "cleaning_time"), ("area_m2", "cleaned_area")):
        value = _whole(props.get(key))
        if value is not None and value > (getattr(run, column) or 0):
            setattr(run, column, float(value))
    run.task = _whole(props.get("task_status")) or run.task
    run.suction = _whole(props.get("suction")) if props.get("suction") is not None else run.suction
    run.water = _whole(props.get("water")) if props.get("water") is not None else run.water
    run.error = _whole(props.get("error")) or run.error
    battery = _whole(props.get("battery"))
    if battery is not None:
        run.battery_end = battery
    for column, key in (("count_end", "cleaning_count"), ("total_minutes_end", "total_cleaning_time"),
                        ("total_area_end", "total_cleaned_area")):
        value = _whole(props.get(key))
        if value is not None:
            setattr(run, column, value)


def _same_task(run: VacuumRun, props: Dict[str, Any]) -> bool:
    """After a while without an answer: whether the robot is still on the run that is open.
    It is if it cleans, its count of cleanings did not move and its minutes went on from
    where they were (a new task starts them at 0 again)."""
    if not is_cleaning(props):
        return False
    count, minutes = _whole(props.get("cleaning_count")), _whole(props.get("cleaning_time"))
    return count == run.count_end and minutes is not None and minutes >= (run.cleaning_minutes or 0)


def _track_run(db: Session, device_id: str, props: Dict[str, Any], now: datetime) -> bool:
    """Start, update or end the run of the robot; True if the daily values may change."""
    if _whole(props.get("state")) is None:
        return False  # nothing known; an open run stays open
    run = _open_run(db, device_id)
    changed = False
    if run is not None and now - run.last_seen_at > STALE and not _same_task(run, props):
        # ippolit looked away and the robot is on something else by now
        run.ended_at, run.end_state = run.last_seen_at, NOT_SEEN
        run, changed = None, True
    if is_cleaning(props):
        if run is None:
            # the robot's own minutes of the task tell when it began, if it is already on
            minutes = _whole(props.get("cleaning_time")) or 0
            run = VacuumRun(device_id=device_id, last_seen_at=now,
                            started_at=(now - timedelta(minutes=minutes)).replace(microsecond=0),
                            battery_start=_whole(props.get("battery")),
                            count_start=_whole(props.get("cleaning_count")),
                            total_minutes_start=_whole(props.get("total_cleaning_time")),
                            total_area_start=_whole(props.get("total_cleaned_area")))
            db.add(run)
            log.info("Vacuum: cleaning started")
        before = (run.cleaning_minutes, run.area_m2)
        _update_run(run, props, now)
        return changed or run.id is None or before != (run.cleaning_minutes, run.area_m2)
    if run is None:
        return changed
    _update_run(run, props, now)
    run.ended_at, run.end_state = now, state_text(props)
    log.info("Vacuum: cleaning ended (%s min, %s m2)", run.cleaning_minutes, run.area_m2)
    return True


def process(device_id: str, props: Dict[str, Any], now: Optional[datetime] = None,
            device: Optional[Dict[str, Any]] = None) -> bool:
    """Record an answer of the robot; True if the daily values may have changed."""
    now = now or _now()
    with _process_lock, vacuum_db_manager.session_factory() as db:
        _store_state(db, device_id, props, now)
        changed = _track_run(db, device_id, props, now)
        db.commit()
    current[device_id] = {"received_at": now, "props": props, "device": device or {}}
    return changed


# Days the collector watched

def _local_day_start(day: date) -> datetime:
    local = datetime.combine(day, dtime()).astimezone() + DAY_START
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def watched_enough(day: date, seconds: int, now: datetime) -> bool:
    """Whether the collector heard enough from the robot on `day` to say "it did not clean"
    instead of nothing: 12 h for a whole day, half of the time passed for a day still running."""
    passed = min(timedelta(days=1), max(timedelta(), now - _local_day_start(day)))
    need = max(WATCH_MINIMUM, min(WATCH_FULL_DAY, passed / 2))
    return timedelta(seconds=seconds) >= need


_watch_mark: Optional[datetime] = None
_watch_carry = 0.0


def mark_watched(now: Optional[datetime] = None) -> None:
    """Note that the robot answered right now (writes at most once a minute)."""
    global _watch_mark, _watch_carry
    now = now or _now()
    with _process_lock:
        previous, _watch_mark = _watch_mark, now
        if previous is None or not (timedelta() <= now - previous <= WATCH_GAP):
            return
        _watch_carry += (now - previous).total_seconds()
        if _watch_carry < 60:
            return
        seconds, _watch_carry = int(_watch_carry), _watch_carry - int(_watch_carry)
        day = _day(now)
        with vacuum_db_manager.session_factory() as db:
            row = db.get(VacuumWatch, day)
            if row is None:
                db.add(VacuumWatch(day=day, seconds=seconds))
            else:
                row.seconds = (row.seconds or 0) + seconds
            db.commit()


def forget_watch_mark() -> None:
    global _watch_mark, _watch_carry
    _watch_mark, _watch_carry = None, 0.0


# Daily values in the main database

def counts(run: VacuumRun) -> bool:
    """Whether a run is more than a start by mistake."""
    return (run.cleaning_minutes or 0) >= MIN_MINUTES or (run.area_m2 or 0) >= MIN_AREA


def daily_values(now: Optional[datetime] = None) -> Dict[str, Dict[date, Any]]:
    """Runs, cleaning minutes and area per day (the day a run started), from the first day
    ippolit watched the robot on. Only days it really watched are filled with 0."""
    now = now or _now()
    values: Dict[str, Dict[date, Any]] = {name: {} for name in DAILY_TYPES}
    with vacuum_db_manager.session_factory() as db:
        first = db.query(func.min(VacuumState.at)).scalar()
        runs = db.query(VacuumRun).all()
        watched = {row.day: (row.seconds or 0) for row in db.query(VacuumWatch).all()}
    if first is None and not runs:
        return values
    starts = ([_day(first)] if first is not None else []) + [_day(run.started_at) for run in runs]
    day, today = min(starts), _day(now)
    while day <= today:
        if watched_enough(day, watched.get(day, 0), now):
            for name in values:
                values[name][day] = 0.0
        day += timedelta(days=1)
    for run in runs:
        if not counts(run):
            continue
        day = _day(run.started_at)
        values["vacuum_runs"][day] = values["vacuum_runs"].get(day, 0.0) + 1
        values["vacuum_minutes"][day] = values["vacuum_minutes"].get(day, 0.0) + (run.cleaning_minutes or 0)
        values["vacuum_area"][day] = values["vacuum_area"].get(day, 0.0) + (run.area_m2 or 0)
    return values


def write_daily() -> int:
    return write_daily_values(DAILY_TYPES, daily_values())


# Following the robot

def pick_device(cloud: Cloud, conf: Dict[str, Any]) -> Dict[str, Any]:
    devices = cloud.devices()
    wanted = str(conf.get("did") or "")
    for device in devices:
        if not wanted or str(device.get("did")) == wanted:
            return device
    raise CloudError("no robot vacuum on this MOVAhome account" if not devices else "the chosen robot is not on the account")


def run_forever() -> None:
    """Record the robot every POLL seconds. Does nothing until the login was set up."""
    vacuum_db_manager.create_tables()
    vacuum_db_manager.add_missing_columns()
    cloud: Optional[Cloud] = None
    device: Optional[Dict[str, Any]] = None
    device_at = 0.0
    wait = POLL
    written_day = None
    said = None
    while True:
        try:
            conf = load_config()
            link_state["configured"] = conf is not None
            if conf is None:
                time.sleep(POLL)
                continue
            if cloud is None:
                cloud = Cloud(conf)
            if device is None or time.time() - device_at > DEVICES_EVERY:
                device, device_at = pick_device(cloud, conf), time.time()
            now = _now()
            props = cloud.get_properties(device)
            changed = process(str(device["did"]), props, now, device)
            mark_watched(now)
            link_state.update(connected=True, problem=None)
            wait, state = POLL, "connected"
            today = _day(now)
            if changed or written_day != today:
                entries = write_daily()
                if entries:
                    log.info("Vacuum: %d daily values changed", entries)
                written_day = today
        except CloudError as error:
            forget_watch_mark()
            link_state.update(connected=False, problem=str(error))
            state, wait = f"not reachable ({error})", min(RETRY_MAX, max(RETRY_MIN, wait * 2))
            cloud = device = None  # read the login again: it may have been set up anew
        except Exception:
            forget_watch_mark()
            log.exception("Vacuum: recording failed")
            link_state.update(connected=False, problem="internal error")
            state, wait = "failed", RETRY_MAX
        if state != said:
            log.info("Vacuum: %s", state)
            said = state
        time.sleep(wait)


# Command line

def summary(props: Dict[str, Any], device: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The answer in plain values (also what the API returns)."""
    device = device or {}
    cleaning = is_cleaning(props)
    return {
        "name": device_name(device) if device else None,
        "model": device.get("model"),
        "state": state_text(props),
        "cleaning": cleaning,
        "battery": _whole(props.get("battery")),
        "error": _whole(props.get("error")) or None,
        "run_minutes": _whole(props.get("cleaning_time")) if cleaning else None,
        "run_area_m2": _whole(props.get("cleaned_area")) if cleaning else None,
        "total_runs": _whole(props.get("cleaning_count")),
        "total_hours": round(_whole(props.get("total_cleaning_time")) / 60, 1)
        if _whole(props.get("total_cleaning_time")) is not None else None,
        "total_area_m2": _whole(props.get("total_cleaned_area")),
        "main_brush_left": _whole(props.get("main_brush_left")),
        "side_brush_left": _whole(props.get("side_brush_left")),
        "filter_left": _whole(props.get("filter_left")),
    }


def setup(source: Optional[str], region: str) -> int:
    if source:
        try:
            other = json.loads(Path(source).expanduser().read_text())
        except (OSError, ValueError) as error:
            print(f"Cannot read {source}: {type(error).__name__}")
            return 1
        conf = {k: other[k] for k in ("username", "password_hash", "region", "tenant_id") if other.get(k)}
        if not conf.get("username") or not conf.get("password_hash"):
            print(f"{source} holds no login")
            return 1
    else:
        username = input("MOVAhome user name (e-mail): ").strip()
        password = getpass.getpass("MOVAhome password (not shown, stored only hashed): ")
        conf = {"username": username, "password_hash": hash_password(password), "region": region}
    cloud = Cloud(conf)   # logs in by itself and keeps tokens of its own
    try:
        cloud.login()
        device = pick_device(cloud, conf)
        props = cloud.get_properties(device)
    except CloudError as error:
        print(f"Not usable: {error}")
        return 1
    conf["did"] = str(device["did"])
    print(f"Saved to {save_config(conf)} (mode 0600)")
    print(f"{device_name(device)} ({device.get('model')}): {state_text(props)}, battery {props.get('battery')} %")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="MOVA robot vacuum through the MOVAhome cloud (reading only)")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("status", help="print what the robot reports (default)")
    sub.add_parser("watch", help="follow the robot in the foreground and record its runs")
    p = sub.add_parser("setup", help="store the login of the MOVAhome account")
    p.add_argument("--from", dest="source", help="take the login from this file of another tool")
    p.add_argument("--region", default="eu")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if args.command == "setup":
        return setup(args.source, args.region)
    if args.command == "watch":
        run_forever()
        return 0
    conf = load_config()
    if conf is None:
        print("No login stored (python -m ippolit.collectors.mova setup)")
        return 1
    try:
        cloud = Cloud(conf)
        device = pick_device(cloud, conf)
        print(json.dumps(summary(cloud.get_properties(device), device), indent=1))
    except CloudError as error:
        print(error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
