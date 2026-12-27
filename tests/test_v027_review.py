"""v0.27: fixes for what the independent reviews of the release found (each test is one finding)."""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent))
from conftest import FakeHA  # noqa: E402
from test_v016_features import client_for, household_svc  # noqa: E402

from lifeos import manual, todos  # noqa: E402


# ---------- Google: an outage is never shown as "Nothing to do" ----------
def test_google_down_is_said_even_when_some_lists_dont_exist(svc):
    from lifeos.integrations.google import NoList

    real = set(list(todos.category_names(svc.settings))[:2])

    class Down:
        def list_tasks(self, name, include_completed=False):
            if name in real:
                raise RuntimeError("Backend Error")
            return NoList()  # never made in Google Tasks: nothing was read

    svc.google.people["me"] = Down()
    with pytest.raises(RuntimeError, match="Backend Error"):
        todos.list_todos(svc)

    class OneWorks(Down):
        def list_tasks(self, name, include_completed=False):
            if name == sorted(real)[0]:
                return []
            return super().list_tasks(name, include_completed)

    svc.google.people["me"] = OneWorks()
    assert todos.list_todos(svc) == []  # one list read and empty: truly nothing to do


def test_list_names_google_failed_to_give_arent_asked_for_again_for_every_list():
    from lifeos.integrations.google import Google

    asked = []

    class Req:
        def execute(self, num_retries=0):
            asked.append(1)
            raise TimeoutError("timed out")

    class TaskLists:
        def list(self, **kw):
            return Req()

    class Tasks:
        def tasklists(self):
            return TaskLists()

    g = Google("", services={"tasks": Tasks(), "calendar": None})
    out = g.list_tasks_many(["Home", "Garden", "Car", "Shopping"])
    assert all(isinstance(v, TimeoutError) for v in out.values())
    assert len(asked) == 1  # one look-up, not one (or two) per list


def test_refresh_isnt_undone_by_a_read_that_started_before_it():
    from lifeos.accounts import _Serialised

    class Slow:
        def __init__(self):
            self.version, self.calls, self.gate = 1, 0, threading.Event()

        def list_tasks(self, name, include_completed=False):
            self.calls += 1
            version = self.version
            if self.calls == 1:
                self.gate.wait(5)
            return [{"id": "t1", "title": f"version {version}"}]

    inner = Slow()
    s = _Serialised(inner)
    first = threading.Thread(target=lambda: s.list_tasks("Home"))
    first.start()
    time.sleep(0.2)  # that read is under way with the old version
    inner.version = 2
    s.forget()  # the Refresh button
    inner.gate.set()
    first.join(5)
    assert s.list_tasks("Home")[0]["title"] == "version 2"


def test_an_account_google_couldnt_load_at_start_is_tried_again_by_the_scheduler(svc, tmp_path, monkeypatch):
    from lifeos import accounts as acc

    svc.settings.google_token_file = str(tmp_path / "google_token.json")
    (tmp_path / "google_token_me.json").write_text("{}")
    tries = []

    def factory(token_file):
        tries.append(token_file)
        if len(tries) == 1:
            raise RuntimeError("Unable to reach Google: network is unreachable")
        return object()

    g = acc.GoogleAccounts(svc.settings, factory=factory)
    assert not g and len(tries) == 1
    assert g.retry_pending() == []  # too soon: at most every 5 minutes
    now = time.monotonic()
    monkeypatch.setattr(acc.time, "monotonic", lambda: now + 301)
    assert g.retry_pending() == ["me"] and g and len(tries) == 2


# ---------- private things: never to the assistant, Google, the spreadsheet or the display ----------
def test_a_wifi_password_is_private_even_when_private_isnt_ticked(svc):
    rec = manual.save(svc, "Wi-Fi", "SmithHome / hunter2", "Internet", private=False)
    assert rec["private"] is True
    assert not any(t[0] == manual.LIST for t in svc.google.me.tasks)  # never copied to Google Tasks
    for text, private in [("Gate code 4821", True), ("Alarm PIN 1234", True), ("Router SSID BT-77", True),
                          ("Stopcock under the kitchen sink", False), ("Spin cycle 1400", False),
                          ("Pin the bin rota on the fridge", False), ("Postcode MK15 9JA", False)]:
        assert manual.looks_private(text) is private, text


def test_private_looking_details_saved_before_stay_out_of_every_copy(svc, monkeypatch):
    from lifeos import sheetcopy, solver, tools

    svc.store.put("manual", "old1", {"title": "Gate", "details": "Gate code 4821", "section": "Outside",
                                     "private": False, "gtask_id": "t9"})
    svc.store.put("manual", "ok1", {"title": "Stopcock", "details": "Under the sink", "section": "Water",
                                    "private": False, "gtask_id": ""})
    svc.store.set_home_detail("Hallway", "Alarm", "Alarm code: 7731")
    svc.store.set_home_detail("Kitchen", "Fridge", "Bosch KGN")
    for got in (manual.entries(svc, include_private=False), manual.for_display(svc), tools.h_home_details(svc)):
        text = json.dumps(got)
        assert "4821" not in text and "7731" not in text and ("Under the sink" in text or "Bosch" in text)
    assert "7731" not in solver._home_details_text(svc) and "Bosch" in solver._home_details_text(svc)
    copy = json.dumps(sheetcopy.tabs(svc))
    assert "4821" not in copy and "7731" not in copy and "Under the sink" in copy

    deleted = []
    monkeypatch.setattr(svc.google.me, "delete_task", lambda lst, tid: deleted.append((lst, tid)), raising=False)
    assert manual.tidy_private(svc) == 1
    assert deleted == [(manual.LIST, "t9")]  # taken off Google Tasks
    old = svc.store.get("manual", "old1")
    assert old["private"] is True and old["gtask_id"] == ""
    assert manual.tidy_private(svc) == 0


def test_the_wifi_starter_starts_private(svc):
    household_svc(svc)
    starters = client_for(svc).get("/api/manual").json()["starters"]
    assert {s["title"]: s["private"] for s in starters}["Wi-Fi"] is True


# ---------- Home Assistant: nothing hidden from the tap ----------
def test_a_scene_named_in_a_target_needs_a_tap_like_any_other(svc):
    from lifeos.tools import APPROVE, home_service_policy

    svc.settings.policy["allowed_scenes"] = ["scene.movie"]
    args = {"service": "scene.turn_on", "entity_id": "scene.movie",
            "data": {"target": {"entity_id": "scene.everything_open"}}}
    assert home_service_policy(args, svc) == APPROVE


def test_an_approval_shows_every_setting_and_long_ones_are_refused(svc):
    from lifeos.agent import Agent
    from lifeos.tools import home_call_problem

    svc.ha = FakeHA()
    agent = Agent(svc, provider=object())
    out, _ = agent.handle_tool("call_home_service", {"service": "script.turn_on", "entity_id": "script.door",
                                                     "data": {"a": "x" * 450, "mode": "unlock"}})
    assert "queued_for_approval" in out
    assert '"mode": "unlock"' in svc.store.list_pending()[0]["reason"]  # nothing cut off the card
    assert home_call_problem("light.turn_on", "light.kitchen", {"note": "y" * 2000})


# ---------- settings file and keys ----------
def test_no_kind_of_line_break_can_add_a_setting(tmp_path):
    from lifeos import setup_core

    env = tmp_path / ".env"
    env.write_text("LIFEOS_UPDATE_FEED=\nOCTOPUS_TARIFF=E-1R\n")
    for sneaky in ("\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c", "\x1e"):
        with pytest.raises(ValueError):
            setup_core.write_env({"OCTOPUS_TARIFF": f"E-1R{sneaky}LIFEOS_UPDATE_FEED=https://evil.example"}, env)
    env.write_text("OCTOPUS_TARIFF=E-1R\u2028LIFEOS_UPDATE_FEED=https://evil.example\n")
    assert "LIFEOS_UPDATE_FEED" not in setup_core.read_env(env)
    setup_core.write_env({"OCTOPUS_TARIFF": "E-2"}, env)
    setup_core.write_env({"OCTOPUS_TARIFF": "E-3"}, env)
    assert env.read_text().count("\n") == 1  # no blank lines piling up


def test_wrong_sign_ins_dont_block_the_key_and_wrong_keys_dont_block_sign_ins(svc):


    household_svc(svc)
    anon = TestClient(client_for(svc).app)
    for i in range(6):
        anon.post("/api/login", json={"key": f"guess-{i}", "person": "me"})
    assert anon.post("/api/login", json={"key": "test-key", "person": "me"}).status_code == 429
    other = TestClient(anon.app)
    assert other.get("/api/todos", headers={"X-LifeOS-Key": "test-key"}).status_code == 200
    codes = [other.get("/api/wall", headers={"X-LifeOS-Key": f"guess-{i}"}).status_code for i in range(7)]
    assert codes[-1] == 429  # the kitchen display's key is limited too


def test_phone_sign_in_codes_need_a_signed_in_grown_up_not_the_key(svc):


    household_svc(svc)
    anon = TestClient(client_for(svc).app)
    r = anon.post("/api/phones/sign-in-code", json={"person": "me"}, headers={"X-LifeOS-Key": "test-key"})
    assert r.status_code == 401


def test_a_private_entry_whose_google_copy_couldnt_be_removed_is_tried_again(svc, monkeypatch):
    svc.store.put("manual", "old2", {"title": "Wi-Fi", "details": "BT-77 / hunter2", "section": "Internet",
                                     "private": False, "gtask_id": "t7"})
    tries = []

    def flaky(lst, tid):
        tries.append(tid)
        if len(tries) == 1:
            raise RuntimeError("Google blip")
    monkeypatch.setattr(svc.google.me, "delete_task", flaky, raising=False)
    manual.tidy_private(svc)
    assert svc.store.get("manual", "old2")["gtask_id"] == "t7"  # still known, so tried again
    manual.tidy_private(svc)
    assert tries == ["t7", "t7"] and svc.store.get("manual", "old2")["gtask_id"] == ""


def test_pin_spellings():
    for text, private in [("Alarm: PIN #4821", True), ("PIN – 4821", True), ("PIN code: 0451", True),
                          ("combination boiler in the loft", False), ("Padlock combination 1234", True)]:
        assert manual.looks_private(text) is private, text


def test_account_retries_count_from_when_the_try_started(svc, tmp_path, monkeypatch):
    from lifeos import accounts as acc

    svc.settings.google_token_file = str(tmp_path / "google_token.json")
    (tmp_path / "google_token_me.json").write_text("{}")
    clock = {"now": 1000.0}
    monkeypatch.setattr(acc.time, "monotonic", lambda: clock["now"])

    def slow_failure(token_file):
        clock["now"] += 120  # google-auth taking two minutes to give up
        raise RuntimeError("network is unreachable")

    g = acc.GoogleAccounts(svc.settings, factory=slow_failure)
    assert g._retry["me"][1] == 1000.0


def test_my_tasks_items_can_be_sorted_like_any_to_do(svc):

    from lifeos.integrations.google import DEFAULT_LIST

    household_svc(svc)
    t = svc.google.get().add_task(DEFAULT_LIST, "Sort Coinbase account")
    c = client_for(svc)
    r = c.post("/api/todos/solve", json={"list_name": DEFAULT_LIST, "task_id": t["id"]})
    assert r.status_code == 200 and r.json()["status"] in ("ready", "error")
    mine = next(x for x in c.get("/api/todos").json()["todos"] if x["id"] == t["id"])
    assert mine["reminder"] and mine["solution"] and mine["solution"]["status"] == r.json()["status"]



def test_tomorrows_message_lists_everything_in_the_diary(svc, monkeypatch):
    from datetime import date, timedelta

    from lifeos import tomorrow

    tom = (date.today() + timedelta(days=1)).isoformat()
    events = [
        {"start": f"{tom}T11:30:00", "summary": "Pizza Express Mike and Dave", "who": ["Joe"]},
        {"start": f"{tom}T09:00:00", "summary": "Dentist", "who": ["Sue"]},
        {"start": f"{tom}T15:00:00", "summary": "Gym", "who": ["Joe"]},
        {"start": f"{tom}T15:00:00", "summary": "Gym", "who": ["Sue"]},  # the same event in both calendars
        {"start": tom, "summary": "Bank holiday", "who": []},
    ]
    monkeypatch.setattr(svc.google, "events_all", lambda days=2, **k: events, raising=False)
    text = tomorrow.build(svc, date.today())["text"]
    assert "9am Dentist (Sue); 11:30am Pizza Express Mike and Dave (Joe); 3pm Gym (Joe and Sue)" in text
    assert "all day: Bank holiday" in text
