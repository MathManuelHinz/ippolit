"""Tests of merging notes and undoing it, against the real app with a stand-in language model.

Every database is in a temporary folder and the model server is a small fake that answers with a
fixed summary, so neither the real notes nor the real model are touched.
Run: .venv/bin/python -m unittest discover -s tests -v
"""

import json
import os
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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

from ippolit.config import settings  # noqa: E402
from ippolit.database import db_manager  # noqa: E402

db_manager.create_tables()  # before the app is imported: it looks up data types on import

import uvicorn  # noqa: E402

from ippolit.api.app import app  # noqa: E402
assert "ippolit-test-" in settings.notes.url, "the tests must never use the real notes database"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeModel(BaseHTTPRequestHandler):
    """A model server with one loaded model; remembers what it was asked."""

    asked: list = []
    answer = "# Garden plan\n\n## Summary\nThe bench is called Rosalind.\n\n## Key points\n- Rosalind\n"
    fail = False

    def _send(self, code: int, body: dict):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200, {"data": [{"id": "other", "status": {"value": "unloaded"}},
                                  {"id": "fake-loaded", "status": {"value": "loaded"}}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeModel.asked.append(body)
        if FakeModel.fail:
            self._send(500, {"error": "broken"})
        else:
            self._send(200, {"choices": [{"message": {"content": FakeModel.answer}, "finish_reason": "stop"}]})

    def log_message(self, *args):
        pass


PORT = _free_port()
BASE = f"http://127.0.0.1:{PORT}/api/v1"
_server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
_model = ThreadingHTTPServer(("127.0.0.1", 0), FakeModel)


def setUpModule():
    threading.Thread(target=_model.serve_forever, daemon=True).start()
    settings.llm.url = f"http://127.0.0.1:{_model.server_address[1]}"
    threading.Thread(target=_server.run, daemon=True).start()
    import time
    for _ in range(100):
        if _server.started:
            return
        time.sleep(0.05)
    raise RuntimeError("test server did not start")


def tearDownModule():
    _server.should_exit = True
    _model.shutdown()


def call(method: str, path: str, body=None):
    request = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def put(key: str, when: str, title: str, text: str, transcript: str, seconds: float = 10):
    status, note = call("PUT", f"/notes/{key}", {
        "recorded_at": when, "title": title, "summary": f"# {title}\n\n## Summary\n{text}",
        "text": text, "transcript": transcript, "engine": "parakeet", "model": "m", "audio_seconds": seconds})
    assert status in (200, 201), note
    return note


def listed_ids(**params) -> list:
    """Ids of the listed notes that this test made."""
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return [n["id"] for n in call("GET", "/notes" + (f"?{query}" if query else ""))[1]["notes"]
            if n["key"] in MINE or n["key"].startswith("merged_")]


MINE = {"2026-01-05_090000", "2026-01-06_101500", "2026-01-06_120000"}


def clear():
    """Remove this test's notes and merges (the notes database may be shared with other tests)."""
    for _ in range(3):  # removing a merged note shows its sources again, which go next round
        for note in call("GET", "/notes?merged=true")[1]["notes"]:
            if note["key"] in MINE or note["key"].startswith("merged_"):
                call("DELETE", f"/notes/{note['id']}")


class MergeTest(unittest.TestCase):
    def tearDown(self):
        clear()

    def setUp(self):
        clear()
        FakeModel.asked.clear()
        FakeModel.fail = False
        self.a = put("2026-01-05_090000", "2026-01-05T09:00:00", "Garden idea", "Plant tulips.", "plant tulips", 30)
        self.b = put("2026-01-06_101500", "2026-01-06T10:15:00", "Garden updates", "Named Rosalind.", "named rose a lint", 56)
        self.c = put("2026-01-06_120000", "2026-01-06T12:00:00", "Shopping", "Milk.", "milk")

    def test_merge_hides_sources_and_keeps_texts(self):
        status, merged = call("POST", "/notes/merge", {"ids": [self.b["id"], self.a["id"]]})
        self.assertEqual(status, 201, merged)
        self.assertEqual(merged["title"], "Garden plan")
        self.assertEqual(merged["model"], "fake-loaded")  # the loaded model, nothing swapped
        self.assertIn("Rosalind", merged["summary"])
        # the original texts, oldest first, each under its heading
        self.assertLess(merged["text"].index("Plant tulips."), merged["text"].index("Named Rosalind."))
        self.assertIn("## Garden idea · Mon 05.01.2026 09:00", merged["text"])
        self.assertIn("named rose a lint", merged["transcript"])
        self.assertEqual(merged["audio_seconds"], 86)
        self.assertEqual(merged["recorded_at"], "2026-01-06T10:15:00")
        self.assertEqual([s["id"] for s in merged["merged_from"]], [self.a["id"], self.b["id"]])
        # the model got both texts in order
        prompt = FakeModel.asked[-1]["messages"][1]["content"]
        self.assertIn("Note 1 of 2", prompt)
        self.assertLess(prompt.index("Plant tulips."), prompt.index("Named Rosalind."))

        self.assertEqual(sorted(listed_ids()), sorted([merged["id"], self.c["id"]]))
        self.assertEqual(listed_ids(q="lint"), [merged["id"]])  # search finds the merged note only
        self.assertEqual(len(listed_ids(merged="true")), 4)
        self.assertEqual(call("GET", f"/notes/{self.a['id']}")[1]["merged_into_id"], merged["id"])

        # dictate sending a source again keeps it hidden
        put("2026-01-06_101500", "2026-01-06T10:15:00", "Garden updates", "Named Rosalind!", "x", 56)
        self.assertNotIn(self.b["id"], listed_ids())

    def test_undo_brings_the_notes_back(self):
        merged = call("POST", "/notes/merge", {"ids": [self.a["id"], self.b["id"]], "title": "My title"})[1]
        self.assertEqual(merged["title"], "My title")
        self.assertTrue(merged["summary"].startswith("# My title"))
        status, result = call("POST", f"/notes/{merged['id']}/unmerge")
        self.assertEqual(status, 200, result)
        self.assertEqual(sorted(n["id"] for n in result["restored"]), sorted([self.a["id"], self.b["id"]]))
        self.assertEqual(sorted(listed_ids()), sorted([self.a["id"], self.b["id"], self.c["id"]]))
        self.assertEqual(call("GET", f"/notes/{merged['id']}")[0], 404)
        restored = call("GET", f"/notes/{self.a['id']}")[1]
        self.assertEqual((restored["text"], restored["summary"]), ("Plant tulips.", self.a["summary"]))

    def test_nested_merge_and_undo_order(self):
        inner = call("POST", "/notes/merge", {"ids": [self.a["id"], self.b["id"]]})[1]
        outer = call("POST", "/notes/merge", {"ids": [inner["id"], self.c["id"]]})[1]
        self.assertEqual(listed_ids(), [outer["id"]])
        self.assertEqual(call("POST", f"/notes/{inner['id']}/unmerge")[0], 409)  # outer first
        call("POST", f"/notes/{outer['id']}/unmerge")
        self.assertEqual(sorted(listed_ids()), sorted([inner["id"], self.c["id"]]))
        call("POST", f"/notes/{inner['id']}/unmerge")
        self.assertEqual(len(listed_ids()), 3)

    def test_refusals(self):
        self.assertEqual(call("POST", "/notes/merge", {"ids": [self.a["id"]]})[0], 422)
        self.assertEqual(call("POST", "/notes/merge", {"ids": [self.a["id"], self.a["id"]]})[0], 422)
        self.assertEqual(call("POST", "/notes/merge", {"ids": [self.a["id"], 99999]})[0], 404)
        self.assertEqual(call("POST", f"/notes/{self.a['id']}/unmerge")[0], 409)  # not a merged note
        merged = call("POST", "/notes/merge", {"ids": [self.a["id"], self.b["id"]]})[1]
        self.assertEqual(call("POST", "/notes/merge", {"ids": [self.a["id"], self.c["id"]]})[0], 409)  # already merged
        # a model that fails merges nothing
        FakeModel.fail = True
        status, error = call("POST", "/notes/merge", {"ids": [merged["id"], self.c["id"]]})
        self.assertEqual(status, 503)
        self.assertIn("Not merged", error["detail"])
        self.assertEqual(sorted(listed_ids()), sorted([merged["id"], self.c["id"]]))

    def test_deleting_a_merged_note_shows_the_sources(self):
        merged = call("POST", "/notes/merge", {"ids": [self.a["id"], self.b["id"]]})[1]
        self.assertEqual(call("DELETE", f"/notes/{merged['id']}")[0], 204)
        self.assertEqual(len(listed_ids()), 3)


if __name__ == "__main__":
    unittest.main()
