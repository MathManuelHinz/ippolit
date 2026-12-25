"""The modelled caffeine level in the blood, from the logged doses."""

from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ...database import get_db, get_food_db
from ...day import current_day, day_of
from ...services.caffeine_service import HALF_LIFE_H, KA_PER_H, CaffeineService

router = APIRouter(prefix="/caffeine", tags=["caffeine"])


@router.get("/curve")
def curve(start: Optional[date] = None, end: Optional[date] = None,
          step_min: int = Query(10, ge=1, le=240),
          half_life_h: float = Query(HALF_LIFE_H, gt=0.5, le=24),
          ka_per_h: float = Query(KA_PER_H, gt=0.1, le=20),
          db: Session = Depends(get_db), food_db: Session = Depends(get_food_db)):
    """The level in mg/l over the given days (default: today), plus the doses behind it."""
    end = end or current_day()
    start = start or end
    if start > end:
        raise HTTPException(status_code=400, detail="start is after end")
    if (end - start).days > 92:
        raise HTTPException(status_code=400, detail="at most 92 days at a time")
    return CaffeineService(db, food_db).curve(start, end, step_min, half_life_h, ka_per_h)


@router.get("/level")
def level(at: Optional[datetime] = None, half_life_h: float = Query(HALF_LIFE_H, gt=0.5, le=24),
          db: Session = Depends(get_db), food_db: Session = Depends(get_food_db)):
    """The level in mg/l at one moment (default: now), e.g. what is left at bedtime."""
    when = at or datetime.now()
    service = CaffeineService(db, food_db)
    mg_l = service.level_at(when, half_life_h)
    weight = service.weight_kg(day_of(when))
    from ...services.caffeine_service import VD_L_PER_KG
    return {"at": when.isoformat(timespec="minutes"), "mg_per_l": mg_l,
            "mg_in_body": round(mg_l * VD_L_PER_KG * weight, 1), "half_life_h": half_life_h}
