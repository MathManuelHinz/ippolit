"""Door models - contact sensors (Zigbee, through Zigbee2MQTT) and each opening and closing.

Like the printer tables, these live in a separate database (settings.zigbee.url) with
their own declarative base and are created with create_all instead of Alembic.
All times are naive UTC.
"""

from __future__ import annotations

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, MetaData, String, Text
from sqlalchemy.orm import DeclarativeBase

from .base import convention


class DoorsBase(DeclarativeBase):
    """Base class for all door models."""

    metadata = MetaData(naming_convention=convention)


class DoorSensor(DoorsBase):
    """A contact sensor and what it last reported. Kept by its IEEE address, so renaming
    it in Zigbee2MQTT keeps its history."""

    __tablename__ = "door_sensors"

    id = Column(Integer, primary_key=True, index=True)
    ieee = Column(String(24), nullable=False, unique=True)  # e.g. 0xa4c138...
    name = Column(String(100), nullable=False)  # friendly name in Zigbee2MQTT
    model = Column(String(50), nullable=True)  # e.g. SNZB-04P
    is_open = Column(Boolean, nullable=True)  # None until it first reported
    changed_at = Column(DateTime, nullable=True)  # when it last opened or closed
    battery = Column(Integer, nullable=True)  # percent
    voltage = Column(Integer, nullable=True)  # mV
    linkquality = Column(Integer, nullable=True)  # 0-255
    tamper = Column(Boolean, nullable=True)  # the cover is off
    last_seen_at = Column(DateTime, nullable=True)  # last message of the sensor
    last_report = Column(Text, nullable=True)  # that message as JSON


class DoorEvent(DoorsBase):
    """The door was opened or closed."""

    __tablename__ = "door_events"

    id = Column(Integer, primary_key=True, index=True)
    sensor_id = Column(Integer, nullable=False, index=True)
    at = Column(DateTime, nullable=False, index=True)
    is_open = Column(Boolean, nullable=False)
    # True if ippolit only learned of the change after a restart (from the last message the
    # broker kept): the time is then when the sensor last spoke, which can be later than
    # the change itself, and changes in between were not seen
    late = Column(Boolean, nullable=False, default=False)
    battery = Column(Float, nullable=True)
    # Set by the user on an opening: nobody left or came in (e.g. a parcel was taken in), so
    # presence signals of this door do not flip for it
    not_leaving = Column(Boolean, nullable=True, default=False)


class PresenceSignal(DoorsBase):
    """Whether someone is at home, worked out from a door: every opening of the door flips it
    (leaving, then coming back), except openings marked not_leaving. Where it starts, and any
    correction, is a PresenceMark."""

    __tablename__ = "presence_signals"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, unique=True)  # e.g. "Manuel indoors"
    sensor_id = Column(Integer, nullable=False)  # the door


class PresenceMark(DoorsBase):
    """The state of a presence signal set by hand at a moment (its start, or a correction);
    from there the door's openings flip it again."""

    __tablename__ = "presence_marks"

    id = Column(Integer, primary_key=True, index=True)
    signal_id = Column(Integer, nullable=False, index=True)
    at = Column(DateTime, nullable=False, index=True)
    indoors = Column(Boolean, nullable=False)
