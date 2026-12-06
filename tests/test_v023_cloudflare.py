"""v0.23: the Cloudflare address (a Worker on the free plan, reaching this computer through a Cloudflare Tunnel).
Life OS marks its own answers, accepts the address the phone used as its own website, and never treats anything that
came through Cloudflare as "this computer". The Worker itself is tested with node (cloudflare/test)."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_v016_features import client_for, household_svc  # noqa: E402

from lifeos import __version__, localonly  # noqa: E402

FRONT_DOOR = {"x-forwarded-for": "81.2.69.160", "x-forwarded-proto": "https",
              "x-forwarded-host": "lifeos.joe.workers.dev", "x-lifeos-via": "cloudflare"}


def test_life_os_marks_its_own_answers_so_the_front_door_can_tell_the_computer_is_on(svc):
    household_svc(svc)
    c = client_for(svc)
    assert c.get("/health").headers["X-LifeOS"] == __version__
    assert c.get("/api/me").headers["X-LifeOS"] == __version__
    assert c.get("/api/nothing-here").headers["X-LifeOS"] == __version__  # errors too


def test_changes_from_the_cloudflare_address_are_allowed_and_other_websites_still_blocked(svc):
    household_svc(svc)
    c = client_for(svc)
    ok = c.post("/api/todos", json={"text": "Buy bin bags"},
                headers={**FRONT_DOOR, "origin": "https://lifeos.joe.workers.dev"})
    assert ok.status_code == 200, ok.text
    bad = c.post("/api/todos", json={"text": "Buy bin bags"},
                 headers={**FRONT_DOOR, "origin": "https://evil.example.com"})
    assert bad.status_code == 403


def _request(headers, host="127.0.0.1"):
    return SimpleNamespace(client=SimpleNamespace(host=host), headers={"host": "localhost:8800", **headers})


def test_nothing_through_cloudflare_counts_as_this_computer():
    assert localonly.is_local(_request({})) is True
    assert localonly.is_local(_request({"x-lifeos-via": "cloudflare"})) is False
    assert localonly.is_local(_request({"cf-connecting-ip": "81.2.69.160"})) is False
    assert localonly.is_local(_request(FRONT_DOOR)) is False


def test_the_key_page_never_opens_through_cloudflare(svc):
    household_svc(svc)
    c = client_for(svc)
    r = c.get("/local/key", headers=FRONT_DOOR)
    assert r.status_code in (403, 404)


def test_front_door_files_are_in_place():
    root = Path(__file__).resolve().parent.parent / "cloudflare"
    cfg = (root / "wrangler.jsonc").read_text()
    assert '"vpc_services"' in cfg and '"run_worker_first": true' in cfg and "localhost" not in cfg.split("vpc_services")[1][:20]
    code = (root / "src" / "index.js").read_text()
    assert 'const LIFEOS = "http://127.0.0.1:8800"' in code
    assert "x-lifeos-via" in code and "THIS_COMPUTER_ONLY" in code


# ---------- 0.23.1: Settings > Sign in a phone ----------
def test_a_grown_up_can_make_a_one_time_sign_in_code_for_another_phone(svc):
    household_svc(svc)
    c = client_for(svc)  # signed in over plain http first (a secure cookie wouldn't come back to the test client)
    svc.settings.public_url = "https://lifeos.joes-house.workers.dev"
    r = c.post("/api/phones/sign-in-code", json={"person": "wife"}).json()
    assert r["ok"] and r["person"] == "wife" and r["minutes"] == 10
    assert r["link"].startswith("https://lifeos.joes-house.workers.dev/app/?join=")
    assert set("".join(r["qr"])) <= {"0", "1"} and len(r["qr"]) >= 21
    code = r["link"].split("join=")[1]
    from starlette.testclient import TestClient

    from lifeos.app import create_app
    phone = TestClient(create_app(svc, run_scheduler=False))
    ok = phone.post("/api/login", json={"join": code})
    assert ok.status_code == 200 and ok.json()["person"] == "wife"
    again = TestClient(create_app(svc, run_scheduler=False)).post("/api/login", json={"join": code})
    assert again.status_code == 401  # once only


def test_sign_in_codes_need_a_grown_up_and_an_https_address(svc):
    household_svc(svc)
    from starlette.testclient import TestClient

    from lifeos.app import create_app
    nobody = TestClient(create_app(svc, run_scheduler=False))
    assert nobody.post("/api/phones/sign-in-code", json={"person": "me"}).status_code == 401
    c = client_for(svc)
    assert c.post("/api/phones/sign-in-code", json={"person": "kids"}).status_code == 400
    svc.settings.public_url = "http://localhost:8800"
    r = c.post("/api/phones/sign-in-code", json={"person": "me"}).json()
    assert r["ok"] is False and "https://" in r["problem"]


def test_sign_in_a_phone_is_in_settings():
    root = Path(__file__).resolve().parent.parent
    index = (root / "web" / "index.html").read_text()
    assert 'id="phone-signin"' in index and 'id="phone-signin-status" role="status"' in index
    assert "/api/phones/sign-in-code" in (root / "web" / "extra.js").read_text()


# ---------- 0.23.2: a saved address (or key) takes effect on "Save and restart" ----------
def test_after_a_restart_the_settings_file_wins_over_what_was_loaded_before(tmp_path, monkeypatch):
    import os

    from lifeos import config
    env = tmp_path / ".env"
    env.write_text("LIFEOS_PUBLIC_URL=https://lifeos.joes-house.workers.dev\n")
    # what the first start loaded, still in the process after the restart (same process, re-exec keeps it)
    monkeypatch.setenv("LIFEOS_PUBLIC_URL", "https://roger-mbp.tailc9ff97.ts.net")
    monkeypatch.setenv("LIFEOS_RUNTIME", "1")
    monkeypatch.delenv("LIFEOS_ENV_WINS", raising=False)
    config.load_env_file(env)
    assert os.environ["LIFEOS_PUBLIC_URL"] == "https://lifeos.joes-house.workers.dev"


def test_outside_the_app_the_environment_still_wins(tmp_path, monkeypatch):
    import os

    from lifeos import config
    env = tmp_path / ".env"
    env.write_text("LIFEOS_PUBLIC_URL=https://from-the-file.example\n")
    monkeypatch.setenv("LIFEOS_PUBLIC_URL", "https://from-the-environment.example")
    monkeypatch.delenv("LIFEOS_RUNTIME", raising=False)
    config.load_env_file(env)
    assert os.environ["LIFEOS_PUBLIC_URL"] == "https://from-the-environment.example"
    monkeypatch.setenv("LIFEOS_RUNTIME", "1")
    monkeypatch.setenv("LIFEOS_ENV_WINS", "1")
    config.load_env_file(env)
    assert os.environ["LIFEOS_PUBLIC_URL"] == "https://from-the-environment.example"
