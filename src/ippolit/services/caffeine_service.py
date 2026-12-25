"""The caffeine level in the blood over time, modelled from the logged doses.

One-compartment model with first-order absorption and first-order elimination, which is how the
pharmacokinetic literature describes caffeine (Perera et al. 2011; Arnaud, Handb Exp Pharmacol).
A dose D taken at time 0 gives the plasma concentration

    C(t) = D / V * ka / (ka - ke) * (exp(-ke * t) - exp(-ka * t))

and doses add up, so the curve of a day is the sum over all doses. V is the volume of distribution
(about 0.7 l per kg of body weight), ke = ln 2 / half-life, ka the absorption rate.

The half-life is the weak parameter: between people it ranges from about 1.5 to 9.5 hours (mean
about 4.3 h in non-smokers), so HALF_LIFE_H is only a starting value and the caller can pass its
own, for instance to fit the curve to how the user actually sleeps.

Doses come from the food diary only, because that is where the clock time of a dose is known: every
food entry whose caffeine_mg is set (the Huel latte, Mio Mate) is one dose at its logged time. The
caffeine variable of the main database is deliberately not used: its values carry no time, so the
old entries would need a guessed one. Food entries logged without a time are counted and reported
as `without_time`, not drawn into the curve.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional, Sequence

from sqlalchemy.orm import Session

from ..day import DAY_START_HOUR as SHARED_DAY_START_HOUR
from ..models import DataType, ScalarEntry
from ..models.food import FoodEntry

# Volume of distribution, litres per kg of body weight
VD_L_PER_KG = 0.7
# Elimination half-life in hours (mean of healthy non-smoking adults)
HALF_LIFE_H = 4.5
# Absorption rate constant per hour (peak after about 30-60 min)
KA_PER_H = 5.0
# The half-life is not measured for the user. Most healthy adults lie between these two; the
# curve is shown with a band from the faster to the slower one until it is measured.
BAND_HALF_LIFE_H = (3.0, 8.0)
# Body weight used when nothing was ever logged
DEFAULT_WEIGHT_KG = 70.0
# A dose logged before this hour counts for the day before (like the food diary; ippolit.day)
DAY_START_HOUR = SHARED_DAY_START_HOUR


@dataclass
class Dose:
    """One caffeine dose: when it was taken, how much, and which food it came from."""

    at: datetime          # local time, naive
    mg: float
    source: str           # the name of the food

    def as_dict(self) -> Dict[str, object]:
        return {"at": self.at.isoformat(timespec="minutes"), "mg": round(self.mg, 1),
                "source": self.source}


def concentration(doses: Sequence[Dose], at: datetime, volume_l: float,
                  half_life_h: float = HALF_LIFE_H, ka: float = KA_PER_H) -> float:
    """Plasma concentration in mg/l at `at`, from every dose taken before it."""
    ke = math.log(2) / half_life_h
    total = 0.0
    for d in doses:
        hours = (at - d.at).total_seconds() / 3600
        if hours <= 0:
            continue
        total += d.mg / volume_l * ka / (ka - ke) * (math.exp(-ke * hours) - math.exp(-ka * hours))
    return max(total, 0.0)


class CaffeineService:
    """Doses and the modelled level, from the main database (and food for the times)."""

    def __init__(self, db: Session, food_db: Optional[Session] = None):
        self.db = db
        self.food_db = food_db

    # --- inputs ----------------------------------------------------------------------------

    def weight_kg(self, day: Optional[date] = None) -> float:
        """The last weight logged on or before `day`, else the first one after it."""
        dt = self.db.query(DataType).filter(DataType.name == "weight").first()
        if not dt:
            return DEFAULT_WEIGHT_KG
        q = self.db.query(ScalarEntry).filter(ScalarEntry.data_type_id == dt.id)
        entry = None
        if day:
            entry = q.filter(ScalarEntry.date <= day).order_by(ScalarEntry.date.desc()).first()
        if not entry:
            entry = q.order_by(ScalarEntry.date.desc()).first()
        return float(entry.value) if entry and entry.value else DEFAULT_WEIGHT_KG

    def _entries(self, start: date, end: date) -> List[FoodEntry]:
        """The food entries of those days that added caffeine."""
        if not self.food_db:
            return []
        return (self.food_db.query(FoodEntry)
                .filter(FoodEntry.day >= start, FoodEntry.day <= end,
                        FoodEntry.caffeine_mg.isnot(None), FoodEntry.caffeine_mg > 0)
                .all())

    def doses(self, start: date, end: date) -> List[Dose]:
        """Every caffeine dose logged in the food diary from `start` to `end`, in time order.

        A dose logged before 04:00 counts for the day before, as in the food diary, so it sits on
        the night of that day. Entries without a clock time cannot be placed and are left out;
        `without_time` counts them.
        """
        doses: List[Dose] = []
        for r in self._entries(start, end):
            if not r.time:
                continue
            hour, minute = (int(x) for x in r.time.split(":"))
            at = datetime.combine(r.day, time(hour, minute))
            if hour < DAY_START_HOUR:
                at += timedelta(days=1)           # after midnight still counts for that day
            name = r.item.name if r.item else (r.free_text or "food")
            doses.append(Dose(at=at, mg=float(r.caffeine_mg), source=name))
        return sorted(doses, key=lambda d: d.at)

    def without_time(self, start: date, end: date) -> int:
        """How many caffeine foods of those days were logged without a clock time."""
        return sum(1 for r in self._entries(start, end) if not r.time)

    # --- the curve --------------------------------------------------------------------------

    def curve(self, start: date, end: date, step_min: int = 10,
              half_life_h: float = HALF_LIFE_H, ka: float = KA_PER_H) -> Dict[str, object]:
        """The modelled level every `step_min` minutes over the days `start` to `end`.

        Doses of the three days before `start` are taken into account as well, so the curve does
        not start at zero when something was drunk the evening before.
        """
        doses = self.doses(start - timedelta(days=3), end + timedelta(days=1))
        weight = self.weight_kg(end)
        volume = VD_L_PER_KG * weight
        begin = datetime.combine(start, time(DAY_START_HOUR))
        finish = datetime.combine(end + timedelta(days=1), time(DAY_START_HOUR))

        fast_h, slow_h = BAND_HALF_LIFE_H
        times: List[datetime] = []
        values: List[float] = []
        low: List[float] = []
        high: List[float] = []
        t = begin
        while t <= finish:
            times.append(t)
            values.append(round(concentration(doses, t, volume, half_life_h, ka), 4))
            low.append(round(concentration(doses, t, volume, fast_h, ka), 4))
            high.append(round(concentration(doses, t, volume, slow_h, ka), 4))
            t += timedelta(minutes=step_min)

        shown = [d for d in doses if begin <= d.at <= finish]
        peak = max(values) if values else 0.0
        return {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "step_min": step_min,
            "half_life_h": half_life_h,
            "ka_per_h": ka,
            "weight_kg": round(weight, 1),
            "volume_l": round(volume, 1),
            "timestamps": [t.isoformat(timespec="minutes") for t in times],
            "values": values,                                   # mg/l
            "mg_in_body": [round(v * volume, 1) for v in values],
            # The same curve for a fast and a slow half-life: where the real one may lie
            "band": {"fast_half_life_h": fast_h, "slow_half_life_h": slow_h,
                     "low": low, "high": high},
            "doses": [d.as_dict() for d in shown],
            "without_time": self.without_time(start, end),
            "peak": round(peak, 3),
        }

    def level_at(self, when: datetime, half_life_h: float = HALF_LIFE_H,
                 ka: float = KA_PER_H) -> float:
        """The modelled level in mg/l at one moment, e.g. at bedtime."""
        day = when.date()
        doses = self.doses(day - timedelta(days=3), day + timedelta(days=1))
        return round(concentration(doses, when, VD_L_PER_KG * self.weight_kg(day),
                                   half_life_h, ka), 4)
