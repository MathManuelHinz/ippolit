"""Tests of the voice recordings uploaded from the website (the phone): the inbox the dictate tool
on the PC picks them up from. Everything happens in temporary folders.
Run: .venv/bin/python -m unittest discover -s tests -v
"""

import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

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


def upload(content: bytes = b"\x1aE\xdf\xa3 fake webm", filename: str = "recording.webm",
           content_type: str = "audio/webm", **form):
    return requests.post(f"{BASE}/notes/audio", files={"file": (filename, content, content_type)}, data=form, timeout=10)


class InboxTest(unittest.TestCase):
    def setUp(self):
        self.inbox = Path(tempfile.mkdtemp(prefix="ippolit-inbox-")) / "voice_inbox"
        self.old_inbox = settings.notes.inbox
        settings.notes.inbox = str(self.inbox)

    def tearDown(self):
        settings.notes.inbox = self.old_inbox

    def test_upload_lands_in_the_inbox_whole_and_named_by_its_start(self):
        start = (datetime.now() - timedelta(minutes=3)).replace(microsecond=0)
        r = upload(name="Sculpture: colours!", recorded_at=start.isoformat())
        self.assertEqual(r.status_code, 201, r.text)
        body = r.json()
        expected = start.strftime("%Y-%m-%d_%H%M%S") + "_sculpture-colours.webm"
        self.assertEqual(body["file"]["file"], expected)
        self.assertEqual(body["pending"], 1)
        self.assertEqual((self.inbox / expected).read_bytes(), b"\x1aE\xdf\xa3 fake webm")
        self.assertEqual(list((self.inbox / ".incoming").iterdir()), [])  # nothing half-written left
        inbox = requests.get(f"{BASE}/notes/inbox", timeout=10).json()
        self.assertEqual([f["file"] for f in inbox["pending"]], [expected])
        self.assertEqual(inbox["pending"][0]["recorded_at"], start.isoformat())
        self.assertEqual(inbox["failed"], [])

    def test_same_second_gets_its_own_name(self):
        start = datetime.now().replace(microsecond=0).isoformat()
        names = [upload(recorded_at=start).json()["file"]["file"] for _ in range(2)]
        stamp = datetime.fromisoformat(start).strftime("%Y-%m-%d_%H%M%S")
        self.assertEqual(names, [f"{stamp}.webm", f"{stamp}-2.webm"])

    def test_a_wrong_phone_clock_is_replaced_by_now(self):
        before = datetime.now().replace(microsecond=0)
        for wrong in ("2020-01-01T10:00:00", (before + timedelta(days=1)).isoformat()):
            name = upload(recorded_at=wrong).json()["file"]["file"]
            stamp = datetime.strptime(name[:17], "%Y-%m-%d_%H%M%S")
            self.assertLessEqual(abs((stamp - before).total_seconds()), 5, name)

    def test_type_comes_from_the_name_or_the_content_type(self):
        r = upload(filename="Aufnahme.M4A", content_type="application/octet-stream")
        self.assertTrue(r.json()["file"]["file"].endswith(".m4a"), r.text)
        r = upload(filename="blob", content_type="audio/ogg;codecs=opus")
        self.assertTrue(r.json()["file"]["file"].endswith(".ogg"), r.text)

    def test_refusals(self):
        self.assertEqual(upload(filename="notes.pdf", content_type="application/pdf").status_code, 415)
        self.assertEqual(upload(content=b"").status_code, 400)
        old = settings.notes.max_audio_mb
        settings.notes.max_audio_mb = 1
        try:
            self.assertEqual(upload(content=b"x" * (1024 * 1024 + 1)).status_code, 413)
        finally:
            settings.notes.max_audio_mb = old
        self.assertEqual([p.name for p in self.inbox.iterdir()], [".incoming"])  # nothing was kept

    def test_failed_recording_is_listed_and_can_be_retried(self):
        name = upload().json()["file"]["file"]
        failed = self.inbox / "failed"
        failed.mkdir()
        (self.inbox / name).rename(failed / name)  # what dictate does with a file it cannot use
        (failed / f"{name}.error.txt").write_text("the model server is not running\n")
        inbox = requests.get(f"{BASE}/notes/inbox", timeout=10).json()
        self.assertEqual(inbox["pending"], [])
        self.assertEqual([(f["file"], f["error"]) for f in inbox["failed"]],
                         [(name, "the model server is not running")])
        r = requests.post(f"{BASE}/notes/inbox/failed/{name}/retry", timeout=10)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue((self.inbox / name).exists())
        self.assertEqual(list(failed.iterdir()), [])
        self.assertEqual(requests.post(f"{BASE}/notes/inbox/failed/{name}/retry", timeout=10).status_code, 404)
        # discard: off the list, but kept
        (self.inbox / name).rename(failed / name)
        (failed / f"{name}.error.txt").write_text("damaged\n")
        self.assertEqual(requests.post(f"{BASE}/notes/inbox/failed/{name}/discard", timeout=10).status_code, 204)
        self.assertEqual(requests.get(f"{BASE}/notes/inbox", timeout=10).json()["failed"], [])
        self.assertEqual(sorted(p.name for p in (failed / "discarded").iterdir()), [name, f"{name}.error.txt"])
        self.assertEqual(requests.post(f"{BASE}/notes/inbox/failed/{name}/discard", timeout=10).status_code, 404)
        # only names the upload gives are accepted: nothing outside the inbox can be moved
        self.assertEqual(requests.post(f"{BASE}/notes/inbox/failed/evil.webm/retry", timeout=10).status_code, 422)
        self.assertIn(requests.post(f"{BASE}/notes/inbox/failed/..%2F..%2Fippolit.db/retry", timeout=10).status_code,
                      (404, 422))


if __name__ == "__main__":
    unittest.main()
