"""API routes for the robot vacuum: recorded cleaning runs and its current state. Reading only."""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, Query

from ...collectors import mova
from ...database import vacuum_db_manager
from ...models import VacuumRun
from ...schemas.vacuum import VacuumRunRead, VacuumRuns, VacuumStatus

router = APIRouter(prefix="/vacuum", tags=["Robot vacuum"])


@router.get("/runs", response_model=VacuumRuns)
async def get_runs(days: int = Query(0, ge=0, description="Only runs of the last days (0 = all)")) -> VacuumRuns:
    """Recorded cleaning runs, newest first."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with vacuum_db_manager.session_factory() as db:
        query = db.query(VacuumRun)
        if days:
            query = query.filter(VacuumRun.started_at >= now - timedelta(days=days))
        runs: List[VacuumRun] = query.order_by(VacuumRun.started_at.desc()).all()
    return VacuumRuns(runs=[
        VacuumRunRead(
            id=run.id, started_at=run.started_at, ended_at=run.ended_at,
            duration_minutes=round(((run.ended_at or run.last_seen_at) - run.started_at).total_seconds() / 60, 1),
            cleaning_minutes=run.cleaning_minutes, area_m2=run.area_m2, battery_start=run.battery_start,
            battery_end=run.battery_end, error=run.error, end_state=run.end_state, counted=mova.counts(run),
        )
        for run in runs
    ])


@router.get("/status", response_model=VacuumStatus)
async def get_status() -> VacuumStatus:
    """The last answer of the robot since the API started."""
    values: Dict[str, Any] = {"configured": bool(mova.link_state.get("configured")),
                              "connected": bool(mova.link_state.get("connected")),
                              "problem": mova.link_state.get("problem")}
    for entry in mova.current.values():
        values.update(mova.summary(entry["props"], entry.get("device")), received_at=entry["received_at"])
    return VacuumStatus(**values)
