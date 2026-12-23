"""Writing daily values of a collector (car, laundry) to the main database."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Optional, Tuple

from ..database import db_manager
from ..models import DataKind
from ..services import EntryService, ScalarEntryService, TaskEntryService

# name -> (kind, description, unit)
DailyTypes = Dict[str, Tuple[DataKind, str, Optional[str]]]


def write_daily_values(types: DailyTypes, values: Dict[str, Dict[date, Any]]) -> int:
    """Write the values per data type and day; creates missing data types.
    Returns the number of changed entries."""
    changed = 0
    with db_manager.session_factory() as db:
        entries = EntryService(db)
        for name, by_day in values.items():
            kind, description, unit = types[name]
            data_type = entries.get_data_type_by_name(name) or entries.create_data_type(
                name=name, data_kind=kind, description=description, unit=unit
            )
            service = TaskEntryService(db) if kind == DataKind.BOOLEAN else ScalarEntryService(db)
            for day, value in sorted(by_day.items()):
                entry = service.get_entry(data_type.id, day)
                current = None if entry is None else entry.completed if kind == DataKind.BOOLEAN else entry.value
                if current != value:
                    service.create_or_update_entry(data_type.id, day, value)
                    changed += 1
    return changed
