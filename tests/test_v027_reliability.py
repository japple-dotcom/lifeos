"""v0.27 reliability fixes found by the reliability review: notifications, repeats, renewals, calendars, accounts."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_v016_features import household_svc  # noqa: E402


class _Store:
    def __init__(self, subs):
        self.subs, self.deleted = subs, []

    def subscriptions(self, person=None):
        return [s for s in self.subs if person in (None, s["person"])]

    def delete_subscription(self, endpoint):
        self.deleted.append(endpoint)


def test_one_phone_failing_never_stops_the_others(tmp_path):
    from lifeos.integrations.webpush import WebPusher
    tried = []

    def send(sub, payload):
        tried.append(sub["person"])
        if sub["person"] == "me":
            raise ConnectionError("reset by peer")
        return 201
    store = _Store([{"person": "me", "endpoint": "a", "keys": {}}, {"person": "wife", "endpoint": "b", "keys": {}}])
    p = WebPusher(store, str(tmp_path / "vapid.pem"), sender=send)
    assert p.push("Bins tonight") == 1 and tried == ["me", "wife"]


def test_overnight_notifications_are_kept_until_the_morning_one_gets_through(svc, monkeypatch):
    from lifeos import household

    class Phones:
        def __init__(self):
            self.ok, self.sent = False, []

        def push(self, message, title="Life OS", priority=3, actions=None, tags=None):
            if not self.ok:
                return 0
            self.sent.append(title)
            return 1
    inner = Phones()
    q = household.QuietHours(inner, svc)
    monkeypatch.setattr(household, "in_quiet_hours", lambda *a, **k: True)
    q.push("Recycling out", title="Bins")
    q.push("Parcel today", title="Parcels", actions=[{"action": "view", "label": "Open", "url": "/app/"}])
    assert len(svc.store.held_notifications()) == 2  # a link-only notification waits for the morning too
    monkeypatch.setattr(household, "in_quiet_hours", lambda *a, **k: False)
    monkeypatch.setattr(svc.store, "subscriptions", lambda person=None: [{"person": "me"}])
    assert q.flush() == 0 and len(svc.store.held_notifications()) == 2  # no phone reached: kept
    inner.ok = True
    assert q.flush() == 2 and svc.store.held_notifications() == [] and inner.sent == ["Overnight (2)"]


def test_a_repeating_job_comes_back_even_if_google_failed_the_first_time(svc):
    from lifeos import todos
    household_svc(svc)
    g = svc.google.get()
    t = g.add_task("Home maintenance", "Change the water filter", "", "2027-01-05")
    meta = {"list_name": "Home maintenance", "recurrence": "monthly", "category": "Home maintenance"}
    svc.store.set_task_meta("me", t["id"], **meta)
    g.complete_task("Home maintenance", t["id"])  # ticked in the Google Tasks app
    real_add = g.add_task
    calls = {"n": 0}

    def flaky_add(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("503 from Google")
        return real_add(*a, **k)
    g.add_task = flaky_add
    current = {**t, "title": "Change the water filter", "due": "2027-01-05"}
    try:
        todos.after_done(svc, "Home maintenance", t["id"], meta, current, by="Google Tasks")
    except RuntimeError:
        pass
    assert not svc.store.task_meta("me")[("me", t["id"])].get("done_at")  # not marked done: tried again next time
    todos.after_done(svc, "Home maintenance", t["id"], meta, current, by="Google Tasks")
    nxt = [x for x in g.list_tasks("Home maintenance") if x["title"] == "Change the water filter" and x["id"] != t["id"]]
    assert len(nxt) == 1


def test_a_renewal_to_do_that_failed_is_tried_again_tomorrow(svc):
    from datetime import date, timedelta

    from lifeos import household
    household_svc(svc)
    due = date.today() + timedelta(days=20)
    svc.store.add_renewal("Car insurance", due.isoformat())
    g = svc.google.get()
    real = g.add_task
    g.add_task = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Google down"))
    household.check_renewals(svc)
    assert not svc.store.renewals()[0]["reminded_for"]
    g.add_task = real
    household.check_renewals(svc)
    assert svc.store.renewals()[0]["reminded_for"] == due.isoformat()


def test_long_calendar_windows_are_read_to_the_end_in_uk_time():
    from googleapiclient.discovery import build
    from googleapiclient.http import HttpMockSequence

    from lifeos.integrations import google as G

    def ev(i):
        return {"id": f"e{i}", "summary": f"Event {i}", "start": {"dateTime": "2027-01-05T09:00:00Z"},
                "end": {"dateTime": "2027-01-05T10:00:00Z"}}
    http = HttpMockSequence([
        ({"status": "200"}, json.dumps({"items": [ev(i) for i in range(250)], "nextPageToken": "p2"})),
        ({"status": "200"}, json.dumps({"items": [ev(i) for i in range(250, 300)]})),
    ])
    cal = build("calendar", "v3", http=http, cache_discovery=False, static_discovery=True)
    g = G.Google("", services={"tasks": None, "calendar": cal})
    got = g.events(days=57)
    assert len(got) == 300
    assert all("timeZone=Europe%2FLondon" in uri for uri, *_ in http.request_sequence)


def test_an_account_google_couldnt_reach_at_start_up_is_tried_again(svc, tmp_path, monkeypatch):
    from lifeos.accounts import GoogleAccounts
    svc.settings.google_token_file = str(tmp_path / "secrets" / "google_token.json")
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "google_token_me.json").write_text("{}")
    tries = {"n": 0}

    class Account:
        has_gmail = True

    def factory(path):
        tries["n"] += 1
        if tries["n"] == 1:
            raise OSError("Temporary failure in name resolution")
        return Account()
    accounts = GoogleAccounts(svc.settings, factory=factory)
    assert "me" not in accounts.people
    import time
    accounts._retry["me"] = (accounts._retry["me"][0], time.monotonic() - 301)  # as if 5 minutes had passed
    assert accounts.get("me") is not None and tries["n"] == 2


def test_a_revoked_sign_in_is_not_tried_again(svc, tmp_path):
    from lifeos.accounts import GoogleAccounts
    svc.settings.google_token_file = str(tmp_path / "secrets" / "google_token.json")
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "google_token_me.json").write_text("{}")

    def factory(path):
        raise RuntimeError("invalid_grant: Token has been expired or revoked.")
    accounts = GoogleAccounts(svc.settings, factory=factory)
    assert accounts._retry == {}


def test_stuck_options_are_cleared_at_start_up(svc):
    from lifeos.app import create_app
    svc.store.set_solution("me", "t1", "working", {})
    create_app(svc, run_scheduler=False)
    sol = svc.store.solutions("me")["t1"]
    assert sol["status"] == "error" and "restarted" in sol["error"]


def test_one_day_marks_are_tidied_after_a_month(svc):
    svc.store.set_state("tomorrow_sent:2020-01-01", "1")
    svc.store.set_state("allowance_paid:Ava:2020-01", "1")
    svc.store._exec("UPDATE sync_state SET updated_at='2020-01-01T00:00:00+00:00'")
    svc.store.prune()
    assert svc.store.get_state("tomorrow_sent:2020-01-01") == ""
    assert svc.store.get_state("allowance_paid:Ava:2020-01") == "1"  # not a one-day mark: kept


def test_skipped_and_failed_jobs_are_written_down(svc):
    from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_MISSED, JobExecutionEvent

    from lifeos import scheduler

    class Sched:
        def add_listener(self, fn, mask):
            self.fn = fn
    s = Sched()
    scheduler._watch(s, svc)
    s.fn(JobExecutionEvent(EVENT_JOB_MISSED, "bins", None, None))
    s.fn(JobExecutionEvent(EVENT_JOB_ERROR, "renewals", None, None, exception=RuntimeError("boom")))
    kinds = [e["kind"] for e in svc.store.recent_events(5)]
    assert "job_missed" in kinds and "job_error" in kinds
