"""v0.27.3: What should I do now?"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
from test_v016_features import client_for, household_svc  # noqa: E402

from lifeos import donow  # noqa: E402

UK = ZoneInfo("Europe/London")


def todo(title, category="Errands", effort=30, days=None, bucket="this_week", priority=3, **kw):
    return {"id": title, "list": category, "title": title, "category": category, "effort_min": effort, "days": days,
            "bucket": bucket, "priority": priority, "quick": effort <= 15, "next_action": "", "request": None,
            "solution": None, **kw}


ITEMS = [
    todo("Dump trip - plasterboard", "Errands", 60, days=0),
    todo("Sort Coinbase account", "Admin and renewals", 30, days=-4),
    todo("Call the dentist", "Health and appointments", 10, days=2),
    todo("Clear out toys in playroom", "Home maintenance", 45, days=0),
    todo("Trim the hedge", "Garden", 60, bucket="this_month"),
    todo("Repaint the hall", "DIY and projects", 240, bucket="this_month"),
]


def test_what_each_job_needs():
    assert donow.needs(ITEMS[0])["place"] == "out"
    assert donow.needs(ITEMS[1])["place"] == "computer"
    assert donow.needs(ITEMS[2])["call"]
    assert donow.needs(ITEMS[3])["place"] == "home"
    assert donow.needs(ITEMS[4])["garden"]


def test_an_hour_at_the_computer_in_the_evening(svc):
    s = donow.suggest(svc, "me", minutes=60, place="computer", items=ITEMS,
                      now=datetime(2026, 12, 28, 20, 30, tzinfo=UK))
    assert [p["title"] for p in s["picks"]] == ["Sort Coinbase account"]
    assert "overdue by 4 days" in s["picks"][0]["why"]


def test_middle_of_a_weekday_out_and_about(svc):
    s = donow.suggest(svc, "me", minutes=90, items=ITEMS, now=datetime(2026, 12, 29, 12, 0, tzinfo=UK))
    titles = [p["title"] for p in s["picks"]]
    assert "Dump trip - plasterboard" in titles and "Repaint the hall" not in titles  # 4 hours doesn't fit


def test_late_at_night_errands_calls_and_the_garden_wait(svc):
    s = donow.suggest(svc, "me", minutes=120, items=ITEMS, now=datetime(2026, 12, 28, 23, 40, tzinfo=UK))
    picks = {p["title"] for p in s["picks"]}
    later = {p["title"]: p["not_now"] for p in s["later"]}
    assert picks == {"Sort Coinbase account"}
    assert "Dump trip - plasterboard" in later or "Clear out toys in playroom" in later


def test_the_app_asks_and_the_assistant_can_too(svc):
    from lifeos.tools import h_suggest_now
    household_svc(svc)
    r = client_for(svc).get("/api/now?minutes=60&place=any")
    assert r.status_code == 200 and {"lead", "picks", "later"} <= set(r.json())
    assert "answer" in h_suggest_now(svc, minutes=30)
