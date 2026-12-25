"""Tests of when the TRMNL screen shows a Google sync problem.

No Google request is made: the sync outcome is recorded with injected times.
Run: .venv/bin/python -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

if "ippolit" not in sys.modules:  # settings are read on import; another test module may have done it
    TMP = tempfile.mkdtemp(prefix="ippolit-test-")
    for name in ("DB", "TS", "KOVAAKS", "PLEOS", "MIELE", "BAMBU", "MOVA", "NOTES", "TASKS", "FOOD", "SYMPTOMS", "ZIGBEE"):
        os.environ[f"IPPOLIT_{name}_URL"] = f"sqlite:///{TMP}/{name.lower()}.db"
    os.chdir(TMP)  # no .env of the real installation

from ippolit.collectors.google_health import LOGIN_NEEDED, SyncStatus  # noqa: E402
from ippolit.config import settings  # noqa: E402

T0 = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
UNREACHABLE = "Google not reachable"


def minutes(n: float) -> datetime:
    return T0 + timedelta(minutes=n)


class GoogleNoticeTest(unittest.TestCase):
    def test_delay_default_is_an_hour(self):
        self.assertEqual(settings.google.notice_delay_minutes, 60.0)

    def test_new_503_after_a_success_is_not_shown(self):
        status = SyncStatus()
        status.record([], now=T0)
        status.record([UNREACHABLE], now=minutes(15))
        self.assertEqual(status.problem, UNREACHABLE)  # kept as it is
        self.assertIsNone(status.notice(now=minutes(15)))
        self.assertIsNone(status.notice(now=minutes(59)))

    def test_problem_for_an_hour_is_shown(self):
        status = SyncStatus()
        status.record([], now=T0)
        for m in (15, 30, 45, 60):
            status.record([UNREACHABLE], now=minutes(m))
        self.assertEqual(status.notice(now=minutes(60)), UNREACHABLE)

    def test_problem_since_start_counts_from_first_problem(self):
        status = SyncStatus()  # no sync has worked since startup
        status.record(["Google sync failed"], now=T0)
        status.record([UNREACHABLE], now=minutes(30))
        self.assertIsNone(status.notice(now=minutes(30)))
        self.assertEqual(status.notice(now=minutes(61)), UNREACHABLE)

    def test_login_needed_is_shown_at_once(self):
        status = SyncStatus()
        status.record([], now=T0)
        status.record([LOGIN_NEEDED], now=minutes(15))
        self.assertEqual(status.notice(now=minutes(15)), LOGIN_NEEDED)
        fresh = SyncStatus()
        fresh.record([LOGIN_NEEDED], now=T0)
        self.assertEqual(fresh.notice(now=T0), LOGIN_NEEDED)

    def test_success_clears_it(self):
        status = SyncStatus()
        status.record([UNREACHABLE], now=T0)
        status.record([UNREACHABLE], now=minutes(90))
        self.assertEqual(status.notice(now=minutes(90)), UNREACHABLE)
        status.record([], now=minutes(105))
        self.assertIsNone(status.problem)
        self.assertIsNone(status.problem_since)
        self.assertIsNone(status.notice(now=minutes(105)))
        # A new problem starts the hour again
        status.record([UNREACHABLE], now=minutes(120))
        self.assertIsNone(status.notice(now=minutes(150)))
        self.assertEqual(status.notice(now=minutes(165)), UNREACHABLE)

    def test_no_problem_no_notice(self):
        self.assertIsNone(SyncStatus().notice(now=T0))


if __name__ == "__main__":
    unittest.main()
