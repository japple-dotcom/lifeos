"""End-to-end: drives the real app in Chrome against demo mode, like a person tapping through it.

Skipped automatically when Playwright or Chrome isn't installed. To run:
    pip install playwright && python -m playwright install chromium
    python -m pytest -q tests/test_e2e_browser.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sys
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
playwright = pytest.importorskip("playwright.sync_api")
CHROME = os.getenv("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def base_url():
    port = _free_port()
    os.environ["LIFEOS_DEMO_PORT"] = str(port)
    os.environ["LIFEOS_DEMO_REPLY_SECONDS"] = "2"  # the pretend electrician answers quickly
    os.environ["LIFEOS_DEMO_WATCH_SECONDS"] = "1"
    sys.path.insert(0, str(ROOT / "scripts"))
    import importlib

    import demo
    importlib.reload(demo)
    import uvicorn

    app, svc = demo.build()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{port}", svc
    server.should_exit = True
    t.join(timeout=5)


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"]) if CHROME else p.chromium.launch()
        except Exception as e:  # no browser available on this machine
            pytest.skip(f"Chrome not available: {e}")
        yield b
        b.close()


# v0.27: tests that fake answers (page.context.route) run without the service worker: once it controls the page (it
# installs within a second now), Chromium sends the page's requests through it, past Playwright's interception.
def _phone(browser, service_workers="allow"):
    # bypass_csp: Playwright's string waits (wait_for_function) evaluate text, which the app's policy forbids;
    # test_the_app_runs_under_its_content_security_policy checks the app itself with the policy on
    ctx = browser.new_context(bypass_csp=True, viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                              locale="en-GB", service_workers=service_workers)
    page = ctx.new_page()
    page.on("dialog", lambda d: d.accept())
    return ctx, page


def _expand_todos(page):
    """v0.26: to-do rows are one line; open them all to reach their buttons."""
    page.evaluate("document.querySelectorAll('.todo-open[aria-expanded=false]').forEach((b) => b.click())")


def _home(page, tile, row):
    """v0.26: Home > a tile > a row (each part of Home is its own page)."""
    page.get_by_role("link", name="Home", exact=True).click()
    page.get_by_role("link", name=re.compile("^" + re.escape(tile))).click()
    page.get_by_role("link", name=re.compile("^" + re.escape(row))).click()


def _settings(page, row):
    """v0.26: Settings (the initial at the top of each tab) > a row."""
    if not page.locator("#me-avatar").is_visible():
        page.get_by_role("link", name="Today", exact=True).click()
    page.get_by_role("link", name=re.compile("^Settings")).click()
    page.get_by_role("link", name=re.compile("^" + re.escape(row))).click()


def _sign_in(page, url, name="Joe"):
    page.goto(f"{url}/app/")
    page.get_by_role("button", name=name).click()
    page.get_by_label("Household key").fill("demo")
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("heading", level=1).filter(has_text=name).wait_for()


def test_a_day_in_the_app(base_url, browser):
    url, svc = base_url
    ctx, page = _phone(browser, service_workers="block")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    # Sign in while Life OS can't be reached: say why there are no names, and try again once it's back
    page.context.route("**/api/people", lambda route: route.abort())
    page.goto(f"{url}/app/")
    page.get_by_role("alert").filter(has_text="Check this phone is online").wait_for()
    page.get_by_label("Household key").fill("demo")
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("alert").filter(has_text="Can't reach Life OS").wait_for()
    assert page.get_by_role("button", name="Joe").count() == 0
    page.context.unroute("**/api/people")
    page.get_by_role("button", name="Try again").click()
    page.get_by_role("button", name="Joe").wait_for()
    assert page.get_by_role("alert").inner_text() == ""

    # Sign in: wrong key first
    page.get_by_role("button", name="Joe").click()
    page.get_by_label("Household key").fill("wrong")
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("alert").filter(has_text="not right").wait_for()
    page.get_by_label("Household key").fill("demo")
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("heading", name="Joe").wait_for()

    # Today: brief, dinner, approval with the email shown, merged calendar
    assert "Chicken fajitas" in page.locator("#dinner-line").inner_text()
    assert "office@school.example" in page.locator(".approval-details").inner_text()
    assert page.locator("#events-list li").count() == 4
    page.get_by_role("button", name="Approve: Reply to school about Friday's trip").click()
    page.locator("#toast").filter(has_text="Approved").wait_for()
    page.locator("#approvals-block").wait_for(state="hidden")  # Today reloads after the toast

    # The tab bar must be tappable once messages have faded (a hidden message once covered it)
    page.wait_for_timeout(4500)
    blocked = page.evaluate("""() => [...document.querySelectorAll('#tabbar a')].filter(a => {
        const b = a.getBoundingClientRect();
        return !a.contains(document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2)); }).length""")
    assert blocked == 0

    # Ask: the assistant uses the same tools
    page.get_by_role("link", name="Ask").click()
    page.get_by_label("Your message").fill("add oat milk to shopping")
    page.get_by_role("button", name="Send").click()
    page.locator(".msg.ai").filter(has_text="Added Oat milk to Shopping").wait_for()

    # To-do: say it naturally, it gets sorted
    page.get_by_role("link", name="To-do").click()
    page.get_by_role("button", name="To-do", exact=True).click()
    page.locator("#todo-text").fill("the bath tap in the en suite is leaking, fix asap")
    page.get_by_role("button", name="Add", exact=True).click()
    page.locator("#todo-result").filter(has_text="Filed under Home maintenance").wait_for()
    assert "Urgent" in page.locator("#todo-result").inner_text()
    assert "checking it now" in page.locator("#todo-result").inner_text()  # filed at once, sorted after
    assert page.locator("#todo-text").input_value() == ""
    page.get_by_role("heading", name="Now (").wait_for()
    page.get_by_role("button", name="Mark done: Fix dripping bath tap").click()
    page.locator("#toast").filter(has_text="Done: Fix dripping bath tap").wait_for()
    page.get_by_label("Show").select_option(label="Quick jobs (15 min or less)")
    assert page.locator("#todo-groups .todo").count() >= 1
    page.get_by_label("Show").select_option(label="Everything")

    # Self-solving: the landing bulb is matched from home details; Mum's present asks one question first
    assert page.locator(".todo-panel:not([hidden])").count() == 0  # one line each until tapped
    bulb = page.locator(".todo").filter(has_text="landing lightbulb")
    bulb.locator(".todo-open").click()
    assert bulb.locator(".todo-open").get_attribute("aria-expanded") == "true"
    amazon = bulb.get_by_role("link", name="Find Philips LED bulb B22 bayonet, 8.5W LED, warm white (2700K) on Amazon (opens Amazon)")
    assert amazon.get_attribute("href").startswith("https://www.amazon.co.uk/s?k=Philips+LED+bulb+B22")
    mum = page.locator(".todo").filter(has_text="Mum's birthday present")
    assert mum.locator(".todo-chip").inner_text() == "Quick question"
    mum.locator(".todo-open").click()
    mum.get_by_role("button", name="Gardening").click()
    # Gift memory: her wish list comes first, and last year's present isn't suggested again
    page.locator(".todo").filter(has_text="Mum's birthday present").filter(has_text="Hori hori garden knife").wait_for()
    assert "Burgon & Ball" not in page.locator(".todo").filter(has_text="Mum's birthday present").inner_text()
    assert any(d["item"] == "Mum: likes" for d in svc.store.home_details())  # remembered for next time
    page.locator(".todo").filter(has_text="Mum's birthday present").get_by_role("link", name=re.compile("Find Hori hori")).click()
    page.wait_for_timeout(300)
    for p in ctx.pages[1:]:
        p.close()  # the Amazon tab (it won't load in the test, which is fine)
    page.get_by_role("button", name="I've ordered Hori hori garden knife").click()
    page.locator("#toast").filter(has_text="Ordered").wait_for()
    assert page.locator(".todo").filter(has_text="Mum's birthday present").count() == 0
    from lifeos import profiles
    assert profiles.get(svc, "Mum")["given"][-1]["what"] == "Hori hori garden knife"

    # Projects: plan one and tick the next step
    page.get_by_role("button", name="Projects").click()
    page.get_by_label("Start a project").fill("Sort out the garage")
    page.get_by_role("button", name="Plan the steps").click()
    page.get_by_role("article", name="Sort out the garage").wait_for()
    card = page.get_by_role("article", name="Redecorate the hallway")
    assert "1 of 6 done" in card.inner_text()
    card.get_by_role("button", name="Mark done: Measure up and list what's needed").click()
    page.get_by_role("article", name="Redecorate the hallway").filter(has_text="2 of 6 done").wait_for()

    # Lists: the item from Ask is on Shopping; tick one off
    page.get_by_role("link", name="Lists", exact=True).click()
    page.get_by_role("button", name="Mark done: Oat milk").wait_for()
    page.get_by_role("button", name="Mark done: Milk", exact=True).click()
    page.locator("#toast").filter(has_text="Done: Milk").wait_for()
    assert page.get_by_role("button", name="Mark done: Milk", exact=True).count() == 0

    # Dinners: change Wednesday and save
    page.get_by_role("button", name="Dinners").click()
    page.locator("#meal-1").fill("Shepherd's pie")
    page.get_by_role("button", name="Save dinners").click()
    page.locator("#toast").filter(has_text="Dinners saved").wait_for()

    # Renewals: Home > Money > Renewals and cars; add one, then Back goes up a level
    _home(page, "Money", "Renewals and cars")
    page.get_by_role("heading", level=1, name="Renewals and cars").wait_for()
    page.get_by_label("What renews?").fill("TV licence")
    page.get_by_label("Renewal or expiry date").fill("2027-06-30")
    page.get_by_role("button", name="Add renewal").click()
    page.get_by_role("button", name="Remove TV licence").wait_for()
    page.get_by_role("button", name="Back").click()
    page.get_by_role("heading", level=1, name="Money").wait_for()
    assert page.url.endswith("#home/money")

    # Home: a quick action and a chore
    page.get_by_role("link", name="Home", exact=True).click()
    assert page.locator("#home-tiles .tile").count() == 5
    page.get_by_role("button", name="Vacuum now").click()
    page.locator("#toast").filter(has_text="Done: Vacuum now").wait_for()
    _home(page, "Family", "Chores and pocket money")
    page.get_by_role("button", name="Leo: Bins out done, 50p").click()
    page.locator(".kid").filter(has_text="Leo").filter(has_text="80p owed").wait_for()

    # Settings: bigger text sticks
    _settings(page, "Display and reading")
    page.get_by_label("Extra large").check()
    assert "text-xl" in page.evaluate("document.documentElement.className")

    assert errors == []
    assert svc.ha.devices["vacuum.robot"][1] == "cleaning"
    assert any(r["name"] == "TV licence" for r in svc.store.renewals())
    ctx.close()


def test_get_an_electrician_end_to_end(base_url, browser):
    """Broken socket -> go-to electrician offered -> email with free times -> reply spotted -> booked."""
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url)
    page.get_by_role("link", name="To-do").click()
    card = page.locator(".todo").filter(has_text="Kitchen socket")
    card.locator(".todo-chip").filter(has_text="Ready to arrange").wait_for()
    card.locator(".todo-open").click()
    card.get_by_role("radio", name=re.compile("Spark Electrical")).wait_for()
    assert card.get_by_role("radio", name=re.compile("Spark Electrical")).is_checked()  # the go-to comes first
    assert card.get_by_text("Ready in Gmail:").is_visible()  # the same email already waits in Gmail drafts
    body = card.get_by_label("Message (edit anything)")
    assert body.input_value().startswith("Hello Dave,")
    first_time = re.search(r"^- (\w+day) [^,]+, (\S+?) to ", body.input_value(), re.M)  # free times are offered
    assert first_time
    body.fill(body.input_value() + "\n\nP.S. It's the double socket left of the kettle.")  # edits are sent as written
    card.get_by_role("button", name=re.compile("Send email to Spark Electrical")).click()  # confirm() is accepted
    page.locator(".todo").filter(has_text="Kitchen socket").get_by_text("Waiting for a reply", exact=True).wait_for()
    assert svc.google.people["me"].drafts == {}  # sent from the app, so the Gmail draft was tidied away
    sent = next(iter(svc.google.people["me"].sent_threads.values()))
    assert sent["to"] == "jobs@spark-electrical.example" and "P.S. It's the double socket" in sent["body"]
    # A reminder is shown in full before anything is sent
    card = page.locator(".todo").filter(has_text="Kitchen socket")
    card.get_by_role("button", name="Send a reminder").click()
    assert "Just following up" in card.get_by_label("Reminder to Dave (edit anything)").input_value()
    card.get_by_role("button", name="Not now").click()
    assert sent["count"] == 1
    # The reply arrives; the app shows it with a booking form pre-filled with the time they agreed to
    for _ in range(30):
        page.wait_for_timeout(500)
        if svc.store.requests(["replied"]):
            break
    page.reload()
    card = page.locator(".todo").filter(has_text="Kitchen socket")
    card.locator(".todo-open").click()
    card.get_by_text("They replied", exact=True).wait_for()
    hour = int(re.match(r"\d+", first_time.group(2)).group()) % 12 + (12 if "pm" in first_time.group(2) else 0)
    assert card.get_by_label("Time").input_value().startswith(f"{hour:02d}:")  # pre-filled with the time they agreed
    assert card.get_by_label(re.compile("^Also email Dave to confirm")).is_checked()
    assert "is great, thank you" in card.get_by_label("Confirmation email (edit anything)").input_value()
    card.get_by_role("button", name="Add to calendar").click()
    page.locator(".todo").filter(has_text="Kitchen socket").get_by_text("Appointment:").wait_for()
    assert any(e["summary"].startswith("Electrician: Spark Electrical") for e in svc.google.get().events(days=60))
    assert sent["count"] == 2  # the confirmation went in the same thread
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0  # nothing spills sideways

    # Find time for a do-it-yourself job puts it in the calendar
    _expand_todos(page)
    page.get_by_role("button", name=re.compile("^Find time to do:")).first.click()
    page.locator(".find-time .chip").first.click()
    page.locator("#toast").filter(has_text="In your calendar").wait_for()

    # Home: save a new tradesperson and make them the go-to
    _home(page, "Where things are", "Trades and contacts")
    page.get_by_text("Add a tradesperson").click()
    page.locator("#ct-name").fill("Lee")
    page.locator("#ct-company").fill("Bright Sparks")
    page.locator("#ct-trade").fill("electrician")
    page.locator("#ct-email").fill("lee@brightsparks.example")
    page.get_by_role("button", name="Save tradesperson").click()
    page.get_by_role("button", name="Make Bright Sparks (Lee) your go-to electrician").click()
    page.locator("#toast").filter(has_text="now your go-to electrician").wait_for()
    assert [c["company"] for c in svc.store.contacts("electrician") if c["favourite"]] == ["Bright Sparks"]
    assert errors == []
    ctx.close()


def test_everyday_shortcuts(base_url, browser):
    """Quick add from anywhere, open it, search, snooze, change, undo a tick, plan the week, shopping mode, checklist."""
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url)
    # Today: Next up with its action buttons
    page.locator("#nextup-list li").first.wait_for()
    assert page.locator("#nextup-list .nextup-go").count() >= 1
    # Quick add from the Today screen
    page.get_by_role("button", name="Add a job").click()
    dialog = page.locator("#add-dialog")
    dialog.get_by_label("What needs doing?").fill("Clear the gutters before winter")
    dialog.get_by_role("button", name="Add", exact=True).click()
    dialog.get_by_role("link", name="Open it").click()
    job = page.locator("#todo-groups li.highlight")
    job.wait_for()
    assert "Clear the gutters" in job.inner_text()
    assert page.evaluate("document.activeElement.classList.contains('highlight')")  # focus moved to it
    # Search narrows the list
    page.get_by_label("Search", exact=True).fill("gutters winter")  # every word must match
    page.locator("#todo-count").filter(has_text="Showing 1 of").wait_for()
    item = page.locator("#todo-groups li.todo").filter(has_text="Clear the gutters")
    # Snooze to tomorrow
    item.get_by_label("More options: Clear the gutters before winter").click()
    item.get_by_role("button", name="Snooze until tomorrow: Clear the gutters before winter").click()
    page.locator("#toast").filter(has_text="Moved to").wait_for()
    # Change its name and importance
    item = page.locator("#todo-groups li.todo").filter(has_text="Clear the gutters")
    item.get_by_label("More options: Clear the gutters before winter").click()
    item.get_by_role("button", name="Change: Clear the gutters before winter").click()
    edit = page.locator("#edit-dialog")
    edit.get_by_label("Name").fill("Clear the front gutters")
    edit.get_by_label("Importance").select_option("2")
    edit.get_by_role("button", name="Save").click()
    page.locator("#toast").filter(has_text="Saved: Clear the front gutters").wait_for()
    page.get_by_label("Search", exact=True).fill("front gutters")
    # Tick, then Undo: nothing is completed in Google
    item = page.locator("#todo-groups li.todo").filter(has_text="Clear the front gutters")
    item.get_by_role("button", name="Mark done: Clear the front gutters").click()
    page.locator("#toast").get_by_role("button", name="Undo").click()
    page.locator("#toast").filter(has_text="Kept: Clear the front gutters").wait_for()
    assert item.is_visible()
    page.wait_for_timeout(500)
    assert any(t["title"] == "Clear the front gutters" for t in svc.google.get().list_tasks("Home maintenance"))
    # Plan my week
    page.get_by_label("Search", exact=True).fill("")
    page.get_by_role("button", name="Plan my week").click()
    plan = page.locator("#plan-dialog")
    plan.locator(".plan-item").first.wait_for()
    n = plan.locator(".plan-item input:checked").count()
    plan.get_by_role("button", name="Add to calendar").click()
    page.locator("#toast").filter(has_text=f"{n} job").wait_for()
    # Shopping mode
    page.get_by_role("link", name="Lists", exact=True).click()
    page.get_by_role("button", name="Shopping mode: big ticks, screen stays on").click()
    assert page.evaluate("document.body.classList.contains('shop-mode')")
    page.get_by_role("button", name="Finished shopping").click()
    assert not page.evaluate("document.body.classList.contains('shop-mode')")
    # Settings: the Google checklist with the address to copy
    _settings(page, "Google accounts")
    page.locator("#google-checklist li").first.wait_for()
    assert "/auth/google/callback" in page.locator("#google-checklist code").inner_text()
    assert errors == []
    ctx.close()


def test_predictions_ordering_sharing_offline_and_leaving(base_url, browser):
    """v0.14: the Predicted tab, ordering online, sharing into Life OS, adding while offline, the leaving check."""
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url)
    # Predicted: seen coming from what was bought before; add one to Shopping
    page.goto(f"{url}/app/#tasks?sec=predicted")
    first = page.locator("#pred-groups .prediction").filter(has=page.get_by_role("button", name=re.compile("^Add to Shopping: "))).first
    first.wait_for()
    title = first.locator("strong").first.inner_text()
    first.get_by_role("button", name=f"Add to Shopping: {title}").click()
    page.locator("#toast").filter(has_text=f"Added: {title}").wait_for()
    assert any(t["title"].lower() == title.lower() for t in svc.google.get().list_tasks("Shopping"))
    # Lists: order online. Items with a usual Amazon product go in one basket link; the rest get search links
    page.get_by_role("link", name="Lists", exact=True).click()
    page.locator("#shop-order").wait_for()
    page.locator("#shop-other a").first.wait_for()
    assert "tesco.com" in page.locator("#shop-other a").first.get_attribute("href")
    page.get_by_label("Your supermarket").select_option("sainsburys")
    page.locator("#shop-other a[href*='sainsburys.co.uk']").first.wait_for()
    # Shared from another app (Android share sheet): Add opens with it filled in, link only once
    page.goto(f"{url}/app/?share_title=Noisy%20fan&share_text=Bathroom%20extractor%20fan%20is%20noisy%20"
              "https%3A%2F%2Fexample.com%2Ffan&share_url=https%3A%2F%2Fexample.com%2Ffan")
    add = page.locator("#add-dialog")
    add.wait_for()
    text = add.get_by_label("What needs doing?").input_value()
    assert "Bathroom extractor fan is noisy" in text and text.count("https://example.com/fan") == 1
    assert "share_text" not in page.url
    add.get_by_role("button", name="Close").click()
    # Offline: a job added on the train waits on the phone, then goes through
    ctx.set_offline(True)
    page.get_by_role("button", name="Add a job").click()
    add.get_by_label("What needs doing?").fill("Book the chimney sweep")
    add.get_by_role("button", name="Add", exact=True).click()
    add.get_by_text("Kept on this phone").wait_for()
    assert add.get_by_label("What needs doing?").input_value() == ""  # cleared straight away for the next one
    add.get_by_role("button", name="Close").click()
    page.locator("#outbox-banner").filter(has_text="1 change").wait_for()
    ctx.set_offline(False)
    page.evaluate("window.dispatchEvent(new Event('online'))")
    page.locator("#outbox-banner").wait_for(state="hidden")
    assert any("chimney" in t["title"].lower() for g in svc.google.people.values() for t in g.tasks)
    # Leaving home check: lights off and heating down in a tap; nothing ever unlocked
    _home(page, "House", "Leaving home check")
    page.get_by_role("button", name="Check before I go").click()
    page.get_by_role("button", name=re.compile("^Turn off: Kitchen")).click()
    page.locator("#toast").filter(has_text="Kitchen lights: turn off").wait_for()
    assert not any(c[0].startswith(("lock.unlock", "cover.open")) for c in getattr(svc.ha, "calls", []))
    assert errors == []
    ctx.close()


def test_installable_and_opens_offline(base_url, browser):
    url, _ = base_url
    ctx, page = _phone(browser)
    _sign_in(page, url, "Sue")
    page.wait_for_function("navigator.serviceWorker && navigator.serviceWorker.controller !== null || "
                           "navigator.serviceWorker.ready.then(() => true)")
    page.reload()
    page.wait_for_function("navigator.serviceWorker.controller !== null", timeout=10000)
    cdp = ctx.new_cdp_session(page)
    errors = cdp.send("Page.getInstallabilityErrors").get("installabilityErrors", [])
    # Test browsers run incognito, which can never install apps; anything else would be a real problem.
    errors = [e for e in errors if e["errorId"] != "in-incognito"]
    assert errors == [], errors  # Chrome considers it an installable app
    manifest = cdp.send("Page.getAppManifest")
    assert not manifest.get("errors")
    # Offline: the app still opens and explains, rather than showing Chrome's dinosaur
    ctx.set_offline(True)
    page.reload()
    page.get_by_role("heading", level=1).wait_for()
    assert "Life OS" in page.title()
    ctx.set_offline(False)
    ctx.close()


def test_sharing_a_gemini_meal_plan(base_url, browser):
    """An answer shared from the Gemini app (several lines) opens the sorting screen, already sorted: dinners for the
    meal plan, shopping, nothing from the chat; Add these puts the dinners in the plan."""
    from urllib.parse import quote
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url, "Sue")
    plan = ("Here's a dinner plan for the week!\n\n**Monday:** Chicken fajitas\n**Tuesday:** Fish pie\n\n"
            "### Shopping list\n* Tortilla wraps\n* Fish pie mix\n\nEnjoy! Want the recipes?")
    page.goto(f"{url}/app/?share_title=Gemini&share_text={quote(plan)}")
    dialog = page.get_by_role("dialog", name="Get it out of your head")
    dialog.wait_for()
    dialog.get_by_role("heading", name=re.compile(r"Found 4 \(2 dinners for the meal plan\)")).wait_for()
    assert dialog.get_by_label("Kind for: Chicken fajitas").input_value() == "dinner"
    assert dialog.get_by_label("Kind for: Tortilla wraps").input_value() == "shopping"
    assert dialog.get_by_text("Enjoy").count() == 0
    dialog.get_by_role("button", name="Add these").click()
    dialog.get_by_text("Added 4 things").wait_for()
    assert "Fish pie" in [m["dinner"] for m in svc.store.meals_between("2000-01-01", "2100-01-01")]
    dialog.get_by_role("button", name="Close").click()
    # A Google Keep list shared in (Gemini keeps shopping there): the title says it's shopping, ticked ones stay out
    page.goto(f"{url}/app/?share_title=Shopping&share_text={quote('☐ Oat milk' + chr(10) + '☑ Eggs' + chr(10) + '☐ Bin bags')}")
    dialog.get_by_role("heading", name=re.compile(r"Found 2")).wait_for()
    assert dialog.get_by_label("Kind for: Oat milk").input_value() == "shopping"
    assert dialog.get_by_label("Kind for: Bin bags").input_value() == "shopping"
    assert dialog.get_by_text("Eggs").count() == 0
    assert errors == []
    ctx.close()


def test_ask_error_stays_in_the_conversation(base_url, browser):
    """A long assistant error (Gemini busy) is kept in the conversation with Try again, not a toast that fades."""
    url, svc = base_url
    ctx, page = _phone(browser, service_workers="block")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url, "Joe")
    page.get_by_role("link", name="Ask").click()
    busy = ("Gemini had a problem on its side (503: This model is currently experiencing high demand). Life OS tried "
            "3 Gemini models.")
    page.context.route("**/api/ask", lambda route: route.fulfill(status=503, content_type="application/json",
                                                           body=json.dumps({"detail": busy})))
    page.get_by_label("Your message").fill("What's on tomorrow?")
    page.get_by_role("button", name="Send").click()
    alert = page.locator("#chat .msg.error")
    alert.filter(has_text="Life OS tried 3 Gemini models").wait_for()
    page.wait_for_timeout(8000)  # longer than any toast
    assert alert.is_visible()
    page.context.unroute("**/api/ask")
    page.get_by_role("button", name="Try again: What's on tomorrow?").click()
    page.locator("#chat .msg.ai:not(.error):not(.thinking)").last.wait_for()
    assert page.locator("#chat .msg.error").count() == 0
    assert page.locator("#chat .msg.me").filter(has_text="What's on tomorrow?").count() == 1
    assert errors == []
    ctx.close()


def test_offline_copy_when_life_os_cant_be_reached(base_url, browser):
    """The computer asleep or Tailscale off: the app still opens on the last Today, to-dos and lists it was sent;
    ticks and adds wait on the phone and go through once Life OS is back; signing out clears the copy."""
    url, svc = base_url
    ctx, page = _phone(browser, service_workers="block")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url, "Sue")
    page.get_by_role("link", name="Lists", exact=True).click()
    first = page.locator("#task-list .done-btn").first
    first.wait_for()
    item = first.get_attribute("aria-label").removeprefix("Mark done: ")
    # Life OS can't be reached (nothing under /api, no /health), but the app's own files are on the phone
    page.context.route("**/api/**", lambda route: route.abort())
    page.context.route("**/health", lambda route: route.abort())
    page.goto(f"{url}/app/#today")
    page.reload()
    page.get_by_role("heading", level=1).filter(has_text="Sue").wait_for()  # Today, as last sent
    page.locator("#outbox-banner").filter(has_text="Offline: showing what Life OS last sent at").wait_for()
    page.get_by_role("link", name="Lists", exact=True).click()
    page.get_by_role("button", name=f"Mark done: {item}", exact=True).click()
    page.locator("#toast").filter(has_text=f"Saved offline: {item}").wait_for()
    page.get_by_label("Add to this list").fill("Bin bags")
    page.get_by_role("button", name="Add", exact=True).click()
    page.locator("#toast").filter(has_text="Saved offline: Bin bags").wait_for()
    page.get_by_text("Bin bags (saved on this phone, waiting to send)").wait_for()
    page.locator("#outbox-banner").filter(has_text="2 changes saved on this phone").wait_for()
    # Still offline after closing and opening the app: the tick stays done, the add stays waiting
    page.reload()
    page.get_by_role("link", name="Lists", exact=True).click()
    page.get_by_text("Bin bags (saved on this phone, waiting to send)").wait_for()
    assert page.get_by_role("button", name=f"Mark done: {item}", exact=True).count() == 0
    # Back: both go through without anyone pressing anything
    page.context.unroute("**/api/**")
    page.context.unroute("**/health")
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.locator("#toast").filter(has_text="2 saved changes sent").wait_for()
    page.locator("#outbox-banner").wait_for(state="hidden")
    assert any(t["title"] == "Bin bags" for g in svc.google.people.values() for t in g.tasks)
    # Signing out clears the copy on the phone
    _settings(page, "This phone")
    page.get_by_role("button", name="Sign out").click()
    page.get_by_role("button", name="Sign in").wait_for()
    assert page.evaluate("Object.keys(localStorage).filter((k) => k.startsWith('lifeos.offline:')).length") == 0
    assert errors == []
    ctx.close()


def test_kitchen_display(base_url, browser):
    url, _ = base_url
    ctx = browser.new_context(bypass_csp=True, viewport={"width": 1280, "height": 800}, locale="en-GB")
    page = ctx.new_page()
    page.goto(f"{url}/app/wall.html")
    page.get_by_label("Household key").fill("demo")
    page.get_by_role("button", name="Start display").click()
    page.locator("#w-dinner").filter(has_text="Chicken fajitas").wait_for()
    assert page.locator("#w-tomorrow li").count() >= 1  # bin collection + dentist
    assert "9°C" in page.locator("#weather").inner_text()
    # the display's session can't use anything else
    status = page.evaluate("fetch('/api/today').then(r => r.status)")
    assert status == 401
    ctx.close()


def test_v015_money_childcare_manual_energy_and_dinners(base_url, browser):
    """v0.15 screens: subscriptions and spending, childcare gaps, the home manual, cheapest time, dinner ideas."""
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url)
    # Money: subscriptions with keep/cancel, spending by category
    page.goto(f"{url}/app/#tasks?sec=money")
    page.locator("#subs-list li").first.wait_for()
    assert "a month" in page.locator("#subs-total").inner_text()
    netflix = page.locator("#subs-list li").filter(has_text="Netflix")
    assert "up from £10.99" in netflix.inner_text().lower()
    netflix.get_by_role("button", name="Cancel it: Netflix").click()
    page.locator("#toast").filter(has_text='Added "Cancel Netflix" to your to-dos').wait_for()
    assert page.locator("#spend-cats li").count() >= 2
    # Week: childcare gap sorted in one tap, then gone
    page.goto(f"{url}/app/#tasks?sec=week")
    gap = page.locator("#cc-gaps li.cc-gap").first
    gap.wait_for()
    label = gap.locator("strong").inner_text()
    gap.get_by_label(re.compile("Who's covering")).select_option("Grandparents")
    gap.get_by_role("button", name="It's sorted").click()
    page.locator("#toast").filter(has_text=f"Sorted: {label}").wait_for()
    page.wait_for_function(f"![...document.querySelectorAll('#cc-gaps strong')].some(s => s.textContent === {label!r})")
    # Dinners: suggestions fill the gaps with a reason
    page.goto(f"{url}/app/#tasks?sec=meals")
    page.get_by_role("button", name="Suggest dinners for the gaps").click()
    page.locator("#suggest-result").filter(has_text="Suggested").wait_for()
    assert page.locator("#meal-fields .why").count() >= 1
    # Home: cheapest time, the manual (a private Wi-Fi entry stays off the kitchen display)
    _home(page, "House", "Cheapest time to run")
    page.locator("#energy-list li").first.wait_for()
    page.get_by_role("button", name=re.compile("^Switch Dishwasher on at")).click()
    page.locator("#toast").filter(has_text="Dishwasher switches on at").wait_for()
    assert any(r.get("status") == "pending" for r in svc.store.records("energy_run"))
    page.goto(f"{url}/app/#page/manual-block")
    page.locator("#manual-list li").filter(has_text="Stopcock").wait_for()
    assert "private" in page.locator("#manual-list li").filter(has_text="Wi-Fi").inner_text()
    page.locator("#manual-add summary").click()
    page.get_by_label("What it is", exact=True).fill("Gas meter")
    page.get_by_label("Where it is, or what to do").fill("Outside by the back door, key on the hook")
    page.locator("#manual-form").get_by_role("button", name="Save").click()
    page.locator("#manual-list li").filter(has_text="Gas meter").wait_for()
    assert any(t["title"] == "Gas meter" for t in svc.google.get().list_tasks("Home manual"))
    # Gift memory
    page.goto(f"{url}/app/#page/gifts-block")
    page.locator("#gifts-list li").filter(has_text="Mum").wait_for()
    assert "Hori hori garden knife" in page.locator("#gifts-list li").filter(has_text="Mum").inner_text()
    # Settings: version, and an update file can't be installed into the sample household
    _settings(page, "Updates and this computer")
    page.locator("#sys-version").filter(has_text="Life OS").wait_for()
    assert "sample household" in page.locator("#sys-version").inner_text()
    assert errors == []
    ctx.close()


def test_v016_bills_trips_school_run_admin_hour_goals_and_setup(base_url, browser):
    """v0.16 screens: bills with a price rise, an attachment, a trip, the school run, the admin hour, saving goals,
    the weekly energy report and the full setup list."""
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url)
    # Money: bills, with the rise flagged, then add one
    page.goto(f"{url}/app/#tasks?sec=money")
    octopus = page.locator("#bills-list li").filter(has_text="Octopus Energy")
    octopus.wait_for()
    assert "up 12% from £112.00" in octopus.inner_text().lower()
    page.locator("#bills-title + p + ul + details summary").click()
    page.get_by_label("Who to").fill("Aviva Home")
    page.get_by_label("What for").select_option("insurance")
    page.get_by_label("How much (£)").last.fill("24.50")
    page.locator("#bill-form").get_by_role("button", name="Add bill").click()
    page.locator("#bills-list li").filter(has_text="Aviva Home").wait_for()
    # a photo of the bill, kept on the home computer
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    page.locator("#bills-list li").filter(has_text="Octopus Energy").locator("input[type=file]").set_input_files(
        {"name": "octopus-bill.png", "mimeType": "image/png", "buffer": png})
    page.get_by_role("link", name="Open octopus-bill.png").wait_for()
    # Week: life admin hour booked, school run claimed
    page.goto(f"{url}/app/#tasks?sec=week")
    page.locator("#admin-jobs li").first.wait_for()
    page.get_by_role("button", name="Book it").click()
    page.locator("#toast").filter(has_text="is in the calendar").wait_for()
    assert any(e["summary"].startswith("Life admin hour") for e in svc.google.get()._events)
    claim = page.locator("#run-days button", has_text="Claim it").first
    claim.wait_for()
    label = claim.get_attribute("aria-label")
    claim.click()
    page.locator("#toast").filter(has_text=label.split(" does ")[0]).wait_for()
    assert any(e["summary"].startswith("School run:") for e in svc.google.get()._events)
    # Projects: the trip with its packing list, then plan another
    page.goto(f"{url}/app/#tasks?sec=projects")
    page.locator("#trips-list li").filter(has_text="Cornwall").wait_for()
    assert "Packed 0 of" in page.locator("#trips-list li").first.inner_text()
    page.locator("#trip-add summary").click()
    page.get_by_label("Where to?").fill("Malaga")
    start = (date.today() + timedelta(days=60))
    page.get_by_label("Going", exact=True).fill(start.isoformat())
    page.get_by_label("Coming home").fill((start + timedelta(days=7)).isoformat())
    page.get_by_label("Getting there").select_option("plane")
    page.get_by_label("Abroad").check()
    page.locator("#trip-form").get_by_role("button", name="Make the plan").click()
    page.locator("#trips-list li").filter(has_text="Malaga").wait_for()
    assert "Passports" in [t["title"] for t in svc.google.get().list_tasks("Packing: Malaga")]
    # Home: energy report and saving goals
    _home(page, "House", "Energy this week")
    page.locator("#report-list li").filter(has_text="Electricity").wait_for()
    assert page.locator("#report-tip").inner_text()
    page.goto(f"{url}/app/#page/kids-block")
    ava = page.locator(".kid").filter(has_text="Ava")
    ava.locator(".goal").filter(has_text="Lego treehouse").wait_for()
    ava.get_by_role("button", name=re.compile("^Put .* towards it$")).click()
    page.locator("#toast").filter(has_text="saved towards Lego treehouse").wait_for()
    leo = page.locator(".kid").filter(has_text="Leo")
    leo.locator("summary").filter(has_text="Pocket money and saving for Leo").click()
    leo.get_by_label("Saving up for").fill("Scooter")
    leo.get_by_label("It costs (£)").fill("40")
    leo.get_by_role("button", name="Add saving goal").click()
    leo.locator(".goal").filter(has_text="Scooter").wait_for()
    # Settings: the full setup list
    page.goto(f"{url}/app/#settings?sec=setup-all")
    page.locator("#setup-all-groups li").first.wait_for()
    assert "of 16 done" in page.locator("#setup-all-count").inner_text()
    assert page.locator("#setup-all-groups h3").count() == 3
    # Settings: sign in a phone (the sample household has no https address, so it says what to do first)
    page.goto(f"{url}/app/#settings?sec=phone-signin")
    page.locator("#phone-signin summary").click()
    page.get_by_role("button", name="Code for Sue's phone").click()
    page.locator("#phone-signin-status").filter(has_text="https://").wait_for()
    assert page.locator("#phone-signin-code").is_hidden()
    assert errors == []
    ctx.close()

def test_v017_check_haggle_recipe_party_away_agenda_seasonal(base_url, browser):
    """v0.17 screens: check everything, haggling, a recipe link, a party, away mode, the Sunday agenda, seasonal jobs."""
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url)
    # Settings: check everything
    page.goto(f"{url}/app/#settings?sec=check")
    page.get_by_role("button", name="Check everything").click()
    page.locator("#check-results li").first.wait_for()
    assert page.locator("#check-summary").inner_text()
    assert "sample household" in page.locator("#check-results").inner_text()
    # Money: haggle the energy bill that went up
    page.goto(f"{url}/app/#tasks?sec=money")
    page.get_by_role("button", name="Ask Octopus Energy for a better price").click()
    page.locator("#haggle-body").filter(has_text="gone up from £112.00 to £126.00").wait_for()
    assert "uswitch" in page.locator("#haggle-body a").first.get_attribute("href")
    page.get_by_role("button", name="Add a to-do to ring them").click()
    page.locator("#toast").filter(has_text="Ring Octopus Energy for a better price").wait_for()
    page.locator("#haggle-dialog").get_by_role("button", name="Close").click()
    # Renewals: car insurance quote
    page.goto(f"{url}/app/#tasks?sec=renewals")
    page.get_by_role("button", name="Ask for a better price on Car insurance").click()
    page.get_by_label("Their price for next year (£)").fill("640")
    page.get_by_label("What you paid last year (£, if you know)").fill("512")
    page.get_by_role("button", name="Show me what to say").click()
    page.locator("#haggle-body").filter(has_text="25% more").wait_for()
    page.locator("#haggle-dialog").get_by_role("button", name="Close").click()
    # Dinners: a recipe link
    page.goto(f"{url}/app/#tasks?sec=meals")
    page.get_by_label("Recipe link").fill("https://www.example.com/chicken-chorizo-rice")
    page.locator("#recipe-form").get_by_role("button", name="Add it").click()
    page.locator("#recipe-result").filter(has_text="Added to Shopping").wait_for()
    assert "chorizo" in page.locator("#recipe-result").inner_text()
    # Projects: the party, a reply, the invites; away mode on the trip
    page.goto(f"{url}/app/#tasks?sec=projects")
    party = page.locator("#parties-list li.party").first
    party.wait_for()
    assert "2 coming" in party.inner_text()
    party.get_by_role("button", name="Isla: Coming").click()
    page.locator("#parties-list li.party").first.filter(has_text="3 coming").wait_for()
    page.get_by_role("button", name="Make the invites for Ava's 8th").click()
    page.locator("#toast").filter(has_text="in your Gmail drafts").wait_for()
    page.locator("#trips-list").get_by_label("Away mode while we're gone").first.check()
    page.locator("#toast").filter(has_text="Away mode is on").wait_for()
    assert any(t.get("away") for t in svc.store.records("trip"))
    # Week: the Sunday agenda
    page.goto(f"{url}/app/#tasks?sec=week")
    page.get_by_role("button", name="Sunday agenda").click()
    page.locator("#agenda-body h3").first.wait_for()
    assert "Decisions to make" in page.locator("#agenda-body").inner_text()
    page.locator("#agenda-dialog").get_by_role("button", name="Close").click()
    # Home: seasonal jobs
    _home(page, "House", "Seasonal jobs")
    page.locator("#seasonal-now li").first.wait_for()
    assert errors == []
    ctx.close()


def test_v017_kids_tablet(base_url, browser):
    url, svc = base_url
    ctx = browser.new_context(bypass_csp=True, viewport={"width": 1280, "height": 800}, locale="en-GB")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{url}/app/kids.html")
    page.get_by_label("Household key (a grown-up types this once)").fill("demo")
    page.get_by_role("button", name="Start").click()
    page.get_by_role("button", name="Leo").click()
    page.get_by_role("button", name=re.compile("^I did Feed the pet")).click()
    page.locator("#kids-cheer").filter(has_text="Feed the pet").wait_for()
    page.get_by_role("button", name="Undo Feed the pet").wait_for()
    # still only a tablet: no adult screens
    assert page.evaluate("fetch('/api/today').then(r => r.status)") == 401
    assert page.evaluate("fetch('/api/chores/paid', {method: 'POST', headers: {'Content-Type': 'application/json'},"
                         " body: JSON.stringify({kid: 'Leo'})}).then(r => r.status)") == 401
    page.get_by_role("link", name="Back to the display").click()
    page.locator("#w-dinner").wait_for()
    assert errors == []
    ctx.close()

def test_first_run_setup_page(tmp_path, browser, monkeypatch):
    """The setup page a new download opens: names, key shown once, bringing an old install across offered."""
    import uvicorn

    from lifeos.setup_web import create_setup_app
    monkeypatch.setenv("LIFEOS_HOME", str(tmp_path / "home"))
    for k in ("LIFEOS_API_KEY", "LIFEOS_SIGNING_SECRET"):
        monkeypatch.delenv(k, raising=False)
    port = _free_port()
    starts = []

    class Ctl:
        def request_restart(self, extra=None, drop=()):
            starts.append(extra)
    server = uvicorn.Server(uvicorn.Config(create_setup_app(Ctl()), host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    ctx = browser.new_context(bypass_csp=True, viewport={"width": 1100, "height": 900}, locale="en-GB")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"http://127.0.0.1:{port}/")
    page.get_by_role("heading", name="Welcome to Life OS").wait_for()
    page.get_by_role("button", name="Finish setting up").click()
    page.get_by_role("alert").filter(has_text="Type your first name").wait_for()
    page.get_by_label("Your first name").fill("Joe")
    page.get_by_label("The other adult's first name").fill("Sue")
    page.get_by_label("Children's first names").fill("Ava, Leo")
    page.get_by_role("button", name="Finish setting up").click()
    page.get_by_role("heading", name="You're set up").wait_for()
    key = page.locator("#key-show").inner_text()
    from lifeos import setup_core
    assert setup_core.read_env()["LIFEOS_API_KEY"] == key and setup_core.household()["kids"] == ["Ava", "Leo"]
    page.get_by_role("button", name="Open Life OS").click()
    for _ in range(50):
        if starts:
            break
        time.sleep(0.1)
    assert starts == [[]]
    assert errors == []
    ctx.close()
    server.should_exit = True


def test_v018_parcels_bins_rota_study_date_sitter_cars_livetest(base_url, browser):
    """v0.18 screens on a phone: parcels and bins on Today, the Home blocks, car running costs, the live test,
    and the printable babysitter sheet."""
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())
    _sign_in(page, url)
    page.locator("#parcels-list li").first.wait_for()
    assert "Lego treehouse" in page.locator("#parcels-list").inner_text()
    page.get_by_role("button", name="Got it: Lego treehouse").click()
    page.locator("#parcels-list").filter(has_not_text="Lego treehouse").wait_for()
    # Home: bins, cleaning rota (tick one), homework, date night, sitter
    page.goto(f"{url}/app/#page/bins-block")
    page.locator("#bins-next").filter(has_text=re.compile(".")).wait_for()
    page.goto(f"{url}/app/#page/clean-block")
    page.locator("#clean-list li").first.wait_for()
    first = page.locator("#clean-list li").first.get_by_role("button", name=re.compile("^Done: "))
    job = first.get_attribute("aria-label").removeprefix("Done: ")
    first.click()
    page.get_by_role("button", name=f"Undo: {job}").wait_for()
    page.goto(f"{url}/app/#page/study-block")
    page.get_by_text("Add homework").click()
    page.get_by_label("What's the homework?", exact=True).fill("Read chapter 3")
    page.get_by_role("button", name="Save homework").click()
    page.locator("#study-homework").filter(has_text="Read chapter 3").wait_for()
    page.goto(f"{url}/app/#page/date-block")
    page.wait_for_function("document.querySelector('#date-message').value.includes('are you free to babysit')")
    page.get_by_role("button", name="Put it in the calendar").click()
    page.locator("#toast").filter(has_text="Date night is in the calendar").wait_for()
    # Cars: running costs
    page.goto(f"{url}/app/#tasks?sec=renewals")
    page.get_by_role("button", name="Running costs: The Golf").click()
    page.locator("#carcost-body .lead").filter(has_text="Last 12 months").wait_for()
    page.get_by_label("Kind of cost").select_option("parking")
    page.get_by_label("Cost (£)").fill("3.20")
    page.get_by_role("button", name="Add cost").click()
    page.locator("#toast").filter(has_text="Cost added").wait_for()
    page.get_by_role("button", name="Close").last.click()
    # Settings: the live test sends nothing
    page.goto(f"{url}/app/#settings?sec=check")
    page.locator("#livetest summary").click()
    page.get_by_role("button", name="Run the live test").click()
    page.locator("#live-summary").filter(has_text="Nothing was sent").wait_for()
    # the babysitter sheet
    page.goto(f"{url}/app/sitter.html")
    page.get_by_role("heading", name="While we're out").wait_for()
    assert "999" in page.locator("#sheet-emergency").inner_text()
    assert not errors, errors
    ctx.close()


def test_v018_kids_tablet_reading_homework_stars(base_url, browser):
    url, svc = base_url
    ctx = browser.new_context(bypass_csp=True, viewport={"width": 1280, "height": 800}, locale="en-GB")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{url}/app/kids.html")
    page.get_by_label("Household key (a grown-up types this once)").fill("demo")
    page.get_by_role("button", name="Start").click()
    page.get_by_role("button", name="Reading", exact=True).click()
    page.get_by_role("button", name="Ava").click()
    page.get_by_role("button", name="I read for 20 minutes").click()
    page.locator("#kids-cheer").filter(has_text="20 minutes of reading").wait_for()
    page.get_by_role("button", name="Undo 20 minutes reading").wait_for()
    page.get_by_role("button", name="Homework", exact=True).click()
    page.get_by_role("button", name=re.compile("^I've done: Times tables")).click()
    page.get_by_role("button", name=re.compile("^Undo: Times tables")).wait_for()
    page.get_by_role("button", name="Stars", exact=True).click()
    page.get_by_role("heading", name=re.compile("^Ava: \\d+ of 15 stars")).wait_for()
    assert "null" not in page.locator("#kid-panel").inner_text()
    # still only a tablet: it can't add homework or reach adult screens
    assert page.evaluate("fetch('/api/kids/homework', {method:'POST', headers:{'Content-Type':'application/json'}, "
                         "body: JSON.stringify({kid:'Ava', title:'x'})}).then(r => r.status)") == 401
    assert not errors, errors
    ctx.close()


def test_v019_christmas_kit_garden_meters_documents_contents_fridge_week(base_url, browser):
    """v0.19 screens on a phone: the Home blocks, What can we make? in Meals, the weekly sheet and Settings."""
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url)
    page.locator("#kit-tomorrow, #xmas-today").first.wait_for(state="attached")
    page.goto(f"{url}/app/#page/xmas-block")
    # Christmas: add someone and a present
    page.locator("#xmas-people details").first.wait_for()
    page.get_by_label("Add someone to buy for").fill("Uncle Rob")
    page.get_by_label("Their budget (£) (optional)").fill("20")
    page.get_by_role("button", name="Add person").click()
    page.locator("#xmas-people summary").filter(has_text="Uncle Rob").click()
    page.get_by_label("Present for Uncle Rob", exact=True).fill("Whisky stones")
    page.get_by_label("Cost of Uncle Rob's present (£)").fill("12")
    page.get_by_role("button", name="Add present for Uncle Rob").click()
    page.locator("#xmas-people summary").filter(has_text="Uncle Rob · £12 of £20").wait_for()
    page.get_by_role("button", name="Put the dates in our to-dos").click()
    page.locator("#toast").filter(has_text=re.compile("to-dos")).wait_for()
    # school kit: lost property
    page.goto(f"{url}/app/#page/kit-block")
    page.locator("#kit-next").filter(has_text=re.compile(".")).wait_for()
    page.get_by_text("Lost something?").click()
    page.get_by_label("What's missing?").fill("blue water bottle")
    page.get_by_role("button", name="Remind us to check lost property").click()
    page.locator("#toast").filter(has_text="next school day").wait_for()
    # garden: the demo forecast has a frost tonight
    page.goto(f"{url}/app/#page/garden-block")
    page.locator("#garden-advice").filter(has_text="Frost tonight").wait_for()
    # meters: type a gas reading
    page.goto(f"{url}/app/#page/meters-block")
    page.get_by_label("New gas reading (m³)").fill("4100")
    page.get_by_role("button", name="Save gas reading").click()
    page.locator("#toast").filter(has_text="Gas reading saved").wait_for()
    # documents: find, then add one
    page.goto(f"{url}/app/#page/docs-block")
    page.get_by_label("Find a document").fill("where's Leo's passport")
    page.get_by_role("button", name="Find", exact=True).click()
    page.locator("#docs-answer").filter(has_text="Grey folder").wait_for()
    page.locator("#docs-add summary").click()
    page.get_by_label("Kind of document").select_option("Birth certificate")
    page.get_by_label("Whose document").fill("Ava")
    page.get_by_label("Where it's kept").fill("Fireproof box under the stairs")
    page.get_by_role("button", name="Save document").click()
    page.locator("#docs-list").filter(has_text="Ava's birth certificate").wait_for()
    # contents list
    page.goto(f"{url}/app/#page/contents-block")
    page.locator("#contents-add summary").click()
    page.get_by_label("What's the item?").fill("Coffee machine")
    page.get_by_label("Room", exact=True).select_option("Kitchen")
    page.get_by_label("Cost to replace it (£)").fill("320")
    page.get_by_role("button", name="Save item").click()
    page.locator("#contents-rooms").filter(has_text="Coffee machine").wait_for()
    # Meals: what can we make from a typed list (no assistant needed)
    page.goto(f"{url}/app/#tasks?sec=meals")
    page.get_by_label("Or type what's there").fill("chicken, peppers")
    page.get_by_role("button", name="Find dinners").click()
    page.get_by_role("button", name="Have Chicken fajitas tomorrow").click()
    page.locator("#toast").filter(has_text="tomorrow's dinner").wait_for()
    # Settings: phone access and the Google sign-in file are there
    page.goto(f"{url}/app/#settings?sec=phone-access")
    page.locator("#phone-access summary").click()
    page.locator("#phone-access-status").filter(has_text=re.compile(".")).wait_for()
    # the weekly sheet
    page.goto(f"{url}/app/week.html")
    page.get_by_role("heading", level=1, name=re.compile("^Week of")).wait_for()
    assert page.locator(".week-day").count() == 7
    page.get_by_role("button", name="Week after").click()
    page.wait_for_function("document.querySelectorAll('.week-day').length === 7")
    assert not errors, errors
    ctx.close()


def test_v020_brain_dump_letter_freezer_boxes_guests_broken_routines(base_url, browser):
    """v0.20 on a phone: brain dump and a letter, the freezer, a box and its page, guests, something's broken,
    Settings (Tomorrow message, work hours), and the kids' routine on the tablet."""
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())
    _sign_in(page, url)
    # brain dump from Today
    page.get_by_role("button", name="Brain dump").click()
    page.get_by_label("Type or paste everything on your mind").fill("buy bin bags; fix the gate latch; swimming gala friday 5pm")
    page.get_by_role("button", name="Sort it out").click()
    page.get_by_role("button", name="Add these").wait_for()
    assert page.locator("#dump-review li").count() == 3
    page.get_by_role("button", name="Add these").click()
    page.locator("#dump-review").filter(has_text="Added").wait_for()
    # a letter (the demo assistant reads a sample school letter)
    page.set_input_files("#letter-photo", files=[{"name": "letter.jpg", "mimeType": "image/jpeg",
                                                   "buffer": b"\xff\xd8\xff\xe0" + b"\x00" * 300}])
    page.locator("#dump-review h3").filter(has_text="Oakfield Primary School").wait_for()
    assert page.get_by_role("checkbox", name="Pay £8.50 to Oakfield Primary School (ParentPay)", exact=True).is_checked()
    page.get_by_role("button", name="Close").last.click()
    page.goto(f"{url}/app/#page/freezer-block")
    # freezer
    page.locator("#freezer-list li").first.wait_for()
    page.get_by_role("button", name="Used one portion of Spaghetti bolognese").click()
    page.locator("#toast").filter(has_text="2 left").wait_for()
    page.locator("#freezer-add summary").click()
    page.get_by_label("What's going in?").fill("Leek soup")
    page.get_by_role("button", name="Add to the freezer list").click()
    page.locator("#freezer-list").filter(has_text="Leek soup").wait_for()
    # boxes
    page.goto(f"{url}/app/#page/boxes-block")
    page.get_by_label("Find something in a box").fill("where are the christmas lights")
    page.get_by_role("button", name="Find it").click()
    page.locator("#boxes-answer").filter(has_text="box 1").wait_for()
    # guests
    page.goto(f"{url}/app/#page/guests-block")
    page.locator("#guests-summary").filter(has_text="Grandma Pat").wait_for()
    page.get_by_role("button", name="Show Wi-Fi on the display").click()
    page.locator("#toast").filter(has_text="3 days").wait_for()
    # something's broken
    page.goto(f"{url}/app/#page/broken-block")
    page.get_by_label("What's broken?").fill("kettle")
    page.get_by_role("button", name="Look it up").click()
    page.locator("#broken-result").filter(has_text="full refund").wait_for()
    page.get_by_label("What's wrong with the Russell Hobbs kettle?").fill("It won't switch on")
    page.get_by_role("button", name="Write to the shop about the Russell Hobbs kettle").click()
    page.locator("#toast").filter(has_text="Gmail drafts").wait_for()
    # the box page
    page.goto(f"{url}/app/#page/boxes-block")
    page.get_by_role("link", name="Open box 1, Christmas decorations").click()
    page.get_by_role("heading", level=1, name="Box 1: Christmas decorations").wait_for()
    page.get_by_role("button", name="Took Wreath out of the box").click()
    page.locator("#box-status").filter(has_text="off the list").wait_for()
    # labels and the guest sheet draw their codes
    page.goto(f"{url}/app/labels.html")
    page.locator(".label svg").first.wait_for()
    page.goto(f"{url}/app/guest.html")
    page.locator("#gw-qr svg").wait_for()
    assert page.locator("#gw-ssid").inner_text() == "Apple-Home"
    # Settings: the Tomorrow message
    page.goto(f"{url}/app/#settings?sec=tomorrow-setup")
    page.locator("#tomorrow-setup summary").click()
    page.locator("#tm-preview").filter(has_text=re.compile(".")).wait_for()
    page.get_by_role("button", name="Save Tomorrow message").click()
    page.locator("#toast").filter(has_text="Saved").wait_for()
    # Settings: work hours (each grown-up's own; a night shift runs into the next morning)
    page.goto(f"{url}/app/#page/workhours")
    page.locator("#wh-summary").filter(has_text="Mon to Thu 08:30-17:30").wait_for()
    page.get_by_role("button", name="Add hours on Saturday").click()
    assert page.get_by_label("Start (Saturday)").input_value() == "09:00"
    page.get_by_label("Finish (Saturday)").fill("12:00")
    page.get_by_role("button", name="Save work hours").click()
    page.locator("#toast").filter(has_text="Joe's work hours saved").wait_for()
    page.locator("#wh-summary").filter(has_text="Sat 09:00-12:00").wait_for()
    page.get_by_label("Whose work hours").select_option(label="Sue")
    page.locator("#wh-summary").filter(has_text="Thu 19:30-07:30").wait_for()
    assert page.locator("#wh-thu-0-note").inner_text() == "Finishes the next morning."
    assert not errors, errors
    ctx.close()
    # the kids' tablet: tick the routine
    kctx = browser.new_context(bypass_csp=True, viewport={"width": 1024, "height": 768}, locale="en-GB")
    kp = kctx.new_page()
    kp.on("pageerror", lambda e: errors.append(str(e)))
    kp.goto(f"{url}/app/kids.html")
    kp.get_by_label("Household key (a grown-up types this once)").fill("demo")
    kp.get_by_role("button", name="Start").click()
    kp.get_by_role("button", name="Routine").click()
    kp.locator(".routine-step").first.click()
    kp.wait_for_function("document.querySelector('.routine-step[aria-pressed=true]') !== null")
    assert not errors, errors
    kctx.close()


def test_v022_radio_settings_and_programmes(base_url, browser):
    """v0.22 on a phone: Radio settings (Spotify steps, topics), adding a programme that starts before work, its
    first break, and the Radio dialog from Today (the sample household can't play Spotify, and says so)."""
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url)
    page.goto(f"{url}/app/#page/radio-settings")
    page.locator("#radio-set-shows li").filter(has_text="Commute home").wait_for()
    assert page.get_by_label("Redirect URI for Spotify").input_value().endswith("/radio/spotify/callback")
    page.get_by_label("News topics you're interested in").fill("Milton Keynes, NHS")
    page.get_by_role("button", name="Save radio settings").click()
    page.locator("#toast").filter(has_text="Radio settings saved").wait_for()
    page.locator("#radio-set-shows li").filter(has_text="Commute home").wait_for()
    # v0.25: the Life OS phone app is the way in; the sample household has no update feed, so it says it's coming
    assert page.get_by_role("button", name="Link the Life OS phone app").is_disabled()
    page.locator("#radio-helper-status").filter(has_text="next Life OS update").wait_for()
    page.locator("#radio-car-other summary").click()  # the links for another automation app
    page.get_by_role("button", name="Make the car links").click()
    page.locator("#toast").filter(has_text="Car links made").wait_for()
    assert "/radio/car/" in page.get_by_label('Link for "connected to the car"').input_value()
    assert page.get_by_label("Voice for breaks on a phone").input_value() == "phone"
    page.get_by_role("button", name="Add a programme").click()
    page.get_by_label("Programme name").fill("School run")
    page.get_by_label("How it starts by itself").select_option("car")
    assert page.locator("#rs-auto-row").is_hidden()
    page.get_by_label("When it starts").select_option("work")
    assert page.locator("#rs-at-field").is_hidden() and page.locator("#rs-before-field").is_visible()
    page.get_by_label("Minutes before work starts").fill("30")
    page.get_by_role("checkbox", name="Dinner tonight").check()
    page.get_by_role("button", name="Hear what the first break would say").click()
    page.locator("#rs-preview-text").filter(has_text="on Life OS Radio").wait_for()
    page.get_by_role("button", name="Save programme").click()
    page.locator("#toast").filter(has_text="School run saved").wait_for()
    page.locator("#radio-set-shows li").filter(has_text="30 minutes before work").wait_for()
    # the Radio from Today
    page.goto(f"{url}/app/#today")
    page.get_by_role("button", name="Radio", exact=True).click()
    page.locator("#radio-status").filter(has_text="Nothing's on").wait_for()
    page.get_by_role("button", name="Play School run").click()
    page.locator("#toast").filter(has_text="connected").wait_for()  # nobody's Spotify is connected in the sample
    page.keyboard.press("Escape")
    page.goto(f"{url}/app/#today?radio=1")  # a notification's Open Radio link
    page.locator("#radio-dialog[open]").wait_for()
    assert page.url.endswith("#today")
    assert not errors, errors
    ctx.close()


def test_v024_search_opens_screens_settings_and_the_households_things(base_url, browser):
    """v0.24 on a phone: the Search button in the top bar finds a setting, a document and a box, and each result
    opens the right screen with the focus on the right part (Ctrl+K opens it too)."""
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url)

    def search(q):
        page.get_by_role("button", name="Search or ask Life OS").first.click()
        box = page.get_by_label("What are you looking for, or what do you want to ask?")
        box.fill(q)
        page.locator("#search-status").filter(has_text="found").wait_for()

    search("backups")
    page.locator("#search-results").get_by_role("button", name=re.compile(r"^Backups")).click()
    page.wait_for_function("document.activeElement && document.activeElement.id === 'page-title'")
    assert page.url.endswith("#page/backups") and page.locator("#page-title").inner_text() == "Backups"

    search("leo passport")
    docs = page.get_by_role("region", name="Documents")
    docs.get_by_role("button", name=re.compile(r"^Leo's passport")).click()
    page.locator("#docs-block").wait_for()
    page.wait_for_function("document.activeElement && document.activeElement.id === 'page-title'")
    assert page.url.endswith("#page/docs-block") and page.locator("#page-title").inner_text() == "Documents"

    search("move server")  # a section inside Settings opens itself
    page.locator("#search-results").get_by_role("button", name=re.compile(r"^Move Life OS to a server")).click()
    page.wait_for_function("document.activeElement && document.activeElement.closest('#move-server')")
    assert page.locator("#move-server").get_attribute("open") is not None

    page.keyboard.press("Control+k")
    assert page.locator("#search-dialog").is_visible()
    page.get_by_label("What are you looking for, or what do you want to ask?").fill("christmas lights")
    page.get_by_role("region", name="Boxes").get_by_role("button", name=re.compile(r"^Christmas decorations")).click()
    page.wait_for_url(re.compile(r"/app/box\.html\?id="))
    assert not errors
    ctx.close()


def test_v026_android_layout_tabs_pages_back_and_ask(base_url, browser):
    """v0.26 on a phone: four tabs, Home as tiles and short pages, Settings as a list, Back goes up a level, old
    links still land in the right place, and the same top bar searches or asks."""
    url, svc = base_url
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, url)
    assert [a.inner_text().strip() for a in page.locator("#tabbar a").all()] == ["Today", "To-do", "Lists", "Home"]
    screen = page.viewport_size["height"]
    for route, most in [("home", 2), ("settings", 3), ("home/house", 1.5), ("page/display-block", 1.2)]:
        page.goto(f"{url}/app/#{route}")
        page.wait_for_timeout(800)
        assert page.evaluate("document.documentElement.scrollHeight") < screen * most, route  # short pages
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0, route  # nothing spills sideways
    # Opened straight from a link: Back goes up a level (feature -> its group -> Home)
    page.goto(f"{url}/app/#page/freezer-block")
    page.get_by_role("heading", level=1, name="Freezer").wait_for()
    assert page.locator("#tabbar a[aria-current=page]").inner_text().strip() == "Home"
    page.get_by_role("button", name="Back").click()
    page.wait_for_url(re.compile("#home/info$"))
    page.get_by_role("link", name=re.compile("^Freezer")).wait_for()
    # Older links from notifications keep working
    page.goto(f"{url}/app/#tasks?sec=meals")
    page.locator("#sec-meals").wait_for()
    assert page.locator("#tabbar a[aria-current=page]").inner_text().strip() == "Lists"
    page.goto(f"{url}/app/#settings?sec=computer")
    page.get_by_role("heading", level=1, name="Updates and this computer").wait_for()
    page.goto(f"{url}/app/#tasks?sec=money")
    page.get_by_role("heading", level=1, name="Money").wait_for()
    # A question in the top bar goes to Ask
    page.goto(f"{url}/app/#today")
    page.get_by_role("button", name="Search or ask Life OS").first.click()
    page.get_by_label("What are you looking for, or what do you want to ask?").fill("anything in the calendar for tomorrow?")
    first = page.locator("#search-results section").first
    first.get_by_role("button", name=re.compile("^Ask: ")).click()
    page.wait_for_url(re.compile("#ask$"))
    page.locator("#chat .msg.me").filter(has_text="anything in the calendar for tomorrow?").wait_for()
    page.locator("#chat .msg.ai:not(.thinking)").last.wait_for()
    assert not errors, errors
    ctx.close()


def test_the_app_runs_under_its_content_security_policy(base_url, browser):
    """v0.27: the app's pages send a content security policy; nothing the app itself does may be blocked by it."""
    url, svc = base_url
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, locale="en-GB")
    page = ctx.new_page()
    page.on("dialog", lambda d: d.accept())
    page.add_init_script("window.__csp = []; document.addEventListener('securitypolicyviolation', "
                         "(e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI));")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    r = page.goto(f"{url}/app/")
    assert "script-src 'self'" in (r.headers.get("content-security-policy") or "")
    page.get_by_role("button", name="Joe").click()
    page.get_by_label("Household key").fill("demo")
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("heading", level=1).filter(has_text="Joe").wait_for()
    for tab in ("To-do", "Lists", "Home", "Today"):
        page.get_by_role("link", name=tab, exact=True).first.click()
        page.wait_for_timeout(600)
    page.goto(f"{url}/app/#settings")
    page.wait_for_timeout(800)
    for extra in ("wall.html", "kids.html", "week.html"):
        page.goto(f"{url}/app/{extra}")
        page.wait_for_timeout(600)
    assert page.evaluate("window.__csp") == [] and errors == []
    ctx.close()


def test_the_app_opens_from_the_phone_and_updates_whole(base_url, browser):
    """v0.27: the service worker serves the app from the phone at once; its cache is named after the version and the
    files, and copies marked as coming from the front door while the server is off are never saved."""
    url, svc = base_url
    ctx, page = _phone(browser)
    _sign_in(page, url, "Joe")
    page.evaluate("navigator.serviceWorker.ready")
    page.wait_for_function("navigator.serviceWorker.controller !== null || true")
    sw = page.request.get(f"{url}/app/sw.js").text()
    import re
    from lifeos import __version__
    assert re.search(rf'const CACHE = "lifeos-shell-{re.escape(__version__)}-[0-9a-f]{{10}}";', sw)
    page.reload()
    page.get_by_role("heading", level=1).filter(has_text="Joe").wait_for()
    names = page.evaluate("caches.keys()")
    assert any(n.startswith(f"lifeos-shell-{__version__}-") for n in names)
    cached = page.evaluate("caches.open((await caches.keys())[0]).then((c) => c.keys()).then((ks) => ks.map((r) => new URL(r.url).pathname))"
                           .replace("(await caches.keys())[0]", f"'{[n for n in names if n.startswith('lifeos-shell')][0]}'"))
    assert "/app/app.js" in cached and "/app/index.html" in cached
    assert "/app/wall.html" in cached and "/app/kids.js" in cached  # the stand-alone pages are part of the version
    assert not any("?" in c for c in cached)
    # With no connection, each page opens as itself (the kitchen display used to open as the phone app)
    ctx.set_offline(True)
    for path, title in (("wall.html", "Kitchen display"), ("kids.html", "Chores"), ("box.html?id=abc", "Box"),
                        ("?add=1", "Life OS")):
        page.goto(f"{url}/app/{path}")
        assert title in page.title(), path
    ctx.set_offline(False)
    ctx.close()


def test_a_slow_today_shows_this_mornings_copy_marked_and_never_yesterdays(base_url, browser):
    """v0.27: Today slower than 12 s shows the phone's copy from earlier today, saying so, and tries again; a copy from
    another day is never shown as today's."""
    url, svc = base_url
    ctx, page = _phone(browser, service_workers="block")
    _sign_in(page, url, "Joe")
    page.get_by_role("heading", level=1).filter(has_text="Joe").wait_for()
    page.context.route("**/api/today*", lambda route: None)  # never answered: the app gives up after 12 s
    # a copy saved a minute ago
    page.evaluate("""() => { const k = Object.keys(localStorage).find((x) => x.endsWith('/api/today'));
      const c = JSON.parse(localStorage.getItem(k)); c.at = Date.now() - 60e3; c.data.name = 'Joe (EARLIER COPY)';
      localStorage.setItem(k, JSON.stringify(c)); }""")
    page.get_by_role("button", name="Refresh").first.click()
    page.get_by_text("Life OS is slow to answer").wait_for(timeout=20000)
    assert page.get_by_text("EARLIER COPY").count() >= 1
    # yesterday's copy is never shown as today's
    page.evaluate("""() => { const k = Object.keys(localStorage).find((x) => x.endsWith('/api/today'));
      const c = JSON.parse(localStorage.getItem(k)); c.at = Date.now() - 30 * 3600e3; c.data.name = 'Joe (YESTERDAY)';
      localStorage.setItem(k, JSON.stringify(c)); }""")
    page.get_by_role("button", name="Refresh").first.click()
    page.wait_for_timeout(14000)
    assert page.get_by_text("YESTERDAY").count() == 0
    ctx.close()


def test_v0266_next_7_days_and_reload_on_coming_back(base_url, browser):
    """Something added in Google Tasks while Life OS was in the background is there when you switch back."""
    url, svc = base_url
    from lifeos.integrations.google import DEFAULT_LIST
    g = svc.google.people["me"]
    due = lambda n: (date.today() + timedelta(days=n)).isoformat()  # noqa: E731
    ctx, page = _phone(browser)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.request.post(f"{url}/api/login", data=json.dumps({"key": "demo", "person": "me"}),
                      headers={"Content-Type": "application/json"})
    back = """() => { for (const v of ['hidden', 'visible']) {
        Object.defineProperty(document, 'visibilityState', { value: v, configurable: true });
        document.dispatchEvent(new Event('visibilitychange')); } }"""
    added = []
    try:
        page.goto(f"{url}/app/#today")
        page.locator("#soon-block").wait_for()
        for where, title in (("#today", "Added while away one"), ("#tasks", "Added while away two")):
            page.goto(f"{url}/app/{where}")
            page.wait_for_timeout(3200)
            added.append(g.add_task(DEFAULT_LIST, title, due=due(2)))
            assert page.get_by_text(title).count() == 0
            page.evaluate(back)
            box = "#soon-list" if where == "#today" else "#todo-groups"
            page.locator(box).get_by_text(title).wait_for(timeout=5000)
        # Nothing being typed is lost
        page.wait_for_timeout(3200)
        page.locator("#todo-text").fill("half a thought")
        page.evaluate(back)
        page.wait_for_timeout(800)
        assert page.locator("#todo-text").input_value() == "half a thought"
        assert not errors, errors
    finally:
        for t in g.list_tasks(DEFAULT_LIST):
            if t["title"].startswith("Added while away"):
                g.complete_task(DEFAULT_LIST, t["id"])
        ctx.close()


def test_what_now_picks_jobs_for_the_time_and_place(base_url, browser):
    """v0.27.3: Today > What now? lists the to-dos that fit; changing time or place asks again."""
    url, svc = base_url
    ctx, page = _phone(browser)
    _sign_in(page, url, "Joe")
    page.get_by_role("button", name="What now?").click()
    page.get_by_role("heading", name="What should I do now?").wait_for()
    page.locator("#now-body").get_by_text("You have").or_(page.locator("#now-body").get_by_text("Nothing on your list")).first.wait_for()
    page.get_by_role("button", name="At the computer").click()
    assert page.get_by_role("button", name="At the computer").get_attribute("aria-pressed") == "true"
    page.locator("#now-body p").first.wait_for()
    ctx.close()
