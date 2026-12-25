"""
Miele appliances (washer, dryer) through the official Miele 3rd Party API (cloud).

The API only knows the current state of a machine, not past runs. So while the
API runs, a thread follows the machines through the event stream of the Miele
API and records every program run in the laundry database (settings.miele.url),
together with each change of status, program and phase. From the runs it writes
daily values to the main database: washer_runs, dryer_runs and laundry_energy
(kWh, only if the machines report their consumption).

Setup:
1. Register on https://developer.miele.com/get-involved ("Get involved") and save
   the client ID and secret as miele_cred.json: {"client_id": "...", "client_secret": "..."}
2. Log in once in the browser with the Miele account (choose the appliances to share):
     python -m ippolit.collectors.miele --login
   The token is kept in settings.miele.token_file and refreshed automatically.
3. Print what the appliances report:      python -m ippolit.collectors.miele
   Follow them in the foreground instead: python -m ippolit.collectors.miele --watch
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import threading
import time
import webbrowser
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, Iterator, List, Optional, Tuple
from urllib.parse import parse_qs, urlencode, urlparse

import requests
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..day import DAY_START, day_of_utc, day_start_utc
from ..database import laundry_db_manager
from ..models import DataKind, LaundryRun, LaundryState, LaundryWatch
from . import miele_local
from .daily import write_daily_values

log = logging.getLogger("ippolit.miele")

AUTH_URL = "https://auth.domestic.miele-iot.com/partner/realms/mcs/protocol/openid-connect/auth"
TOKEN_URL = "https://auth.domestic.miele-iot.com/partner/realms/mcs/protocol/openid-connect/token"
API = "https://api.mcs3.miele.com/v1"
SCOPE = "openid mcs_thirdparty_read"  # read only, no starting programs
USER_AGENT = "ippolit/0.1 (personal use)"
TIMEOUT = 30
# Refresh this long before the access token runs out
EXPIRY_MARGIN = 60
# The event stream sends a ping regularly; without any data for this long it is opened again
STREAM_TIMEOUT = 300
RECONNECT_MIN, RECONNECT_MAX = 10, 600
LOGIN_RETRY = 3600

# Status values (state.status.value_raw) of the Miele API
RUNNING, PAUSE, END_PROGRAMMED, RINSE_HOLD, NOT_CONNECTED = 5, 6, 7, 11, 255
ACTIVE = {RUNNING, PAUSE, RINSE_HOLD}
NO_TEMPERATURE = -32768
DEVICE_KINDS = {1: "washer", 2: "dryer"}

# Shorter runs (e.g. started by mistake and cancelled) are not counted
MIN_RUN = timedelta(minutes=5)
# Without an update for this long, the end of a run is estimated from its remaining time
STALE = timedelta(minutes=5)
# A gap between two reports longer than this does not count as watched time (the stream was
# down); the Miele stream pings well inside STREAM_TIMEOUT, so a healthy gap is much shorter.
WATCH_GAP = timedelta(seconds=STREAM_TIMEOUT)
# A day counts as watched, and so may be written as 0 runs, only with at least this much
# cover. For a day still running, half of the time elapsed since 04:00 is enough.
WATCH_FULL_DAY = timedelta(hours=12)
# Below this much cover a day is never called watched, so the first minutes after 04:00 do
# not write a 0 that a failing connection would then leave standing all day.
WATCH_MINIMUM = timedelta(minutes=30)

# Runs the user recorded by hand: spread over the afternoon, because the real time is unknown
MANUAL_FIRST_HOUR = 12
MANUAL_SPACING = timedelta(hours=1)
MANUAL_LENGTH = timedelta(minutes=55)
MANUAL_MAX_PER_DAY = 12
MANUAL_PROGRAM = "(recorded by hand)"

# Local network: how often an appliance is read, how long a local report keeps the cloud's
# report of the same machine out, and how often a silent appliance is searched for
LOCAL_POLL = 30
LOCAL_FRESH = timedelta(minutes=5)
LOCAL_SEARCH_EVERY = 600

DAILY_TYPES = {
    "washer_runs": (DataKind.SCALAR, "Program runs of the washing machine", "runs"),
    "dryer_runs": (DataKind.SCALAR, "Program runs of the tumble dryer", "runs"),
    "laundry_energy": (DataKind.SCALAR, "Energy used by washer and dryer", "kWh"),
}

# Latest report of each machine (device ID -> {"received_at", "device"}), for the API
current: Dict[str, Dict[str, Any]] = {}
# device id -> when it was last read over the local network
local_seen: Dict[str, datetime] = {}
# The cloud thread and the local thread both record; one at a time
_process_lock = threading.RLock()

_token_lock = threading.Lock()


class LoginRequired(Exception):
    """There is no valid Miele login; run with --login."""


# Login and requests

def _credentials() -> Dict[str, str]:
    return json.loads(settings.miele.credentials_file.read_text())


def _redirect_uri() -> str:
    return f"http://localhost:{settings.miele.redirect_port}/callback"


def _save_token(token: Dict[str, Any]) -> None:
    token["expires_at"] = time.time() + float(token.get("expires_in", 0))
    path = settings.miele.token_file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(token))
    os.chmod(path, 0o600)


def _token_request(**fields: str) -> Dict[str, Any]:
    credentials = _credentials()
    response = requests.post(TOKEN_URL, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, data={
        "client_id": credentials["client_id"], "client_secret": credentials["client_secret"], **fields,
    })
    if response.status_code in (400, 401):
        raise LoginRequired(f"Miele login needed ({response.status_code}: {response.text[:200]})")
    response.raise_for_status()
    return response.json()


def login() -> None:
    """Authorization code flow: the browser logs in, a local web server receives the code."""
    state = secrets.token_urlsafe(16)
    result: Dict[str, str] = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            result.update(query)
            ok = query.get("state") == state and "code" in query
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("Miele login done, this tab can be closed.".encode() if ok
                             else f"Miele login failed: {query}".encode())

        def log_message(self, *args: Any) -> None:
            pass

    server = HTTPServer(("localhost", settings.miele.redirect_port), Callback)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    url = AUTH_URL + "?" + urlencode({
        "client_id": _credentials()["client_id"], "response_type": "code",
        "redirect_uri": _redirect_uri(), "scope": SCOPE, "state": state,
    })
    print(f"Log in with the Miele account in the browser (opens by itself, otherwise open):\n{url}\n")
    webbrowser.open(url)
    thread.join()
    server.server_close()
    if result.get("state") != state or "code" not in result:
        raise LoginRequired(f"Login was not completed: {result}")
    _save_token(_token_request(grant_type="authorization_code", code=result["code"],
                               redirect_uri=_redirect_uri()))
    print(f"Logged in, token saved to {settings.miele.token_file}")


def _token() -> Dict[str, Any]:
    """The stored token, refreshed if it runs out soon."""
    with _token_lock:
        path = settings.miele.token_file
        if not path.exists():
            raise LoginRequired("No Miele login yet")
        token = json.loads(path.read_text())
        if time.time() > token.get("expires_at", 0) - EXPIRY_MARGIN:
            if not token.get("refresh_token"):
                raise LoginRequired("Miele login expired")
            refreshed = _token_request(grant_type="refresh_token", refresh_token=token["refresh_token"])
            refreshed.setdefault("refresh_token", token["refresh_token"])
            _save_token(refreshed)
            token = refreshed
        return token


def access_token() -> str:
    """A valid access token, refreshed if needed."""
    return _token()["access_token"]


def _headers(token: str, accept: str = "application/json") -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Accept": accept, "User-Agent": USER_AGENT,
            "Accept-Language": settings.miele.language}


def get(path: str, **params: Any) -> Any:
    """GET on the Miele API with the current token."""
    response = requests.get(f"{API}{path}", params=params, timeout=TIMEOUT, headers=_headers(access_token()))
    if response.status_code == 401:
        raise LoginRequired("Miele refused the token")
    response.raise_for_status()
    return response.json()


def devices() -> Dict[str, Any]:
    """All shared appliances by device ID (fabrication number), each with ident and state."""
    return get("/devices", language=settings.miele.language)


def events(token: str) -> Iterator[Tuple[str, str]]:
    """(event, data) of the server-sent event stream of all machines ('devices' with the
    full state of all machines on every change, 'actions', 'ping')."""
    with requests.get(f"{API}/devices/all/events", params={"language": settings.miele.language},
                      headers=_headers(token, "text/event-stream"), stream=True,
                      timeout=(TIMEOUT, STREAM_TIMEOUT)) as response:
        if response.status_code == 401:
            raise LoginRequired("Miele refused the token")
        response.raise_for_status()
        event, data = "", []
        # chunk_size=None: hand on what arrives instead of waiting for a full buffer
        for raw in response.iter_lines(chunk_size=None):
            line = raw.decode("utf-8")
            if not line:
                if data:
                    yield event or "message", "\n".join(data)
                event, data = "", []
            elif not line.startswith(":"):
                field, _, value = line.partition(":")
                value = value[1:] if value.startswith(" ") else value
                if field == "event":
                    event = value
                elif field == "data":
                    data.append(value)


# Reading the state of a machine

def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _day(utc: datetime) -> date:
    """Local day of a naive UTC time, starting at 04:00 (ippolit.day)."""
    return day_of_utc(utc)


def field_text(field: Any) -> Optional[str]:
    """value_localized of a state field, None if empty."""
    return (field or {}).get("value_localized") or None if isinstance(field, dict) else None


def hours_minutes_seconds(hours_minutes: Any) -> Optional[int]:
    """[hours, minutes] as seconds."""
    if isinstance(hours_minutes, list) and len(hours_minutes) == 2 and None not in hours_minutes:
        return hours_minutes[0] * 3600 + hours_minutes[1] * 60
    return None


def estimated_end(status: Any, remaining_seconds: Optional[int],
                  received_at: datetime) -> Optional[datetime]:
    """When a running program should end: the remaining time the machine reported, counted
    from when that report was received (naive UTC), as an aware time in the local zone.

    None unless the program is running (or holds before the last rinse) with time left: a
    paused program does not count down, and a finished or switched-off machine has no end.
    It is counted from the report, never from now, so an old report gives an end in the past
    rather than one that keeps moving; see `report_is_stale`."""
    if status not in (RUNNING, RINSE_HOLD) or not remaining_seconds:
        return None
    end = received_at.replace(tzinfo=timezone.utc) + timedelta(seconds=remaining_seconds)
    return end.astimezone().replace(microsecond=0)


def report_is_stale(received_at: datetime, now: Optional[datetime] = None) -> bool:
    """Whether the last report of a machine (naive UTC) is older than STALE. The machines are
    read every LOCAL_POLL seconds, so an older one means the machine stopped answering."""
    return (now or _now()) - received_at > STALE


def device_kind(device: Dict[str, Any]) -> str:
    device_type = (device.get("ident") or {}).get("type") or {}
    return DEVICE_KINDS.get(device_type.get("value_raw")) or device_type.get("value_localized") or "unknown"


def _temperature(state: Dict[str, Any]) -> Optional[float]:
    for target in state.get("targetTemperature") or []:
        raw = target.get("value_raw")
        if raw is not None and raw != NO_TEMPERATURE:
            localized = target.get("value_localized")
            return float(localized) if isinstance(localized, (int, float)) else raw / 100
    return None


def _consumption(state: Dict[str, Any]) -> Tuple[Optional[float], Optional[float]]:
    """Energy (kWh) and water (l) used by the current program, if the machine reports them."""
    eco = state.get("ecoFeedback") or {}
    energy = eco.get("currentEnergyConsumption") or {}
    water = eco.get("currentWaterConsumption") or {}
    kwh = energy.get("value")
    if kwh is not None and str(energy.get("unit", "")).lower() == "wh":
        kwh = kwh / 1000
    return kwh, water.get("value")


# Recording runs

def _store_state(db: Session, device_id: str, device: Dict[str, Any], now: datetime) -> None:
    """Store the state if status, program or phase changed since the last stored one."""
    state = device.get("state") or {}
    values = dict(
        status=(state.get("status") or {}).get("value_raw"), status_text=field_text(state.get("status")),
        program=field_text(state.get("ProgramID")), phase=field_text(state.get("programPhase")),
    )
    last = (db.query(LaundryState).filter(LaundryState.device_id == device_id)
            .order_by(LaundryState.at.desc(), LaundryState.id.desc()).first())
    if last is None or any(getattr(last, k) != v for k, v in values.items()):
        db.add(LaundryState(device_id=device_id, at=now, raw=json.dumps(device), **values))


def _end_time(run: LaundryRun, now: datetime) -> datetime:
    """When the run ended: now, or (if nothing came for a while, e.g. ippolit was not
    running) the last update plus the remaining time reported then."""
    if now - run.last_seen_at <= STALE:
        return now
    return min(now, run.last_seen_at + timedelta(seconds=run.remaining_s or 0))


def _update_run(run: LaundryRun, state: Dict[str, Any], now: datetime) -> bool:
    """Take over what the machine reports about the running program; True if the
    consumption changed."""
    run.last_seen_at = now
    run.program = field_text(state.get("ProgramID")) or run.program
    run.program_type = field_text(state.get("programType")) or run.program_type
    run.temperature = _temperature(state) or run.temperature
    run.spin_speed = (state.get("spinningSpeed") or {}).get("value_raw") or run.spin_speed
    run.drying_step = field_text(state.get("dryingStep")) or run.drying_step
    remaining = hours_minutes_seconds(state.get("remainingTime"))
    if remaining:
        run.remaining_s = remaining
    return _update_consumption(run, state)


def _update_consumption(run: LaundryRun, state: Dict[str, Any]) -> bool:
    kwh, litres = _consumption(state)
    changed = False
    # The values count up during the program; at the end some machines report 0 again
    if kwh is not None and kwh > (run.energy_kwh or 0):
        run.energy_kwh, changed = kwh, True
    if litres is not None and litres > (run.water_l or 0):
        run.water_l, changed = litres, True
    return changed


def _track_run(db: Session, device_id: str, device: Dict[str, Any], now: datetime) -> bool:
    """Start, update or end the run of a machine; True if a run started or ended or
    its consumption changed (so the daily values change)."""
    state = device.get("state") or {}
    status = (state.get("status") or {}).get("value_raw")
    if status is None or status == NOT_CONNECTED:
        return False  # nothing known; an open run stays open
    run = (db.query(LaundryRun).filter(LaundryRun.device_id == device_id, LaundryRun.finished.is_(False))
           .order_by(LaundryRun.started_at.desc()).first())
    if status in ACTIVE:
        changed = False
        if run is not None and run.ended_at is not None:
            run.finished, run = True, None  # a new program right after the end of one
        if run is None:
            elapsed = hours_minutes_seconds(state.get("elapsedTime")) or 0
            run = LaundryRun(device_id=device_id, device=device_kind(device),
                             started_at=(now - timedelta(seconds=elapsed)).replace(microsecond=0),
                             last_seen_at=now, finished=False)
            db.add(run)
            changed = True
            log.info("%s started %s", run.device, field_text(state.get("ProgramID")) or "a program")
        return _update_run(run, state, now) or changed
    if run is None:
        return False
    changed = _update_consumption(run, state)
    if run.ended_at is None:
        run.ended_at = _end_time(run, now)
        run.end_status = field_text(state.get("status"))
        changed = True
        log.info("%s ended %s: %s", run.device, run.program or "a program", run.end_status)
    if status != END_PROGRAMMED:
        run.finished = True  # left the end state (door opened, switched off, ...)
    return changed


def process(devices_by_id: Dict[str, Any], now: Optional[datetime] = None,
            source: str = "cloud") -> bool:
    """Record a report of all machines; True if the daily values may have changed.

    A machine that is read over the local network is recorded from there only: what the
    cloud says about it at the same time is left out, so that two reporters with different
    wording do not take turns writing its states."""
    now = now or _now()
    changed = False
    with _process_lock, laundry_db_manager.session_factory() as db:
        for device_id, device in devices_by_id.items():
            if not isinstance(device, dict):
                continue
            if source == "local":
                local_seen[device_id] = now
            elif now - local_seen.get(device_id, datetime.min) <= LOCAL_FRESH:
                continue
            current[device_id] = {"received_at": now, "device": device}
            _store_state(db, device_id, device, now)
            changed = _track_run(db, device_id, device, now) or changed
        db.commit()
    return changed


# Reading the machines over the local network (no cloud)

# Texts for codes the cloud did not name while ippolit was watching
STATUS_TEXT = {1: "Off", 2: "On", 3: "Programme selected", 4: "Waiting to start", 5: "In use",
               6: "Pause", 7: "Finished", 8: "Fault", 9: "Programme interrupted", 10: "Idle",
               11: "Rinse hold", 12: "Service", 13: "Superfreezing", 14: "Supercooling",
               15: "Superheating", 255: "Not connected"}
# The cloud's name of a state field -> the local API's name
LOCAL_FIELDS = {"status": "Status", "ProgramID": "ProgramID", "programType": "ProgramType",
                "programPhase": "ProgramPhase", "dryingStep": "DryingStep"}


def learned_names() -> Dict[Tuple[str, str, int], str]:
    """(device, field, code) -> text, from the states the cloud reported in the past. The
    local API only sends codes; the cloud sent each code together with its text."""
    names: Dict[Tuple[str, str, int], str] = {}
    with laundry_db_manager.session_factory() as db:
        for device_id, raw in db.query(LaundryState.device_id, LaundryState.raw):
            try:
                device = json.loads(raw) or {}
            except (TypeError, ValueError):
                continue
            if device.get("source") == "local":
                continue        # its texts were made here, not by the cloud
            state = device.get("state") or {}
            for field in LOCAL_FIELDS:
                value = state.get(field)
                # An empty text is learned too: the cloud had no word for that code either
                if isinstance(value, dict) and value.get("value_raw") is not None \
                        and value.get("value_localized") is not None:
                    names.setdefault((device_id, field, value["value_raw"]), "")
                    if value["value_localized"]:
                        names[(device_id, field, value["value_raw"])] = value["value_localized"]
    return names


def local_device(device_id: str, ident: Dict[str, Any], state: Dict[str, Any],
                 names: Dict[Tuple[str, str, int], str]) -> Dict[str, Any]:
    """What the local API reports, in the shape of a device of the cloud API, so that runs
    are recorded by the same code. A code without a known text is kept as "program 12"."""
    def field(name: str, unnamed: str = "") -> Dict[str, Any]:
        raw = state.get(LOCAL_FIELDS[name])
        if not isinstance(raw, int):
            return {"value_raw": None, "value_localized": ""}
        text = names.get((device_id, name, raw))
        if text is None and name == "status":
            text = STATUS_TEXT.get(raw)
        if text is None:
            text = f"{unnamed} {raw}" if unnamed and raw else ""
        return {"value_raw": raw, "value_localized": text}

    def temperatures(values: Any) -> List[Dict[str, Any]]:
        return [{"value_raw": v, "value_localized": None if v == NO_TEMPERATURE else v / 100,
                 "unit": "Celsius"} for v in values or [] if isinstance(v, int)]

    spin = state.get("SpinningSpeed")
    label = ident.get("DeviceIdentLabel") or {}
    return {
        "ident": {"type": {"value_raw": ident.get("DeviceType"), "value_localized": ""},
                  "deviceName": ident.get("DeviceName") or "",
                  "deviceIdentLabel": {"fabNumber": label.get("FabNumber"),
                                       "techType": label.get("TechType")}},
        "state": {
            "status": field("status"), "ProgramID": field("ProgramID", "program"),
            "programType": field("programType"), "programPhase": field("programPhase", "phase"),
            "dryingStep": field("dryingStep", "drying level"),
            "remainingTime": state.get("RemainingTime"), "elapsedTime": state.get("ElapsedTime"),
            "startTime": state.get("StartTime"),
            "targetTemperature": temperatures(state.get("TargetTemperature")),
            "spinningSpeed": {"value_raw": spin if isinstance(spin, int) else None},
            "signalFailure": state.get("SignalFailure"), "signalDoor": state.get("SignalDoor"),
            "ecoFeedback": None,       # the local API does not report consumption
        },
        "source": "local",
    }


_local_idents: Dict[str, Dict[str, Any]] = {}
_local_searched: Dict[str, float] = {}


def local_appliances(keys: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
    """name -> {"host", "fab"} of the appliances that took the local keys."""
    return {name: a for name, a in (keys.get("appliances") or {}).items()
            if isinstance(a, dict) and a.get("host") and a.get("fab")}


def _read_local(appliance: Dict[str, str], keys: Dict[str, Any]) -> Dict[str, Any]:
    """Ident (once) and State of one appliance; MieleLocalError if it does not answer."""
    host, fab = appliance["host"], appliance["fab"]
    gid, gkey = keys["group_id"], keys["group_key"]
    if fab not in _local_idents:
        _local_idents[fab] = miele_local.get(host, f"/Devices/{fab}/Ident/", gid, gkey, timeout=10)
    return miele_local.get(host, f"/Devices/{fab}/State/", gid, gkey, timeout=10)


def poll_local(names: Optional[Dict[Tuple[str, str, int], str]] = None,
               now: Optional[datetime] = None) -> Tuple[bool, Dict[str, str]]:
    """Read every local appliance once and record it. Returns (daily values may have changed,
    {kind: name} of the appliances that answered)."""
    keys = miele_local.load_keys()
    names = learned_names() if names is None else names
    changed, answered = False, {}
    for name, appliance in local_appliances(keys).items():
        fab = appliance["fab"]
        try:
            state = _read_local(appliance, keys)
        except miele_local.MieleLocalError as e:
            # Maybe the router gave it another address; look for it, but not on every round
            if time.time() - _local_searched.get(fab, 0) < LOCAL_SEARCH_EVERY:
                continue
            _local_searched[fab] = time.time()
            log.info("Laundry: %s does not answer at %s (%s), looking for it", name,
                     appliance["host"], e)
            host = miele_local.find_host(fab, appliance["host"], keys["group_id"], keys["group_key"])
            if host is None or host == appliance["host"]:
                continue
            log.info("Laundry: %s is now at %s", name, host)
            appliance["host"] = host
            miele_local.save_keys(keys)
            try:
                state = _read_local(appliance, keys)
            except miele_local.MieleLocalError:
                continue
        device = local_device(fab, _local_idents[fab], state, names)
        changed = process({fab: device}, now, source="local") or changed
        answered[device_kind(device)] = name
    return changed, answered


def run_local_forever() -> None:
    """Record the appliances that took local keys, every LOCAL_POLL seconds, without the
    cloud. Does nothing until there is a key file with at least one appliance in it."""
    laundry_db_manager.create_tables()
    names: Dict[Tuple[str, str, int], str] = {}
    names_at = 0.0
    written_day = None
    announced = False
    while True:
        try:
            if miele_local.keys_file().exists() and local_appliances(miele_local.load_keys()):
                if not announced:
                    log.info("Laundry: reading %s over the local network",
                             ", ".join(local_appliances(miele_local.load_keys())))
                    announced = True
                if time.time() - names_at > 3600:
                    names, names_at = learned_names(), time.time()
                changed, answered = poll_local(names)
                # "Nothing ran today" may only be said for both machines at once (one
                # watch time per day), so the time counts when both are read from here.
                if set(DEVICE_KINDS.values()) <= set(answered):
                    mark_watched()
                today = _day(_now())
                if changed or (answered and written_day != today):
                    entries = write_daily()
                    if entries:
                        log.info("Laundry: %d daily values changed", entries)
                    written_day = today
        except Exception:
            log.exception("Laundry: local reading failed")
        time.sleep(LOCAL_POLL)


# Daily values in the main database

def _local_day_start(day: date) -> datetime:
    """The naive UTC time at which `day` begins (04:00 local)."""
    return day_start_utc(day)


def watched_enough(day: date, seconds: int, now: datetime) -> bool:
    """Whether the collector saw enough of `day` to say "no laundry ran" instead of nothing.

    A whole day needs WATCH_FULL_DAY of cover; a day still running needs half of the time
    that has passed since it began, so that today is not written as 0 after a short
    connection late in the evening.
    """
    passed = min(timedelta(days=1), max(timedelta(), now - _local_day_start(day)))
    need = max(WATCH_MINIMUM, min(WATCH_FULL_DAY, passed / 2))
    return timedelta(seconds=seconds) >= need


# Connected time is counted between two reports; a longer gap is not counted (see WATCH_GAP).
_watch_mark: Optional[datetime] = None
_watch_carry = 0.0


def mark_watched(now: Optional[datetime] = None) -> None:
    """Note that the collector is connected right now (writes at most once a minute).

    The span between two reports is credited to the day of the later one; a span is at most
    WATCH_GAP, so a day can be off by that much at the 04:00 boundary, which no threshold here
    is fine enough to notice.
    """
    global _watch_mark, _watch_carry
    now = now or _now()
    with _process_lock:
        _mark_watched(now)


def _mark_watched(now: datetime) -> None:
    global _watch_mark, _watch_carry
    previous, _watch_mark = _watch_mark, now
    if previous is None or not (timedelta() <= now - previous <= WATCH_GAP):
        return                      # just connected, or the stream was away: nothing to credit
    _watch_carry += (now - previous).total_seconds()
    if _watch_carry < 60:
        return
    seconds, _watch_carry = int(_watch_carry), _watch_carry - int(_watch_carry)
    day = _day(now)
    with laundry_db_manager.session_factory() as db:
        row = db.get(LaundryWatch, day)
        if row is None:
            db.add(LaundryWatch(day=day, seconds=seconds))
        else:
            row.seconds = (row.seconds or 0) + seconds
        db.commit()


def forget_watch_mark() -> None:
    """Called when the stream is lost, so the time it was away is not counted as watched."""
    global _watch_mark, _watch_carry
    _watch_mark, _watch_carry = None, 0.0


def daily_values(now: Optional[datetime] = None) -> Dict[str, Dict[date, Any]]:
    """Runs per machine and energy per day, from the first day ippolit watched the machines on.

    Only days the collector really watched are filled with 0 (see LaundryWatch): a day it did
    not see stays unrecorded, because "Miele was unreachable" is not "no laundry ran". Days
    that do have runs are always counted, runs recorded by hand included.
    """
    now = now or _now()
    values: Dict[str, Dict[date, Any]] = {name: {} for name in DAILY_TYPES}
    with laundry_db_manager.session_factory() as db:
        first = db.query(func.min(LaundryState.at)).scalar()
        runs = db.query(LaundryRun).all()
        watched = {row.day: (row.seconds or 0) for row in db.query(LaundryWatch).all()}
    if first is None and not runs:
        return values
    starts = [_day(first)] if first is not None else []
    starts += [_day(run.started_at) for run in runs]
    day, today = min(starts), _day(now)
    while day <= today:
        if watched_enough(day, watched.get(day, 0), now):
            values["washer_runs"][day] = values["dryer_runs"][day] = 0.0
        day += timedelta(days=1)
    energy: Dict[date, float] = defaultdict(float)
    for run in runs:
        if (run.ended_at or now) - run.started_at < MIN_RUN:
            continue
        day = _day(run.started_at)
        name = f"{run.device}_runs"
        if name in values:
            values[name][day] = values[name].get(day, 0.0) + 1
        if run.energy_kwh is not None:
            energy[day] += run.energy_kwh
    values["laundry_energy"] = {day: round(kwh, 2) for day, kwh in energy.items()}
    return values


def write_daily() -> int:
    """Write the daily values to the main database; returns the number of changed entries."""
    return write_daily_values(DAILY_TYPES, daily_values())


# Runs recorded by hand

def manual_runs_on(db: Session, device: str, day: date) -> List[LaundryRun]:
    """The runs already recorded by hand for that machine and day, oldest first."""
    rows = db.query(LaundryRun).filter(LaundryRun.device_id == f"manual-{device}").all()
    return sorted((run for run in rows if _day(run.started_at) == day),
                  key=lambda run: run.started_at)


def add_manual_runs(device: str, day: date, count: int) -> int:
    """Record `count` program runs the user did on `day` but Miele never reported, because
    its cloud was unreachable. Returns how many runs were added.

    They are stored as ordinary runs (marked manual, without energy or program), so the
    daily values follow from them exactly as the recorded ones do. The times are made up:
    one run an hour from MANUAL_FIRST_HOUR, because only the count is known.
    """
    if device not in DEVICE_KINDS.values():
        raise ValueError(f"device must be one of {', '.join(sorted(DEVICE_KINDS.values()))}")
    if count < 1:
        raise ValueError("count must be at least 1")
    laundry_db_manager.create_tables()
    with laundry_db_manager.session_factory() as db:
        already = len(manual_runs_on(db, device, day))
        if already + count > MANUAL_MAX_PER_DAY:
            raise ValueError(f"at most {MANUAL_MAX_PER_DAY} runs a day can be recorded by hand "
                             f"for the {device}; {already} are already there")
        first = _local_day_start(day) - DAY_START + timedelta(hours=MANUAL_FIRST_HOUR)
        for i in range(already, already + count):
            started = first + i * MANUAL_SPACING
            db.add(LaundryRun(
                device_id=f"manual-{device}", device=device,
                started_at=started, ended_at=started + MANUAL_LENGTH,
                last_seen_at=started + MANUAL_LENGTH,
                program=MANUAL_PROGRAM, finished=True, manual=True,
            ))
        db.commit()
    return count


# Watching

def watch() -> None:
    """Follow the machines through the event stream until the stream ends or the access
    token runs out (the caller connects again)."""
    token = _token()
    changed = process(devices())
    written_day = None
    forget_watch_mark()          # the time before this connection was not watched
    mark_watched()
    for event, data in events(token["access_token"]):
        if event == "devices":
            changed = process(json.loads(data)) or changed
        mark_watched()
        today = _day(_now())
        if changed or written_day != today:
            entries = write_daily()
            if entries:
                log.info("Laundry: %d daily values changed", entries)
            changed, written_day = False, today
        if time.time() > token.get("expires_at", 0) - EXPIRY_MARGIN:
            return  # reconnect with a refreshed token


def run_forever() -> None:
    """watch() again and again; problems are logged, not raised."""
    if not settings.miele.credentials_file.exists() or not settings.miele.token_file.exists():
        log.info("No Miele login (%s, %s), laundry is not recorded",
                 settings.miele.credentials_file, settings.miele.token_file)
        return
    laundry_db_manager.create_tables()
    wait = RECONNECT_MIN
    while True:
        started = time.time()
        try:
            watch()
            if time.time() - started < RECONNECT_MIN:
                time.sleep(RECONNECT_MIN)  # the stream closed right away
            continue
        except LoginRequired as e:
            log.error("Laundry: %s; run python -m ippolit.collectors.miele --login", e)
            time.sleep(LOGIN_RETRY)
            continue
        except requests.RequestException as e:
            log.warning("Laundry: connection to Miele lost: %s", e)
        except Exception:
            log.exception("Laundry: watching failed")
        # Wait longer after quick failures, start over after a connection that lasted
        wait = RECONNECT_MIN if time.time() - started > RECONNECT_MAX else min(wait * 2, RECONNECT_MAX)
        time.sleep(wait)


def main() -> None:
    parser = argparse.ArgumentParser(description="Miele appliances through the Miele 3rd Party API")
    parser.add_argument("--login", action="store_true", help="log in with the Miele account in the browser")
    parser.add_argument("--watch", action="store_true", help="record runs in the foreground (the API does this itself)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if args.login:
        login()
    if args.watch:
        run_forever()
    else:
        print(json.dumps(devices(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
