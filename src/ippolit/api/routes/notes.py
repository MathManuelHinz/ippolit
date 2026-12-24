"""API routes for the dictated notes: the `dictate` tool sends them, the Notes tab lists them.

Merging: several notes become one new note. The local language model writes its summary; its
text holds the original tidied texts (and its transcript the raw transcripts), each under a heading
with the note's title and time. The source notes are kept unchanged but hidden from the list
(merged_into_id); undoing the merge shows them again and removes the merged note.

Recordings from the website (the phone): POST /notes/audio puts the file into the inbox folder
(settings.notes.inbox) as <YYYY-mm-dd_HHMMSS>[_name].<ext>, the local time the recording started.
The dictate tool on the PC watches that folder, makes a note of each file (which it sends here as
usual) and takes the file away; a file it cannot use goes to <inbox>/failed with a .error.txt.
"""

import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path as FilePath
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, Query, Response, UploadFile
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ...config import settings
from ...database import get_notes_db
from ...models import DictatedNote
from ...schemas.notes import (AudioUploaded, Inbox, InboxFile, MergedSource, NoteListed, NoteMerge, NoteRead, Notes,
                              NoteUnmerged, NoteWrite)
from ...services import llm

router = APIRouter(prefix="/notes", tags=["Dictated notes"])

EXCERPT_CHARS = 300
MAX_MERGE_WORDS = 60_000  # what the model is given at once; far more than a day of dictation
KEY = Path(..., min_length=1, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")

MERGE_PROMPT = """You combine several dictated notes of one person into one summary for that person. Use only what is in the notes.

The notes come oldest first; each starts with a line "=== Note N of M, recorded <time>: <title> ===".
Later notes often update, extend or correct earlier ones: where notes disagree, the later note counts. Keep names exactly as the notes write them.

Write Markdown with exactly these parts, in the main language of the notes:
# <a short title for all the notes together>
## Summary
3-8 sentences or bullet points with the main content of all notes together, as it stands after the latest note.
## Key points
Bullet points: decisions, facts, numbers, names, ideas worth keeping.
## To-dos
Bullet points of things the speaker says they must or want to do, with dates if mentioned. Write "None mentioned." if there are none.
## Open questions
Bullet points of things the speaker is unsure about or wants to find out. Write "None mentioned." if there are none.

Do not invent anything and do not give advice. No text before the title or after the last part."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _sources(db: Session, ids: List[int]) -> Dict[int, List[DictatedNote]]:
    """The source notes of these (merged) notes, oldest first, by merged note id."""
    out: Dict[int, List[DictatedNote]] = {}
    if ids:
        for n in (db.query(DictatedNote).filter(DictatedNote.merged_into_id.in_(ids))
                  .order_by(DictatedNote.recorded_at).all()):
            out.setdefault(n.merged_into_id, []).append(n)
    return out


def _listed(note: DictatedNote, sources: Optional[List[DictatedNote]] = None) -> dict:
    body = note.text or note.transcript or ""
    excerpt = " ".join(body.split())
    return {
        "id": note.id, "key": note.key, "recorded_at": note.recorded_at, "title": note.title,
        "summary": note.summary, "engine": note.engine, "model": note.model,
        "audio_seconds": note.audio_seconds, "words": len(body.split()),
        "excerpt": (excerpt[:EXCERPT_CHARS] + (" …" if len(excerpt) > EXCERPT_CHARS else "")) or None,
        "merged_into_id": note.merged_into_id, "merged_at": note.merged_at,
        "merged_from": [MergedSource(id=s.id, key=s.key, recorded_at=s.recorded_at, title=s.title)
                        for s in sources or []],
    }


def _read(db: Session, note: DictatedNote) -> NoteRead:
    return NoteRead(**_listed(note, _sources(db, [note.id]).get(note.id)), text=note.text, transcript=note.transcript)


def _get(db: Session, note_id: int) -> DictatedNote:
    note = db.get(DictatedNote, note_id)
    if note is None:
        raise HTTPException(status_code=404, detail="No such note")
    return note


def _heading(note: DictatedNote) -> str:
    return f"{note.title or note.key} · {note.recorded_at:%a %d.%m.%Y %H:%M}"


def _restore(db: Session, merged: DictatedNote) -> List[DictatedNote]:
    """Show the source notes of a merged note again; the caller deletes the merged note."""
    sources = _sources(db, [merged.id]).get(merged.id, [])
    for s in sources:
        s.merged_into_id = None
    return sources


@router.get("", response_model=Notes)
def list_notes(days: int = Query(0, ge=0, description="Only notes of the last days (0 = all)"),
               q: Optional[str] = Query(None, max_length=100, description="Only notes with this text"),
               full: bool = Query(False, description="With the tidied text and the raw transcript"),
               merged: bool = Query(False, description="Also the notes hidden in a merged note"),
               db: Session = Depends(get_notes_db)) -> Notes:
    """The notes with their summaries, newest first. Notes that went into a merged note are left
    out (their texts are in the merged note) unless merged=true."""
    query = db.query(DictatedNote)
    if not merged:
        query = query.filter(DictatedNote.merged_into_id.is_(None))
    if days:
        query = query.filter(DictatedNote.recorded_at >= datetime.now() - timedelta(days=days))
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(DictatedNote.title.ilike(like), DictatedNote.summary.ilike(like),
                                 DictatedNote.text.ilike(like), DictatedNote.transcript.ilike(like)))
    notes = query.order_by(DictatedNote.recorded_at.desc()).all()
    sources = _sources(db, [n.id for n in notes if n.merged_at is not None])
    return Notes(notes=[NoteRead(**_listed(n, sources.get(n.id)), text=n.text if full else None,
                                 transcript=n.transcript if full else None) for n in notes])


# --- recordings from the website (the dictate tool turns them into notes) ---------------------------

AUDIO_TYPES = {  # file extension -> content types that mean it
    "webm": ("audio/webm", "video/webm"), "weba": (), "ogg": ("audio/ogg",), "oga": (), "opus": ("audio/opus",),
    "m4a": ("audio/mp4", "audio/x-m4a", "audio/m4a"), "mp4": ("video/mp4",), "aac": ("audio/aac",),
    "mp3": ("audio/mpeg", "audio/mp3"), "wav": ("audio/wav", "audio/x-wav", "audio/wave"), "flac": ("audio/flac",),
    "amr": ("audio/amr",), "3gp": ("audio/3gpp", "video/3gpp"), "3ga": (), "mka": ("audio/x-matroska",),
}
INBOX_NAME = re.compile(r"^(\d{4}-\d\d-\d\d_\d{6})(?:-\d+)?(?:_[a-z0-9-]+)?\.([a-z0-9]+)$")
INBOX_FILE = Path(..., pattern=INBOX_NAME.pattern)


def _inbox() -> FilePath:
    return FilePath(settings.notes.inbox)


def _slug(text: str) -> str:
    """As the dictate tool names its notes."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


def _extension(filename: Optional[str], content_type: Optional[str]) -> Optional[str]:
    ext = FilePath(filename or "").suffix.lower().lstrip(".")
    if ext in AUDIO_TYPES:
        return ext
    kind = (content_type or "").split(";")[0].strip().lower()
    return next((e for e, kinds in AUDIO_TYPES.items() if kind in kinds), None)


def _inbox_file(path: FilePath, error: Optional[str] = None) -> InboxFile:
    stat = path.stat()
    match = INBOX_NAME.match(path.name)
    recorded = datetime.strptime(match.group(1), "%Y-%m-%d_%H%M%S") if match else None
    return InboxFile(file=path.name, size=stat.st_size, uploaded_at=datetime.fromtimestamp(stat.st_mtime),
                     recorded_at=recorded, error=error)


def _pending() -> List[FilePath]:
    folder = _inbox()
    return sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")) if folder.is_dir() else []


@router.post("/audio", response_model=AudioUploaded, status_code=201)
async def upload_audio(
    file: UploadFile = File(..., description="the recording (webm, ogg, m4a, mp3, wav, ...)"),
    name: Optional[str] = Form(None, max_length=200, description="a few words for the note's folder name"),
    recorded_at: Optional[datetime] = Form(None, description="local time the recording started; default: now"),
) -> AudioUploaded:
    """Take a recording for the dictate tool on the PC; the note appears in the list once it has
    transcribed and summarised it (a minute or two for a short one)."""
    ext = _extension(file.filename, file.content_type)
    if ext is None:
        raise HTTPException(status_code=415, detail=f"not an audio file I know ({file.filename or file.content_type})")
    now = datetime.now()
    when = recorded_at if recorded_at is None or recorded_at.tzinfo is None else recorded_at.astimezone().replace(tzinfo=None)
    if when is None or not now - timedelta(days=7) <= when <= now + timedelta(minutes=5):
        when = now  # a wrong phone clock must not file the note somewhere else
    base = when.strftime("%Y-%m-%d_%H%M%S")
    label = f"_{_slug(name)}" if name and _slug(name) else ""
    folder = _inbox()
    incoming = folder / ".incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    taken = {p.name.split(".")[0] for p in [*folder.glob("*.*"), *folder.glob("failed/*.*")]}
    stem, n = f"{base}{label}", 1
    while stem in taken:
        n += 1
        stem = f"{base}-{n}{label}"
    part = incoming / f"{stem}.{ext}"
    limit, size = settings.notes.max_audio_mb * 1024 * 1024, 0
    try:
        with part.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(status_code=413, detail=f"larger than {settings.notes.max_audio_mb} MB")
                out.write(chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="the recording is empty")
        target = folder / part.name
        os.replace(part, target)  # whole, or not at all: dictate never sees half a file
    finally:
        part.unlink(missing_ok=True)
    return AudioUploaded(file=_inbox_file(target), pending=len(_pending()))


@router.get("/inbox", response_model=Inbox)
def get_inbox() -> Inbox:
    """Recordings dictate has not finished yet, and those it could not use."""
    failed_dir = _inbox() / "failed"
    failed = []
    if failed_dir.is_dir():
        for p in sorted(failed_dir.iterdir()):
            if p.is_file() and not p.name.endswith(".error.txt") and not p.name.startswith("."):
                err = p.with_name(p.name + ".error.txt")
                failed.append(_inbox_file(p, err.read_text().strip()[:500] if err.exists() else None))
    return Inbox(pending=[_inbox_file(p) for p in _pending()], failed=failed)


@router.post("/inbox/failed/{file}/retry", response_model=InboxFile)
def retry_audio(file: str = INBOX_FILE) -> InboxFile:
    """Give a recording dictate could not use another try (e.g. after the model server was down)."""
    src = _inbox() / "failed" / file
    if not src.is_file():
        raise HTTPException(status_code=404, detail=f"no failed recording {file}")
    target = _inbox() / file
    os.replace(src, target)
    src.with_name(file + ".error.txt").unlink(missing_ok=True)
    return _inbox_file(target)


@router.post("/inbox/failed/{file}/discard", status_code=204)
def discard_audio(file: str = INBOX_FILE) -> Response:
    """Take a failed recording off the list. Nothing is deleted: it moves to failed/discarded."""
    src = _inbox() / "failed" / file
    if not src.is_file():
        raise HTTPException(status_code=404, detail=f"no failed recording {file}")
    target = src.parent / "discarded"
    target.mkdir(exist_ok=True)
    os.replace(src, target / file)
    err = src.with_name(file + ".error.txt")
    if err.exists():
        os.replace(err, target / err.name)
    return Response(status_code=204)


@router.post("/merge", response_model=NoteRead, status_code=201)
def merge_notes(body: NoteMerge, db: Session = Depends(get_notes_db)) -> NoteRead:
    """Merge notes into a new one: the local model summarises them all, the text holds the
    original texts. The source notes are hidden until the merge is undone. Takes as long as the
    model needs (a minute or two, more if it has to be loaded first)."""
    ids = list(dict.fromkeys(body.ids))
    if len(ids) < 2:
        raise HTTPException(status_code=422, detail="Choose at least two different notes")
    notes = db.query(DictatedNote).filter(DictatedNote.id.in_(ids)).order_by(DictatedNote.recorded_at).all()
    missing = set(ids) - {n.id for n in notes}
    if missing:
        raise HTTPException(status_code=404, detail=f"No such note: {', '.join(map(str, sorted(missing)))}")
    hidden = [n for n in notes if n.merged_into_id is not None]
    if hidden:
        raise HTTPException(status_code=409, detail="Already part of a merged note: "
                            + ", ".join(n.title or n.key for n in hidden))
    if sum(len((n.text or n.transcript or "").split()) for n in notes) > MAX_MERGE_WORDS:
        raise HTTPException(status_code=422, detail=f"Too much text for one merge (over {MAX_MERGE_WORDS} words)")

    prompt_text = "\n\n".join(
        f"=== Note {i} of {len(notes)}, recorded {n.recorded_at:%a %d.%m.%Y %H:%M}: {n.title or 'no title'} ===\n\n"
        f"{(n.text or n.transcript or '(empty)').strip()}"
        for i, n in enumerate(notes, 1))
    try:
        summary, model = llm.ask(MERGE_PROMPT, prompt_text)
    except llm.LlmError as e:
        raise HTTPException(status_code=503, detail=f"Not merged: {e}")

    lines = summary.splitlines()
    title_at = next((i for i, line in enumerate(lines) if line.startswith("# ")), None)
    if body.title and body.title.strip():
        title = body.title.strip()
        if title_at is not None:
            lines[title_at] = f"# {title}"
        else:
            lines.insert(0, f"# {title}")
        summary = "\n".join(lines)
    else:
        title = lines[title_at][2:].strip() if title_at is not None else "Merged notes"

    # The model took its time: someone may have merged or removed one of the notes meanwhile
    db.expire_all()
    current = db.query(DictatedNote).filter(DictatedNote.id.in_(ids)).all()
    if len(current) != len(ids) or any(n.merged_into_id is not None for n in current):
        raise HTTPException(status_code=409, detail="The notes changed while the model was writing; nothing merged")

    now = _now()
    engines = {n.engine for n in notes}
    seconds = [n.audio_seconds for n in notes if n.audio_seconds]
    transcripts = [n for n in notes if n.transcript]
    merged = DictatedNote(
        key=f"merged_{datetime.now():%Y-%m-%d_%H%M%S}_{notes[0].id}",
        recorded_at=max(n.recorded_at for n in notes),
        title=title[:200],
        summary=summary,
        text="\n\n".join(f"## {_heading(n)}\n\n{(n.text or n.transcript or '(empty)').strip()}" for n in notes),
        transcript="\n\n".join(f"## {_heading(n)}\n\n{n.transcript.strip()}" for n in transcripts) or None,
        engine=engines.pop() if len(engines) == 1 else None,
        model=model[:80],
        audio_seconds=round(sum(seconds), 1) if seconds else None,
        created_at=now, updated_at=now, merged_at=now,
    )
    db.add(merged)
    db.flush()
    for n in current:
        n.merged_into_id = merged.id
    db.commit()
    return _read(db, merged)


@router.post("/{note_id}/unmerge", response_model=NoteUnmerged)
def unmerge_note(note_id: int, db: Session = Depends(get_notes_db)) -> NoteUnmerged:
    """Undo a merge: the source notes are shown again as they were, the merged note is removed."""
    merged = _get(db, note_id)
    if merged.merged_at is None:
        raise HTTPException(status_code=409, detail="This note is not a merged note")
    if merged.merged_into_id is not None:
        raise HTTPException(status_code=409, detail="This merged note is itself part of a merged note; undo that one first")
    restored = _restore(db, merged)
    db.delete(merged)
    db.commit()
    sources = _sources(db, [n.id for n in restored])
    return NoteUnmerged(restored=[NoteListed(**_listed(n, sources.get(n.id))) for n in restored])


@router.get("/{note_id}", response_model=NoteRead)
def get_note(note_id: int, db: Session = Depends(get_notes_db)) -> NoteRead:
    """One note with its tidied text and raw transcript (also a note hidden in a merged one)."""
    return _read(db, _get(db, note_id))


@router.put("/{key}", response_model=NoteListed)
def put_note(body: NoteWrite, response: Response, key: str = KEY, db: Session = Depends(get_notes_db)) -> NoteListed:
    """Store a note, or replace the one with this key (201 if it is new). A note that is part of a
    merged note stays hidden; the merged note keeps the text it had when it was merged."""
    now = _now()
    note = db.query(DictatedNote).filter(DictatedNote.key == key).first()
    if note is None:
        note = DictatedNote(key=key, created_at=now)
        db.add(note)
        response.status_code = 201
    for field, value in body.model_dump().items():
        setattr(note, field, value.replace(tzinfo=None) if isinstance(value, datetime) else value)
    note.updated_at = now
    db.commit()
    return NoteListed(**_listed(note, _sources(db, [note.id]).get(note.id)))


@router.delete("/{note_id}", status_code=204)
def delete_note(note_id: int, db: Session = Depends(get_notes_db)) -> Response:
    """Remove a note from ippolit (the tool's files stay). Removing a merged note shows its source
    notes again, as undoing the merge does."""
    note = _get(db, note_id)
    if note.merged_at is not None:
        _restore(db, note)
    db.delete(note)
    db.commit()
    return Response(status_code=204)
