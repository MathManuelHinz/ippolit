"""Pydantic schemas for data types."""

from typing import Optional
from datetime import datetime as DateTime

from pydantic import BaseModel, Field

from ..models import DataKind


class DataTypeBase(BaseModel):
    """Base schema for data type."""
    name: str = Field(..., min_length=1, max_length=100, description="Unique name for the data type")
    description: Optional[str] = Field(None, max_length=500, description="Optional description")
    data_kind: DataKind = Field(..., description="Type of data (scalar, array, or boolean)")
    unit: Optional[str] = Field(None, max_length=50, description="Optional unit (e.g., 'kg', 'mg')")


class DataTypeCreate(DataTypeBase):
    """Schema for creating a new data type."""
    pass


class DataTypeUpdate(BaseModel):
    """Schema for updating a data type."""
    description: Optional[str] = Field(None, max_length=500)
    unit: Optional[str] = Field(None, max_length=50)


class DataTypeRead(DataTypeBase):
    """Schema for reading a data type."""
    id: int = Field(..., description="Unique identifier")
    created_at: Optional[DateTime] = None
    
    model_config = {"from_attributes": True}


class DataTypeList(BaseModel):
    """Schema for listing data types."""
    data_types: list[DataTypeRead] = Field(..., description="List of data types")
    total_count: int = Field(..., description="Total number of data types")