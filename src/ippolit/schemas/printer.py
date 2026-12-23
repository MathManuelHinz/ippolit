"""Schemas for the 3D printer (Bambu Lab) API."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class PrintFilament(BaseModel):
    """A spool a job printed from."""

    ams: Optional[int] = Field(None, description="AMS unit, 1-based; None for the external spool")
    slot: Optional[int] = Field(None, description="Slot of the AMS, 1-based")
    material: Optional[str] = None
    name: Optional[str] = None
    color: Optional[str] = Field(None, description="RRGGBB")
    grams: Optional[float] = Field(None, description="Estimate; None if the spool does not report what is left")


class PrintJobRead(BaseModel):
    """One print job (times in UTC)."""

    id: int
    name: Optional[str] = None
    started_at: datetime
    start_estimated: bool = Field(False, description="ippolit first saw the job while it was printing")
    ended_at: Optional[datetime] = Field(None, description="None while it prints")
    duration_minutes: Optional[float] = None
    print_type: Optional[str] = Field(None, description="cloud or local")
    percent: Optional[int] = None
    layer: Optional[int] = None
    layers_total: Optional[int] = None
    nozzle_temp: Optional[float] = Field(None, description="°C, highest target")
    bed_temp: Optional[float] = Field(None, description="°C, highest target")
    nozzle: Optional[str] = None
    filaments: List[PrintFilament] = []
    filament_g: Optional[float] = Field(
        None, description="Estimate from the spools' remaining percent (steps of 10 g for a 1 kg spool)")
    result: Optional[str] = Field(None, description="finished, failed, cancelled, not seen, switched off")
    error_code: Optional[int] = None


class PrintJobs(BaseModel):
    jobs: List[PrintJobRead]


class PrinterSpool(BaseModel):
    ams: Optional[int] = None
    slot: Optional[int] = None
    material: Optional[str] = None
    name: Optional[str] = None
    color: Optional[str] = None
    remain: Optional[int] = Field(None, description="Percent left, as the printer estimates it")
    printing: bool = False


class PrinterStatus(BaseModel):
    """What the printer reported last."""

    configured: bool = Field(..., description="Whether a printer was set up")
    connected: bool = Field(..., description="Whether the API hears from the printer right now")
    switched_off: bool = Field(False, description="The printer is not on the network (switched off)")
    received_at: Optional[datetime] = Field(None, description="UTC; None if nothing was heard since the API started")
    model: Optional[str] = None
    state: Optional[str] = Field(None, description="IDLE, PREPARE, RUNNING, PAUSE, FINISH, FAILED")
    job: Optional[str] = None
    percent: Optional[int] = None
    remaining_minutes: Optional[int] = None
    layer: Optional[int] = None
    layers_total: Optional[int] = None
    nozzle_temp: Optional[float] = None
    bed_temp: Optional[float] = None
    chamber_temp: Optional[float] = None
    ams_humidity: Optional[float] = Field(None, description="% inside the AMS")
    ams_temp: Optional[float] = None
    wifi_signal: Optional[str] = None
    print_error: Optional[int] = None
    spools: List[PrinterSpool] = []
