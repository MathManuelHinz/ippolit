"""Food log models - a list of foods (predefined, editable) and what was eaten when.

Like the tasks tables, these live in a separate database (settings.food.url) with their own
declarative base and are created with create_all instead of Alembic. `day` is the local day an
entry counts for (like weighing, something eaten before 04:00 counts for the previous day by
default); `time` is the local clock time (HH:MM) if known. created_at/updated_at are naive UTC.
"""

from __future__ import annotations

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, MetaData, String, Text
from sqlalchemy.orm import DeclarativeBase, relationship

from .base import convention


class FoodBase(DeclarativeBase):
    """Base class for all food models."""

    metadata = MetaData(naming_convention=convention)


class FoodItemPart(FoodBase):
    """A meal made of other foods of the list (its parts), e.g. tofu & carrots + potatoes."""

    __tablename__ = "food_item_parts"

    meal_id = Column(Integer, ForeignKey("food_items.id", ondelete="CASCADE"), primary_key=True)
    part_id = Column(Integer, ForeignKey("food_items.id", ondelete="CASCADE"), primary_key=True)
    position = Column(Integer, nullable=False, default=0)
    amount = Column(Float, nullable=False, default=1.0)  # units of the part in one unit of the meal

    part = relationship("FoodItem", foreign_keys=[part_id], lazy="joined")


class FoodItem(FoodBase):
    """A food or meal of the predefined list. A meal has parts (other foods of the list)."""

    __tablename__ = "food_items"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False)
    components = Column(Text, nullable=True)      # what is in it and how it is cooked
    manufacturers = Column(Text, nullable=True)   # products / brands, for later nutrition lookups
    unit = Column(String(30), nullable=False, default="portion")  # portion, drink, ...
    kcal = Column(Float, nullable=True)           # per unit, if known
    protein_g = Column(Float, nullable=True)      # per unit, if known
    caffeine_mg = Column(Float, nullable=True)    # per unit; logging it adds this to the daily caffeine counter
    fluid_ml = Column(Float, nullable=True)       # drink: ml per unit; logging it counts for the daily fluid_litres
    water = Column(Boolean, nullable=True, default=False)  # plain water: fluid_ml also counts for water_litres
    active = Column(Boolean, nullable=False, default=True)  # shown in the list for logging
    sort = Column(Integer, nullable=False, default=0)

    parts = relationship(FoodItemPart, foreign_keys=[FoodItemPart.meal_id], order_by=FoodItemPart.position,
                         cascade="all, delete-orphan", lazy="selectin")


class FoodEntry(FoodBase):
    """Something eaten: a food of the list, or free text."""

    __tablename__ = "food_entries"

    id = Column(Integer, primary_key=True, index=True)
    day = Column(Date, nullable=False, index=True)
    time = Column(String(5), nullable=True)       # HH:MM local
    item_id = Column(Integer, ForeignKey("food_items.id"), nullable=True, index=True)
    free_text = Column(String(200), nullable=True)
    amount = Column(Float, nullable=False, default=1.0)  # in units of the item (free text: portions)
    notes = Column(Text, nullable=True)
    caffeine_mg = Column(Float, nullable=True)    # what this entry added to the caffeine counter (main database)
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)

    item = relationship(FoodItem, lazy="joined")
