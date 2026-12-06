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
