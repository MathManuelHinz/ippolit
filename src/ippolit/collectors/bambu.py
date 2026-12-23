"""
Bambu Lab 3D printer, read over the local network (no cloud).

The printer runs an MQTT broker of its own (port 8883, TLS, user "bblp", password = the
LAN access code shown on its screen) and reports its whole status there. Like the washer
and dryer it only knows what it does right now, not past jobs. So while the API runs, a
thread follows the printer and records every print job in the printer database
(settings.bambu.url), together with each change of state, job and stage. From the jobs it
writes daily values to the main database: print_jobs, print_hours and print_filament
(grams, an estimate from the spools' "remaining").

Only reading: the one thing sent to the printer is the request for its status.

Setup (once):
    python -m ippolit.collectors.bambu setup --host 192.168.1.95 --from-studio
  takes the serial number and access code from Bambu Studio's settings on this PC (or asks
  for them without --from-studio) and writes settings.bambu.config_file (mode 0600).
Print what the printer reports:          python -m ippolit.collectors.bambu
Follow it in the foreground instead:     python -m ippolit.collectors.bambu watch
"""

from __future__ import annotations

import argparse
import concurrent.futures
import getpass
import glob
import json
import logging
import os
import shutil
import socket
import ssl
import threading
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from datetime import time as dtime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..database import printer_db_manager
from ..models import DataKind, PrintJob, PrinterState, PrinterWatch
from .daily import write_daily_values

log = logging.getLogger("ippolit.bambu")

PORT = 8883
USER = "bblp"
CONNECT_TIMEOUT = 5
# How often the status is recorded, and how old the last message may be to count as current
POLL = 30
FRESH = timedelta(seconds=90)
# While the printer does not answer: how often the network is searched for it
SEARCH_EVERY = 600

# gcode_state values of the printer
ACTIVE = {"PREPARE", "RUNNING", "PAUSE"}
RESULTS = {"FINISH": "finished", "FAILED": "failed"}
# print_error of a job the user stopped (HMS 0300-400C); every other failure is "failed"
CANCELLED_CODES = {0x0300400C}
NOT_SEEN = "not seen"          # ended while ippolit was not watching
SWITCHED_OFF = "switched off"  # the printer went away in the middle of the job

# tray_now values that are not a slot of an AMS
NO_TRAY, EXTERNAL_SPOOL = 255, 254

# Like a weighing, something before 04:00 counts for the previous day
DAY_START = timedelta(hours=4)
# Shorter jobs (started by mistake and stopped) are not counted
MIN_JOB = timedelta(minutes=2)
# Without an update for this long, the end of a job is estimated from its remaining time
STALE = timedelta(minutes=10)
# A gap between two looks longer than this does not count as watched time
WATCH_GAP = timedelta(minutes=5)
# A day counts as watched, and so may be written as 0 prints, only with at least this much
# cover. For a day still running, half of the time elapsed since 04:00 is enough.
WATCH_FULL_DAY = timedelta(hours=12)
WATCH_MINIMUM = timedelta(minutes=30)

DAILY_TYPES = {
    "print_jobs": (DataKind.SCALAR, "Print jobs of the 3D printer", "jobs"),
    "print_hours": (DataKind.SCALAR, "Time the 3D printer printed", "h"),
    "print_filament": (DataKind.SCALAR, "Filament used by the 3D printer (estimate from the spools)", "g"),
}

# Latest report (serial -> {"received_at", "report", "info"}), for the API
current: Dict[str, Dict[str, Any]] = {}
# What the collector knows about the connection, for the API
link_state: Dict[str, Any] = {"configured": False, "connected": False, "switched_off": False}
_process_lock = threading.RLock()


class Unreachable(Exception):
    """The printer did not answer, or the device at its address is not the printer."""


# Configuration (address, serial number, access code)

def load_config() -> Optional[Dict[str, str]]:
    """The printer to follow, or None if it was never set up."""
    try:
        conf = json.loads(Path(settings.bambu.config_file).read_text())
    except (OSError, ValueError):
        return None
    if not all(isinstance(conf.get(k), str) and conf[k] for k in ("host", "serial", "access_code")):
        return None
    return conf


def save_config(conf: Dict[str, str]) -> Path:
    path = Path(settings.bambu.config_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(conf, f, indent=1)
    os.replace(tmp, path)
    return path


def redact(value: str) -> str:
    return f"{value[:6]}…" if value else ""


# Finding and checking the printer on the network

def _tls_context() -> ssl.SSLContext:
    """Checks the printer's certificate against Bambu Lab's authorities. The certificate
    names the serial number, not the address, so the name is compared by cert_serial()."""
    ca = Path(settings.bambu.ca_file)
    if not ca.exists():
        raise Unreachable(f"{ca} is missing (run: python -m ippolit.collectors.bambu setup)")
    context = ssl.create_default_context(cafile=str(ca))
    context.check_hostname = False
    return context


def cert_serial(host: str, timeout: float = CONNECT_TIMEOUT) -> Optional[str]:
    """The serial number in the certificate of the Bambu printer at `host`; None if nothing
    answers there or it does not show a certificate signed by Bambu Lab."""
    try:
        with socket.create_connection((host, PORT), timeout=timeout) as raw:
            with _tls_context().wrap_socket(raw) as tls:
                subject = tls.getpeercert().get("subject", ())
    except (OSError, ssl.SSLError):
        return None
    for part in subject:
        for key, value in part:
            if key == "commonName":
                return value
    return None


def _neighbours(near: str) -> List[str]:
    prefix = near.rsplit(".", 1)[0]
    return [f"{prefix}.{i}" for i in range(1, 255)]


def find_host(serial: str, near: str) -> Optional[str]:
    """The address of the printer with this serial number in the /24 around `near`."""
    def is_printer(host: str) -> Optional[str]:
        try:
            socket.create_connection((host, PORT), timeout=0.7).close()
        except OSError:
            return None
        return host if cert_serial(host) == serial else None

    with concurrent.futures.ThreadPoolExecutor(64) as pool:
        for host in pool.map(is_printer, _neighbours(near)):
            if host:
                return host
    return None


def network_up(near: str) -> bool:
    """Whether this PC reaches the network the printer is in (its router answers or refuses).
    Only then does "the printer is not there" mean that it is switched off."""
    router = near.rsplit(".", 1)[0] + ".1"
    for port in (53, 80, 443):
        try:
            socket.create_connection((router, port), timeout=2).close()
            return True
        except ConnectionRefusedError:
            return True
        except OSError:
            continue
    return False


# The connection

def _merge(into: Dict[str, Any], new: Dict[str, Any]) -> None:
    """Some models only send what changed; lists are always sent whole."""
    for key, value in new.items():
        if isinstance(value, dict) and isinstance(into.get(key), dict):
            _merge(into[key], value)
        else:
            into[key] = value


class Link:
    """One MQTT connection to the printer. It is not reconnected: when it ends, the caller
    makes a new one, so the certificate is checked before every login."""

    def __init__(self, conf: Dict[str, str]):
        import paho.mqtt.client as mqtt  # only needed when a printer is set up

        self.conf = conf
        self.report: Dict[str, Any] = {}
        self.info: Dict[str, Any] = {}
        self.trays: Set[int] = set()
        self.received_at: Optional[datetime] = None
        self.started_at = _now()
        self.ended = False
        self.refused: Optional[str] = None
        self._lock = threading.Lock()
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, reconnect_on_failure=False)
        self._client.username_pw_set(USER, conf["access_code"])
        self._client.tls_set_context(_tls_context())
        self._client.tls_insecure_set(True)  # the name is the serial number: checked in start()
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message

    def start(self) -> None:
        serial = cert_serial(self.conf["host"])
        if serial != self.conf["serial"]:
            raise Unreachable("no answer" if serial is None else "another printer answers at this address")
        self._client.connect(self.conf["host"], PORT, keepalive=60)
        self._client.loop_start()

    def stop(self) -> None:
        self.ended = True
        try:
            self._client.disconnect()
            self._client.loop_stop()
        except Exception:  # already gone
            pass

    def _on_connect(self, client: Any, userdata: Any, flags: Any, reason: Any, properties: Any = None) -> None:
        if getattr(reason, "is_failure", False):
            self.refused, self.ended = str(reason), True
            return
        serial = self.conf["serial"]
        client.subscribe(f"device/{serial}/report")
        for section, command in (("pushing", "pushall"), ("info", "get_version")):
            client.publish(f"device/{serial}/request",
                           json.dumps({section: {"sequence_id": "0", "command": command}}))

    def _on_disconnect(self, *args: Any) -> None:
        self.ended = True

    def _on_message(self, client: Any, userdata: Any, message: Any) -> None:
        try:
            data = json.loads(message.payload)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        with self._lock:
            if isinstance(data.get("print"), dict):
                _merge(self.report, data["print"])
                self.received_at = _now()
                tray = _tray_now(self.report)
                if tray is not None:
                    self.trays.add(tray)
            if isinstance(data.get("info"), dict) and data["info"].get("module"):
                self.info = data["info"]

    def snapshot(self) -> Tuple[Dict[str, Any], Set[int], Optional[datetime], Dict[str, Any]]:
        """The status as it is now, and the spools printed from since the last snapshot."""
        with self._lock:
            trays, self.trays = self.trays, set()
            return json.loads(json.dumps(self.report)), trays, self.received_at, dict(self.info)


# Reading the status

def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _day(utc: datetime) -> date:
    """Local day of a naive UTC time, starting at 04:00."""
    return (utc.replace(tzinfo=timezone.utc).astimezone() - DAY_START).date()


def _number(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _whole(value: Any) -> Optional[int]:
    number = _number(value)
    return None if number is None else int(number)


def _state(report: Dict[str, Any]) -> str:
    return str(report.get("gcode_state") or "").upper()


def _job_id(report: Dict[str, Any]) -> Optional[str]:
    """The printer's number of the job; None for prints that have none ("0")."""
    for key in ("job_id", "task_id", "subtask_id"):
        value = str(report.get(key) or "").strip()
        if value and value != "0":
            return value
    return None


def _name(report: Dict[str, Any]) -> Optional[str]:
    name = str(report.get("subtask_name") or "").strip()
    if not name:
        name = os.path.basename(str(report.get("gcode_file") or "")).strip()
    return name[:200] or None


def _remaining_s(report: Dict[str, Any]) -> Optional[int]:
    minutes = _number(report.get("mc_remaining_time"))
    return int(minutes * 60) if minutes and minutes > 0 else None


def _tray_now(report: Dict[str, Any]) -> Optional[int]:
    """Index of the spool the printer prints from (unit * 4 + slot, or EXTERNAL_SPOOL)."""
    tray = _whole((report.get("ams") or {}).get("tray_now"))
    return None if tray is None or tray == NO_TRAY or tray < 0 else tray


def trays(report: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    """The spools the printer knows, by index (unit * 4 + slot; EXTERNAL_SPOOL beside the AMS)."""
    found: Dict[int, Dict[str, Any]] = {}
    for unit in (report.get("ams") or {}).get("ams") or []:
        unit_id = _whole(unit.get("id")) or 0
        for tray in unit.get("tray") or []:
            slot = _whole(tray.get("id"))
            if slot is None or not tray.get("tray_type"):
                continue  # empty slot
            remain = _whole(tray.get("remain"))
            found[unit_id * 4 + slot] = {
                "ams": unit_id + 1, "slot": slot + 1,
                "material": tray.get("tray_type"), "name": tray.get("tray_sub_brands") or None,
                "color": str(tray.get("tray_color") or "")[:6] or None,
                "uuid": tray.get("tray_uuid") or tray.get("tag_uid") or None,
                "weight_g": _number(tray.get("tray_weight")),
                # -1 = the printer does not know (a spool without a tag)
                "remain": remain if remain is not None and remain >= 0 else None,
            }
    for tray in report.get("vir_slot") or []:
        if _whole(tray.get("id")) in (EXTERNAL_SPOOL, NO_TRAY) and tray.get("tray_type"):
            found[EXTERNAL_SPOOL] = {
                "ams": None, "slot": None, "material": tray.get("tray_type"),
                "name": tray.get("tray_sub_brands") or None,
                "color": str(tray.get("tray_color") or "")[:6] or None,
                "uuid": None, "weight_g": None, "remain": None,
            }
    return found


def chamber_temperature(report: Dict[str, Any]) -> Optional[float]:
    ctc = ((report.get("device") or {}).get("ctc") or {}).get("info") or {}
    value = _number(ctc.get("temp"))
    return value if value is not None else _number(report.get("chamber_temper"))


def model_name(info: Dict[str, Any]) -> Optional[str]:
    for module in info.get("module") or []:
        if module.get("name") == "ota" and module.get("product_name"):
            return module["product_name"]
    return None


# Recording jobs

def _store_state(db: Session, serial: str, report: Dict[str, Any], now: datetime) -> None:
    """Store the report if state, job or stage changed since the last stored one."""
    values = dict(state=_state(report) or None, job_name=_name(report), stage=_whole(report.get("stg_cur")))
    last = (db.query(PrinterState).filter(PrinterState.device_id == serial)
            .order_by(PrinterState.at.desc(), PrinterState.id.desc()).first())
    if last is None or any(getattr(last, k) != v for k, v in values.items()):
        db.add(PrinterState(device_id=serial, at=now, raw=json.dumps(report), **values))


def _start_time(report: Dict[str, Any], now: datetime) -> Tuple[datetime, bool]:
    """When the job began: now, or (if it is already printing) worked out from its progress
    and the remaining time, which leaves out the heating before the first layer."""
    percent, remaining = _number(report.get("mc_percent")), _remaining_s(report)
    if _state(report) != "PREPARE" and percent and remaining and 2 <= percent < 100:
        total = remaining / (1 - percent / 100)
        return now - timedelta(seconds=total - remaining), True
    return now, False


def _update_filaments(job: PrintJob, report: Dict[str, Any], used: Iterable[int]) -> None:
    """Keep what is left on every spool since the job began, and which ones it printed from.
    All spools are noted from the first report on, so that one used later in the job is
    measured from the start and not from its first use."""
    known = trays(report)
    entries: List[Dict[str, Any]] = json.loads(job.filaments or "[]")
    current_tray = _tray_now(report)
    printed_from = set(used) | ({current_tray} if current_tray is not None else set())
    for index, tray in sorted(known.items()):
        entry = next((e for e in entries if e["index"] == index and e.get("uuid") == tray["uuid"]), None)
        if entry is None:  # at the start of the job, or a spool swapped in the middle of it
            entry = {"index": index, **{k: tray[k] for k in ("ams", "slot", "material", "name", "color",
                                                             "uuid", "weight_g")},
                     "remain_start": tray["remain"], "remain_last": tray["remain"], "used": False}
            entries.append(entry)
        if tray["remain"] is not None:
            entry["remain_last"] = tray["remain"]
        if index in printed_from:
            entry["used"] = True
    job.filaments = json.dumps(entries) if entries else None
    grams = [max(0, e["remain_start"] - e["remain_last"]) * e["weight_g"] / 100 for e in entries
             if e.get("used") and None not in (e.get("remain_start"), e.get("remain_last"), e.get("weight_g"))]
    # No drop at all means "less than one percent of a spool", not 0 g: left unknown
    job.filament_g = round(sum(grams), 1) if sum(grams) > 0 else None


def _update_job(job: PrintJob, report: Dict[str, Any], now: datetime, used: Iterable[int]) -> None:
    job.last_seen_at = now
    job.name = _name(report) or job.name
    job.job_id = _job_id(report) or job.job_id
    job.print_type = report.get("print_type") or job.print_type
    percent = _whole(report.get("mc_percent"))
    if percent is not None:
        job.percent = percent
    job.remaining_s = _remaining_s(report) or job.remaining_s
    job.layer = _whole(report.get("layer_num")) or job.layer
    job.layers_total = _whole(report.get("total_layer_num")) or job.layers_total
    for column, key in (("nozzle_temp", "nozzle_target_temper"), ("bed_temp", "bed_target_temper")):
        target = _number(report.get(key))
        if target and target > (getattr(job, column) or 0):
            setattr(job, column, target)
    diameter, kind = report.get("nozzle_diameter"), report.get("nozzle_type")
    if diameter:
        job.nozzle = f"{diameter} mm {kind or ''}".strip()
    _update_filaments(job, report, used)


def _end(job: PrintJob, now: datetime, report: Optional[Dict[str, Any]]) -> None:
    """Close the job. `report` is the printer's word on how it ended, None if it says
    nothing about this job any more (another one is on, or it is idle)."""
    stale = now - job.last_seen_at > STALE
    # If nothing came for a while (ippolit was not running), the end is the last update
    # plus the remaining time reported then
    job.ended_at = min(now, job.last_seen_at + timedelta(seconds=job.remaining_s or 0)) if stale else now
    state = _state(report) if report is not None else ""
    result = RESULTS.get(state, NOT_SEEN)
    if report is not None:
        code = _whole(report.get("print_error")) or None
        job.error_code = code
        if result == "failed" and code in CANCELLED_CODES:
            result = "cancelled"
        if result == "finished":
            job.percent = 100
            _update_filaments(job, report, ())
    job.result = result
    log.info("Print %s ended: %s", job.name or "job", result)


def _open_job(db: Session, serial: str) -> Optional[PrintJob]:
    return (db.query(PrintJob).filter(PrintJob.device_id == serial, PrintJob.ended_at.is_(None))
            .order_by(PrintJob.started_at.desc()).first())


def _another_job(job: PrintJob, report: Dict[str, Any], now: datetime) -> bool:
    """Whether the printer is on a different job than the open one."""
    job_id, name = _job_id(report), _name(report)
    if job.job_id and job_id:
        return job.job_id != job_id
    if job.name and name and job.name != name:
        return True
    # Prints without a number and with the same name: a new one if ippolit looked away and
    # the progress went back
    percent = _whole(report.get("mc_percent"))
    return now - job.last_seen_at > STALE and percent is not None and percent < (job.percent or 0)


def _track_job(db: Session, serial: str, report: Dict[str, Any], now: datetime, used: Iterable[int]) -> bool:
    """Start, update or end the job of the printer; True if the daily values may change."""
    state = _state(report)
    if not state:
        return False  # nothing known; an open job stays open
    job = _open_job(db, serial)
    if state in ACTIVE:
        changed = False
        if job is not None and _another_job(job, report, now):
            _end(job, now, None)
            job, changed = None, True
        if job is None:
            started, estimated = _start_time(report, now)
            job = PrintJob(device_id=serial, started_at=started.replace(microsecond=0),
                           start_estimated=estimated, last_seen_at=now)
            db.add(job)
            changed = True
            log.info("Print %s started", _name(report) or "job")
        before = job.filament_g
        _update_job(job, report, now, used)
        return changed or job.filament_g != before
    if job is None:
        return False
    _end(job, now, None if _another_job(job, report, now) else report)
    return True


def process(serial: str, report: Dict[str, Any], now: Optional[datetime] = None,
            used: Iterable[int] = (), info: Optional[Dict[str, Any]] = None) -> bool:
    """Record a status report; True if the daily values may have changed. `used` are the
    spools the printer printed from since the last report."""
    now = now or _now()
    with _process_lock, printer_db_manager.session_factory() as db:
        _store_state(db, serial, report, now)
        changed = _track_job(db, serial, report, now, used)
        db.commit()
    current[serial] = {"received_at": now, "report": report, "info": info or {}}
    return changed


def close_lost_job(serial: str, now: Optional[datetime] = None) -> bool:
    """End the open job of a printer that was switched off in the middle of it: it stopped
    when it was last seen. True if there was one."""
    now = now or _now()
    with _process_lock, printer_db_manager.session_factory() as db:
        job = _open_job(db, serial)
        if job is None or now - job.last_seen_at <= STALE:
            return False
        job.ended_at, job.result = job.last_seen_at, SWITCHED_OFF
        db.commit()
        log.info("Print %s ended: the printer was switched off", job.name or "job")
    return True


# Days the collector watched

def _local_day_start(day: date) -> datetime:
    """The naive UTC time at which `day` begins (04:00 local)."""
    local = datetime.combine(day, dtime()).astimezone() + DAY_START
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def watched_enough(day: date, seconds: int, now: datetime) -> bool:
    """Whether the collector saw enough of `day` to say "nothing was printed" instead of
    nothing. A whole day needs WATCH_FULL_DAY; a day still running half of the time passed."""
    passed = min(timedelta(days=1), max(timedelta(), now - _local_day_start(day)))
    need = max(WATCH_MINIMUM, min(WATCH_FULL_DAY, passed / 2))
    return timedelta(seconds=seconds) >= need


_watch_mark: Optional[datetime] = None
_watch_carry = 0.0


def mark_watched(now: Optional[datetime] = None) -> None:
    """Note that the collector knows right now what the printer does: it is connected, or
    the printer is switched off (writes at most once a minute)."""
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
        with printer_db_manager.session_factory() as db:
            row = db.get(PrinterWatch, day)
            if row is None:
                db.add(PrinterWatch(day=day, seconds=seconds))
            else:
                row.seconds = (row.seconds or 0) + seconds
            db.commit()


def forget_watch_mark() -> None:
    """Called when the collector loses sight of the printer, so that time is not counted."""
    global _watch_mark, _watch_carry
    _watch_mark, _watch_carry = None, 0.0


# Daily values in the main database

def job_end(job: PrintJob, now: datetime) -> datetime:
    """The end of a job for counting its time: a job still open counts up to now, or up to
    its last report if that is a while ago."""
    if job.ended_at is not None:
        return job.ended_at
    return now if now - job.last_seen_at <= STALE else job.last_seen_at


def daily_values(now: Optional[datetime] = None) -> Dict[str, Dict[date, Any]]:
    """Jobs, printing time and filament per day (the day a job started), from the first day
    ippolit watched the printer on. Only days it really watched are filled with 0."""
    now = now or _now()
    values: Dict[str, Dict[date, Any]] = {name: {} for name in DAILY_TYPES}
    with printer_db_manager.session_factory() as db:
        first = db.query(func.min(PrinterState.at)).scalar()
        jobs = db.query(PrintJob).all()
        watched = {row.day: (row.seconds or 0) for row in db.query(PrinterWatch).all()}
    if first is None and not jobs:
        return values
    starts = ([_day(first)] if first is not None else []) + [_day(job.started_at) for job in jobs]
    day, today = min(starts), _day(now)
    while day <= today:
        if watched_enough(day, watched.get(day, 0), now):
            values["print_jobs"][day] = values["print_hours"][day] = 0.0
        day += timedelta(days=1)
    hours: Dict[date, float] = defaultdict(float)
    grams: Dict[date, float] = defaultdict(float)
    for job in jobs:
        length = job_end(job, now) - job.started_at
        if length < MIN_JOB:
            continue
        day = _day(job.started_at)
        values["print_jobs"][day] = values["print_jobs"].get(day, 0.0) + 1
        hours[day] += length.total_seconds() / 3600
        if job.filament_g is not None:
            grams[day] += job.filament_g
    for day, value in hours.items():
        values["print_hours"][day] = round(value, 2)
    values["print_filament"] = {day: round(value, 1) for day, value in grams.items()}
    return values


def write_daily() -> int:
    """Write the daily values to the main database; returns the number of changed entries."""
    return write_daily_values(DAILY_TYPES, daily_values())


# Following the printer

def _connect(conf: Dict[str, str]) -> Optional[Link]:
    link = Link(conf)
    try:
        link.start()
    except (Unreachable, OSError, ssl.SSLError) as error:
        link.stop()
        log.debug("Printer: %s", error)
        return None
    return link


def run_forever() -> None:
    """Record the printer every POLL seconds. Does nothing until it was set up."""
    printer_db_manager.create_tables()
    printer_db_manager.add_missing_columns()
    link: Optional[Link] = None
    searched_at = 0.0
    switched_off = False
    written_day = None
    said = None
    while True:
        try:
            conf = load_config()
            link_state["configured"] = conf is not None
            if conf is None:
                time.sleep(POLL)
                continue
            now = _now()
            serial = conf["serial"]
            if link is not None and (link.ended or link.conf != conf
                                     or (link.received_at or link.started_at) < now - FRESH):
                if link.refused:
                    log.warning("Printer: login refused (%s); is the access code still right?", link.refused)
                link.stop()
                link = None
            if link is None:
                link = _connect(conf)
                if link is not None:
                    switched_off = False
                elif time.time() - searched_at > SEARCH_EVERY:
                    searched_at = time.time()
                    host = find_host(serial, conf["host"])
                    if host and host != conf["host"]:
                        log.info("Printer: now at %s", host)
                        save_config({**conf, "host": host})
                        continue
                    switched_off = host is None and network_up(conf["host"])
            changed = False
            report, used, received, info = link.snapshot() if link is not None else ({}, set(), None, {})
            if received is not None and now - received <= FRESH:
                changed = process(serial, report, now, used, info)
                mark_watched(now)
                state = "connected"
            elif link is None and switched_off:
                changed = close_lost_job(serial, now)
                mark_watched(now)   # a printer that is off prints nothing
                state = "switched off"
            else:
                forget_watch_mark()
                state = "connecting" if link is not None else "not reachable"
            link_state.update(connected=state == "connected", switched_off=state == "switched off")
            if state != said and state != "connecting":
                log.info("Printer %s: %s", redact(serial), state)
                said = state
            today = _day(now)
            if changed or (state in ("connected", "switched off") and written_day != today):
                entries = write_daily()
                if entries:
                    log.info("Printer: %d daily values changed", entries)
                written_day = today
        except Exception:
            log.exception("Printer: recording failed")
        time.sleep(POLL)


# Command line

def read_once(conf: Dict[str, str], wait: float = 6.0) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    link = _connect(conf)
    if link is None:
        raise Unreachable(f"the printer does not answer at {conf['host']}")
    try:
        end = time.time() + wait
        while time.time() < end and not (link.received_at and link.info) and not link.ended:
            time.sleep(0.2)
        if link.refused:
            raise Unreachable(f"login refused ({link.refused}): wrong access code?")
        report, _, received, info = link.snapshot()
        if received is None:
            raise Unreachable("connected, but the printer sent no status")
        return report, info
    finally:
        link.stop()


def summary(report: Dict[str, Any], info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The status in plain values (also what the API returns)."""
    remaining = _remaining_s(report)
    units = (report.get("ams") or {}).get("ams") or []
    active = _state(report) in ACTIVE
    return {
        "model": model_name(info or {}),
        "state": _state(report) or None,
        "job": _name(report) if active or _state(report) in RESULTS else None,
        "percent": _whole(report.get("mc_percent")) if active else None,
        "remaining_minutes": remaining // 60 if remaining and active else None,
        "layer": _whole(report.get("layer_num")) if active else None,
        "layers_total": _whole(report.get("total_layer_num")) if active else None,
        "nozzle_temp": _number(report.get("nozzle_temper")),
        "bed_temp": _number(report.get("bed_temper")),
        "chamber_temp": chamber_temperature(report),
        "ams_humidity": _number(units[0].get("humidity_raw")) if units else None,
        "ams_temp": _number(units[0].get("temp")) if units else None,
        "wifi_signal": report.get("wifi_signal") or None,
        "print_error": _whole(report.get("print_error")) or None,
        "spools": [{k: tray[k] for k in ("ams", "slot", "material", "name", "color", "remain")}
                   | {"printing": index == _tray_now(report) and active}
                   for index, tray in sorted(trays(report).items())],
    }


def _studio_printers() -> Dict[str, str]:
    """serial -> access code, from the settings of Bambu Studio on this PC."""
    found: Dict[str, str] = {}
    for path in (Path.home() / ".var/app/com.bambulab.BambuStudio/config/BambuStudio/BambuStudio.conf",
                 Path.home() / ".config/BambuStudio/BambuStudio.conf"):
        try:
            text = path.read_text()
            data = json.loads(text[:text.rfind("}") + 1])  # a checksum line follows the JSON
        except (OSError, ValueError):
            continue
        found.update({k: v for k, v in (data.get("access_code") or {}).items() if isinstance(v, str) and v})
    return found


def _studio_ca() -> Optional[str]:
    for pattern in ("/var/lib/flatpak/app/com.bambulab.BambuStudio/*/*/*/files/share/BambuStudio/cert/printer.cer",
                    str(Path.home() / ".local/share/flatpak/app/com.bambulab.BambuStudio/*/*/*/files/share/BambuStudio/cert/printer.cer"),
                    "/usr/share/BambuStudio/cert/printer.cer", "/opt/*/share/BambuStudio/cert/printer.cer"):
        for path in sorted(glob.glob(pattern)):
            return path
    return None


def setup(host: str, from_studio: bool, ca: Optional[str]) -> int:
    ca_file = Path(settings.bambu.ca_file)
    source = ca or (None if ca_file.exists() else _studio_ca())
    if source:
        ca_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, ca_file)
        print(f"Bambu Lab's certificate authorities copied to {ca_file}")
    elif not ca_file.exists():
        print("Bambu Lab's certificate file (printer.cer of Bambu Studio) was not found; give it with --ca")
        return 1
    serial = cert_serial(host)
    if serial is None:
        print(f"No Bambu printer answers at {host}")
        return 1
    print(f"Printer {redact(serial)} answers at {host}")
    code = _studio_printers().get(serial) if from_studio else None
    if from_studio and not code:
        print("Bambu Studio has no access code for this printer")
        return 1
    if not code:
        code = getpass.getpass("LAN access code (on the printer's screen, not shown here): ").strip()
    conf = {"host": host, "serial": serial, "access_code": code}
    try:
        report, info = read_once(conf)
    except Unreachable as error:
        print(f"Not saved: {error}")
        return 1
    print(f"Saved to {save_config(conf)} (mode 0600)")
    print(f"{model_name(info) or 'Printer'}: {_state(report) or 'no state'}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Bambu Lab 3D printer over the local network (reading only)")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("status", help="print what the printer reports (default)")
    sub.add_parser("watch", help="follow the printer in the foreground and record its jobs")
    p = sub.add_parser("setup", help="save the printer's address, serial number and access code")
    p.add_argument("--host", required=True)
    p.add_argument("--from-studio", action="store_true", help="take the access code from Bambu Studio's settings")
    p.add_argument("--ca", help="Bambu Lab's certificate file (printer.cer of Bambu Studio)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if args.command == "setup":
        return setup(args.host, args.from_studio, args.ca)
    if args.command == "watch":
        run_forever()
        return 0
    conf = load_config()
    if conf is None:
        print("No printer set up (python -m ippolit.collectors.bambu setup --host ADDRESS)")
        return 1
    try:
        report, info = read_once(conf)
    except Unreachable as error:
        print(error)
        return 1
    print(json.dumps(summary(report, info), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
