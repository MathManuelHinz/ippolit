"""Symptom log models - health notes: which symptom, when it started and ended, how bad.

Like the food tables, these live in a separate database (settings.symptoms.url) with their own
declarative base and are created with create_all instead of Alembic. `day` is the local calendar
day the symptom started (no 04:00 shift as for the other daily values: start = day + time has to
read naturally); `time` the local start time (HH:MM) if known. `end_day`/`end_time` say when it
ended; both empty means it is still going on. created_at/updated_at are naive UTC.
"""

from __future__ import annotations

from sqlalchemy import Column, Date, DateTime, Integer, MetaData, String, Text
from sqlalchemy.orm import DeclarativeBase

from .base import convention


class SymptomsBase(DeclarativeBase):
    """Base class for all symptom models."""

    metadata = MetaData(naming_convention=convention)


class SymptomEntry(SymptomsBase):
    """One symptom episode, e.g. a headache from 14:00 to 17:30, severity 6."""

    __tablename__ = "symptom_entries"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, index=True)
    day = Column(Date, nullable=False, index=True)     # start day
    time = Column(String(5), nullable=True)           # start HH:MM local
    end_day = Column(Date, nullable=True)
    end_time = Column(String(5), nullable=True)       # end HH:MM local
    severity = Column(Integer, nullable=True)         # 1 (barely) .. 10 (worst)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)
