"""Schemas for the symptom log API."""

from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

from .food import _time


class SymptomCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, description="e.g. headache, nausea")
    day: Optional[date] = Field(None, description="Start day. Default: today (the calendar day: a symptom has a clock time)")
    time: Optional[str] = Field(None, description="Start HH:MM; default: now if day is not given")
    end_day: Optional[date] = Field(None, description="End day; default: the start day (next day if the end "
                                                      "time is before the start time)")
    end_time: Optional[str] = Field(None, description="End HH:MM; leave end_day and end_time empty while it goes on")
    severity: Optional[int] = Field(None, ge=1, le=10, description="1 (barely) .. 10 (worst)")
    notes: Optional[str] = None

    _t = field_validator("time", "end_time")(lambda cls, v: _time(v))

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("name must not be empty")
        return v


class SymptomUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    day: Optional[date] = None
    time: Optional[str] = None
    end_day: Optional[date] = None
    end_time: Optional[str] = None
    severity: Optional[int] = Field(None, ge=1, le=10)
    notes: Optional[str] = None

    _t = field_validator("time", "end_time")(lambda cls, v: _time(v))


class SymptomRead(BaseModel):
    id: int
    name: str
    day: date
    time: Optional[str] = None
    end_day: Optional[date] = None
    end_time: Optional[str] = None
    ongoing: bool = Field(..., description="No end yet")
    duration_min: Optional[int] = Field(None, description="End - start in minutes, if both times are known")
    severity: Optional[int] = None
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class SymptomList(BaseModel):
    entries: List[SymptomRead]
    total: int


class SymptomName(BaseModel):
    name: str
    count: int
    last_day: date


class SymptomNameList(BaseModel):
    names: List[SymptomName]
