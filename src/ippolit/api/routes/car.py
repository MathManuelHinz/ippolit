"""API routes for the car: hourly battery readings and trips from car.db (read-only).

The daily values (car_distance, car_battery, car_charged) are in the main database
and available through the entries API like every other data type.
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Query

from ...config import settings
from ...database import car_db_manager
from ...models import CarReading, CarTrip
from ...schemas.car import CarReadingRead, CarReadings, CarStatus, CarTripRead, CarTrips

router = APIRouter(prefix="/car", tags=["Car"])


def _since(days: int) -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)


@router.get("/status", response_model=CarStatus)
async def get_status() -> CarStatus:
    """The newest reading and the last trip."""
    with car_db_manager.session_factory() as db:
        latest = db.query(CarReading).order_by(CarReading.polled_at.desc()).first()
        trip = db.query(CarTrip).order_by(CarTrip.started_at.desc()).first()
        return CarStatus(
            collecting=settings.pleos.credentials_file.exists(),
            latest=CarReadingRead.model_validate(latest) if latest else None,
            last_trip=CarTripRead.model_validate(trip) if trip else None,
        )


@router.get("/readings", response_model=CarReadings)
async def get_readings(
    days: int = Query(30, ge=0, description="Only polls of the last days (0 = all)"),
    changes_only: bool = Query(True, description="Only polls with a new report of the car (polls repeat the last report)"),
) -> CarReadings:
    """Hourly polls, oldest first."""
    with car_db_manager.session_factory() as db:
        query = db.query(CarReading)
        if days:
            query = query.filter(CarReading.polled_at >= _since(days))
        result, last = [], object()
        for reading in query.order_by(CarReading.polled_at):
            key = (reading.reported_at, reading.state_of_charge, reading.plugin, reading.charge_status, reading.odometer)
            if changes_only and key == last:
                continue
            last = key
            result.append(CarReadingRead.model_validate(reading))
    return CarReadings(readings=result)


@router.get("/trips", response_model=CarTrips)
async def get_trips(days: int = Query(30, ge=0, description="Only trips of the last days (0 = all)")) -> CarTrips:
    """Trips, newest first."""
    with car_db_manager.session_factory() as db:
        query = db.query(CarTrip)
        if days:
            query = query.filter(CarTrip.started_at >= _since(days))
        return CarTrips(trips=[CarTripRead.model_validate(t) for t in query.order_by(CarTrip.started_at.desc())])
