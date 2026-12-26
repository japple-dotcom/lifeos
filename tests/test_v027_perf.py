"""v0.27: faster and sturdier Google reads (batch requests, retries, timeouts) and storage settings."""
from __future__ import annotations

import json

import pytest

from lifeos.integrations import google as G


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
        with pytest.raises(Exception):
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
