"""API routes for KovaaK's aim trainer runs: upload of stats files and runs per scenario, and
coaching: goals, the day measure (middle of a day's first three runs) and the practice time."""

import logging
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from ...config import settings
from ...models import KovaaksGoal
from ...schemas.kovaaks import (
    KovaaksDaily, KovaaksDay, KovaaksGoalRead, KovaaksGoals, KovaaksGoalUpdate, KovaaksGoalWrite, KovaaksPractice,
    KovaaksWeek,
)

from ...schemas import (
    KovaaksBenchmark, KovaaksBenchmarkDay, KovaaksBenchmarkDays, KovaaksBenchmarkScenario, KovaaksFiles,
    KovaaksImportResult, KovaaksRunRead, KovaaksRuns, KovaaksScenario, KovaaksScenarioList,
)
from ...services import KovaaksService
from ...services.kovaaks_service import BENCHMARK_NAME, FILE_SUFFIX, MAX_RUN, day_of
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
                kills=run.kills,
                seconds=(run.played_at - run.started_at).total_seconds()
                if run.started_at and run.played_at and timedelta(0) <= run.played_at - run.started_at <= MAX_RUN
                else None,
            )
            for i, run in enumerate(runs, start=1)
        ],
    )


# --- coaching ---------------------------------------------------------------------------------------

@router.get("/daily", response_model=KovaaksDaily)
async def get_daily(
    scenario: str = Query(..., description="Scenario name"),
    days: int = Query(0, ge=0, description="Only the last days (0 = all)"),
    service: KovaaksService = Depends(get_kovaaks_service),
) -> KovaaksDaily:
    """Per day the middle (median) of the first three runs of the scenario: score, accuracy and
    kills each. Days with fewer runs are marked complete=false."""
    since = day_of(datetime.now()) - timedelta(days=days - 1) if days else None
    return KovaaksDaily(scenario=scenario, days=[KovaaksDay(**d) for d in service.daily(scenario, since)])


def _goal_read(service: KovaaksService, goal: KovaaksGoal) -> KovaaksGoalRead:
    status_ = service.goal_status(goal)
    return KovaaksGoalRead(
        id=goal.id, scenario=goal.scenario, cue=goal.cue, started_on=goal.started_on, ended_on=goal.ended_on,
        active=goal.ended_on is None, target_score=goal.target_score, target_accuracy=goal.target_accuracy,
        target_kills=goal.target_kills, note=goal.note, created_at=goal.created_at, updated_at=goal.updated_at,
        **status_,
    )


def _goal(service: KovaaksService, goal_id: int) -> KovaaksGoal:
    goal = service.db.get(KovaaksGoal, goal_id)
    if goal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No goal {goal_id}")
    return goal


def _check_dates(goal: KovaaksGoal) -> None:
    if goal.ended_on is not None and goal.ended_on < goal.started_on:
        raise HTTPException(status_code=422, detail="ended_on is before started_on")


@router.get("/goals", response_model=KovaaksGoals)
async def list_goals(
    active: bool = Query(False, description="Only the current ones (not ended)"),
    service: KovaaksService = Depends(get_kovaaks_service),
) -> KovaaksGoals:
    """Coaching goals, current ones first, each with its baseline, latest day and whether the
    targets are met on the latest day with at least three runs."""
    return KovaaksGoals(goals=[_goal_read(service, g) for g in service.goals(active_only=active)])


@router.post("/goals", response_model=KovaaksGoalRead, status_code=201)
async def create_goal(body: KovaaksGoalWrite, service: KovaaksService = Depends(get_kovaaks_service)) -> KovaaksGoalRead:
    """A new goal (a current focus unless ended_on is given)."""
    values = body.model_dump()
    values["started_on"] = values["started_on"] or day_of(datetime.now())
    goal = KovaaksGoal(**values)
    _check_dates(goal)
    service.db.add(goal)
    service.db.commit()
    return _goal_read(service, goal)


@router.patch("/goals/{goal_id}", response_model=KovaaksGoalRead)
async def update_goal(goal_id: int, body: KovaaksGoalUpdate,
                      service: KovaaksService = Depends(get_kovaaks_service)) -> KovaaksGoalRead:
    """Change a goal; only the fields sent change (send ended_on to end the focus, null to resume it)."""
    goal = _goal(service, goal_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        if field in ("scenario", "started_on") and value is None:
            raise HTTPException(status_code=422, detail=f"{field} cannot be empty")
        setattr(goal, field, value)
    _check_dates(goal)
    service.db.commit()
    return _goal_read(service, goal)


@router.delete("/goals/{goal_id}", status_code=204)
async def delete_goal(goal_id: int, service: KovaaksService = Depends(get_kovaaks_service)) -> Response:
    """Remove a goal (one entered by mistake; to finish a focus, set ended_on instead). Runs stay."""
    service.db.delete(_goal(service, goal_id))
    service.db.commit()
    return Response(status_code=204)


@router.get("/practice", response_model=KovaaksPractice)
async def get_practice(
    weeks: int = Query(8, ge=1, le=104, description="How many weeks, this one included"),
    service: KovaaksService = Depends(get_kovaaks_service),
) -> KovaaksPractice:
    """Minutes played per week (Monday to Sunday), against the weekly budget."""
    gap = settings.kovaaks.session_gap_min
    return KovaaksPractice(
        budget_minutes=settings.kovaaks.weekly_budget_min, session_gap_minutes=gap,
        weeks=[KovaaksWeek(**w) for w in service.practice_weeks(weeks, timedelta(minutes=gap))],
    )
