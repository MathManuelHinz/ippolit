"""FastAPI dependencies for dependency injection."""

from typing import Generator

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..database import get_db, get_kovaaks_db, get_timeseries_db
from ..models import DataType
from ..services import (
    EntryService,
    ScalarEntryService, 
    ArrayEntryService,
    TaskEntryService,
    DailyLayoutService,
    TimeseriesService,
    KovaaksService,
)


# Database Session Dependency
def get_database_session() -> Generator[Session, None, None]:
    """Get database session dependency."""
    yield from get_db()


def get_timeseries_session() -> Generator[Session, None, None]:
    """Get timeseries database session dependency."""
    yield from get_timeseries_db()


def get_kovaaks_session() -> Generator[Session, None, None]:
    """Get KovaaK's database session dependency."""
    yield from get_kovaaks_db()


# Service Dependencies
def get_entry_service(db: Session = Depends(get_database_session)) -> EntryService:
    """Get entry service dependency."""
    return EntryService(db)


def get_scalar_entry_service(db: Session = Depends(get_database_session)) -> ScalarEntryService:
    """Get scalar entry service dependency."""
    return ScalarEntryService(db)


def get_array_entry_service(db: Session = Depends(get_database_session)) -> ArrayEntryService:
    """Get array entry service dependency."""
    return ArrayEntryService(db)


def get_task_entry_service(db: Session = Depends(get_database_session)) -> TaskEntryService:
    """Get task entry service dependency."""
    return TaskEntryService(db)


def get_daily_layout_service(db: Session = Depends(get_database_session)) -> DailyLayoutService:
    """Get daily layout service dependency."""
    return DailyLayoutService(db)


def get_timeseries_service(db: Session = Depends(get_timeseries_session)) -> TimeseriesService:
    """Get timeseries service dependency."""
    return TimeseriesService(db)


def get_kovaaks_service(db: Session = Depends(get_kovaaks_session)) -> KovaaksService:
    """Get KovaaK's service dependency."""
    return KovaaksService(db)


# Data Type Validation Dependencies
def validate_data_type_exists(
    data_type_id: int,
    entry_service: EntryService = Depends(get_entry_service)
) -> DataType:
    """Validate that a data type exists and return it."""
    data_type = entry_service.get_data_type_by_id(data_type_id)
    if not data_type:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Data type with id {data_type_id} not found"
        )
    return data_type


def validate_data_type_name_exists(
    data_type_name: str,
    entry_service: EntryService = Depends(get_entry_service)  
) -> DataType:
    """Validate that a data type exists by name and return it."""
    data_type = entry_service.get_data_type_by_name(data_type_name)
    if not data_type:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Data type '{data_type_name}' not found"
        )
    return data_type