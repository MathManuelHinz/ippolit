"""API routes for the door sensors: current state and every opening and closing."""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from ...collectors import zigbee
from ...database import doors_db_manager
from ...models import DoorEvent, DoorSensor, PresenceMark, PresenceSignal
from ...schemas.doors import (
    DoorEventMark, DoorEventRead, DoorEvents, DoorSensorRead, DoorStatus, PresenceChangeRead, PresenceCreate,
    PresenceList, PresenceRead, PresenceSet,
)
from ...services import presence

router = APIRouter(prefix="/doors", tags=["Doors"])


@router.get("/status", response_model=DoorStatus)
async def get_status() -> DoorStatus:
    """The link to Zigbee2MQTT and every sensor's last report."""
    with doors_db_manager.session_factory() as db:
        sensors = db.query(DoorSensor).order_by(DoorSensor.name).all()
        rows = [DoorSensorRead(
            id=s.id, name=s.name, model=s.model, is_open=s.is_open, since=s.changed_at, battery=s.battery,
            voltage=s.voltage, linkquality=s.linkquality, tamper=s.tamper, last_seen_at=s.last_seen_at,
        ) for s in sensors]
    state = zigbee.link_state
    return DoorStatus(configured=bool(state["configured"]), connected=bool(state["connected"]),
                      bridge=state.get("bridge"), permit_join=bool(state.get("permit_join")),
                      permit_join_end=state.get("permit_join_end"), sensors=rows)


@router.get("/events", response_model=DoorEvents)
async def get_events(
    days: int = Query(7, ge=0, description="Only the last days (0 = all); ignored if start is given"),
    start: Optional[datetime] = Query(None, description="From this time (UTC, or with an offset)"),
    end: Optional[datetime] = Query(None, description="Until this time (UTC, or with an offset)"),
    door: Optional[str] = Query(None, description="Only doors whose name contains this (case ignored)"),
    sensor_id: Optional[int] = Query(None, description="Only this sensor"),
    limit: Optional[int] = Query(None, ge=1, description="At most this many (the newest)"),
) -> DoorEvents:
    """Openings and closings, newest first."""
    def utc(value: datetime) -> datetime:
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    since = utc(start) if start else (now - timedelta(days=days) if days else None)
    until = utc(end) if end else None
    with doors_db_manager.session_factory() as db:
        sensors: Dict[int, str] = {s.id: s.name for s in db.query(DoorSensor).all()}
        wanted = [i for i, name in sensors.items() if (not door or door.lower() in name.lower())
                  and (sensor_id is None or i == sensor_id)]
        query = db.query(DoorEvent).filter(DoorEvent.sensor_id.in_(wanted))
        if since:
            query = query.filter(DoorEvent.at >= since)
        if until:
            query = query.filter(DoorEvent.at < until)
        query = query.order_by(DoorEvent.at.desc(), DoorEvent.id.desc())
        events: List[DoorEvent] = (query.limit(limit) if limit else query).all()
        # The change after the newest event of each door (outside the range) ends its last opening
        following: Dict[int, Optional[DoorEvent]] = {}
        for sensor_id in {e.sensor_id for e in events}:
            newest = max((e for e in events if e.sensor_id == sensor_id), key=lambda e: (e.at, e.id))
            following[sensor_id] = (db.query(DoorEvent)
                                    .filter(DoorEvent.sensor_id == sensor_id, DoorEvent.at >= newest.at,
                                            DoorEvent.id != newest.id)
                                    .order_by(DoorEvent.at, DoorEvent.id).first())
    rows = []
    for event in events:  # newest first: "following" is the later change of the same door
        later = following.get(event.sensor_id)
        open_seconds = None
        if event.is_open and later is not None and not later.is_open:
            open_seconds = round((later.at - event.at).total_seconds(), 1)
        rows.append(DoorEventRead(id=event.id, door=sensors.get(event.sensor_id, "?"), sensor_id=event.sensor_id,
                                  at=event.at, is_open=event.is_open, late=bool(event.late),
                                  open_seconds=open_seconds, not_leaving=bool(event.not_leaving)))
        following[event.sensor_id] = event
    return DoorEvents(events=rows)


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


@router.put("/events/{event_id}", response_model=DoorEventRead)
async def mark_event(event_id: int, body: DoorEventMark) -> DoorEventRead:
    """Mark an opening as not leaving (or undo it): presence signals of the door skip it."""
    with doors_db_manager.session_factory() as db:
        event = db.get(DoorEvent, event_id)
        if event is None:
            raise HTTPException(404, "No such door event")
        if not event.is_open:
            raise HTTPException(409, "Only an opening can be marked")
        event.not_leaving = body.not_leaving
        db.commit()
        sensor = db.get(DoorSensor, event.sensor_id)
        return DoorEventRead(id=event.id, door=sensor.name if sensor else "?", sensor_id=event.sensor_id, at=event.at,
                             is_open=True, late=bool(event.late), not_leaving=bool(event.not_leaving))


def _presence(db, signal: PresenceSignal, start: Optional[datetime] = None,
              end: Optional[datetime] = None) -> PresenceRead:
    sensor = db.get(DoorSensor, signal.sensor_id)
    every = presence.changes(db, signal)
    now = every[-1] if every else None
    read = PresenceRead(id=signal.id, name=signal.name, door=sensor.name if sensor else "?", sensor_id=signal.sensor_id,
                        indoors=now.indoors if now else None, since=now.at if now else None,
                        cause=now.cause if now else None)
    if start is not None or end is not None:
        before = [c for c in every if start is not None and c.at < start]
        read.indoors_at_start = before[-1].indoors if before else None
        read.changes = [PresenceChangeRead(at=c.at, indoors=c.indoors, cause=c.cause, event_id=c.event_id)
                        for c in every if (start is None or c.at >= start) and (end is None or c.at < end)]
    return read


@router.get("/presence", response_model=PresenceList)
async def get_presence(
    start: Optional[datetime] = Query(None, description="Also list the changes from this time (UTC, or with an offset)"),
    end: Optional[datetime] = Query(None, description="... until this time"),
) -> PresenceList:
    """Presence signals worked out from doors (e.g. "Manuel indoors"): the state now, and with
    start/end the changes in that range."""
    with doors_db_manager.session_factory() as db:
        signals = db.query(PresenceSignal).order_by(PresenceSignal.name).all()
        return PresenceList(signals=[_presence(db, s, _utc(start), _utc(end)) for s in signals])


@router.post("/presence", response_model=PresenceRead, status_code=201)
async def create_presence(body: PresenceCreate) -> PresenceRead:
    """A new presence signal on a door, starting in the given state."""
    with doors_db_manager.session_factory() as db:
        sensor = db.query(DoorSensor).filter(DoorSensor.name == body.door).one_or_none()
        if sensor is None:
            raise HTTPException(404, f"No door sensor named {body.door!r}")
        if db.query(PresenceSignal).filter(PresenceSignal.name == body.name).count():
            raise HTTPException(409, f"A presence signal named {body.name!r} exists already")
        signal = PresenceSignal(name=body.name, sensor_id=sensor.id)
        db.add(signal)
        db.flush()
        db.add(PresenceMark(signal_id=signal.id, at=_utc(body.at) or datetime.now(timezone.utc).replace(tzinfo=None),
                            indoors=body.indoors))
        db.commit()
        return _presence(db, signal)


@router.post("/presence/{signal_id}/set", response_model=PresenceRead)
async def set_presence(signal_id: int, body: PresenceSet) -> PresenceRead:
    """Set the state by hand (a correction); the door's later openings flip it from there."""
    with doors_db_manager.session_factory() as db:
        signal = db.get(PresenceSignal, signal_id)
        if signal is None:
            raise HTTPException(404, "No such presence signal")
        db.add(PresenceMark(signal_id=signal.id, at=_utc(body.at) or datetime.now(timezone.utc).replace(tzinfo=None),
                            indoors=body.indoors))
        db.commit()
        return _presence(db, signal)
