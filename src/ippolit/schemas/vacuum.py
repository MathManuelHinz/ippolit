"""Schemas for the robot vacuum (MOVA) API."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class VacuumRunRead(BaseModel):
    """One cleaning run (times in UTC)."""

    id: int
    started_at: datetime
    ended_at: Optional[datetime] = Field(None, description="None while it cleans")
    duration_minutes: Optional[float] = Field(None, description="From start to end, with washing and charging in between")
    cleaning_minutes: Optional[float] = Field(None, description="What the robot itself counts as cleaning")
    area_m2: Optional[float] = None
    battery_start: Optional[int] = None
    battery_end: Optional[int] = None
    error: Optional[int] = None
    end_state: Optional[str] = Field(None, description="What the robot did when the run ended; 'not seen' if ippolit was away")
    counted: bool = Field(..., description="False for a start by mistake (under 2 min and under 1 m2)")


class VacuumRuns(BaseModel):
    runs: List[VacuumRunRead]


class VacuumStatus(BaseModel):
    """What the robot reported last."""

    configured: bool = Field(..., description="Whether a login was set up")
    connected: bool = Field(..., description="Whether the last question to the cloud was answered")
    problem: Optional[str] = Field(None, description="Why not, if not connected")
    received_at: Optional[datetime] = Field(None, description="UTC; None if nothing was heard since the API started")
    name: Optional[str] = None
    model: Optional[str] = None
    state: Optional[str] = None
    cleaning: bool = False
    battery: Optional[int] = None
    error: Optional[int] = None
    run_minutes: Optional[int] = None
    run_area_m2: Optional[int] = None
    total_runs: Optional[int] = Field(None, description="The robot's lifetime count of cleanings")
    total_hours: Optional[float] = None
    total_area_m2: Optional[int] = None
    main_brush_left: Optional[int] = Field(None, description="Percent of its life left")
    side_brush_left: Optional[int] = None
    filter_left: Optional[int] = None
