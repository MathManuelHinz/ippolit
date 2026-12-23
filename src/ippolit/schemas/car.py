"""Schemas for the car API (Pleos Vehicle Data API, read-only)."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class CarReadingRead(BaseModel):
    """One hourly poll: what the car last reported (times in UTC)."""

    model_config = ConfigDict(from_attributes=True)

    polled_at: datetime
    reported_at: Optional[datetime] = Field(None, description="When the car sent these values")
    state_of_charge: Optional[float] = Field(None, description="Battery level in %")
    plugin: Optional[str] = Field(None, description="connected, disconnected or invalid")
    charge_status: Optional[str] = None
    charging: Optional[bool] = None
    remain_time: Optional[int] = Field(None, description="Minutes until the target charge")
    odometer: Optional[float] = Field(None, description="km")


class CarReadings(BaseModel):
    readings: List[CarReadingRead]


class CarTripRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    started_at: datetime = Field(..., description="UTC")
    duration_s: Optional[float] = None
    distance_km: Optional[float] = None
    odometer_start: Optional[float] = None
    odometer_end: Optional[float] = None


class CarTrips(BaseModel):
    trips: List[CarTripRead]


class CarStatus(BaseModel):
    collecting: bool = Field(..., description="Whether the credentials file exists (the API polls hourly)")
    latest: Optional[CarReadingRead] = None
    last_trip: Optional[CarTripRead] = None
