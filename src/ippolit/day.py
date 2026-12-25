"""The day of the daily tracking data: one rule for all of ippolit.

A day starts at DAY_START_HOUR (04:00 by default, IPPOLIT_TRACKING_DAY_START_HOUR in .env) and lasts
until that hour the next morning. Whatever happens before 04:00 still counts for the day before: a
weighing at 01:30 before sleeping, a coffee after midnight, a chore ticked at 02:00, a laundry run
started at 03:00. Every "which day is it" decision for daily values goes through this module.

Calendar dates stay calendar dates where they are meant as such: timestamps, time-series ranges,
the calendar (iCal) views, file names, symptom start days (they carry a clock time).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

from sqlalchemy import case, func

from .config import settings

DAY_START_HOUR: int = settings.tracking.day_start_hour
DAY_START = timedelta(hours=DAY_START_HOUR)
DAY_START_HHMM = f"{DAY_START_HOUR:02d}:00"


def day_of(moment: datetime) -> date:
    """The day `moment` counts for. A naive `moment` is taken as local time; an aware one is shifted
    in its own time zone (pass it in the local zone)."""
    return (moment - DAY_START).date()


def current_day(now: Optional[datetime] = None) -> date:
    """The day it is now: before DAY_START_HOUR it is still the day before."""
    return day_of(now or datetime.now())


def day_of_utc(utc: datetime) -> date:
    """The day of a naive UTC time, in the local time zone."""
    return day_of(utc.replace(tzinfo=timezone.utc).astimezone())


def day_start(day: date) -> datetime:
    """The naive local time at which `day` begins."""
    return datetime.combine(day, time()) + DAY_START


def day_start_utc(day: date) -> datetime:
    """The naive UTC time at which `day` begins (DAY_START_HOUR local)."""
    local = datetime.combine(day, time()).astimezone() + DAY_START
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def time_sort_key(hhmm: Optional[str], missing: str = "") -> str:
    """A sort key for a clock time ("HH:MM") within a day: a time before DAY_START_HOUR belongs to the
    end of the day, so it is shifted by 24 hours ("00:30" -> "24:30", after "23:59"). A missing or
    empty time gives `missing`."""
    if not hhmm:
        return missing
    if hhmm < DAY_START_HHMM:
        return f"{int(hhmm[:2]) + 24:02d}{hhmm[2:]}"
    return hhmm


def time_sort_sql(column, missing: str = ""):
    """The SQL form of time_sort_key for an "HH:MM" column, for ORDER BY."""
    if DAY_START_HOUR == 0:
        return func.coalesce(func.nullif(column, ""), missing)
    late_hour = case({f"{h:02d}": f"{h + 24:02d}" for h in range(DAY_START_HOUR)},
                     value=func.substr(column, 1, 2))
    return case((func.coalesce(column, "") == "", missing),
                (column < DAY_START_HHMM, late_hour.concat(func.substr(column, 3))),
                else_=column)
