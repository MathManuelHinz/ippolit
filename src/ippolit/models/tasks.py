"""Task models - to-dos with tags, a planned day, a due day and the day they were done.

Like the laundry tables, these live in a separate database (settings.tasks.url) with
their own declarative base and are created with create_all instead of Alembic.
Days (planned, due, completed) are local dates; created_at and updated_at are naive UTC.
"""

from __future__ import annotations

from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, MetaData, String, Table, Text
from sqlalchemy.orm import DeclarativeBase, relationship

from .base import convention


class TasksBase(DeclarativeBase):
    """Base class for all task models."""

    metadata = MetaData(naming_convention=convention)


task_tags = Table(
    "task_tags",
    TasksBase.metadata,
    Column("task_id", Integer, ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", Integer, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
)


class Tag(TasksBase):
    """A tag; the predefined ones are created with the database, more can be added."""

    __tablename__ = "tags"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), unique=True, nullable=False)
    color = Column(String(7), nullable=False)  # #rrggbb


class Task(TasksBase):
    """One task. It is done when completed_date is set."""

    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False)
    notes = Column(Text, nullable=True)
    planned_date = Column(Date, nullable=True, index=True)  # the day you want to do it
    due_date = Column(Date, nullable=True, index=True)  # the day it has to be done by
    completed_date = Column(Date, nullable=True, index=True)
    # Routine tasks (ippolit.services.routine_service): the yes/no counter they belong to and the
    # day they were created for; both empty for tasks added by hand
    routine = Column(String(100), nullable=True, index=True)
    routine_day = Column(Date, nullable=True)
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)

    tags = relationship(Tag, secondary=task_tags, order_by=Tag.name, lazy="selectin")
