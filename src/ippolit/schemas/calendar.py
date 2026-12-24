"""Schemas of the Google Calendar (read-only, from its secret iCal address)."""

from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class CalendarEvent(BaseModel):
    title: str
    all_day: bool
    start: str = Field(description="Local time with offset, or the first day (YYYY-MM-DD) of an all-day event")
    end: str = Field(description="Local time with offset, or the day AFTER the last day of an all-day event")
    first_day: date
    last_day: date = Field(description="Last local day the event touches (included)")
    location: Optional[str] = None
    description: Optional[str] = Field(None, description="Shortened; Google's video call block removed")
    recurring: bool = Field(description="One repetition of a repeating event")
    tentative: bool = False
    free: bool = Field(False, description="Marked as 'free' (does not block the time)")


class CalendarStatus(BaseModel):
    configured: bool = Field(description="gcal.json with the secret address exists")
    ok: bool = Field(description="The last fetch worked")
    error: Optional[str] = None
    calendar: Optional[str] = Field(None, description="The calendar's name")
    last_fetch: Optional[datetime] = Field(None, description="When the copy in use was fetched (UTC)")
    stale: bool = Field(description="The copy is older than it should be (fetches failed or none yet)")
    interval_min: int


class CalendarEvents(CalendarStatus):
    start: date
    end: date
    events: List[CalendarEvent]
