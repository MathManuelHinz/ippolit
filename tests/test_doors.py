"""Tests of recording the door sensors from Zigbee2MQTT messages, without a broker.

The messages are handed to the collector as if they came from MQTT; the door database is in
a temporary folder. Run: .venv/bin/python -m unittest discover -s tests -v
"""

import asyncio
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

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

from ippolit.database import db_manager  # noqa: E402

db_manager.create_tables()  # before the routes are imported: some look up data types on import

from ippolit.api.routes import doors as routes  # noqa: E402
from ippolit.collectors import zigbee  # noqa: E402
from ippolit.config import settings  # noqa: E402
from ippolit.database import doors_db_manager  # noqa: E402
from ippolit.models import DoorEvent, DoorSensor  # noqa: E402

assert "ippolit-test-" in settings.zigbee.url, "the tests must never use the real door database"

BASE = "zigbee2mqtt/"
DEVICES = [
    {"type": "Coordinator", "ieee_address": "0x00", "friendly_name": "Coordinator"},
    {"type": "EndDevice", "ieee_address": "0xa1", "friendly_name": "Front door",
     "definition": {"model": "SNZB-04P"}},
    {"type": "EndDevice", "ieee_address": "0xb2", "friendly_name": "Plug", "definition": {"model": "S60ZBTPF"}},
]
T0 = datetime(2026, 12, 23, 16, 0, 0)  # UTC


def utc_text(moment: datetime) -> str:
    return moment.replace(tzinfo=timezone.utc).astimezone().isoformat()


def send(topic: str, payload, now: datetime, retained: bool = False) -> None:
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    zigbee.handle_message(BASE + topic, raw, retained, now)


def door_payload(contact: bool, seen: datetime, battery: int = 100) -> dict:
    return {"contact": contact, "battery": battery, "voltage": 3100, "linkquality": 120,
            "tamper": False, "last_seen": utc_text(seen)}


class DoorsTest(unittest.TestCase):
    def setUp(self):
        doors_db_manager.drop_tables()
        doors_db_manager.create_tables()
        zigbee._devices.clear()
        zigbee._pending.clear()

    def events(self):
        with doors_db_manager.session_factory() as db:
            return [(e.at, e.is_open, e.late) for e in db.query(DoorEvent).order_by(DoorEvent.at, DoorEvent.id)]

    def test_open_close_and_repeats(self):
        send("bridge/devices", DEVICES, T0)
        send("Front door", door_payload(True, T0), T0)                       # first report: closed
        t1, t2 = T0 + timedelta(minutes=5), T0 + timedelta(minutes=5, seconds=42)
        send("Front door", door_payload(False, t1), t1)                      # opened
        send("Front door", door_payload(False, t1 + timedelta(seconds=3), 99), t1 + timedelta(seconds=3))  # same
        send("Front door", door_payload(True, t2, 99), t2)                   # closed
        self.assertEqual(self.events(), [(T0, False, False), (t1, True, False), (t2, False, False)])
        with doors_db_manager.session_factory() as db:
            sensor = db.query(DoorSensor).one()
            self.assertEqual((sensor.name, sensor.model, sensor.is_open, sensor.battery, sensor.changed_at),
                             ("Front door", "SNZB-04P", False, 99, t2))

        rows = asyncio.run(routes.get_events(days=0, start=None, end=None, door=None, sensor_id=None, limit=None)).events
        self.assertEqual([r.is_open for r in rows], [False, True, False])   # newest first
        self.assertEqual(rows[1].open_seconds, 42.0)
        self.assertIsNone(rows[0].open_seconds)
        # A range that holds only the opening still knows when it was closed
        rows = asyncio.run(routes.get_events(days=0, start=t1, end=t1 + timedelta(seconds=1), door="front", sensor_id=None, limit=None)).events
        self.assertEqual([(r.is_open, r.open_seconds) for r in rows], [(True, 42.0)])
        self.assertEqual(asyncio.run(routes.get_events(days=0, start=None, end=None, door="back", sensor_id=None, limit=None)).events, [])

        # The last change before a time (how the chart finds the state at its start)
        rows = asyncio.run(routes.get_events(days=0, start=None, end=t2, door=None, sensor_id=1, limit=1)).events
        self.assertEqual([(r.at, r.is_open) for r in rows], [(t1, True)])
        self.assertEqual(asyncio.run(routes.get_events(days=0, start=None, end=None, door=None, sensor_id=2,
                                                       limit=None)).events, [])

        status = asyncio.run(routes.get_status())
        self.assertEqual([(s.name, s.is_open, s.since) for s in status.sensors], [("Front door", False, t2)])

    def test_messages_before_the_device_list_wait_for_it(self):
        send("Front door", door_payload(False, T0), T0)
        self.assertEqual(self.events(), [])
        send("bridge/devices", DEVICES, T0 + timedelta(seconds=1))
        self.assertEqual(self.events(), [(T0, True, False)])

    def test_kept_message_after_restart(self):
        send("bridge/devices", DEVICES, T0)
        send("Front door", door_payload(True, T0), T0)
        # ippolit was down; the broker kept the last message, sent when the door was opened
        seen = T0 + timedelta(hours=1)
        send("Front door", door_payload(False, seen), T0 + timedelta(hours=2), retained=True)
        self.assertEqual(self.events()[-1], (seen, True, True))
        # The same kept message again (another reconnect) changes nothing
        send("Front door", door_payload(False, seen), T0 + timedelta(hours=3), retained=True)
        self.assertEqual(len(self.events()), 2)
        # A kept message older than the last recorded change is ignored
        send("Front door", door_payload(True, T0 + timedelta(minutes=30)), T0 + timedelta(hours=3), retained=True)
        self.assertEqual(len(self.events()), 2)

    def test_other_devices_and_topics_are_ignored(self):
        send("bridge/devices", DEVICES, T0)
        send("Plug", {"state": "ON", "power": 5, "last_seen": utc_text(T0)}, T0)
        send("Front door/set", {"contact": False}, T0)
        send("Front door/availability", {"state": "online"}, T0)
        send("Front door", b"not json", T0)
        send("bridge/state", {"state": "online"}, T0)
        send("bridge/info", {"permit_join": True, "permit_join_end": 1766505600000}, T0)
        self.assertEqual(self.events(), [])
        with doors_db_manager.session_factory() as db:
            self.assertEqual(db.query(DoorSensor).count(), 0)
        self.assertEqual(zigbee.link_state["bridge"], "online")
        self.assertTrue(zigbee.link_state["permit_join"])

    def test_rename_keeps_the_history(self):
        send("bridge/devices", DEVICES, T0)
        send("Front door", door_payload(True, T0), T0)
        renamed = [dict(d, friendly_name="Haustür") if d["ieee_address"] == "0xa1" else d for d in DEVICES]
        send("bridge/devices", renamed, T0 + timedelta(minutes=1))
        send("Haustür", door_payload(False, T0 + timedelta(minutes=2)), T0 + timedelta(minutes=2))
        with doors_db_manager.session_factory() as db:
            self.assertEqual([s.name for s in db.query(DoorSensor)], ["Haustür"])
        self.assertEqual(len(self.events()), 2)


class PresenceTest(unittest.TestCase):
    def setUp(self):
        doors_db_manager.drop_tables()
        doors_db_manager.create_tables()
        zigbee._devices.clear()
        zigbee._pending.clear()
        send("bridge/devices", DEVICES, T0)
        send("Front door", door_payload(True, T0), T0)

    def door(self, minutes_open: float, minutes_closed: float):
        """Open the door at T0 + minutes_open, close it at T0 + minutes_closed."""
        for minutes, contact in ((minutes_open, False), (minutes_closed, True)):
            moment = T0 + timedelta(minutes=minutes)
            send("Front door", door_payload(contact, moment), moment)

    def presence(self, **kw):
        return asyncio.run(routes.get_presence(start=kw.get("start"), end=kw.get("end"))).signals

    def test_openings_flip_and_marks(self):
        from ippolit.schemas.doors import DoorEventMark, PresenceCreate, PresenceSet
        created = asyncio.run(routes.create_presence(PresenceCreate(name="Manuel indoors", door="Front door",
                                                                    indoors=True, at=T0 + timedelta(minutes=1))))
        self.assertEqual((created.indoors, created.cause), (True, "set"))
        self.door(10, 10.2)    # leaves
        self.door(60, 60.3)    # comes back
        self.door(90, 90.1)    # takes a parcel in: marked below
        self.door(120, 120.2)  # leaves
        [signal] = self.presence()
        self.assertEqual(signal.indoors, True)  # the parcel opening still counts as a flip so far
        events = asyncio.run(routes.get_events(days=0, start=None, end=None, door=None, sensor_id=None, limit=None)).events
        parcel = [e for e in events if e.is_open and e.at == T0 + timedelta(minutes=90)][0]
        asyncio.run(routes.mark_event(parcel.id, DoorEventMark(not_leaving=True)))
        [signal] = self.presence(start=T0, end=T0 + timedelta(hours=3))
        self.assertEqual((signal.indoors, signal.since, signal.cause), (False, T0 + timedelta(minutes=120), "door"))
        self.assertEqual([(c.at - T0, c.indoors, c.cause) for c in signal.changes], [
            (timedelta(minutes=1), True, "set"), (timedelta(minutes=10), False, "door"),
            (timedelta(minutes=60), True, "door"), (timedelta(minutes=120), False, "door")])
        self.assertIsNone(signal.indoors_at_start)  # before the first mark: unknown
        marked = asyncio.run(routes.get_events(days=0, start=None, end=None, door=None, sensor_id=None, limit=None)).events
        self.assertEqual([e.not_leaving for e in marked if e.id == parcel.id], [True])
        # Range in the middle: the state at its start comes from before it
        [signal] = self.presence(start=T0 + timedelta(minutes=30), end=T0 + timedelta(minutes=100))
        self.assertEqual((signal.indoors_at_start, [c.indoors for c in signal.changes]), (False, [True]))
        # A correction by hand; later openings flip from there
        asyncio.run(routes.set_presence(signal.id, PresenceSet(indoors=True, at=T0 + timedelta(minutes=150))))
        self.door(200, 200.1)
        [signal] = self.presence()
        self.assertEqual((signal.indoors, signal.cause), (False, "door"))
        # Undo the mark: the parcel opening flips again
        asyncio.run(routes.mark_event(parcel.id, DoorEventMark(not_leaving=False)))
        [signal] = self.presence(start=T0, end=T0 + timedelta(minutes=140))
        self.assertEqual([c.indoors for c in signal.changes], [True, False, True, False, True])

    def test_refusals(self):
        from fastapi import HTTPException
        from ippolit.schemas.doors import DoorEventMark, PresenceCreate
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(routes.create_presence(PresenceCreate(name="X", door="Back door")))
        self.assertEqual(caught.exception.status_code, 404)
        asyncio.run(routes.create_presence(PresenceCreate(name="X", door="Front door")))
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(routes.create_presence(PresenceCreate(name="X", door="Front door")))
        self.assertEqual(caught.exception.status_code, 409)
        closing = asyncio.run(routes.get_events(days=0, start=None, end=None, door=None, sensor_id=None, limit=None)).events[0]
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(routes.mark_event(closing.id, DoorEventMark(not_leaving=True)))
        self.assertEqual(caught.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
