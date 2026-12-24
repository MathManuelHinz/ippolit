"""Tests of the KovaaK's coaching parts: kills and run length from the stats files, the day
measure (middle of a day's first three runs), goals and the practice time per week.
Every database is in a temporary folder.
Run: .venv/bin/python -m unittest discover -s tests -v
"""

import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, datetime, timedelta

if "ippolit" not in sys.modules:  # settings are read on import; another test module may have done it
    TMP = tempfile.mkdtemp(prefix="ippolit-test-")
    for name in ("DB", "TS", "KOVAAKS", "PLEOS", "MIELE", "BAMBU", "MOVA", "NOTES", "TASKS", "FOOD", "SYMPTOMS", "ZIGBEE"):
        os.environ[f"IPPOLIT_{name}_URL"] = f"sqlite:///{TMP}/{name.lower()}.db"
    os.environ["IPPOLIT_PLEOS_CREDENTIALS_FILE"] = f"{TMP}/no_pleos_cred.json"
    os.environ["IPPOLIT_MIELE_CREDENTIALS_FILE"] = f"{TMP}/no_miele_cred.json"
    os.environ["IPPOLIT_MIELE_TOKEN_FILE"] = f"{TMP}/no_miele_token.json"
    os.environ["IPPOLIT_MIELE_LOCAL_KEYS_FILE"] = f"{TMP}/no_miele_local.json"
    os.environ["IPPOLIT_BAMBU_CONFIG_FILE"] = f"{TMP}/no_bambu.json"
    os.environ["IPPOLIT_MOVA_CONFIG_FILE"] = f"{TMP}/no_mova.json"
    os.environ["IPPOLIT_BAMBU_CA_FILE"] = f"{TMP}/no_bambu_ca.pem"
    os.environ["IPPOLIT_ZIGBEE_ENABLED"] = "false"  # never the real broker
    os.environ["IPPOLIT_CALENDAR_CONFIG_FILE"] = f"{TMP}/no_gcal.json"  # never the real calendar
    os.chdir(TMP)

import requests  # noqa: E402

from ippolit.config import settings  # noqa: E402
from ippolit.database import db_manager  # noqa: E402

db_manager.create_tables()  # before the app is imported: it looks up data types on import

import uvicorn  # noqa: E402

from ippolit.api.app import app  # noqa: E402
from ippolit.database import kovaaks_db_manager  # noqa: E402
from ippolit.models import KovaaksGoal, KovaaksRun  # noqa: E402
from ippolit.services.kovaaks_service import KovaaksService, parse_run  # noqa: E402

assert "ippolit-test-" in settings.kovaaks.url, "the tests must never use the real KovaaK's database"

SCENARIO = "VT Floating Heads Viscose Easier"


def stats_file(end: datetime, score: float, kills: int, misses: int, seconds: int = 60,
               scenario: str = SCENARIO) -> tuple:
    """A stats file as KovaaK's writes it (shortened): (file name, content)."""
    start = end - timedelta(seconds=seconds)
    content = (
        "Kill #,Timestamp,Bot,Weapon,TTK,Shots,Hits,Accuracy\n"
        f"1,{start:%H:%M:%S}.500,Head Bot,BB Gun,0.0s,1,1,1.0\n\n"
        "Weapon,Shots,Hits,Damage Done,Damage Possible,,Sens Scale,Horiz Sens,Vert Sens,FOV,Hide Gun,Crosshair,Crosshair Scale,Crosshair Color,ADS Sens,ADS Zoom Scale\n"
        f"BB Gun,{kills + misses},{kills},{kills}.0,{kills + misses}.0,,Valorant,0.5,0.5,90.0,false,x.png,0.5,000000FF,0.25,1.0\n\n"
        f"Kills:,{kills}\nDeaths:,0\nScore:,{score}\nScenario:,{scenario}\n"
        f"Challenge Start:,{start:%H:%M:%S}.268\n"
    )
    return f"{scenario} - Challenge - {end:%Y.%m.%d-%H.%M.%S} Stats.csv", content.encode()


class ParseTest(unittest.TestCase):
    def test_kills_and_start(self):
        name, content = stats_file(datetime(2026, 1, 5, 12, 30, 40), 512.5, 70, 60)
        run = parse_run(name, content)
        self.assertEqual((run.kills, run.score), (70, 512.5))
        self.assertAlmostEqual(run.accuracy, 70 / 130)
        self.assertEqual(run.started_at, datetime(2026, 1, 5, 12, 29, 40))

    def test_run_over_midnight(self):
        name, content = stats_file(datetime(2026, 12, 25, 0, 0, 30), 500, 70, 30)
        self.assertEqual(parse_run(name, content).started_at, datetime(2026, 12, 24, 23, 59, 30))


PORT = None
BASE = None
_server = None


def setUpModule():
    global PORT, BASE, _server
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        PORT = s.getsockname()[1]
    BASE = f"http://127.0.0.1:{PORT}/api/v1/kovaaks"
    _server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=_server.run, daemon=True).start()
    for _ in range(100):
        if _server.started:
            return
        time.sleep(0.05)
    raise RuntimeError("test server did not start")


def tearDownModule():
    _server.should_exit = True


def clear():
    with kovaaks_db_manager.session_factory() as db:
        db.query(KovaaksGoal).delete()
        db.query(KovaaksRun).delete()
        db.commit()


def upload(*files):
    r = requests.post(f"{BASE}/runs", files=[("files", (n, c, "text/csv")) for n, c in files], timeout=10)
    assert r.status_code == 200, r.text
    return r.json()


class CoachingTest(unittest.TestCase):
    def setUp(self):
        clear()
        today = (datetime.now() - timedelta(hours=4)).date()
        self.today = today
        self.d1 = today - timedelta(days=5)  # before the focus: 3 runs
        self.d2 = today - timedelta(days=4)  # before the focus: 4 runs
        self.d3 = today - timedelta(days=1)  # during the focus: 4 runs, the 4th is the best (not counted)
        self.d4 = today  # during the focus: 2 runs only
        at = lambda day, h, m: datetime.combine(day, datetime.min.time()) + timedelta(hours=h, minutes=m)  # noqa: E731
        upload(
            stats_file(at(self.d1, 18, 1), 560, 75, 60), stats_file(at(self.d1, 18, 3), 540, 78, 62),
            stats_file(at(self.d1, 18, 5), 580, 74, 55),
            stats_file(at(self.d2, 18, 1), 570, 77, 59), stats_file(at(self.d2, 18, 3), 575, 76, 58),
            stats_file(at(self.d2, 18, 5), 565, 79, 61), stats_file(at(self.d2, 18, 7), 700, 80, 40),
            # 01:30 at night still counts for the day before (days start at 04:00)
            stats_file(at(self.d3, 20, 0), 600, 72, 38), stats_file(at(self.d3, 20, 2), 620, 71, 37),
            stats_file(at(self.d3 + timedelta(days=1), 1, 30), 610, 73, 36),
            stats_file(at(self.d3 + timedelta(days=1), 1, 32), 900, 90, 10),
            stats_file(at(self.d4, 12, 0), 650, 75, 30), stats_file(at(self.d4, 12, 2), 660, 76, 29),
        )

    def test_runs_carry_kills_and_length(self):
        runs = requests.get(f"{BASE}/runs", params={"scenario": SCENARIO}, timeout=10).json()["runs"]
        self.assertEqual(runs[0]["kills"], 75)
        self.assertEqual(runs[0]["seconds"], 60.0)

    def test_day_is_the_middle_of_its_first_three_runs(self):
        days = {d["day"]: d for d in requests.get(f"{BASE}/daily", params={"scenario": SCENARIO}, timeout=10).json()["days"]}
        d2 = days[self.d2.isoformat()]
        self.assertEqual((d2["runs"], d2["counted_runs"], d2["complete"]), (4, 3, True))
        self.assertEqual((d2["score"], d2["kills"], d2["best_score"]), (570, 77, 700))  # the 700 is not counted
        d3 = days[self.d3.isoformat()]
        self.assertEqual((d3["runs"], d3["score"]), (4, 610))  # the night runs belong to this day
        d4 = days[self.d4.isoformat()]
        self.assertEqual((d4["complete"], d4["score"]), (False, 655))
        recent = requests.get(f"{BASE}/daily", params={"scenario": SCENARIO, "days": 2}, timeout=10).json()["days"]
        self.assertEqual([d["day"] for d in recent], [self.d3.isoformat(), self.d4.isoformat()])

    def test_goal_with_given_and_measured_baseline(self):
        start = self.today - timedelta(days=2)
        r = requests.post(f"{BASE}/goals", json={
            "scenario": SCENARIO, "cue": "Get in front, let it touch, click", "started_on": start.isoformat(),
            "target_accuracy": 0.65, "target_kills": 70, "baseline_accuracy": 0.57}, timeout=10)
        self.assertEqual(r.status_code, 201, r.text)
        goal = r.json()
        self.assertTrue(goal["active"])
        self.assertEqual(goal["day_number"], 3)
        self.assertEqual(goal["baseline"]["accuracy"], 0.57)
        self.assertEqual(goal["baseline_source"], {"score": "measured", "accuracy": "given", "kills": "measured"})
        # measured: the middle of the complete days before the start (d1: 75 kills, score 560; d2: 77, 570)
        self.assertEqual((goal["baseline"]["kills"], goal["baseline"]["score"]), (76, 565))
        self.assertEqual(goal["baseline_days"], [self.d1.isoformat(), self.d2.isoformat()])
        # judged by the last complete day (d3), not by today with its two runs
        self.assertEqual(goal["latest"]["day"], self.d4.isoformat())
        self.assertEqual(goal["judged"]["day"], self.d3.isoformat())
        self.assertAlmostEqual(goal["judged"]["accuracy"], 71 / 108)  # middle of 72/110, 71/108, 73/109
        self.assertEqual(goal["met"], {"accuracy": True, "kills": True})
        self.assertTrue(goal["all_met"])

    def test_goal_not_met_and_ending(self):
        goal = requests.post(f"{BASE}/goals", json={"scenario": SCENARIO, "target_score": 650,
                                                     "started_on": (self.today - timedelta(days=2)).isoformat()},
                             timeout=10).json()
        self.assertEqual((goal["met"], goal["all_met"]), ({"score": False}, False))
        self.assertEqual(requests.get(f"{BASE}/goals?active=true", timeout=10).json()["goals"][0]["id"], goal["id"])
        r = requests.patch(f"{BASE}/goals/{goal['id']}", json={"ended_on": self.today.isoformat(), "cue": "new cue"},
                           timeout=10)
        self.assertEqual((r.status_code, r.json()["active"], r.json()["cue"]), (200, False, "new cue"))
        self.assertEqual(requests.get(f"{BASE}/goals?active=true", timeout=10).json()["goals"], [])
        self.assertEqual(len(requests.get(f"{BASE}/goals", timeout=10).json()["goals"]), 1)
        bad = requests.patch(f"{BASE}/goals/{goal['id']}", json={"ended_on": "2020-01-01"}, timeout=10)
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(requests.delete(f"{BASE}/goals/{goal['id']}", timeout=10).status_code, 204)
        self.assertEqual(requests.delete(f"{BASE}/goals/{goal['id']}", timeout=10).status_code, 404)

    def test_refusals(self):
        self.assertEqual(requests.post(f"{BASE}/goals", json={"scenario": SCENARIO, "target_accuracy": 65},
                                       timeout=10).status_code, 422)  # accuracies are fractions
        self.assertEqual(requests.post(f"{BASE}/goals", json={"scenario": "  "}, timeout=10).status_code, 422)

    def test_practice_weeks(self):
        with kovaaks_db_manager.session_factory() as db:
            weeks = KovaaksService(db).practice_weeks(3, timedelta(minutes=10), today=self.today)
        self.assertEqual(len(weeks), 3)
        self.assertEqual(weeks[-1]["week_start"], self.today - timedelta(days=self.today.weekday()))
        self.assertEqual(sum(w["runs"] for w in weeks), 13)
        # sittings: d1 18:00-18:05 (5 min), d2 18:00-18:07 (7), d3 20:00-20:02 (3), night 01:29-01:32 (3), d4 (3)
        self.assertEqual(sum(w["sittings"] for w in weeks), 5)
        self.assertAlmostEqual(sum(w["minutes"] for w in weeks), 5 + 7 + 3 + 3 + 3)
        self.assertAlmostEqual(sum(w["run_minutes"] for w in weeks), 13)
        r = requests.get(f"{BASE}/practice", params={"weeks": 2}, timeout=10).json()
        self.assertEqual((r["budget_minutes"], len(r["weeks"])), (75, 2))


if __name__ == "__main__":
    unittest.main()
