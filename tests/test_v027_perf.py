"""v0.27: faster and sturdier Google reads (batch requests, retries, timeouts) and storage settings."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_v016_features import client_for, household_svc  # noqa: E402

from lifeos.integrations import google as G  # noqa: E402


def _tasks_api(responses):
    """The real Google Tasks client (from its bundled description, no network) answering from a script."""
    from googleapiclient.discovery import build
    from googleapiclient.http import HttpMockSequence
    http = HttpMockSequence(responses)
    return build("tasks", "v1", http=http, cache_discovery=False, static_discovery=True), http


def _batch_reply(parts: list[tuple[int, dict]]) -> str:
    out = []
    for i, (status, body) in enumerate(parts):
        reason = {200: "OK", 404: "Not Found", 503: "Service Unavailable"}[status]
        out.append(f"--BOUNDARY\r\nContent-Type: application/http\r\nContent-ID: <response-x + {i}>\r\n\r\n"
                   f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\n\r\n{json.dumps(body)}\r\n")
    return "".join(out) + "--BOUNDARY--"


LISTS = {"items": [{"id": "L1", "title": "Shopping"}, {"id": "L2", "title": "Home"}, {"id": "L3", "title": "Garden"}]}


def test_many_lists_come_back_in_one_batch_with_a_retry_for_a_busy_one():
    batch = _batch_reply([
        (200, {"items": [{"id": "a", "title": "Milk", "status": "needsAction", "due": "2026-12-27T00:00:00.000Z"}]}),
        (503, {"error": {"code": 503, "message": "busy"}}),
        (404, {"error": {"code": 404, "message": "gone"}}),
    ])
    api, http = _tasks_api([
        ({"status": "200"}, json.dumps(LISTS)),                                        # the list names, once
        ({"status": "200", "content-type": "multipart/mixed; boundary=BOUNDARY"}, batch),  # all three lists at once
        ({"status": "200"}, json.dumps({"items": [{"id": "b", "title": "Fix the gate"}]})),  # "Home" again, alone
    ])
    g = G.Google("", services={"tasks": api, "calendar": None})
    got = g.list_tasks_many(["Shopping", "Home", "Garden", "Shopping"])
    assert list(got) == ["Shopping", "Home", "Garden"]
    assert got["Shopping"] == [{"id": "a", "title": "Milk", "notes": "", "due": "2026-12-27", "status": "needsAction"}]
    assert got["Home"][0]["title"] == "Fix the gate"
    assert isinstance(got["Garden"], Exception)
    assert g._list_ids == {}  # a list Google no longer has: names are looked up again next time
    batch_call = [c for c in http.request_sequence if "batch" in c[0]]
    assert len(batch_call) == 1 and batch_call[0][1] == "POST"


def test_a_failed_batch_fails_every_list_without_trying_each_one():
    api, http = _tasks_api([
        ({"status": "200"}, json.dumps(LISTS)),
        ({"status": "400"}, json.dumps({"error": {"code": 400, "message": "bad"}})),
    ])
    g = G.Google("", services={"tasks": api, "calendar": None})
    got = g.list_tasks_many(["Shopping", "Home"])
    assert all(isinstance(v, Exception) for v in got.values())
    assert len(http.request_sequence) == 2  # no list-by-list retries after the whole batch failed


def test_reads_are_retried_but_adds_are_not():
    api, http = _tasks_api([
        ({"status": "200"}, json.dumps(LISTS)),
        ({"status": "503"}, json.dumps({"error": {"code": 503, "message": "busy"}})),
        ({"status": "200"}, json.dumps({"items": [{"id": "a", "title": "Milk"}]})),
    ])
    g = G.Google("", services={"tasks": api, "calendar": None})
    import googleapiclient.http as gh
    old_sleep = gh.time.sleep
    gh.time.sleep = lambda s: None  # the client's back-off, skipped in the test
    try:
        assert [t["title"] for t in g.list_tasks("Shopping")] == ["Milk"]
        api2, http2 = _tasks_api([
            ({"status": "200"}, json.dumps(LISTS)),
            ({"status": "200"}, json.dumps({"items": []})),  # add_task checks for a duplicate first
            ({"status": "503"}, json.dumps({"error": {"code": 503, "message": "busy"}})),
        ])
        g2 = G.Google("", services={"tasks": api2, "calendar": None})
        from googleapiclient.errors import HttpError
        with pytest.raises(HttpError):
            g2.add_task("Shopping", "Bread")
        assert len(http2.request_sequence) == 3  # the add was not sent twice
    finally:
        gh.time.sleep = old_sleep


def test_requests_give_up_after_the_timeout():
    class Creds:
        def before_request(self, *a, **k):
            pass
    http = G._authorized_http(Creds())
    assert http.http.timeout == G.HTTP_TIMEOUT < 60
    assert 308 not in http.http.redirect_codes


class _Counting:
    """A client without batches, counting what it was asked."""
    def __init__(self):
        self.calls = []

    def list_tasks(self, name):
        self.calls.append(name)
        if name == "Broken":
            raise RuntimeError("no")
        return [{"id": name + "1", "title": name, "status": "needsAction", "due": ""}]

    def add_task(self, name, title, notes="", due=None):
        return {"id": "new"}


def test_the_account_remembers_lists_read_together_and_singly():
    from lifeos.accounts import _Serialised
    inner = _Counting()
    g = _Serialised(inner)
    got = g.list_tasks_many(["A", "B", "Broken"])
    assert isinstance(got["Broken"], Exception) and got["A"][0]["title"] == "A"
    assert g.list_tasks("A")[0]["title"] == "A"            # remembered from the batch
    g.list_tasks_many(["A", "B", "Broken"])
    assert inner.calls == ["A", "B", "Broken", "Broken"]  # only the failed one is asked again
    g.add_task("A", "x")                                    # a change clears what was remembered
    g.list_tasks_many(["A"])
    assert inner.calls[-1] == "A"


def test_old_calendar_lookups_do_not_pile_up():
    from lifeos.accounts import _Serialised

    class Cal:
        def events(self, days=1, start=None, calendar_id=None):
            return []
    g = _Serialised(Cal())
    g.CACHE_SECONDS = 0
    for i in range(500):
        g.events(days=1, start=i)
    assert len(g._cache) <= 201


def test_the_database_uses_a_write_ahead_log_and_a_restore_leaves_the_old_log_behind(tmp_path):
    import sqlite3

    from lifeos import offsite
    from lifeos.store import Store
    home = tmp_path / "home"
    db = home / "data" / "lifeos.db"
    st = Store(str(db))
    with st._lock:
        assert st._db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert st._db.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
    st.set_note("which", "old")
    assert (home / "data" / "lifeos.db-wal").exists()  # as after a crash: the log is still there
    staged = home / "restore-pending" / "data"
    staged.mkdir(parents=True)
    other = Store(str(staged / "lifeos.db"))
    other.set_note("which", "restored")
    other.backup_to(str(staged / "copy.db"))
    (staged / "copy.db").replace(staged / "lifeos.db")
    kept = offsite.apply_pending(home)
    assert (tmp_path / "home" / "data" / "lifeos.db").exists() and kept
    assert (sorted(p.name for p in (home / "data").iterdir() if p.name.startswith("lifeos.db"))) == ["lifeos.db"]
    con = sqlite3.connect(db)
    assert con.execute("SELECT value FROM notes WHERE key='which'").fetchone()[0] == "restored"
    con.close()
    from pathlib import Path
    assert (Path(kept) / "data" / "lifeos.db-wal").exists()  # kept with the database it belongs to


def test_backups_include_changes_still_in_the_log(tmp_path):
    import sqlite3

    from lifeos.store import Store
    st = Store(str(tmp_path / "lifeos.db"))
    st.set_note("fresh", "yes")
    st.backup_to(str(tmp_path / "backup.db"))
    con = sqlite3.connect(tmp_path / "backup.db")
    assert con.execute("SELECT value FROM notes WHERE key='fresh'").fetchone()[0] == "yes"
    con.close()


def test_a_slow_photo_doesnt_hold_up_everyone_else(svc, monkeypatch):
    """v0.27: routes that read an upload hand the slow part to a worker thread (it used to freeze the server)."""
    import threading
    import time

    from lifeos import fridge
    from fastapi.testclient import TestClient

    from lifeos.app import create_app
    household_svc(svc)
    monkeypatch.setattr(fridge, "from_photo", lambda *a, **k: time.sleep(2) or {"dinners": []})
    with TestClient(create_app(svc, run_scheduler=False)) as c:  # one event loop for every request, as uvicorn has
        c.post("/api/login", json={"key": "test-key", "person": "me"})
        done = {}
        t = threading.Thread(target=lambda: done.setdefault("photo", c.post(
            "/api/fridge/photo", content=b"\xff\xd8\xff fake jpeg", headers={"Content-Type": "image/jpeg",
                                                                              "Origin": "http://testserver"})))
        t.start()
        time.sleep(0.3)
        start = time.monotonic()
        assert c.get("/health").status_code == 200
        assert time.monotonic() - start < 1.0  # answered while the photo is still being looked at
        t.join()
        assert done["photo"].status_code == 200


def test_app_files_dont_wait_on_the_database(svc):
    """v0.27: every request used to read "has Life OS moved?" from the database first, in the server's own thread."""
    import threading
    import time

    from fastapi.testclient import TestClient

    from lifeos.app import create_app
    with TestClient(create_app(svc, run_scheduler=False)) as c:
        assert c.get("/app/manifest.webmanifest").status_code == 200
        held = threading.Event()

        def hold():
            with svc.store._lock:
                held.set()
                time.sleep(1.5)
        t = threading.Thread(target=hold)
        t.start()
        held.wait()
        start = time.monotonic()
        assert c.get("/app/manifest.webmanifest").status_code == 200
        assert time.monotonic() - start < 0.5
        t.join()


def test_the_todo_list_reads_the_database_a_few_times_not_once_per_todo(svc):
    """v0.27: each to-do used to re-read every trade request ever made (and unpack them all)."""
    from lifeos import todos
    household_svc(svc)
    g = svc.google.get()
    ids = [g.add_task("Home maintenance", f"Job {i}")["id"] for i in range(40)]
    for i in range(60):
        svc.store.add_request(person="me", task_id=ids[i % 3], list_name="Home maintenance", contact_name=f"Firm {i}",
                              status="cancelled" if i % 2 else "sent")
    before = todos.list_todos(svc)
    statements = []
    svc.store._db.set_trace_callback(statements.append)
    try:
        after = todos.list_todos(svc)
    finally:
        svc.store._db.set_trace_callback(None)
    assert after == before and len(after) == 40
    assert len([q for q in statements if "trade_requests" in q]) == 1
    assert len(statements) < 40  # a handful, plus a contact look-up per request shown
    job0 = next(t for t in after if t["id"] == ids[0])
    assert job0["request"]["contact_name"] == "Firm 54" and len(job0["quotes"]) == 10  # newest first; only live ones


class _SlowGoogle:
    """A Google account that takes 0.2 s per request and notes what was asked, and when."""
    def __init__(self, log, who):
        self.log, self.who, self.has_gmail = log, who, True

    def _req(self, what):
        import time
        start = time.monotonic()
        time.sleep(0.2)
        self.log.append((self.who, what, start))

    def list_tasks_many(self, names):
        self._req(("batch", tuple(names)))
        return {n: [] for n in names}

    def list_tasks(self, name, include_completed=False):
        self._req(("list", name))
        return []

    def events(self, days=1, start=None, calendar_id=None):
        self._req(("events", days))
        return []


def test_today_reads_lists_in_one_batch_while_the_calendars_are_read(svc):
    import time

    from lifeos.accounts import GoogleAccounts, _Serialised
    household_svc(svc)
    svc.settings.behaviour["task_lists"] = ["Shopping", "Waiting on"]
    log = []
    svc.google = GoogleAccounts(svc.settings, people={"me": _Serialised(_SlowGoogle(log, "me")),
                                                      "wife": _Serialised(_SlowGoogle(log, "wife"))})
    c = client_for(svc)
    start = time.monotonic()
    r = c.get("/api/today").json()
    took = time.monotonic() - start
    assert r["warnings"] == []
    mine = [what for who, what, _ in log if who == "me"]
    assert [w[0] for w in mine].count("batch") == 1 and not [w for w in mine if w[0] == "list"]  # all from the batch
    batch = next(w for w in mine if w[0] == "batch")
    assert "@default" in batch[1] and "Waiting on" in batch[1]
    starts = {what[0]: at for who, what, at in log if who == "me"}
    assert abs(starts["batch"] - starts["events"]) < 0.15  # side by side, not one after the other
    assert took < 0.9, took


def test_one_list_google_wont_read_doesnt_hold_the_others_back(svc):
    from datetime import datetime, timezone

    from lifeos import bridge
    household_svc(svc)
    g = svc.google.get()
    ok = g.add_task("Home maintenance", "Bleed radiators")
    bad = g.add_task("Garden", "Mow")
    svc.store.set_task_meta("me", ok["id"], list_name="Home maintenance")
    svc.store.set_task_meta("me", bad["id"], list_name="Garden")
    asked = {}
    real = g.list_changed

    def list_changed(name, since):
        asked.setdefault(name, []).append(since)
        if name == "Garden":
            raise RuntimeError("Google said no")
        return real(name, since)
    g.list_changed = list_changed
    t1 = datetime(2027, 1, 5, 9, 0, tzinfo=timezone.utc)
    t2 = datetime(2027, 1, 5, 9, 5, tzinfo=timezone.utc)
    bridge.sync_ticks(svc, now=t1)
    bridge.sync_ticks(svc, now=t2)
    assert asked["Home maintenance"][1] > asked["Home maintenance"][0]  # moved on
    from datetime import timedelta
    assert datetime.fromisoformat(asked["Garden"][1]) <= t2 - timedelta(days=2)  # still looking well back
