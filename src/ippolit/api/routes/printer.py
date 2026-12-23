"""API routes for the 3D printer: recorded print jobs and its current state."""

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, Query

from ...collectors import bambu
from ...database import printer_db_manager
from ...models import PrintJob
from ...schemas.printer import PrintFilament, PrintJobRead, PrintJobs, PrinterStatus

router = APIRouter(prefix="/printer", tags=["3D printer"])


def _filaments(job: PrintJob) -> List[PrintFilament]:
    result = []
    for entry in json.loads(job.filaments or "[]"):
        if not entry.get("used"):
            continue  # in the printer, but this job did not print from it
        known = (None not in (entry.get("remain_start"), entry.get("remain_last"), entry.get("weight_g"))
                 and entry["remain_start"] > entry["remain_last"])  # no drop = below what the spool reports
        result.append(PrintFilament(
            ams=entry.get("ams"), slot=entry.get("slot"), material=entry.get("material"),
            name=entry.get("name"), color=entry.get("color"),
            grams=round(max(0, entry["remain_start"] - entry["remain_last"]) * entry["weight_g"] / 100, 1)
            if known else None,
        ))
    return result


@router.get("/jobs", response_model=PrintJobs)
async def get_jobs(days: int = Query(0, ge=0, description="Only jobs of the last days (0 = all)")) -> PrintJobs:
    """Recorded print jobs, newest first."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with printer_db_manager.session_factory() as db:
        query = db.query(PrintJob)
        if days:
            query = query.filter(PrintJob.started_at >= now - timedelta(days=days))
        jobs: List[PrintJob] = query.order_by(PrintJob.started_at.desc()).all()
    return PrintJobs(jobs=[
        PrintJobRead(
            id=job.id, name=job.name, started_at=job.started_at, start_estimated=bool(job.start_estimated),
            ended_at=job.ended_at,
            duration_minutes=round((bambu.job_end(job, now) - job.started_at).total_seconds() / 60, 1),
            print_type=job.print_type, percent=job.percent, layer=job.layer, layers_total=job.layers_total,
            nozzle_temp=job.nozzle_temp, bed_temp=job.bed_temp, nozzle=job.nozzle,
            filaments=_filaments(job), filament_g=job.filament_g, result=job.result, error_code=job.error_code,
        )
        for job in jobs
    ])


@router.get("/status", response_model=PrinterStatus)
async def get_status() -> PrinterStatus:
    """The last report of the printer since the API started."""
    values: Dict[str, Any] = {key: bool(bambu.link_state.get(key)) for key in ("configured", "connected", "switched_off")}
    for entry in bambu.current.values():
        values.update(bambu.summary(entry["report"], entry.get("info")), received_at=entry["received_at"])
        if not values["connected"]:
            # The last word is old: the job fields would read as if it still printed
            for key in ("percent", "remaining_minutes", "layer", "layers_total"):
                values[key] = None
    return PrinterStatus(**values)
