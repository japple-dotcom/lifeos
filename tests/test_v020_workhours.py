"""Work hours: each grown-up's usual hours count as busy wherever Life OS looks for a free time, except on their days
off (an all-day "Annual leave"/"Day off" entry) and, if chosen, bank holidays. Night shifts run into the next day."""
from __future__ import annotations

import json
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_v016_features import client_for, ev, household_svc  # noqa: E402
from test_v020_features import next_weekday, today  # noqa: E402

from lifeos import scheduling, workhours  # noqa: E402

OFFICE = [["08:30", "17:30"]]
WEEK = {"mon": OFFICE, "tue": OFFICE, "wed": OFFICE, "thu": OFFICE, "fri": OFFICE}


def no_feed(svc, holidays=()):
    """Bank holidays as if gov.uk had just been read (tests never go online)."""
    svc.store.set_state("bank_holidays", json.dumps({"fetched": today(svc).isoformat(),
                                                     "england-and-wales": [[d, "Test bank holiday"] for d in holidays]}))


def within(slot, day, a, b, tz):
    s = datetime.fromisoformat(slot["start"])
    s = s if s.tzinfo else s.replace(tzinfo=tz)
    return s.date() == day and datetime.combine(day, time.fromisoformat(a), tz) <= s < datetime.combine(day, time.fromisoformat(b), tz)


def test_saving_checks_the_times(svc):
    household_svc(svc)
    v = workhours.save(svc, "me", {"mon": [["13:30", "18:00"], ["08:30", "12:30"]], "thu": [{"start": "20:00", "end": "08:00"}]})
    assert v["days"]["mon"] == [["08:30", "12:30"], ["13:30", "18:00"]]  # sorted
    assert v["days"]["thu"] == [["20:00", "08:00"]] and v["bank_holidays_off"] is True
    assert workhours.summary(v) == "Mon 08:30-12:30, 13:30-18:00, Thu 20:00-08:00"
    assert workhours.summary(workhours.save(svc, "wife", WEEK)) == "Mon to Fri 08:30-17:30"
    for bad in ({"mon": [["8.30", "17:30"]]}, {"mon": [["09:00", "09:00"]]}, {"mon": [["08:00", "12:00"], ["11:00", "15:00"]]},
                {"mon": [["20:00", "06:00"], ["21:00", "23:00"]]}, {"mon": [["06:00", "07:00"], ["08:00", "09:00"],
                                                                     ["10:00", "11:00"], ["12:00", "13:00"]]}):
        with pytest.raises(ValueError):
            workhours.save(svc, "me", bad)
    with pytest.raises(ValueError):
        workhours.save(svc, "Ava", WEEK)  # grown-ups only
    with pytest.raises(ValueError):
        workhours.save(svc, "me", WEEK, region_name="wales")
    assert workhours.cfg(svc)["me"]["days"]["thu"] == [["20:00", "08:00"]]  # the bad saves changed nothing


def test_work_hours_are_busy_for_free_times_and_who_is_in(svc):
    household_svc(svc)
    no_feed(svc)
    tz = scheduling._tz(svc.settings)
    assert scheduling.free_slots(svc, 120, 3, people=["Joe"])  # nothing set: weekdays are free
    workhours.save(svc, "me", WEEK)
    slots = scheduling.free_slots(svc, 120, 20, people=["Joe"], one_per_day=False, horizon_days=14)
    assert slots
    holidays = workhours.bank_holidays(svc)  # WEEK has bank holidays off: those weekdays are free (Christmas, say)
    for s in slots:
        d = datetime.fromisoformat(s["start"]).date()
        if d.weekday() < 5 and d.isoformat() not in holidays:
            assert not within(s, d, "06:30", "17:30", tz), s  # a 2-hour visit can't overlap 08:30-17:30
    # Sue is in while Joe's at work, so a weekday visit still works for the household, and she's the one home.
    wed = next_weekday(today(svc), 2)
    at = datetime.combine(wed, time(10), tz)
    free = scheduling.who_free(svc, at, at + timedelta(hours=1), prefer="Joe")
    assert free["free"] == ["Sue"] and free["in"] == "Sue" and free["busy"] == ["Joe"]
    workhours.save(svc, "wife", WEEK)
    assert scheduling.who_free(svc, at, at + timedelta(hours=1))["free"] == []
    late = datetime.combine(wed, time(18), tz)
    assert scheduling.who_free(svc, late, late + timedelta(hours=1))["free"] == ["Joe", "Sue"]


def test_annual_leave_frees_the_day_but_a_holiday_away_does_not(svc):
    household_svc(svc)
    no_feed(svc)
    tz = scheduling._tz(svc.settings)
    workhours.save(svc, "me", WEEK)
    wed = next_weekday(today(svc), 2)
    if (wed - today(svc)).days < 3:
        wed += timedelta(days=7)
    svc.google.get("me")._events.append(ev("Annual leave", wed, "", ""))
    at = datetime.combine(wed, time(11), tz)
    assert "Joe" in scheduling.who_free(svc, at, at + timedelta(hours=1))["free"]
    slots = scheduling.free_slots(svc, 120, 500, people=["Joe"], one_per_day=False)  # bank holidays fill 30
    assert any(datetime.fromisoformat(s["start"]).date() == wed for s in slots)
    thu = wed + timedelta(days=1)
    svc.google.get("me")._events.append(ev("Holiday in Cornwall", thu, "", ""))
    at = datetime.combine(thu, time(19), tz)
    assert "Joe" not in scheduling.who_free(svc, at, at + timedelta(hours=1))["free"]  # away all day, evening too


def test_night_shifts_run_into_the_next_morning(svc):
    household_svc(svc)
    no_feed(svc)
    tz = scheduling._tz(svc.settings)
    workhours.save(svc, "wife", {"thu": [["19:30", "07:30"]]})
    thu = next_weekday(today(svc), 3)
    busy = scheduling.busy_times(svc, 10)["Sue"]
    assert (datetime.combine(thu, time(19, 30), tz), datetime.combine(thu + timedelta(days=1), time(7, 30), tz)) in busy
    six = datetime.combine(thu + timedelta(days=1), time(6), tz)
    assert scheduling.who_free(svc, six, six + timedelta(minutes=30))["busy"] == ["Sue"]
    eight = six.replace(hour=8)
    assert "Sue" in scheduling.who_free(svc, eight, eight + timedelta(minutes=30))["free"]


def test_bank_holidays_off_unless_they_work_them(svc):
    household_svc(svc)
    tz = scheduling._tz(svc.settings)
    mon = next_weekday(today(svc), 0)
    no_feed(svc, [mon.isoformat()])
    workhours.save(svc, "me", WEEK)
    at = datetime.combine(mon, time(11), tz)
    assert "Joe" in scheduling.who_free(svc, at, at + timedelta(hours=1))["free"]
    workhours.save(svc, "me", WEEK, bank_holidays_off=False)
    assert "Joe" in scheduling.who_free(svc, at, at + timedelta(hours=1))["busy"]
    assert workhours.next_holiday(svc) == {"date": mon.isoformat(), "name": "Test bank holiday"}


class Feed:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, 0

    def get(self, url, **kw):
        self.calls += 1
        assert url == "https://www.gov.uk/bank-holidays.json" and kw.get("follow_redirects") is False
        if not self.ok:
            raise OSError("offline")
        data = {k: {"division": k, "events": [{"title": "Christmas Day", "date": "2030-12-25", "notes": "", "bunting": True},
                                              {"title": "St Andrew’s Day" if k == "scotland" else "Boxing Day",
                                               "date": "2030-11-29" if k == "scotland" else "2030-12-26"}]}
                for k in workhours.REGIONS}
        return type("R", (), {"status_code": 200, "json": lambda self: data})()


def test_bank_holidays_come_from_gov_uk_once_a_week_with_a_fallback(svc):
    household_svc(svc)
    d = today(svc)
    offline = Feed(ok=False)
    first = workhours.holiday_list(svc, offline, d)
    assert ("2026-12-25", "Christmas Day") in first  # the list Life OS came with
    workhours.holiday_list(svc, offline, d)
    assert offline.calls == 1  # an offline computer isn't kept waiting: one try a day
    feed = Feed()
    workhours.holiday_list(svc, feed, d)
    assert feed.calls == 0
    got = workhours.holiday_list(svc, feed, d + timedelta(days=1))
    assert feed.calls == 1 and got == [("2030-12-25", "Christmas Day"), ("2030-12-26", "Boxing Day")]
    workhours.holiday_list(svc, feed, d + timedelta(days=5))
    assert feed.calls == 1  # kept for a week
    workhours.save(svc, "me", WEEK, region_name="scotland")
    assert ("2030-11-29", "St Andrew's Day") in workhours.holiday_list(svc, feed, d + timedelta(days=5))


def test_work_hours_settings_routes(svc):
    from fastapi.testclient import TestClient

    from lifeos.app import create_app
    household_svc(svc)
    no_feed(svc)
    c = client_for(svc)
    r = c.get("/api/work-hours").json()
    assert [p["name"] for p in r["people"]] == ["Joe", "Sue"] and r["me"] == "me" and r["region"] == "england-and-wales"
    assert r["people"][0]["summary"] == "No work hours set"
    r = c.post("/api/work-hours", json={"person": "wife", "days": {"tue": [["09:15", "14:45"]]}, "bank_holidays_off": False,
                                         "region": "northern-ireland"}).json()
    sue = r["people"][1]
    assert sue["days"]["tue"] == [["09:15", "14:45"]] and sue["bank_holidays_off"] is False and r["region"] == "northern-ireland"
    assert sue["summary"] == "Tue 09:15-14:45"
    bad = c.post("/api/work-hours", json={"person": "me", "days": {"mon": [["9am", "5pm"]]}})
    assert bad.status_code == 400 and "08:30" in bad.json()["detail"]
    tab = TestClient(create_app(svc, run_scheduler=False))
    assert tab.post("/api/login", json={"key": "test-key", "person": "kids"}).status_code == 200
    assert tab.get("/api/work-hours").status_code == 401
    assert tab.post("/api/work-hours", json={"person": "me", "days": {}}).status_code == 401


def test_work_hours_without_google_still_count(svc):
    household_svc(svc)
    no_feed(svc)
    svc.google = None
    workhours.save(svc, "me", WEEK)
    assert scheduling.busy_times(svc, 7).get("Joe")
