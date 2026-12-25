"""The TRMNL X screen: current air values and the weight of the last days, drawn as a PNG."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy.orm import Session

from ..config import settings
from ..day import current_day
from ..models import DataKind
from ..services import ArrayEntryService, EntryService, ScalarEntryService, TimeseriesService

# The layout is designed for the TRMNL X panel and scaled to other sizes
WIDTH, HEIGHT = 1872, 1404
MARGIN = 80
# Drawn this much larger and scaled down, so lines get smooth edges on the 16 grays
SUPERSAMPLE = 2

BLACK, DARK, MID, LIGHT, WHITE = 0, 68, 119, 204, 255

# (timeseries name, label, unit, decimals)
AIR_SERIES = [
    ("temperature_outside", "Temperature outside", "°C", 1),
    ("temperature_inside", "Temperature inside", "°C", 1),
    ("co2_inside", "CO₂ inside", "ppm", 0),
]
# How far back to look for the newest air value
AIR_LOOKBACK = timedelta(hours=6)

# Totals of the ongoing day (until 04:00) shown next to the weight plot: (data type name, label); arrays are summed
COUNTERS = [
    ("hw", "Hand washes"),
    ("caffeine", "Caffeine"),
]

# Adwaita Sans (Inter based) is a variable font with all weights; DejaVu as fallback
VARIABLE_FONT = Path("/usr/share/fonts/Adwaita/AdwaitaSans-Regular.ttf")
FALLBACK_FONTS = {
    "Regular": Path("/usr/share/fonts/TTF/DejaVuSans.ttf"),
    "SemiBold": Path("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"),
    "Bold": Path("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"),
}


@dataclass
class AirValue:
    """Newest value of one air series."""

    label: str
    unit: str
    decimals: int
    value: Optional[float] = None
    time: Optional[datetime] = None


@dataclass
class ScreenData:
    """Everything shown on the screen."""

    now: datetime  # local, timezone-aware
    notice: Optional[str] = None  # e.g. a problem of the Google Health sync, shown in the header
    air: List[AirValue] = field(default_factory=list)
    weights: List[Tuple[date, Optional[float]]] = field(default_factory=list)  # one per day, oldest first
    counters: List[Tuple[str, float]] = field(default_factory=list)  # (label, today's total)


def gather(main_db: Session, timeseries_db: Session, now: Optional[datetime] = None,
           notice: Optional[str] = None) -> ScreenData:
    """Read the values for the screen from both databases."""
    now = now or datetime.now().astimezone()
    data = ScreenData(now=now, notice=notice)

    timeseries = TimeseriesService(timeseries_db)
    for name, label, unit, decimals in AIR_SERIES:
        item = AirValue(label, unit, decimals)
        series = timeseries.get_series_by_name(name)
        if series:
            points = timeseries.get_points(series.id, now - AIR_LOOKBACK, now + timedelta(minutes=1))
            if points:
                item.time, item.value = points[-1]
        data.air.append(item)

    # The ongoing day lasts until 04:00 (ippolit.day): its totals still count, e.g. a coffee after midnight
    today = current_day(now)
    # Weight is logged before sleeping, so the ongoing day has none yet: show finished days only
    last_day = today - timedelta(days=1)
    days = [last_day - timedelta(days=i) for i in range(settings.trmnl.weight_days - 1, -1, -1)]
    values = {}
    weight = EntryService(main_db).get_data_type_by_name("weight")
    if weight:
        for entry in ScalarEntryService(main_db).get_entries_range(weight.id, days[0], last_day):
            if entry.value is not None:
                values[entry.date] = entry.value
    data.weights = [(day, values.get(day)) for day in days]

    entries = EntryService(main_db)
    for name, label in COUNTERS:
        total = 0.0
        data_type = entries.get_data_type_by_name(name)
        if data_type and data_type.data_kind == DataKind.ARRAY:
            array_service = ArrayEntryService(main_db)
            entry = array_service.get_entry(data_type.id, today)
            if entry:
                total = sum(array_service.get_values_list(entry))
        elif data_type:
            entry = ScalarEntryService(main_db).get_entry(data_type.id, today)
            if entry and entry.value is not None:
                total = entry.value
        data.counters.append((label, total))
    return data


@lru_cache(maxsize=64)
def _font(size: int, weight: str) -> ImageFont.FreeTypeFont:
    if VARIABLE_FONT.exists():
        font = ImageFont.truetype(str(VARIABLE_FONT), size)
        font.set_variation_by_name(weight)
        return font
    return ImageFont.truetype(str(FALLBACK_FONTS[weight]), size)


class _Canvas:
    """ImageDraw in layout coordinates (WIDTH x HEIGHT), scaled to the image."""

    def __init__(self, image: Image.Image, scale: float):
        self.draw = ImageDraw.Draw(image)
        self.scale = scale

    def _xy(self, x: float, y: float) -> Tuple[float, float]:
        return x * self.scale, y * self.scale

    def font(self, size: float, weight: str) -> ImageFont.FreeTypeFont:
        return _font(round(size * self.scale), weight)

    def text_width(self, text: str, size: float, weight: str = "Regular") -> float:
        return self.draw.textlength(text, font=self.font(size, weight)) / self.scale

    def text(self, x, y, text, size, weight="Regular", fill=BLACK, anchor="ls"):
        self.draw.text(self._xy(x, y), text, font=self.font(size, weight), fill=fill, anchor=anchor)

    def line(self, points, width, fill=BLACK):
        self.draw.line([self._xy(x, y) for x, y in points], fill=fill,
                       width=round(width * self.scale), joint="curve")

    def dot(self, x, y, radius, fill=BLACK):
        x, y = self._xy(x, y)
        r = radius * self.scale
        self.draw.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def _draw_header(canvas: _Canvas, data: ScreenData):
    canvas.text(MARGIN, 120, data.now.strftime("%A, %-d %B"), 60, "SemiBold")
    updated = data.now.strftime("updated %H:%M")
    canvas.text(WIDTH - MARGIN, 120, updated, 44, fill=MID, anchor="rs")
    if data.notice:
        canvas.text(WIDTH - MARGIN - canvas.text_width(updated, 44) - 40, 120, data.notice, 44, "Bold", anchor="rs")
    canvas.line([(MARGIN, 165), (WIDTH - MARGIN, 165)], 4)


def _draw_air(canvas: _Canvas, data: ScreenData):
    column = (WIDTH - 2 * MARGIN) / len(data.air)
    stale_after = timedelta(minutes=settings.trmnl.stale_minutes)

    def left_of(i: int) -> float:
        return MARGIN + i * column + (0 if i == 0 else 48)

    def text_of(item: AirValue) -> str:
        return f"{item.value:.{item.decimals}f}".replace("-", "−")

    # Largest common size at which every number fits its column with its unit
    size = 220
    for i, item in enumerate(data.air):
        available = MARGIN + (i + 1) * column - left_of(i) - 32
        while item.value is not None and size > 80 and (
                canvas.text_width(text_of(item), size, "Bold") + 16
                + canvas.text_width(item.unit, size * 0.36, "SemiBold")) > available:
            size -= 5

    for i, item in enumerate(data.air):
        left = left_of(i)
        if i > 0:
            canvas.line([(MARGIN + i * column, 220), (MARGIN + i * column, 590)], 3, fill=LIGHT)

        canvas.text(left, 260, item.label, 46, "SemiBold", fill=DARK)

        if item.value is None:
            canvas.text(left, 480, "–", size, "Bold", fill=MID)
            canvas.text(left, 570, "no data", 40, fill=MID)
            continue

        stale = data.now - item.time > stale_after
        value = text_of(item)
        canvas.text(left, 480, value, size, "Bold", fill=MID if stale else BLACK)
        canvas.text(left + canvas.text_width(value, size, "Bold") + 16, 480, item.unit,
                    size * 0.36, "SemiBold", fill=MID if stale else DARK)
        if stale:
            canvas.text(left, 570, item.time.astimezone().strftime("at %H:%M"), 40, fill=MID)


def _nice_step(span: float) -> float:
    for step in (0.1, 0.2, 0.5, 1, 2, 5, 10):
        if span / step <= 5:
            return step
    return 20


def _draw_weight(canvas: _Canvas, data: ScreenData, right: float):
    """The weight plot, from the left margin to right."""
    canvas.line([(MARGIN, 640), (WIDTH - MARGIN, 640)], 3, fill=LIGHT)
    canvas.text(MARGIN, 730, f"Weight, last {len(data.weights)} days", 52, "SemiBold")

    known = [(i, v) for i, (_, v) in enumerate(data.weights) if v is not None]
    if not known:
        canvas.text((MARGIN + right) / 2, 1030, "No weight entries", 48, fill=MID, anchor="mm")
        return
    canvas.text(right, 730, f"{known[-1][1]:.1f} kg", 52, "Bold", anchor="rs")

    left, top, bottom = MARGIN + 120, 830, HEIGHT - 170
    low, high = min(v for _, v in known), max(v for _, v in known)
    span = max(high - low, 1.0)
    low, high = low - span * 0.25, high + span * 0.25
    step = _nice_step(high - low)
    decimals = 0 if step >= 1 else 1

    def y_of(value: float) -> float:
        return bottom - (value - low) / (high - low) * (bottom - top)

    def x_of(index: int) -> float:
        return left + (index + 0.5) * (right - left) / len(data.weights)

    tick = np.ceil(low / step) * step
    while tick <= high:
        canvas.line([(left, y_of(tick)), (right, y_of(tick))], 2, fill=LIGHT)
        canvas.text(left - 28, y_of(tick), f"{tick:.{decimals}f}", 38, fill=MID, anchor="rm")
        tick += step

    for i, (day, _) in enumerate(data.weights):
        newest = i == len(data.weights) - 1
        canvas.text(x_of(i), HEIGHT - 80, day.strftime("%a %-d"), 38,
                    "Bold" if newest else "Regular", fill=BLACK if newest else DARK, anchor="ms")

    # The line is broken where a day has no entry
    for (i, a), (j, b) in zip(known, known[1:]):
        if j == i + 1:
            canvas.line([(x_of(i), y_of(a)), (x_of(j), y_of(b))], 7)
    for k, (i, value) in enumerate(known):
        canvas.dot(x_of(i), y_of(value), 14)
        # Below the dot if all lines from it go up, so the label does not sit on a line
        neighbours = [v for j, v in known[max(k - 1, 0):k + 2] if abs(j - i) == 1]
        below = bool(neighbours) and all(v > value for v in neighbours)
        canvas.text(x_of(i), y_of(value) + (34 if below else -34), f"{value:.1f}", 40, "SemiBold",
                    anchor="mt" if below else "ms")


def _draw_counters(canvas: _Canvas, data: ScreenData, left: float):
    """Today's totals stacked in the column from left to the right margin."""
    canvas.line([(left, 690), (left, HEIGHT - 60)], 3, fill=LIGHT)
    left += 48
    for k, (label, total) in enumerate(data.counters):
        top = 730 + k * 330
        canvas.text(left, top, label, 46, "SemiBold", fill=DARK)
        text, size = f"{total:.0f}", 200
        while size > 80 and canvas.text_width(text, size, "Bold") > WIDTH - MARGIN - left:
            size -= 5
        canvas.text(left, top + 230, text, size, "Bold")


def encode_png_gray4(image: Image.Image) -> bytes:
    """Encode an 8-bit grayscale image as a 4-bit grayscale PNG (16 grays, as the panel shows)."""
    levels = (np.asarray(image, dtype=np.uint16) * 15 + 127) // 255
    if levels.shape[1] % 2:
        levels = np.pad(levels, ((0, 0), (0, 1)), constant_values=15)
    packed = (levels[:, 0::2] << 4 | levels[:, 1::2]).astype(np.uint8)
    # Every row starts with filter type 0 (none)
    rows = np.hstack([np.zeros((packed.shape[0], 1), dtype=np.uint8), packed])

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload))

    width, height = image.size
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 4, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows.tobytes(), 9))
            + chunk(b"IEND", b""))


def render(data: ScreenData, width: int = WIDTH, height: int = HEIGHT) -> bytes:
    """Draw the screen and return it as PNG."""
    scale = min(width / WIDTH, height / HEIGHT)
    image = Image.new("L", (width * SUPERSAMPLE, height * SUPERSAMPLE), WHITE)
    canvas = _Canvas(image, scale * SUPERSAMPLE)
    _draw_header(canvas, data)
    _draw_air(canvas, data)
    # The plot spans the two temperature columns, the counters sit under CO2
    split = MARGIN + 2 * (WIDTH - 2 * MARGIN) / len(AIR_SERIES)
    _draw_weight(canvas, data, split - 48)
    _draw_counters(canvas, data, split)
    return encode_png_gray4(image.resize((width, height), Image.LANCZOS))
