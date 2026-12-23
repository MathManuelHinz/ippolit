"""Import and query KovaaK's aim trainer runs (the game's "... Stats.csv" files)."""

from __future__ import annotations

import csv
import io
import re
import zlib
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Set

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import DataKind, KovaaksRun
from .entry_service import EntryService, ScalarEntryService

# e.g. "1wall6targets TE - Challenge - 2026.11.14-18.30.45 Stats.csv"
FILE_NAME = re.compile(
    r"^(?P<scenario>.+) - (?P<mode>[A-Za-z ]+) - "
    r"(?P<played>\d{4}\.\d{2}\.\d{2}-\d{2}\.\d{2}\.\d{2}) Stats\.csv$"
)
FILE_SUFFIX = "Stats.csv"

# A complete run is one pass through this playlist (Voltaic VT Novice), in order;
# replaying the current challenge in between is fine, a break of PASS_MAX_GAP ends it
PLAYLIST = [
    "VT Pasu Rasp Novice", "VT Bounceshot Novice", "VT 1w6ts Rasp Novice", "VT Multiclick 120 Novice",
    "VT Smoothbot Novice", "VT PreciseOrb Novice", "VT Plaza Novice", "VT Air Novice",
    "VT psalmTS Novice", "VT skyTS Novice", "VT evaTS Novice", "VT bounceTS Novice",
]
PASS_MAX_GAP = timedelta(minutes=30)
# Daily count of complete runs in the main database; a run started before 04:00
# counts for the previous day, like a weighing
DAILY_DATA_TYPE = ("kovaaks_runs", "Complete runs of the KovaaK's VT Novice playlist", "runs")
DAY_START = timedelta(hours=4)

# Viscose Benchmarks S2, difficulty "Easier" (KovaaK's benchmark 2335): its scenarios in
# the order of the benchmark as (category, subcategory, scenario, score targets). The 9
# score targets (the benchmark's ranks, lowest first) only serve as a common scale, see
# benchmark_percent(). Source: the benchmark's
# sheet (docs.google.com/spreadsheets/d/1WeuEk444WOkTpvOGMYiertxwlI9gRQSapYiwxjFbT08)
# and evxl.app for the exact scenario names
BENCHMARK_NAME = "Viscose Benchmarks S2 (Easier)"
BENCHMARK = [
    # Control Tracking
    ("Control Tracking", "Arm", "Smoothsphere Viscose Easier", [5500, 6500, 8050, 9200, 10200, 11400, 12300, 13050, 13600]),
    ("Control Tracking", "Arm", "Whisphere Viscose Easier", [6800, 9400, 10300, 11100, 12800, 14500, 16200, 17500, 18500]),
    ("Control Tracking", "Arm", "SmoothBot Perfected Easier", [2000, 2500, 3000, 3350, 3650, 4100, 4500, 4775, 5025]),
    ("Control Tracking", "Wrist", "Leapstrafes Control wobin Easier", [1200, 1600, 2025, 2250, 2450, 2750, 3000, 3250, 3450]),
    ("Control Tracking", "Wrist", "Controlsphere SuperbAim Viscose Easier", [4200, 5100, 6200, 7050, 7975, 9050, 10000, 10800, 11750]),
    ("Control Tracking", "Wrist", "VT Controlsphere Viscose Easier", [1100, 1600, 2100, 2450, 2750, 3175, 3500, 3800, 4100]),
    ("Control Tracking", "Fingertip", "Air Angelic 4 Voltaic Easy 70%", [2600, 3050, 3575, 3950, 4175, 4475, 4700, 4850, 5100]),
    ("Control Tracking", "Fingertip", "cloverRawControl Viscose Easier 50cm", [5000, 5850, 6400, 7100, 7800, 9200, 10000, 10700, 11500]),
    ("Control Tracking", "Fingertip", "Flower Easier 50cm", [1050, 1350, 1650, 2000, 2350, 2575, 2875, 3200, 3475]),
    ("Control Tracking", "Blending", "PGTI Voltaic Easy Smoother", [550, 700, 1050, 1200, 1375, 1675, 1950, 2250, 2500]),
    ("Control Tracking", "Blending", "Air CELESTIAL No UFO Easier", [800, 817, 842, 852, 862, 873, 882.5, 889, 895.5]),
    ("Control Tracking", "Blending", "RawControlSphere Easier", [4700, 5900, 7400, 8200, 8900, 10400, 11000, 12300, 13200]),
    # Reactive Tracking
    ("Reactive Tracking", "Control", "Ground Plaza Sparky v3 Easy", [780, 805, 833, 845, 854, 866, 876, 884, 889]),
    ("Reactive Tracking", "Control", "Air Spectral Easy 85%", [870, 895, 907, 913, 917, 922, 926, 929, 932]),
    ("Reactive Tracking", "Speed", "VT Aether Bot 1 Easier", [1200, 1600, 1850, 2100, 2400, 2700, 3000, 3250, 3475]),
    ("Reactive Tracking", "Speed", "Plink Palace Easy Less Blinks", [1300, 1600, 2000, 2175, 2300, 2525, 2775, 2925, 3100]),
    ("Reactive Tracking", "Reading", "Air Pure Easier No UFO", [875, 895, 912, 919, 923, 928, 933, 937, 940]),
    ("Reactive Tracking", "Reading", "Air Voltaic Invincible 4 Easier", [1750, 2350, 2800, 3050, 3200, 3500, 3900, 4100, 4250]),
    # Flick Tech
    ("Flick Tech", "Speed", "ww5t Voltaic Slightly Larger", [70, 80, 92, 97, 101, 108, 113, 119, 125]),
    ("Flick Tech", "Speed", "voxTargetSwitch 2 Large", [59, 68, 78, 84, 92, 99, 106, 113, 120]),
    ("Flick Tech", "Speed", "aimerz+ Static Switching 6 Bot Slightly Larger", [78, 89, 98, 103, 109, 115, 121, 126, 131]),
    ("Flick Tech", "Stability", "1w6ts reload v2 20% bigger", [64, 71, 78, 85, 91, 97, 103, 109, 115]),
    ("Flick Tech", "Stability", "beanTS Larger", [53, 64, 75, 86, 96, 106, 116, 126, 137]),
    ("Flick Tech", "Stability", "StaticSwitchingVox", [67, 76, 86, 91, 96, 101, 108, 114, 119]),
    ("Flick Tech", "Micro", "1w2ts reload smallflicks larger", [76, 85, 93, 100, 106, 112, 118, 124, 130]),
    ("Flick Tech", "Micro", "eth Pasu Micro Easier", [600, 700, 775, 850, 925, 1000, 1075, 1150, 1225]),
    ("Flick Tech", "Micro", "waldoTS Novice", [51, 63, 74, 85, 96, 107, 118, 129, 140]),
    ("Flick Tech", "Post-Flick", "kinTS Voltaic Easy 85%", [35, 38, 44, 49, 54, 59, 63, 67, 72]),
    ("Flick Tech", "Post-Flick", "domiSwitch Easier", [3000, 3600, 4200, 4800, 5400, 6000, 6500, 7000, 7500]),
    ("Flick Tech", "Post-Flick", "B180T Voltaic Easy Slower", [32, 37, 42, 47, 52, 57, 62, 67, 72]),
    # Click Timing
    ("Click Timing", "Reading", "Pasu Voltaic Reload Easier", [38, 46, 52, 59, 65, 72, 78, 84, 91]),
    ("Click Timing", "Reading", "VT Bounceshot Viscose Easier", [300, 380, 460, 540, 610, 690, 750, 810, 870]),
    ("Click Timing", "Reading", "CatClick Easier", [27, 35, 42, 49, 56, 63, 69, 75, 80]),
    ("Click Timing", "Precision", "1w3ts Pasu Perfected Micro Goated Larger 80%", [420, 530, 640, 750, 860, 970, 1080, 1190, 1300]),
    ("Click Timing", "Precision", "Popcorn MV Easier", [90, 150, 200, 240, 280, 320, 360, 390, 420]),
    ("Click Timing", "Precision", "skyClick Goated Easier", [60, 71, 80, 89, 95, 102, 107, 112, 117]),
    ("Click Timing", "Stability", "VoxTS Click Easier", [48, 57, 64, 72, 79, 86, 93, 99, 105]),
    ("Click Timing", "Stability", "VT Floating Heads Viscose Easier", [400, 500, 580, 645, 700, 790, 870, 930, 1015]),
    ("Click Timing", "Stability", "psalmTS Viscose Click Easier", [31, 39, 45, 51, 57, 63, 69, 74, 80]),

]
# Type of the benchmark's scenarios by category (instead of guessing it from the shots)
BENCHMARK_KINDS = {
    "Control Tracking": "tracking", "Reactive Tracking": "tracking",
    "Flick Tech": "flick", "Click Timing": "flick",
}
_BENCHMARK_BY_NAME = {name.strip().lower(): (category, sub) for category, sub, name, _ in BENCHMARK}
# "Recent form": runs of this many days, in % of the best score
RECENT_DAYS = 7


def benchmark_entry(scenario: Optional[str]) -> Optional[tuple]:
    """(category, subcategory) of a scenario of the benchmark (case is ignored), else None."""
    return _BENCHMARK_BY_NAME.get((scenario or "").strip().lower())


def benchmark_percent(score: Optional[float], targets: List[float]) -> Optional[float]:
    """A score on a common scale of 0-100 % for all scenarios: each score target of the
    benchmark is one equal step (0 % = score 0, 100 % = the highest target, linear in
    between); higher scores stay at 100 %."""
    if score is None:
        return None
    step = 100 / len(targets)
    lower = 0.0
    for i, target in enumerate(targets):
        if score < target:
            return max(0.0, (i + (score - lower) / (target - lower)) * step)
        lower = target
    return 100.0


# Tracking weapons fire continuously and count every tick as a shot, so a kill
# takes many "shots"; flicking takes about one (a missed click or two at most)
TRACKING_SHOTS_PER_KILL = 3


@dataclass
class ParsedRun:
    """The values read from one stats file."""

    scenario: Optional[str] = None
    played_at: Optional[datetime] = None
    score: Optional[float] = None
    accuracy: Optional[float] = None
    kind: Optional[str] = None  # "tracking" or "flick"


def _float(text: Optional[str]) -> Optional[float]:
    try:
        return float(text) if text is not None else None
    except ValueError:
        return None


def parse_run(file_name: str, content: bytes) -> ParsedRun:
    """Read scenario and time from the file name, score and accuracy from the content.

    The file has a table of kills, a table of weapons (shots and hits) and
    summary lines like "Score:,740.0" and "Scenario:,1wall6targets TE".
    """
    run = ParsedRun()
    match = FILE_NAME.match(file_name)
    if match:
        run.scenario = match["scenario"]
        run.played_at = datetime.strptime(match["played"], "%Y.%m.%d-%H.%M.%S")

    summary: Dict[str, str] = {}
    shots = hits = 0.0
    weapon_columns = None  # (shots, hits) column while in the weapon table
    for row in csv.reader(io.StringIO(content.decode("utf-8-sig", errors="replace"))):
        if not any(cell.strip() for cell in row):
            weapon_columns = None
            continue
        if row[0].strip() == "Weapon" and "Shots" in row and "Hits" in row:
            weapon_columns = (row.index("Shots"), row.index("Hits"))
            continue
        if weapon_columns:
            row_shots, row_hits = (_float(row[i]) if i < len(row) else None for i in weapon_columns)
            if row_shots is None or row_hits is None:
                weapon_columns = None
            else:
                shots += row_shots
                hits += row_hits
                continue
        if row[0].strip().endswith(":") and len(row) > 1:
            summary[row[0].strip()[:-1]] = row[1].strip()

    run.scenario = summary.get("Scenario") or run.scenario
    run.score = _float(summary.get("Score"))
    if shots > 0:
        run.accuracy = hits / shots
        # Pure tracking scenarios (e.g. Smoothbot) have no kills at all
        kills = _float(summary.get("Kills")) or 0
        run.kind = "tracking" if kills == 0 or shots / kills >= TRACKING_SHOTS_PER_KILL else "flick"
    entry = benchmark_entry(run.scenario)
    if entry:
        run.kind = BENCHMARK_KINDS[entry[0]]
    return run


class KovaaksService:
    """Runs in the KovaaK's database."""

    def __init__(self, db_session: Session):
        self.db = db_session

    def known_files(self) -> Set[str]:
        """File names of all imported runs."""
        return {name for (name,) in self.db.query(KovaaksRun.file_name)}

    def import_file(self, file_name: str, content: bytes) -> Optional[KovaaksRun]:
        """Store a stats file; None if a file of that name was imported before."""
        if self.db.query(KovaaksRun.id).filter(KovaaksRun.file_name == file_name).first():
            return None
        parsed = parse_run(file_name, content)
        run = KovaaksRun(
            file_name=file_name,
            scenario=parsed.scenario,
            played_at=parsed.played_at,
            score=parsed.score,
            accuracy=parsed.accuracy,
            kind=parsed.kind,
            raw=zlib.compress(content, 9),
        )
        self.db.add(run)
        self.db.commit()
        return run

    def reparse_all(self) -> int:
        """Parse all stored files again (after a change of parse_run); returns the number of runs."""
        runs = self.db.query(KovaaksRun).all()
        for run in runs:
            parsed = parse_run(run.file_name, zlib.decompress(run.raw))
            run.scenario, run.played_at = parsed.scenario, parsed.played_at
            run.score, run.accuracy, run.kind = parsed.score, parsed.accuracy, parsed.kind
        self.db.commit()
        return len(runs)

    def scenarios(self) -> List[dict]:
        """All scenarios with their number of runs and best score, most recently played first."""
        rows = (
            self.db.query(
                KovaaksRun.scenario,
                func.count(KovaaksRun.id),
                func.max(KovaaksRun.score),
                func.max(KovaaksRun.played_at),
            )
            .filter(KovaaksRun.scenario.isnot(None))
            .group_by(KovaaksRun.scenario)
            .all()
        )
        # Type of a scenario: that of most of its runs
        kind_counts: Dict[str, Counter] = {}
        for name, kind, count in (
            self.db.query(KovaaksRun.scenario, KovaaksRun.kind, func.count(KovaaksRun.id))
            .filter(KovaaksRun.kind.isnot(None))
            .group_by(KovaaksRun.scenario, KovaaksRun.kind)
        ):
            kind_counts.setdefault(name, Counter())[kind] = count
        result = [
            {
                "name": name, "runs": runs, "best_score": best, "last_played": last,
                "kind": kind_counts[name].most_common(1)[0][0] if name in kind_counts else None,
            }
            for name, runs, best, last in rows
        ]
        result.sort(key=lambda s: s["last_played"] or datetime.min, reverse=True)
        return result

    def complete_runs_per_day(self) -> Dict[date, int]:
        """Number of complete passes through PLAYLIST per day (by the start of the pass)."""
        counts: Counter = Counter()
        position, started, previous = 0, None, None
        for scenario, played_at in (
            self.db.query(KovaaksRun.scenario, KovaaksRun.played_at)
            .filter(KovaaksRun.played_at.isnot(None))
            .order_by(KovaaksRun.played_at)
        ):
            if previous is not None and played_at - previous > PASS_MAX_GAP:
                position = 0
            previous = played_at
            if scenario == PLAYLIST[position]:
                if position == 0:
                    started = played_at
                position += 1
                if position == len(PLAYLIST):
                    counts[(started - DAY_START).date()] += 1
                    position = 0
            elif position > 0 and scenario == PLAYLIST[position - 1]:
                continue  # the current challenge again
            elif scenario == PLAYLIST[0]:
                position, started = 1, played_at
            else:
                position = 0
        return dict(counts)

    def write_daily_runs(self, main_db: Session) -> int:
        """Write the complete runs per day to the main database; returns the number of changed days."""
        name, description, unit = DAILY_DATA_TYPE
        entries = EntryService(main_db)
        data_type = entries.get_data_type_by_name(name) or entries.create_data_type(
            name=name, data_kind=DataKind.SCALAR, description=description, unit=unit
        )
        scalars = ScalarEntryService(main_db)
        changed = 0
        for day, count in sorted(self.complete_runs_per_day().items()):
            entry = scalars.get_entry(data_type.id, day)
            if entry is None or entry.value != count:
                scalars.create_or_update_entry(data_type.id, day, float(count))
                changed += 1
        return changed

    def _benchmark_runs(self) -> Dict[str, List[KovaaksRun]]:
        """The runs with a score of each scenario of BENCHMARK (by lower-case name), in the
        order played; names are matched ignoring case, the stats files may spell them differently."""
        by_name: Dict[str, List[KovaaksRun]] = {}
        for run in (self.db.query(KovaaksRun)
                    .filter(KovaaksRun.score.isnot(None), KovaaksRun.played_at.isnot(None))
                    .order_by(KovaaksRun.played_at)):
            key = (run.scenario or "").strip().lower()
            if key in _BENCHMARK_BY_NAME:
                by_name.setdefault(key, []).append(run)
        return by_name

    def benchmark(self, now: Optional[datetime] = None) -> List[dict]:
        """The scenarios of BENCHMARK in its order, with category, number of runs, best score,
        last play, the best and the last score on the benchmark's 0-100 % scale and the recent form
        (average of the runs of the last RECENT_DAYS days in % of the best score)."""
        recent_since = (now or datetime.now()) - timedelta(days=RECENT_DAYS)
        by_name = self._benchmark_runs()
        result = []
        for category, subcategory, name, targets in BENCHMARK:
            runs = by_name.get(name.lower(), [])
            best = max((r.score for r in runs), default=None)
            recent = [r.score / best * 100 for r in runs if r.played_at >= recent_since and best and best > 0]
            result.append({
                "name": name, "category": category, "subcategory": subcategory,
                "kind": BENCHMARK_KINDS[category], "runs": len(runs), "best_score": best,
                "last_played": runs[-1].played_at if runs else None,
                "benchmark_percent": benchmark_percent(best, targets),
                "last_score": runs[-1].score if runs else None,
                "last_percent": benchmark_percent(runs[-1].score, targets) if runs else None,
                "recent_percent": sum(recent) / len(recent) if recent else None,
                "recent_runs": len(recent),
            })
        return result

    def benchmark_days(self) -> List[dict]:
        """Per day (starting at 04:00) the average of all runs of the benchmark's scenarios,
        each in % of the best score of its scenario."""
        days: Dict[date, List[float]] = {}
        scenarios: Dict[date, Set[str]] = {}
        for key, runs in self._benchmark_runs().items():
            best = max(r.score for r in runs)
            if best <= 0:
                continue
            for run in runs:
                day = (run.played_at - DAY_START).date()
                days.setdefault(day, []).append(run.score / best * 100)
                scenarios.setdefault(day, set()).add(key)
        return [
            {"day": day, "average_percent": sum(values) / len(values), "runs": len(values),
             "scenarios": len(scenarios[day])}
            for day, values in sorted(days.items())
        ]

    def runs(self, scenario: str) -> List[KovaaksRun]:
        """The runs of a scenario in the order they were played (case of the name is ignored)."""
        return (
            self.db.query(KovaaksRun)
            .filter(func.lower(KovaaksRun.scenario) == scenario.strip().lower())
            .order_by(KovaaksRun.played_at, KovaaksRun.file_name)
            .all()
        )
