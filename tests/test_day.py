"""Tests of the shared day rule (ippolit.day): a day starts at 04:00, before that it is still the day before.

Run: .venv/bin/python -m unittest discover -s tests -v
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
    os.environ["IPPOLIT_PLEOS_CREDENTIALS_FILE"] = f"{TMP}/no_pleos_cred.json"
    os.environ["IPPOLIT_MIELE_CREDENTIALS_FILE"] = f"{TMP}/no_miele_cred.json"
    os.environ["IPPOLIT_MIELE_TOKEN_FILE"] = f"{TMP}/no_miele_token.json"
    os.environ["IPPOLIT_MIELE_LOCAL_KEYS_FILE"] = f"{TMP}/no_miele_local.json"  # never the real appliances
    os.environ["IPPOLIT_BAMBU_CONFIG_FILE"] = f"{TMP}/no_bambu.json"  # never the real printer
    os.environ["IPPOLIT_MOVA_CONFIG_FILE"] = f"{TMP}/no_mova.json"  # never the real robot
    os.environ["IPPOLIT_BAMBU_CA_FILE"] = f"{TMP}/no_bambu_ca.pem"
    os.environ["IPPOLIT_ZIGBEE_ENABLED"] = "false"  # never the real broker
    os.environ["IPPOLIT_CALENDAR_CONFIG_FILE"] = f"{TMP}/no_gcal.json"  # never the real calendar
    os.chdir(TMP)  # no .env of the real installation

from ippolit import day  # noqa: E402
from ippolit.collectors import bambu, google_health, miele, mova, pleos  # noqa: E402
from ippolit.services import caffeine_service, food_service, kovaaks_service, task_service  # noqa: E402

CHRISTMAS, BOXING_DAY = date(2026, 12, 25), date(2026, 12, 26)


class DayRuleTest(unittest.TestCase):
    def test_default_is_four(self):
        self.assertEqual(day.DAY_START_HOUR, 4)
        self.assertEqual(day.DAY_START, timedelta(hours=4))

    def test_before_four_is_the_previous_day(self):
        self.assertEqual(day.current_day(datetime(2026, 12, 26, 3, 59)), CHRISTMAS)
        self.assertEqual(day.current_day(datetime(2026, 12, 26, 0, 0)), CHRISTMAS)

    def test_four_starts_the_day(self):
        self.assertEqual(day.current_day(datetime(2026, 12, 26, 4, 0)), BOXING_DAY)
        self.assertEqual(day.current_day(datetime(2026, 12, 26, 23, 59)), BOXING_DAY)

    def test_day_of_aware_time_uses_its_own_zone(self):
        berlin = timezone(timedelta(hours=1))
        self.assertEqual(day.day_of(datetime(2026, 12, 26, 3, 59, tzinfo=berlin)), CHRISTMAS)
        self.assertEqual(day.day_of(datetime(2026, 12, 26, 4, 0, tzinfo=berlin)), BOXING_DAY)

    def test_current_day_without_argument_is_now(self):
        before = day.day_of(datetime.now())
        self.assertIn(day.current_day(), (before, before + timedelta(days=1)))

    def test_day_start(self):
        self.assertEqual(day.day_start(BOXING_DAY), datetime(2026, 12, 26, 4, 0))
        self.assertEqual(day.day_of(day.day_start(BOXING_DAY)), BOXING_DAY)
        self.assertEqual(day.day_of(day.day_start(BOXING_DAY) - timedelta(minutes=1)), CHRISTMAS)

    def test_utc_round_trip(self):
        start = day.day_start_utc(BOXING_DAY)  # naive UTC
        self.assertEqual(day.day_of_utc(start), BOXING_DAY)
        self.assertEqual(day.day_of_utc(start - timedelta(seconds=1)), CHRISTMAS)


class TimeSortKeyTest(unittest.TestCase):
    """Within a day, a clock time before the day start (after midnight) is the latest of the day."""

    def test_after_midnight_is_shifted_to_the_end(self):
        self.assertEqual(day.time_sort_key("00:30"), "24:30")
        self.assertEqual(day.time_sort_key("03:59"), "27:59")
        self.assertEqual(day.time_sort_key("04:00"), "04:00")
        self.assertEqual(day.time_sort_key("23:59"), "23:59")
        times = ["00:30", "21:00", "04:00", "03:59", "12:15"]
        self.assertEqual(sorted(times, key=day.time_sort_key), ["04:00", "12:15", "21:00", "00:30", "03:59"])

    def test_missing_time(self):
        self.assertEqual(day.time_sort_key(None), "")
        self.assertEqual(day.time_sort_key("", "99:99"), "99:99")

    def test_sql_matches_python(self):
        from sqlalchemy import create_engine, literal, null, select
        engine = create_engine("sqlite://")
        with engine.connect() as conn:
            for t in ("00:00", "00:30", "03:59", "04:00", "12:15", "23:59", "", None):
                value = null() if t is None else literal(t)
                got = conn.execute(select(day.time_sort_sql(value, "99:99"))).scalar()
                self.assertEqual(got, day.time_sort_key(t, "99:99"), t)
        engine.dispose()


class EveryoneUsesTheRuleTest(unittest.TestCase):
    """The modules that had their own copy of the 04:00 rule now follow the shared one."""

    def test_tasks(self):
        self.assertEqual(task_service.routine_today(datetime(2026, 12, 26, 3, 59)), CHRISTMAS)
        self.assertEqual(task_service.ROUTINE_DAY_START_HOUR, day.DAY_START_HOUR)

    def test_food_caffeine_kovaaks(self):
        self.assertEqual(food_service.DAY_START, day.DAY_START)
        self.assertEqual(caffeine_service.DAY_START_HOUR, day.DAY_START_HOUR)
        self.assertEqual(kovaaks_service.day_of(datetime(2026, 12, 26, 3, 59)), CHRISTMAS)

    def test_collectors(self):
        utc = day.day_start_utc(BOXING_DAY) - timedelta(minutes=1)
        for collector in (bambu, miele, mova, pleos):
            self.assertEqual(collector._day(utc), CHRISTMAS, collector.__name__)
        for collector in (bambu, miele, mova):
            self.assertEqual(collector._local_day_start(BOXING_DAY), day.day_start_utc(BOXING_DAY))
        self.assertIs(google_health.day_of, day.day_of)


if __name__ == "__main__":
    unittest.main()
