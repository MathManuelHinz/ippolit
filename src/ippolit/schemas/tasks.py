"""Schemas for the tasks API."""

from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _clean_tags(names: Optional[List[str]]) -> Optional[List[str]]:
    """Tag names without surrounding spaces, empty ones and repeats (case ignored)."""
    if names is None:
        return None
    result: List[str] = []
    for name in names:
        name = " ".join(name.split())
        if name and name.casefold() not in {n.casefold() for n in result}:
            result.append(name)
    return result


class TagRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    color: str
    open_tasks: int = Field(0, description="Open tasks with this tag")
    tasks: int = Field(0, description="All tasks with this tag")


class TagCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    color: Optional[str] = Field(None, pattern=r"^#[0-9a-fA-F]{6}$", description="Next free palette color if not given")

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("name must not be empty")
        return value


class TagList(BaseModel):
    tags: List[TagRead]


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    notes: Optional[str] = None
    tags: List[str] = Field(default_factory=list, description="Tag names; unknown ones are created")
    planned_date: Optional[date] = None
    due_date: Optional[date] = None
    completed_date: Optional[date] = Field(None, description="Set to record a task that is already done")

    @field_validator("tags")
    @classmethod
    def _tags(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        return _clean_tags(value)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("title must not be empty")
        return value


class TaskUpdate(BaseModel):
    """Only the fields that are sent are changed; null clears a date or the notes."""

    title: Optional[str] = Field(None, min_length=1, max_length=200)
    notes: Optional[str] = None
    tags: Optional[List[str]] = Field(None, description="Replaces all tags of the task")
    planned_date: Optional[date] = None
    due_date: Optional[date] = None
    completed_date: Optional[date] = None

    @field_validator("tags")
    @classmethod
    def _tags(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        return _clean_tags(value)


class TaskComplete(BaseModel):
    completed_date: Optional[date] = Field(None, description="Today if not given")


class TaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    notes: Optional[str] = None
    tags: List[str]
    planned_date: Optional[date] = None
    due_date: Optional[date] = None
    completed_date: Optional[date] = None
    done: bool
    routine: Optional[str] = Field(None, description="Routine task: the yes/no counter it ticks (made automatically)")
    overdue: bool = Field(..., description="Open and the due date has passed")
    created_at: datetime = Field(..., description="UTC")
    updated_at: datetime = Field(..., description="UTC")


class TaskList(BaseModel):
    tasks: List[TaskRead]
    total: int
