"""API routes for one-tap quick entries (e.g. triggered by NFC tags)."""

import logging
from typing import Optional, Union
from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, status, Query

from ...schemas import ScalarEntryRead, ArrayEntryRead, TaskEntryRead
from ...services import EntryService, ScalarEntryService, ArrayEntryService, TaskEntryService
from ...database import db_manager, tasks_db_manager
from ...models import DataType, DataKind
from ...services.routine_service import RoutineService, routine_counters
from ...services.task_service import TaskService, routine_today
from ...utils import get_current_date
from ..dependencies import (
    get_entry_service,
    get_scalar_entry_service,
    get_array_entry_service,
    get_task_entry_service,
    validate_data_type_name_exists
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/quick", tags=["Quick Entry"])

# Short URL names for data types whose real name is awkward in a URL
ALIASES: dict = {}


def quick_data_type(
    data_type_name: str,
    entry_service: EntryService = Depends(get_entry_service)
) -> DataType:
    """The data type named in the URL, aliases resolved."""
    return validate_data_type_name_exists(ALIASES.get(data_type_name, data_type_name), entry_service)


@router.post(
    "/{data_type_name}",
    response_model=Union[ScalarEntryRead, ArrayEntryRead, TaskEntryRead]
)
async def quick_entry(
    value: Optional[float] = Query(
        None,
        description="Scalar: amount to add (default 1). Array: value to append (required). Boolean: ignored."
    ),
    entry_date: Optional[date] = Query(None, description="Defaults to today"),
    # Apps like NFC Tools send POST parameters as a form body instead of in the URL
    form_value: Optional[float] = Form(None, alias="value", description="Same as the value query parameter"),
    data_type: DataType = Depends(quick_data_type),
    scalar_service: ScalarEntryService = Depends(get_scalar_entry_service),
    array_service: ArrayEntryService = Depends(get_array_entry_service),
    task_service: TaskEntryService = Depends(get_task_entry_service)
) -> Union[ScalarEntryRead, ArrayEntryRead, TaskEntryRead]:
    """Add to a data type for today: scalars are incremented, arrays appended to, tasks completed.
    A routine counter ticks the routine's open task, which sets the counter."""
    if data_type.data_kind == DataKind.BOOLEAN and data_type.name in routine_counters():
        day = entry_date or routine_today()
        with tasks_db_manager.session_factory() as tasks_db, db_manager.session_factory() as main_db:
            routines = RoutineService(tasks_db, main_db)
            task = routines.open_task(data_type.name)
            if task is not None and task.routine_day <= day:
                routines.completion_changed(TaskService(tasks_db).complete(task.id, day), None)
                logger.info("Quick entry: routine task %s of %s done on %s", data_type.name, task.routine_day, day)
            else:
                routines.set_counter(data_type.name, day, True)
                logger.info("Quick entry: %s on %s done (no open routine task)", data_type.name, day)
        return TaskEntryRead.model_validate(task_service.get_entry(data_type.id, day))
    entry_date = entry_date or get_current_date()
    if value is None:
        value = form_value

    if data_type.data_kind == DataKind.ARRAY and value is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Data type '{data_type.name}' is an array type, a 'value' parameter is required"
        )

    try:
        if data_type.data_kind == DataKind.SCALAR:
            existing = scalar_service.get_entry(data_type.id, entry_date)
            current = existing.value if existing and existing.value is not None else 0.0
            updated = scalar_service.create_or_update_entry(
                data_type_id=data_type.id,
                date=entry_date,
                value=current + (value if value is not None else 1.0)
            )
            logger.info("Quick entry: %s on %s is now %s", data_type.name, entry_date, updated.value)
            return ScalarEntryRead.model_validate(updated)

        if data_type.data_kind == DataKind.ARRAY:
            existing = array_service.get_entry(data_type.id, entry_date)
            values = array_service.get_values_list(existing) if existing else []
            updated = array_service.create_or_update_entry(
                data_type_id=data_type.id,
                date=entry_date,
                values=values + [value]
            )
            logger.info("Quick entry: %s on %s is now %s", data_type.name, entry_date,
                        array_service.get_values_list(updated))
            return ArrayEntryRead(
                id=updated.id,
                data_type_id=updated.data_type_id,
                date=updated.date,
                values=array_service.get_values_list(updated),
                created_at=updated.created_at,
                updated_at=updated.updated_at
            )

        updated = task_service.create_or_update_entry(
            data_type_id=data_type.id,
            date=entry_date,
            completed=True
        )
        logger.info("Quick entry: %s on %s done", data_type.name, entry_date)
        return TaskEntryRead.model_validate(updated)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create quick entry: {str(e)}"
        )
