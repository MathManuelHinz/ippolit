"""KovaaK's aim trainer models - one row per played run (a stats file of the game).

Like the timeseries tables, these live in a separate database
(settings.kovaaks.url) with their own declarative base and are created with
create_all instead of Alembic.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Column, Date, DateTime, Float, Integer, LargeBinary, MetaData, String, Text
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
    kills = Column(Integer, nullable=True)  # "Kills:" of the file (0 in pure tracking scenarios)
    # Start of the run ("Challenge Start:"); played_at, from the file name, is its end
    started_at = Column(DateTime, nullable=True)
    # The whole file (zlib compressed), so the values can be parsed again later
    raw = Column(LargeBinary, nullable=False)
    imported_at = Column(DateTime, nullable=False, default=datetime.now)

    def __repr__(self) -> str:
        return f"<KovaaksRun(scenario='{self.scenario}', played_at={self.played_at}, score={self.score})>"


class KovaaksGoal(KovaaksBase):
    """A coaching goal: one scenario, one cue and target numbers, for a while (about two weeks).
    A day is judged by the middle of its first three runs of the scenario (see KovaaksService.daily)."""

    __tablename__ = "kovaaks_goals"

    id = Column(Integer, primary_key=True, index=True)
    scenario = Column(String(300), nullable=False, index=True)
    cue = Column(Text, nullable=True)  # what to think of while playing, e.g. "Get in front, let it touch, click"
    started_on = Column(Date, nullable=False)  # first day of the focus (days start at 04:00)
    ended_on = Column(Date, nullable=True)  # last day; None while it is the current focus
    target_score = Column(Float, nullable=True)
    target_accuracy = Column(Float, nullable=True)  # 0..1
    target_kills = Column(Integer, nullable=True)  # at least this many
    # Where it started, as the coach measured it; missing ones are measured from the runs
    baseline_score = Column(Float, nullable=True)
    baseline_accuracy = Column(Float, nullable=True)  # 0..1
    baseline_kills = Column(Integer, nullable=True)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)
    updated_at = Column(DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

