"""Tests für die Laptop-App. Start: python3 -m unittest discover tests"""
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import todo_app  # noqa: E402


class FakeSheet:
    """Bildet die Regeln des Apps-Scripts nach (neuere Änderung gewinnt, pro Zeile)."""

    def __init__(self):
        self.rows = {}
        self.offline = False

    def _check(self):
        if self.offline:
            raise urllib.error.URLError("offline")

    def list(self):
        self._check()
        return [dict(r) for r in self.rows.values()]

    def push(self, changes):
        self._check()
        results = []
        for ch in changes:
            row = self.rows.get(ch["id"])
            if row and row["geaendert_am"] > ch["geaendert_am"]:
                results.append({"id": ch["id"], "status": "sheet_neuer"})
                continue
            if row is None:
                row = {"id": ch["id"], "titel": "", "person": "", "faellig": "", "erledigt": False,
                       "notiz": "", "geloescht": False}
                self.rows[ch["id"]] = row
            row.update(ch["fields"])
            row["geaendert_am"] = ch["geaendert_am"]
            row["geaendert_von"] = ch["geaendert_von"]
            results.append({"id": ch["id"], "status": "ok"})
        return {"ok": True, "results": results, "tasks": self.list()}


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sheet = FakeSheet()

    def tearDown(self):
        self.tmp.cleanup()

    def store(self, name):
        return todo_app.Store(Path(self.tmp.name) / f"{name}.json", self.sheet, name)

    def test_two_laptops_see_same_tasks(self):
        anna, ben = self.store("Anna"), self.store("Ben")
        anna.change(None, {"titel": "Einkaufen", "person": "Ben"})
        anna.sync()
        ben.sync()
        titles = [t["titel"] for t in ben.snapshot()["tasks"]]
        self.assertEqual(titles, ["Einkaufen"])

    def test_offline_changes_are_queued_and_sent_later(self):
        anna = self.store("Anna")
        self.sheet.offline = True
        anna.change(None, {"titel": "Offline-Aufgabe"})
        anna.sync()
        snap = anna.snapshot()
        self.assertEqual(snap["pending"], 1)
        self.assertIsNotNone(snap["last_error"])
        self.assertEqual(snap["tasks"][0]["titel"], "Offline-Aufgabe")

        # Neustart der App: Warteschlange überlebt
        anna2 = self.store("Anna")
        self.assertEqual(anna2.snapshot()["pending"], 1)

        self.sheet.offline = False
        anna2.sync()
        self.assertEqual(anna2.snapshot()["pending"], 0)
        self.assertEqual(len(self.sheet.rows), 1)

    def test_newer_sheet_edit_wins_over_older_laptop_edit(self):
        anna = self.store("Anna")
        task = anna.change(None, {"titel": "Alt"})
        anna.sync()
        self.sheet.offline = True
        anna.change(task["id"], {"titel": "Laptop-Version"})
        # Am Handy wird die Zeile danach geändert
        row = self.sheet.rows[task["id"]]
        row["titel"] = "Handy-Version"
        row["geaendert_am"] = "2999-01-01T00:00:00.000Z"
        self.sheet.offline = False
        anna.sync()
        self.assertEqual(anna.snapshot()["tasks"][0]["titel"], "Handy-Version")

    def test_deleted_tasks_are_hidden(self):
        anna = self.store("Anna")
        t = anna.change(None, {"titel": "Weg damit"})
        anna.change(t["id"], {"geloescht": True})
        anna.sync()
        self.assertEqual(anna.snapshot()["tasks"], [])
        self.assertTrue(self.sheet.rows[t["id"]]["geloescht"])

    def test_unknown_fields_are_ignored(self):
        anna = self.store("Anna")
        t = anna.change(None, {"titel": "X", "id": "hack", "geaendert_von": "jemand"})
        self.assertNotEqual(t["id"], "hack")
        self.assertEqual(t["geaendert_von"], "Anna")


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = todo_app.Store(Path(self.tmp.name) / "c.json", FakeSheet(), "Test")
        handler = todo_app.make_handler(self.store, threading.Event())
        self.server = todo_app.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def req(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        r = urllib.request.Request(self.base + path, data=data, method="POST" if data else "GET",
                                   headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(r) as resp:
            return resp.status, resp.read()

    def test_ui_and_api(self):
        status, html = self.req("/")
        self.assertEqual(status, 200)
        self.assertIn(b"Multiperson ToDo", html)
        _, body = self.req("/api/tasks", {"titel": "Test", "person": "Jan"})
        task = json.loads(body)
        self.req(f"/api/tasks/{task['id']}", {"erledigt": True})
        _, body = self.req("/api/sync", {})
        snap = json.loads(body)
        self.assertEqual(snap["pending"], 0)
        self.assertTrue(snap["tasks"][0]["erledigt"])

    def test_empty_title_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.req("/api/tasks", {"titel": "  "})
        self.assertEqual(cm.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
