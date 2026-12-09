"""v0.24: moving Life OS from the Mac to a server (lifeos/move.py, routes24.py, scripts/movein.py).

The old computer keeps a full copy first, hands everything over only with the move code (encrypted with it), and
goes off duty when the new one has it: no background jobs, every call says where Life OS is now. One click on the
old computer itself brings it back."""
from __future__ import annotations

import json
import sqlite3
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_v016_features import client_for, household_svc  # noqa: E402

from lifeos import move  # noqa: E402

SOURCE = "https://lifeos.joes-house.workers.dev"


@pytest.fixture
def old_home(tmp_path, monkeypatch):
    """The Mac's Life OS home folder: keys, a Google sign-in, notification keys."""
    h = tmp_path / "mac"
    (h / "secrets").mkdir(parents=True)
    (h / "config").mkdir()
    (h / ".env").write_text("LIFEOS_API_KEY=test-key\nLIFEOS_PUBLIC_URL=" + SOURCE + "\n")
    (h / "config" / "settings.yaml").write_text("household: {}\n")
    (h / "secrets" / "token-me.json").write_text('{"refresh_token": "r1"}')
    (h / "secrets" / "vapid-private.pem").write_text("KEY")
    (h / "secrets" / "backup-passphrase").write_text("never moves")
    monkeypatch.setenv("LIFEOS_HOME", str(h))
    return h


def _https(svc):
    svc.settings.public_url = SOURCE


def test_a_move_keeps_a_full_copy_first_and_hands_over_only_with_the_code(svc, old_home, tmp_path):
    household_svc(svc)
    _https(svc)
    svc.store.set_state("canary", "still here")
    svc.store.set_state("offsite_folder", "/Volumes/USB stick")  # the old computer's backup folder
    r = move.start(svc, "me")
    code = r["code"]
    assert len(move.normalise(code)) == 24 and r["minutes"] == 60
    kept = Path(r["kept"])
    assert (kept / "data" / "lifeos.db").exists() and (kept / ".env").exists()
    assert (kept / "secrets" / "token-me.json").exists()
    with pytest.raises(move.MoveError):
        move.bundle(svc, "AAAA-BBBB-CCCC-DDDD-EEEE-FFFF")
    blob = move.bundle(svc, code.lower().replace("-", " "))  # however it's typed
    new = tmp_path / "server"
    new.mkdir()
    got = move.receive(blob, code, new)
    assert got["ok"]
    assert (new / ".env").read_text().startswith("LIFEOS_API_KEY=test-key")
    assert (new / "secrets" / "token-me.json").exists() and (new / "secrets" / "vapid-private.pem").exists()
    assert not (new / "secrets" / "backup-passphrase").exists()  # never travels
    con = sqlite3.connect(new / "data" / "lifeos.db")
    assert con.execute("select value from sync_state where key='canary'").fetchone()[0] == "still here"
    assert con.execute("select value from sync_state where key='offsite_folder'").fetchone()[0] == ""  # set up afresh
    with pytest.raises(move.MoveError):  # a server that already has Life OS is never overwritten
        move.receive(blob, code, new)


def test_move_codes_run_out_and_lock_after_wrong_tries(svc, old_home):
    household_svc(svc)
    _https(svc)
    code = move.start(svc, "me")["code"]
    for _ in range(move.MAX_DOWNLOADS):
        move.bundle(svc, code)
    with pytest.raises(move.MoveError, match="used"):
        move.bundle(svc, code)
    code = move.start(svc, "me")["code"]
    for _ in range(move.MAX_WRONG):
        with pytest.raises(move.MoveError):
            move.bundle(svc, "AAAA-BBBB-CCCC-DDDD-EEEE-FFFF")
    with pytest.raises(move.MoveError, match="Too many"):
        move.bundle(svc, code)
    code = move.start(svc, "me")["code"]
    st = move._load(svc)
    st["expires"] = 0
    move._save(svc, st)
    with pytest.raises(move.MoveError, match="run out"):
        move.bundle(svc, code)


def test_after_the_move_the_old_computer_is_off_duty_and_can_be_switched_back(svc, old_home):
    household_svc(svc)
    c = client_for(svc)  # signed in over http first
    _https(svc)
    code = c.post("/api/move/start").json()["code"]
    assert c.get("/api/move/bundle", headers={"x-lifeos-move": "WRONG-CODE-1234-5678-ABCD"}).status_code == 403
    blob = c.get("/api/move/bundle", headers={"x-lifeos-move": code})
    assert blob.status_code == 200 and blob.headers["content-type"] == "application/octet-stream"
    done = c.post("/api/move/done", headers={"x-lifeos-move": code}, json={"to": SOURCE, "version": "0.24.0"})
    assert done.status_code == 200 and done.json()["ok"]
    # every call now says where Life OS is, marked so the Cloudflare front door counts it as "computer off"
    me = c.get("/api/me")
    assert me.status_code == 410 and me.headers["X-LifeOS-Moved"] == "1" and SOURCE in me.json()["detail"]
    assert c.post("/api/todos", json={"text": "milk"}).status_code == 410
    health = c.get("/health").json()
    assert health["moved"] is True and health["ok"] is False
    # on the computer itself, the app shows the "moved" page with the way back
    page = c.get("/app/", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/moved"
    assert "Use this computer again" in c.get("/moved").text
    # from a phone (through Cloudflare) the way back isn't offered
    phone = {"x-forwarded-for": "81.2.69.160", "x-lifeos-via": "cloudflare"}
    assert c.post("/api/move/undo", headers=phone).status_code == 403
    assert c.post("/api/move/undo").json()["ok"]
    assert c.get("/api/me").status_code == 200  # back on duty


def test_an_off_duty_computer_starts_no_background_jobs(svc, old_home, monkeypatch):
    household_svc(svc)
    svc.store.set_state(move.MOVED, json.dumps({"to": SOURCE}))
    started = []
    import lifeos.app as appmod
    monkeypatch.setattr(appmod, "start_scheduler", lambda agent: started.append(1))
    from starlette.testclient import TestClient
    with TestClient(appmod.create_app(svc, run_scheduler=True)) as c:
        assert c.get("/health").json()["moved"]
    assert started == []


def test_a_move_needs_a_grown_up_and_the_https_address(svc, old_home):
    household_svc(svc)
    from starlette.testclient import TestClient

    from lifeos.app import create_app
    assert TestClient(create_app(svc, run_scheduler=False)).post("/api/move/start").status_code == 401
    c = client_for(svc)
    svc.settings.public_url = "http://localhost:8800"
    assert "https://" in c.post("/api/move/start").json()["detail"]


# ---------- the server side ----------
def test_move_in_fetches_from_the_fixed_address_puts_it_in_place_and_tells_the_old_computer(svc, old_home, tmp_path,
                                                                                          monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import movein
    household_svc(svc)
    _https(svc)
    code = move.start(svc, "me")["code"]
    new = tmp_path / "server"
    monkeypatch.setenv("LIFEOS_MOVE_SOURCE", SOURCE)
    calls = []
    blob = move.bundle(svc, code)  # made on the old computer, before this process looks like the new one

    def fetch(url, c):
        calls.append(("get", url))
        assert c == move.normalise(code)
        return blob

    def post(url, c, body):
        calls.append(("post", url, body["to"]))
        return move.done(svc, c, body["to"], body["version"])

    monkeypatch.setenv("LIFEOS_HOME", str(new))
    r = movein.pull(code, fetch=fetch, post=post)
    assert r["ok"] and (new / ".env").exists() and (new / "data" / "lifeos.db").exists()
    assert calls == [("get", f"{SOURCE}/_mac/move/bundle"), ("post", f"{SOURCE}/_mac/move/done", SOURCE)]
    assert move.moved(svc)["to"] == SOURCE
    monkeypatch.setenv("LIFEOS_MOVE_SOURCE", "http://evil.example")
    with pytest.raises(ValueError):
        movein.pull(code, fetch=fetch, post=post)


def test_the_waiting_server_only_says_it_is_waiting(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import movein
    monkeypatch.setenv("LIFEOS_HOME", str(tmp_path / "empty"))
    movein.Handler.done.clear()
    srv = movein.ThreadingHTTPServer(("127.0.0.1", 0), movein.Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health") as r:
            assert r.headers["X-LifeOS-Waiting"] == "1" and json.loads(r.read())["waiting"] is True
        monkeypatch.setattr(movein, "pull", lambda code: (_ for _ in ()).throw(ValueError("That isn't a move code.")))
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/move/pull", data=b'{"code":"x"}', method="POST")
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 400 and "isn't a move code" in json.loads(e.value.read())["detail"]
        monkeypatch.setattr(movein, "pull", lambda code: {"ok": True})
        with urllib.request.urlopen(req) as r:
            assert json.loads(r.read())["ok"] is True
        t.join(5)
        assert not t.is_alive()  # it stops so the service can start Life OS
    finally:
        srv.server_close()


def test_old_client_file_without_the_new_address_is_a_warning_not_a_failure(svc, tmp_path):
    """The downloaded client file is a copy: an address added in Google Cloud later isn't in it (Joe's was there)."""
    import json
    from dataclasses import replace

    from lifeos import doctor
    f = tmp_path / "client.json"
    f.write_text(json.dumps({"web": {"client_id": "x", "client_secret": "y",
                                     "redirect_uris": ["http://localhost:8800/auth/google/callback"]}}))
    svc.settings = replace(svc.settings, google_client_secret_file=str(f), public_url="https://lifeos.example.dev")
    svc.google = None
    out = doctor.check_google(svc)
    assert out[0][0] == doctor.WARN and "https://lifeos.example.dev/auth/google/callback" in out[0][1]
    assert all(level != doctor.FAIL for level, _ in out)
