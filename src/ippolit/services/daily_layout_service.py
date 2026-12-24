"""Daily layout and template management service."""

from __future__ import annotations

from typing import List, Dict, Any, Optional
from datetime import date

from sqlalchemy.orm import Session

from ..config import settings
from ..models import DataType, DataKind
from ..utils.dates import is_weekday, is_weekend
from .entry_service import ScalarEntryService, ArrayEntryService, TaskEntryService

# Scalars written with this value on every new day instead of staying empty
# (e.g. a daily medication); a day's value can still be changed, e.g. to 0
DAILY_DEFAULTS: Dict[str, float] = dict(settings.tracking.daily_defaults)  # from .env


class DailyLayoutService:
    """Service for managing daily layouts and automatically creating empty entries."""
    
    def __init__(self, db_session: Session):
        """Initialize service with database session."""
        self.db = db_session
        self.scalar_service = ScalarEntryService(db_session)
        self.array_service = ArrayEntryService(db_session)
        self.task_service = TaskEntryService(db_session)
    
    def create_daily_layout(self, target_date: date, data_type_names: List[str] | None = None) -> Dict[str, Any]:
        """
        Create empty entries for a given date based on configured data types.
        
        Args:
            target_date: Date to create layout for
            data_type_names: Optional list of specific data type names to include.
                           If None, all data types are included.
        
        Returns:
            Dictionary with created entries summary
        """
        # Get all data types or specific ones
        if data_type_names:
            data_types = []
            for name in data_type_names:
                dt = self.db.query(DataType).filter(DataType.name == name).first()
                if dt:
                    data_types.append(dt)
        else:
            data_types = self.db.query(DataType).all()
        
        created_entries = {
            "scalars": [],
            "arrays": [],
            "tasks": []
        }
        
        for data_type in data_types:
            try:
                if data_type.data_kind == DataKind.SCALAR:
                    # Create empty scalar entry (value=None means unfilled) or the daily default
                    existing = self.scalar_service.get_entry(data_type.id, target_date)
                    if not existing:
                        entry = self.scalar_service.create_or_update_entry(
                            data_type.id, target_date, DAILY_DEFAULTS.get(data_type.name)
                        )
                        created_entries["scalars"].append({
                            "data_type": data_type.name,
                            "id": entry.id,
                            "value": entry.value
                        })
                
                elif data_type.data_kind == DataKind.ARRAY:
                    # For arrays, only track existence, don't create empty arrays
                    existing = self.array_service.get_entry(data_type.id, target_date)
                    if not existing:
                        created_entries["arrays"].append({
                            "data_type": data_type.name,
                            "status": "placeholder_tracked"
                        })
                
                elif data_type.data_kind == DataKind.BOOLEAN:
                    # Create task entry with default false completion
                    existing = self.task_service.get_entry(data_type.id, target_date)
                    if not existing:
                        entry = self.task_service.create_or_update_entry(
                            data_type.id, target_date, False
                        )
                        created_entries["tasks"].append({
                            "data_type": data_type.name,
                            "id": entry.id,
                            "completed": entry.completed
                        })
                        
            except Exception as e:
                # Log error but continue with other data types
                print(f"Error creating entry for {data_type.name}: {e}")
                continue
        
        return {
            "date": target_date.isoformat(),
            "created_entries": created_entries,
            "total_created": (
                len(created_entries["scalars"]) + 
                len(created_entries["arrays"]) + 
                len(created_entries["tasks"])
            )
        }
    
    def fill_daily_defaults(self, start_date: date, end_date: date) -> int:
        """Write the DAILY_DEFAULTS value on every day of the range without a value; returns how many."""
        from ..utils.dates import get_date_range

        written = 0
        for name, value in DAILY_DEFAULTS.items():
            data_type = self.db.query(DataType).filter(DataType.name == name).first()
            if not data_type:
                continue
            for target_date in get_date_range(start_date, end_date):
                entry = self.scalar_service.get_entry(data_type.id, target_date)
                if entry is None or entry.value is None:
                    self.scalar_service.create_or_update_entry(data_type.id, target_date, value)
                    written += 1
        return written

    def get_daily_summary(self, target_date: date) -> Dict[str, Any]:
        """Get a complete summary of all data for a specific date."""
        data_types = self.db.query(DataType).order_by(DataType.name).all()
        
        summary = {
            "date": target_date.isoformat(),
            "scalars": {},
            "arrays": {},
            "tasks": {},
            "completion_stats": {
                "filled_scalars": 0,
                "total_scalars": 0,
                "completed_tasks": 0,
                "total_tasks": 0,
                "filled_arrays": 0,
                "total_arrays": 0
            }
        }
        
        for data_type in data_types:
            if data_type.data_kind == DataKind.SCALAR:
                entry = self.scalar_service.get_entry(data_type.id, target_date)
                summary["scalars"][data_type.name] = {
                    "value": entry.value if entry else None,
                    "filled": entry.value is not None if entry else False,
                    "unit": data_type.unit
                }
                summary["completion_stats"]["total_scalars"] += 1
                if entry and entry.value is not None:
                    summary["completion_stats"]["filled_scalars"] += 1
            
            elif data_type.data_kind == DataKind.ARRAY:
                entry = self.array_service.get_entry(data_type.id, target_date)
                if entry:
                    values = self.array_service.get_values_list(entry)
                    summary["arrays"][data_type.name] = {
                        "values": values,
                        "count": len(values),
                        "filled": len(values) > 0,
                        "unit": data_type.unit
                    }
                else:
                    summary["arrays"][data_type.name] = {
                        "values": [],
                        "count": 0,
                        "filled": False,
                        "unit": data_type.unit
                    }
                summary["completion_stats"]["total_arrays"] += 1
                if entry and len(entry.values) > 0:
                    summary["completion_stats"]["filled_arrays"] += 1
            
            elif data_type.data_kind == DataKind.BOOLEAN:
                entry = self.task_service.get_entry(data_type.id, target_date)
                summary["tasks"][data_type.name] = {
                    "completed": entry.completed if entry else False,
                    "exists": entry is not None
                }
                summary["completion_stats"]["total_tasks"] += 1
                if entry and entry.completed:
                    summary["completion_stats"]["completed_tasks"] += 1
        
        # Calculate completion percentage
        total_items = (
            summary["completion_stats"]["total_scalars"] + 
            summary["completion_stats"]["total_arrays"] + 
            summary["completion_stats"]["total_tasks"]
        )
        
        if total_items > 0:
            filled_items = (
                summary["completion_stats"]["filled_scalars"] + 
                summary["completion_stats"]["filled_arrays"] + 
                summary["completion_stats"]["completed_tasks"]
            )
            summary["completion_stats"]["completion_percentage"] = round(
                (filled_items / total_items) * 100, 1
            )
        else:
            summary["completion_stats"]["completion_percentage"] = 0.0
        
        return summary
    
    def setup_default_data_types(self) -> List[DataType]:
        """Set up default data types for a new installation."""
        from .entry_service import EntryService
        
        entry_service = EntryService(self.db)
        
        default_types = [
            ("weight", DataKind.SCALAR, "Daily body weight", "kg"),
            ("caffeine", DataKind.ARRAY, "Caffeine consumption throughout the day", "mg"),
            ("exercise", DataKind.BOOLEAN, "Exercised today", None),
            ("sleep_hours", DataKind.SCALAR, "Hours of sleep", "hours"),
        ]
        
        created_types = []
        for name, kind, description, unit in default_types:
            try:
                data_type = entry_service.create_data_type(name, kind, description, unit)
                created_types.append(data_type)
            except ValueError:
                # Data type already exists, get existing one
                existing = entry_service.get_data_type_by_name(name)
                if existing:
                    created_types.append(existing)
        
        return created_types
    
    def auto_create_layouts_for_date_range(
        self, 
        start_date: date, 
        end_date: date,
        weekday_types: List[str] | None = None,
        weekend_types: List[str] | None = None
    ) -> Dict[str, Any]:
        """
        Auto-create daily layouts for a range of dates with different types for weekdays/weekends.
        
        Args:
            start_date: Start date (inclusive)
            end_date: End date (inclusive)
            weekday_types: Data type names for weekdays (if None, use all)
            weekend_types: Data type names for weekends (if None, use all)
        
        Returns:
            Summary of created layouts
        """
        from ..utils.dates import get_date_range
        
        dates = get_date_range(start_date, end_date)
        results = {
            "created_layouts": [],
            "total_dates": len(dates),
            "weekdays_created": 0,
            "weekends_created": 0
        }
        
        for target_date in dates:
            if is_weekday(target_date):
                layout = self.create_daily_layout(target_date, weekday_types)
                results["weekdays_created"] += 1
            else:  # Weekend
                layout = self.create_daily_layout(target_date, weekend_types)
                results["weekends_created"] += 1
            
            results["created_layouts"].append(layout)
        
        return results