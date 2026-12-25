"""Tests of the TRMNL screen data: the weight plot shows finished days only, the totals are the ongoing
day's, and the day ends at 04:00.

Both databases are in memory. Run: .venv/bin/python -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

if "ippolit" not in sys.modules:  # settings are read on import; another test module may have done it
    TMP = tempfile.mkdtemp(prefix="ippolit-test-")
    for name in ("DB", "TS", "KOVAAKS", "PLEOS", "MIELE", "BAMBU", "MOVA", "NOTES", "TASKS", "FOOD", "SYMPTOMS", "ZIGBEE"):
        os.environ[f"IPPOLIT_{name}_URL"] = f"sqlite:///{TMP}/{name.lower()}.db"
    os.chdir(TMP)  # no .env of the real installation

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from ippolit.config import settings  # noqa: E402
from ippolit.models import Base, DataKind, DataType, ScalarEntry, TimeseriesBase  # noqa: E402
from ippolit.services import ArrayEntryService, ScalarEntryService  # noqa: E402
from ippolit.trmnl.screen import gather, render  # noqa: E402

TZ = timezone(timedelta(hours=1))


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=TZ)


class WeightDaysTest(unittest.TestCase):
    def setUp(self):
        main, timeseries = create_engine("sqlite://"), create_engine("sqlite://")
        Base.metadata.create_all(main)
        TimeseriesBase.metadata.create_all(timeseries)
        self.db = sessionmaker(bind=main)()
        self.ts_db = sessionmaker(bind=timeseries)()
        weight = DataType(name="weight", data_kind=DataKind.SCALAR)
        self.db.add(weight)
        self.db.flush()
        # One entry per day from 15 to 26 Dec, the value is the day of the month
        for day in range(15, 27):
            self.db.add(ScalarEntry(data_type_id=weight.id, date=date(2026, 12, day), value=float(day)))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.ts_db.close()

    def days(self, now):
        return [day for day, _ in gather(self.db, self.ts_db, now=now).weights]

    def test_daytime_ends_with_yesterday(self):
        days = self.days(at(26, 10))
        self.assertEqual(len(days), settings.trmnl.weight_days)
        self.assertEqual(days[-1], date(2026, 12, 25))
        self.assertEqual(days[0], date(2026, 12, 25) - timedelta(days=settings.trmnl.weight_days - 1))
        self.assertEqual(days, sorted(days))

    def test_before_four_the_previous_day_is_still_ongoing(self):
        self.assertEqual(self.days(at(26, 2))[-1], date(2026, 12, 24))
        self.assertEqual(self.days(at(26, 3, 59))[-1], date(2026, 12, 24))
        self.assertEqual(self.days(at(26, 4))[-1], date(2026, 12, 25))

    def test_values_belong_to_their_days(self):
        weights = gather(self.db, self.ts_db, now=at(26, 10)).weights
        self.assertEqual(weights[-1], (date(2026, 12, 25), 25.0))
        self.assertTrue(all(value == float(day.day) for day, value in weights))

    def test_missing_day_is_none_and_render_works(self):
        self.db.query(ScalarEntry).filter(ScalarEntry.date == date(2026, 12, 23)).delete()
        self.db.commit()
        data = gather(self.db, self.ts_db, now=at(26, 10))
        self.assertIn((date(2026, 12, 23), None), data.weights)
        self.assertTrue(render(data).startswith(b"\x89PNG"))


class TotalsTest(unittest.TestCase):
    """Hand washes (scalar) and caffeine (array) are the totals of the day that is still going on."""

    def setUp(self):
        main, timeseries = create_engine("sqlite://"), create_engine("sqlite://")
        Base.metadata.create_all(main)
        TimeseriesBase.metadata.create_all(timeseries)
        self.db = sessionmaker(bind=main)()
        self.ts_db = sessionmaker(bind=timeseries)()
        hw = DataType(name="hw", data_kind=DataKind.SCALAR)
        caffeine = DataType(name="caffeine", data_kind=DataKind.ARRAY)
        self.db.add_all([hw, caffeine])
        self.db.commit()
        scalars, arrays = ScalarEntryService(self.db), ArrayEntryService(self.db)
        scalars.create_or_update_entry(data_type_id=hw.id, date=date(2026, 12, 25), value=7.0)
        scalars.create_or_update_entry(data_type_id=hw.id, date=date(2026, 12, 26), value=2.0)
        arrays.create_or_update_entry(data_type_id=caffeine.id, date=date(2026, 12, 25), values=[95.0, 80.0])
        arrays.create_or_update_entry(data_type_id=caffeine.id, date=date(2026, 12, 26), values=[40.0])

    def tearDown(self):
        self.db.close()
        self.ts_db.close()

    def totals(self, now):
        return dict(gather(self.db, self.ts_db, now=now).counters)

    def test_daytime_shows_the_calendar_day(self):
        self.assertEqual(self.totals(at(26, 10)), {"Hand washes": 2.0, "Caffeine": 40.0})

    def test_after_midnight_still_the_day_before(self):
        self.assertEqual(self.totals(at(26, 1, 30)), {"Hand washes": 7.0, "Caffeine": 175.0})
        self.assertEqual(self.totals(at(26, 3, 59)), {"Hand washes": 7.0, "Caffeine": 175.0})

    def test_four_oclock_starts_the_new_day(self):
        self.assertEqual(self.totals(at(26, 4)), {"Hand washes": 2.0, "Caffeine": 40.0})

    def test_no_entry_is_zero(self):
        self.assertEqual(self.totals(at(27, 10)), {"Hand washes": 0.0, "Caffeine": 0.0})


if __name__ == "__main__":
    unittest.main()
