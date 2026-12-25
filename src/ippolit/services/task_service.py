"""Tasks: create, change, complete and filter tasks, and manage their tags."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Iterable, List, Optional, Sequence

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from ..day import DAY_START_HOUR, current_day
from ..models import Tag, Task, task_tags

# Created with an empty tag table (first start); they can be deleted like added ones
DEFAULT_TAGS = ["household", "shopping", "implementation", "research", "communication", "meeting-prep"]
# Tag colors in the order they are given out (the categorical palette of the website)
TAG_COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948",
              "#4fa3c7", "#a0522d", "#7a9a01", "#b04fc6"]

DATE_FIELDS = {"planned": Task.planned_date, "due": Task.due_date, "completed": Task.completed_date}
STATUSES = ("open", "done", "all")
SORTS = ("auto", "planned", "due", "completed", "created", "title")


class TaskError(ValueError):
    """A request that cannot be carried out (unknown task or tag, bad filter)."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def today() -> date:
    """The day it is for tasks: like all daily data, before 04:00 it is still the day before (ippolit.day)."""
    return current_day()


# Kept for callers from before the shared day rule (ippolit.day): routine tasks use the same day as all tasks
ROUTINE_DAY_START_HOUR = DAY_START_HOUR


def routine_today(now: Optional[datetime] = None) -> date:
    """The day it is for the routines (the shared day rule, ippolit.day.current_day)."""
    return current_day(now)


class TaskService:
    def __init__(self, db: Session):
        self.db = db

    # Tags

    def seed_default_tags(self) -> int:
        """Create the predefined tags if there are no tags at all; returns how many were created."""
        if self.db.query(Tag).count():
            return 0
        for name in DEFAULT_TAGS:
            self._new_tag(name)
        self.db.commit()
        return len(DEFAULT_TAGS)

    def _new_tag(self, name: str, color: Optional[str] = None) -> Tag:
        if color is None:
            used = {c for (c,) in self.db.query(Tag.color)} | {
                t.color for t in self.db.new if isinstance(t, Tag)}
            free = [c for c in TAG_COLORS if c not in used]
            count = self.db.query(Tag).count() + sum(isinstance(t, Tag) for t in self.db.new)
            color = free[0] if free else TAG_COLORS[count % len(TAG_COLORS)]
        tag = Tag(name=name, color=color)
        self.db.add(tag)
        return tag

    def find_tag(self, name: str) -> Optional[Tag]:
        return self.db.query(Tag).filter(func.lower(Tag.name) == name.strip().lower()).first()

    def tags(self) -> List[dict]:
        """All tags by name, with how many tasks (and open tasks) have them."""
        counts = dict(self.db.query(task_tags.c.tag_id, func.count()).group_by(task_tags.c.tag_id))
        open_counts = dict(
            self.db.query(task_tags.c.tag_id, func.count())
            .join(Task, Task.id == task_tags.c.task_id)
            .filter(Task.completed_date.is_(None))
            .group_by(task_tags.c.tag_id)
        )
        return [
            {"id": t.id, "name": t.name, "color": t.color,
             "tasks": counts.get(t.id, 0), "open_tasks": open_counts.get(t.id, 0)}
            for t in self.db.query(Tag).order_by(func.lower(Tag.name))
        ]

    def add_tag(self, name: str, color: Optional[str] = None) -> Tag:
        if self.find_tag(name):
            raise TaskError(f"tag '{name}' exists already")
        tag = self._new_tag(name, color)
        self.db.commit()
        return tag

    def delete_tag(self, name: str) -> int:
        """Delete a tag; it is removed from its tasks (the tasks stay). Returns how many tasks had it."""
        tag = self.find_tag(name)
        if tag is None:
            raise TaskError(f"no tag '{name}'")
        used = self.db.query(task_tags).filter(task_tags.c.tag_id == tag.id).count()
        self.db.execute(task_tags.delete().where(task_tags.c.tag_id == tag.id))
        self.db.delete(tag)
        self.db.commit()
        return used

    def _tags_for(self, names: Iterable[str]) -> List[Tag]:
        """The tags with these names; unknown ones are created."""
        result = []
        for name in names:
            tag = self.find_tag(name) or next(
                (t for t in self.db.new if isinstance(t, Tag) and t.name.lower() == name.lower()), None)
            result.append(tag or self._new_tag(name))
        return result

    # Tasks

    def get(self, task_id: int) -> Task:
        task = self.db.get(Task, task_id)
        if task is None:
            raise TaskError(f"no task {task_id}")
        return task

    def create(self, title: str, notes: Optional[str] = None, tags: Sequence[str] = (),
               planned_date: Optional[date] = None, due_date: Optional[date] = None,
               completed_date: Optional[date] = None, routine: Optional[str] = None,
               routine_day: Optional[date] = None) -> Task:
        now = _now()
        task = Task(title=title.strip(), notes=(notes or "").strip() or None, planned_date=planned_date,
                    due_date=due_date, completed_date=completed_date, routine=routine, routine_day=routine_day,
                    created_at=now, updated_at=now)
        task.tags = self._tags_for(tags)
        self.db.add(task)
        self.db.commit()
        return task

    def update(self, task_id: int, changes: dict) -> Task:
        """Change the given fields (None clears a date or the notes; tags replaces all tags)."""
        task = self.get(task_id)
        for field, value in changes.items():
            if field == "tags":
                task.tags = self._tags_for(value or [])
            elif field == "title":
                if not value or not value.strip():
                    raise TaskError("title must not be empty")
                task.title = value.strip()
            elif field == "notes":
                task.notes = (value or "").strip() or None
            elif field in ("planned_date", "due_date", "completed_date"):
                setattr(task, field, value)
            else:
                raise TaskError(f"unknown field {field}")
        task.updated_at = _now()
        self.db.commit()
        return task

    def complete(self, task_id: int, on: Optional[date] = None) -> Task:
        if on is None:
            on = today()
        return self.update(task_id, {"completed_date": on})

    def reopen(self, task_id: int) -> Task:
        return self.update(task_id, {"completed_date": None})

    def delete(self, task_id: int) -> None:
        self.db.delete(self.get(task_id))
        self.db.commit()

    def search(self, status: str = "open", tags: Sequence[str] = (), tag_mode: str = "any",
               untagged: bool = False, date_field: Optional[str] = None, start: Optional[date] = None,
               end: Optional[date] = None, without_date: bool = False, text: Optional[str] = None,
               sort: str = "auto", hide_done_routines: bool = False) -> List[Task]:
        """Tasks matching all given filters.

        status: open, done or all. tags: any (default) or all of them (tag_mode); untagged
        adds the tasks without any tag. date_field (planned, due, completed) with start
        and/or end (inclusive), or planned_or_due (one of the two in the range); without_date
        also keeps the tasks that have no such date.
        text: in title or notes, case ignored. hide_done_routines: leave out routine tasks that
        are done, whatever the other filters (the website never shows them).
        sort auto: open tasks by their planned or due date, whichever comes first (tasks
        without a date last), done tasks by completion, newest first.
        """
        if status not in STATUSES:
            raise TaskError(f"status must be one of {', '.join(STATUSES)}")
        if tag_mode not in ("any", "all"):
            raise TaskError("tag_mode must be any or all")
        if sort not in SORTS:
            raise TaskError(f"sort must be one of {', '.join(SORTS)}")
        query = self.db.query(Task)
        if status == "open":
            query = query.filter(Task.completed_date.is_(None))
        elif status == "done":
            query = query.filter(Task.completed_date.is_not(None))
        if hide_done_routines:
            query = query.filter(or_(Task.routine.is_(None), Task.completed_date.is_(None)))

        if tags or untagged:
            tag_ids = []
            for name in tags:
                tag = self.find_tag(name)
                if tag is None:
                    raise TaskError(f"no tag '{name}'")
                tag_ids.append(tag.id)
            conditions = []
            if tag_ids:
                if tag_mode == "any":
                    conditions.append(Task.id.in_(
                        self.db.query(task_tags.c.task_id).filter(task_tags.c.tag_id.in_(tag_ids))))
                else:
                    conditions.append(Task.id.in_(
                        self.db.query(task_tags.c.task_id).filter(task_tags.c.tag_id.in_(tag_ids))
                        .group_by(task_tags.c.task_id)
                        .having(func.count(func.distinct(task_tags.c.tag_id)) == len(set(tag_ids)))))
            if untagged:
                conditions.append(~Task.id.in_(self.db.query(task_tags.c.task_id)))
            query = query.filter(or_(*conditions))

        if date_field:
            if date_field not in DATE_FIELDS and date_field != "planned_or_due":
                raise TaskError(f"date_field must be one of {', '.join(DATE_FIELDS)}, planned_or_due")
            if start and end and start > end:
                raise TaskError("start is after end")
            columns = ([Task.planned_date, Task.due_date] if date_field == "planned_or_due"
                       else [DATE_FIELDS[date_field]])

            def in_range(column):
                parts = [column.is_not(None)]
                if start:
                    parts.append(column >= start)
                if end:
                    parts.append(column <= end)
                return and_(*parts)

            condition = or_(*(in_range(c) for c in columns))
            if without_date:
                condition = or_(condition, and_(*(c.is_(None) for c in columns)))
            query = query.filter(condition)

        if text and text.strip():
            pattern = f"%{text.strip().lower()}%"
            query = query.filter(or_(func.lower(Task.title).like(pattern), func.lower(Task.notes).like(pattern)))

        tasks = query.all()
        return sort_tasks(tasks, sort)


def first_date(task: Task) -> Optional[date]:
    dates = [d for d in (task.planned_date, task.due_date) if d]
    return min(dates) if dates else None


def sort_tasks(tasks: List[Task], sort: str = "auto") -> List[Task]:
    far = date.max
    if sort == "title":
        return sorted(tasks, key=lambda t: t.title.casefold())
    if sort == "created":
        return sorted(tasks, key=lambda t: t.created_at, reverse=True)
    if sort == "completed":
        # newest completion first, open tasks last
        return sorted(tasks, key=lambda t: (t.completed_date or date.min, t.updated_at), reverse=True)
    if sort in ("planned", "due"):
        field = f"{sort}_date"
        return sorted(tasks, key=lambda t: (getattr(t, field) or far, t.created_at))
    # auto: open first by their first date, then done by completion (newest first)
    open_tasks = sorted((t for t in tasks if t.completed_date is None),
                        key=lambda t: (first_date(t) or far, t.due_date or far, t.created_at))
    done = sorted((t for t in tasks if t.completed_date is not None),
                  key=lambda t: (t.completed_date, t.updated_at), reverse=True)
    return open_tasks + done


def is_overdue(task: Task, on: Optional[date] = None) -> bool:
    """Open and past its due date (a day lasts until 04:00, see ippolit.day)."""
    if on is None:
        on = today()
    return task.completed_date is None and task.due_date is not None and task.due_date < on
