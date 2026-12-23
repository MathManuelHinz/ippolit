"""API routes for KovaaK's aim trainer runs: upload of stats files and runs per scenario."""

import logging
from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from ...schemas import (
    KovaaksBenchmark, KovaaksBenchmarkDay, KovaaksBenchmarkDays, KovaaksBenchmarkScenario, KovaaksFiles,
    KovaaksImportResult, KovaaksRunRead, KovaaksRuns, KovaaksScenario, KovaaksScenarioList,
)
from ...services import KovaaksService
from ...services.kovaaks_service import BENCHMARK_NAME, FILE_SUFFIX
from ..dependencies import get_database_session, get_kovaaks_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/kovaaks", tags=["KovaaK's"])


@router.get("/files", response_model=KovaaksFiles)
async def list_files(service: KovaaksService = Depends(get_kovaaks_service)) -> KovaaksFiles:
    """File names of all imported runs, so a client only has to upload new ones."""
    return KovaaksFiles(files=sorted(service.known_files()))


@router.post("/runs", response_model=KovaaksImportResult)
async def upload_runs(
    files: List[UploadFile] = File(..., description="'... Stats.csv' files from KovaaK's stats folder"),
    service: KovaaksService = Depends(get_kovaaks_service),
    main_db: Session = Depends(get_database_session),
) -> KovaaksImportResult:
    """Import stats files; files imported before are skipped. Updates the daily kovaaks_runs count."""
    result = KovaaksImportResult(imported=0, skipped=0)
    for upload in files:
        name = upload.filename or ""
        if not name.endswith(FILE_SUFFIX):
            result.rejected.append(name)
            continue
        run = service.import_file(name, await upload.read())
        if run is None:
            result.skipped += 1
            continue
        result.imported += 1
        if run.score is None:
            result.unparsed.append(name)
    if result.imported:
        service.write_daily_runs(main_db)
    logger.info("KovaaK's upload: %d imported, %d skipped, %d rejected, %d without score",
                result.imported, result.skipped, len(result.rejected), len(result.unparsed))
    return result


@router.get("/scenarios", response_model=KovaaksScenarioList)
async def list_scenarios(service: KovaaksService = Depends(get_kovaaks_service)) -> KovaaksScenarioList:
    """All scenarios with number of runs and best score, most recently played first."""
    return KovaaksScenarioList(scenarios=[KovaaksScenario(**s) for s in service.scenarios()])


@router.get("/benchmark", response_model=KovaaksBenchmark)
async def get_benchmark(service: KovaaksService = Depends(get_kovaaks_service)) -> KovaaksBenchmark:
    """The scenarios of the Viscose Benchmarks S2 (Easier) in their order, with your runs summarized
    (recent form: runs of the last 7 days)."""
    return KovaaksBenchmark(
        name=BENCHMARK_NAME,
        scenarios=[KovaaksBenchmarkScenario(**s) for s in service.benchmark()],
    )


@router.get("/benchmark/days", response_model=KovaaksBenchmarkDays)
async def get_benchmark_days(service: KovaaksService = Depends(get_kovaaks_service)) -> KovaaksBenchmarkDays:
    """Per day the average of all runs of the benchmark's scenarios, each in % of the best score."""
    return KovaaksBenchmarkDays(days=[KovaaksBenchmarkDay(**d) for d in service.benchmark_days()])


@router.get("/runs", response_model=KovaaksRuns)
async def get_runs(
    scenario: str = Query(..., description="Scenario name"),
    service: KovaaksService = Depends(get_kovaaks_service),
) -> KovaaksRuns:
    """The runs of a scenario in the order played, with the score relative to the best one."""
    runs = service.runs(scenario)
    if not runs:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No runs of '{scenario}'")
    scores = [run.score for run in runs if run.score is not None]
    best = max(scores) if scores else None
    return KovaaksRuns(
        scenario=scenario,
        best_score=best,
        runs=[
            KovaaksRunRead(
                attempt=i,
                played_at=run.played_at,
                score=run.score,
                relative_score=run.score / best * 100 if run.score is not None and best and best > 0 else None,
                accuracy=run.accuracy,
            )
            for i, run in enumerate(runs, start=1)
        ],
    )
