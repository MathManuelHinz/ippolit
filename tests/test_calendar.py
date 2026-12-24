"""Tests of the Google Calendar copy: fetching (without the network), repeating events and the API.

Run: .venv/bin/python -m unittest discover -s tests -v
"""

import asyncio
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

os.environ["TZ"] = "Europe/Berlin"  # the expected local times below
time.tzset()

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
    os.chdir(TMP)

import requests  # noqa: E402

from ippolit.database import db_manager  # noqa: E402

db_manager.create_tables()  # before the routes are imported: some look up data types on import

from ippolit.api.routes import calendar as routes  # noqa: E402
from ippolit.collectors import gcal  # noqa: E402
from ippolit.config import settings  # noqa: E402

SECRET = "https://calendar.google.com/calendar/ical/someone%40example.com/private-0123456789abcdef/basic.ics"

ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Google Inc//Google Calendar 70.9054//EN
X-WR-CALNAME:Test calendar
X-WR-TIMEZONE:Europe/Berlin
BEGIN:VTIMEZONE
TZID:Europe/Berlin
BEGIN:STANDARD
DTSTART:19701025T030000
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:19700329T020000
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
END:DAYLIGHT
END:VTIMEZONE
BEGIN:VEVENT
UID:weekly@test
DTSTART;TZID=Europe/Berlin:20261207T100000
DTEND;TZID=Europe/Berlin:20261207T110000
RRULE:FREQ=WEEKLY;BYDAY=MO
SUMMARY:Weekly meeting
STATUS:CONFIRMED
END:VEVENT
BEGIN:VEVENT
UID:weekly@test
RECURRENCE-ID;TZID=Europe/Berlin:20261221T100000
DTSTART;TZID=Europe/Berlin:20261221T100000
DTEND;TZID=Europe/Berlin:20261221T110000
SUMMARY:Weekly meeting
STATUS:CANCELLED
END:VEVENT
BEGIN:VEVENT
UID:weekly@test
RECURRENCE-ID;TZID=Europe/Berlin:20261228T100000
DTSTART;TZID=Europe/Berlin:20261229T140000
DTEND;TZID=Europe/Berlin:20261229T150000
SUMMARY:Weekly meeting (moved)
STATUS:CONFIRMED
END:VEVENT
BEGIN:VEVENT
UID:holiday@test
DTSTART;VALUE=DATE:20261224
DTEND;VALUE=DATE:20261227
SUMMARY:Christmas at home
TRANSP:TRANSPARENT
END:VEVENT
BEGIN:VEVENT
UID:dentist@test
DTSTART:20261222T083000Z
DTEND:20261222T091500Z
SUMMARY:Dentist
LOCATION:Main street 1
DESCRIPTION:Bring the card<br>Second line\\n\\n-::~:~::~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~::~:~::-\\nJoin with Google Meet: https://meet.google.com/abc\\n-::~:~::~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~:~::~:~::-
END:VEVENT
BEGIN:VEVENT
UID:night@test
DTSTART;TZID=Europe/Berlin:20261222T230000
DTEND;TZID=Europe/Berlin:20261223T010000
SUMMARY:Night train
END:VEVENT
END:VCALENDAR
"""


class Response:
    def __init__(self, status: int, content: bytes):
        self.status_code, self.content = status, content


class Calendar(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ippolit-test-cal-"))
        self.patches = [mock.patch.object(settings.calendar, "config_file", self.tmp / "gcal.json"),
                        mock.patch.object(settings.calendar, "cache_file", self.tmp / "calendar.ics")]
        for p in self.patches:
            p.start()
        gcal.state.update(configured=False, last_try=None, last_ok=None, error=None)
        gcal._parsed.update(mtime=None, calendar=None)
        assert "ippolit-test-" in str(settings.calendar.config_file), "the tests must never use the real calendar"

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def configure(self, key="address", value=SECRET):
        settings.calendar.config_file.write_text(json.dumps({key: value}))

    def fetch(self, response):
        with mock.patch.object(gcal.requests, "get", side_effect=response if isinstance(response, Exception)
                               else None, return_value=response) as get:
            ok = gcal.fetch()
        return ok, get

    def test_not_configured(self):
        ok, get = self.fetch(Response(200, ICS))
        self.assertFalse(ok)
        get.assert_not_called()
        self.assertFalse(gcal.state["configured"])
        status = asyncio.run(routes.get_status())
        self.assertFalse(status.configured)
        self.assertFalse(status.stale)

    def test_fetch_keeps_a_private_copy(self):
        self.configure(key="adress")  # the spelling the real file has
        ok, get = self.fetch(Response(200, ICS))
        self.assertTrue(ok)
        get.assert_called_once_with(SECRET, timeout=30)
        self.assertEqual(settings.calendar.cache_file.read_bytes(), ICS)
        self.assertEqual(settings.calendar.cache_file.stat().st_mode & 0o777, 0o600)
        status = asyncio.run(routes.get_status())
        self.assertTrue(status.ok)
        self.assertFalse(status.stale)
        self.assertEqual(status.calendar, "Test calendar")

    def test_errors_never_show_the_address(self):
        self.configure()
        cases = [
            (Response(404, b"Not found"), "Google answered 404: the secret address was probably reset"),
            (requests.ConnectionError(f"Max retries exceeded with url: {SECRET}"), "Google could not be reached (ConnectionError)"),
            (Response(200, b"<html>login</html>"), "did not return a calendar"),
        ]
        for response, expected in cases:
            with self.assertLogs("ippolit.collectors.gcal", "WARNING") as logs:
                ok, _ = self.fetch(response)
            self.assertFalse(ok)
            self.assertIn(expected, gcal.state["error"])
            for text in [gcal.state["error"], *logs.output]:
                self.assertNotIn("private-0123456789abcdef", text)
                self.assertNotIn("calendar.google.com", text)
        self.assertFalse(settings.calendar.cache_file.exists())
        self.configure(value="http://insecure.example/basic.ics")
        ok, get = self.fetch(Response(200, ICS))
        self.assertFalse(ok)
        get.assert_not_called()
        settings.calendar.config_file.write_text("not json")
        self.assertFalse(gcal.fetch())
        self.assertEqual(gcal.state["error"], "gcal.json is not valid JSON")

    def test_old_copy_is_used_when_google_fails(self):
        self.configure()
        self.fetch(Response(200, ICS))
        self.fetch(Response(500, b""))
        result = asyncio.run(routes.get_events(start=date(2026, 12, 22), end=date(2026, 12, 22), q=None))
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "Google answered 500")
        self.assertEqual([e.title for e in result.events], ["Dentist", "Night train"])

    def test_events(self):
        self.configure()
        self.fetch(Response(200, ICS))
        result = asyncio.run(routes.get_events(start=date(2026, 12, 21), end=date(2027, 1, 4), q=None))
        got = [(e.title, e.start) for e in result.events]
        self.assertEqual(got, [
            ("Dentist", "2026-12-22T09:30:00+01:00"),               # UTC shown in local time
            ("Night train", "2026-12-22T23:00:00+01:00"),
            ("Christmas at home", "2026-12-24"),
            ("Weekly meeting (moved)", "2026-12-29T14:00:00+01:00"),  # 21.12. cancelled, 28.12. moved
            ("Weekly meeting", "2027-01-04T10:00:00+01:00"),
        ])
        by = {e.title: e for e in result.events}
        self.assertEqual(by["Night train"].last_day, date(2026, 12, 23))
        holiday = by["Christmas at home"]
        self.assertTrue(holiday.all_day and holiday.free and not holiday.recurring)
        self.assertEqual((holiday.first_day, holiday.last_day), (date(2026, 12, 24), date(2026, 12, 26)))
        self.assertTrue(by["Weekly meeting"].recurring)
        self.assertFalse(by["Dentist"].recurring)
        self.assertEqual(by["Dentist"].description, "Bring the card\nSecond line")
        self.assertEqual(by["Dentist"].location, "Main street 1")
        # an all-day event touches every one of its days; search covers title, place and description
        one_day = asyncio.run(routes.get_events(start=date(2026, 12, 26), end=date(2026, 12, 26), q=None))
        self.assertEqual([e.title for e in one_day.events], ["Christmas at home"])
        found = asyncio.run(routes.get_events(start=date(2026, 12, 1), end=date(2026, 12, 31), q="main STREET"))
        self.assertEqual([e.title for e in found.events], ["Dentist"])
        default = asyncio.run(routes.get_events(start=date(2026, 12, 28), end=None, q=None))
        self.assertEqual(default.end, date(2027, 1, 3))

    def test_refusals(self):
        from fastapi import HTTPException
        for start, end in ((date(2026, 12, 2), date(2026, 12, 1)), (date(2026, 1, 1), date(2028, 1, 1))):
            with self.assertRaises(HTTPException) as e:
                asyncio.run(routes.get_events(start=start, end=end, q=None))
            self.assertEqual(e.exception.status_code, 422)

    def test_refresh_is_not_repeated_within_30_s(self):
        self.configure()
        with mock.patch.object(gcal.requests, "get", return_value=Response(200, ICS)) as get:
            routes.refresh()
            routes.refresh()
        self.assertEqual(get.call_count, 1)


if __name__ == "__main__":
    unittest.main()
