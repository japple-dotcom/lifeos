"""v0.26.1: the assistant's Markdown (**bold**, # headings, * bullets) never shows on screen."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_v016_features import client_for, household_svc  # noqa: E402

from lifeos import plaintext  # noqa: E402


def test_markdown_becomes_plain_words():
    md = "## Morning brief\n\n* **Calendar:** School run 08:15\n* Dinner: __Fish pie__\n- *Bins* out tonight\n\n---\nAll good"
    assert plaintext.clean(md) == "Morning brief\n\n• Calendar: School run 08:15\n• Dinner: Fish pie\n• Bins out tonight\n\nAll good"
    assert plaintext.clean("See [Octopus](https://octopus.energy) and use `Settings`") == \
        "See Octopus (https://octopus.energy) and use Settings"
    assert plaintext.clean("***Very*** important") == "Very important"


def test_ordinary_text_is_left_alone():
    for t in ["Swimming at 17:30 (Ava's kit is in the hall).\nBins go out tonight.", "2 * 3 = 6 and 4*5",
              "a renewal_task and snake_case_word", "Total: £5 * 2", ""]:
        assert plaintext.clean(t) == t


def test_a_saved_brief_and_reply_show_without_stars(svc):
    household_svc(svc)
    svc.store.add_brief("morning_brief", "**Bins** go out tonight.\n* *Swimming* at 17:30")
    assert svc.store.latest_brief()["text"] == "Bins go out tonight.\n• Swimming at 17:30"
    c = client_for(svc)
    assert c.get("/api/today").json()["brief"]["text"] == "Bins go out tonight.\n• Swimming at 17:30"


def test_the_assistant_answer_and_notifications_are_plain(svc, monkeypatch):
    from lifeos import agent as agent_mod
    from lifeos.tools import h_notify
    household_svc(svc)
    pushed = []
    monkeypatch.setattr(svc.notifier, "push", lambda msg, **kw: pushed.append((msg, kw)), raising=False)
    h_notify(svc, "**Heads up:** the *car insurance* renews soon", title="**Life OS**")
    assert pushed[-1][0] == "Heads up: the car insurance renews soon" and pushed[-1][1]["title"] == "Life OS"
    assert "never Markdown" in agent_mod.SYSTEM_TEMPLATE


def test_the_agent_cleans_what_the_model_says(svc):
    from lifeos.agent import Agent
    household_svc(svc)

    class Model:
        name = "fake"

        def chat(self, system, tools, prompt, on_tool, **kw):
            return "## Today\n**Bins** out tonight"
    a = Agent.__new__(Agent)
    a.svc, a.provider = svc, Model()
    assert a.run("brief") == "Today\nBins out tonight"


class _PushingAgent:
    """A model that sends the brief with notify_me and then says nothing (Gemini Flash-Lite often does)."""
    def __init__(self, svc, reply=""):
        self.svc, self.reply, self._pushed = svc, reply, []

    def run(self, prompt, deep=False, source=""):
        self.svc.store.log_event(f"agent_start:{source}", "[gemini] " + prompt[:50])
        self._pushed = ["Today: school run 08:15, bins out tonight.", "Decide: book the electrician?"]
        self.svc.store.log_event(f"agent_done:{source}", "[gemini] " + self.reply)
        return self.reply

    def pushed(self):
        return list(self._pushed)


def test_a_brief_sent_only_as_a_notification_still_shows_on_today(svc):
    from lifeos import doctor, scheduler
    household_svc(svc)
    svc.settings.behaviour["loops"] = {"morning_brief": {"cron": "30 6 * * mon-fri", "prompt": "Morning brief."}}
    scheduler.run_loop(_PushingAgent(svc, ""), "morning_brief", svc.settings.loops["morning_brief"])
    b = svc.store.latest_brief()
    assert b["name"] == "morning_brief" and b["text"].startswith("Today: school run 08:15")
    assert "Decide: book the electrician?" in b["text"]
    assert any(st == doctor.OK and "is on Today" in msg for st, msg in doctor.check_routines(svc))


def test_a_real_answer_is_kept_and_a_quiet_one_is_reported(svc):
    from lifeos import doctor, scheduler
    household_svc(svc)
    svc.settings.behaviour["loops"] = {"evening_reset": {"cron": "30 20 * * *", "prompt": "Evening reset."}}
    long = "Tomorrow: dentist at 10:30 for Leo, PE kit for Ava, and the bins (green) go out tonight."
    scheduler.run_loop(_PushingAgent(svc, long), "evening_reset", svc.settings.loops["evening_reset"])
    assert svc.store.latest_brief()["text"] == long

    class Quiet(_PushingAgent):
        def run(self, prompt, deep=False, source=""):
            self.svc.store.log_event(f"agent_start:{source}", "[gemini] x")
            self._pushed = []
            self.svc.store.log_event(f"agent_done:{source}", "[gemini] No action needed.")
            return "No action needed."
    scheduler.run_loop(Quiet(svc), "evening_reset", svc.settings.loops["evening_reset"])
    rows = doctor.check_routines(svc)
    assert any(st == doctor.WARN and "saved nothing" in msg and "No action needed" in msg for st, msg in rows)


def test_a_failed_brief_says_why(svc):
    from lifeos import doctor
    household_svc(svc)
    svc.settings.behaviour["loops"] = {"morning_brief": {"cron": "30 6 * * mon-fri", "prompt": "Morning brief."}}
    svc.store.log_event("agent_start:loop:morning_brief", "[gemini] Morning brief.")
    svc.store.log_event("loop_failed:morning_brief", "429 RESOURCE_EXHAUSTED quota")
    rows = doctor.check_routines(svc)
    assert rows[0][0] == doctor.FAIL and rows[0][1].startswith("Morning brief: didn't run on")


def test_the_real_agent_remembers_what_it_pushed(svc, monkeypatch):
    from lifeos.agent import Agent
    household_svc(svc)
    monkeypatch.setattr(svc.notifier, "push", lambda msg, **kw: None, raising=False)

    class Model:
        name = "fake"

        def chat(self, system, tools, prompt, on_tool, **kw):
            on_tool("notify_me", {"message": "**Bins** out tonight"})
            return ""
    a = Agent.__new__(Agent)
    a.svc, a.provider = svc, Model()
    assert a.run("brief", source="loop:morning_brief") == ""
    assert a.pushed() == ["Bins out tonight"]


def test_briefs_are_told_to_always_say_something(svc):
    from lifeos import scheduler
    household_svc(svc)
    seen = []

    class A(_PushingAgent):
        def run(self, prompt, deep=False, source=""):
            seen.append((source, prompt))
            return "Quiet day: nothing in the calendar. Bins are Thursday."
    scheduler.run_loop(A(svc), "evening_reset", {"prompt": "Evening reset."})
    scheduler.run_loop(A(svc), "inbox_triage", {"prompt": "Inbox triage."})
    assert "Never reply only 'No action needed'" in seen[0][1] and seen[1][1] == "Inbox triage."


def test_a_used_up_allowance_is_said_plainly(svc):
    from lifeos import doctor
    household_svc(svc)
    svc.settings.behaviour["loops"] = {"morning_brief": {"cron": "30 6 * * mon-fri", "prompt": "x"}}
    svc.store.log_event("agent_start:loop:morning_brief", "[gemini] x")
    svc.store.log_event("loop_failed:morning_brief", "429 RESOURCE_EXHAUSTED. {'error': {'code': 429}}")
    st, msg = doctor.check_routines(svc)[0]
    assert st == doctor.FAIL and "Gemini's free allowance was used up" in msg and "{" not in msg


def test_an_expired_google_sign_in_says_so_instead_of_nothing_to_do(svc, monkeypatch):
    household_svc(svc)
    from lifeos import todos

    class Expired:
        owner = "me"

        def list_tasks(self, name):
            raise Exception("invalid_grant: Token has been expired or revoked.")
    monkeypatch.setattr(todos, "_account", lambda svc: Expired())
    r = client_for(svc).get("/api/todos")
    assert r.status_code == 503 and "Reconnect in Settings, Google accounts" in r.json()["detail"]


def test_the_about_page_is_public_and_says_how_google_data_is_used():
    page = (Path(__file__).resolve().parents[1] / "web" / "about.html").read_text()
    assert 'id="privacy"' in page and "never sold" in page and "Limited Use" in page
    assert "@" not in page.split("<main>")[1].split("api-services-user-data-policy")[0]  # no email address on show


def test_your_own_google_tasks_show_in_life_os_and_tick_there(svc):
    """v0.26.5: dated reminders in My Tasks (left there for Gemini's reminder times) show in To-do and Today."""
    from datetime import date, timedelta
    from lifeos import bridge
    household_svc(svc)
    g = svc.google.people["me"]
    today = date.today().isoformat()
    g.add_task(bridge.DEFAULT_LIST, "Sort Coinbase account", due=today)
    g.add_task(bridge.DEFAULT_LIST, "Building control form", due=(date.today() - timedelta(days=2)).isoformat())
    svc.google.people["wife"].add_task(bridge.DEFAULT_LIST, "Sue's own reminder", due=today)
    c = client_for(svc)
    todos = c.get("/api/todos").json()["todos"]
    mine = [t for t in todos if t.get("reminder")]
    assert {t["title"] for t in mine} == {"Sort Coinbase account", "Building control form"}  # only your own
    assert all(t["bucket"] == "now" and t["list"] == bridge.DEFAULT_LIST for t in mine)
    assert {t["title"] for t in c.get("/api/today").json()["tasks"]} >= {"Sort Coinbase account", "Building control form"}
    tid = next(t["id"] for t in mine if t["title"] == "Sort Coinbase account")
    assert c.post("/api/todos/complete", json={"list_name": bridge.DEFAULT_LIST, "task_id": tid}).json()["ok"]
    assert [t["title"] for t in c.get("/api/todos").json()["todos"] if t.get("reminder")] == ["Building control form"]


def test_my_tasks_failing_never_hides_the_household_list(svc, monkeypatch):
    from lifeos import todos
    household_svc(svc)
    svc.google.get().add_task("Home maintenance", "Bleed the radiators")
    monkeypatch.setattr(todos, "my_tasks", lambda svc, person: (_ for _ in ()).throw(RuntimeError("boom")))
    got = client_for(svc).get("/api/todos").json()["todos"]
    assert [t["title"] for t in got] == ["Bleed the radiators"]


def test_today_lists_what_is_due_in_the_next_7_days(svc):
    """v0.26.6: dated jobs 1 to 7 days away, household and your own My Tasks, soonest first; never twice."""
    from datetime import timedelta
    from lifeos import bridge
    from lifeos.household import today_local
    household_svc(svc)
    g, day = svc.google.people["me"], today_local(svc.settings)
    for title, n in (("Gemma invoice", 3), ("Presentation", 2), ("Coinbase", -3), ("Next month", 8), ("In a week", 7)):
        g.add_task(bridge.DEFAULT_LIST, title, due=(day + timedelta(days=n)).isoformat())
    svc.google.people["wife"].add_task(bridge.DEFAULT_LIST, "Sue's own", due=(day + timedelta(days=2)).isoformat())
    r = client_for(svc).get("/api/today").json()
    assert [t["title"] for t in r["soon"]] == ["Presentation", "Gemma invoice", "In a week"] and r["soon_more"] == 0
    assert [t["title"] for t in r["tasks"]] == ["Coinbase"]
    for i in range(12):
        g.add_task(bridge.DEFAULT_LIST, f"Job {i}", due=(day + timedelta(days=4)).isoformat())
    r = client_for(svc).get("/api/today").json()
    assert len(r["soon"]) == 10 and r["soon_more"] == 5


def test_coming_back_to_the_app_reads_google_again(svc, monkeypatch):
    household_svc(svc)
    calls = []
    monkeypatch.setattr(svc.google, "forget_cached", lambda: calls.append(1), raising=False)
    c = client_for(svc)
    c.get("/api/todos"), c.get("/api/tasks?list_name=Shopping")
    assert not calls
    assert c.get("/api/todos?fresh=1").status_code == 200 and c.get("/api/tasks?list_name=Shopping&fresh=1").status_code == 200
    assert len(calls) == 2
