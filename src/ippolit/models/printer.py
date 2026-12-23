"""3D printer models - print jobs and state changes of the Bambu Lab printer.

Like the laundry tables, these live in a separate database (settings.bambu.url) with
their own declarative base and are created with create_all instead of Alembic.
All times are naive UTC.
"""

from __future__ import annotations

from sqlalchemy import Boolean, Column, Date, DateTime, Float, Integer, MetaData, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase

from .base import convention


class PrinterBase(DeclarativeBase):
    """Base class for all 3D printer models."""

    metadata = MetaData(naming_convention=convention)


class PrintJob(PrinterBase):
    """One print job, recorded while ippolit watched the printer."""

    __tablename__ = "print_jobs"
    __table_args__ = (UniqueConstraint("device_id", "started_at"),)

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String(30), nullable=False, index=True)  # serial number
    started_at = Column(DateTime, nullable=False, index=True)
    # True if ippolit first saw the job while it was already printing: the start is then
    # worked out from the progress and the remaining time the printer reported
    start_estimated = Column(Boolean, nullable=False, default=False)
    # When the job ended; None while it prints
    ended_at = Column(DateTime, nullable=True)
    # Last update while it printed (to estimate the end if ippolit was not running then)
    last_seen_at = Column(DateTime, nullable=False)
    name = Column(String(200), nullable=True)
    job_id = Column(String(40), nullable=True)  # the printer's own number of the job
    print_type = Column(String(20), nullable=True)  # cloud, local
    percent = Column(Integer, nullable=True)  # last reported progress
    remaining_s = Column(Integer, nullable=True)  # last reported remaining time
    layer = Column(Integer, nullable=True)  # last reported layer
    layers_total = Column(Integer, nullable=True)
    nozzle_temp = Column(Float, nullable=True)  # °C, highest target during the job
    bed_temp = Column(Float, nullable=True)  # °C, highest target during the job
    nozzle = Column(String(30), nullable=True)  # e.g. "0.4 mm HS01"
    # The spools the job printed from, as a JSON list (slot, material, colour and how much
    # the printer said was left on each at the start and at the last report)
    filaments = Column(Text, nullable=True)
    # Grams used, from the drop of "remaining" on those spools: the printer reports whole
    # percent of a spool, so for a 1 kg spool this moves in steps of 10 g. None if unknown,
    # which includes a job too small to move the percent.
    filament_g = Column(Float, nullable=True)
    result = Column(String(30), nullable=True)  # finished, failed, cancelled, not seen
    error_code = Column(Integer, nullable=True)  # the printer's print_error, if not 0


class PrinterState(PrinterBase):
    """A change of state, job or stage of the printer, with everything it reported."""

    __tablename__ = "printer_states"

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String(30), nullable=False, index=True)
    at = Column(DateTime, nullable=False, index=True)
    state = Column(String(20), nullable=True)  # gcode_state: IDLE, PREPARE, RUNNING, PAUSE, FINISH, FAILED
    job_name = Column(String(200), nullable=True)
    stage = Column(Integer, nullable=True)  # stg_cur
    raw = Column(Text, nullable=False)  # the status report as JSON


class PrinterWatch(PrinterBase):
    """How long the collector knew what the printer did on a day (connected to it, or sure
    that it was switched off), so that days it did not see are left unrecorded instead of
    being counted as zero prints. The same idea as LaundryWatch."""

    __tablename__ = "printer_watch"

    day = Column(Date, primary_key=True)  # local day, starting at 04:00
    seconds = Column(Integer, nullable=False, default=0)
