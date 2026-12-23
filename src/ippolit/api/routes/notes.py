"""API routes for the dictated notes: the `dictate` tool sends them, the Notes tab lists them."""

from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ...database import get_notes_db
from ...models import DictatedNote
from ...schemas.notes import NoteListed, NoteRead, Notes, NoteWrite

router = APIRouter(prefix="/notes", tags=["Dictated notes"])

EXCERPT_CHARS = 300
KEY = Path(..., min_length=1, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def _listed(note: DictatedNote) -> dict:
    body = note.text or note.transcript or ""
    excerpt = " ".join(body.split())
    return {
        "id": note.id, "key": note.key, "recorded_at": note.recorded_at, "title": note.title,
        "summary": note.summary, "engine": note.engine, "model": note.model,
        "audio_seconds": note.audio_seconds, "words": len(body.split()),
        "excerpt": (excerpt[:EXCERPT_CHARS] + (" …" if len(excerpt) > EXCERPT_CHARS else "")) or None,
    }


def _get(db: Session, note_id: int) -> DictatedNote:
    note = db.get(DictatedNote, note_id)
    if note is None:
        raise HTTPException(status_code=404, detail="No such note")
    return note


@router.get("", response_model=Notes)
def list_notes(days: int = Query(0, ge=0, description="Only notes of the last days (0 = all)"),
               q: Optional[str] = Query(None, max_length=100, description="Only notes with this text"),
               full: bool = Query(False, description="With the tidied text and the raw transcript"),
               db: Session = Depends(get_notes_db)) -> Notes:
    """The notes with their summaries, newest first."""
    query = db.query(DictatedNote)
    if days:
        query = query.filter(DictatedNote.recorded_at >= datetime.now() - timedelta(days=days))
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(DictatedNote.title.ilike(like), DictatedNote.summary.ilike(like),
                                 DictatedNote.text.ilike(like), DictatedNote.transcript.ilike(like)))
    return Notes(notes=[NoteRead(**_listed(n), text=n.text if full else None, transcript=n.transcript if full else None)
                        for n in query.order_by(DictatedNote.recorded_at.desc()).all()])


@router.get("/{note_id}", response_model=NoteRead)
def get_note(note_id: int, db: Session = Depends(get_notes_db)) -> NoteRead:
    """One note with its tidied text and raw transcript."""
    note = _get(db, note_id)
    return NoteRead(**_listed(note), text=note.text, transcript=note.transcript)


@router.put("/{key}", response_model=NoteListed)
def put_note(body: NoteWrite, response: Response, key: str = KEY, db: Session = Depends(get_notes_db)) -> NoteListed:
    """Store a note, or replace the one with this key (201 if it is new)."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    note = db.query(DictatedNote).filter(DictatedNote.key == key).first()
    if note is None:
        note = DictatedNote(key=key, created_at=now)
        db.add(note)
        response.status_code = 201
    for field, value in body.model_dump().items():
        setattr(note, field, value.replace(tzinfo=None) if isinstance(value, datetime) else value)
    note.updated_at = now
    db.commit()
    return NoteListed(**_listed(note))


@router.delete("/{note_id}", status_code=204)
def delete_note(note_id: int, db: Session = Depends(get_notes_db)) -> Response:
    """Remove a note from ippolit (the tool's files stay)."""
    db.delete(_get(db, note_id))
    db.commit()
    return Response(status_code=204)
