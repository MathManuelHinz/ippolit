"""Laundry models - runs and state changes of the Miele washer and dryer.

Like the car tables, these live in a separate database (settings.miele.url) with
their own declarative base and are created with create_all instead of Alembic.
All times are naive UTC.
"""

from __future__ import annotations

from sqlalchemy import Boolean, Column, Date, DateTime, Float, Integer, MetaData, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase

from .base import convention


class LaundryBase(DeclarativeBase):
    """Base class for all laundry models."""

    metadata = MetaData(naming_convention=convention)


class LaundryRun(LaundryBase):
    """One program run of a machine, recorded while ippolit watched it."""

    __tablename__ = "laundry_runs"
    __table_args__ = (UniqueConstraint("device_id", "started_at"),)

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String(20), nullable=False, index=True)  # fabrication number
    device = Column(String(30), nullable=False)  # washer, dryer
    started_at = Column(DateTime, nullable=False, index=True)
    # When the program ended; None while it runs
    ended_at = Column(DateTime, nullable=True)
    # Last update while it ran (to estimate the end if ippolit was not running then)
    last_seen_at = Column(DateTime, nullable=False)
    program = Column(String(100), nullable=True)
    program_type = Column(String(100), nullable=True)
    temperature = Column(Float, nullable=True)  # °C, washer
    spin_speed = Column(Integer, nullable=True)  # rpm, washer
    drying_step = Column(String(50), nullable=True)  # dryer
    remaining_s = Column(Integer, nullable=True)  # last reported remaining time
    energy_kwh = Column(Float, nullable=True)  # only if the machine reports it
    water_l = Column(Float, nullable=True)
    end_status = Column(String(50), nullable=True)  # e.g. Finished, Programme interrupted
    # False until the machine has left the end state (it may still report the consumption)
    finished = Column(Boolean, nullable=False, default=False)
    # True for a run the user recorded by hand, because Miele's cloud was unreachable while it
    # ran. Nullable because add_missing_columns adds the column without a default, so rows
    # written before this existed read as None: always read it as bool(run.manual).
    manual = Column(Boolean, nullable=True, default=False)


class LaundryState(LaundryBase):
    """A change of status, program or phase of a machine, with everything it reported."""

    __tablename__ = "laundry_states"

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String(20), nullable=False, index=True)
    at = Column(DateTime, nullable=False, index=True)
    status = Column(Integer, nullable=True)
    status_text = Column(String(50), nullable=True)
    program = Column(String(100), nullable=True)
    phase = Column(String(100), nullable=True)
    raw = Column(Text, nullable=False)  # ident and state of the device as JSON


class LaundryWatch(LaundryBase):
    """How long the collector was connected to Miele on a day, so that days it did not see
    are left unrecorded instead of being counted as zero runs.

    Without this, a Miele outage would write a confident "0 runs" for every day it covered:
    daily_values() fills every day from the first one on with 0 and then adds the runs it
    recorded, and a day it never watched has none.
    """

    __tablename__ = "laundry_watch"

    day = Column(Date, primary_key=True)  # local day, starting at 04:00, like LaundryRun
    seconds = Column(Integer, nullable=False, default=0)  # connected time on that day
