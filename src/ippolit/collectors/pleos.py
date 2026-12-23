"""
Car data from the Pleos Vehicle Data API (Hyundai, Kia, Genesis in Europe).

Polls the battery and driving status hourly into the car database (settings.pleos.url),
imports the trips of the last days, and writes daily values to the main database:
car_distance (km driven), car_battery (battery level at the end of the day) and
car_charged (whether the car charged that day). The API returns what the car last
reported to the manufacturer; it does not wake the car.

Run once by hand: python -m ippolit.collectors.pleos
The API runs it every hour (settings.pleos.poll_interval) while it is up.
"""

from __future__ import annotations

import json
import logging
import time
import zlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from ..config import settings
from ..database import car_db_manager
from ..models import CarReading, CarTrip, DataKind
from .daily import write_daily_values

log = logging.getLogger("ippolit.pleos")

API = "https://api.pleos.ai/v1"
BRANDS = ("hyundai", "kia", "genesis")
TIMEOUT = 30
# The driving data API returns at most 7 days per request
TRIP_DAYS = 7
# Like a weighing, something before 04:00 counts for the previous day
DAY_START = timedelta(hours=4)
CHARGING_STATUSES = {"charging", "fastCharging", "wirelessCharging"}
# A rise of the battery level by this much between two reports also counts as charging
CHARGE_RISE = 2.0

DAILY_TYPES = {
    "car_distance": (DataKind.SCALAR, "Distance driven with the car", "km"),
    "car_battery": (DataKind.SCALAR, "Battery level of the car at the end of the day", "%"),
    "car_charged": (DataKind.BOOLEAN, "The car was charged", None),
}


class PleosError(Exception):
    """The API refused a request or returned an error."""


def _utc(text: Optional[str]) -> Optional[datetime]:
    """API timestamp ('2026-11-28T15:40:46Z', optionally with milliseconds) as naive UTC."""
    if not text:
        return None
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)


def _day(utc: datetime) -> date:
    """Local day of a naive UTC time, starting at 04:00."""
    return (utc.replace(tzinfo=timezone.utc).astimezone() - DAY_START).date()


class Pleos:
    """Client for the API of one car, authenticated with the personal key of its owner."""

    def __init__(self) -> None:
        credentials = json.loads(settings.pleos.credentials_file.read_text())
        self.client_id = credentials["client_id"]
        self.client_secret = credentials["client_secret"]
        self.brand = settings.pleos.brand
        self.token: Optional[str] = None
        self._login()
        self.vin = settings.pleos.vin or self._first_vin()

    def _login(self) -> None:
        """Get an access token; without a configured brand, the one the key belongs to."""
        for brand in [self.brand] if self.brand else BRANDS:
            response = requests.post(
                f"{API}/auth/personal-token", headers={"Brand": brand}, timeout=TIMEOUT,
                json={"clientId": self.client_id, "clientSecret": self.client_secret},
            )
            if response.ok:
                self.brand, self.token = brand, response.json()["data"]["accessToken"]
                return
        raise PleosError(f"Login failed ({response.status_code}): {response.text[:200]}")

    def get(self, path: str, **params: Any) -> Optional[Dict[str, Any]]:
        """The data of a GET request, None if the API has no data for it."""
        for attempt in range(2):
            response = requests.get(
                f"{API}{path}", params=params, timeout=TIMEOUT,
                headers={"Brand": self.brand, "Authorization": f"Bearer {self.token}"},
            )
            if response.status_code == 401 and attempt == 0:
                self._login()  # token expired
                continue
            break
        body = response.json() if response.content else {}
        if response.status_code == 404 and body.get("error", {}).get("code") == "4045":
            return None  # "No Data"
        if not response.ok:
            raise PleosError(f"{path}: {response.status_code} {json.dumps(body)[:200]}")
        return body.get("data")

    def _first_vin(self) -> str:
        vehicles = (self.get("/vehicles/consent") or {}).get("vehicles") or []
        if not vehicles:
            raise PleosError("No vehicle shared with this key")
        return vehicles[0]["vin"]


# Readings and trips

def poll(api: Pleos) -> CarReading:
    """Store the current battery and driving status."""
    battery = api.get(f"/vehicles/{api.vin}/batteries") or {}
    driving = api.get(f"/vehicles/{api.vin}/driving") or {}
    charge = battery.get("charge") or {}
    odometer = driving.get("odometer") or {}
    km = odometer.get("value")
    if km is not None:
        km = {"km": km, "meter": km / 1000, "mile": km * 1.609344, "feet": km * 0.0003048}.get(odometer.get("unit"))
    reading = CarReading(
        polled_at=datetime.now(timezone.utc).replace(tzinfo=None),
        reported_at=_utc(battery.get("timestamp")),
        state_of_charge=charge.get("stateOfCharge"),
        plugin=charge.get("plugin"),
        charge_status=charge.get("status"),
        charging=charge.get("charging"),
        remain_time=charge.get("remainTime"),
        odometer=round(km, 1) if km is not None else None,
        odometer_reported_at=_utc(driving.get("timestamp")),
        raw=json.dumps({"batteries": battery, "driving": driving}),
    )
    with car_db_manager.session_factory() as db:
        db.add(reading)
        db.commit()
        db.refresh(reading)
    return reading


def _parse_trip(trip: Dict[str, Any]) -> Dict[str, Any]:
    """Start, duration and distance of a trip of the driving data API."""
    odometer = [v for v in ((trip.get("odometer") or {}).get("value") or []) if v is not None]
    length = trip.get("tripLength")
    return {
        "started_at": _utc(trip.get("triggerStartTime")),
        "duration_s": length / 1000 if length is not None else None,
        "odometer_start": odometer[0] if odometer else None,
        "odometer_end": odometer[-1] if odometer else None,
        "distance_km": round(odometer[-1] - odometer[0], 1) if len(odometer) > 1 else None,
    }


def import_trips(api: Pleos, days: int = TRIP_DAYS) -> int:
    """Store the trips of the last `days` days that are not stored yet; returns how many."""
    today = datetime.now().date()
    data = api.get(f"/vehicles/{api.vin}/driving/data", zoneId="UTC",
                   startDate=(today - timedelta(days=days - 1)).strftime("%Y%m%d"),
                   endDate=today.strftime("%Y%m%d"))
    added = 0
    with car_db_manager.session_factory() as db:
        for trip in (data or {}).get("trips") or []:
            values = _parse_trip(trip)
            if values["started_at"] is None:
                continue
            if db.query(CarTrip.id).filter(CarTrip.started_at == values["started_at"]).first():
                continue
            db.add(CarTrip(raw=zlib.compress(json.dumps(trip).encode()), **values))
            added += 1
        db.commit()
    return added


# Daily values in the main database

@dataclass
class _Report:
    at: datetime
    soc: Optional[float]
    odometer: Optional[float]
    charging: bool


def daily_values() -> Dict[str, Dict[date, Any]]:
    """car_distance, car_battery and car_charged per day, from the first reading on."""
    with car_db_manager.session_factory() as db:
        readings = db.query(CarReading).order_by(CarReading.polled_at).all()
    # Each report of the car once (the hourly polls repeat it until the car reports again)
    reports: Dict[datetime, _Report] = {}
    for r in readings:
        at = r.reported_at or r.polled_at
        reports[at] = _Report(at, r.state_of_charge, r.odometer,
                              bool(r.charging) or r.charge_status in CHARGING_STATUSES)
    ordered = sorted(reports.values(), key=lambda r: r.at)
    if not ordered:
        return {name: {} for name in DAILY_TYPES}

    first_of_day: Dict[date, _Report] = {}
    last_of_day: Dict[date, _Report] = {}
    charged: Dict[date, bool] = {}
    previous: Optional[_Report] = None
    for report in ordered:
        day = _day(report.at)
        first_of_day.setdefault(day, report)
        last_of_day[day] = report
        rise = (previous is not None and report.soc is not None and previous.soc is not None
                and report.soc - previous.soc >= CHARGE_RISE)
        charged[day] = charged.get(day, False) or report.charging or rise
        previous = report

    values: Dict[str, Dict[date, Any]] = {name: {} for name in DAILY_TYPES}
    first, today = _day(ordered[0].at), _day(datetime.now(timezone.utc).replace(tzinfo=None))
    current: Optional[_Report] = None  # last report up to the end of the day
    day = first
    while day <= today:
        # Driven since the last report before the day (on the first day: since its first
        # one; with only one report that day, the distance is unknown)
        before = current or (first_of_day[day] if first_of_day[day] is not last_of_day[day] else None)
        current = last_of_day.get(day, current)
        if current.soc is not None:
            values["car_battery"][day] = current.soc
        values["car_charged"][day] = charged.get(day, False)
        if before is not None and before.odometer is not None and current.odometer is not None:
            values["car_distance"][day] = round(current.odometer - before.odometer, 1)
        day += timedelta(days=1)
    return values


def write_daily(values: Dict[str, Dict[date, Any]]) -> int:
    """Write the daily values to the main database; returns the number of changed entries."""
    return write_daily_values(DAILY_TYPES, values)


# Sync

def sync() -> Tuple[CarReading, int, int]:
    """Poll the car, import new trips and update the daily values."""
    car_db_manager.create_tables()
    api = Pleos()
    reading = poll(api)
    trips = import_trips(api)
    changed = write_daily(daily_values())
    log.info("Car: battery %s %% (reported %s), odometer %s km, %d new trips, %d daily values changed",
             reading.state_of_charge, reading.reported_at, reading.odometer, trips, changed)
    return reading, trips, changed


def run_forever() -> None:
    """sync() at start and every poll_interval seconds; problems are logged, not raised."""
    if not settings.pleos.credentials_file.exists():
        log.info("No %s, car data is not collected", settings.pleos.credentials_file)
        return
    while True:
        try:
            sync()
        except (requests.RequestException, PleosError) as e:
            log.warning("Car sync failed: %s", e)
        except Exception:
            log.exception("Car sync failed")
        time.sleep(settings.pleos.poll_interval)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    reading, trips, changed = sync()
    print(f"Battery {reading.state_of_charge} % ({reading.charge_status}, plug {reading.plugin}), "
          f"reported {reading.reported_at} UTC; odometer {reading.odometer} km; "
          f"{trips} new trips; {changed} daily values changed")


if __name__ == "__main__":
    main()
