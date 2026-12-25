"""Zeros for values that can be zero (caffeine, bowel movements, ...) on days that were tracked.

A day counts as tracked when something was logged by hand on it: any value of a variable that is not
filled automatically (syncs, sensors, collectors, daily defaults), or a yes/no task ticked done.
On such a day a zero-able variable without a value gets 0: nothing logged means none, not unknown.
Days are only filled from the variable's first recorded day on (a new variable gets no history), and
only once they are ZERO_FILL_GRACE_DAYS old (1: yesterday is filled the next morning, after 04:00).
A value added later still works: a quick entry adds to the 0, an array gets the value next to it.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, List, Set

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..day import day_of
from ..models import ArrayEntry, ArrayEntryValue, DataKind, DataType, ScalarEntry, TaskEntry

# Variables that get a 0 on tracked days without a value
ZERO_FILL: List[str] = ["caffeine", "shit_count", "pushups", "pullups"]
# Days that must have passed before a day is filled (1 = yesterday is filled this morning)
ZERO_FILL_GRACE_DAYS = 1
# Filled automatically: a value of these does not make a day "tracked"
AUTOMATIC = {
    "sleep_hours", "sleep_hours_actual", "sleep_phase_deep", "sleep_phase_light", "sleep_phase_rem",
    "sleep_start", "sleep_end", "steps", "resting_heart_rate", "heart_rate_daily_avg", "weight",
    "temperature", "vo2_max", "co2_inside_daily_avg", "co2_outside_daily_avg", "humidity_inside_daily_avg",
    "pm25_inside_daily_avg", "pm25_outside_daily_avg", "temperature_inside_daily_avg",
    "temperature_outside_daily_avg", "car_battery", "car_distance", "car_charged", "washer_runs", "dryer_runs",
    "laundry_energy", "print_jobs", "print_hours", "print_filament", "vacuum_runs", "vacuum_minutes", "vacuum_area", "kovaaks_runs", "price", "water_litres", "fluid_litres",
} | set(settings.tracking.daily_defaults)  # values filled by default are not tracked by hand


class ZeroFillService:
    def __init__(self, db: Session):
        self.db = db

    def tracked_days(self, start: date, end: date) -> Set[date]:
        """Days of start..end with at least one value logged by hand."""
        manual = [t.id for t in self.db.query(DataType).all() if t.name not in AUTOMATIC]
        if not manual:
            return set()
        days: Set[date] = set()
        days |= {d for (d,) in self.db.query(ScalarEntry.date).filter(
            ScalarEntry.data_type_id.in_(manual), ScalarEntry.value.isnot(None),
            ScalarEntry.date >= start, ScalarEntry.date <= end).distinct()}
        days |= {d for (d,) in self.db.query(ArrayEntry.date).join(ArrayEntryValue).filter(
            ArrayEntry.data_type_id.in_(manual), ArrayEntry.date >= start, ArrayEntry.date <= end).distinct()}
        days |= {d for (d,) in self.db.query(TaskEntry.date).filter(
            TaskEntry.data_type_id.in_(manual), TaskEntry.completed.is_(True),
            TaskEntry.date >= start, TaskEntry.date <= end).distinct()}
        return days

    def _first_day(self, dt: DataType):
        if dt.data_kind == DataKind.ARRAY:
            return self.db.query(func.min(ArrayEntry.date)).join(ArrayEntryValue).filter(
                ArrayEntry.data_type_id == dt.id).scalar()
        return self.db.query(func.min(ScalarEntry.date)).filter(
            ScalarEntry.data_type_id == dt.id, ScalarEntry.value.isnot(None)).scalar()

    def _has_value(self, dt: DataType, day: date) -> bool:
        if dt.data_kind == DataKind.ARRAY:
            return self.db.query(ArrayEntryValue.id).join(ArrayEntry).filter(
                ArrayEntry.data_type_id == dt.id, ArrayEntry.date == day).first() is not None
        return self.db.query(ScalarEntry.id).filter(
            ScalarEntry.data_type_id == dt.id, ScalarEntry.date == day, ScalarEntry.value.isnot(None)).first() is not None

    def fill(self, start: date, end: date, names: List[str] | None = None,
             dry_run: bool = False) -> Dict[str, List[date]]:
        """Write 0 where it belongs in start..end; returns {variable: [days filled]} (dry_run: would fill)."""
        tracked = self.tracked_days(start, end)
        out: Dict[str, List[date]] = {}
        for name in names if names is not None else ZERO_FILL:
            dt = self.db.query(DataType).filter(DataType.name == name).first()
            if dt is None or dt.data_kind not in (DataKind.SCALAR, DataKind.ARRAY):
                continue
            first = self._first_day(dt)
            if first is None:
                continue
            days = sorted(d for d in tracked if d >= first and not self._has_value(dt, d))
            if days and not dry_run:
                for d in days:
                    if dt.data_kind == DataKind.ARRAY:
                        entry = self.db.query(ArrayEntry).filter(ArrayEntry.data_type_id == dt.id,
                                                                 ArrayEntry.date == d).first()
                        if entry is None:
                            entry = ArrayEntry(data_type_id=dt.id, date=d)
                            self.db.add(entry)
                            self.db.flush()
                        self.db.add(ArrayEntryValue(array_entry_id=entry.id, value=0.0, position=0))
                    else:
                        entry = self.db.query(ScalarEntry).filter(ScalarEntry.data_type_id == dt.id,
                                                                  ScalarEntry.date == d).first()
                        if entry is None:
                            self.db.add(ScalarEntry(data_type_id=dt.id, date=d, value=0.0))
                        else:
                            entry.value = 0.0
                self.db.commit()
            if days:
                out[name] = days
        return out

    def fill_due(self, now: datetime, lookback_days: int = 30, dry_run: bool = False) -> Dict[str, List[date]]:
        """The regular run: the last lookback_days days that are at least ZERO_FILL_GRACE_DAYS old,
        counted from the day that starts at 04:00 (at 02:00 yesterday is not over yet)."""
        end = day_of(now) - timedelta(days=ZERO_FILL_GRACE_DAYS)
        return self.fill(end - timedelta(days=lookback_days - 1), end, dry_run=dry_run)
