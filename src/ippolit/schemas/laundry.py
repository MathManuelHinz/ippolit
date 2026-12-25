"""Schemas for the laundry (Miele washer and dryer) API."""

from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LaundryRunRead(BaseModel):
    """One program run of a machine (times in UTC)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    device: str = Field(..., description="washer or dryer")
    started_at: datetime
    ended_at: Optional[datetime] = Field(None, description="None while the program runs")
    duration_minutes: Optional[float] = None
    program: Optional[str] = None
    program_type: Optional[str] = None
    temperature: Optional[float] = Field(None, description="°C (washer)")
    spin_speed: Optional[int] = Field(None, description="rpm (washer)")
    drying_step: Optional[str] = Field(None, description="Drying level (dryer)")
    energy_kwh: Optional[float] = None
    water_l: Optional[float] = None
    end_status: Optional[str] = None
    manual: bool = Field(False, description="Recorded by hand, not reported by Miele")

    @field_validator("manual", mode="before")
    @classmethod
    def _no_manual_is_false(cls, value: object) -> bool:
        """Runs written before the column existed read as None (see LaundryRun.manual)."""
        return bool(value)


class LaundryRuns(BaseModel):
    runs: List[LaundryRunRead]


class LaundryDevice(BaseModel):
    """Current state of a machine, as last reported."""

    device_id: str
    device: str
    model: Optional[str] = None
    status: Optional[str] = None
    program: Optional[str] = None
    phase: Optional[str] = None
    remaining_minutes: Optional[int] = Field(None, description="As the machine reported it at received_at")
    door_open: Optional[bool] = None
    estimated_end: Optional[datetime] = Field(
        None, description="When the running program should end: received_at + the remaining time, "
        "local time with its UTC offset (e.g. 2026-12-25T16:40:00+01:00). None unless a program is "
        "running with time left (not while paused). Counted from the report, not from now")
    received_at: datetime = Field(..., description="UTC")
    stale: bool = Field(False, description="The report is over 5 minutes old (the machine stopped "
                        "answering), so status and estimated_end may be out of date")


class LaundryDevices(BaseModel):
    watching: bool = Field(..., description="Whether the API follows the machines")
    devices: List[LaundryDevice]


class LaundryManualRuns(BaseModel):
    """Program runs the user did while Miele's cloud was unreachable, so only the count
    is known. They are stored as runs without a program, energy or water figure."""

    device: str = Field(..., description="washer or dryer", pattern="^(washer|dryer)$")
    day: date = Field(..., description="The day the runs belong to (a day starts at 04:00)")
    count: int = Field(..., ge=1, le=12, description="How many runs to add to that day")


class LaundryManualRunsWritten(BaseModel):
    added: int
    device: str
    day: date
    daily_values_changed: int = Field(
        ..., description="Entries the daily values of the main database changed by")
