"""Data types model - defines the types of data that can be tracked."""

from __future__ import annotations

import enum
from typing import TYPE_CHECKING, List

from sqlalchemy import Column, Integer, String, Enum as SQLEnum, Text
from sqlalchemy.orm import relationship, Mapped

from .base import Base

if TYPE_CHECKING:
    from .entries import ScalarEntry, ArrayEntry, TaskEntry


class DataKind(str, enum.Enum):
    """Enum defining the three types of data that can be tracked."""
    
    SCALAR = "scalar"    # Single value per day (e.g., weight)
    ARRAY = "array"      # Multiple values per day (e.g., caffeine doses)
    BOOLEAN = "boolean"  # Boolean task per day (e.g., dishes done)


class DataType(Base):
    """Model representing a trackable data type."""
    
    __tablename__ = "data_types"
    
    id: Mapped[int] = Column(Integer, primary_key=True, index=True)
    name: Mapped[str] = Column(String(100), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = Column(Text, nullable=True)
    data_kind: Mapped[DataKind] = Column(SQLEnum(DataKind), nullable=False)
    unit: Mapped[str | None] = Column(String(50), nullable=True)  # e.g., 'kg', 'mg', etc.
    
    # Relationships to entry types
    scalar_entries: Mapped[List[ScalarEntry]] = relationship(
        "ScalarEntry", back_populates="data_type", cascade="all, delete-orphan"
    )
    array_entries: Mapped[List[ArrayEntry]] = relationship(
        "ArrayEntry", back_populates="data_type", cascade="all, delete-orphan"
    )
    task_entries: Mapped[List[TaskEntry]] = relationship(
        "TaskEntry", back_populates="data_type", cascade="all, delete-orphan"
    )
    
    def __repr__(self) -> str:
        return f"<DataType(name='{self.name}', kind='{self.data_kind.value}')>"