"""Robot vacuum models - cleaning runs and state changes of the MOVA robot.

Like the laundry tables, these live in a separate database (settings.mova.url) with
their own declarative base and are created with create_all instead of Alembic.
All times are naive UTC.
"""

from __future__ import annotations

from sqlalchemy import Column, Date, DateTime, Float, Integer, MetaData, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase

from .base import convention


class VacuumBase(DeclarativeBase):
    """Base class for all robot vacuum models."""

    metadata = MetaData(naming_convention=convention)


class VacuumRun(VacuumBase):
    """One cleaning run of the robot, recorded while ippolit watched it."""

    __tablename__ = "vacuum_runs"
    __table_args__ = (UniqueConstraint("device_id", "started_at"),)

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String(40), nullable=False, index=True)  # the cloud's id of the robot
    started_at = Column(DateTime, nullable=False, index=True)
    ended_at = Column(DateTime, nullable=True)  # None while it cleans
    last_seen_at = Column(DateTime, nullable=False)
    # What the robot itself counts for the run (it leaves out washing the mop and charging)
    cleaning_minutes = Column(Float, nullable=True)
    area_m2 = Column(Float, nullable=True)
    task = Column(Integer, nullable=True)  # the robot's task_status code while it ran
    suction = Column(Integer, nullable=True)
    water = Column(Integer, nullable=True)
    battery_start = Column(Integer, nullable=True)
    battery_end = Column(Integer, nullable=True)
    error = Column(Integer, nullable=True)  # an error code seen during the run
    end_state = Column(String(40), nullable=True)  # what the robot did when the run ended
    # The robot's lifetime counters at the start and the end, to check its own bookkeeping
    # against the runs recorded here (cleanings, minutes, m2)
    count_start = Column(Integer, nullable=True)
    count_end = Column(Integer, nullable=True)
    total_minutes_start = Column(Integer, nullable=True)
    total_minutes_end = Column(Integer, nullable=True)
    total_area_start = Column(Integer, nullable=True)
    total_area_end = Column(Integer, nullable=True)


class VacuumState(VacuumBase):
    """A change of state, task or error of the robot, with everything it reported."""

    __tablename__ = "vacuum_states"

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String(40), nullable=False, index=True)
    at = Column(DateTime, nullable=False, index=True)
    state = Column(Integer, nullable=True)
    state_text = Column(String(40), nullable=True)
    task = Column(Integer, nullable=True)
    error = Column(Integer, nullable=True)
    raw = Column(Text, nullable=False)  # the properties as JSON


class VacuumWatch(VacuumBase):
    """How long the collector heard from the robot on a day, so that days it did not see
    are left unrecorded instead of being counted as zero runs. The same idea as LaundryWatch."""

    __tablename__ = "vacuum_watch"

    day = Column(Date, primary_key=True)  # local day, starting at 04:00
    seconds = Column(Integer, nullable=False, default=0)
