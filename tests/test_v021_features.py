"""v0.21: the spreadsheet copy in Google Drive (what goes in, what never does, written as plain values), sharing
plans in, and (0.21.1) adding a to-do without waiting for the assistant."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_v016_features import client_for, household_svc  # noqa: E402

from lifeos import sheetcopy, workhours  # noqa: E402
from lifeos.integrations.google import DRIVE_FILE_SCOPE, Google  # noqa: E402


def seed(svc):
    household_svc(svc)
    svc.store.add_renewal("Car insurance", "2027-03-01", notes="Admiral")
    svc.store.log_chore("Empty the dishwasher", "Ava")
    svc.store.set_note("boiler", "Worcester Bosch, serviced in May")
    svc.store.set_note("alarm code", "1234")
    svc.store.put("bill", "octopus", {"provider": "Octopus Energy", "amount": 126.0, "account_password": "hunter2"})
    svc.store.put("manual", "stopcock", {"title": "Stopcock", "details": "Under the sink", "private": False})
    svc.store.put("manual", "safe", {"title": "Safe", "details": "Behind the picture", "private": True})
    svc.store.put("document", "passport", {"name": "Passports", "where": "Filing box"})
    svc.store.put("item", "tv", {"name": "TV", "value": 900})
    svc.store.put("box", "xmas", {"name": "Christmas lights", "where": "Loft"})
    svc.store.put("freezer", "chilli", {"name": "Chilli", "portions": 2})
    svc.store.put("sitter", "sheet", {"address": "1 High St", "wifi": "secret"})
    svc.store.put("parcel", "p1", {"what": "=HYPERLINK(\"http://evil\")", "status": "due"})
    workhours.save(svc, "me", {"mon": [["08:30", "17:30"]]})
    return svc


def all_text(tabs):
    return "\n".join(str(c) for rows in tabs.values() for r in rows for c in r)


def test_what_goes_in_the_copy_and_what_never_does(svc):
    tabs = sheetcopy.tabs(seed(svc))
    for t in ("Renewals", "Chores done", "Bills", "Home manual", "Parcels", "Work hours", "Saved facts"):
        assert t in tabs, t
    text = all_text(tabs)
    assert "Car insurance" in text and "Octopus Energy" in text and "Stopcock" in text and "Mon 08:30-17:30" in text
    assert "Worcester Bosch" in text
    for never in ("Passports", "TV", "Christmas lights", "Chilli", "1 High St", "Behind the picture", "hunter2", "1234"):
        assert never not in text, never
    assert tabs["Bills"][0][:3] == ["Id", "At", "Updated at"] and "Account password" not in tabs["Bills"][0]
    assert "=HYPERLINK" in text  # kept as plain text: the sheet is written RAW (see the next test)


class Call:
    def __init__(self, log, name, kw, result=None):
        self.log, self.name, self.kw, self.result = log, name, kw, result

    def execute(self, num_retries=0):
        self.log.append((self.name, self.kw))
        return self.result() if callable(self.result) else (self.result or {})


class FakeSheets:
    def __init__(self, tabs=()):
        self.log, self.tabs = [], {t: {"sheetId": i, "title": t, "gridProperties": {"rowCount": 1000, "columnCount": 26}}
                                    for i, t in enumerate(tabs)}

    def spreadsheets(self):
        return self

    def values(self):
        return self

    def create(self, body, fields):
        return Call(self.log, "create", body, {"spreadsheetId": "S1", "spreadsheetUrl": "https://docs.google.com/spreadsheets/d/S1"})

    def get(self, spreadsheetId, fields):
        return Call(self.log, "get", {"id": spreadsheetId},
                    lambda: {"sheets": [{"properties": p} for p in self.tabs.values()]})

    def batchUpdate(self, spreadsheetId, body):
        return Call(self.log, "values.batchUpdate" if "data" in body else "batchUpdate", body)

    def batchClear(self, spreadsheetId, body):
        return Call(self.log, "batchClear", body)


def test_google_writes_plain_values_adds_and_grows_tabs():
    fake = FakeSheets(tabs=["About", "Bills"])
    g = Google("", services={"tasks": None, "calendar": None, "gmail": None, "sheets": fake})
    assert g.has_sheets() and g.sheet_create("Life OS copy")["id"] == "S1"
    rows = [["Id", "What"]] + [[str(i), "=1+1"] for i in range(1200)]
    g.sheet_write("S1", {"About": [["Life OS copy", ""]], "Bills": rows, "Kids' routines": [["Child"], ["Ava"]]})
    calls = dict(fake.log[1:])
    reqs = calls["batchUpdate"]["requests"]
    added = [r["addSheet"]["properties"] for r in reqs if "addSheet" in r]
    assert added == [{"title": "Kids' routines", "gridProperties": {"rowCount": 100, "columnCount": 10, "frozenRowCount": 1}}]
    grown = [r["updateSheetProperties"]["properties"] for r in reqs if "updateSheetProperties" in r]
    assert grown == [{"sheetId": 1, "gridProperties": {"rowCount": 1221, "columnCount": 26}}]
    assert calls["batchClear"]["ranges"] == ["'About'", "'Bills'", "'Kids'' routines'"]
    body = calls["values.batchUpdate"]
    assert body["valueInputOption"] == "RAW"  # "=1+1" stays text, never a formula
    assert [d["range"] for d in body["data"]] == ["'About'!A1", "'Bills'!A1", "'Kids'' routines'!A1"]
    assert not Google("", services={"tasks": None, "calendar": None, "gmail": None}).has_sheets()
    assert DRIVE_FILE_SCOPE.endswith("/drive.file")  # only the files Life OS makes, never the rest of the Drive


def test_made_once_updated_when_something_changes_and_made_again_if_deleted(svc):
    seed(svc)
    me = svc.google.get("me")
    assert sheetcopy.status(svc)["on"] is False
    r = sheetcopy.turn(svc, True)
    assert r["on"] and r["name"] == "Joe" and r["url"] and not r["error"] and r["at"]
    (sid, sheet), = me.sheets.items()
    assert sheet["title"] == "Life OS copy" and list(sheet["tabs"])[0] == "About"
    assert "Car insurance" in all_text(sheet["tabs"])
    sheet["tabs"].clear()
    sheetcopy.run(svc)
    assert sheet["tabs"] == {}  # nothing changed: not written again
    svc.store.add_renewal("TV licence", "2027-06-30")
    sheetcopy.hourly(svc)
    assert "TV licence" in all_text(sheet["tabs"])
    me.sheets.clear()  # deleted in Google Drive
    sheetcopy.run(svc, force=True)
    assert len(me.sheets) == 1 and "TV licence" in all_text(next(iter(me.sheets.values()))["tabs"])
    sheetcopy.turn(svc, False)
    svc.store.add_renewal("Boiler service", "2027-05-01")
    sheetcopy.hourly(svc)
    assert "Boiler service" not in all_text(next(iter(me.sheets.values()))["tabs"])


def test_without_permission_it_says_what_to_do(svc):
    seed(svc)
    for g in svc.google.people.values():
        g.has_sheets = False
    r = sheetcopy.turn(svc, True)
    assert r["on"] and not r["can"] and "tick the Google Drive box" in r["error"] and "Google Sheets API" in r["error"]

    def broken(*a, **k):
        raise RuntimeError("<HttpError 403 when requesting https://sheets.googleapis.com/v4/spreadsheets returned "
                           "\"Google Sheets API has not been used in project 686327691400 before or it is disabled.\". "
                           "Details: accessNotConfigured>")
    svc.google.people["wife"].has_sheets = True
    svc.google.people["wife"].sheet_create = broken
    r = sheetcopy.run(svc, force=True)
    assert r["name"] == "Sue" and "apis/library/sheets.googleapis.com?project=686327691400" in r["error"]


def test_spreadsheet_routes(svc):
    from fastapi.testclient import TestClient

    from lifeos.app import create_app
    seed(svc)
    c = client_for(svc)
    assert c.get("/api/sheet-copy").json()["can"] is True
    r = c.post("/api/sheet-copy", json={"on": True}).json()
    assert r["on"] and r["name"] == "Joe"
    assert c.post("/api/sheet-copy").json()["at"]  # update now, no body
    assert c.post("/api/sheet-copy", json={"on": False}).json()["on"] is False
    tab = TestClient(create_app(svc, run_scheduler=False))
    assert tab.post("/api/login", json={"key": "test-key", "person": "kids"}).status_code == 200
    assert tab.get("/api/sheet-copy").status_code == 401


GEMINI_PLAN = """Here's a simple, family-friendly dinner plan for the week!

**Monday:** Chicken fajitas with peppers and onions
**Tuesday:** Spaghetti bolognese – a classic everyone loves
**Wednesday:** Salmon traybake with new potatoes
**Thursday:** Sausage and bean casserole
**Friday:** Homemade pizza night

### Shopping list
* Chicken breasts (4)
* 3 peppers
* Spaghetti
* Salmon fillets
* Sun-dried tomatoes (optional)
* Pizza bases

Enjoy your meals! Would you like recipes for any of these?"""


def test_a_shared_gemini_meal_plan_becomes_dinners_and_shopping(svc):
    from lifeos import braindump, household
    household_svc(svc)
    today = braindump._today(svc)
    r = braindump.split(svc, None, GEMINI_PLAN)
    dinners = [(i["text"], i["date"]) for i in r["items"] if i["kind"] == "dinner"]
    assert dinners == [("Chicken fajitas with peppers and onions", braindump._next("mon", today)),
                       ("Spaghetti bolognese", braindump._next("tue", today)),
                       ("Salmon traybake with new potatoes", braindump._next("wed", today)),
                       ("Sausage and bean casserole", braindump._next("thu", today)),
                       ("Homemade pizza night", braindump._next("fri", today))]
    shopping = [i["text"] for i in r["items"] if i["kind"] == "shopping"]
    assert shopping == ["Chicken breasts (4)", "3 peppers", "Spaghetti", "Salmon fillets", "Sun-dried tomatoes",
                        "Pizza bases"]
    assert not [i for i in r["items"] if i["kind"] in ("todo", "event")]  # no chat turned into jobs
    saved = braindump.save_items(svc, "me", r["items"], "shared note")
    assert sum(1 for a in saved["added"] if a["kind"] == "dinner") == 5
    plan = {m["day"]: m["dinner"] for m in household.week_meals(svc)}
    assert plan[braindump._next("tue", today)] == "Spaghetti bolognese"
    assert "Pizza bases" in [t["title"] for t in svc.google.get().list_tasks("Shopping")]


def test_day_on_its_own_line_ingredients_under_it_and_dinners_with_no_day(svc):
    from lifeos import braindump, household
    household_svc(svc)
    today = braindump._today(svc)
    text = """## Dinners this week
Saturday
Fish pie
- 400g fish pie mix
- Mashed potato
- Bake at 200C for 30 minutes until golden on top
Sunday
Roast chicken
## Other dinner ideas
- Veggie chilli
- Jacket potatoes
## To do
- Defrost the chicken on Saturday night"""
    items = braindump.split(svc, None, text)["items"]
    got = [(i["kind"], i["text"], i["date"]) for i in items]
    assert ("dinner", "Fish pie", braindump._next("sat", today)) in got
    assert ("dinner", "Roast chicken", braindump._next("sun", today)) in got
    assert ("shopping", "400g fish pie mix", "") in got and ("shopping", "Mashed potato", "") in got
    assert not any("Bake at" in t for _, t, _ in got)  # cooking steps left out
    assert ("dinner", "Veggie chilli", "") in got and ("dinner", "Jacket potatoes", "") in got
    assert any(k == "todo" and t.startswith("Defrost the chicken") for k, t, _ in got)
    saved = braindump.save_items(svc, "me", [i for i in items if i["kind"] == "dinner"], "shared note")
    days = {a["text"]: a["date"] for a in saved["added"]}
    assert days["Veggie chilli"] and days["Jacket potatoes"]  # no day given: the next free evenings
    assert len(set(days.values())) == 4
    plan = {m["day"]: m["dinner"] for m in household.week_meals(svc, days=14)}
    assert plan[days["Veggie chilli"]] == "Veggie chilli"


def test_lists_that_arent_about_food_keep_the_usual_rules(svc):
    from lifeos import braindump
    household_svc(svc)
    text = "Things for this week:\n- Monday: dentist at 3pm\n- Renew the car tax\n- We need bin bags and kitchen roll"
    got = {(i["kind"], i["text"]) for i in braindump.split(svc, None, text)["items"]}
    assert ("event", "Monday: dentist at 3pm") in got and ("todo", "Renew the car tax") in got
    assert ("shopping", "bin bags") in got and ("shopping", "kitchen roll") in got
    assert not any(k == "dinner" for k, _ in got)
    assert braindump.structured(svc, "Book the MOT, buy milk") is None  # not laid out: the plain rules


def test_a_google_keep_shopping_list_shared_in(svc):
    """Gemini puts shopping in Google Keep, which Life OS can't read (no Keep access for personal accounts); sharing
    the Keep list brings it in: the title says it's shopping, ticked items (☑) are left out."""
    from lifeos import braindump
    household_svc(svc)
    keep = "Shopping list:\n☐ Oat milk\n☐ Bin bags\n☑ Eggs\n☐ Fish fingers\n[x] Bread"
    items = braindump.split(svc, None, keep)["items"]
    assert [(i["kind"], i["text"]) for i in items] == [("shopping", "Oat milk"), ("shopping", "Bin bags"),
                                                       ("shopping", "Fish fingers")]
    weekly = braindump.split(svc, None, "Weekly shop:\n☐ Nappies\n☐ Calpol\n☐ Wipes")["items"]
    assert {i["kind"] for i in weekly} == {"shopping"}


# ---------- v0.21.1: adding a to-do is instant; the assistant sorts it afterwards ----------
class SlowSorter:
    """An assistant that takes a while (like Gemini when it's busy), then sorts the to-do properly."""
    name = "slow"

    def __init__(self, seconds=1.5, args=None):
        self.seconds, self.calls = seconds, 0
        self.args = args or {"title": "Book the Golf's service", "category": "Car", "priority": 2,
                             "timescale": "this_month", "due": "2027-01-15", "effort_min": 15,
                             "next_action": "Ring the garage for a date"}

    def chat(self, system, tools, prompt, on_tool, **kw):
        import time as _t
        self.calls += 1
        _t.sleep(self.seconds)
        on_tool(tools[0]["name"], dict(self.args))
        return ""


def _slow_app(svc, sorter):
    from lifeos.agent import Agent
    from lifeos.app import create_app
    from starlette.testclient import TestClient
    household_svc(svc)
    svc.settings.behaviour["auto_solve"] = False
    agent = Agent(svc, provider=sorter)
    c = TestClient(create_app(svc, agent=agent, run_scheduler=False))
    c.post("/api/login", json={"key": "test-key", "person": "me"})
    return c


def test_adding_a_todo_answers_at_once_and_the_assistant_sorts_it_after(svc):
    import time as _t

    from lifeos import todos
    sorter = SlowSorter()
    c = _slow_app(svc, sorter)
    started = _t.monotonic()
    r = c.post("/api/todos", json={"text": "Ring about the golf before Jan", "client_id": "a1"}).json()
    assert _t.monotonic() - started < 1.0  # nobody waits for the assistant
    assert r["sorting"] is True and r["id"] and r["title"] == "Ring about the golf before Jan"
    first_list = r["list"]
    todos.wait_for_sorting(10)
    mine = [t for t in todos.list_todos(svc) if "golf" in t["title"].lower()]
    assert len(mine) == 1  # moved, not copied
    t = mine[0]
    assert t["list"] == "Car" and t["title"] == "Book the Golf's service" and t["due"] == "2027-01-15"
    assert t["priority"] == 2 and t["next_action"] == "Ring the garage for a date"
    assert first_list != "Car" and not [x for x in svc.google.get().list_tasks(first_list) if "golf" in x["title"].lower()]
    assert any(e["kind"] == "todo_sorted" for e in svc.store.recent_events(20))
    assert sorter.calls == 1


def test_sorting_in_place_keeps_the_list_and_fills_in_the_details(svc):
    from lifeos import todos
    sorter = SlowSorter(0.2, {"title": "Fix the dripping bath tap", "category": "Home maintenance", "priority": 1,
                              "timescale": "this_week", "effort_min": 45, "next_action": "Check the washer size"})
    c = _slow_app(svc, sorter)
    r = c.post("/api/todos", json={"text": "bath tap leak"}).json()
    assert r["list"] == "Home maintenance" and r["sorting"]
    todos.wait_for_sorting(10)
    t = next(x for x in todos.list_todos(svc) if x["id"] == r["id"])  # same to-do, same id
    assert t["title"] == "Fix the dripping bath tap" and t["next_action"] == "Check the washer size"
    assert t["effort_min"] == 45 and t["priority"] == 1
    raw = next(x for x in svc.google.get().list_tasks("Home maintenance") if x["id"] == r["id"])
    assert "Next: Check the washer size" in (raw.get("notes") or "")  # readable in Google Tasks and by Gemini


def test_a_todo_changed_or_ticked_before_the_sorting_lands_is_left_alone(svc):
    from lifeos import todos
    household_svc(svc)
    t = todos.normalise(svc, todos.guess(svc, "bath tap leak"), "bath tap leak")
    filed = todos.file_todo(svc, t, "me", original="bath tap leak")
    svc.google.get().update_task(filed["list"], filed["id"], title="Get Dave to look at the bath tap")
    better = todos.normalise(svc, {"title": "Fix tap", "category": "DIY and projects"}, "bath tap leak")
    assert todos.apply_sort(svc, filed, better, "me", "bath tap leak") is None
    assert [x["title"] for x in svc.google.get().list_tasks(filed["list"])] == ["Get Dave to look at the bath tap"]
    svc.google.get().complete_task(filed["list"], filed["id"])
    assert todos.apply_sort(svc, filed, better, "me", "bath tap leak") is None


def test_the_same_add_sent_twice_is_added_once(svc):
    from lifeos import todos
    c = _slow_app(svc, SlowSorter(0.1, {"title": "Renew the TV licence", "category": "Admin and renewals"}))
    one = c.post("/api/todos", json={"text": "Renew the TV licence", "client_id": "phone-123"}).json()
    two = c.post("/api/todos", json={"text": "Renew the TV licence", "client_id": "phone-123"}).json()
    assert two["repeat"] is True and two["id"] == one["id"]
    todos.wait_for_sorting(10)
    assert len([t for t in todos.list_todos(svc) if "licence" in t["title"].lower()]) == 1
    assert not any("todo_add" in k for k in sheetcopy.tabs(svc))  # bookkeeping, not for the spreadsheet


def test_with_no_assistant_the_rules_file_it_and_nothing_is_left_to_sort(svc):
    c = _slow_app(svc, SlowSorter(0))
    svc.agent.provider = None
    r = c.post("/api/todos", json={"text": "Clean the oven"}).json()
    assert r["list"] == "Home maintenance" and "sorting" not in r


def test_sorting_calls_stop_at_the_tool_and_ask_gemini_to_think_briefly(svc):
    from google.genai import types
    from test_lifeos import ScriptedGemini, g_call

    from lifeos import todos
    from lifeos.agent import Agent
    from lifeos.providers import GeminiProvider
    household_svc(svc)
    gem = ScriptedGemini([[g_call("save_triage", {"title": "Book car service", "category": "Car", "priority": 2})]])
    agent = Agent(svc, provider=GeminiProvider(client=gem, model="m", model_deep="m", fallbacks=()))
    t = todos.triage(svc, agent, "book car service by Jan")
    assert t["category"] == "Car" and len(gem.calls) == 1  # no second request just to say "saved"
    cfg = gem.calls[0]["config"]
    assert cfg.tool_config.function_calling_config.mode == "ANY"
    assert cfg.thinking_config.thinking_level == types.ThinkingLevel.LOW


def test_a_gemini_model_that_refuses_the_thinking_level_is_asked_without_it(svc):
    from test_lifeos import ScriptedGemini, g_call

    from lifeos import todos
    from lifeos.agent import Agent
    from lifeos.providers import GeminiProvider

    class Picky(ScriptedGemini):
        def _gen(self, model, contents, config):
            if config.thinking_config is not None:
                self.calls.append({"model": model, "refused": True})
                e = RuntimeError("400 INVALID_ARGUMENT: Thinking level is not supported for this model.")
                e.code = 400
                raise e
            return super()._gen(model, contents, config)
    household_svc(svc)
    gem = Picky([[g_call("save_triage", {"title": "Clean the oven", "category": "Home maintenance"})]])
    agent = Agent(svc, provider=GeminiProvider(client=gem, model="m", model_deep="m", fallbacks=()))
    assert todos.triage(svc, agent, "clean oven")["category"] == "Home maintenance"
    assert [c.get("refused", False) for c in gem.calls] == [True, False]
