"""Entry models for the three types of tracked data."""

from __future__ import annotations

from typing import TYPE_CHECKING, List
from datetime import datetime, date

from sqlalchemy import (
    Column, Integer, Float, Boolean, Date, DateTime, 
    ForeignKey, UniqueConstraint
)
from sqlalchemy.orm import relationship, Mapped

from .base import Base

if TYPE_CHECKING:
    from .data_types import DataType


class ScalarEntry(Base):
    """Model for scalar values - single value per day (e.g., weight)."""
    
    __tablename__ = "scalar_entries"
    __table_args__ = (
        UniqueConstraint("data_type_id", "date", name="uq_scalar_data_type_date"),
    )
    
    id = Column(Integer, primary_key=True, index=True)
    data_type_id = Column(Integer, ForeignKey("data_types.id"), nullable=False)
    date = Column(Date, nullable=False, index=True)
    value = Column(Float, nullable=True)  # Allow NULL for unfilled entries
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    data_type: Mapped[DataType] = relationship("DataType", back_populates="scalar_entries")
    
    def __repr__(self) -> str:
        return f"<ScalarEntry(data_type_id={self.data_type_id}, date={self.date}, value={self.value})>"


class ArrayEntry(Base):
    """Model for array values - multiple values per day (e.g., caffeine doses)."""
    
    __tablename__ = "array_entries"
    __table_args__ = (
        UniqueConstraint("data_type_id", "date", name="uq_array_data_type_date"),
    )
    
    id = Column(Integer, primary_key=True, index=True)
    data_type_id = Column(Integer, ForeignKey("data_types.id"), nullable=False)
    date = Column(Date, nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    data_type: Mapped[DataType] = relationship("DataType", back_populates="array_entries")
    values = relationship("ArrayEntryValue", cascade="all, delete-orphan", lazy="selectin")
    
    def __repr__(self) -> str:
        return f"<ArrayEntry(data_type_id={self.data_type_id}, date={self.date}, values={len(self.values)})>"


class ArrayEntryValue(Base):
    """Individual values within an array entry."""
    
    __tablename__ = "array_entry_values"
    
    id = Column(Integer, primary_key=True, index=True)
    array_entry_id = Column(Integer, ForeignKey("array_entries.id"), nullable=False)
    value = Column(Float, nullable=False)
    position = Column(Integer, nullable=False)  # Order within the array
    
    def __repr__(self) -> str:
        return f"<ArrayEntryValue(array_entry_id={self.array_entry_id}, position={self.position}, value={self.value})>"


class TaskEntry(Base):
    """Model for boolean tasks - completed/not completed per day (e.g., dishes done)."""
    
    __tablename__ = "task_entries"
    __table_args__ = (
        UniqueConstraint("data_type_id", "date", name="uq_task_data_type_date"),
    )
    
    id = Column(Integer, primary_key=True, index=True)
    data_type_id = Column(Integer, ForeignKey("data_types.id"), nullable=False)
    date = Column(Date, nullable=False, index=True)
    completed = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    data_type: Mapped[DataType] = relationship("DataType", back_populates="task_entries")
    
    def __repr__(self) -> str:
        return f"<TaskEntry(data_type_id={self.data_type_id}, date={self.date}, completed={self.completed})>"