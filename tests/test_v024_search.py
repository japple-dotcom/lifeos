"""v0.24 search (lifeos/search.py, GET /api/search): the household's own things and where each one lives.

Grown-ups only, nothing sent anywhere, and one part failing never stops the rest."""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_v016_features import client_for  # noqa: E402

from lifeos import boxes, documents, manual, search  # noqa: E402


def _fill(svc):
    g = svc.google.get()
    g.add_task("Home maintenance", "Fix the dripping kitchen tap")
    g.add_task("Shopping", "Oat milk")
    svc.store.add_renewal("Home insurance", (date.today() + timedelta(days=40)).isoformat())
    svc.store.set_meal(date.today().isoformat(), "Fish pie")
    svc.store.save_contact(name="Dave Hughes", trade="electrician", company="Spark Electrical", phone="07700 900123")
    svc.store.set_home_detail("Kitchen", "Spotlights", "GU10 LED, 5W, warm white")
    documents.save(svc, "Passport", "Leo", "Blue folder in the study drawer")
    boxes.save(svc, name="Christmas", where=boxes.PLACES[0], items="lights, tree stand, wreath")
    manual.save(svc, "Wi-Fi router", "In the hall cupboard, reset button on the back", private=True)


def _labels(r):
    return {g["label"]: g["items"] for g in r["groups"]}


def test_search_finds_the_households_things_and_says_where_they_live(svc):
    _fill(svc)
    r = _labels(search.find(svc, "tap"))
    assert r["To-dos"][0]["title"] == "Fix the dripping kitchen tap"
    assert r["To-dos"][0]["href"].startswith("#tasks/")
    shop = _labels(search.find(svc, "oat"))["Lists"][0]
    assert shop["detail"] == "On the Shopping list" and shop["href"] == "#tasks?sec=lists&list=Shopping"
    assert _labels(search.find(svc, "insurance"))["Renewals"][0]["target"] == "renewals-title"
    assert _labels(search.find(svc, "fish"))["Dinners"][0]["route"] == "tasks"
    doc = _labels(search.find(svc, "leo passport"))["Documents"][0]
    assert doc["title"] == "Leo's passport" and "Blue folder" in doc["detail"]
    box = _labels(search.find(svc, "lights"))["Boxes"][0]  # found by what's inside it
    assert box["href"].startswith("box.html?id=") and "lights" in box["detail"]
    assert _labels(search.find(svc, "electrician"))["Trades and contacts"][0]["title"] == "Dave Hughes"
    assert _labels(search.find(svc, "gu10"))["Home details"][0]["title"] == "Kitchen: Spotlights"


def test_search_words_all_count_and_wifi_matches_wi_fi(svc):
    _fill(svc)
    assert _labels(search.find(svc, "wifi"))["Home manual"][0]["title"] == "Wi-Fi router"
    assert search.find(svc, "passport banana")["count"] == 0  # every word has to match
    assert search.find(svc, "a")["groups"] == [] and search.find(svc, "  ")["count"] == 0


def test_one_part_failing_never_stops_the_rest(svc, monkeypatch):
    _fill(svc)
    from lifeos import todos

    def broken(*a, **k):
        raise RuntimeError("Google is down")
    monkeypatch.setattr(todos, "list_todos", broken)
    r = _labels(search.find(svc, "kitchen"))
    assert "To-dos" not in r and r["Home details"]


def test_search_is_for_grown_ups_only(svc):
    _fill(svc)
    c = client_for(svc)
    r = c.get("/api/search", params={"q": "passport"})
    assert r.status_code == 200 and r.json()["count"] >= 1
    c.post("/api/logout")
    assert c.get("/api/search", params={"q": "passport"}).status_code == 401
    c.post("/api/login", json={"key": "test-key", "person": "kids"})
    assert c.get("/api/search", params={"q": "passport"}).status_code == 401  # the kids' tablet
    c.post("/api/login", json={"key": "test-key", "person": "display"})
    assert c.get("/api/search", params={"q": "passport"}).status_code == 401  # the kitchen display
