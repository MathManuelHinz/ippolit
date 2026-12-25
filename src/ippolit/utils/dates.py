"""Date utilities for daily data tracking."""

from datetime import date, datetime, timedelta
from typing import List, Tuple


def get_current_date() -> date:
    """The current tracking day: before 04:00 it is still the day before (ippolit.day)."""
    from ..day import current_day
    return current_day()


def format_date(d: date) -> str:
    """Format date as ISO string (YYYY-MM-DD)."""
    return d.isoformat()


def parse_date(date_str: str) -> date:
    """Parse ISO date string (YYYY-MM-DD) to date object."""
    return datetime.fromisoformat(date_str).date()


def get_date_range(start_date: date, end_date: date) -> List[date]:
    """
    Generate a list of all dates between start_date and end_date (inclusive).
    
    Args:
        start_date: Start date (inclusive)
        end_date: End date (inclusive)
    
    Returns:
        List of date objects
    """
    if start_date > end_date:
        raise ValueError("start_date must be <= end_date")
    
    dates = []
    current = start_date
    while current <= end_date:
        dates.append(current)
        current += timedelta(days=1)
    
    return dates


def get_week_range(target_date: date) -> Tuple[date, date]:
    """
    Get the start and end of the week containing the target date.
    
    Args:
        target_date: Date within the week
    
    Returns:
        Tuple of (week_start, week_end) where Monday is the first day
    """
    # Monday is 0, Sunday is 6
    days_since_monday = target_date.weekday()
    week_start = target_date - timedelta(days=days_since_monday)
    week_end = week_start + timedelta(days=6)
    
    return week_start, week_end


def get_month_range(target_date: date) -> Tuple[date, date]:
    """
    Get the start and end of the month containing the target date.
    
    Args:
        target_date: Date within the month
    
    Returns:
        Tuple of (month_start, month_end)
    """
    # First day of the month
    month_start = target_date.replace(day=1)
    
    # Last day of the month
    if target_date.month == 12:
        # December: next month is January of next year
        next_month = target_date.replace(year=target_date.year + 1, month=1, day=1)
    else:
        # Other months: next month is same year
        next_month = target_date.replace(month=target_date.month + 1, day=1)
    
    month_end = next_month - timedelta(days=1)
    
    return month_start, month_end


def get_previous_n_days(target_date: date, n: int) -> List[date]:
    """
    Get list of the previous n days before target_date.
    
    Args:
        target_date: Reference date
        n: Number of days to go back
    
    Returns:
        List of date objects in chronological order
    """
    if n < 0:
        raise ValueError("n must be non-negative")
    
    return [target_date - timedelta(days=i) for i in range(n, 0, -1)]


def get_next_n_days(target_date: date, n: int) -> List[date]:
    """
    Get list of the next n days after target_date.
    
    Args:
        target_date: Reference date
        n: Number of days to go forward
    
    Returns:
        List of date objects in chronological order
    """
    if n < 0:
        raise ValueError("n must be non-negative")
    
    return [target_date + timedelta(days=i) for i in range(1, n + 1)]


def is_weekend(target_date: date) -> bool:
    """Check if the date is a weekend (Saturday or Sunday)."""
    return target_date.weekday() >= 5  # 5=Saturday, 6=Sunday


def is_weekday(target_date: date) -> bool:
    """Check if the date is a weekday (Monday through Friday)."""
    return not is_weekend(target_date)