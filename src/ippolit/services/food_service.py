"""Food log: the list of foods (predefined + user-added) and the eaten entries."""

from __future__ import annotations

from datetime import date, datetime, timezone
from itertools import permutations
from typing import Dict, List, Optional, Protocol

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..day import DAY_START as SHARED_DAY_START, day_of, time_sort_key, time_sort_sql
from ..models import FoodEntry, FoodItem, FoodItemPart

# Like a weighing, something eaten before 04:00 counts for the previous day (the shared day rule)
DAY_START = SHARED_DAY_START
# Caffeine per drink; logging the drink adds it to the daily caffeine counter of the main database
HUEL_LATTE = "Huel Black: Caffè Latte"
HUEL_LATTE_CAFFEINE_MG = 95.0
# Drinks of the user's list and their ml per unit, set once when the fluid columns are new:
# (name, ml, plain water). One refill of the flask is 690 ml (measured by the user, 2026-12-20).
DEFAULT_FLUIDS = [("Water refill", 690.0, True), ("Mio Mio Mate Zero", 500.0, False)]

_TOFU = ("chickpea tofu and carrots with Kikkoman soy sauce and pepper, cooked in the oven with "
         "REWE heat-resistant olive oil")
TOFU, CARROTS, COUSCOUS, POTATOES = "Chickpea tofu (oven)", "Carrots (oven)", "Couscous", "Potatoes (air fryer)"
OLD_TOFU_CARROTS = "Chickpea tofu & carrots (oven)"  # one part until 2026-12-19, now TOFU + CARROTS
COUSCOUS_MEAL, POTATO_MEAL = "Chickpea tofu, carrots & couscous", "Chickpea tofu, carrots & potatoes"
# Parts can be logged alone or as part of a meal
DEFAULT_PARTS = [
    {"name": TOFU, "unit": "portion",
     "components": "chickpea tofu, cooked in the oven with REWE heat-resistant olive oil"},
    {"name": CARROTS, "unit": "carrot",
     "components": "carrots with Kikkoman soy sauce and pepper, cooked in the oven with REWE heat-resistant "
                   "olive oil; counted per carrot"},
    {"name": COUSCOUS, "unit": "portion",
     "components": "couscous prepared with some olive oil (a different kind than the REWE oil)"},
    {"name": POTATOES, "unit": "large potato",
     "components": "large potatoes cooked in the air fryer with REWE heat-resistant olive oil "
                   "(the same oil as the tofu); counted per potato"},
]
# (part, amount in one meal): both meals have 2 carrots, the potato meal 2 large potatoes
DEFAULT_MEALS = {COUSCOUS_MEAL: [(TOFU, 1.0), (CARROTS, 2.0), (COUSCOUS, 1.0)],
                 POTATO_MEAL: [(TOFU, 1.0), (CARROTS, 2.0), (POTATOES, 2.0)]}
# Potatoes until 2026-12-19: one portion = 2 large potatoes
_OLD_POTATO_TEXT = ("2 large potatoes cooked in the air fryer with REWE heat-resistant olive oil "
                    "(the same oil as the tofu)")
# Carrots until 2026-12-19: one portion = 2 carrots
_OLD_CARROT_TEXT = ("2 carrots with Kikkoman soy sauce and pepper, cooked in the oven with REWE heat-resistant "
                    "olive oil (one portion = always 2 carrots)")
DEFAULT_ITEMS = [
    {"name": COUSCOUS_MEAL, "unit": "portion"},
    {"name": POTATO_MEAL, "unit": "portion"},
    {"name": HUEL_LATTE, "unit": "drink", "manufacturers": "Huel (Huel Black Edition)",
     "components": "Huel Black Edition, flavour Caffè Latte", "caffeine_mg": HUEL_LATTE_CAFFEINE_MG},
    {"name": "Huel Black: Chocolate", "unit": "drink", "manufacturers": "Huel (Huel Black Edition)",
     "components": "Huel Black Edition, flavour Chocolate"},
] + DEFAULT_PARTS
# What the two meals said before they were made of parts (replaced only if unchanged)
_OLD_MEAL_TEXT = {
    COUSCOUS_MEAL: f"{_TOFU}; couscous prepared with some olive oil (a different kind)",
    POTATO_MEAL: f"{_TOFU}; 2-3 big potatoes from the air fryer with the same REWE olive oil",
}

# The user's usual weekday (Mon-Fri), in this order. Only a suggestion: the website shows it
# pre-filled and the assistant can log it on request; nothing is stored by itself.
# Matched by name (case-insensitive) in the food list.
WEEKDAY_PLAN = ["Huel Black: Caffè Latte", "Chickpea tofu, carrots & couscous", "Chickpea tofu, carrots & potatoes"]
# Variants that count as a meal of the plan when logged instead of it (e.g. another sauce)
POTATO_CURRY_MEAL = "Chickpea tofu, carrots & potatoes (currywurst sauce)"
PLAN_ALTERNATIVES = {POTATO_MEAL: [POTATO_CURRY_MEAL]}


class FoodError(ValueError):
    """A request that cannot be carried out (unknown food or entry, duplicate name)."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def current_day_and_time() -> tuple[date, str]:
    now = datetime.now()
    return day_of(now), now.strftime("%H:%M")


class CaffeineCounter(Protocol):
    """The daily caffeine counter (array of mg values per day) in the main database."""

    def add(self, day: date, mg: float) -> bool: ...

    def remove(self, day: date, mg: float) -> bool: ...


class FluidTotals(Protocol):
    """The daily water_litres / fluid_litres values in the main database."""

    def write(self, totals: Dict[date, dict]) -> int: ...


class FoodService:
    def __init__(self, db: Session, caffeine: Optional[CaffeineCounter] = None,
                 fluids: Optional[FluidTotals] = None):
        self.db = db
        self.caffeine = caffeine  # None: entries do not touch the caffeine counter
        self.fluids = fluids      # None: the daily litres are not written

    # --- fluids --------------------------------------------------------------------------------
    def fluids_per_day(self) -> Dict[date, dict]:
        """{day: {"water_litres": l or None, "fluid_litres": l}} from the logged drinks (foods with
        fluid_ml). One entry = the item's ml x amount, drunk on the entry's day (a water refill
        stands for the flask that was just emptied). Days before the first logged water have no
        values: water was not tracked then and other drinks alone would look like a dry day. Later
        days without any drink entry have no values either (missing, not 0); water_litres is None
        on a day with other drinks only."""
        totals: Dict[date, dict] = {}
        for e in self.db.query(FoodEntry).filter(FoodEntry.item_id.isnot(None)).all():
            ml = unit_value(e.item, "fluid_ml") if e.item is not None else None
            if not ml:
                continue
            t = totals.setdefault(e.day, {"water": None, "fluid": 0.0})
            t["fluid"] += ml * e.amount
            if e.item.water:
                t["water"] = (t["water"] or 0.0) + ml * e.amount
        first = min((d for d, t in totals.items() if t["water"] is not None), default=None)
        if first is None:
            return {}
        return {d: {"water_litres": round(t["water"] / 1000, 2) if t["water"] is not None else None,
                    "fluid_litres": round(t["fluid"] / 1000, 2)}
                for d, t in totals.items() if d >= first}

    def set_default_fluids(self) -> List[str]:
        """Once, when the fluid columns are new: the known drinks get their ml per unit."""
        by_name, done = self._by_name(), []
        for name, ml, water in DEFAULT_FLUIDS:
            it = by_name.get(name.casefold())
            if it is not None and it.fluid_ml is None:
                it.fluid_ml, it.water = ml, water
                done.append(f"{name} {ml:g} ml")
        self.db.commit()
        return done

    def sync_fluids(self) -> int:
        """Bring the daily litres in the main database in line with the entries; returns changes."""
        return self.fluids.write(self.fluids_per_day()) if self.fluids is not None else 0

    # --- the list of foods ---------------------------------------------------------------------
    def seed_default_items(self) -> bool:
        if self.db.query(FoodItem).count():
            return False
        for i, item in enumerate(DEFAULT_ITEMS):
            self.db.add(FoodItem(sort=i, **item))
        self.db.flush()
        self._link_default_meals()
        self.db.commit()
        return True

    def _by_name(self) -> dict:
        return {it.name.casefold(): it for it in self.db.query(FoodItem).all()}

    def _link_default_meals(self) -> None:
        by_name = self._by_name()
        for meal_name, part_names in DEFAULT_MEALS.items():
            meal = by_name.get(meal_name.casefold())
            if meal is None or meal.parts:
                continue
            for pos, (name, amount) in enumerate(part_names):
                if name.casefold() in by_name:
                    meal.parts.append(FoodItemPart(part_id=by_name[name.casefold()].id, position=pos, amount=amount))

    def add_default_parts(self) -> bool:
        """Once, for a database made before meals had parts: add the parts and link the meals."""
        by_name = self._by_name()
        if any(p["name"].casefold() in by_name for p in DEFAULT_PARTS) or self.db.query(FoodItemPart).count():
            return False
        top = self.db.query(func.max(FoodItem.sort)).scalar() or 0
        for i, part in enumerate(DEFAULT_PARTS):
            self.db.add(FoodItem(sort=top + 1 + i, **part))
        self.db.flush()
        self._link_default_meals()
        for meal_name, old in _OLD_MEAL_TEXT.items():
            meal = self._by_name().get(meal_name.casefold())
            if meal is not None and meal.components == old:
                meal.components = None  # the parts describe it now
        self.db.commit()
        return True

    def split_tofu_carrots(self) -> bool:
        """Once: the part 'Chickpea tofu & carrots (oven)' becomes two parts, tofu and carrots, in
        every meal that had it. The old part is removed if never logged, else hidden."""
        by_name = self._by_name()
        old = by_name.get(OLD_TOFU_CARROTS.casefold())
        if old is None or TOFU.casefold() in by_name or CARROTS.casefold() in by_name:
            return False
        new = []
        for name in (TOFU, CARROTS):
            spec = next(p for p in DEFAULT_PARTS if p["name"] == name)
            it = FoodItem(sort=old.sort + len(new), **spec)
            self.db.add(it)
            new.append(it)
        self.db.flush()
        for meal in self.meals_of(old.id):
            parts = []
            for p in meal.parts:
                parts += [(p.part_id, p.amount)] if p.part_id != old.id else [(n.id, p.amount) for n in new]
            meal.parts = [FoodItemPart(part_id=pid, position=i, amount=a) for i, (pid, a) in enumerate(parts)]
        self.db.flush()
        if self.db.query(FoodEntry).filter(FoodEntry.item_id == old.id).count():
            old.active = False
        else:
            self.db.delete(old)
        self.db.commit()
        return True

    def _count_per_piece(self, name: str, old_text: str) -> bool:
        """Once: a part whose portion was 2 pieces is counted per piece. Meals get 2 of it, and
        earlier entries are doubled so they keep meaning the same. Only if the text is unchanged."""
        it = self._by_name().get(name.casefold())
        if it is None or it.unit != "portion" or it.components != old_text:
            return False
        spec = next(p for p in DEFAULT_PARTS if p["name"] == name)
        it.unit, it.components = spec["unit"], spec["components"]
        for meal in self.meals_of(it.id):
            for p in meal.parts:
                if p.part_id == it.id and p.amount == 1.0:
                    p.amount = 2.0
        for e in self.db.query(FoodEntry).filter(FoodEntry.item_id == it.id).all():
            e.amount = e.amount * 2
        self.db.commit()
        return True

    def count_potatoes(self) -> bool:
        """Potatoes per large potato (was: one portion = 2)."""
        return self._count_per_piece(POTATOES, _OLD_POTATO_TEXT)

    def count_carrots(self) -> bool:
        """Carrots per carrot (was: one portion = 2)."""
        return self._count_per_piece(CARROTS, _OLD_CARROT_TEXT)

    def meals_of(self, item_id: int) -> List[FoodItem]:
        """The meals that have this food as a part."""
        return [it for it in self.db.query(FoodItem).all() if any(p.part_id == item_id for p in it.parts)]

    def items(self, include_inactive: bool = False) -> List[tuple[FoodItem, int]]:
        counts = dict(self.db.query(FoodEntry.item_id, func.count(FoodEntry.id))
                      .filter(FoodEntry.item_id.isnot(None)).group_by(FoodEntry.item_id).all())
        q = self.db.query(FoodItem)
        if not include_inactive:
            q = q.filter(FoodItem.active.is_(True))
        return [(it, counts.get(it.id, 0)) for it in q.order_by(FoodItem.sort, FoodItem.name).all()]

    def item(self, item_id: int) -> FoodItem:
        it = self.db.get(FoodItem, item_id)
        if it is None:
            raise FoodError(f"no food with id {item_id}")
        return it

    def _check_name(self, name: str, own_id: Optional[int] = None):
        other = self.db.query(FoodItem).filter(func.lower(FoodItem.name) == name.lower()).first()
        if other is not None and other.id != own_id:
            raise FoodError(f"a food named '{other.name}' already exists")

    def _set_parts(self, it: FoodItem, part_ids: List[int], amounts: Optional[dict] = None) -> None:
        """Parts kept keep their amount unless `amounts` ({part id: amount}) says otherwise."""
        ids = list(dict.fromkeys(part_ids))
        old = {p.part_id: p.amount for p in it.parts}
        amounts = {int(k): float(v) for k, v in (amounts or {}).items()}
        if ids and self.meals_of(it.id):
            raise FoodError(f"'{it.name}' is itself a part of a meal; a part cannot have parts")
        for pid in ids:
            part = self.item(pid)
            if part.id == it.id:
                raise FoodError("a meal cannot be its own part")
            if part.parts:
                raise FoodError(f"'{part.name}' is a meal itself; only simple foods can be parts")
        for pid, a in amounts.items():
            if pid not in ids or not 0 < a <= 50:
                raise FoodError(f"part amount for {pid}: give an amount between 0 and 50 for one of the parts")
        it.parts = [FoodItemPart(part_id=pid, position=i, amount=amounts.get(pid, old.get(pid, 1.0)))
                    for i, pid in enumerate(ids)]

    def add_item(self, data: dict) -> FoodItem:
        part_ids = data.pop("part_ids", None) or []
        part_amounts = data.pop("part_amounts", None)
        self._check_name(data["name"])
        top = self.db.query(func.max(FoodItem.sort)).scalar()
        it = FoodItem(sort=(top or 0) + 1, **data)
        self.db.add(it)
        self.db.flush()
        self._set_parts(it, part_ids, part_amounts)
        self.db.commit()
        return it

    def update_item(self, item_id: int, data: dict) -> FoodItem:
        it = self.item(item_id)
        part_ids = data.pop("part_ids", None)
        part_amounts = data.pop("part_amounts", None)
        if part_amounts is not None and part_ids is None:
            part_ids = [p.part_id for p in it.parts]
        if data.get("name"):
            self._check_name(data["name"], item_id)
        for k, v in data.items():
            setattr(it, k, v)
        if part_ids is not None:
            self._set_parts(it, part_ids, part_amounts)
        self.db.commit()
        self.sync_fluids()
        return it

    # --- entries ------------------------------------------------------------------------------
    def add_entry(self, data: dict) -> FoodEntry:
        if data.get("item_id") is not None:
            self.item(data["item_id"])
        if data.get("day") is None:
            day, now = current_day_and_time()
            data["day"] = day
            data.setdefault("time", None)
            data["time"] = data["time"] or now
        ts = _now()
        e = FoodEntry(created_at=ts, updated_at=ts, **data)
        self.db.add(e)
        self.db.flush()
        self._count_caffeine(e)
        self.db.commit()
        self.sync_fluids()
        return e

    def _caffeine_of(self, e: FoodEntry) -> Optional[float]:
        item = self.db.get(FoodItem, e.item_id) if e.item_id is not None else None
        per = unit_value(item, "caffeine_mg") if item is not None else None
        return round(per * e.amount, 1) if per else None

    def _count_caffeine(self, e: FoodEntry) -> None:
        """Add the entry's caffeine to the counter of its day and remember how much."""
        mg = self._caffeine_of(e)
        e.caffeine_mg = mg if self.caffeine is not None and mg and self.caffeine.add(e.day, mg) else None

    def _uncount_caffeine(self, e: FoodEntry) -> None:
        """Take what the entry added back out of the counter (one value of that size on its day)."""
        if self.caffeine is not None and e.caffeine_mg:
            self.caffeine.remove(e.day, e.caffeine_mg)
        e.caffeine_mg = None

    def entry(self, entry_id: int) -> FoodEntry:
        e = self.db.get(FoodEntry, entry_id)
        if e is None:
            raise FoodError(f"no food entry with id {entry_id}")
        return e

    def update_entry(self, entry_id: int, data: dict) -> FoodEntry:
        e = self.entry(entry_id)
        if data.get("item_id") is not None:
            self.item(data["item_id"])
            data.setdefault("free_text", None)
        elif data.get("free_text"):
            data.setdefault("item_id", None)
        merged_item = data.get("item_id", e.item_id)
        merged_text = (data.get("free_text", e.free_text) or "").strip()
        if (merged_item is None) == (not merged_text):
            raise FoodError("an entry needs either a food of the list or free text")
        recount = any(k in data and data[k] != getattr(e, k) for k in ("item_id", "amount", "day"))
        if recount:
            self._uncount_caffeine(e)  # with the old day and amount
        for k, v in data.items():
            setattr(e, k, v)
        if recount:
            self.db.flush()
            self._count_caffeine(e)
        e.updated_at = _now()
        self.db.commit()
        self.sync_fluids()
        return e

    def delete_entry(self, entry_id: int) -> None:
        e = self.entry(entry_id)
        self._uncount_caffeine(e)
        self.db.delete(e)
        self.db.commit()
        self.sync_fluids()

    def set_default_caffeine(self) -> bool:
        """Once, when the caffeine column is new: the Caffè Latte has 95 mg per drink."""
        it = self._by_name().get(HUEL_LATTE.casefold())
        if it is None or it.caffeine_mg is not None:
            return False
        it.caffeine_mg = HUEL_LATTE_CAFFEINE_MG
        self.db.commit()
        return True

    def plan(self, day: date) -> List[dict]:
        """The usual weekday's foods and how each was logged on `day`:
        {"item", "entry" (the whole food/meal) , "parts": [(part, entry or None)], "status"}.
        status: logged (as a whole, or every part on its own), partly (some parts), open.
        Each entry counts once, so a food planned twice needs two entries."""
        by_name = self._by_name()
        items = [by_name[n.casefold()] for n in WEEKDAY_PLAN if n.casefold() in by_name]
        # in the order of the day: a time before the day start (after midnight) comes last
        entries = sorted(self.search(day, day), key=lambda e: (time_sort_key(e.time), e.id))
        used: set = set()

        def take(item_id: int) -> Optional[FoodEntry]:
            e = next((e for e in entries if e.item_id == item_id and e.id not in used), None)
            if e is not None:
                used.add(e.id)
            return e

        def take_whole(it: FoodItem) -> Optional[FoodEntry]:
            """The meal itself, else a variant of it (PLAN_ALTERNATIVES) logged instead."""
            e = take(it.id)
            for name in PLAN_ALTERNATIVES.get(it.name, []) if e is None else []:
                alt = by_name.get(name.casefold())
                e = take(alt.id) if alt is not None else None
                if e is not None:
                    break
            return e

        whole = {id(it): take_whole(it) for it in items}  # whole meals (or variants) first, then their parts
        # Parts logged alone go to the meals so that as many meals as possible are complete and as
        # few as possible partly (two meals can share parts: tofu and carrots of the potato meal
        # must not make the couscous meal look partly eaten). Ties keep the plan's order.
        open_meals = [it for it in items if whole[id(it)] is None and it.parts]
        best = None
        for order in permutations(open_meals):
            taken: set = set(used)
            assigned = {}
            for it in order:
                got = []
                for p in it.parts:
                    e = next((e for e in entries if e.item_id == p.part_id and e.id not in taken), None)
                    if e is not None:
                        taken.add(e.id)
                    got.append(e)
                assigned[id(it)] = got
            score = (sum(all(g) for g in assigned.values()),
                     -sum(any(g) and not all(g) for g in assigned.values()),
                     sum(e is not None for g in assigned.values() for e in g))
            if best is None or score > best[0]:
                best = (score, assigned)
        part_entries = best[1] if best else {}
        state = []
        for it in items:
            entry = whole[id(it)]
            got = part_entries.get(id(it), [None] * len(it.parts))
            parts = [(p.part, None if entry else e, p.amount) for p, e in zip(it.parts, got)]
            if entry is not None or (parts and all(e for _, e, _ in parts)):
                status = "logged"
            elif any(e for _, e, _ in parts):
                status = "partly"
            else:
                status = "open"
            state.append({"item": it, "entry": entry, "parts": parts, "status": status})
        return state

    def search(self, start: Optional[date] = None, end: Optional[date] = None,
               item_ids: Optional[List[int]] = None, free_text_only: bool = False,
               q: Optional[str] = None, include_meals: bool = False) -> List[FoodEntry]:
        """include_meals: with item_ids, also the entries of meals that have one of them as a part."""
        if item_ids and include_meals:
            item_ids = list(item_ids) + [m.id for i in item_ids for m in self.meals_of(i)]
        query = self.db.query(FoodEntry).outerjoin(FoodItem)
        if start:
            query = query.filter(FoodEntry.day >= start)
        if end:
            query = query.filter(FoodEntry.day <= end)
        if item_ids:
            query = query.filter(FoodEntry.item_id.in_(item_ids))
        if free_text_only:
            query = query.filter(FoodEntry.item_id.is_(None))
        if q:
            like = f"%{q.strip().lower()}%"
            query = query.filter(func.lower(func.coalesce(FoodEntry.free_text, "")).like(like)
                                 | func.lower(func.coalesce(FoodItem.name, "")).like(like)
                                 | func.lower(func.coalesce(FoodEntry.notes, "")).like(like))
        # newest first; within a day a time after midnight is the latest, entries without a time first
        return query.order_by(FoodEntry.day.desc(), time_sort_sql(FoodEntry.time, "99:99").desc(),
                              FoodEntry.id.desc()).all()


def unit_value(item: FoodItem, field: str) -> Optional[float]:
    """kcal/protein per unit: the food's own value, else (a meal) the sum of its parts if all known."""
    own = getattr(item, field)
    if own is not None or not item.parts:
        return own
    values = [getattr(p.part, field) for p in item.parts]
    if any(v is None for v in values):
        return None
    return round(sum(v * p.amount for v, p in zip(values, item.parts)), 1)
