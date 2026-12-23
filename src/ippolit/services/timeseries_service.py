"""Timeseries service - storing and reading points in 30-minute chunks."""

from __future__ import annotations

import struct
import zlib
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import Timeseries, TimeseriesChunk

CHUNK_SECONDS = 30 * 60
FORMAT_VERSION = 1

# A point is (timestamp as timezone-aware UTC datetime, value)
Point = Tuple[datetime, float]


def to_utc(dt: datetime) -> datetime:
    """Return dt as aware UTC datetime; naive datetimes are taken as UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def chunk_start_for(dt: datetime) -> datetime:
    """Start of the 30-minute chunk containing dt (aware UTC)."""
    dt = to_utc(dt)
    return dt.replace(minute=dt.minute - dt.minute % 30, second=0, microsecond=0)


def encode_points(chunk_start: datetime, points: List[Point]) -> bytes:
    """Encode the sorted points of one chunk.

    Layout before zlib compression (little endian):
      uint8  format version
      uint32 n
      n x uint32  millisecond deltas (first one relative to chunk_start)
      n x float64 values
    """
    offsets = [round((t - chunk_start).total_seconds() * 1000) for t, _ in points]
    deltas = [b - a for a, b in zip([0] + offsets, offsets)]
    n = len(points)
    raw = struct.pack(f"<BI{n}I{n}d", FORMAT_VERSION, n, *deltas, *(v for _, v in points))
    return zlib.compress(raw, 9)


def decode_points(chunk_start: datetime, data: bytes) -> List[Point]:
    """Decode a chunk encoded with encode_points."""
    raw = zlib.decompress(data)
    version, n = struct.unpack_from("<BI", raw)
    if version != FORMAT_VERSION:
        raise ValueError(f"Unknown timeseries chunk format version {version}")
    fields = struct.unpack_from(f"<{n}I{n}d", raw, struct.calcsize("<BI"))
    points = []
    offset = 0
    for delta, value in zip(fields[:n], fields[n:]):
        offset += delta
        points.append((chunk_start + timedelta(milliseconds=offset), value))
    return points


def downsample(points: List[Point], bucket_seconds: int) -> List[Point]:
    """Average points into buckets of bucket_seconds, stamped with the bucket start."""
    buckets: Dict[int, List[float]] = defaultdict(list)
    for t, v in points:
        buckets[int(t.timestamp()) // bucket_seconds].append(v)
    return [
        (datetime.fromtimestamp(key * bucket_seconds, timezone.utc), sum(vals) / len(vals))
        for key, vals in sorted(buckets.items())
    ]


class TimeseriesService:
    """Service for managing timeseries and their chunks."""

    def __init__(self, db_session: Session):
        """Initialize service with database session."""
        self.db = db_session

    def ensure_series(self, definitions: Iterable[Dict[str, str]]) -> List[Timeseries]:
        """Create or update the given series definitions (matched by name)."""
        result = []
        for definition in definitions:
            series = self.get_series_by_name(definition["name"])
            if series is None:
                series = Timeseries(**definition)
                self.db.add(series)
            else:
                for key, value in definition.items():
                    setattr(series, key, value)
            result.append(series)
        self.db.commit()
        return result

    def list_series(self) -> List[Timeseries]:
        """List all timeseries."""
        return self.db.query(Timeseries).order_by(Timeseries.name).all()

    def get_series_by_name(self, name: str) -> Optional[Timeseries]:
        """Get a timeseries by name."""
        return self.db.query(Timeseries).filter(Timeseries.name == name).first()

    def add_points(self, timeseries_id: int, points: Iterable[Point]) -> int:
        """Merge points into their chunks. A point at an existing timestamp replaces it.

        Returns the number of points written.
        """
        by_chunk: Dict[datetime, List[Point]] = defaultdict(list)
        for t, v in points:
            # Chunks store milliseconds; round now so re-adding a point matches the stored one
            t = to_utc(t).replace(microsecond=t.microsecond // 1000 * 1000)
            by_chunk[chunk_start_for(t)].append((t, v))

        written = 0
        for start, new_points in by_chunk.items():
            chunk = self.db.query(TimeseriesChunk).filter(
                TimeseriesChunk.timeseries_id == timeseries_id,
                TimeseriesChunk.chunk_start == start.replace(tzinfo=None)
            ).first()

            merged = {}
            if chunk:
                merged.update(decode_points(start, chunk.data))
            merged.update(new_points)
            ordered = sorted(merged.items())

            data = encode_points(start, ordered)
            if chunk:
                chunk.data = data
                chunk.point_count = len(ordered)
            else:
                self.db.add(TimeseriesChunk(
                    timeseries_id=timeseries_id,
                    chunk_start=start.replace(tzinfo=None),
                    point_count=len(ordered),
                    data=data
                ))
            written += len(new_points)

        self.db.commit()
        return written

    def get_points(self, timeseries_id: int, start: datetime, end: datetime) -> List[Point]:
        """Get all points with start <= timestamp < end, sorted by time."""
        start, end = to_utc(start), to_utc(end)
        chunks = self.db.query(TimeseriesChunk).filter(
            TimeseriesChunk.timeseries_id == timeseries_id,
            TimeseriesChunk.chunk_start >= chunk_start_for(start).replace(tzinfo=None),
            TimeseriesChunk.chunk_start < end.replace(tzinfo=None)
        ).order_by(TimeseriesChunk.chunk_start).all()

        points = []
        for chunk in chunks:
            chunk_start = to_utc(chunk.chunk_start)
            points.extend(p for p in decode_points(chunk_start, chunk.data) if start <= p[0] < end)
        return points

    def get_local_days(self, timeseries_id: int) -> Set[date]:
        """Local calendar days (timezone of the process) that have data."""
        rows = self.db.query(TimeseriesChunk.chunk_start).filter(
            TimeseriesChunk.timeseries_id == timeseries_id
        ).all()
        return {to_utc(start).astimezone().date() for (start,) in rows}

    def daily_average(self, timeseries_id: int, day: date) -> Optional[float]:
        """Average over a local calendar day, None if it has no data.

        Points are averaged per minute first, so 2 s live data and 1 min cloud
        data get the same weight per unit of time.
        """
        start = datetime.combine(day, time()).astimezone()
        end = datetime.combine(day + timedelta(days=1), time()).astimezone()
        minutes = downsample(self.get_points(timeseries_id, start, end), 60)
        if not minutes:
            return None
        return round(sum(v for _, v in minutes) / len(minutes), 2)

    def get_last_timestamp(self, timeseries_id: int) -> Optional[datetime]:
        """Timestamp of the newest stored point, or None if the series is empty."""
        latest = self.db.query(func.max(TimeseriesChunk.chunk_start)).filter(
            TimeseriesChunk.timeseries_id == timeseries_id
        ).scalar()
        if latest is None:
            return None
        chunk = self.db.query(TimeseriesChunk).filter(
            TimeseriesChunk.timeseries_id == timeseries_id,
            TimeseriesChunk.chunk_start == latest
        ).first()
        points = decode_points(to_utc(chunk.chunk_start), chunk.data)
        return points[-1][0] if points else None
