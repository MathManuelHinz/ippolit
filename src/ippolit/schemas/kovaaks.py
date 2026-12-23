"""Pydantic schemas for KovaaK's aim trainer runs."""

from typing import List, Optional
from datetime import date, datetime

from pydantic import BaseModel, Field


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


class KovaaksRuns(BaseModel):
    """The runs of a scenario in the order they were played."""
    scenario: str
    best_score: Optional[float] = None
    runs: List[KovaaksRunRead]
