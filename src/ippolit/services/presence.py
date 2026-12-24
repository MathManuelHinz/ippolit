"""Presence signals: whether someone is at home, worked out from a door sensor.

A signal starts at a mark set by hand ("indoors" at a moment). From there every opening of its
door flips it: the first opening is leaving, the next one coming back, and so on. An opening
the user marked not_leaving (a parcel taken in, airing) does not flip it. A later mark
overrides whatever the openings said, so a wrong state is put right by setting it again.
The flip is at the moment the door opened. All times are naive UTC.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from ..models import DoorEvent, PresenceMark, PresenceSignal


@dataclass
class PresenceChange:
    at: datetime
    indoors: bool
    cause: str  # "set": a mark by hand; "door": an opening of the door
    event_id: Optional[int] = None  # the opening, for cause "door"
    mark_id: Optional[int] = None


def changes(db: Session, signal: PresenceSignal, until: Optional[datetime] = None) -> List[PresenceChange]:
    """Every change of the signal from its first mark, oldest first. An opening that does not
    flip it (marked not_leaving) is left out; a mark that repeats the state is kept."""
    marks = db.query(PresenceMark).filter(PresenceMark.signal_id == signal.id)
    if until is not None:
        marks = marks.filter(PresenceMark.at < until)
    marks = marks.order_by(PresenceMark.at, PresenceMark.id).all()
    if not marks:
        return []
    openings = (db.query(DoorEvent)
                .filter(DoorEvent.sensor_id == signal.sensor_id, DoorEvent.is_open.is_(True),
                        DoorEvent.at >= marks[0].at))
    if until is not None:
        openings = openings.filter(DoorEvent.at < until)
    timeline = sorted(
        [(m.at, 0, m) for m in marks] + [(e.at, 1, e) for e in openings.all()],
        key=lambda x: (x[0], x[1], x[2].id),
    )
    result: List[PresenceChange] = []
    indoors = None
    for at, kind, item in timeline:
        if kind == 0:
            indoors = bool(item.indoors)
            result.append(PresenceChange(at=at, indoors=indoors, cause="set", mark_id=item.id))
        elif not item.not_leaving:
            indoors = not indoors
            result.append(PresenceChange(at=at, indoors=indoors, cause="door", event_id=item.id))
    return result


def state_at(db: Session, signal: PresenceSignal, moment: datetime) -> Optional[bool]:
    """Indoors at the moment (None before the first mark)."""
    before = changes(db, signal, until=moment)
    return before[-1].indoors if before else None
