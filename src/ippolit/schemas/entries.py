"""Pydantic schemas for entry data."""

from typing import Optional, List, Dict, Any
from datetime import date as Date, datetime as DateTime

from pydantic import BaseModel, Field


# Scalar Entry Schemas
class ScalarEntryCreate(BaseModel):
    """Schema for creating/updating a scalar entry."""
    value: Optional[float] = Field(None, description="Scalar value (None means unfilled)")


class ScalarEntryRead(BaseModel):
    """Schema for reading a scalar entry."""
    id: int = Field(..., description="Entry ID")
    data_type_id: int = Field(..., description="Data type ID")
    date: Date = Field(..., description="Entry date")
    value: Optional[float] = Field(None, description="Scalar value")
    created_at: DateTime = Field(..., description="Creation timestamp")
    updated_at: Optional[DateTime] = Field(None, description="Last update timestamp")
    
    model_config = {"from_attributes": True}


# Array Entry Schemas
class ArrayEntryCreate(BaseModel):
    """Schema for creating/updating an array entry."""
    values: List[float] = Field(..., min_length=1, description="List of values")


class ArrayEntryRead(BaseModel):
    """Schema for reading an array entry."""
    id: int = Field(..., description="Entry ID")
    data_type_id: int = Field(..., description="Data type ID")
    date: Date = Field(..., description="Entry date")
    values: List[float] = Field(..., description="List of values")
    created_at: DateTime = Field(..., description="Creation timestamp")
    updated_at: Optional[DateTime] = Field(None, description="Last update timestamp")
    
    model_config = {"from_attributes": True}


# Task Entry Schemas  
class TaskEntryCreate(BaseModel):
    """Schema for creating/updating a task entry."""
    completed: bool = Field(..., description="Task completion status")


class TaskEntryRead(BaseModel):
    """Schema for reading a task entry."""
    id: int = Field(..., description="Entry ID")
    data_type_id: int = Field(..., description="Data type ID")
    date: Date = Field(..., description="Entry date")
    completed: bool = Field(..., description="Task completion status")
    created_at: DateTime = Field(..., description="Creation timestamp")
    updated_at: Optional[DateTime] = Field(None, description="Last update timestamp")
    
    model_config = {"from_attributes": True}


# Combined Daily View Schemas
class DailyEntryData(BaseModel):
    """Combined data for all entry types on a specific date."""
    date: Date = Field(..., description="Entry date")
    scalars: Dict[str, Optional[float]] = Field(
        default_factory=dict, 
        description="Scalar entries by data type name"
    )
    arrays: Dict[str, Optional[List[float]]] = Field(
        default_factory=dict,
        description="Array entries by data type name"
    )
    tasks: Dict[str, bool] = Field(
        default_factory=dict,
        description="Task entries by data type name"
    )


class DailyCompletionStats(BaseModel):
    """Statistics about completion for a specific date."""
    filled_scalars: int = Field(..., description="Number of filled scalar entries")
    total_scalars: int = Field(..., description="Total scalar entry types")
    filled_arrays: int = Field(..., description="Number of filled array entries")
    total_arrays: int = Field(..., description="Total array entry types")
    completed_tasks: int = Field(..., description="Number of completed tasks")
    total_tasks: int = Field(..., description="Total task entry types")
    completion_percentage: float = Field(..., description="Overall completion percentage")


class DailySummary(BaseModel):
    """Complete daily summary with all data and statistics."""
    date: Date = Field(..., description="Summary date")
    scalars: Dict[str, Dict[str, Any]] = Field(
        default_factory=dict,
        description="Scalar data with metadata"
    )
    arrays: Dict[str, Dict[str, Any]] = Field(
        default_factory=dict,
        description="Array data with metadata"
    )
    tasks: Dict[str, Dict[str, Any]] = Field(
        default_factory=dict,
        description="Task data with metadata"
    )
    completion_stats: DailyCompletionStats = Field(
        ..., description="Completion statistics"
    )


# Entry Range Queries
class EntryRangeQuery(BaseModel):
    """Query parameters for entry range requests."""
    start_date: Date = Field(..., description="Start date (inclusive)")
    end_date: Date = Field(..., description="End date (inclusive)")


class ScalarEntryRange(BaseModel):
    """Range of scalar entries."""
    data_type_name: str = Field(..., description="Data type name")
    entries: List[ScalarEntryRead] = Field(..., description="List of entries")
    start_date: Date = Field(..., description="Start date")
    end_date: Date = Field(..., description="End date")


class ArrayEntryRange(BaseModel):
    """Range of array entries."""
    data_type_name: str = Field(..., description="Data type name")
    entries: List[ArrayEntryRead] = Field(..., description="List of entries")
    start_date: Date = Field(..., description="Start date")
    end_date: Date = Field(..., description="End date")


class TaskEntryRange(BaseModel):
    """Range of task entries."""
    data_type_name: str = Field(..., description="Data type name")
    entries: List[TaskEntryRead] = Field(..., description="List of entries")
    start_date: Date = Field(..., description="Start date")
    end_date: Date = Field(..., description="End date")


# Daily Layout Management
class DailyLayoutCreate(BaseModel):
    """Schema for creating daily layout."""
    target_date: Date = Field(..., description="Date to create layout for")
    data_type_names: Optional[List[str]] = Field(
        None, description="Specific data types to include (None = all)"
    )


class DailyLayoutSummary(BaseModel):
    """Summary of created daily layout."""
    date: Date = Field(..., description="Layout date")
    created_entries: Dict[str, List[Dict[str, Any]]] = Field(
        ..., description="Created entries by type"
    )
    total_created: int = Field(..., description="Total number of entries created")