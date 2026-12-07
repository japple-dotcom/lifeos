#!/usr/bin/env python3
"""Life OS move-in helper for a new server (v0.24). Runs before Life OS while the server has nothing in it.

It listens on 127.0.0.1:8800 (reached only through the Cloudflare tunnel) and answers just two things:
  GET  /health              {"waiting": true}: the Cloudflare front door keeps sending phones to the old computer
  POST /api/move/pull       {"code": "..."} from Settings > Move Life OS to a server, on the old computer. It fetches
                            everything from the old computer through the Cloudflare address (/_mac/move/bundle, with
                            the code), checks it and puts it in place (lifeos.move.receive), tells the old computer
                            it's done (/_mac/move/done), answers, and exits so the service starts Life OS itself.

The address it fetches from is fixed when the server is set up (LIFEOS_MOVE_SOURCE): a caller can't point it
anywhere else. Without the right code the old computer gives nothing; ten wrong codes lock the move.

  LIFEOS_HOME=/var/lib/lifeos/home LIFEOS_MOVE_SOURCE=https://lifeos.example.workers.dev python3 scripts/movein.py
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

log = logging.getLogger("lifeos.movein")
MAX_BUNDLE = 500 * 1024 * 1024
UA = "LifeOS-movein/1"


def home() -> Path:
    return Path(os.environ.get("LIFEOS_HOME") or Path.home() / ".local/share/lifeos")


def source() -> str:
    return (os.environ.get("LIFEOS_MOVE_SOURCE") or "").rstrip("/")


def _get(url: str, code: str) -> bytes:
    from lifeos import move
    req = urllib.request.Request(url, headers={move.HEADER: code, "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=300) as r:  # noqa: S310 (https address fixed at set-up)
        data = r.read(MAX_BUNDLE + 1)
    if len(data) > MAX_BUNDLE:
        raise ValueError("The copy from the old computer is too big.")
    return data


def _post(url: str, code: str, body: dict) -> dict:
    from lifeos import move
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={move.HEADER: code, "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
        return json.loads(r.read() or b"{}")


def _detail(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        try:
            return json.loads(e.read() or b"{}").get("detail") or f"HTTP {e.code}"
        except ValueError:
            return f"HTTP {e.code}"
    return str(e) or e.__class__.__name__


def pull(code: str, fetch=_get, post=_post) -> dict:
    """The whole move-in. Returns {"ok": True, ...} or raises with a plain-English reason."""
    from lifeos import __version__, move
    src = source()
    if not src.startswith("https://"):
        raise ValueError("This server wasn't set up with the Life OS address to move from (LIFEOS_MOVE_SOURCE).")
    code = move.normalise(code)
    if len(code) < 20:
        raise ValueError("That isn't a move code.")
    blob = fetch(f"{src}/_mac/move/bundle", code)
    result = move.receive(blob, code, home())
    try:
        post(f"{src}/_mac/move/done", code, {"to": src, "version": __version__})
    except Exception as e:  # noqa: BLE001 - everything is here; the old computer can be switched off by hand
        log.warning("Couldn't tell the old computer the move is done: %s", _detail(e))
        result["old_computer"] = ("Couldn't switch the old computer off duty. Quit Life OS there, or it will keep "
                                  "doing jobs too.")
    return result


class Handler(BaseHTTPRequestHandler):
    server_version = "LifeOS-movein"
    done = threading.Event()

    def _send(self, status: int, body: dict, extra: dict | None = None) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-LifeOS-Waiting", "1")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        if self.path.split("?")[0] == "/health":
            self._send(200, {"ok": False, "waiting": True, "detail": "This server is waiting for Life OS to move in."})
        else:
            self._send(503, {"detail": "Life OS hasn't moved to this server yet."})

    def do_POST(self):  # noqa: N802
        if self.path.split("?")[0] != "/api/move/pull" or Handler.done.is_set():
            self._send(404, {"detail": "Not here."})
            return
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 4096)
            body = json.loads(self.rfile.read(n) or b"{}")
            result = pull(str(body.get("code", "")))
        except Exception as e:  # noqa: BLE001 - said in plain English, then the server waits for another try
            log.warning("Move-in didn't work: %s", _detail(e))
            self._send(400, {"ok": False, "detail": f"The move didn't work: {_detail(e)}"})
            return
        Handler.done.set()
        self._send(200, result)
        threading.Thread(target=self.server.shutdown, daemon=True).start()

    def log_message(self, fmt, *args):  # keep codes out of logs (the request line has none, but be quiet anyway)
        log.info("%s %s", self.command, self.path.split("?")[0])


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if (home() / ".env").exists():
        log.info("Life OS is already here; nothing to move in.")
        return 0
    home().mkdir(parents=True, exist_ok=True)
    port = int(os.environ.get("LIFEOS_PORT", "8800"))
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    log.info("Waiting for Life OS to move in (from %s)", source() or "?")
    srv.serve_forever()
    return 0 if Handler.done.is_set() else 1


if __name__ == "__main__":
    sys.exit(main())
