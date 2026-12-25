"""Tests of the laundry pop-up watcher (scripts/laundry_notify.py), without the API or a desktop.

The API answer and the notifier are fakes; the state file is in a temporary folder.
The script does not import ippolit, so no settings are read.
Run: .venv/bin/python -m unittest discover -s tests -v
"""

import importlib.util
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "laundry_notify.py"
spec = importlib.util.spec_from_file_location("laundry_notify", SCRIPT)
laundry_notify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(laundry_notify)

START = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)


def run(run_id, ended_minutes_after_start, minutes=48.0, device="dryer", status="Finished",
        manual=False, program="Minimum iron"):
    """A run as GET /laundry/runs gives it (UTC without zone); None ends = still running."""
    ended = None
    if ended_minutes_after_start is not None:
        ended = (START + timedelta(minutes=ended_minutes_after_start)).replace(tzinfo=None).isoformat()
    return {"id": run_id, "device": device, "started_at": "2026-12-25T10:00:00", "ended_at": ended,
            "duration_minutes": minutes if ended else None, "program": program,
            "end_status": status if ended else None, "manual": manual}


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state_file = Path(self.tmp.name) / "state" / "laundry-notify.json"
        self.runs = []
        self.shown = []
        self.clock = START

    def tearDown(self):
        self.tmp.cleanup()

    def watcher(self):
        return laundry_notify.Watcher(lambda: list(self.runs), lambda *m: self.shown.append(m),
                                      self.state_file, now=lambda: self.clock)

    def test_new_end_is_shown_once(self):
        watcher = self.watcher()
        self.runs = [run(1, None)]
        self.assertEqual(watcher.check(), 0)
        self.runs = [run(1, 5)]
        self.clock = START + timedelta(minutes=6)
        self.assertEqual(watcher.check(), 1)
        self.assertEqual(watcher.check(), 0)  # the same run again
        self.assertEqual(len(self.shown), 1)
        title, body, icon = self.shown[0]
        self.assertEqual(title, "Dryer finished")
        self.assertTrue(body.startswith("Minimum iron, 48 min\nended "))
        self.assertEqual(icon, "emblem-default")

    def test_old_runs_at_first_start_are_not_shown(self):
        self.runs = [run(1, -60), run(2, -1, device="washer")]
        self.assertEqual(self.watcher().check(), 0)
        self.assertTrue(self.state_file.exists())
        self.assertEqual(self.shown, [])

    def test_restart_does_not_show_again(self):
        watcher = self.watcher()
        watcher.check()  # first start: state file written
        self.runs = [run(1, 5)]
        self.clock = START + timedelta(minutes=6)
        self.assertEqual(watcher.check(), 1)
        self.assertEqual(self.watcher().check(), 0)  # a new process with the same state file
        self.assertEqual(len(self.shown), 1)

    def test_end_while_watcher_was_down_is_shown_on_restart(self):
        self.watcher().check()
        self.runs = [run(1, 30)]
        self.clock = START + timedelta(minutes=40)
        self.assertEqual(self.watcher().check(), 1)

    def test_end_long_ago_is_not_shown_on_restart(self):
        self.watcher().check()
        self.runs = [run(1, 30)]
        self.clock = START + timedelta(hours=5)
        self.assertEqual(self.watcher().check(), 0)

    def test_short_and_manual_runs_are_not_shown(self):
        watcher = self.watcher()
        self.runs = [run(1, 5, minutes=3.5), run(2, 5, manual=True)]
        self.clock = START + timedelta(minutes=6)
        self.assertEqual(watcher.check(), 0)
        self.assertEqual(self.shown, [])

    def test_abnormal_end_says_so(self):
        watcher = self.watcher()
        self.runs = [run(1, 5, minutes=125, device="washer", status="Off", program="Cottons")]
        self.clock = START + timedelta(minutes=6)
        watcher.check()
        title, body, icon = self.shown[0]
        self.assertEqual(title, "Washer stopped")
        self.assertTrue(body.startswith("Cottons, 2:05 h\nended "))
        self.assertTrue(body.endswith(" (Off)"))
        self.assertEqual(icon, "dialog-warning")

    def test_api_down_is_quiet_and_retried(self):
        def down():
            raise OSError("connection refused")
        watcher = laundry_notify.Watcher(down, lambda *m: self.shown.append(m), self.state_file,
                                         now=lambda: self.clock)
        with self.assertLogs("laundry-notify", "WARNING") as logs:
            self.assertEqual(watcher.check(), 0)
            self.assertEqual(watcher.check(), 0)
        self.assertEqual(len(logs.output), 1)  # logged once, not on every try
        self.assertFalse(self.state_file.exists())
        # back up: a run that ended after the start is shown, one before it is not
        watcher.fetch = lambda: [run(1, -10), run(2, 5)]
        self.clock = START + timedelta(minutes=6)
        self.assertEqual(watcher.check(), 1)
        self.assertEqual(self.shown[0][0], "Dryer finished")

    def test_failed_popup_is_tried_again(self):
        calls = []

        def flaky(*m):
            calls.append(m)
            if len(calls) == 1:
                raise OSError("no session bus")
        watcher = laundry_notify.Watcher(lambda: list(self.runs), flaky, self.state_file, now=lambda: self.clock)
        watcher.check()
        self.runs = [run(1, 5)]
        self.clock = START + timedelta(minutes=6)
        with self.assertLogs("laundry-notify", "WARNING"):
            self.assertEqual(watcher.check(), 0)
        self.assertEqual(watcher.check(), 1)
        self.assertEqual(watcher.check(), 0)

    def test_duration_text(self):
        self.assertEqual(laundry_notify.duration_text(47.6), "48 min")
        self.assertEqual(laundry_notify.duration_text(97.2), "1:37 h")
        self.assertIsNone(laundry_notify.duration_text(None))


if __name__ == "__main__":
    unittest.main()
