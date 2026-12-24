"""Dictated notes - what the `dictate` tool recorded, transcribed, tidied and summarised.

Like the food tables, these live in a separate database (settings.notes.url) with their
own declarative base and are created with create_all instead of Alembic. The audio stays
with the tool; ippolit only gets the texts.
"""

from __future__ import annotations

from sqlalchemy import Column, DateTime, Float, Integer, MetaData, String, Text
from sqlalchemy.orm import DeclarativeBase

from .base import convention


class NotesBase(DeclarativeBase):
    """Base class for all note models."""

    metadata = MetaData(naming_convention=convention)


class DictatedNote(NotesBase):
    """One dictated note."""

    __tablename__ = "dictated_notes"

    id = Column(Integer, primary_key=True, index=True)
    # The tool's name of the note (its folder, e.g. 2026-12-22_133631_shopping): sending
    # the same note again replaces it
    key = Column(String(120), nullable=False, unique=True, index=True)
    recorded_at = Column(DateTime, nullable=False, index=True)  # local time of the recording
    title = Column(String(200), nullable=True)
    summary = Column(Text, nullable=True)  # markdown; None if the note was not summarised
    text = Column(Text, nullable=True)  # the tidied text, markdown
    transcript = Column(Text, nullable=True)  # raw speech-to-text, the reference
    engine = Column(String(40), nullable=True)  # speech model
    model = Column(String(80), nullable=True)  # language model of the clean-up and summary
    audio_seconds = Column(Float, nullable=True)
    created_at = Column(DateTime, nullable=False)  # naive UTC
    updated_at = Column(DateTime, nullable=False)
    # Merging: the merged note is an ordinary note (key merged_...) whose text holds the original
    # texts; each source note points to it here and is hidden from the list until the merge is
    # undone. A merged note can itself be merged again (nested).
    merged_into_id = Column(Integer, nullable=True, index=True)
    merged_at = Column(DateTime, nullable=True)  # naive UTC; set on the merged note
