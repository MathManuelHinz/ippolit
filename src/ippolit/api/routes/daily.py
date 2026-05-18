"""API routes for daily views and layout management."""

from typing import List, Optional
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status, Query

from ...schemas import DailySummary, DailyLayoutCreate, DailyLayoutSummary
from ...services import DailyLayoutService
from ..dependencies import get_daily_layout_service

router = APIRouter(prefix="/daily", tags=["Daily Views"])


@router.get("/{target_date}/summary", response_model=DailySummary)
async def get_daily_summary(
    target_date: date,
    layout_service: DailyLayoutService = Depends(get_daily_layout_service)
) -> DailySummary:
    """Get a complete summary of all data for a specific date."""
    try:
        summary_data = layout_service.get_daily_summary(target_date)
        return DailySummary(**summary_data)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get daily summary: {str(e)}"
        )


@router.post("/{target_date}/layout", response_model=DailyLayoutSummary) 
async def create_daily_layout(
    target_date: date,
    data_type_names: Optional[List[str]] = Query(None, description="Specific data types to include"),
    layout_service: DailyLayoutService = Depends(get_daily_layout_service)
) -> DailyLayoutSummary:
    """Create empty entries for a given date based on configured data types."""
    try:
        layout_data = layout_service.create_daily_layout(target_date, data_type_names)
        return DailyLayoutSummary(
            date=target_date,
            created_entries=layout_data["created_entries"],
            total_created=layout_data["total_created"]
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create daily layout: {str(e)}"
        )


@router.post("/layout/range", response_model=dict)
async def create_layout_range(
    start_date: date = Query(..., description="Start date (inclusive)"),
    end_date: date = Query(..., description="End date (inclusive)"),
    weekday_types: Optional[List[str]] = Query(None, description="Data types for weekdays"),
    weekend_types: Optional[List[str]] = Query(None, description="Data types for weekends"),
    layout_service: DailyLayoutService = Depends(get_daily_layout_service)
) -> dict:
    """
    Create daily layouts for a range of dates with different types for weekdays/weekends.
    
    This is useful for setting up tracking for a week or month in advance.
    """
    try:
        if start_date > end_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="start_date must be <= end_date"
            )
        
        # Limit range to prevent abuse
        date_diff = (end_date - start_date).days
        if date_diff > 31:  # Max 1 month
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Date range cannot exceed 31 days"
            )
        
        results = layout_service.auto_create_layouts_for_date_range(
            start_date=start_date,
            end_date=end_date,
            weekday_types=weekday_types,
            weekend_types=weekend_types
        )
        
        return results
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create layout range: {str(e)}"
        )


@router.get("/summaries/range", response_model=List[DailySummary])
async def get_daily_summaries_range(
    start_date: date = Query(..., description="Start date (inclusive)"),
    end_date: date = Query(..., description="End date (inclusive)"),
    layout_service: DailyLayoutService = Depends(get_daily_layout_service)
) -> List[DailySummary]:
    """Get daily summaries for a date range."""
    try:
        if start_date > end_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="start_date must be <= end_date"
            )
        
        # Limit range to prevent performance issues
        date_diff = (end_date - start_date).days
        if date_diff > 31:  # Max 1 month
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Date range cannot exceed 31 days"
            )
        
        from ..utils.dates import get_date_range
        
        dates = get_date_range(start_date, end_date)
        summaries = []
        
        for target_date in dates:
            summary_data = layout_service.get_daily_summary(target_date)
            summaries.append(DailySummary(**summary_data))
        
        return summaries
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get daily summaries: {str(e)}"
        )


@router.post("/setup/defaults", response_model=dict)
async def setup_default_data_types(
    layout_service: DailyLayoutService = Depends(get_daily_layout_service)
) -> dict:
    """Set up default data types for a new installation."""
    try:
        created_types = layout_service.setup_default_data_types()
        return {
            "message": "Default data types created successfully",
            "created_data_types": [
                {
                    "name": dt.name,
                    "data_kind": dt.data_kind.value,
                    "description": dt.description,
                    "unit": dt.unit
                }
                for dt in created_types
            ],
            "total_created": len(created_types)
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to setup default data types: {str(e)}"
        )