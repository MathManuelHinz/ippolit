"""Schemas for the food log API."""

import re
from datetime import date, datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def _time(value: Optional[str]) -> Optional[str]:
    if value is None or not value.strip():
        return None
    m = TIME.match(value.strip())
    if not m:
        raise ValueError("time must be HH:MM, e.g. 12:30")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


class FoodItemBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    components: Optional[str] = None
    manufacturers: Optional[str] = None
    unit: str = Field("portion", min_length=1, max_length=30)
    kcal: Optional[float] = Field(None, ge=0, description="per unit")
    protein_g: Optional[float] = Field(None, ge=0, description="per unit")
    caffeine_mg: Optional[float] = Field(None, ge=0, le=1000,
                                         description="per unit; logging it adds this to the daily caffeine counter")
    fluid_ml: Optional[float] = Field(None, ge=0, le=5000,
                                      description="a drink's ml per unit; counts for the daily fluid_litres")
    water: Optional[bool] = Field(False, description="plain water: its fluid_ml also counts for water_litres")
    active: bool = True

    @field_validator("name", "unit")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("must not be empty")
        return v


class FoodItemCreate(FoodItemBase):
    part_ids: List[int] = Field(default_factory=list, description="Makes it a meal of these foods")
    part_amounts: Optional[Dict[int, float]] = Field(None, description="{part id: units in one meal}, default 1")


class FoodItemUpdate(BaseModel):
    """Only the fields sent are changed."""

    name: Optional[str] = Field(None, min_length=1, max_length=100)
    components: Optional[str] = None
    manufacturers: Optional[str] = None
    unit: Optional[str] = Field(None, min_length=1, max_length=30)
    kcal: Optional[float] = Field(None, ge=0)
    protein_g: Optional[float] = Field(None, ge=0)
    caffeine_mg: Optional[float] = Field(None, ge=0, le=1000)
    fluid_ml: Optional[float] = Field(None, ge=0, le=5000)
    water: Optional[bool] = None
    active: Optional[bool] = None
    sort: Optional[int] = None
    part_ids: Optional[List[int]] = Field(None, description="Replaces the parts ([] = no longer a meal)")
    part_amounts: Optional[Dict[int, float]] = Field(None, description="{part id: units in one meal}; others kept")


class FoodPartRead(BaseModel):
    id: int
    name: str
    amount: float


class FoodItemRead(FoodItemBase):
    id: int
    sort: int
    entries: int = Field(0, description="How often it was logged")
    parts: List[FoodPartRead] = Field(default_factory=list, description="A meal's parts")
    part_of: List[str] = Field(default_factory=list, description="The meals this food is a part of")
    kcal_per_unit: Optional[float] = Field(None, description="kcal, or for a meal the sum of its parts if all known")
    protein_per_unit: Optional[float] = None


class FoodItemList(BaseModel):
    items: List[FoodItemRead]


class FoodEntryCreate(BaseModel):
    item_id: Optional[int] = Field(None, description="A food of the list ...")
    free_text: Optional[str] = Field(None, max_length=200, description="... or free text")
    day: Optional[date] = Field(None, description="Default: today (before 04:00: yesterday)")
    time: Optional[str] = Field(None, description="HH:MM; default: now if day is not given")
    amount: float = Field(1.0, gt=0, le=50)
    notes: Optional[str] = None

    _t = field_validator("time")(lambda cls, v: _time(v))

    @model_validator(mode="after")
    def _one_food(self):
        text = (self.free_text or "").strip()
        if (self.item_id is None) == (not text):
            raise ValueError("give either item_id or free_text")
        self.free_text = text or None
        return self


class FoodEntryUpdate(BaseModel):
    item_id: Optional[int] = None
    free_text: Optional[str] = Field(None, max_length=200)
    day: Optional[date] = None
    time: Optional[str] = None
    amount: Optional[float] = Field(None, gt=0, le=50)
    notes: Optional[str] = None

    _t = field_validator("time")(lambda cls, v: _time(v))


class FoodEntryRead(BaseModel):
    id: int
    day: date
    time: Optional[str] = None
    item_id: Optional[int] = None
    name: str = Field(..., description="Food name, or the free text")
    free_text: Optional[str] = None
    amount: float
    unit: str
    kcal: Optional[float] = Field(None, description="amount x kcal per unit, if known")
    protein_g: Optional[float] = None
    caffeine_mg: Optional[float] = Field(None, description="mg this entry added to the daily caffeine counter")
    fluid_ml: Optional[float] = Field(None, description="ml this drink counts for the daily fluid_litres")
    water: bool = Field(False, description="plain water: also counts for water_litres")
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class FoodPlanPart(BaseModel):
    item: FoodItemRead
    amount: float = Field(1.0, description="Units of this part in one meal")
    logged: Optional[FoodEntryRead] = Field(None, description="The entry the part was logged as on its own")


class FoodPlanItem(BaseModel):
    item: FoodItemRead
    logged: Optional[FoodEntryRead] = Field(None, description="The entry it was logged as (whole), if any")
    status: str = Field(..., description="logged (whole, or every part alone), partly (some parts), open")
    parts: List[FoodPlanPart] = Field(default_factory=list)


class FoodPlan(BaseModel):
    day: date
    weekday: bool = Field(..., description="Mon-Fri: the usual plan applies")
    plan: List[FoodPlanItem]
    missing: int


class FoodEntryList(BaseModel):
    entries: List[FoodEntryRead]
    total: int
