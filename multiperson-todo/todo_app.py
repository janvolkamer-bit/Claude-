#!/usr/bin/env python3
"""Multiperson ToDo – lokale Laptop-App.

Startet einen kleinen Webserver auf diesem Rechner und öffnet die ToDo-Oberfläche
im Browser. Die Daten liegen in einem Google Sheet (über ein Apps-Script angebunden).
Offline werden Änderungen lokal gepuffert und später nachgeschickt.

Nur Python-Standardbibliothek, keine Installation nötig:
    python3 todo_app.py
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import urllib.error
import urllib.request
import uuid
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
EDITABLE_FIELDS = ("titel", "person", "faellig", "erledigt", "notiz", "geloescht")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# --------------------------------------------------------------------------- Backend


class SheetBackend:
    """Spricht mit der Apps-Script-Web-App des Google Sheets."""

    def __init__(self, url: str, secret: str, timeout: float = 30):
        self.url = url
        self.secret = secret
        self.timeout = timeout

    def _post(self, payload: dict) -> dict:
        payload = dict(payload, secret=self.secret)
        req = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "text/plain;charset=utf-8"},
            method="POST",
        )
        # Apps Script antwortet mit einer Weiterleitung; urllib folgt ihr als GET (so gewollt).
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not data.get("ok"):
            raise RuntimeError(f"Sheet meldet Fehler: {data.get('error')}")
        return data

    def list(self) -> list[dict]:
        return self._post({"action": "list"})["tasks"]

    def push(self, changes: list[dict]) -> dict:
        return self._post({"action": "push", "changes": changes})


# --------------------------------------------------------------------------- Zustand


class Store:
    """Lokaler Zwischenspeicher + Warteschlange noch nicht gesendeter Änderungen."""

    def __init__(self, path: Path, backend: SheetBackend | None, user: str):
        self.path = path
        self.backend = backend
        self.user = user
        self.lock = threading.RLock()
        data = load_json(path, {})
        self.tasks: dict[str, dict] = {t["id"]: t for t in data.get("tasks", [])}
        self.pending: list[dict] = data.get("pending", [])
        self.last_sync: str | None = data.get("last_sync")
        self.last_error: str | None = None

    # -- Persistenz
    def _save(self) -> None:
        save_json(self.path, {
            "tasks": list(self.tasks.values()),
            "pending": self.pending,
            "last_sync": self.last_sync,
        })

    # -- Lesen
    def snapshot(self) -> dict:
        with self.lock:
            visible = [t for t in self.tasks.values() if not t.get("geloescht")]
            visible.sort(key=lambda t: (bool(t.get("erledigt")), t.get("faellig") or "9999", t.get("titel", "").lower()))
            return {
                "tasks": visible,
                "pending": len(self.pending),
                "last_sync": self.last_sync,
                "last_error": self.last_error,
                "online_mode": self.backend is not None,
                "user": self.user,
            }

    # -- Schreiben
    def change(self, task_id: str | None, fields: dict) -> dict:
        fields = {k: v for k, v in fields.items() if k in EDITABLE_FIELDS}
        if "erledigt" in fields:
            fields["erledigt"] = bool(fields["erledigt"])
        if "geloescht" in fields:
            fields["geloescht"] = bool(fields["geloescht"])
        with self.lock:
            if task_id is None:
                task_id = uuid.uuid4().hex[:12]
                fields.setdefault("erledigt", False)
                fields.setdefault("geloescht", False)
            ts = now_iso()
            task = self.tasks.get(task_id, {"id": task_id, "titel": "", "person": "", "faellig": "",
                                             "erledigt": False, "notiz": "", "geloescht": False})
            task.update(fields)
            task["geaendert_am"] = ts
            task["geaendert_von"] = self.user
            self.tasks[task_id] = task
            self.pending.append({"id": task_id, "fields": fields, "geaendert_am": ts, "geaendert_von": self.user})
            self._save()
            return task

    # -- Abgleich
    def sync(self) -> None:
        if self.backend is None:
            return
        with self.lock:
            batch = list(self.pending)
        try:
            if batch:
                result = self.backend.push(batch)
                remote = result["tasks"]
            else:
                remote = self.backend.list()
        except (urllib.error.URLError, OSError, RuntimeError, ValueError, KeyError) as exc:
            with self.lock:
                self.last_error = f"{type(exc).__name__}: {exc}"
            return
        with self.lock:
            # Gesendete Änderungen entfernen; was inzwischen neu dazukam, bleibt in der Warteschlange.
            self.pending = self.pending[len(batch):]
            self.tasks = {t["id"]: t for t in remote}
            # Noch offene lokale Änderungen oben drauf legen, damit die Oberfläche sie weiter zeigt.
            for ch in self.pending:
                t = self.tasks.setdefault(ch["id"], {"id": ch["id"], "titel": "", "person": "", "faellig": "",
                                                     "erledigt": False, "notiz": "", "geloescht": False})
                t.update(ch["fields"])
                t["geaendert_am"] = ch["geaendert_am"]
                t["geaendert_von"] = ch["geaendert_von"]
            self.last_sync = now_iso()
            self.last_error = None
            self._save()


# --------------------------------------------------------------------------- HTTP


def make_handler(store: Store, sync_now: threading.Event):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # ruhig bleiben
            pass

        def _json(self, obj, status=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8"))

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                body = (STATIC_DIR / "index.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/tasks":
                self._json(store.snapshot())
            else:
                self._json({"error": "not_found"}, 404)

        def do_POST(self):
            try:
                data = self._body()
            except (ValueError, json.JSONDecodeError):
                return self._json({"error": "invalid_json"}, 400)
            if self.path == "/api/tasks":
                if not str(data.get("titel", "")).strip():
                    return self._json({"error": "titel_fehlt"}, 400)
                task = store.change(None, data)
            elif self.path.startswith("/api/tasks/"):
                task_id = self.path.rsplit("/", 1)[1]
                if task_id not in store.tasks:
                    return self._json({"error": "not_found"}, 404)
                task = store.change(task_id, data)
            elif self.path == "/api/sync":
                store.sync()
                return self._json(store.snapshot())
            else:
                return self._json({"error": "not_found"}, 404)
            sync_now.set()
            self._json(task)

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Multiperson ToDo – lokale App")
    parser.add_argument("--config", default=str(APP_DIR / "config.json"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="Browser nicht automatisch öffnen")
    args = parser.parse_args()

    cfg = load_json(Path(args.config), {})
    user = cfg.get("name") or os.environ.get("USER") or os.environ.get("USERNAME") or "Laptop"
    backend = None
    if cfg.get("script_url") and cfg.get("secret"):
        backend = SheetBackend(cfg["script_url"], cfg["secret"])
    else:
        print("Hinweis: Keine config.json mit script_url/secret gefunden – die App läuft nur lokal.")
    store = Store(Path(cfg.get("cache_file") or APP_DIR / "data" / "cache.json"), backend, user)

    stop = threading.Event()
    sync_now = threading.Event()
    interval = float(cfg.get("sync_seconds", 20))

    def loop():
        while not stop.is_set():
            store.sync()
            sync_now.wait(interval)
            sync_now.clear()

    threading.Thread(target=loop, daemon=True).start()

    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(store, sync_now))
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Multiperson ToDo läuft auf {url}  (Beenden mit Strg+C)")
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        sync_now.set()
        server.server_close()
        store.sync()


if __name__ == "__main__":
    main()
