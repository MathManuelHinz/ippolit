"""Entry management services for the three data types."""

from __future__ import annotations

from typing import List, Optional
from datetime import date

from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from ..models import (
    DataType, DataKind,
    ScalarEntry, ArrayEntry, ArrayEntryValue, TaskEntry
)


class EntryService:
    """Service for managing all types of data entries."""
    
    def __init__(self, db_session: Session):
        """Initialize service with database session."""
        self.db = db_session
    
    def get_data_type_by_name(self, name: str) -> Optional[DataType]:
        """Get a data type by name."""
        return self.db.query(DataType).filter(DataType.name == name).first()
    
    def get_data_type_by_id(self, data_type_id: int) -> Optional[DataType]:
        """Get a data type by ID."""
        return self.db.query(DataType).filter(DataType.id == data_type_id).first()
    
    def create_data_type(
        self, 
        name: str, 
        data_kind: DataKind, 
        description: str | None = None,
        unit: str | None = None
    ) -> DataType:
        """Create a new data type."""
        data_type = DataType(
            name=name,
            description=description, 
            data_kind=data_kind,
            unit=unit
        )
        self.db.add(data_type)
        try:
            self.db.commit()
            self.db.refresh(data_type)
            return data_type
        except IntegrityError:
            self.db.rollback()
            raise ValueError(f"Data type with name '{name}' already exists")
    
    def list_data_types(self) -> List[DataType]:
        """List all data types."""
        return self.db.query(DataType).order_by(DataType.name).all()


class ScalarEntryService:
    """Service for managing scalar entries (single value per day)."""
    
    def __init__(self, db_session: Session):
        """Initialize service with database session."""
        self.db = db_session
    
    def create_or_update_entry(
        self, 
        data_type_id: int, 
        date: date, 
        value: float | None
    ) -> ScalarEntry:
        """Create or update a scalar entry for a specific date."""
        # Check if entry already exists
        entry = self.db.query(ScalarEntry).filter(
            ScalarEntry.data_type_id == data_type_id,
            ScalarEntry.date == date
        ).first()
        
        if entry:
            # Update existing entry
            entry.value = value
        else:
            # Create new entry
            entry = ScalarEntry(
                data_type_id=data_type_id,
                date=date,
                value=value
            )
            self.db.add(entry)
        
        self.db.commit()
        self.db.refresh(entry)
        return entry
    
    def get_entry(self, data_type_id: int, date: date) -> Optional[ScalarEntry]:
        """Get a scalar entry for a specific date."""
        return self.db.query(ScalarEntry).filter(
            ScalarEntry.data_type_id == data_type_id,
            ScalarEntry.date == date
        ).first()
    
    def get_entries_range(
        self, 
        data_type_id: int, 
        start_date: date, 
        end_date: date
    ) -> List[ScalarEntry]:
        """Get scalar entries for a date range."""
        return self.db.query(ScalarEntry).filter(
            ScalarEntry.data_type_id == data_type_id,
            ScalarEntry.date >= start_date,
            ScalarEntry.date <= end_date
        ).order_by(ScalarEntry.date).all()
    
    def delete_entry(self, data_type_id: int, date: date) -> bool:
        """Delete a scalar entry. Returns True if deleted, False if not found."""
        entry = self.get_entry(data_type_id, date)
        if entry:
            self.db.delete(entry)
            self.db.commit()
            return True
        return False


class ArrayEntryService:
    """Service for managing array entries (multiple values per day)."""
    
    def __init__(self, db_session: Session):
        """Initialize service with database session."""
        self.db = db_session
    
    def create_or_update_entry(
        self, 
        data_type_id: int, 
        date: date, 
        values: List[float]
    ) -> ArrayEntry:
        """Create or update an array entry for a specific date."""
        # Check if entry already exists
        entry = self.db.query(ArrayEntry).filter(
            ArrayEntry.data_type_id == data_type_id,
            ArrayEntry.date == date
        ).first()
        
        if entry:
            # Delete existing values and add new ones
            self.db.query(ArrayEntryValue).filter(
                ArrayEntryValue.array_entry_id == entry.id
            ).delete()
        else:
            # Create new entry
            entry = ArrayEntry(
                data_type_id=data_type_id,
                date=date
            )
            self.db.add(entry)
            self.db.flush()  # Flush to get the ID
        
        # Add new values
        for position, value in enumerate(values):
            array_value = ArrayEntryValue(
                array_entry_id=entry.id,
                value=value,
                position=position
            )
            self.db.add(array_value)
        
        self.db.commit()
        self.db.refresh(entry)
        return entry
    
    def get_entry(self, data_type_id: int, date: date) -> Optional[ArrayEntry]:
        """Get an array entry for a specific date."""
        return self.db.query(ArrayEntry).filter(
            ArrayEntry.data_type_id == data_type_id,
            ArrayEntry.date == date
        ).first()
    
    def get_entries_range(
        self, 
        data_type_id: int, 
        start_date: date, 
        end_date: date
    ) -> List[ArrayEntry]:
        """Get array entries for a date range."""
        return self.db.query(ArrayEntry).filter(
            ArrayEntry.data_type_id == data_type_id,
            ArrayEntry.date >= start_date,
            ArrayEntry.date <= end_date
        ).order_by(ArrayEntry.date).all()
    
    def delete_entry(self, data_type_id: int, date: date) -> bool:
        """Delete an array entry. Returns True if deleted, False if not found."""
        entry = self.get_entry(data_type_id, date)
        if entry:
            self.db.delete(entry)  # Cascade will delete associated values
            self.db.commit()
            return True
        return False
    
    def get_values_list(self, entry: ArrayEntry) -> List[float]:
        """Extract values from an array entry as a list."""
        return [v.value for v in sorted(entry.values, key=lambda x: x.position)]


class TaskEntryService:
    """Service for managing task entries (boolean completion per day)."""
    
    def __init__(self, db_session: Session):
        """Initialize service with database session."""
        self.db = db_session
    
    def create_or_update_entry(
        self, 
        data_type_id: int, 
        date: date, 
        completed: bool
    ) -> TaskEntry:
        """Create or update a task entry for a specific date."""
        # Check if entry already exists
        entry = self.db.query(TaskEntry).filter(
            TaskEntry.data_type_id == data_type_id,
            TaskEntry.date == date
        ).first()
        
        if entry:
            # Update existing entry
            entry.completed = completed
        else:
            # Create new entry
            entry = TaskEntry(
                data_type_id=data_type_id,
                date=date,
                completed=completed
            )
            self.db.add(entry)
        
        self.db.commit()
        self.db.refresh(entry)
        return entry
    
    def get_entry(self, data_type_id: int, date: date) -> Optional[TaskEntry]:
        """Get a task entry for a specific date."""
        return self.db.query(TaskEntry).filter(
            TaskEntry.data_type_id == data_type_id,
            TaskEntry.date == date
        ).first()
    
    def get_entries_range(
        self, 
        data_type_id: int, 
        start_date: date, 
        end_date: date
    ) -> List[TaskEntry]:
        """Get task entries for a date range."""
        return self.db.query(TaskEntry).filter(
            TaskEntry.data_type_id == data_type_id,
            TaskEntry.date >= start_date,
            TaskEntry.date <= end_date
        ).order_by(TaskEntry.date).all()
    
    def delete_entry(self, data_type_id: int, date: date) -> bool:
        """Delete a task entry. Returns True if deleted, False if not found."""
        entry = self.get_entry(data_type_id, date)
        if entry:
            self.db.delete(entry)
            self.db.commit()
            return True
        return False
    
    def toggle_completion(self, data_type_id: int, date: date) -> TaskEntry:
        """Toggle the completion status of a task."""
        entry = self.get_entry(data_type_id, date)
        if entry:
            return self.create_or_update_entry(data_type_id, date, not entry.completed)
        else:
            # If no entry exists, create as completed
            return self.create_or_update_entry(data_type_id, date, True)