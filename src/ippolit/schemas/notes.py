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


class NoteRead(NoteListed):
    text: Optional[str] = None
    transcript: Optional[str] = None


class Notes(BaseModel):
    notes: List[NoteRead] = Field(..., description="text and transcript only with full=true")
