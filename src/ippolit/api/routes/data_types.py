"""API routes for data type management."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError

from ...schemas import DataTypeCreate, DataTypeRead, DataTypeList, DataTypeUpdate
from ...services import EntryService
from ...models import DataType
from ..dependencies import get_entry_service, validate_data_type_exists

router = APIRouter(prefix="/data-types", tags=["Data Types"])


@router.post("/", response_model=DataTypeRead, status_code=status.HTTP_201_CREATED)
async def create_data_type(
    data_type: DataTypeCreate,
    entry_service: EntryService = Depends(get_entry_service)
) -> DataTypeRead:
    """Create a new data type."""
    try:
        created_data_type = entry_service.create_data_type(
            name=data_type.name,
            data_kind=data_type.data_kind,
            description=data_type.description,
            unit=data_type.unit
        )
        return DataTypeRead.model_validate(created_data_type)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.get("/", response_model=DataTypeList)
async def list_data_types(
    entry_service: EntryService = Depends(get_entry_service)
) -> DataTypeList:
    """List all data types."""
    data_types = entry_service.list_data_types()
    return DataTypeList(
        data_types=[DataTypeRead.model_validate(dt) for dt in data_types],
        total_count=len(data_types)
    )


@router.get("/{data_type_id}", response_model=DataTypeRead)
async def get_data_type(
    data_type: DataType = Depends(validate_data_type_exists)
) -> DataTypeRead:
    """Get a specific data type by ID."""
    return DataTypeRead.model_validate(data_type)


@router.get("/by-name/{data_type_name}", response_model=DataTypeRead)
async def get_data_type_by_name(
    data_type_name: str,
    entry_service: EntryService = Depends(get_entry_service)
) -> DataTypeRead:
    """Get a specific data type by name."""
    data_type = entry_service.get_data_type_by_name(data_type_name)
    if not data_type:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Data type '{data_type_name}' not found"
        )
    return DataTypeRead.model_validate(data_type)


@router.put("/{data_type_id}", response_model=DataTypeRead)
async def update_data_type(
    update_data: DataTypeUpdate,
    data_type: DataType = Depends(validate_data_type_exists),
    entry_service: EntryService = Depends(get_entry_service)
) -> DataTypeRead:
    """Update a data type."""
    # Note: We only allow updating description and unit, not name or data_kind
    # as those would break existing entries
    
    if update_data.description is not None:
        data_type.description = update_data.description
    if update_data.unit is not None:
        data_type.unit = update_data.unit
    
    try:
        entry_service.db.commit()
        entry_service.db.refresh(data_type)
        return DataTypeRead.model_validate(data_type)
    except Exception as e:
        entry_service.db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update data type"
        )


@router.delete("/{data_type_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_data_type(
    data_type: DataType = Depends(validate_data_type_exists),
    entry_service: EntryService = Depends(get_entry_service)
) -> None:
    """
    Delete a data type.
    
    Warning: This will also delete all associated entries due to cascade.
    """
    try:
        entry_service.db.delete(data_type)
        entry_service.db.commit()
    except Exception as e:
        entry_service.db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete data type"
        )