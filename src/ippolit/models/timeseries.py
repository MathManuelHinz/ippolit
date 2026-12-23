"""Timeseries models - full-resolution sensor data stored in 30-minute chunks.

These tables live in a separate database (settings.timeseries.url) so the
main, git-tracked database stays small. They therefore use their own
declarative base and are created with create_all instead of Alembic.
"""

from __future__ import annotations

from typing import List
from datetime import datetime

from sqlalchemy import (
    Column, Integer, String, Text, DateTime, LargeBinary,
    ForeignKey, UniqueConstraint, MetaData
)
from sqlalchemy.orm import DeclarativeBase, relationship, Mapped

from .base import convention


class TimeseriesBase(DeclarativeBase):
    """Base class for all timeseries models."""

    metadata = MetaData(naming_convention=convention)


class Timeseries(TimeseriesBase):
    """A single measured signal, e.g. CO2 of the indoor monitor."""

    __tablename__ = "timeseries"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False, index=True)
    description = Column(Text, nullable=True)
    unit = Column(String(50), nullable=True)
    device_serial = Column(String(50), nullable=False)
    field = Column(String(100), nullable=False)        # field in the local /measures/current response
    cloud_field = Column(String(100), nullable=False)  # field in the AirGradient cloud API response

    chunks: Mapped[List[TimeseriesChunk]] = relationship(
        "TimeseriesChunk", back_populates="timeseries", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Timeseries(name='{self.name}', device='{self.device_serial}', field='{self.field}')>"


class TimeseriesChunk(TimeseriesBase):
    """All points of one timeseries within one 30-minute block.

    `data` holds the points in the binary format of
    services.timeseries_service.encode_points.
    """

    __tablename__ = "timeseries_chunks"
    __table_args__ = (
        UniqueConstraint("timeseries_id", "chunk_start", name="uq_timeseries_chunk_start"),
    )

    id = Column(Integer, primary_key=True, index=True)
    timeseries_id = Column(Integer, ForeignKey("timeseries.id"), nullable=False)
    chunk_start = Column(DateTime, nullable=False, index=True)  # UTC, aligned to 30 minutes
    point_count = Column(Integer, nullable=False)
    data = Column(LargeBinary, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    timeseries: Mapped[Timeseries] = relationship("Timeseries", back_populates="chunks")

    def __repr__(self) -> str:
        return f"<TimeseriesChunk(timeseries_id={self.timeseries_id}, start={self.chunk_start}, points={self.point_count})>"
