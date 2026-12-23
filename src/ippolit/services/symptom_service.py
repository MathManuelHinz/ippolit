"""Symptom log: health notes with a start, an optional end, a severity and notes.

Days are calendar days here (no 04:00 shift as for weighing or food): a symptom has clock times,
and start = day + time, end = end_day + end_time read naturally that way.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import SymptomEntry


class SymptomError(ValueError):
    """A request the symptom log cannot fulfil (message is shown to the user)."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def now_day_and_time() -> tuple[date, str]:
    now = datetime.now()
    return now.date(), now.strftime("%H:%M")


def duration_min(e: SymptomEntry) -> Optional[int]:
    if not (e.time and e.end_time and e.end_day):
        return None
    start = datetime.combine(e.day, datetime.strptime(e.time, "%H:%M").time())
    end = datetime.combine(e.end_day, datetime.strptime(e.end_time, "%H:%M").time())
    return int((end - start).total_seconds() // 60)


class SymptomService:
    def __init__(self, db: Session):
        self.db = db

    def _canonical(self, name: str) -> str:
        """The spelling already in use for this name (case and spaces ignored), else the name itself."""
        name = " ".join(name.split())
        found = self.db.query(SymptomEntry.name).filter(func.lower(SymptomEntry.name) == name.lower()).first()
        return found[0] if found else name

    @staticmethod
    def _settle(e: SymptomEntry, infer_end_day: bool) -> None:
        """Fill the end day from an end time and check that the end is not before the start."""
        if e.end_time and (infer_end_day or e.end_day is None):
            # an end time alone ends on the start day, or the next day if it is earlier than the start time
            e.end_day = e.day + timedelta(days=1) if e.time and e.end_time < e.time else e.day
        if e.end_day is None:
            return
        if e.end_day < e.day or (e.end_day == e.day and e.time and e.end_time and e.end_time < e.time):
            raise SymptomError("the end is before the start")

    def add(self, data: dict) -> SymptomEntry:
        data = dict(data)
        if data.get("day") is None:
            data["day"], now = now_day_and_time()
            data["time"] = data.get("time") or now
        data["name"] = self._canonical(data["name"])
        ts = _now()
        e = SymptomEntry(created_at=ts, updated_at=ts, **data)
        self._settle(e, infer_end_day=data.get("end_day") is None)
        self.db.add(e)
        self.db.commit()
        return e

    def get(self, entry_id: int) -> SymptomEntry:
        e = self.db.get(SymptomEntry, entry_id)
        if e is None:
            raise SymptomError(f"no symptom entry with id {entry_id}")
        return e

    def update(self, entry_id: int, data: dict) -> SymptomEntry:
        e = self.get(entry_id)
        if "name" in data:
            if not (data["name"] or "").strip():
                raise SymptomError("name must not be empty")
            data["name"] = self._canonical(data["name"])
        if data.get("day", e.day) is None:
            raise SymptomError("the start day must not be empty")
        for k, v in data.items():
            setattr(e, k, v)
        try:
            self._settle(e, infer_end_day=bool(data.get("end_time")) and "end_day" not in data)
        except SymptomError:
            self.db.rollback()
            raise
        e.updated_at = _now()
        self.db.commit()
        return e

    def delete(self, entry_id: int) -> None:
        self.db.delete(self.get(entry_id))
        self.db.commit()

    def search(self, start: Optional[date] = None, end: Optional[date] = None, name: Optional[str] = None,
               q: Optional[str] = None, ongoing_only: bool = False) -> List[SymptomEntry]:
        """Entries that overlap start..end (ongoing ones reach until today)."""
        query = self.db.query(SymptomEntry)
        if end:
            query = query.filter(SymptomEntry.day <= end)
        if start:
            query = query.filter(SymptomEntry.end_day.is_(None) | (SymptomEntry.end_day >= start))
        if name:
            query = query.filter(func.lower(SymptomEntry.name) == " ".join(name.split()).lower())
        if q:
            like = f"%{q.strip().lower()}%"
            query = query.filter(func.lower(SymptomEntry.name).like(like)
                                 | func.lower(func.coalesce(SymptomEntry.notes, "")).like(like))
        if ongoing_only:
            query = query.filter(SymptomEntry.end_day.is_(None))
        return query.order_by(SymptomEntry.day.desc(), func.coalesce(SymptomEntry.time, "99:99").desc(),
                              SymptomEntry.id.desc()).all()

    def names(self) -> List[tuple]:
        """[(name, number of entries, last start day)], most used first."""
        return (self.db.query(SymptomEntry.name, func.count(SymptomEntry.id), func.max(SymptomEntry.day))
                .group_by(SymptomEntry.name)
                .order_by(func.count(SymptomEntry.id).desc(), SymptomEntry.name).all())
