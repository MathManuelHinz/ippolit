"""Schemas for the dictated notes API."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class NoteWrite(BaseModel):
    """A note as the dictate tool sends it. Sending the same key again replaces the note."""

    recorded_at: datetime = Field(..., description="Local time of the recording")
    title: Optional[str] = Field(None, max_length=200)
    summary: Optional[str] = Field(None, max_length=200_000, description="Markdown")
    text: Optional[str] = Field(None, max_length=2_000_000, description="The tidied text, markdown")
    transcript: Optional[str] = Field(None, max_length=2_000_000, description="Raw speech-to-text")
    engine: Optional[str] = Field(None, max_length=40)
    model: Optional[str] = Field(None, max_length=80)
    audio_seconds: Optional[float] = Field(None, ge=0)


class MergedSource(BaseModel):
    """A note that went into a merged note."""

    id: int
    key: str
    recorded_at: datetime
    title: Optional[str] = None


class NoteListed(BaseModel):
    """A note in the list: with its summary, without the long texts."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str
    recorded_at: datetime
    title: Optional[str] = None
    summary: Optional[str] = None
    engine: Optional[str] = None
    model: Optional[str] = None
    audio_seconds: Optional[float] = None
    words: int = Field(0, description="Words of the tidied text (of the transcript if there is none)")
    excerpt: Optional[str] = Field(None, description="Start of the text, for a note without a summary")
    merged_into_id: Optional[int] = Field(None, description="Set while the note is part of a merged note (then hidden)")
    merged_at: Optional[datetime] = Field(None, description="Set on a merged note: when it was merged (UTC)")
    merged_from: List[MergedSource] = Field(default_factory=list,
                                              description="A merged note's source notes, oldest first")


class NoteRead(NoteListed):
    text: Optional[str] = None
    transcript: Optional[str] = None


class Notes(BaseModel):
    notes: List[NoteRead] = Field(..., description="text and transcript only with full=true")


class NoteMerge(BaseModel):
    """Notes to merge into one."""

    ids: List[int] = Field(..., min_length=2, max_length=50, description="Ids of the notes, at least two")
    title: Optional[str] = Field(None, max_length=200, description="Title of the merged note; the model writes one if empty")


class NoteUnmerged(BaseModel):
    """What undoing a merge gave back."""

    restored: List[NoteListed]


class InboxFile(BaseModel):
    """A voice recording uploaded from the website that the dictate tool has not finished yet
    (pending), or could not turn into a note (failed)."""
    file: str
    size: int = Field(..., description="bytes")
    uploaded_at: datetime = Field(..., description="local time")
    recorded_at: Optional[datetime] = Field(None, description="local time the recording started, from its name")
    error: Optional[str] = Field(None, description="why dictate gave up (failed only)")


class Inbox(BaseModel):
    pending: List[InboxFile]
    failed: List[InboxFile]


class AudioUploaded(BaseModel):
    file: InboxFile
    pending: int = Field(..., description="recordings waiting for dictate, this one included")
