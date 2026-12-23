"""API routes for reading timeseries data (AirGradient measurements)."""

from typing import Optional
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status, Query

from ...schemas import TimeseriesRead, TimeseriesList, TimeseriesPoints
from ...services import TimeseriesService
from ...services.timeseries_service import downsample, to_utc
from ..dependencies import get_timeseries_service

router = APIRouter(prefix="/timeseries", tags=["Timeseries"])


@router.get("/", response_model=TimeseriesList)
async def list_timeseries(
    service: TimeseriesService = Depends(get_timeseries_service)
) -> TimeseriesList:
    """List all timeseries."""
    return TimeseriesList(
        timeseries=[TimeseriesRead.model_validate(s) for s in service.list_series()]
    )


@router.get("/{name}/points", response_model=TimeseriesPoints)
async def get_timeseries_points(
    name: str,
    start: Optional[datetime] = Query(None, description="ISO 8601; naive times are UTC. Defaults to end - 24h"),
    end: Optional[datetime] = Query(None, description="ISO 8601; naive times are UTC. Defaults to now"),
    bucket: int = Query(0, ge=0, description="Average into buckets of this many seconds, 0 = full resolution"),
    service: TimeseriesService = Depends(get_timeseries_service)
) -> TimeseriesPoints:
    """Get the points of a timeseries in a time range."""
    series = service.get_series_by_name(name)
    if not series:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Timeseries '{name}' not found"
        )

    end = to_utc(end) if end else datetime.now(timezone.utc)
    start = to_utc(start) if start else end - timedelta(hours=24)
    if start >= end:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="start must be before end"
        )

    points = service.get_points(series.id, start, end)
    if bucket:
        points = downsample(points, bucket)

    return TimeseriesPoints(
        name=series.name,
        unit=series.unit,
        start=start,
        end=end,
        bucket_seconds=bucket,
        timestamps=[t for t, _ in points],
        values=[v for _, v in points]
    )
