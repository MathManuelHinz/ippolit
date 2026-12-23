"""Pydantic schemas for timeseries."""

from typing import List, Optional
from datetime import datetime

from pydantic import BaseModel, Field


class TimeseriesRead(BaseModel):
    """Schema for reading a timeseries definition."""
    id: int = Field(..., description="Unique identifier")
    name: str = Field(..., description="Unique name, e.g. 'co2_inside'")
    description: Optional[str] = None
    unit: Optional[str] = None
    device_serial: str = Field(..., description="Serial number of the AirGradient monitor")
    field: str = Field(..., description="Field in the monitor's local API response")
    cloud_field: str = Field(..., description="Field in the AirGradient cloud API response")

    model_config = {"from_attributes": True}


class TimeseriesList(BaseModel):
    """Schema for listing timeseries."""
    timeseries: List[TimeseriesRead] = Field(..., description="List of timeseries")


class TimeseriesPoints(BaseModel):
    """Points of one timeseries within a time range."""
    name: str
    unit: Optional[str] = None
    start: datetime = Field(..., description="Start of the range (UTC, inclusive)")
    end: datetime = Field(..., description="End of the range (UTC, exclusive)")
    bucket_seconds: int = Field(..., description="Averaging bucket size, 0 for full resolution")
    timestamps: List[datetime] = Field(..., description="UTC timestamps")
    values: List[float] = Field(..., description="Values, same order as timestamps")
