"""Routine tasks: chores put on the task list automatically, each with a yes/no counter of its name.

The routines are settings.tracking.routines (IPPOLIT_TRACKING_ROUTINES in .env): a counter name, a task
title and "daily" or a weekday.
- A routine's task appears on its day and stays until its next one appears. If it is still open
  then, it is deleted and its counter gets 0 on the day it appeared ("no").
- Ticking it done writes 1 ("yes") on the day it was done; untick it and that 1 goes again.
- A day starts at 04:00 (task_service.ROUTINE_DAY_START_HOUR): a chore ticked at 01:30 counts for the day before.
- The website never shows done routine tasks and does not set their counters by hand.
The counters live in the main database (TaskEntry), the tasks in the tasks database.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from ..config import settings
from ..models import DataKind, DataType, Task, TaskEntry
from .task_service import TaskService, routine_today  # noqa: F401 (routine_today: for callers)

logger = logging.getLogger(__name__)

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
TAG = "routine"


@dataclass(frozen=True)
class Routine:
    counter: str
    title: str
    every: str  # daily or a weekday

    def __post_init__(self):
        if self.every != "daily" and self.every not in WEEKDAYS:
            raise ValueError(f"routine {self.counter}: every must be daily or a weekday, not {self.every!r}")

    @property
    def step(self) -> int:
        return 1 if self.every == "daily" else 7

    def latest(self, day: date) -> date:
        """The last day on or before day that this routine is due."""
        if self.every == "daily":
            return day
        return day - timedelta(days=(day.weekday() - WEEKDAYS.index(self.every)) % 7)


ROUTINES: List[Routine] = [Routine(**r) for r in settings.tracking.routines]


def routine_counters() -> List[str]:
    return [r.counter for r in ROUTINES]


class RoutineService:
    def __init__(self, tasks_db: Session, db: Session, routines: Optional[List[Routine]] = None):
        self.tasks_db = tasks_db
        self.db = db
        self.routines = ROUTINES if routines is None else routines

    # Counters

    def ensure_counters(self) -> List[str]:
        """Give every routine its yes/no counter (an existing one of that name keeps its history)."""
        changes = []
        for routine in self.routines:
            if self._data_type(routine.counter):
                continue
            self.db.add(DataType(name=routine.counter, data_kind=DataKind.BOOLEAN,
                                 description=f"Routine task: {routine.title} ({routine.every})"))
            changes.append(f"created {routine.counter}")
        self.db.commit()
        return changes

    def _data_type(self, name: str) -> Optional[DataType]:
        return self.db.query(DataType).filter(DataType.name == name).first() if name else None

    def _entry(self, counter: str, day: date) -> Optional[TaskEntry]:
        data_type = self._data_type(counter)
        if data_type is None:
            return None
        return self.db.query(TaskEntry).filter(TaskEntry.data_type_id == data_type.id, TaskEntry.date == day).first()

    def counter_done(self, counter: str, day: date) -> bool:
        entry = self._entry(counter, day)
        return bool(entry and entry.completed)

    def set_counter(self, counter: str, day: date, done: bool) -> None:
        data_type = self._data_type(counter)
        if data_type is None:
            logger.warning("Routine counter %s does not exist", counter)
            return
        entry = self._entry(counter, day)
        if entry is None:
            self.db.add(TaskEntry(data_type_id=data_type.id, date=day, completed=done))
        else:
            entry.completed = done
            entry.updated_at = datetime.utcnow()
        self.db.commit()

    def completion_changed(self, task: Task, before: Optional[date]) -> None:
        """Bring the counter in line after a routine task was ticked, unticked or moved to another day."""
        if not task.routine or before == task.completed_date:
            return
        if before is not None and not self.tasks_db.query(Task.id).filter(
                Task.routine == task.routine, Task.completed_date == before, Task.id != task.id).first():
            self.set_counter(task.routine, before, False)
        if task.completed_date is not None:
            self.set_counter(task.routine, task.completed_date, True)

    # Tasks

    def open_task(self, counter: str) -> Optional[Task]:
        """The newest open task of a routine."""
        return (self.tasks_db.query(Task).filter(Task.routine == counter, Task.completed_date.is_(None))
                .order_by(Task.routine_day.desc()).first())

    def run(self, now: Optional[datetime] = None) -> Dict[str, List[str]]:
        """Expire the routine tasks whose next one is due and create the tasks due now.
        Returns {"created": [...], "expired": [...]} as "counter day" texts."""
        today = routine_today(now)
        tasks = TaskService(self.tasks_db)
        out: Dict[str, List[str]] = {"created": [], "expired": []}
        for routine in self.routines:
            day = routine.latest(today)
            for old in self.tasks_db.query(Task).filter(
                    Task.routine == routine.counter, Task.completed_date.is_(None), Task.routine_day < day).all():
                if not self.counter_done(routine.counter, old.routine_day):
                    self.set_counter(routine.counter, old.routine_day, False)
                out["expired"].append(f"{routine.counter} {old.routine_day}")
                tasks.delete(old.id)
            if self.tasks_db.query(Task.id).filter(Task.routine == routine.counter, Task.routine_day == day).first():
                continue
            # already ticked as done today (e.g. by an NFC tag): the task starts done
            done_on = next((d for d in (day + timedelta(days=i) for i in range((today - day).days + 1))
                            if self.counter_done(routine.counter, d)), None)
            tasks.create(routine.title, tags=[TAG], planned_date=day, due_date=day + timedelta(days=routine.step - 1),
                         completed_date=done_on, routine=routine.counter, routine_day=day)
            out["created"].append(f"{routine.counter} {day}" + (" (done already)" if done_on else ""))
        return out
