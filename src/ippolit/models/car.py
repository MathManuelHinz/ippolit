"""Car models - battery and odometer readings and trips from the Pleos Vehicle Data API.

Like the timeseries tables, these live in a separate database (settings.pleos.url)
with their own declarative base and are created with create_all instead of Alembic.
All times are naive UTC.
"""

from __future__ import annotations

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, LargeBinary, MetaData, String, Text
from sqlalchemy.orm import DeclarativeBase

from .base import convention


class CarBase(DeclarativeBase):
    """Base class for all car models."""

    metadata = MetaData(naming_convention=convention)


class CarReading(CarBase):
    """One poll (hourly) of the battery and driving status, as last reported by the car."""

    __tablename__ = "car_readings"

    id = Column(Integer, primary_key=True, index=True)
    polled_at = Column(DateTime, unique=True, nullable=False, index=True)
    # When the car sent the values to the manufacturer (it reports by itself, e.g. after a drive)
    reported_at = Column(DateTime, nullable=True, index=True)
    state_of_charge = Column(Float, nullable=True)  # %
    plugin = Column(String(20), nullable=True)  # connected / disconnected / invalid
    charge_status = Column(String(30), nullable=True)  # notCharging, charging, fastCharging, ...
    charging = Column(Boolean, nullable=True)
    remain_time = Column(Integer, nullable=True)  # minutes until the target charge
    odometer = Column(Float, nullable=True)  # km
    odometer_reported_at = Column(DateTime, nullable=True)
    raw = Column(Text, nullable=False)  # both API responses as JSON


class CarTrip(CarBase):
    """One trip from the driving data of the API."""

    __tablename__ = "car_trips"

    id = Column(Integer, primary_key=True, index=True)
    started_at = Column(DateTime, unique=True, nullable=False, index=True)
    duration_s = Column(Float, nullable=True)
    distance_km = Column(Float, nullable=True)  # last minus first odometer sample
    odometer_start = Column(Float, nullable=True)
    odometer_end = Column(Float, nullable=True)
    # The whole trip of the API response (JSON, zlib compressed), so it can be parsed again later
    raw = Column(LargeBinary, nullable=False)
