"""API routes for the laundry: recorded runs and the current state of washer and dryer."""

from datetime import datetime, timedelta, timezone
from typing import List

from fastapi import APIRouter, HTTPException, Query

from ...collectors import miele
from ...database import laundry_db_manager
from ...models import LaundryRun
from ...schemas.laundry import (LaundryDevice, LaundryDevices, LaundryManualRuns,
                                LaundryManualRunsWritten, LaundryRunRead, LaundryRuns)

router = APIRouter(prefix="/laundry", tags=["Laundry"])


@router.get("/runs", response_model=LaundryRuns)
async def get_runs(days: int = Query(0, ge=0, description="Only runs of the last days (0 = all)")) -> LaundryRuns:
    """Recorded program runs, newest first."""
    with laundry_db_manager.session_factory() as db:
        query = db.query(LaundryRun)
        if days:
            query = query.filter(LaundryRun.started_at >= datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days))
        runs: List[LaundryRun] = query.order_by(LaundryRun.started_at.desc()).all()
    return LaundryRuns(runs=[
        LaundryRunRead.model_validate(run).model_copy(update={
            "duration_minutes": round((run.ended_at - run.started_at).total_seconds() / 60, 1)
            if run.ended_at else None,
            "manual": bool(run.manual),
        })
        for run in runs
    ])


@router.get("/devices", response_model=LaundryDevices)
async def get_devices() -> LaundryDevices:
    """The last report of each machine since the API started."""
    result = []
    for device_id, entry in sorted(miele.current.items()):
        device = entry["device"]
        state = device.get("state") or {}
        remaining = miele.hours_minutes_seconds(state.get("remainingTime"))
        status_raw = (state.get("status") or {}).get("value_raw")
        result.append(LaundryDevice(
            device_id=device_id,
            device=miele.device_kind(device),
            model=((device.get("ident") or {}).get("deviceIdentLabel") or {}).get("techType"),
            status=miele.field_text(state.get("status")),
            program=miele.field_text(state.get("ProgramID")),
            phase=miele.field_text(state.get("programPhase")),
            remaining_minutes=remaining // 60 if remaining else None,
            door_open=state.get("signalDoor"),
            estimated_end=miele.estimated_end(status_raw, remaining, entry["received_at"]),
            received_at=entry["received_at"],
            stale=miele.report_is_stale(entry["received_at"]),
        ))
    return LaundryDevices(watching=bool(miele.current), devices=result)


@router.post("/runs/manual", response_model=LaundryManualRunsWritten, status_code=201)
async def add_manual_runs(body: LaundryManualRuns) -> LaundryManualRunsWritten:
    """Record runs that Miele never reported, because its cloud was unreachable while they ran.

    Miele's API only tells the current state of a machine, so a run nobody watched is lost.
    This adds it from the count the user gives, and writes the daily values again.
    """
    try:
        added = miele.add_manual_runs(body.device, body.day, body.count)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return LaundryManualRunsWritten(added=added, device=body.device, day=body.day,
                                    daily_values_changed=miele.write_daily())
