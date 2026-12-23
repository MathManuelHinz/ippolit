"""Symptom log API: health notes with start, end, severity and notes."""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from ...database import get_symptoms_db
from ...models import SymptomEntry
from ...schemas.symptoms import (
    SymptomCreate, SymptomList, SymptomName, SymptomNameList, SymptomRead, SymptomUpdate,
)
from ...services.symptom_service import SymptomError, SymptomService, duration_min

router = APIRouter(prefix="/symptoms", tags=["symptoms"])


def _err(e: SymptomError) -> HTTPException:
    msg = str(e)
    return HTTPException(status_code=404 if msg.startswith("no ") else 400, detail=msg)


def _read(e: SymptomEntry) -> SymptomRead:
    return SymptomRead(id=e.id, name=e.name, day=e.day, time=e.time, end_day=e.end_day, end_time=e.end_time,
                       ongoing=e.end_day is None, duration_min=duration_min(e), severity=e.severity,
                       notes=e.notes, created_at=e.created_at, updated_at=e.updated_at)


@router.get("/names", response_model=SymptomNameList)
def list_names(db: Session = Depends(get_symptoms_db)):
    """Symptom names used so far, most used first (for suggestions)."""
    return SymptomNameList(names=[SymptomName(name=n, count=c, last_day=d) for n, c, d in SymptomService(db).names()])


@router.get("/entries", response_model=SymptomList)
def list_entries(start: Optional[date] = None, end: Optional[date] = None, name: Optional[str] = None,
                 q: Optional[str] = None, ongoing_only: bool = False, limit: int = Query(500, ge=1, le=5000),
                 db: Session = Depends(get_symptoms_db)):
    """Entries that overlap start..end (an ongoing one reaches until today), newest first."""
    found = SymptomService(db).search(start, end, name, q, ongoing_only)
    return SymptomList(entries=[_read(e) for e in found[:limit]], total=len(found))


@router.post("/entries", response_model=SymptomRead, status_code=201)
def add_entry(body: SymptomCreate, db: Session = Depends(get_symptoms_db)):
    try:
        return _read(SymptomService(db).add(body.model_dump()))
    except SymptomError as e:
        raise _err(e)


@router.get("/entries/{entry_id}", response_model=SymptomRead)
def get_entry(entry_id: int, db: Session = Depends(get_symptoms_db)):
    try:
        return _read(SymptomService(db).get(entry_id))
    except SymptomError as e:
        raise _err(e)


@router.patch("/entries/{entry_id}", response_model=SymptomRead)
def update_entry(entry_id: int, body: SymptomUpdate, db: Session = Depends(get_symptoms_db)):
    """An end_time without end_day ends on the start day (next day if earlier than the start time).
    end_day and end_time both null: still going on."""
    try:
        return _read(SymptomService(db).update(entry_id, body.model_dump(exclude_unset=True)))
    except SymptomError as e:
        raise _err(e)


@router.delete("/entries/{entry_id}", status_code=204)
def delete_entry(entry_id: int, db: Session = Depends(get_symptoms_db)):
    try:
        SymptomService(db).delete(entry_id)
    except SymptomError as e:
        raise _err(e)
    return Response(status_code=204)
