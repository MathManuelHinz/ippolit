# Schemas package - Pydantic models for API request/response validation

from .data_types import (
    DataTypeBase,
    DataTypeCreate,
    DataTypeUpdate,
    DataTypeRead,
    DataTypeList,
)

from .entries import (
    ScalarEntryCreate,
    ScalarEntryRead,
    ArrayEntryCreate,
    ArrayEntryRead,
    TaskEntryCreate,
    TaskEntryRead,
    DailyEntryData, 
    DailyCompletionStats,
    DailySummary,
    EntryRangeQuery,
    ScalarEntryRange,
    ArrayEntryRange,
    TaskEntryRange,
    DailyLayoutCreate,
    DailyLayoutSummary,
)

from .kovaaks import (
    KovaaksFiles,
    KovaaksImportResult,
    KovaaksScenario,
    KovaaksScenarioList,
    KovaaksBenchmark,
    KovaaksBenchmarkScenario,
    KovaaksBenchmarkDay,
    KovaaksBenchmarkDays,
    KovaaksRunRead,
    KovaaksRuns,
)

from .timeseries import (
    TimeseriesRead,
    TimeseriesList,
    TimeseriesPoints,
)

__all__ = [
    # KovaaK's schemas
    "KovaaksFiles",
    "KovaaksImportResult",
    "KovaaksScenario",
    "KovaaksScenarioList",
    "KovaaksBenchmark",
    "KovaaksBenchmarkScenario",
    "KovaaksBenchmarkDay",
    "KovaaksBenchmarkDays",
    "KovaaksRunRead",
    "KovaaksRuns",
    # Timeseries schemas
    "TimeseriesRead",
    "TimeseriesList",
    "TimeseriesPoints",
    # Data type schemas
    "DataTypeBase",
    "DataTypeCreate", 
    "DataTypeUpdate",
    "DataTypeRead",
    "DataTypeList",
    # Entry schemas
    "ScalarEntryCreate",
    "ScalarEntryRead",
    "ArrayEntryCreate", 
    "ArrayEntryRead",
    "TaskEntryCreate",
    "TaskEntryRead",
    "DailyEntryData",
    "DailyCompletionStats", 
    "DailySummary",
    "EntryRangeQuery",
    "ScalarEntryRange",
    "ArrayEntryRange",
    "TaskEntryRange",
    "DailyLayoutCreate",
    "DailyLayoutSummary",
]