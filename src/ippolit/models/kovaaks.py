"""KovaaK's aim trainer models - one row per played run (a stats file of the game).

Like the timeseries tables, these live in a separate database
(settings.kovaaks.url) with their own declarative base and are created with
create_all instead of Alembic.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Column, DateTime, Float, Integer, LargeBinary, MetaData, String
from sqlalchemy.orm import DeclarativeBase

from .base import convention


class KovaaksBase(DeclarativeBase):
    """Base class for all KovaaK's models."""

    metadata = MetaData(naming_convention=convention)


class KovaaksRun(KovaaksBase):
    """One run of a scenario, imported from its "... Stats.csv" file."""

    __tablename__ = "kovaaks_runs"

    id = Column(Integer, primary_key=True, index=True)
    # The game's file name, unique per run, so a file is only imported once
    file_name = Column(String(500), unique=True, nullable=False, index=True)
    scenario = Column(String(300), nullable=True, index=True)
    played_at = Column(DateTime, nullable=True, index=True)  # local time of the playing PC
    score = Column(Float, nullable=True)
    accuracy = Column(Float, nullable=True)  # hits / shots, 0..1
    kind = Column(String(20), nullable=True)  # "tracking" or "flick"
    # The whole file (zlib compressed), so the values can be parsed again later
    raw = Column(LargeBinary, nullable=False)
    imported_at = Column(DateTime, nullable=False, default=datetime.now)

    def __repr__(self) -> str:
        return f"<KovaaksRun(scenario='{self.scenario}', played_at={self.played_at}, score={self.score})>"

