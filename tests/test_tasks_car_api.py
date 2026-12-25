"""Tests of the tasks, car, food and symptoms API against the real app, with every database in a temporary folder.

Run: .venv/bin/python -m unittest discover -s tests -v
"""

import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from datetime import time as dtime

# All settings point into a temporary folder before ippolit is imported (settings are read on import)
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

from ippolit.database import car_db_manager, db_manager  # noqa: E402
from ippolit.day import current_day  # noqa: E402

db_manager.create_tables()  # the main database is normally made by Alembic
car_db_manager.create_tables()

import uvicorn  # noqa: E402

from ippolit.api.app import app  # noqa: E402
from ippolit.models import CarReading, CarTrip  # noqa: E402
from ippolit.services import routine_service  # noqa: E402
from ippolit.services.task_service import DEFAULT_TAGS  # noqa: E402

routine_service.ROUTINES.clear()  # no routine tasks in the task lists of these tests (see test_routines)
from ippolit.services.food_service import DEFAULT_ITEMS  # noqa: E402


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


PORT = _free_port()
BASE = f"http://127.0.0.1:{PORT}/api/v1"
_server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))


def setUpModule():
    threading.Thread(target=_server.run, daemon=True).start()
    for _ in range(100):
        if _server.started:
            return
        time.sleep(0.05)
    raise RuntimeError("test server did not start")


def tearDownModule():
    _server.should_exit = True


def call(method, path, body=None, **params):
    query = urllib.parse.urlencode(params, doseq=True)
    url = f"{BASE}{path}" + (f"?{query}" if query else "")
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request) as response:
            text = response.read()
            return response.status, json.loads(text) if text else None
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


import urllib.parse  # noqa: E402

TODAY = current_day()  # the tracking day: before 04:00 still yesterday (ippolit.day)
D = lambda n: (TODAY + timedelta(days=n)).isoformat()  # noqa: E731


class Tasks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # start from an empty task list (tests in this class build on each other in order)
        for t in call("GET", "/tasks/", status="all")[1]["tasks"]:
            call("DELETE", f"/tasks/{t['id']}")

    def test_1_default_tags(self):
        status, body = call("GET", "/tasks/tags")
        self.assertEqual(status, 200)
        self.assertEqual(sorted(t["name"] for t in body["tags"]), sorted(DEFAULT_TAGS))
        self.assertEqual(len({t["color"] for t in body["tags"]}), len(DEFAULT_TAGS))

    def test_2_create_and_filter(self):
        s, a = call("POST", "/tasks/", {"title": "  Tax return ", "tags": ["research", "Communication", "research"],
                                        "due_date": D(-1), "notes": "Elster"})
        self.assertEqual(s, 201)
        self.assertEqual(a["title"], "Tax return")
        self.assertEqual(a["tags"], ["communication", "research"])  # existing names, repeat dropped
        self.assertTrue(a["overdue"])
        s, b = call("POST", "/tasks/", {"title": "Winter tyres", "tags": ["implementation", "garage"], "planned_date": D(3),
                                        "due_date": D(10)})
        self.assertEqual(s, 201)
        self.assertIn("garage", [t["name"] for t in call("GET", "/tasks/tags")[1]["tags"]])  # new tag made
        call("POST", "/tasks/", {"title": "Call grandma", "planned_date": D(0)})
        call("POST", "/tasks/", {"title": "Old thing", "tags": ["household"], "completed_date": D(-5)})

        titles = lambda **p: [t["title"] for t in call("GET", "/tasks/", **p)[1]["tasks"]]  # noqa: E731
        # open, auto sort: earliest of planned/due first
        self.assertEqual(titles(), ["Tax return", "Call grandma", "Winter tyres"])
        self.assertEqual(titles(status="done"), ["Old thing"])
        self.assertEqual(len(titles(status="all")), 4)
        self.assertEqual(titles(tag=["implementation", "research"]), ["Tax return", "Winter tyres"])
        self.assertEqual(titles(tag=["implementation", "research"], tag_mode="all"), [])
        self.assertEqual(titles(tag=["research", "communication"], tag_mode="all"), ["Tax return"])
        self.assertEqual(titles(untagged="true"), ["Call grandma"])
        self.assertEqual(titles(date_field="planned", start=D(0), end=D(7)), ["Call grandma", "Winter tyres"])
        self.assertEqual(titles(date_field="due", end=D(0)), ["Tax return"])
        self.assertEqual(titles(date_field="due", end=D(0), without_date="true"), ["Tax return", "Call grandma"])
        self.assertEqual(titles(date_field="planned_or_due", start=D(5), end=D(12)), ["Winter tyres"])
        self.assertEqual(titles(date_field="planned_or_due", end=D(0)), ["Tax return", "Call grandma"])
        self.assertEqual(titles(overdue="true"), ["Tax return"])
        self.assertEqual(titles(q="ELSTER"), ["Tax return"])
        self.assertEqual(titles(status="all", date_field="completed", start=D(-7)), ["Old thing"])
        self.assertEqual(titles(sort="title"), ["Call grandma", "Tax return", "Winter tyres"])

    def test_3_update_complete_reopen(self):
        task = next(t for t in call("GET", "/tasks/")[1]["tasks"] if t["title"] == "Winter tyres")
        s, t = call("PATCH", f"/tasks/{task['id']}", {"planned_date": None, "tags": ["implementation"]})
        self.assertEqual(s, 200)
        self.assertIsNone(t["planned_date"])
        self.assertEqual(t["due_date"], D(10))  # not sent, unchanged
        self.assertEqual(t["tags"], ["implementation"])
        s, t = call("POST", f"/tasks/{task['id']}/complete")
        self.assertEqual((s, t["completed_date"], t["done"]), (200, D(0), True))
        s, t = call("POST", f"/tasks/{task['id']}/complete", {"completed_date": D(-2)})
        self.assertEqual(t["completed_date"], D(-2))
        s, t = call("POST", f"/tasks/{task['id']}/reopen")
        self.assertEqual((t["completed_date"], t["done"]), (None, False))

    def test_4_tags_delete_keeps_tasks(self):
        s, body = call("DELETE", "/tasks/tags/COMMUNICATION")
        self.assertEqual((s, body["removed_from_tasks"]), (200, 1))
        tax = next(t for t in call("GET", "/tasks/")[1]["tasks"] if t["title"] == "Tax return")
        self.assertEqual(tax["tags"], ["research"])
        self.assertEqual(call("POST", "/tasks/tags", {"name": "Research"})[0], 409)
        s, tag = call("POST", "/tasks/tags", {"name": "  garden  plants "})
        self.assertEqual((s, tag["name"]), (201, "garden plants"))

    def test_5_errors(self):
        self.assertEqual(call("GET", "/tasks/99999")[0], 404)
        self.assertEqual(call("PATCH", "/tasks/99999", {"title": "x"})[0], 404)
        self.assertEqual(call("DELETE", "/tasks/99999")[0], 404)
        self.assertEqual(call("POST", "/tasks/", {"title": "   "})[0], 422)
        self.assertEqual(call("GET", "/tasks/", status="nope")[0], 400)
        self.assertEqual(call("GET", "/tasks/", tag=["no such tag"])[0], 404)
        self.assertEqual(call("GET", "/tasks/", date_field="due", start=D(5), end=D(1))[0], 400)
        self.assertEqual(call("DELETE", "/tasks/tags/nothing")[0], 404)

    def test_6_delete(self):
        task = call("POST", "/tasks/", {"title": "temp", "tags": ["implementation"]})[1]
        self.assertEqual(call("DELETE", f"/tasks/{task['id']}")[0], 204)
        self.assertEqual(call("GET", f"/tasks/{task['id']}")[0], 404)


class Car(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        with car_db_manager.session_factory() as db:
            db.query(CarReading).delete()
            db.query(CarTrip).delete()
            reported = now - timedelta(hours=5)
            for h in range(5, 0, -1):  # 5 polls, the last two with a new report
                if h == 2:
                    reported = now - timedelta(hours=2)
                db.add(CarReading(polled_at=now - timedelta(hours=h), reported_at=reported,
                                  state_of_charge=80.0 if h > 2 else 70.0, plugin="disconnected",
                                  charge_status="notCharging", charging=False, odometer=1000.0, raw="{}"))
            db.add(CarReading(polled_at=now - timedelta(days=40), reported_at=now - timedelta(days=40),
                              state_of_charge=50.0, odometer=900.0, raw="{}"))
            db.add(CarTrip(started_at=now - timedelta(hours=3), duration_s=1200, distance_km=12.5, raw=b""))
            db.add(CarTrip(started_at=now - timedelta(days=40), duration_s=600, distance_km=5.0, raw=b""))
            db.commit()

    def test_status(self):
        s, body = call("GET", "/car/status")
        self.assertEqual(s, 200)
        self.assertFalse(body["collecting"])
        self.assertEqual(body["latest"]["state_of_charge"], 70.0)
        self.assertEqual(body["last_trip"]["distance_km"], 12.5)

    def test_readings(self):
        self.assertEqual(len(call("GET", "/car/readings")[1]["readings"]), 2)  # repeats dropped
        self.assertEqual(len(call("GET", "/car/readings", changes_only="false")[1]["readings"]), 5)
        self.assertEqual(len(call("GET", "/car/readings", days=0)[1]["readings"]), 3)

    def test_trips(self):
        self.assertEqual([t["distance_km"] for t in call("GET", "/car/trips")[1]["trips"]], [12.5])
        self.assertEqual([t["distance_km"] for t in call("GET", "/car/trips", days=0)[1]["trips"]], [12.5, 5.0])

class FoodApiTest(unittest.TestCase):
    def test_predefined_items(self):
        status, body = call("GET", "/food/items")
        self.assertEqual(status, 200)
        names = [i["name"] for i in body["items"]]
        self.assertEqual(names[:len(DEFAULT_ITEMS)], [i["name"] for i in DEFAULT_ITEMS])
        meal = next(i for i in body["items"] if i["name"] == "Chickpea tofu, carrots & potatoes")
        self.assertEqual([x["name"] for x in meal["parts"]], ["Chickpea tofu (oven)", "Carrots (oven)", "Potatoes (air fryer)"])
        self.assertNotIn("Chickpea tofu & carrots (oven)", [i["name"] for i in body["items"]])
        potatoes = next(i for i in body["items"] if i["name"] == "Potatoes (air fryer)")
        self.assertEqual(potatoes["unit"], "large potato")
        self.assertEqual([x["amount"] for x in meal["parts"]], [1, 2, 2])  # 2 carrots, 2 potatoes
        self.assertEqual(next(i for i in body["items"] if i["name"] == "Carrots (oven)")["unit"], "carrot")
        self.assertIn("per carrot", next(i for i in body["items"] if i["name"] == "Carrots (oven)")["components"])
        self.assertIn("Chickpea tofu, carrots & potatoes", potatoes["part_of"])

    def test_log_from_list_and_free_text(self):
        items = call("GET", "/food/items")[1]["items"]
        huel = next(i for i in items if "Chocolate" in i["name"])
        call("PATCH", f"/food/items/{huel['id']}", {"kcal": 400, "protein_g": 40})
        status, e1 = call("POST", "/food/entries", {"item_id": huel["id"], "amount": 2, "day": D(-1), "time": "9:05"})
        self.assertEqual(status, 201)
        self.assertEqual((e1["name"], e1["unit"], e1["kcal"], e1["protein_g"], e1["time"]),
                         (huel["name"], "drink", 800.0, 80.0, "09:05"))
        status, e2 = call("POST", "/food/entries", {"free_text": "  Apple pie  ", "notes": "cafe"})
        self.assertEqual(status, 201)
        self.assertEqual((e2["name"], e2["item_id"], e2["kcal"]), ("Apple pie", None, None))
        self.assertRegex(e2["time"], r"^\d\d:\d\d$")  # now, as no day was given
        status, found = call("GET", "/food/entries", start=D(-1), end=D(-1))
        self.assertIn(e1["id"], [e["id"] for e in found["entries"]])
        self.assertNotIn(e2["id"], [e["id"] for e in found["entries"]])
        self.assertEqual([e["id"] for e in call("GET", "/food/entries", free_text_only="true")[1]["entries"]], [e2["id"]])
        self.assertEqual([e["id"] for e in call("GET", "/food/entries", q="pie")[1]["entries"]], [e2["id"]])
        self.assertEqual(call("GET", "/food/entries", item_id=huel["id"])[1]["total"], 1)
        # switch the free-text entry to a food of the list
        status, e2b = call("PATCH", f"/food/entries/{e2['id']}", {"item_id": huel["id"]})
        self.assertEqual((status, e2b["name"], e2b["free_text"]), (200, huel["name"], None))
        self.assertEqual(call("DELETE", f"/food/entries/{e2['id']}")[0], 204)
        self.assertEqual(call("GET", f"/food/entries/{e2['id']}")[0], 404)

    def test_bad_requests(self):
        self.assertEqual(call("POST", "/food/entries", {})[0], 422)
        self.assertEqual(call("POST", "/food/entries", {"item_id": 1, "free_text": "x"})[0], 422)
        self.assertEqual(call("POST", "/food/entries", {"item_id": 9999})[0], 404)
        self.assertEqual(call("POST", "/food/entries", {"free_text": "x", "time": "25:00"})[0], 422)
        self.assertEqual(call("POST", "/food/items", {"name": "huel black: chocolate"})[0], 409)
        status, item = call("POST", "/food/items", {"name": "Oatmeal", "unit": "bowl"})
        self.assertEqual((status, item["unit"], item["entries"]), (201, "bowl", 0))
        call("PATCH", f"/food/items/{item['id']}", {"active": False})
        self.assertNotIn("Oatmeal", [i["name"] for i in call("GET", "/food/items")[1]["items"]])
        self.assertIn("Oatmeal", [i["name"] for i in call("GET", "/food/items", include_inactive="true")[1]["items"]])

    def test_weekday_plan(self):
        monday = TODAY - timedelta(days=TODAY.weekday()) - timedelta(days=21)  # a Monday with no entries
        status, plan = call("GET", "/food/plan", day=monday.isoformat())
        self.assertEqual((status, plan["weekday"], plan["missing"]), (200, True, 3))
        self.assertEqual([p["item"]["name"] for p in plan["plan"]],
                         ["Huel Black: Caffè Latte", "Chickpea tofu, carrots & couscous", "Chickpea tofu, carrots & potatoes"])
        latte = plan["plan"][0]["item"]["id"]
        call("POST", "/food/entries", {"item_id": latte, "day": monday.isoformat(), "time": "08:00"})
        plan = call("GET", "/food/plan", day=monday.isoformat())[1]
        self.assertEqual((plan["missing"], plan["plan"][0]["logged"]["time"]), (2, "08:00"))
        self.assertFalse(call("GET", "/food/plan", day=(monday + timedelta(days=5)).isoformat())[1]["weekday"])
    def test_entries_after_midnight_are_the_latest_of_the_day(self):
        """An entry at 00:30 belongs to the day before (the day rule) and is the newest entry of that day."""
        day = (TODAY - timedelta(days=TODAY.weekday()) - timedelta(days=42)).isoformat()  # an empty Monday
        latte = next(i for i in call("GET", "/food/items")[1]["items"] if i["name"] == "Huel Black: Caffè Latte")["id"]

        def add(body):
            entry = call("POST", "/food/entries", {"day": day, **body})[1]
            self.addCleanup(call, "DELETE", f"/food/entries/{entry['id']}")
            return entry

        late = add({"item_id": latte, "time": "00:30"})
        evening = add({"item_id": latte, "time": "21:00"})
        morning = add({"item_id": latte, "time": "08:00"})
        untimed = add({"free_text": "snack"})
        found = call("GET", "/food/entries", start=day, end=day)[1]["entries"]
        self.assertEqual([e["id"] for e in found], [untimed["id"], late["id"], evening["id"], morning["id"]])
        self.assertEqual({(e["day"], e["time"]) for e in found if e["id"] == late["id"]}, {(day, "00:30")})
        # the plan takes the entries in the order of the day: the 00:30 entry is the last one
        call("DELETE", f"/food/entries/{morning['id']}")
        plan = call("GET", "/food/plan", day=day)[1]
        self.assertEqual(plan["plan"][0]["logged"]["time"], "21:00")

    def test_meal_parts(self):
        items = {i["name"]: i for i in call("GET", "/food/items")[1]["items"]}
        tofu, carrots, pot, cous = (items[n]["id"] for n in ("Chickpea tofu (oven)", "Carrots (oven)", "Potatoes (air fryer)", "Couscous"))
        meal = items["Chickpea tofu, carrots & potatoes"]["id"]
        # meal kcal = sum of the parts once all parts have values
        call("PATCH", f"/food/items/{tofu}", {"kcal": 300})
        self.assertIsNone(next(i for i in call("GET", "/food/items")[1]["items"] if i["id"] == meal)["kcal_per_unit"])
        call("PATCH", f"/food/items/{pot}", {"kcal": 250})
        call("PATCH", f"/food/items/{carrots}", {"kcal": 50})
        self.assertEqual(next(i for i in call("GET", "/food/items")[1]["items"] if i["id"] == meal)["kcal_per_unit"], 900)
        day = (TODAY - timedelta(days=TODAY.weekday()) - timedelta(days=28)).isoformat()  # an empty Monday
        e = call("POST", "/food/entries", {"item_id": meal, "day": day, "amount": 2})[1]
        self.assertEqual(e["kcal"], 1800)
        # editing the parts keeps their amounts; part_amounts changes one
        call("PATCH", f"/food/items/{meal}", {"part_ids": [tofu, carrots, pot]})
        m = next(i for i in call("GET", "/food/items")[1]["items"] if i["id"] == meal)
        self.assertEqual([x["amount"] for x in m["parts"]], [1, 2, 2])
        self.assertEqual(call("PATCH", f"/food/items/{meal}", {"part_amounts": {str(pot): 0}})[0], 400)
        # potatoes alone; the part filter finds the meal too
        call("POST", "/food/entries", {"item_id": pot, "day": day})
        only = call("GET", "/food/entries", start=day, end=day, item_id=pot)[1]["total"]
        both = call("GET", "/food/entries", start=day, end=day, item_id=pot, include_meals="true")[1]["total"]
        self.assertEqual((only, both), (1, 2))
        # plan: potato meal logged whole; couscous meal partly once tofu alone is logged
        plan = {p["item"]["name"]: p for p in call("GET", "/food/plan", day=day)[1]["plan"]}
        self.assertEqual(plan["Chickpea tofu, carrots & potatoes"]["status"], "logged")
        self.assertEqual([x["amount"] for x in plan["Chickpea tofu, carrots & potatoes"]["parts"]], [1, 2, 2])
        self.assertEqual(plan["Chickpea tofu, carrots & couscous"]["status"], "open")
        call("POST", "/food/entries", {"item_id": tofu, "day": day})
        plan = {p["item"]["name"]: p for p in call("GET", "/food/plan", day=day)[1]["plan"]}
        c = plan["Chickpea tofu, carrots & couscous"]
        self.assertEqual((c["status"], [x["logged"] is not None for x in c["parts"]]), ("partly", [True, False, False]))
        call("POST", "/food/entries", {"item_id": cous, "day": day})
        self.assertEqual(call("GET", "/food/plan", day=day)[1]["plan"][1]["status"], "partly")
        call("POST", "/food/entries", {"item_id": carrots, "day": day})
        self.assertEqual(call("GET", "/food/plan", day=day)[1]["plan"][1]["status"], "logged")
        # parts rules: no nesting, not its own part
        self.assertEqual(call("PATCH", f"/food/items/{pot}", {"part_ids": [tofu]})[0], 400)
        self.assertEqual(call("PATCH", f"/food/items/{meal}", {"part_ids": [meal]})[0], 400)
        status, bowl = call("POST", "/food/items", {"name": "Potato bowl", "part_ids": [pot, cous]})
        self.assertEqual((status, [x["name"] for x in bowl["parts"]]), (201, ["Potatoes (air fryer)", "Couscous"]))
        self.assertEqual(call("POST", "/food/items", {"name": "Meal of meals", "part_ids": [meal]})[0], 400)
        for x in (tofu, pot, carrots):
            call("PATCH", f"/food/items/{x}", {"kcal": None})


class FoodUpgradeTest(unittest.TestCase):
    def test_old_database_gets_parts(self):
        """A food.db made before meals had parts: the parts are added once, edited texts are kept."""
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from ippolit.models import FoodBase, FoodItem
        from ippolit.services.food_service import _OLD_MEAL_TEXT, FoodService
        engine = create_engine("sqlite://")
        FoodBase.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        db.add(FoodItem(name="Chickpea tofu, carrots & couscous", unit="portion", sort=0,
                        components=_OLD_MEAL_TEXT["Chickpea tofu, carrots & couscous"]))
        db.add(FoodItem(name="Chickpea tofu, carrots & potatoes", unit="portion", sort=1, components="my own text"))
        db.commit()
        self.assertTrue(FoodService(db).add_default_parts())
        self.assertFalse(FoodService(db).add_default_parts())
        meals = {m.name: m for m in db.query(FoodItem).all()}
        self.assertEqual([p.part.name for p in meals["Chickpea tofu, carrots & couscous"].parts],
                         ["Chickpea tofu (oven)", "Carrots (oven)", "Couscous"])
        self.assertIsNone(meals["Chickpea tofu, carrots & couscous"].components)
        self.assertEqual(meals["Chickpea tofu, carrots & potatoes"].components, "my own text")
        self.assertEqual(len(meals), 6)
        self.assertFalse(FoodService(db).split_tofu_carrots())  # nothing to split in a new layout
        db.close()
        engine.dispose()

    def test_split_tofu_carrots(self):
        """The layout of 19 Dec: one part 'tofu & carrots' -> tofu + carrots in both meals."""
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from datetime import datetime
        from ippolit.models import FoodBase, FoodEntry, FoodItem, FoodItemPart
        from ippolit.services.food_service import FoodService
        for logged in (False, True):
            engine = create_engine("sqlite://")
            FoodBase.metadata.create_all(engine)
            db = sessionmaker(bind=engine)()
            old = FoodItem(name="Chickpea tofu & carrots (oven)", unit="portion", sort=4)
            cous = FoodItem(name="Couscous", unit="portion", sort=5)
            meal = FoodItem(name="Chickpea tofu, carrots & couscous", unit="portion", sort=0)
            db.add_all([old, cous, meal])
            db.flush()
            meal.parts = [FoodItemPart(part_id=old.id, position=0), FoodItemPart(part_id=cous.id, position=1)]
            if logged:
                db.add(FoodEntry(item_id=old.id, day=TODAY, amount=1, created_at=datetime.now(), updated_at=datetime.now()))
            db.commit()
            self.assertTrue(FoodService(db).split_tofu_carrots())
            self.assertFalse(FoodService(db).split_tofu_carrots())
            db.expire_all()
            meal = db.query(FoodItem).filter_by(name="Chickpea tofu, carrots & couscous").one()
            self.assertEqual([p.part.name for p in meal.parts], ["Chickpea tofu (oven)", "Carrots (oven)", "Couscous"])
            left = db.query(FoodItem).filter_by(name="Chickpea tofu & carrots (oven)").one_or_none()
            self.assertEqual(left is not None and not left.active, logged)  # logged: kept but hidden
            self.assertTrue(logged or left is None)
            db.close()
            engine.dispose()
    def test_count_potatoes(self):
        """Potatoes of 19 Dec (one portion = 2) -> per potato; meals get 2, entries are doubled."""
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from datetime import datetime
        from ippolit.models import FoodBase, FoodEntry, FoodItem, FoodItemPart
        from ippolit.services.food_service import _OLD_POTATO_TEXT, FoodService
        engine = create_engine("sqlite://")
        FoodBase.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        pot = FoodItem(name="Potatoes (air fryer)", unit="portion", sort=7, components=_OLD_POTATO_TEXT)
        meal = FoodItem(name="Chickpea tofu, carrots & potatoes", unit="portion", sort=1)
        db.add_all([pot, meal])
        db.flush()
        meal.parts = [FoodItemPart(part_id=pot.id, position=0, amount=1.0)]
        db.add(FoodEntry(item_id=pot.id, day=TODAY, amount=1.5, created_at=datetime.now(), updated_at=datetime.now()))
        db.commit()
        self.assertTrue(FoodService(db).count_potatoes())
        self.assertFalse(FoodService(db).count_potatoes())
        db.expire_all()
        self.assertEqual(db.get(FoodItem, pot.id).unit, "large potato")
        self.assertEqual(db.get(FoodItem, meal.id).parts[0].amount, 2.0)
        self.assertEqual(db.query(FoodEntry).one().amount, 3.0)
        self.assertFalse(FoodService(db).count_carrots())  # no carrots in this database
        db.close()
        engine.dispose()
    def test_count_carrots(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from ippolit.models import FoodBase, FoodItem, FoodItemPart
        from ippolit.services.food_service import _OLD_CARROT_TEXT, FoodService
        engine = create_engine("sqlite://")
        FoodBase.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        car = FoodItem(name="Carrots (oven)", unit="portion", sort=9, components=_OLD_CARROT_TEXT)
        m1 = FoodItem(name="Chickpea tofu, carrots & couscous", unit="portion", sort=0)
        m2 = FoodItem(name="Chickpea tofu, carrots & potatoes", unit="portion", sort=1)
        db.add_all([car, m1, m2])
        db.flush()
        m1.parts = [FoodItemPart(part_id=car.id, position=0, amount=1.0)]
        m2.parts = [FoodItemPart(part_id=car.id, position=0, amount=1.0)]
        db.commit()
        self.assertTrue(FoodService(db).count_carrots())
        self.assertFalse(FoodService(db).count_carrots())
        db.expire_all()
        self.assertEqual(db.get(FoodItem, car.id).unit, "carrot")
        self.assertEqual([db.get(FoodItem, m.id).parts[0].amount for m in (m1, m2)], [2.0, 2.0])
        db.close()
        engine.dispose()


class SymptomsApiTest(unittest.TestCase):
    def test_log_with_times(self):
        st, e = call("POST", "/symptoms/entries", {"name": "Headache", "day": D(-1), "time": "14:00",
                                                    "end_time": "17:30", "severity": 6, "notes": "after screen time"})
        self.assertEqual(st, 201, e)
        self.assertEqual((e["day"], e["time"], e["end_day"], e["end_time"]), (D(-1), "14:00", D(-1), "17:30"))
        self.assertEqual((e["duration_min"], e["ongoing"], e["severity"]), (210, False, 6))
        # an end time before the start time ends on the next day
        st, e = call("POST", "/symptoms/entries", {"name": "nausea", "day": D(-2), "time": "23:00", "end_time": "1:15"})
        self.assertEqual((st, e["end_day"], e["end_time"], e["duration_min"]), (201, D(-1), "01:15", 135))
        # without a day: now, still going on; the name takes the spelling already in use
        st, e = call("POST", "/symptoms/entries", {"name": "  headache ", "severity": 3})
        self.assertEqual(st, 201, e)
        self.assertEqual((e["name"], e["day"], e["ongoing"], e["end_day"]), ("Headache", date.today().isoformat(), True, None))
        self.assertRegex(e["time"], r"^\d\d:\d\d$")
        # end it later with a time only, then make it ongoing again
        later = min(datetime.now() + timedelta(minutes=1), datetime.combine(date.today(), datetime.max.time()))
        st, e2 = call("PATCH", f"/symptoms/entries/{e['id']}", {"end_time": later.strftime("%H:%M")})
        self.assertEqual((st, e2["ongoing"], e2["end_day"]), (200, False, date.today().isoformat()), e2)
        st, e2 = call("PATCH", f"/symptoms/entries/{e['id']}", {"end_day": None, "end_time": None})
        self.assertEqual((st, e2["ongoing"]), (200, True))
        # names, most used first
        st, names = call("GET", "/symptoms/names")
        pairs = [(n["name"], n["count"]) for n in names["names"]]
        self.assertEqual(pairs[0], ("Headache", 2))
        self.assertIn(("nausea", 1), pairs)

    def test_filters(self):
        call("POST", "/symptoms/entries", {"name": "Cold", "day": D(-10), "end_day": D(-6), "notes": "sore throat"})
        call("POST", "/symptoms/entries", {"name": "Back pain", "day": D(-20), "time": "08:00", "end_time": "09:00"})
        st, r = call("GET", "/symptoms/entries", start=D(-7), end=D(-7))  # inside the cold's days
        self.assertIn("Cold", [e["name"] for e in r["entries"]])
        self.assertNotIn("Back pain", [e["name"] for e in r["entries"]])
        st, r = call("GET", "/symptoms/entries", q="throat")
        self.assertEqual([e["name"] for e in r["entries"]], ["Cold"])
        st, r = call("GET", "/symptoms/entries", name="back PAIN")
        self.assertEqual([e["day"] for e in r["entries"]], [D(-20)])
        st, r = call("GET", "/symptoms/entries", ongoing_only="true")
        self.assertTrue(all(e["ongoing"] for e in r["entries"]))

    def test_bad_requests_and_delete(self):
        for body in ({"name": ""}, {"name": "x", "time": "25:00"}, {"name": "x", "severity": 11},
                     {"name": "x", "day": D(-1), "end_day": D(-2)},
                     {"name": "x", "day": D(-1), "time": "10:00", "end_day": D(-1), "end_time": "09:00"}):
            st, r = call("POST", "/symptoms/entries", body)
            self.assertIn(st, (400, 422), body)
        st, e = call("POST", "/symptoms/entries", {"name": "Dizzy", "day": D(-3), "time": "10:00"})
        st, r = call("PATCH", f"/symptoms/entries/{e['id']}", {"end_day": D(-4)})
        self.assertEqual(st, 400)
        self.assertEqual(call("GET", f"/symptoms/entries/{e['id']}")[1]["end_day"], None)  # unchanged
        self.assertEqual(call("DELETE", f"/symptoms/entries/{e['id']}")[0], 204)
        self.assertEqual(call("GET", f"/symptoms/entries/{e['id']}")[0], 404)


class CaffeineCurveTest(unittest.TestCase):
    """The modelled caffeine level, built from the food diary only."""

    @classmethod
    def setUpClass(cls):
        from ippolit.models import DataKind
        from ippolit.services.entry_service import EntryService
        with db_manager.session_factory() as db:  # a food only records caffeine when the variable exists
            if EntryService(db).get_data_type_by_name("caffeine") is None:
                EntryService(db).create_data_type("caffeine", DataKind.ARRAY, unit="mg")
        items = call("GET", "/food/items")[1]["items"]
        cls.latte = next(i for i in items if i["name"] == "Huel Black: Caffè Latte")

    def test_curve_follows_the_logged_doses(self):
        day = D(-80)
        ok, entry = call("POST", "/food/entries",
                         {"item_id": self.latte["id"], "day": day, "time": "08:00"})
        self.assertTrue(ok, entry)
        try:
            ok, data = call("GET", f"/caffeine/curve?start={day}&end={day}&step_min=30")
            self.assertTrue(ok, data)
            self.assertEqual(len(data["doses"]), 1)
            self.assertEqual(data["doses"][0]["mg"], 95.0)
            self.assertEqual(data["without_time"], 0)
            times = [datetime.fromisoformat(t) for t in data["timestamps"]]
            level = dict(zip(times, data["values"]))
            before = level[datetime.combine(date.fromisoformat(day), dtime(7, 0))]
            peak = level[datetime.combine(date.fromisoformat(day), dtime(9, 0))]
            later = level[datetime.combine(date.fromisoformat(day), dtime(16, 0))]
            # The band: a fast and a slow half-life around the assumed one, at every step
            band = data["band"]
            self.assertEqual((band["fast_half_life_h"], band["slow_half_life_h"]), (3.0, 8.0))
            self.assertEqual(len(band["low"]), len(data["values"]))
            self.assertTrue(all(lo <= v <= hi for lo, v, hi in zip(band["low"], data["values"], band["high"])))
            i = times.index(datetime.combine(date.fromisoformat(day), dtime(22, 0)))
            self.assertGreater(band["high"][i], 2 * band["low"][i])   # the evening is where it matters
            self.assertEqual(before, 0.0)                 # nothing before the first dose
            self.assertGreater(peak, 1.0)                 # ~2 mg/l after a 95 mg dose
            self.assertLess(later, peak)                  # and it falls again
            self.assertAlmostEqual(peak, data["peak"], places=3)
        finally:
            call("DELETE", f"/food/entries/{entry['id']}")

    def test_a_shorter_half_life_leaves_less(self):
        day = D(-81)
        ok, entry = call("POST", "/food/entries",
                         {"item_id": self.latte["id"], "day": day, "time": "08:00"})
        self.assertTrue(ok, entry)
        try:
            evening = f"{day}T22:00"
            slow = call("GET", f"/caffeine/level?at={evening}&half_life_h=9")[1]["mg_per_l"]
            fast = call("GET", f"/caffeine/level?at={evening}&half_life_h=2")[1]["mg_per_l"]
            self.assertGreater(slow, fast)
        finally:
            call("DELETE", f"/food/entries/{entry['id']}")

    def test_entry_without_a_time_is_counted_not_guessed(self):
        day = D(-82)
        ok, entry = call("POST", "/food/entries", {"item_id": self.latte["id"], "day": day})
        self.assertTrue(ok, entry)
        try:
            ok, data = call("GET", f"/caffeine/curve?start={day}&end={day}")
            self.assertTrue(ok, data)
            self.assertEqual(data["doses"], [])
            self.assertEqual(data["without_time"], 1)
            self.assertEqual(max(data["values"]), 0.0)
        finally:
            call("DELETE", f"/food/entries/{entry['id']}")


class FoodFluidsTest(unittest.TestCase):
    """Logged drinks become the daily water_litres and fluid_litres of the main database."""

    def litres(self, name, day):
        st, body = call("GET", f"/export/variable/{name}/{day}/{day}")
        if st != 200:
            return None  # the variable does not exist (yet)
        values = [r["value"] for r in body["data"] if r.get("value") is not None]
        return values[0] if values else None

    def both(self, day):
        return self.litres("water_litres", day), self.litres("fluid_litres", day)

    def test_refills_and_other_drinks_per_day(self):
        before, first, later = D(-42), D(-41), D(-40)
        st, water = call("POST", "/food/items", {"name": "Test refill", "unit": "refill", "fluid_ml": 690, "water": True})
        self.assertEqual((st, water["fluid_ml"], water["water"]), (201, 690, True))
        st, mate = call("POST", "/food/items", {"name": "Test mate", "unit": "bottle", "fluid_ml": 500})
        self.assertEqual((mate["fluid_ml"], mate["water"]), (500, False))
        # a drink before any water was logged: water is not tracked yet, so no total either
        st, early = call("POST", "/food/entries", {"item_id": mate["id"], "day": before})
        self.assertEqual((early["fluid_ml"], self.both(before)), (500, (None, None)))
        st, w = call("POST", "/food/entries", {"item_id": water["id"], "day": first, "amount": 2})
        self.assertEqual((w["fluid_ml"], w["water"]), (1380, True))
        self.assertEqual(self.both(first), (1.38, 1.38))
        st, m = call("POST", "/food/entries", {"item_id": mate["id"], "day": first})
        self.assertEqual(self.both(first), (1.38, 1.88))
        # a later day with another drink only: fluids known, water missing (not 0)
        st, m2 = call("POST", "/food/entries", {"item_id": mate["id"], "day": later, "amount": 0.66})
        self.assertEqual(self.both(later), (None, 0.33))
        self.assertEqual(self.both(before), (None, None))
        # edits follow: amount, the food's volume, the day
        call("PATCH", f"/food/entries/{w['id']}", {"amount": 3})
        self.assertEqual(self.both(first), (2.07, 2.57))
        call("PATCH", f"/food/items/{water['id']}", {"fluid_ml": 700})
        self.assertEqual(self.both(first), (2.1, 2.6))
        call("PATCH", f"/food/entries/{m['id']}", {"day": later})
        self.assertEqual((self.both(first), self.both(later)), ((2.1, 2.1), (None, 0.83)))
        # without the water entry nothing is left of the values
        for e in (w, m, m2, early):
            self.assertEqual(call("DELETE", f"/food/entries/{e['id']}")[0], 204)
        self.assertEqual((self.both(first), self.both(later)), ((None, None), (None, None)))
        for it in (water, mate):
            call("PATCH", f"/food/items/{it['id']}", {"active": False})


class FoodCaffeineTest(unittest.TestCase):
    """Logging a food with caffeine (the Caffè Latte: 95 mg) adds it to the daily caffeine counter."""

    @classmethod
    def setUpClass(cls):
        from ippolit.models import DataKind
        from ippolit.services.entry_service import EntryService as DataTypeService
        with db_manager.session_factory() as db:
            if DataTypeService(db).get_data_type_by_name("caffeine") is None:
                DataTypeService(db).create_data_type("caffeine", DataKind.ARRAY, unit="mg")
        items = call("GET", "/food/items")[1]["items"]
        cls.latte = next(i for i in items if i["name"] == "Huel Black: Caffè Latte")
        cls.choc = next(i for i in items if i["name"] == "Huel Black: Chocolate")

    def caffeine(self, day):
        rows = call("GET", f"/export/variable/caffeine/{day}/{day}")[1]["data"]
        return [r["value"] for r in rows if r.get("value") is not None]

    def test_latte_has_95_mg(self):
        self.assertEqual((self.latte["caffeine_mg"], self.choc["caffeine_mg"]), (95, None))

    def test_log_edit_delete_keep_counter_in_step(self):
        day, other = D(-30), D(-31)
        from ippolit.services.entry_service import ArrayEntryService, EntryService
        with db_manager.session_factory() as db:  # a value tapped by hand
            ArrayEntryService(db).create_or_update_entry(EntryService(db).get_data_type_by_name("caffeine").id,
                                                         date.fromisoformat(day), [100.0])
        before = self.caffeine(day)
        self.assertEqual(before, [100.0])
        st, e = call("POST", "/food/entries", {"item_id": self.latte["id"], "day": day, "time": "08:00"})
        self.assertEqual((st, e["caffeine_mg"]), (201, 95))
        self.assertEqual(self.caffeine(day), before + [95])
        st, e = call("PATCH", f"/food/entries/{e['id']}", {"amount": 2})
        self.assertEqual((e["caffeine_mg"], self.caffeine(day)), (190, before + [190]))
        st, e = call("PATCH", f"/food/entries/{e['id']}", {"day": other})
        self.assertEqual((self.caffeine(day), self.caffeine(other)), (before, [190]))
        st, e = call("PATCH", f"/food/entries/{e['id']}", {"notes": "no recount"})
        self.assertEqual(self.caffeine(other), [190])
        self.assertEqual(call("DELETE", f"/food/entries/{e['id']}")[0], 204)
        self.assertEqual(self.caffeine(other), [])
        st, c = call("POST", "/food/entries", {"item_id": self.choc["id"], "day": day})
        self.assertEqual((c["caffeine_mg"], self.caffeine(day)), (None, before))
        # switching the drink to the latte counts it
        st, c = call("PATCH", f"/food/entries/{c['id']}", {"item_id": self.latte["id"]})
        self.assertEqual((c["caffeine_mg"], self.caffeine(day)), (95, before + [95]))

    def test_value_removed_by_hand_is_no_error(self):
        day = D(-32)
        st, e = call("POST", "/food/entries", {"item_id": self.latte["id"], "day": day})
        from ippolit.services.entry_service import ArrayEntryService, EntryService as DataTypeService
        with db_manager.session_factory() as db:
            ArrayEntryService(db).delete_entry(DataTypeService(db).get_data_type_by_name("caffeine").id, date.fromisoformat(day))
        self.assertEqual(call("DELETE", f"/food/entries/{e['id']}")[0], 204)

    def test_caffeine_per_food_is_editable(self):
        st, it = call("POST", "/food/items", {"name": "Espresso", "unit": "cup", "caffeine_mg": 64})
        self.assertEqual((st, it["caffeine_mg"]), (201, 64))
        st, it = call("PATCH", f"/food/items/{it['id']}", {"caffeine_mg": 70})
        self.assertEqual(it["caffeine_mg"], 70)
        st, e = call("POST", "/food/entries", {"item_id": it["id"], "day": D(-33), "amount": 2})
        self.assertEqual((e["caffeine_mg"], self.caffeine(D(-33))), (140, [140]))

    def test_old_database_gets_the_column_and_95_mg(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker
        from ippolit.database import DatabaseManager
        from ippolit.models import FoodBase, FoodItem
        from ippolit.services.food_service import FoodService
        path = f"{TMP}/old_food.db"
        engine = create_engine(f"sqlite:///{path}")
        with engine.begin() as c:
            c.execute(text("CREATE TABLE food_items (id INTEGER PRIMARY KEY, name VARCHAR(100) UNIQUE NOT NULL, "
                           "components TEXT, manufacturers TEXT, unit VARCHAR(30) NOT NULL, kcal FLOAT, protein_g FLOAT, "
                           "active BOOLEAN NOT NULL, sort INTEGER NOT NULL)"))
            c.execute(text("INSERT INTO food_items (name, unit, active, sort) VALUES ('Huel Black: Caffè Latte', 'drink', 1, 0)"))
        manager = DatabaseManager(f"sqlite:///{path}", metadata=FoodBase.metadata)
        manager.create_tables()
        self.assertIn("food_items.caffeine_mg", manager.add_missing_columns())
        with manager.session_factory() as db:
            self.assertTrue(FoodService(db).set_default_caffeine())
            self.assertFalse(FoodService(db).set_default_caffeine())
            self.assertEqual(db.query(FoodItem).one().caffeine_mg, 95)


class ZeroFillTest(unittest.TestCase):
    """Zero-able values get 0 on days with something logged by hand, from their first day on."""

    def setUp(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from ippolit.models import Base, DataKind, DataType
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.t = {}
        for name, kind in (("caffeine", DataKind.ARRAY), ("shit_count", DataKind.SCALAR), ("pushups", DataKind.ARRAY),
                           ("shower", DataKind.BOOLEAN), ("steps", DataKind.SCALAR), ("zp", DataKind.SCALAR)):
            dt = DataType(name=name, data_kind=kind)
            self.db.add(dt)
            self.db.flush()
            self.t[name] = dt.id
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def scalar(self, name, d, v):
        from ippolit.models import ScalarEntry
        self.db.add(ScalarEntry(data_type_id=self.t[name], date=d, value=v))
        self.db.commit()

    def array(self, name, d, values):
        from ippolit.models import ArrayEntry, ArrayEntryValue
        e = ArrayEntry(data_type_id=self.t[name], date=d)
        self.db.add(e)
        self.db.flush()
        for i, v in enumerate(values):
            self.db.add(ArrayEntryValue(array_entry_id=e.id, value=v, position=i))
        self.db.commit()

    def test_fill(self):
        from ippolit.models import ArrayEntry, ScalarEntry, TaskEntry
        from ippolit.services.zero_fill_service import ZeroFillService
        d = lambda n: date(2026, 12, 1) + timedelta(days=n)  # noqa: E731
        self.array("caffeine", d(0), [95])        # caffeine starts on day 0
        self.scalar("shit_count", d(2), 1)       # shit_count starts on day 2
        self.scalar("zp", d(1), 1)               # day 1: tracked (zp by hand)
        self.db.add(TaskEntry(data_type_id=self.t["shower"], date=d(3), completed=True))  # day 3: tracked
        self.db.add(TaskEntry(data_type_id=self.t["shower"], date=d(4), completed=False))  # not done: not tracked
        self.scalar("steps", d(5), 5000)         # automatic only: not tracked
        self.scalar("shit_count", d(6), None)    # an empty row (layout) ...
        self.array("caffeine", d(6), [100])      # ... on a tracked day
        self.db.commit()
        svc = ZeroFillService(self.db)
        dry = svc.fill(d(0), d(10), ["caffeine", "shit_count", "pushups"], dry_run=True)
        self.assertEqual(dry, {"caffeine": [d(1), d(2), d(3)], "shit_count": [d(3), d(6)]})  # pushups: never used
        self.assertEqual(self.db.query(ScalarEntry).filter(ScalarEntry.value == 0).count(), 0)  # dry run wrote nothing
        self.assertEqual(svc.fill(d(0), d(10), ["caffeine", "shit_count", "pushups"]), dry)
        caff = {e.date: [v.value for v in e.values] for e in self.db.query(ArrayEntry).filter(
            ArrayEntry.data_type_id == self.t["caffeine"])}
        self.assertEqual(caff, {d(0): [95], d(1): [0], d(2): [0], d(3): [0], d(6): [100]})
        shit = {e.date: e.value for e in self.db.query(ScalarEntry).filter(ScalarEntry.data_type_id == self.t["shit_count"])}
        self.assertEqual(shit, {d(2): 1, d(3): 0, d(6): 0})
        self.assertEqual(svc.fill(d(0), d(10), ["caffeine", "shit_count"]), {})  # nothing left to do

    def test_fill_due_waits_for_the_day_to_end(self):
        from ippolit.services.zero_fill_service import ZeroFillService
        self.array("caffeine", date(2026, 12, 1), [95])
        self.scalar("zp", date(2026, 12, 19), 1)
        self.scalar("zp", date(2026, 12, 20), 1)
        svc = ZeroFillService(self.db)
        # 02:00 on the 21st: the 20th is not over (day starts 04:00) -> only the 19th
        self.assertEqual(svc.fill_due(datetime(2026, 12, 21, 2, 0), dry_run=True), {"caffeine": [date(2026, 12, 19)]})
        self.assertEqual(svc.fill_due(datetime(2026, 12, 21, 5, 0), dry_run=True),
                         {"caffeine": [date(2026, 12, 19), date(2026, 12, 20)]})


class FoodPlanVariantTest(unittest.TestCase):
    def test_curry_version_counts_as_the_potato_meal(self):
        from ippolit.services.food_service import POTATO_CURRY_MEAL
        items = {i["name"]: i for i in call("GET", "/food/items")[1]["items"]}
        parts = [items["Chickpea tofu (oven)"]["id"], items["Carrots (oven)"]["id"], items["Potatoes (air fryer)"]["id"]]
        st, curry = call("POST", "/food/items", {"name": POTATO_CURRY_MEAL, "part_ids": parts,
                                                 "part_amounts": {str(parts[1]): 2, str(parts[2]): 2}})
        self.assertEqual(st, 201, curry)
        monday = TODAY - timedelta(days=TODAY.weekday()) - timedelta(days=63)  # a Monday no other test uses
        call("POST", "/food/entries", {"item_id": curry["id"], "day": monday.isoformat(), "time": "19:00"})
        plan = call("GET", "/food/plan", day=monday.isoformat())[1]
        potato = plan["plan"][2]
        self.assertEqual((potato["item"]["name"], potato["status"], potato["logged"]["name"]),
                         ("Chickpea tofu, carrots & potatoes", "logged", POTATO_CURRY_MEAL))
        self.assertEqual(plan["plan"][1]["status"], "open")  # the couscous meal is not taken by it


if __name__ == "__main__":
    unittest.main()


class LaundryManualRunsTest(unittest.TestCase):
    """Runs the user records by hand, and the rule that only watched days count as 0 runs."""

    # Days in the past, far from the other tests' data. Each test uses its own, because they
    # all write into the one laundry database and run in alphabetical order.
    DAY = date(2026, 6, 15)
    DAY_UNWATCHED = date(2026, 6, 25)
    DAY_WATCHED = date(2026, 7, 5)
    DAY_FULL = date(2026, 7, 15)

    @classmethod
    def setUpClass(cls):
        from ippolit.database import laundry_db_manager
        laundry_db_manager.create_tables()

    @staticmethod
    def daily_value(name, day):
        """The value of a daily variable in the main database, None if not recorded."""
        from ippolit.services import EntryService, ScalarEntryService
        with db_manager.session_factory() as db:
            data_type = EntryService(db).get_data_type_by_name(name)
            if data_type is None:
                return None
            entry = ScalarEntryService(db).get_entry(data_type.id, day)
            return None if entry is None else entry.value

    def add_runs(self, device, day, count):
        status, answer = call("POST", "/laundry/runs/manual",
                              {"device": device, "day": day.isoformat(), "count": count})
        self.assertEqual(status, 201, answer)
        return answer

    def test_manual_runs_are_counted_as_daily_values(self):
        answer = self.add_runs("washer", self.DAY, 3)
        self.assertEqual(answer["added"], 3)
        status, body = call("GET", "/laundry/runs")
        self.assertEqual(status, 200)
        runs = [r for r in body["runs"] if r["started_at"][:10] == self.DAY.isoformat()]
        self.assertEqual(len(runs), 3)
        self.assertTrue(all(r["manual"] for r in runs))
        self.assertTrue(all(r["energy_kwh"] is None for r in runs))
        self.assertEqual(self.daily_value("washer_runs", self.DAY), 3.0)

    def test_a_day_nobody_watched_is_not_zero(self):
        """The point of the whole thing: Miele being unreachable is not "no laundry ran"."""
        day = self.DAY_UNWATCHED
        self.add_runs("washer", day, 1)
        # the washer ran that day, the dryer did not, and nobody watched: the dryer stays unknown
        self.assertIsNone(self.daily_value("dryer_runs", day))
        self.assertIsNone(self.daily_value("washer_runs", day + timedelta(days=1)))

    def test_a_watched_day_without_runs_is_zero(self):
        from ippolit.collectors import miele
        from ippolit.database import laundry_db_manager
        from ippolit.models import LaundryWatch
        self.add_runs("washer", self.DAY_WATCHED, 1)      # gives the range a first day
        watched = self.DAY_WATCHED + timedelta(days=2)
        with laundry_db_manager.session_factory() as db:
            if db.get(LaundryWatch, watched) is None:
                db.add(LaundryWatch(day=watched, seconds=13 * 3600))
                db.commit()
        miele.write_daily()
        self.assertEqual(self.daily_value("washer_runs", watched), 0.0)
        self.assertEqual(self.daily_value("dryer_runs", watched), 0.0)

    def test_watched_enough_needs_half_of_the_day_so_far(self):
        from ippolit.collectors import miele
        day = date(2026, 6, 20)
        start = miele._local_day_start(day)
        # a whole day in the past: 12 hours are needed
        whole = start + timedelta(days=1)
        self.assertFalse(miele.watched_enough(day, 11 * 3600, whole))
        self.assertTrue(miele.watched_enough(day, 12 * 3600, whole))
        # six hours into the day: three are enough, one is not
        self.assertTrue(miele.watched_enough(day, 3 * 3600, start + timedelta(hours=6)))
        self.assertFalse(miele.watched_enough(day, 3600, start + timedelta(hours=6)))
        # the first minutes of a day never count, so a short connection writes no 0
        self.assertFalse(miele.watched_enough(day, 60, start + timedelta(minutes=10)))

    def test_too_many_runs_a_day_are_refused(self):
        day = self.DAY_FULL
        self.add_runs("dryer", day, 12)
        status, _ = call("POST", "/laundry/runs/manual",
                         {"device": "dryer", "day": day.isoformat(), "count": 1})
        self.assertEqual(status, 400)

    def test_an_unknown_machine_is_refused(self):
        status, _ = call("POST", "/laundry/runs/manual",
                         {"device": "dishwasher", "day": self.DAY.isoformat(), "count": 1})
        self.assertEqual(status, 422)


def _miele_device(kind, status, status_text, remaining=None, program="Cottons", phase="Main wash"):
    """A machine as the Miele API (or miele.local_device) describes it."""
    return {"ident": {"type": {"value_raw": kind, "value_localized": ""},
                      "deviceIdentLabel": {"techType": "TEST"}},
            "state": {"status": {"value_raw": status, "value_localized": status_text},
                      "ProgramID": {"value_raw": 1, "value_localized": program},
                      "programPhase": {"value_raw": 2, "value_localized": phase},
                      "remainingTime": remaining, "signalDoor": False}}


class LaundryEstimatedEndTest(unittest.TestCase):
    """The estimated end of a running program: the reported remaining time, counted from the report."""

    RECEIVED = datetime(2026, 12, 25, 15, 15, 30, 123456)  # naive UTC, as miele.current keeps it

    def setUp(self):
        from ippolit.collectors import miele
        self.miele = miele
        self.saved = dict(miele.current)
        miele.current.clear()

    def tearDown(self):
        self.miele.current.clear()
        self.miele.current.update(self.saved)

    def test_running_program_ends_after_the_remaining_time(self):
        end = self.miele.estimated_end(self.miele.RUNNING, 25 * 60, self.RECEIVED)
        self.assertIsNotNone(end.utcoffset())  # aware, in the local zone
        self.assertEqual(end.utcoffset(), end.astimezone().utcoffset())
        self.assertEqual(end.astimezone(timezone.utc).replace(tzinfo=None),
                         datetime(2026, 12, 25, 15, 40, 30))  # whole seconds
        # rinse hold counts down too
        self.assertIsNotNone(self.miele.estimated_end(self.miele.RINSE_HOLD, 60, self.RECEIVED))

    def test_no_end_unless_running_with_time_left(self):
        for status, remaining in [(self.miele.RUNNING, None), (self.miele.RUNNING, 0),
                                  (self.miele.PAUSE, 600), (self.miele.END_PROGRAMMED, 600),
                                  (1, 600), (self.miele.NOT_CONNECTED, 600), (None, 600)]:
            self.assertIsNone(self.miele.estimated_end(status, remaining, self.RECEIVED), (status, remaining))

    def test_counted_from_the_report_not_from_now(self):
        old = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2)
        end = self.miele.estimated_end(self.miele.RUNNING, 30 * 60, old)
        self.assertLess(end, datetime.now(timezone.utc))  # in the past, not moved along
        self.assertTrue(self.miele.report_is_stale(old))
        self.assertFalse(self.miele.report_is_stale(old, now=old + timedelta(minutes=4)))
        self.assertTrue(self.miele.report_is_stale(old, now=old + timedelta(minutes=6)))

    def test_devices_endpoint(self):
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        self.miele.current["w"] = {"received_at": now - timedelta(seconds=40),
                                   "device": _miele_device(1, 5, "In use", [1, 5])}
        self.miele.current["d"] = {"received_at": now - timedelta(minutes=20),
                                   "device": _miele_device(2, 1, "Off", None, "Minimum iron", "Anti-crease")}
        status, body = call("GET", "/laundry/devices")
        self.assertEqual(status, 200)
        devices = {d["device"]: d for d in body["devices"]}
        washer, dryer = devices["washer"], devices["dryer"]
        self.assertEqual(washer["remaining_minutes"], 65)
        end = datetime.fromisoformat(washer["estimated_end"])
        self.assertIsNotNone(end.utcoffset())  # ISO with the local UTC offset
        expected = (now - timedelta(seconds=40) + timedelta(minutes=65)).replace(microsecond=0)
        self.assertEqual(end.astimezone(timezone.utc).replace(tzinfo=None), expected)
        self.assertFalse(washer["stale"])
        self.assertIsNone(dryer["estimated_end"])
        self.assertTrue(dryer["stale"])


class FakeAppliance:
    """A stand-in Miele appliance: the commissioning gate and one signed, encrypted read."""

    def __init__(self, group_key: bytes = b""):
        self.group_key = group_key
        self.commissioned = None      # the body of the commissioning PUT
        self.pairing_headers = None
        self.wifi = None              # the body of the WiFi PUT
        self.resources = {}           # path -> answer; other paths get devices_body
        self.devices_body = {"000160000000": {"Ident": {"DeviceName": "Washer"}}}

    def __enter__(self):
        import binascii
        import hashlib
        import hmac
        import http.server
        import threading
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def reply(self, code, body=b"", headers=None):
                self.send_response(code)
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_PUT(self):
                if self.path == "/WLAN/":
                    length = int(self.headers.get("Content-Length") or 0)
                    fake.wifi = json.loads(self.rfile.read(length) or b"{}")
                    return self.reply(200)
                if self.path != "/Security/Commissioning/":
                    return self.reply(404)
                if "Pairing" not in (self.headers.get("Authorization") or ""):
                    return self.reply(404)      # hidden without the pairing header
                length = int(self.headers.get("Content-Length") or 0)
                fake.commissioned = json.loads(self.rfile.read(length) or b"{}")
                fake.pairing_headers = dict(self.headers)
                fake.group_key = binascii.a2b_hex(fake.commissioned["GroupKey"])
                return self.reply(200)

            def do_GET(self):
                auth = self.headers.get("Authorization") or ""
                if not auth.startswith("MieleH256 ") or not fake.group_key:
                    return self.reply(404)
                group_id = binascii.a2b_hex(auth.split(" ", 1)[1].split(":")[0])
                canonical = (f"GET\n{self.headers.get('Host')}/{self.path.lstrip('/')}\n"
                             f"\napplication/vnd.miele.v1+json\n{self.headers.get('Date')}\n")
                digest = hmac.new(fake.group_key, canonical.encode(), hashlib.sha256).digest()
                if auth.split(":", 1)[1] != digest.hex().upper():
                    return self.reply(401)      # the signature does not match
                plain = json.dumps(fake.resources.get(self.path, fake.devices_body)).encode()
                plain += b"\x20" * (-len(plain) % 16)
                key, iv = fake.group_key[:len(fake.group_key) // 2], digest[:16]
                encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
                body = encryptor.update(plain) + encryptor.finalize()
                return self.reply(200, body, {
                    "X-Signature": f"MieleH256 {group_id.hex().upper()}:{digest.hex().upper()}",
                    "Content-Type": "application/vnd.miele.v1+json"})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.host = f"127.0.0.1:{self.server.server_port}"
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()


class MieleLocalTest(unittest.TestCase):
    """Signing, commissioning and a signed read against a stand-in appliance."""

    def setUp(self):
        from ippolit.collectors import miele_local
        self.miele_local = miele_local
        self.keys_path = Path(TMP) / f"miele_local_{self.id().rsplit('.', 1)[-1]}.json"
        os.environ["IPPOLIT_MIELE_LOCAL_KEYS"] = str(self.keys_path)

    def tearDown(self):
        os.environ.pop("IPPOLIT_MIELE_LOCAL_KEYS", None)

    def test_generated_keys_have_the_shape_the_appliance_wants(self):
        group_id, group_key = self.miele_local.generate_keys()
        self.assertEqual((len(group_id), len(group_key)), (16, 128))
        self.assertEqual((group_id.upper(), group_key.upper()), (group_id, group_key))
        self.assertTrue(self.miele_local.keys_valid(group_id, group_key))

    def test_malformed_keys_are_refused(self):
        for group_id, group_key in (("TOOSHORT", "A" * 128), ("A" * 16, "B" * 127),
                                    ("A" * 16, "Z" * 128), ("", "")):
            self.assertFalse(self.miele_local.keys_valid(group_id, group_key))

    def test_signature_follows_the_documented_shape(self):
        import binascii
        import hashlib
        import hmac
        group_id, group_key = "AABBCCDDEEFF0011", "11" * 64
        gid, gkey = binascii.a2b_hex(group_id), binascii.a2b_hex(group_key)
        date = "Sun, 20 Dec 2026 14:00:00 GMT"
        header, iv = self.miele_local.sign("GET", "1.2.3.4", "/Devices/", date, gid, gkey)
        canonical = (f"GET\n1.2.3.4/Devices/\n\napplication/vnd.miele.v1+json\n{date}\n").encode()
        digest = hmac.new(gkey, canonical, hashlib.sha256).digest()
        self.assertEqual(header, f"MieleH256 {group_id}:{digest.hex().upper()}")
        self.assertEqual(iv, digest[:16])
        self.assertEqual(len(iv), 16)

    def test_commissioning_sends_the_right_body_and_then_reads(self):
        with FakeAppliance() as appliance:
            group_id, group_key = self.miele_local.generate_keys()
            status = self.miele_local.commission(appliance.host, group_id, group_key)
            self.assertEqual(status, 200)
            # exact field names matter: GroupID with a capital D, not GroupId
            self.assertEqual(appliance.commissioned, {"GroupKey": group_key, "GroupID": group_id})
            self.assertIn("Pairing", appliance.pairing_headers["Authorization"])
            answer = self.miele_local.get(appliance.host, "/Devices/", group_id, group_key)
            self.assertEqual(answer, appliance.devices_body)

    def test_malformed_keys_are_never_sent(self):
        with FakeAppliance() as appliance:
            with self.assertRaises(self.miele_local.MieleLocalError):
                self.miele_local.commission(appliance.host, "SHORT", "A" * 128)
            self.assertIsNone(appliance.commissioned)   # nothing reached the appliance

    def test_an_appliance_not_in_registration_mode_says_so(self):
        """Without the pairing header the appliance answers 404; the error has to explain it."""
        with FakeAppliance() as appliance:
            group_id, group_key = self.miele_local.generate_keys()
            original = self.miele_local.PAIRING_AUTH
            self.miele_local.PAIRING_AUTH = "Nothing"      # as if the gate were shut
            try:
                with self.assertRaises(self.miele_local.MieleLocalError) as caught:
                    self.miele_local.commission(appliance.host, group_id, group_key)
            finally:
                self.miele_local.PAIRING_AUTH = original
            self.assertIn("registration mode", str(caught.exception))

    def test_wrong_keys_are_reported_as_such(self):
        with FakeAppliance() as appliance:
            group_id, group_key = self.miele_local.generate_keys()
            self.miele_local.commission(appliance.host, group_id, group_key)
            other_id, other_key = self.miele_local.generate_keys()
            with self.assertRaises(self.miele_local.MieleLocalError):
                self.miele_local.get(appliance.host, "/Devices/", other_id, other_key)

    def test_keys_are_saved_only_readable_by_the_user(self):
        data = {"group_id": "A" * 16, "group_key": "B" * 128, "appliances": {}}
        path = self.miele_local.save_keys(data)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.miele_local.load_keys()["group_id"], "A" * 16)

    def test_without_keys_it_says_what_to_run(self):
        with self.assertRaises(self.miele_local.MieleLocalError) as caught:
            self.miele_local.load_keys()
        self.assertIn("commission", str(caught.exception))

    def test_setup_network_flow_sends_keys_then_wifi(self):
        """On the setup network https is tried first; the stand-in only speaks http, so this
        also covers the fall-back."""
        with FakeAppliance() as appliance:
            group_id, group_key = self.miele_local.generate_keys()
            self.assertEqual(self.miele_local.commission(appliance.host, group_id, group_key,
                                                         https_first=True), 200)
            self.assertEqual(self.miele_local.push_wifi(appliance.host, "HomeNet", "pass word"), 200)
            self.assertEqual(appliance.wifi, {"SSID": "HomeNet", "Sec": "WPA2", "Key": "pass word"})
            self.assertEqual(appliance.commissioned["GroupID"], group_id)


class LaundryLocalTest(unittest.TestCase):
    """Runs recorded from the appliance itself, over the local network."""

    FAB = "000999000111"

    @classmethod
    def setUpClass(cls):
        from ippolit.database import laundry_db_manager
        laundry_db_manager.create_tables()

    def setUp(self):
        from ippolit.collectors import miele, miele_local
        self.miele, self.miele_local = miele, miele_local
        self.keys_path = Path(TMP) / f"miele_local_{self.id().rsplit('.', 1)[-1]}.json"
        os.environ["IPPOLIT_MIELE_LOCAL_KEYS"] = str(self.keys_path)
        miele._local_idents.clear()
        miele._local_searched.clear()
        miele.local_seen.clear()

    def tearDown(self):
        os.environ.pop("IPPOLIT_MIELE_LOCAL_KEYS", None)

    def runs(self, device_id):
        from ippolit.database import laundry_db_manager
        from ippolit.models import LaundryRun
        with laundry_db_manager.session_factory() as db:
            return [(r.device, r.program, r.started_at, r.ended_at, r.end_status, r.finished)
                    for r in db.query(LaundryRun).filter(LaundryRun.device_id == device_id)
                    .order_by(LaundryRun.started_at)]

    @staticmethod
    def state(status, program=0, elapsed=(0, 0), remaining=(0, 0)):
        return {"Status": status, "ProgramID": program, "ProgramType": 0, "ProgramPhase": 0,
                "RemainingTime": list(remaining), "ElapsedTime": list(elapsed),
                "TargetTemperature": [-32768], "DryingStep": None}

    def test_codes_get_the_texts_the_cloud_used_and_unknown_ones_stay_visible(self):
        names = {(self.FAB, "ProgramID", 3): "Minimum iron"}
        device = self.miele.local_device(self.FAB, {"DeviceType": 2}, self.state(5, program=3), names)
        self.assertEqual(self.miele.device_kind(device), "dryer")
        self.assertEqual(device["state"]["ProgramID"]["value_localized"], "Minimum iron")
        self.assertEqual(device["state"]["status"]["value_localized"], "In use")
        unknown = self.miele.local_device(self.FAB, {"DeviceType": 2}, self.state(5, program=77), names)
        self.assertEqual(unknown["state"]["ProgramID"]["value_localized"], "program 77")
        self.assertIsNone(unknown["state"]["ecoFeedback"])

    def test_a_program_read_locally_becomes_one_run(self):
        fab = self.FAB
        with FakeAppliance() as appliance:
            group_id, group_key = self.miele_local.generate_keys()
            self.miele_local.commission(appliance.host, group_id, group_key)
            self.miele_local.save_keys({"group_id": group_id, "group_key": group_key,
                                        "appliances": {"dryer": {"host": appliance.host, "fab": fab}}})
            appliance.resources[f"/Devices/{fab}/Ident/"] = {"DeviceType": 2}
            path = f"/Devices/{fab}/State/"
            start = datetime(2026, 8, 10, 10, 0)

            appliance.resources[path] = self.state(2)                       # switched on, idle
            self.assertEqual(self.miele.poll_local({}, start), (False, {"dryer": "dryer"}))
            self.assertEqual(self.runs(fab), [])

            appliance.resources[path] = self.state(5, program=3, elapsed=(0, 10), remaining=(1, 0))
            changed, _ = self.miele.poll_local({}, start + timedelta(minutes=10))
            self.assertTrue(changed)
            appliance.resources[path] = self.state(5, program=3, elapsed=(0, 40), remaining=(0, 30))
            self.miele.poll_local({}, start + timedelta(minutes=40))
            self.assertEqual(len(self.runs(fab)), 1)                        # still the same run

            # The cloud talks about the same machine at the same time: left out
            cloud = {fab: {"ident": {"type": {"value_raw": 2}},
                           "state": {"status": {"value_raw": 1, "value_localized": "Off"}}}}
            self.assertFalse(self.miele.process(cloud, start + timedelta(minutes=41)))
            self.assertIsNone(self.runs(fab)[0][3])                         # the run is not ended

            appliance.resources[path] = self.state(7, program=3)            # finished
            changed, _ = self.miele.poll_local({}, start + timedelta(minutes=70))
            self.assertTrue(changed)
            appliance.resources[path] = self.state(2)                       # door opened
            self.miele.poll_local({}, start + timedelta(minutes=75))

            (device, program, started, ended, end_status, finished), = self.runs(fab)
            self.assertEqual((device, program, end_status, finished), ("dryer", "program 3", "Finished", True))
            self.assertEqual(started, start)                 # 10 minutes had passed at first sight
            self.assertEqual(ended, start + timedelta(minutes=70))

    def test_an_appliance_that_does_not_answer_is_skipped(self):
        group_id, group_key = self.miele_local.generate_keys()
        self.miele_local.save_keys({"group_id": group_id, "group_key": group_key,
                                    "appliances": {"washer": {"host": "127.0.0.1:9", "fab": "X1"}}})
        self.miele._local_searched["X1"] = time.time()       # it was searched for a moment ago
        self.assertEqual(self.miele.poll_local({}), (False, {}))

    def test_texts_are_learned_from_the_cloud_only(self):
        """A text made up here ("program 77") must not come back as if the cloud had said it."""
        day = datetime(2026, 8, 20, 9, 0)
        cloud = {"ident": {"type": {"value_raw": 2}}, "state": {
            "status": {"value_raw": 5, "value_localized": "In use"},
            "ProgramID": {"value_raw": 9, "value_localized": "Cottons"},
            "programPhase": {"value_raw": 512, "value_localized": ""}}}
        self.miele.process({"LEARN1": cloud}, day)
        made_up = self.miele.local_device("LEARN1", {"DeviceType": 2}, self.state(5, program=77), {})
        self.miele.process({"LEARN1": made_up}, day + timedelta(minutes=1), source="local")
        names = self.miele.learned_names()
        self.assertEqual(names[("LEARN1", "ProgramID", 9)], "Cottons")
        self.assertEqual(names[("LEARN1", "programPhase", 512)], "")
        self.assertNotIn(("LEARN1", "ProgramID", 77), names)


class PrinterTest(unittest.TestCase):
    """Print jobs recorded from the status reports of the Bambu printer."""

    @classmethod
    def setUpClass(cls):
        from ippolit.database import printer_db_manager
        printer_db_manager.create_tables()

    def setUp(self):
        from ippolit.collectors import bambu
        self.bambu = bambu

    daily_value = staticmethod(LaundryManualRunsTest.daily_value)

    @staticmethod
    def report(state, percent=0, remaining=0, name="benchy", job_id="77", tray_now="0", remain=(100, 50),
               error=0, layer=0):
        return {
            "gcode_state": state, "subtask_name": name, "job_id": job_id, "print_type": "cloud",
            "mc_percent": percent, "mc_remaining_time": remaining, "layer_num": layer, "total_layer_num": 200,
            "nozzle_target_temper": 220.0, "bed_target_temper": 55.0, "nozzle_diameter": "0.4",
            "nozzle_type": "HS01", "print_error": error, "stg_cur": 0,
            "ams": {"tray_now": tray_now, "ams": [{"id": "0", "humidity_raw": "40", "temp": "25", "tray": [
                {"id": "0", "tray_type": "PLA", "tray_sub_brands": "PLA Basic", "tray_color": "000000FF",
                 "tray_uuid": "AAA", "tray_weight": "1000", "remain": remain[0]},
                {"id": "1", "tray_type": "PETG", "tray_sub_brands": "PETG HF", "tray_color": "FFFFFFFF",
                 "tray_uuid": "BBB", "tray_weight": "1000", "remain": remain[1]},
                {"id": "2"},
            ]}]},
        }

    def jobs(self, serial):
        from ippolit.database import printer_db_manager
        from ippolit.models import PrintJob
        with printer_db_manager.session_factory() as db:
            return [(j.name, j.started_at, j.ended_at, j.result, j.filament_g, j.start_estimated, j.percent)
                    for j in db.query(PrintJob).filter(PrintJob.device_id == serial).order_by(PrintJob.started_at)]

    def test_job_from_start_to_finish(self):
        serial, start = "PRINTER-A", datetime(2026, 5, 10, 9, 0)
        self.assertFalse(self.bambu.process(serial, self.report("IDLE"), start - timedelta(minutes=1)))
        self.assertTrue(self.bambu.process(serial, self.report("PREPARE"), start))
        self.bambu.process(serial, self.report("RUNNING", 40, 60, layer=80), start + timedelta(minutes=40))
        # the second spool is used for a moment between two reports: `used` carries it
        self.bambu.process(serial, self.report("RUNNING", 80, 20, remain=(99, 49)), start + timedelta(minutes=80),
                           used={1})
        self.assertTrue(self.bambu.process(serial, self.report("FINISH", 100, 0, remain=(98, 49)),
                                           start + timedelta(minutes=100)))
        self.assertFalse(self.bambu.process(serial, self.report("FINISH", 100, 0, remain=(98, 49)),
                                            start + timedelta(minutes=101)))  # stays finished: no second job
        self.assertEqual(self.jobs(serial), [
            ("benchy", start, start + timedelta(minutes=100), "finished", 30.0, False, 100)])
        self.bambu.write_daily()
        day = date(2026, 5, 10)
        self.assertEqual(self.daily_value("print_jobs", day), 1.0)
        self.assertEqual(self.daily_value("print_hours", day), 1.67)
        self.assertEqual(self.daily_value("print_filament", day), 30.0)
        status, body = call("GET", "/printer/jobs")
        job = next(j for j in body["jobs"] if j["started_at"].startswith("2026-05-10"))
        self.assertEqual(status, 200)
        self.assertEqual((job["duration_minutes"], job["nozzle"], job["nozzle_temp"]), (100.0, "0.4 mm HS01", 220.0))
        self.assertEqual([(f["slot"], f["material"], f["grams"]) for f in job["filaments"]],
                         [(1, "PLA", 20.0), (2, "PETG", 10.0)])

    def test_job_first_seen_while_printing(self):
        serial, seen = "PRINTER-B", datetime(2026, 5, 20, 12, 0)
        # 25 % done and 60 minutes left: 80 minutes in all, so it began 20 minutes ago
        self.bambu.process(serial, self.report("RUNNING", 25, 60), seen)
        (name, started, ended, result, grams, estimated, percent), = self.jobs(serial)
        self.assertEqual((started, ended, estimated, grams), (seen - timedelta(minutes=20), None, True, None))  # no drop: grams unknown, not 0

    def test_cancelled_failed_and_not_seen(self):
        serial, start = "PRINTER-C", datetime(2026, 6, 1, 9, 0)
        self.bambu.process(serial, self.report("RUNNING", 1, 50, job_id="1"), start)
        self.bambu.process(serial, self.report("FAILED", 10, 45, job_id="1", error=0x0300400C),
                           start + timedelta(minutes=5))
        self.bambu.process(serial, self.report("RUNNING", 1, 50, job_id="2"), start + timedelta(minutes=10))
        self.bambu.process(serial, self.report("FAILED", 10, 45, job_id="2", error=0x07008011),
                           start + timedelta(minutes=20))
        self.bambu.process(serial, self.report("RUNNING", 1, 30, job_id="3"), start + timedelta(minutes=30))
        # ippolit was away for three hours; the printer is on the next job by then
        self.bambu.process(serial, self.report("RUNNING", 1, 50, job_id="4"), start + timedelta(minutes=210))
        jobs = self.jobs(serial)
        self.assertEqual([j[3] for j in jobs], ["cancelled", "failed", "not seen", None])
        # the job nobody saw end: its last report plus the time that was left then
        self.assertEqual(jobs[2][2], start + timedelta(minutes=60))

    def test_only_watched_days_count_as_no_prints(self):
        from ippolit.database import printer_db_manager
        from ippolit.models import PrinterWatch
        serial, start = "PRINTER-D", datetime(2026, 6, 20, 9, 0)
        self.bambu.process(serial, self.report("RUNNING", 1, 50), start)
        self.bambu.process(serial, self.report("FINISH", 100, 0), start + timedelta(minutes=50))
        watched, unwatched = date(2026, 6, 21), date(2026, 6, 22)
        with printer_db_manager.session_factory() as db:
            if db.get(PrinterWatch, watched) is None:
                db.add(PrinterWatch(day=watched, seconds=13 * 3600))
            db.commit()
        self.bambu.write_daily()
        self.assertEqual(self.daily_value("print_jobs", watched), 0.0)
        self.assertEqual(self.daily_value("print_hours", watched), 0.0)
        self.assertIsNone(self.daily_value("print_filament", watched))  # nothing printed: no grams, not 0
        self.assertIsNone(self.daily_value("print_jobs", unwatched))

    def test_printer_switched_off_during_a_job(self):
        serial, start = "PRINTER-E", datetime(2026, 7, 1, 9, 0)
        self.bambu.process(serial, self.report("RUNNING", 10, 90), start)
        self.bambu.process(serial, self.report("RUNNING", 20, 80), start + timedelta(minutes=10))
        self.assertFalse(self.bambu.close_lost_job(serial, start + timedelta(minutes=15)))  # maybe only a hiccup
        self.assertTrue(self.bambu.close_lost_job(serial, start + timedelta(minutes=40)))
        (name, started, ended, result, *_), = self.jobs(serial)
        self.assertEqual((ended, result), (start + timedelta(minutes=10), "switched off"))

    def test_status_without_a_printer(self):
        status, body = call("GET", "/printer/status")
        self.assertEqual(status, 200)
        self.assertFalse(body["connected"])

    def test_summary_and_spools(self):
        text = self.bambu.summary(self.report("RUNNING", 40, 61, tray_now="1"),
                                  {"module": [{"name": "ota", "product_name": "Bambu Lab P2S"}]})
        self.assertEqual((text["model"], text["job"], text["percent"], text["remaining_minutes"], text["ams_humidity"]),
                         ("Bambu Lab P2S", "benchy", 40, 61, 40.0))
        self.assertEqual([(s["slot"], s["material"], s["color"], s["remain"], s["printing"]) for s in text["spools"]],
                         [(1, "PLA", "000000", 100, False), (2, "PETG", "FFFFFF", 50, True)])
        idle = self.bambu.summary(self.report("IDLE", 100, 0))
        self.assertEqual((idle["job"], idle["percent"]), (None, None))


class VacuumTest(unittest.TestCase):
    """Cleaning runs recorded from the answers of the MOVA robot."""

    @classmethod
    def setUpClass(cls):
        from ippolit.database import vacuum_db_manager
        vacuum_db_manager.create_tables()

    def setUp(self):
        from ippolit.collectors import mova
        self.mova = mova

    daily_value = staticmethod(LaundryManualRunsTest.daily_value)

    @staticmethod
    def props(state, task=0, minutes=0, area=0, battery=100, count=130, error=0):
        return {"state": state, "task_status": task, "cleaning_time": minutes, "cleaned_area": area,
                "battery": battery, "error": error, "suction": 1, "water": 3, "cleaning_count": count,
                "total_cleaning_time": 4854 + minutes, "total_cleaned_area": 2637 + area}

    def runs(self, device):
        from ippolit.database import vacuum_db_manager
        from ippolit.models import VacuumRun
        with vacuum_db_manager.session_factory() as db:
            return [(r.started_at, r.ended_at, r.cleaning_minutes, r.area_m2, r.end_state, r.battery_start, r.battery_end)
                    for r in db.query(VacuumRun).filter(VacuumRun.device_id == device).order_by(VacuumRun.started_at)]

    def test_run_with_a_mop_wash_in_between(self):
        device, start = "ROBOT-A", datetime(2026, 4, 10, 9, 0)
        at = lambda minutes: start + timedelta(minutes=minutes)  # noqa: E731
        self.assertFalse(self.mova.process(device, self.props(13), at(-1)))            # on the dock
        self.assertTrue(self.mova.process(device, self.props(1, task=1), at(0)))       # starts
        self.mova.process(device, self.props(7, task=1, minutes=20, area=15, battery=80), at(20))
        # back at the station to wash the mop: the task is still on, so it is the same run
        self.mova.process(device, self.props(9, task=1, minutes=20, area=15, battery=78), at(25))
        self.mova.process(device, self.props(7, task=1, minutes=40, area=31, battery=60), at(50))
        self.assertTrue(self.mova.process(device, self.props(5, minutes=41, area=32, battery=58, count=131), at(52)))
        # afterwards the robot shows 0 again: the run keeps what it had
        self.assertFalse(self.mova.process(device, self.props(8, battery=59, count=131), at(60)))
        self.assertEqual(self.runs(device), [(at(0), at(52), 41.0, 32.0, "going back to the dock", 100, 58)])
        self.mova.write_daily()
        day = date(2026, 4, 10)
        self.assertEqual((self.daily_value("vacuum_runs", day), self.daily_value("vacuum_minutes", day),
                          self.daily_value("vacuum_area", day)), (1.0, 41.0, 32.0))
        status, body = call("GET", "/vacuum/runs")
        run = next(r for r in body["runs"] if r["started_at"].startswith("2026-04-10"))
        self.assertEqual((status, run["duration_minutes"], run["counted"]), (200, 52.0, True))

    def test_run_first_seen_while_cleaning_and_start_by_mistake(self):
        device, seen = "ROBOT-B", datetime(2026, 4, 20, 12, 0)
        self.mova.process(device, self.props(1, task=1, minutes=12, area=9), seen)
        self.assertEqual(self.runs(device)[0][0], seen - timedelta(minutes=12))  # the robot's own minutes
        self.mova.process(device, self.props(6, minutes=13, area=10), seen + timedelta(minutes=2))
        self.mova.process(device, self.props(1, task=1), seen + timedelta(hours=2))        # started ...
        self.mova.process(device, self.props(6), seen + timedelta(hours=2, minutes=1))     # ... and stopped at once
        self.mova.write_daily()
        self.assertEqual(len(self.runs(device)), 2)
        self.assertEqual(self.daily_value("vacuum_runs", date(2026, 4, 20)), 1.0)  # the mistake is not counted

    def test_run_nobody_saw_end(self):
        device, start = "ROBOT-C", datetime(2026, 5, 1, 9, 0)
        self.mova.process(device, self.props(1, task=1, minutes=5, area=4), start)
        self.mova.process(device, self.props(1, task=1, minutes=10, area=8), start + timedelta(minutes=5))
        # ippolit was away for three hours; the robot cleans again by then
        self.mova.process(device, self.props(1, task=1, minutes=1, area=0), start + timedelta(hours=3))
        first, second = self.runs(device)
        self.assertEqual((first[1], first[2], first[4]), (start + timedelta(minutes=5), 10.0, "not seen"))
        self.assertIsNone(second[1])

    def test_only_watched_days_count_as_no_cleaning(self):
        from ippolit.database import vacuum_db_manager
        from ippolit.models import VacuumWatch
        device, start = "ROBOT-D", datetime(2026, 5, 20, 9, 0)
        self.mova.process(device, self.props(1, task=1, minutes=3, area=2), start)
        self.mova.process(device, self.props(6, minutes=30, area=20), start + timedelta(minutes=30))
        watched, unwatched = date(2026, 5, 21), date(2026, 5, 22)
        with vacuum_db_manager.session_factory() as db:
            if db.get(VacuumWatch, watched) is None:
                db.add(VacuumWatch(day=watched, seconds=13 * 3600))
            db.commit()
        self.mova.write_daily()
        self.assertEqual((self.daily_value("vacuum_runs", watched), self.daily_value("vacuum_area", watched)), (0.0, 0.0))
        self.assertIsNone(self.daily_value("vacuum_runs", unwatched))

    def test_status_without_a_login_and_summary(self):
        status, body = call("GET", "/vacuum/status")
        self.assertEqual((status, body["connected"]), (200, False))
        text = self.mova.summary(self.props(7, task=1, minutes=20, area=15, battery=80), {"customName": "Robo", "model": "m"})
        self.assertEqual((text["name"], text["state"], text["cleaning"], text["run_minutes"], text["total_runs"]),
                         ("Robo", "mopping", True, 20, 130))
        self.assertIsNone(self.mova.summary(self.props(13))["run_minutes"])

    def test_module_cannot_command_the_robot(self):
        import inspect
        source = inspect.getsource(self.mova)
        self.assertNotIn('"action"', source)
        self.assertNotIn("set_properties", source)


class NotesApiTest(unittest.TestCase):
    """Dictated notes: the dictate tool sends them, the Notes tab lists their summaries."""

    def put(self, key, **fields):
        body = {"recorded_at": "2026-03-01T10:00:00", **fields}
        return call("PUT", f"/notes/{key}", body)

    def test_send_list_replace_and_delete(self):
        status, note = self.put("2026-03-01_100000_shopping", title="Shopping", summary="## Summary\nBuy rice.",
                                text="I need rice. " * 200, transcript="uh I need rice", engine="parakeet",
                                model="mistral5-nano", audio_seconds=18.2)
        self.assertEqual((status, note["title"], note["words"]), (201, "Shopping", 600))
        self.assertTrue(note["excerpt"].endswith("…"))
        status, again = self.put("2026-03-01_100000_shopping", title="Groceries", summary="Buy rice and tofu.",
                                 text="I need rice and tofu.")
        self.assertEqual((status, again["id"], again["title"], again["engine"]), (200, note["id"], "Groceries", None))
        self.put("2026-03-02_090000", recorded_at="2026-03-02T09:00:00", transcript="only a transcript here")
        status, body = call("GET", "/notes")
        keys = [n["key"] for n in body["notes"]]
        self.assertEqual(keys[:2], ["2026-03-02_090000", "2026-03-01_100000_shopping"])  # newest first
        unsummarised = body["notes"][0]
        self.assertEqual((unsummarised["summary"], unsummarised["excerpt"], unsummarised["text"]),
                         (None, "only a transcript here", None))                        # the list has no long texts
        self.assertEqual(call("GET", "/notes", full="true")[1]["notes"][1]["text"], "I need rice and tofu.")
        self.assertEqual([n["key"] for n in call("GET", "/notes", q="TOFU")[1]["notes"]], ["2026-03-01_100000_shopping"])
        self.assertEqual(call("GET", "/notes", days=7)[1]["notes"], [])                 # both are months old
        self.assertEqual(call("GET", f"/notes/{note['id']}")[1]["text"], "I need rice and tofu.")
        self.assertEqual(call("DELETE", f"/notes/{note['id']}")[0], 204)
        self.assertEqual(call("GET", f"/notes/{note['id']}")[0], 404)

    def test_bad_key_is_refused(self):
        self.assertEqual(self.put("..%2Fescape")[0] // 100, 4)
        self.assertEqual(call("PUT", "/notes/ok-key", {"title": "no time"})[0], 422)
