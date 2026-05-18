"""API routes for data entry management."""

from typing import List
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status, Query

from ...schemas import (
    ScalarEntryCreate, ScalarEntryRead,
    ArrayEntryCreate, ArrayEntryRead,
    TaskEntryCreate, TaskEntryRead,
    EntryRangeQuery, 
    ScalarEntryRange, ArrayEntryRange, TaskEntryRange
)
from ...services import ScalarEntryService, ArrayEntryService, TaskEntryService
from ...models import DataType, DataKind
from ..dependencies import (
    get_scalar_entry_service, 
    get_array_entry_service,
    get_task_entry_service,
    validate_data_type_exists
)

router = APIRouter(prefix="/entries", tags=["Entries"])


# Scalar Entry Routes
@router.post("/scalar/{data_type_id}/{entry_date}", response_model=ScalarEntryRead)
async def create_or_update_scalar_entry(
    entry_date: date,
    entry: ScalarEntryCreate,
    data_type: DataType = Depends(validate_data_type_exists),
    scalar_service: ScalarEntryService = Depends(get_scalar_entry_service)
) -> ScalarEntryRead:
    """Create or update a scalar entry for a specific date."""
    if data_type.data_kind != DataKind.SCALAR:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not a scalar type"
        )
    
    try:
        created_entry = scalar_service.create_or_update_entry(
            data_type_id=data_type.id,
            date=entry_date,
            value=entry.value
        )
        return ScalarEntryRead.model_validate(created_entry)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create/update scalar entry: {str(e)}"
        )


@router.get("/scalar/{data_type_id}/range", response_model=ScalarEntryRange)
async def get_scalar_entries_range(
    start_date: date = Query(..., description="Start date (inclusive)"),
    end_date: date = Query(..., description="End date (inclusive)"),
    data_type: DataType = Depends(validate_data_type_exists),
    scalar_service: ScalarEntryService = Depends(get_scalar_entry_service)
) -> ScalarEntryRange:
    """Get scalar entries for a date range."""
    if data_type.data_kind != DataKind.SCALAR:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not a scalar type"
        )
    
    entries = scalar_service.get_entries_range(data_type.id, start_date, end_date)
    return ScalarEntryRange(
        data_type_name=data_type.name,
        entries=[ScalarEntryRead.model_validate(entry) for entry in entries],
        start_date=start_date,
        end_date=end_date
    )


@router.get("/scalar/{data_type_id}/{entry_date}", response_model=ScalarEntryRead)
async def get_scalar_entry(
    entry_date: date,
    data_type: DataType = Depends(validate_data_type_exists),
    scalar_service: ScalarEntryService = Depends(get_scalar_entry_service)
) -> ScalarEntryRead:
    """Get a scalar entry for a specific date."""
    if data_type.data_kind != DataKind.SCALAR:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not a scalar type"
        )
    
    entry = scalar_service.get_entry(data_type.id, entry_date)
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No scalar entry for {data_type.name} on {entry_date}"
        )
    
    return ScalarEntryRead.model_validate(entry)


@router.delete("/scalar/{data_type_id}/{entry_date}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_scalar_entry(
    entry_date: date,
    data_type: DataType = Depends(validate_data_type_exists),
    scalar_service: ScalarEntryService = Depends(get_scalar_entry_service)
) -> None:
    """Delete a scalar entry."""
    if data_type.data_kind != DataKind.SCALAR:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not a scalar type"
        )
    
    deleted = scalar_service.delete_entry(data_type.id, entry_date)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No scalar entry for {data_type.name} on {entry_date}"
        )


# Array Entry Routes
@router.post("/array/{data_type_id}/{entry_date}", response_model=ArrayEntryRead)
async def create_or_update_array_entry(
    entry_date: date,
    entry: ArrayEntryCreate,
    data_type: DataType = Depends(validate_data_type_exists),
    array_service: ArrayEntryService = Depends(get_array_entry_service)
) -> ArrayEntryRead:
    """Create or update an array entry for a specific date."""
    if data_type.data_kind != DataKind.ARRAY:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not an array type"
        )
    
    try:
        created_entry = array_service.create_or_update_entry(
            data_type_id=data_type.id,
            date=entry_date,
            values=entry.values
        )
        # Convert to response format
        values = array_service.get_values_list(created_entry)
        return ArrayEntryRead(
            id=created_entry.id,
            data_type_id=created_entry.data_type_id,
            date=created_entry.date,
            values=values,
            created_at=created_entry.created_at,
            updated_at=created_entry.updated_at
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create/update array entry: {str(e)}"
        )


@router.get("/array/{data_type_id}/range", response_model=ArrayEntryRange)
async def get_array_entries_range(
    start_date: date = Query(..., description="Start date (inclusive)"),
    end_date: date = Query(..., description="End date (inclusive)"),
    data_type: DataType = Depends(validate_data_type_exists),
    array_service: ArrayEntryService = Depends(get_array_entry_service)
) -> ArrayEntryRange:
    """Get array entries for a date range."""
    if data_type.data_kind != DataKind.ARRAY:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not an array type"
        )
    
    entries = array_service.get_entries_range(data_type.id, start_date, end_date)
    response_entries = []
    for entry in entries:
        values = array_service.get_values_list(entry)
        response_entries.append(ArrayEntryRead(
            id=entry.id,
            data_type_id=entry.data_type_id,
            date=entry.date,
            values=values,
            created_at=entry.created_at,
            updated_at=entry.updated_at
        ))
    
    return ArrayEntryRange(
        data_type_name=data_type.name,
        entries=response_entries,
        start_date=start_date,
        end_date=end_date
    )


@router.get("/array/{data_type_id}/{entry_date}", response_model=ArrayEntryRead)
async def get_array_entry(
    entry_date: date,
    data_type: DataType = Depends(validate_data_type_exists),
    array_service: ArrayEntryService = Depends(get_array_entry_service)
) -> ArrayEntryRead:
    """Get an array entry for a specific date."""
    if data_type.data_kind != DataKind.ARRAY:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not an array type"
        )
    
    entry = array_service.get_entry(data_type.id, entry_date)
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No array entry for {data_type.name} on {entry_date}"
        )
    
    values = array_service.get_values_list(entry)
    return ArrayEntryRead(
        id=entry.id,
        data_type_id=entry.data_type_id,
        date=entry.date,
        values=values,
        created_at=entry.created_at,
        updated_at=entry.updated_at
    )


@router.delete("/array/{data_type_id}/{entry_date}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_array_entry(
    entry_date: date,
    data_type: DataType = Depends(validate_data_type_exists),
    array_service: ArrayEntryService = Depends(get_array_entry_service)
) -> None:
    """Delete an array entry."""
    if data_type.data_kind != DataKind.ARRAY:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not an array type"
        )
    
    deleted = array_service.delete_entry(data_type.id, entry_date)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No array entry for {data_type.name} on {entry_date}"
        )


# Task Entry Routes
@router.post("/task/{data_type_id}/{entry_date}", response_model=TaskEntryRead)
async def create_or_update_task_entry(
    entry_date: date,
    entry: TaskEntryCreate,
    data_type: DataType = Depends(validate_data_type_exists),
    task_service: TaskEntryService = Depends(get_task_entry_service)
) -> TaskEntryRead:
    """Create or update a task entry for a specific date."""
    if data_type.data_kind != DataKind.BOOLEAN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not a boolean/task type"
        )
    
    try:
        created_entry = task_service.create_or_update_entry(
            data_type_id=data_type.id,
            date=entry_date,
            completed=entry.completed
        )
        return TaskEntryRead.model_validate(created_entry)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create/update task entry: {str(e)}"
        )


@router.post("/task/{data_type_id}/{entry_date}/toggle", response_model=TaskEntryRead)
async def toggle_task_entry(
    entry_date: date,
    data_type: DataType = Depends(validate_data_type_exists),
    task_service: TaskEntryService = Depends(get_task_entry_service)
) -> TaskEntryRead:
    """Toggle the completion status of a task entry."""
    if data_type.data_kind != DataKind.BOOLEAN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not a boolean/task type"
        )
    
    try:
        toggled_entry = task_service.toggle_completion(data_type.id, entry_date)
        return TaskEntryRead.model_validate(toggled_entry)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to toggle task entry: {str(e)}"
        )


@router.get("/task/{data_type_id}/range", response_model=TaskEntryRange)
async def get_task_entries_range(
    start_date: date = Query(..., description="Start date (inclusive)"),
    end_date: date = Query(..., description="End date (inclusive)"),
    data_type: DataType = Depends(validate_data_type_exists),
    task_service: TaskEntryService = Depends(get_task_entry_service)
) -> TaskEntryRange:
    """Get task entries for a date range."""
    if data_type.data_kind != DataKind.BOOLEAN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not a boolean/task type"
        )
    
    entries = task_service.get_entries_range(data_type.id, start_date, end_date)
    return TaskEntryRange(
        data_type_name=data_type.name,
        entries=[TaskEntryRead.model_validate(entry) for entry in entries],
        start_date=start_date,
        end_date=end_date
    )


@router.get("/task/{data_type_id}/{entry_date}", response_model=TaskEntryRead)
async def get_task_entry(
    entry_date: date,
    data_type: DataType = Depends(validate_data_type_exists),
    task_service: TaskEntryService = Depends(get_task_entry_service)
) -> TaskEntryRead:
    """Get a task entry for a specific date."""
    if data_type.data_kind != DataKind.BOOLEAN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not a boolean/task type"
        )
    
    entry = task_service.get_entry(data_type.id, entry_date)
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No task entry for {data_type.name} on {entry_date}"
        )
    
    return TaskEntryRead.model_validate(entry)


@router.delete("/task/{data_type_id}/{entry_date}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task_entry(
    entry_date: date,
    data_type: DataType = Depends(validate_data_type_exists),
    task_service: TaskEntryService = Depends(get_task_entry_service)
) -> None:
    """Delete a task entry."""
    if data_type.data_kind != DataKind.BOOLEAN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is not a boolean/task type"
        )
    
    deleted = task_service.delete_entry(data_type.id, entry_date)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No task entry for {data_type.name} on {entry_date}"
        )