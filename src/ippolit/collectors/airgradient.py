"""
Collect AirGradient measurements into the timeseries database.

Live: polls the local API of both monitors (http://airgradient_<serial>.local)
every settings.timeseries.poll_interval seconds and writes the points every
flush_interval seconds.

Gaps: on startup, the time since the last stored point (e.g. while the PC
was off) is filled from the AirGradient cloud, if a token is configured
(IPPOLIT_TS_AIRGRADIENT_TOKEN in .env). Recent data comes from the cloud's raw
measures (about one per minute); data the cloud no longer has raw comes in
5 or 60 minute averages. While running, recent data is checked for holes
(e.g. a monitor unreachable from the PC) every gap_check_interval seconds.

Run with: python -m ippolit.collectors.airgradient
"""

import logging
import signal
import socket
import threading
import time
from collections import defaultdict
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from ..config import settings
from ..database import db_manager, timeseries_db_manager
from ..models import DataKind
from ..services import EntryService, ScalarEntryService, TimeseriesService
from ..services.timeseries_service import Point, to_utc

log = logging.getLogger("ippolit.airgradient")

CLOUD_BASE_URL = "https://api.airgradient.com/public/api/v1"
RAW_MAX_RECORDS = 200                 # the raw endpoint returns at most this many records
RAW_MAX_WINDOW = timedelta(days=2)    # API limit for from..to of the raw endpoint
PAST_MAX_WINDOW = timedelta(days=10)  # API limit for from..to of the past endpoint
BACKFILL_WINDOW = timedelta(days=1)
CLOUD_DELAY = timedelta(minutes=5)  # recent data may not be in the cloud yet
DAILY_AVG_SUFFIX = "_daily_avg"     # data types in the main database, e.g. co2_inside_daily_avg
UNREACHABLE_RETRY_SECONDS = 30

Gap = Tuple[datetime, datetime]


def series_definitions() -> List[Dict[str, str]]:
    inside = settings.timeseries.inside_serial
    outside = settings.timeseries.outside_serial
    definitions = [
        ("co2_inside", "CO2 inside", "ppm", inside, "rco2", "rco2"),
        ("co2_outside", "CO2 outside", "ppm", outside, "rco2", "rco2"),
        ("pm25_inside", "PM2.5 inside (corrected)", "µg/m³", inside, "pm02Compensated", "pm02_corrected"),
        ("pm25_outside", "PM2.5 outside (corrected)", "µg/m³", outside, "pm02Compensated", "pm02_corrected"),
        ("humidity_inside", "Relative humidity inside (corrected)", "%", inside, "rhumCompensated", "rhum_corrected"),
        ("temperature_inside", "Temperature inside (corrected)", "°C", inside, "atmpCompensated", "atmp_corrected"),
        ("temperature_outside", "Temperature outside (corrected)", "°C", outside, "atmpCompensated", "atmp_corrected"),
    ]
    keys = ("name", "description", "unit", "device_serial", "field", "cloud_field")
    return [dict(zip(keys, d)) for d in definitions]


def _basic_format(dt: datetime) -> str:
    """ISO 8601 basic format as required by the cloud API, e.g. 20240328T120500Z."""
    return to_utc(dt).strftime("%Y%m%dT%H%M%SZ")


class AirGradientCloud:
    """Minimal client for the AirGradient cloud API."""

    def __init__(self, token: str):
        self.token = token
        self.session = requests.Session()

    def _get(self, path: str, **params: str) -> List[Dict[str, Any]]:
        for attempt in range(3):
            resp = self.session.get(
                f"{CLOUD_BASE_URL}{path}", params={"token": self.token, **params}, timeout=30
            )
            if resp.status_code == 429:
                time.sleep(10 * (attempt + 1))
                continue
            if resp.status_code == 404:  # "No data available"
                return []
            resp.raise_for_status()
            body = resp.json()
            return body if isinstance(body, list) else [body]
        resp.raise_for_status()
        return []

    def location_ids(self) -> Dict[str, int]:
        """Map monitor serial number -> cloud location id."""
        return {
            m["serialno"]: m["locationId"]
            for m in self._get("/locations/measures/current")
            if m.get("serialno") and m.get("locationId") is not None
        }

    def raw(self, location_id: int, start: datetime, end: datetime) -> List[Dict[str, Any]]:
        """Raw measures between start and end, splitting windows that hit the record limit."""
        if end - start > RAW_MAX_WINDOW:
            mid = start + RAW_MAX_WINDOW
            return self.raw(location_id, start, mid) + self.raw(location_id, mid, end)
        records = self._get(
            f"/locations/{location_id}/measures/raw",
            **{"from": _basic_format(start), "to": _basic_format(end)}
        )
        if len(records) >= RAW_MAX_RECORDS and end - start > timedelta(minutes=10):
            mid = start + (end - start) / 2
            return self.raw(location_id, start, mid) + self.raw(location_id, mid, end)
        return records

    def past(self, location_id: int, start: datetime, end: datetime) -> List[Dict[str, Any]]:
        """5 or 60 minute averages between start and end."""
        records = []
        while start < end:
            window_end = min(end, start + PAST_MAX_WINDOW)
            records += self._get(
                f"/locations/{location_id}/measures/past",
                **{"from": _basic_format(start), "to": _basic_format(window_end)}
            )
            start = window_end
        return records


class Collector:
    """Polls the monitors and writes their measurements as timeseries."""

    def __init__(self) -> None:
        self.cfg = settings.timeseries
        timeseries_db_manager.create_tables()
        with timeseries_db_manager.session_factory() as db:
            series = TimeseriesService(db).ensure_series(series_definitions())
            self.series = [
                {"id": s.id, "name": s.name, "description": s.description, "unit": s.unit,
                 "device_serial": s.device_serial, "field": s.field, "cloud_field": s.cloud_field}
                for s in series
            ]
            # Read before live points arrive, so the backfill knows the gap
            self.last_stored = {
                s["id"]: TimeseriesService(db).get_last_timestamp(s["id"]) for s in self.series
            }

        self.serials = sorted({s["device_serial"] for s in self.series})
        self.pending: Dict[int, List[Point]] = defaultdict(list)
        self.pending_lock = threading.Lock()
        self.write_lock = threading.Lock()  # live flushes and backfill touch the same chunks
        self.device_up: Dict[str, Optional[bool]] = {serial: None for serial in self.serials}
        self.addresses: Dict[str, str] = {}
        self.retry_at: Dict[str, float] = {serial: 0.0 for serial in self.serials}
        self.in_flight: Dict[str, Future] = {}
        self.running = True
        self.stop_event = threading.Event()
        self.http = requests.Session()
        self.cloud: Optional[AirGradientCloud] = None
        self.locations: Optional[Dict[str, int]] = None

    # Live collection

    def _address(self, serial: str) -> str:
        """IPv4 address of a monitor, resolved via mDNS once and then cached.

        Resolving the .local name on every request takes ~2.5 s in the container
        (the IPv6 lookup times out), so only IPv4 is asked for.
        """
        if serial not in self.addresses:
            self.addresses[serial] = socket.gethostbyname(f"airgradient_{serial}.local")
        return self.addresses[serial]

    def fetch_local(self, serial: str) -> Optional[Dict[str, Any]]:
        # While a monitor is unreachable, retry only now and then, so it doesn't slow down the other one
        if self.device_up[serial] is False and time.monotonic() < self.retry_at[serial]:
            return None
        try:
            resp = self.http.get(
                f"http://{self._address(serial)}/measures/current",
                timeout=max(1.0, self.cfg.poll_interval * 0.75)
            )
            resp.raise_for_status()
            data = resp.json()
        except (OSError, requests.RequestException, ValueError) as e:
            if self.device_up[serial] is not False:
                log.warning("Monitor %s not reachable: %s", serial, e)
            self.device_up[serial] = False
            self.addresses.pop(serial, None)  # resolve again next time, the IP may have changed
            self.retry_at[serial] = time.monotonic() + UNREACHABLE_RETRY_SECONDS
            return None
        if self.device_up[serial] is not True:
            log.info("Monitor %s reachable", serial)
        self.device_up[serial] = True
        return data

    def poll_once(self, pool: ThreadPoolExecutor) -> None:
        now = datetime.now(timezone.utc)
        submitted = {}
        for serial in self.serials:
            previous = self.in_flight.get(serial)
            if previous is not None and not previous.done():
                continue  # e.g. still resolving the name of a switched-off monitor
            submitted[serial] = self.in_flight[serial] = pool.submit(self.fetch_local, serial)
        # Don't let one slow monitor hold up the other: late answers are dropped
        done, _ = wait(submitted.values(), timeout=self.cfg.poll_interval * 0.9)
        results = {serial: f.result() for serial, f in submitted.items() if f in done}
        with self.pending_lock:
            for s in self.series:
                data = results.get(s["device_serial"])
                value = data.get(s["field"]) if data else None
                if isinstance(value, (int, float)):
                    self.pending[s["id"]].append((now, float(value)))

    def write(self, points_by_series: Dict[int, List[Point]]) -> int:
        with self.write_lock, timeseries_db_manager.session_factory() as db:
            service = TimeseriesService(db)
            return sum(service.add_points(sid, points) for sid, points in points_by_series.items() if points)

    def flush(self) -> None:
        with self.pending_lock:
            pending, self.pending = self.pending, defaultdict(list)
        if not pending:
            return
        try:
            self.write(pending)
        except Exception:
            log.exception("Writing live points failed, retrying with the next flush")
            with self.pending_lock:
                for sid, points in pending.items():
                    self.pending[sid] = points + self.pending[sid]

    # Filling gaps from the cloud

    def _cloud_locations(self) -> Optional[Dict[str, int]]:
        """Serial -> cloud location id, loaded once. None if no token is configured."""
        if not self.cfg.airgradient_token:
            return None
        if self.locations is None:
            self.cloud = AirGradientCloud(self.cfg.airgradient_token)
            self.locations = self.cloud.location_ids()
        return self.locations

    def backfill(self, until: datetime) -> None:
        """Fill the gap between the last stored point and `until` (e.g. while the PC was off)."""
        initial_start = until - timedelta(days=self.cfg.backfill_initial_days)
        min_gap = timedelta(seconds=self.cfg.backfill_gap_seconds)
        gaps: Dict[int, List[Gap]] = {}
        for s in self.series:
            start = self.last_stored[s["id"]] or initial_start
            if until - start >= min_gap:
                gaps[s["id"]] = [(start, until)]
        if not gaps:
            return
        if not self.cfg.airgradient_token:
            log.warning("Data gap since %s, but no IPPOLIT_TS_AIRGRADIENT_TOKEN set, skipping backfill",
                        min(g[0][0] for g in gaps.values()).isoformat())
            return
        self.fill_gaps(gaps, allow_averages=True)

    def check_recent_gaps(self) -> None:
        """Fill holes in recent data, e.g. while a monitor was unreachable from the PC but still uploading."""
        end = datetime.now(timezone.utc) - CLOUD_DELAY
        start = end - timedelta(seconds=self.cfg.gap_check_lookback)
        min_gap = timedelta(seconds=self.cfg.backfill_gap_seconds)
        gaps: Dict[int, List[Gap]] = {}
        with timeseries_db_manager.session_factory() as db:
            service = TimeseriesService(db)
            for s in self.series:
                times = [start] + [t for t, _ in service.get_points(s["id"], start, end)] + [end]
                holes = [(a, b) for a, b in zip(times, times[1:]) if b - a > min_gap]
                if holes:
                    gaps[s["id"]] = holes
        if gaps:
            self.fill_gaps(gaps, allow_averages=False)

    def fill_gaps(self, gaps: Dict[int, List[Gap]], allow_averages: bool) -> None:
        """Fetch cloud data for the given (start, end) holes of each series and store it."""
        try:
            locations = self._cloud_locations()
        except requests.RequestException as e:
            log.error("Cannot list AirGradient cloud locations: %s", e)
            return
        if locations is None:
            return

        for serial in self.serials:
            device_series = [s for s in self.series if s["device_serial"] == serial and s["id"] in gaps]
            if not device_series:
                continue
            if serial not in locations:
                log.error("Monitor %s not found in the AirGradient place of this token", serial)
                continue
            start = min(a for s in device_series for a, _ in gaps[s["id"]])
            end = max(b for s in device_series for _, b in gaps[s["id"]])
            log.info("Filling gaps of %s between %s and %s from the cloud", serial, start.isoformat(), end.isoformat())
            try:
                self._fill_device(locations[serial], device_series, gaps, start, end, allow_averages)
            except requests.RequestException as e:
                log.error("Filling gaps of %s failed: %s", serial, e)

    def _fill_device(self, location_id: int, device_series: List[Dict[str, Any]], gaps: Dict[int, List[Gap]],
                     start: datetime, end: datetime, allow_averages: bool) -> None:
        counts = {"raw": 0, "averaged": 0, "written": 0}
        window_start = start
        while window_start < end and self.running:
            window_end = min(end, window_start + BACKFILL_WINDOW)
            raw = self._parse(self.cloud.raw(location_id, window_start, window_end))
            # Older data is only kept as averages: fill whatever raw doesn't cover
            raw_from = raw[0][0] if raw else window_end
            averaged = []
            if allow_averages and raw_from - window_start > timedelta(minutes=10):
                averaged = [r for r in self._parse(self.cloud.past(location_id, window_start, raw_from))
                            if r[0] < raw_from]

            records = averaged + raw
            counts["written"] += self.write({
                s["id"]: self._points_in_gaps(records, s["cloud_field"], gaps[s["id"]]) for s in device_series
            })
            counts["raw"] += len(raw)
            counts["averaged"] += len(averaged)
            window_start = window_end
        log.info("Location %s: %d points written from %d raw and %d averaged cloud records",
                 location_id, counts["written"], counts["raw"], counts["averaged"])

    @staticmethod
    def _points_in_gaps(records: List[Tuple[datetime, Dict[str, Any]]], field: str, holes: List[Gap]) -> List[Point]:
        points = []
        for t, record in records:
            value = record.get(field)
            if isinstance(value, (int, float)) and any(a < t < b for a, b in holes):
                points.append((t, float(value)))
        return points

    @staticmethod
    def _parse(records: List[Dict[str, Any]]) -> List[Tuple[datetime, Dict[str, Any]]]:
        """(timestamp, record) pairs sorted by time."""
        parsed = []
        for record in records:
            try:
                parsed.append((to_utc(datetime.fromisoformat(record["timestamp"])), record))
            except (KeyError, TypeError, ValueError):
                continue
        return sorted(parsed, key=lambda p: p[0])

    # Daily averages in the main database

    def update_daily_averages(self, since: Optional[date] = None) -> None:
        """Write the daily average of each series as scalar entry <name>_daily_avg.

        Days from `since` on are always recomputed, older days only if they have no average yet.
        """
        written = 0
        with timeseries_db_manager.session_factory() as ts_db, db_manager.session_factory() as db:
            timeseries = TimeseriesService(ts_db)
            entries = EntryService(db)
            scalars = ScalarEntryService(db)
            for s in self.series:
                days = timeseries.get_local_days(s["id"])
                if not days:
                    continue
                name = s["name"] + DAILY_AVG_SUFFIX
                data_type = entries.get_data_type_by_name(name) or entries.create_data_type(
                    name=name,
                    data_kind=DataKind.SCALAR,
                    description=f"Daily average: {s['description']}",
                    unit=s["unit"]
                )
                existing = {
                    e.date: e.value
                    for e in scalars.get_entries_range(data_type.id, min(days), max(days))
                    if e.value is not None
                }
                for day in sorted(days):
                    if day in existing and (since is None or day < since):
                        continue
                    value = timeseries.daily_average(s["id"], day)
                    if value is not None and value != existing.get(day):
                        scalars.create_or_update_entry(data_type.id, day, value)
                        written += 1
        if written:
            log.info("Updated %d daily averages", written)

    def background_worker(self, started: datetime) -> None:
        """Backfill and daily averages at startup, then gap checks and averages periodically."""
        try:
            self.backfill(started)
        except Exception:
            log.exception("Backfill failed")
        known = [t for t in self.last_stored.values() if t is not None]
        try:
            self.update_daily_averages(since=min(known).astimezone().date() if known else None)
        except Exception:
            log.exception("Updating daily averages failed")

        while not self.stop_event.wait(self.cfg.gap_check_interval):
            if self.cfg.airgradient_token:
                try:
                    self.check_recent_gaps()
                except Exception:
                    log.exception("Gap check failed")
            try:
                # Yesterday too: gap fills and the end of the day after midnight change it
                self.update_daily_averages(since=datetime.now().date() - timedelta(days=1))
            except Exception:
                log.exception("Updating daily averages failed")

    # Main loop

    def run(self) -> None:
        log.info("Collecting %d series from %s every %.1fs into %s",
                 len(self.series), ", ".join(self.serials), self.cfg.poll_interval, settings.timeseries.url)
        started = datetime.now(timezone.utc)
        threading.Thread(target=self.background_worker, args=(started,), name="background", daemon=True).start()

        next_poll = time.monotonic()
        last_flush = time.monotonic()
        with ThreadPoolExecutor(max_workers=len(self.serials)) as pool:
            while self.running:
                self.poll_once(pool)
                if time.monotonic() - last_flush >= self.cfg.flush_interval:
                    self.flush()
                    last_flush = time.monotonic()
                next_poll += self.cfg.poll_interval
                delay = next_poll - time.monotonic()
                if delay < 0:  # fell behind (slow responses), don't try to catch up
                    next_poll = time.monotonic()
                    delay = 0
                self.stop_event.wait(delay)
        self.flush()
        log.info("Stopped")

    def stop(self, *_: Any) -> None:
        self.running = False
        self.stop_event.set()


def main() -> None:
    # INFO/WARNING to stdout, ERROR to stderr, so the journal marks only real errors
    from ..logsetup import setup as setup_logging
    setup_logging(settings.app.log_level, "%(asctime)s %(levelname)s [airgradient] %(message)s")
    collector = Collector()
    signal.signal(signal.SIGTERM, collector.stop)
    signal.signal(signal.SIGINT, collector.stop)
    collector.run()


if __name__ == "__main__":
    main()
