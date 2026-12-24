"""API routes for the Google Calendar: read-only, from the copy fetched every 15 minutes."""

from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from ...collectors import gcal
from ...config import settings
from ...schemas.calendar import CalendarEvent, CalendarEvents, CalendarStatus

router = APIRouter(prefix="/calendar", tags=["Calendar"])

MAX_DAYS = 400


def _status() -> CalendarStatus:
    fetched = gcal.last_fetch()
    configured = settings.calendar.config_file.exists()
    stale = fetched is None or (datetime.now(timezone.utc) - fetched) > timedelta(minutes=settings.calendar.stale_min)
    return CalendarStatus(
        configured=configured, ok=configured and not gcal.state.get("error") and fetched is not None,
        error=gcal.state.get("error"), calendar=gcal.calendar_name(), last_fetch=fetched,
        stale=configured and stale, interval_min=settings.calendar.interval_min,
    )


@router.get("/status", response_model=CalendarStatus)
async def get_status() -> CalendarStatus:
    """Is the calendar set up, and how fresh is the copy?"""
    return _status()


@router.get("/events", response_model=CalendarEvents)
async def get_events(
    start: Optional[date] = Query(None, description="First local day (default today)"),
    end: Optional[date] = Query(None, description="Last local day, included (default start + 6 days)"),
    q: Optional[str] = Query(None, description="Only events whose title, place or description contains this"),
) -> CalendarEvents:
    """Events overlapping the days, oldest first; repeating events are expanded."""
    start = start or date.today()
    end = end or start + timedelta(days=6)
    if end < start:
        raise HTTPException(422, "end is before start")
    if (end - start).days > MAX_DAYS:
        raise HTTPException(422, f"at most {MAX_DAYS} days at once")
    found = [CalendarEvent(**e) for e in gcal.events(start, end, q)]
    return CalendarEvents(**_status().model_dump(), start=start, end=end, events=found)


@router.post("/refresh", response_model=CalendarStatus)
def refresh() -> CalendarStatus:
    """Fetch the calendar now (e.g. right after adding an event in Google Calendar). Changes nothing
    in the calendar; skipped if the last fetch was under 30 s ago."""
    gcal.refresh()
    return _status()
