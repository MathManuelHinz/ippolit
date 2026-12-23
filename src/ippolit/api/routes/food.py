"""Food log API: the list of foods and what was eaten."""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from ...database import get_db, get_food_db
from ...models import FoodEntry, FoodItem
from ...schemas.food import (
    FoodEntryCreate, FoodEntryList, FoodPartRead, FoodPlan, FoodPlanItem, FoodPlanPart, FoodEntryRead, FoodEntryUpdate,
    FoodItemCreate, FoodItemList, FoodItemRead, FoodItemUpdate,
)
from ...models import DataKind
from ...services.entry_service import ArrayEntryService, EntryService, ScalarEntryService
from ...services.food_service import FoodError, FoodService, current_day_and_time, unit_value

router = APIRouter(prefix="/food", tags=["food"])

CAFFEINE = "caffeine"  # the daily caffeine counter (array of mg values) in the main database


class MainCaffeine:
    """FoodService's link to the caffeine counter: append / take out one value on a day."""

    def __init__(self, db: Session):
        self.db = db
        self.arrays = ArrayEntryService(db)
        dt = EntryService(db).get_data_type_by_name(CAFFEINE)
        self.type_id = dt.id if dt is not None and dt.data_kind == DataKind.ARRAY else None

    def _values(self, day: date) -> list:
        e = self.arrays.get_entry(self.type_id, day)
        return self.arrays.get_values_list(e) if e else []

    def add(self, day: date, mg: float) -> bool:
        """False if there is no caffeine variable (then the food is logged without it)."""
        if self.type_id is None:
            return False
        self.arrays.create_or_update_entry(self.type_id, day, self._values(day) + [mg])
        return True

    def remove(self, day: date, mg: float) -> bool:
        """The last value of this size; False if there is none (e.g. removed by hand already)."""
        if self.type_id is None:
            return False
        values = self._values(day)
        for i in range(len(values) - 1, -1, -1):
            if abs(values[i] - mg) < 1e-6:
                self.arrays.create_or_update_entry(self.type_id, day, values[:i] + values[i + 1:])
                return True
        return False


# Daily litres from the logged drinks (scalars in the main database, so the Charts tab has them)
FLUID_TYPES = {
    "water_litres": "Water drunk (logged refills of the flask and other plain water)",
    "fluid_litres": "All logged drinks: water plus every other food with a volume (e.g. Mio Mio Mate)",
}


class MainFluids:
    """FoodService's link to the daily litres: the stored values become exactly `totals`."""

    def __init__(self, db: Session):
        self.db = db

    def write(self, totals: dict) -> int:
        types, scalars, changed = EntryService(self.db), ScalarEntryService(self.db), 0
        for name, description in FLUID_TYPES.items():
            dt = types.get_data_type_by_name(name)
            wanted = {day: t[name] for day, t in totals.items() if t[name] is not None}
            if dt is None:  # also without values, so the Charts tab lists them
                dt = types.create_data_type(name=name, data_kind=DataKind.SCALAR, description=description, unit="l")
            stored = {e.date: e.value for e in scalars.get_entries_range(dt.id, date.min, date.max)}
            for day in stored.keys() - wanted.keys():  # the drink entries of that day are gone
                scalars.delete_entry(dt.id, day)
                changed += 1
            for day, value in wanted.items():
                if stored.get(day) != value:
                    scalars.create_or_update_entry(dt.id, day, value)
                    changed += 1
        return changed


def _service(db: Session, main_db: Session) -> FoodService:
    return FoodService(db, caffeine=MainCaffeine(main_db), fluids=MainFluids(main_db))


def _err(e: FoodError) -> HTTPException:
    msg = str(e)
    return HTTPException(status_code=404 if msg.startswith("no ") else (409 if "already exists" in msg else 400),
                         detail=msg)


def _item(it: FoodItem, entries: int = 0, part_of: Optional[List[str]] = None) -> FoodItemRead:
    return FoodItemRead(id=it.id, name=it.name, components=it.components, manufacturers=it.manufacturers,
                        unit=it.unit, kcal=it.kcal, protein_g=it.protein_g, caffeine_mg=it.caffeine_mg,
                        fluid_ml=it.fluid_ml, water=bool(it.water),
                        active=it.active, sort=it.sort,
                        entries=entries, part_of=part_of or [],
                        parts=[FoodPartRead(id=p.part.id, name=p.part.name, amount=p.amount) for p in it.parts],
                        kcal_per_unit=unit_value(it, "kcal"), protein_per_unit=unit_value(it, "protein_g"))


def _part_of(items) -> dict:
    out: dict = {}
    for it in items:
        for p in it.parts:
            out.setdefault(p.part_id, []).append(it.name)
    return out


def _entry(e: FoodEntry) -> FoodEntryRead:
    it = e.item
    per = lambda v: round(v * e.amount, 1) if v is not None else None  # noqa: E731
    return FoodEntryRead(id=e.id, day=e.day, time=e.time, item_id=e.item_id,
                         name=it.name if it is not None else e.free_text, free_text=e.free_text,
                         amount=e.amount, unit=it.unit if it is not None else "portion",
                         kcal=per(unit_value(it, "kcal")) if it else None,
                         protein_g=per(unit_value(it, "protein_g")) if it else None,
                         fluid_ml=per(unit_value(it, "fluid_ml")) if it else None,
                         water=bool(it.water) if it else False,
                         caffeine_mg=e.caffeine_mg, notes=e.notes, created_at=e.created_at, updated_at=e.updated_at)


@router.get("/items", response_model=FoodItemList)
def list_items(include_inactive: bool = False, db: Session = Depends(get_food_db)):
    found = FoodService(db).items(include_inactive)
    part_of = _part_of(it for it, _ in FoodService(db).items(True))
    return FoodItemList(items=[_item(it, n, part_of.get(it.id)) for it, n in found])


@router.post("/items", response_model=FoodItemRead, status_code=201)
def add_item(body: FoodItemCreate, db: Session = Depends(get_food_db)):
    try:
        return _item(FoodService(db).add_item(body.model_dump()))
    except FoodError as e:
        raise _err(e)


@router.patch("/items/{item_id}", response_model=FoodItemRead)
def update_item(item_id: int, body: FoodItemUpdate, db: Session = Depends(get_food_db),
                main_db: Session = Depends(get_db)):
    try:
        return _item(_service(db, main_db).update_item(item_id, body.model_dump(exclude_unset=True)))
    except FoodError as e:
        raise _err(e)


@router.get("/plan", response_model=FoodPlan)
def get_plan(day: Optional[date] = None, db: Session = Depends(get_food_db)):
    """The usual weekday (Mon-Fri) and what of it is logged on `day` (default: today, from 04:00)."""
    day = day or current_day_and_time()[0]
    state = FoodService(db).plan(day)
    return FoodPlan(day=day, weekday=day.weekday() < 5, missing=sum(1 for s in state if s["status"] != "logged"),
                    plan=[FoodPlanItem(item=_item(s["item"]), logged=_entry(s["entry"]) if s["entry"] else None,
                                       status=s["status"],
                                       parts=[FoodPlanPart(item=_item(p), logged=_entry(e) if e else None, amount=a)
                                              for p, e, a in s["parts"]])
                          for s in state])


@router.get("/entries", response_model=FoodEntryList)
def list_entries(start: Optional[date] = None, end: Optional[date] = None,
                 item_id: Optional[List[int]] = Query(None), free_text_only: bool = False,
                 q: Optional[str] = None, include_meals: bool = False, limit: int = Query(500, ge=1, le=5000),
                 db: Session = Depends(get_food_db)):
    """include_meals: with item_id, also entries of meals that have one of these foods as a part."""
    found = FoodService(db).search(start, end, item_id, free_text_only, q, include_meals)
    return FoodEntryList(entries=[_entry(e) for e in found[:limit]], total=len(found))


@router.post("/entries", response_model=FoodEntryRead, status_code=201)
def add_entry(body: FoodEntryCreate, db: Session = Depends(get_food_db),
              main_db: Session = Depends(get_db)):
    try:
        return _entry(_service(db, main_db).add_entry(body.model_dump()))
    except FoodError as e:
        raise _err(e)


@router.get("/entries/{entry_id}", response_model=FoodEntryRead)
def get_entry(entry_id: int, db: Session = Depends(get_food_db)):
    try:
        return _entry(FoodService(db).entry(entry_id))
    except FoodError as e:
        raise _err(e)


@router.patch("/entries/{entry_id}", response_model=FoodEntryRead)
def update_entry(entry_id: int, body: FoodEntryUpdate, db: Session = Depends(get_food_db),
                 main_db: Session = Depends(get_db)):
    try:
        return _entry(_service(db, main_db).update_entry(entry_id, body.model_dump(exclude_unset=True)))
    except FoodError as e:
        raise _err(e)


@router.delete("/entries/{entry_id}", status_code=204)
def delete_entry(entry_id: int, db: Session = Depends(get_food_db),
                 main_db: Session = Depends(get_db)):
    try:
        _service(db, main_db).delete_entry(entry_id)
    except FoodError as e:
        raise _err(e)
    return Response(status_code=204)
