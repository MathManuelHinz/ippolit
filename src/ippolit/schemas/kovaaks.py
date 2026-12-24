"""Pydantic schemas for KovaaK's aim trainer runs."""

from typing import Dict, List, Optional
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class KovaaksFiles(BaseModel):
    """File names of all imported runs."""
    files: List[str]


class KovaaksImportResult(BaseModel):
    """Outcome of an upload of stats files."""
    imported: int = Field(..., description="New runs stored")
    skipped: int = Field(..., description="Files imported before")
    rejected: List[str] = Field(default_factory=list, description="Files that are not KovaaK's stats files")
    unparsed: List[str] = Field(default_factory=list, description="Stored, but no score could be read")


class KovaaksScenario(BaseModel):
    """A scenario (challenge) with its runs summarized."""
    name: str
    runs: int
    best_score: Optional[float] = None
    last_played: Optional[datetime] = None
    kind: Optional[str] = Field(None, description="'tracking' or 'flick'")


class KovaaksScenarioList(BaseModel):
    """All scenarios, most recently played first."""
    scenarios: List[KovaaksScenario]


class KovaaksBenchmarkScenario(KovaaksScenario):
    """A scenario of the benchmark with its place in it."""
    category: str
    subcategory: str
    benchmark_percent: Optional[float] = Field(
        None, description="Best score on the benchmark's scale: 0 = no score, 100 = its highest score target")
    last_score: Optional[float] = Field(None, description="Score of the last run")
    last_percent: Optional[float] = Field(None, description="Score of the last run on the benchmark's scale")
    recent_percent: Optional[float] = Field(
        None, description="Average of the runs of the last days in % of the best score")
    recent_runs: int = 0


class KovaaksBenchmarkDay(BaseModel):
    """All runs of the benchmark's scenarios on one day."""
    day: date
    average_percent: float = Field(..., description="Average of the runs, each in % of the best of its scenario")
    runs: int
    scenarios: int


class KovaaksBenchmarkDays(BaseModel):
    days: List[KovaaksBenchmarkDay]


class KovaaksBenchmark(BaseModel):
    """The scenarios of the benchmark in its order."""
    name: str
    scenarios: List[KovaaksBenchmarkScenario]


class KovaaksRunRead(BaseModel):
    """One run of a scenario."""
    attempt: int = Field(..., description="Number of the try, 1 = first run of the scenario")
    played_at: Optional[datetime] = None
    score: Optional[float] = None
    relative_score: Optional[float] = Field(None, description="Score in percent of the best score")
    accuracy: Optional[float] = Field(None, description="Hits / shots, 0..1")
    kills: Optional[int] = Field(None, description="Kills of the run (0 in pure tracking scenarios)")
    seconds: Optional[float] = Field(None, description="Length of the run, if the file gives its start")


class KovaaksRuns(BaseModel):
    """The runs of a scenario in the order they were played."""
    scenario: str
    best_score: Optional[float] = None
    runs: List[KovaaksRunRead]


# --- coaching ---------------------------------------------------------------------------------------

class KovaaksDay(BaseModel):
    """One day of a scenario, judged by the middle (median) of its first three runs."""
    day: date = Field(..., description="Days start at 04:00")
    runs: int = Field(..., description="All runs of the scenario that day")
    counted_runs: int = Field(..., description="The first runs the day is judged by (up to 3)")
    complete: bool = Field(..., description="False with fewer than 3 runs: shown, but not counted")
    score: Optional[float] = None
    accuracy: Optional[float] = Field(None, description="0..1")
    kills: Optional[float] = None
    best_score: Optional[float] = Field(None, description="The best run of the day, for comparison only")
    first_at: Optional[datetime] = None
    last_counted_at: Optional[datetime] = None


class KovaaksDaily(BaseModel):
    scenario: str
    days: List[KovaaksDay]


class KovaaksGoalWrite(BaseModel):
    """A coaching goal: one scenario, one cue, target numbers. Accuracies are fractions (0.65 = 65 %)."""
    scenario: str = Field(..., min_length=1, max_length=300, description="Exact scenario name as in the stats files")
    cue: Optional[str] = Field(None, max_length=500, description="What to think of while playing")
    started_on: Optional[date] = Field(None, description="First day of the focus; default today (from 04:00)")
    ended_on: Optional[date] = Field(None, description="Last day; leave empty while it is the current focus")
    target_score: Optional[float] = Field(None, ge=0)
    target_accuracy: Optional[float] = Field(None, ge=0, le=1, description="0..1")
    target_kills: Optional[int] = Field(None, ge=0, description="At least this many")
    baseline_score: Optional[float] = Field(None, ge=0, description="Where it started; empty: measured from the "
                                                                    "last 3 complete days before the start")
    baseline_accuracy: Optional[float] = Field(None, ge=0, le=1)
    baseline_kills: Optional[int] = Field(None, ge=0)
    note: Optional[str] = Field(None, max_length=2000)

    @field_validator("scenario")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("must not be empty")
        return v


class KovaaksGoalUpdate(BaseModel):
    """Only the fields sent are changed; send ended_on to end a focus."""
    scenario: Optional[str] = Field(None, min_length=1, max_length=300)
    cue: Optional[str] = Field(None, max_length=500)
    started_on: Optional[date] = None
    ended_on: Optional[date] = None
    target_score: Optional[float] = Field(None, ge=0)
    target_accuracy: Optional[float] = Field(None, ge=0, le=1)
    target_kills: Optional[int] = Field(None, ge=0)
    baseline_score: Optional[float] = Field(None, ge=0)
    baseline_accuracy: Optional[float] = Field(None, ge=0, le=1)
    baseline_kills: Optional[int] = Field(None, ge=0)
    note: Optional[str] = Field(None, max_length=2000)


class KovaaksGoalValues(BaseModel):
    score: Optional[float] = None
    accuracy: Optional[float] = None
    kills: Optional[float] = None


class KovaaksGoalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    scenario: str
    cue: Optional[str] = None
    started_on: date
    ended_on: Optional[date] = None
    active: bool
    target_score: Optional[float] = None
    target_accuracy: Optional[float] = None
    target_kills: Optional[int] = None
    note: Optional[str] = None
    baseline: KovaaksGoalValues = Field(..., description="Given by the coach, else measured")
    baseline_source: Dict[str, str] = Field(..., description="Per value: 'given' or 'measured'")
    baseline_days: List[date] = Field(..., description="Days a measured baseline comes from")
    day_number: int = Field(..., description="Day of the focus, 1 = its first day")
    latest: Optional[KovaaksDay] = Field(None, description="The latest day played since the start")
    judged: Optional[KovaaksDay] = Field(None, description="The latest complete day (3+ runs): the targets are "
                                                           "checked against it")
    met: Dict[str, bool] = Field(..., description="Per target: reached on the judged day")
    all_met: Optional[bool] = None
    days: List[KovaaksDay] = Field(..., description="All days since the start")
    created_at: datetime
    updated_at: datetime


class KovaaksGoals(BaseModel):
    goals: List[KovaaksGoalRead]


class KovaaksWeek(BaseModel):
    week_start: date = Field(..., description="Monday")
    minutes: float = Field(..., description="Time in sittings: first run's start to last run's end")
    run_minutes: float = Field(..., description="Time in runs alone")
    sittings: int
    runs: int


class KovaaksPractice(BaseModel):
    budget_minutes: int = Field(..., description="Planned per week: a ceiling as much as a target")
    session_gap_minutes: int
    weeks: List[KovaaksWeek] = Field(..., description="Oldest first; the last one is this week")
