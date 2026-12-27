"""v0.27.3 "What should I do now?": the to-dos that fit the time you have, where you are and the time of day.

Rule-based (no AI, so it's instant and works on the free tier): how long until your next calendar event or work,
what each to-do needs (the computer, a phone call in office hours, being out while shops are open, daylight for
the garden, being at home), how long it takes, and how urgent it is. The assistant uses the same picker when asked
"what should I do now?" (tool suggest_now). Read only: it never changes a to-do.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime

log = logging.getLogger(__name__)

PLACES = {"computer": "At the computer", "out": "Out and about", "home": "At home", "any": "Anywhere"}

COMPUTER = re.compile(r"\b(email|e-mail|online|website|form|account|renew|apply|application|order|book|booking|pay|"
                      r"transfer|password|login|log in|sign up|cancel|subscription|insurance|tax|hmrc|bank|coinbase|"
                      r"github|invoice|research|compare|look up|print|scan|upload|download|spreadsheet|write|update)\b",
                      re.I)
CALL = re.compile(r"\b(call|ring|phone|chase|speak to|talk to)\b", re.I)
OUT = re.compile(r"\b(collect|pick up|drop off|drop|return|post office|post|shop|buy|tip|dump|recycling centre|"
                 r"chemist|pharmacy|bank branch|wash the car|car wash|petrol|fuel|tyres?|garage|haircut|vet)\b", re.I)
GARDEN = re.compile(r"\b(garden|lawn|mow|hedge|plant|weed|shed|fence|patio|gutter|outside|roof)\b", re.I)
HOME = re.compile(r"\b(clear out|tidy|clean|sort out|fix|fit|hang|paint|assemble|build|wardrobe|toys|loft|garage|"
                  r"cupboard|fridge|oven|washing|laundry|iron|declutter|shelf|shelves|bulb)\b", re.I)

CATEGORY_PLACE = {"Errands": "out", "Car": "out", "Admin and renewals": "computer", "Home maintenance": "home",
                  "DIY and projects": "home", "Garden": "home", "Kids": "home"}

# Rough UK daylight by month (first and last good hour outside), for garden jobs
DAYLIGHT = {1: (8, 16), 2: (8, 17), 3: (7, 18), 4: (7, 19), 5: (6, 20), 6: (6, 21), 7: (6, 21), 8: (7, 20),
            9: (7, 19), 10: (8, 17), 11: (8, 16), 12: (8, 15)}


def needs(t: dict) -> dict:
    """What a to-do needs: where ('computer', 'out', 'home' or 'any'), and whether it's a call."""
    text = f"{t.get('title', '')} {t.get('next_action') or ''}"
    sol = t.get("solution") or {}
    if sol.get("status") == "ready" and sol.get("kind") == "buy":
        place = "computer"  # Life OS has a basket ready: ordering is a few taps
    elif OUT.search(text):
        place = "out"
    elif COMPUTER.search(text):
        place = "computer"
    elif GARDEN.search(text) or HOME.search(text):
        place = "home"
    else:
        place = CATEGORY_PLACE.get(t.get("category") or "", "any")
    return {"place": place, "call": bool(CALL.search(text)), "garden": bool(GARDEN.search(text))
            or t.get("category") == "Garden"}


def _free_minutes(svc, person: str, now: datetime) -> tuple[int | None, str]:
    """Minutes until this person's next calendar event or work (None: nothing else today), and what it is."""
    from . import scheduling
    try:
        busy = scheduling.busy_times(svc, 2)
    except Exception as e:  # noqa: BLE001 - without the calendar, the time you said is used
        log.warning("busy times unreadable: %s", e)
        return None, ""
    names = svc.settings.household.get("names") or {}
    mine = busy.get(names.get(person, person.title()), []) + busy.get("Family", [])
    end_of_day = now.replace(hour=23, minute=59)
    for s, f in sorted(mine):
        if s <= now < f:
            return 0, "you're busy right now"
    nxt = min((s for s, _ in mine if now < s <= end_of_day), default=None)
    if nxt is None:
        return None, ""
    return int((nxt - now).total_seconds() // 60), f"next thing at {nxt.strftime('%H:%M')}"


def _when_ok(need: dict, now: datetime) -> str:
    """'' when it can be done now, else why not."""
    h, wd = now.hour + now.minute / 60, now.weekday()
    if need["call"] and (wd >= 5 or not 9 <= h < 17):
        return "calls are best 9 to 5 on a weekday"
    if need["place"] == "out":
        close = 16 if wd == 6 else 17.5  # Sundays: shorter hours
        if not 9 <= h < close:
            return "shops and the tip are shut now"
    if need["garden"]:
        first, last = DAYLIGHT[now.month]
        if not first <= h < last:
            return "it's dark outside"
    if need["place"] == "home" and not 7 <= h < 21.5:
        return "too late for noisy jobs"
    return ""


def _why(t: dict, need: dict, minutes: int) -> str:
    bits = []
    if t.get("days") is not None and t["days"] < 0:
        bits.append(f"overdue by {-t['days']} day{'s' if t['days'] != -1 else ''}")
    elif t.get("days") == 0:
        bits.append("due today")
    elif t.get("days") is not None and t["days"] <= 7:
        bits.append(f"due in {t['days']} day{'s' if t['days'] != 1 else ''}")
    effort = int(t.get("effort_min") or 30)
    bits.append(f"about {effort} min" if effort < 60 else f"about {effort / 60:g} hour{'s' if effort > 60 else ''}")
    bits.append({"computer": "needs the computer", "out": "needs you out", "home": "at home"}.get(need["place"], ""))
    if need["call"]:
        bits.append("a phone call")
    return " · ".join(b for b in bits if b)


def suggest(svc, person: str, minutes: int | None = None, place: str = "any", now: datetime | None = None,
            items: list[dict] | None = None, limit: int = 3) -> dict:
    """The best few to-dos for right now. minutes: how long you have (None = until your next thing, else an hour).
    place: 'computer', 'out', 'home' or 'any'."""
    from . import scheduling, todos
    tz = scheduling._tz(svc.settings)
    now = now or datetime.now(tz)
    place = place if place in PLACES else "any"
    until, what = _free_minutes(svc, person, now)
    if minutes is None:
        minutes = 60 if until is None else max(0, min(until - 5, 180))
        how_long = f"until your {what}" if what else "about an hour"
    else:
        how_long = f"{minutes} minutes" if minutes < 60 else f"{minutes / 60:g} hour{'s' if minutes > 60 else ''}"
        if until is not None and until < minutes:
            how_long += f" (careful: {what})"
    if items is None:
        items = todos.with_my_tasks(svc, person, todos.list_todos(svc))
    picks, later = [], []
    for t in items:
        r = t.get("request")
        if r and r.get("status") not in ("drafted", "replied", "visited"):
            continue  # waiting on someone else
        if t.get("bucket") == "someday":
            continue
        need = needs(t)
        if place != "any" and need["place"] not in (place, "any"):
            continue
        effort = int(t.get("effort_min") or 30)
        not_now = _when_ok(need, now)
        days = t.get("days")
        urgency = (60 if days is not None and days < 0 else 45 if days == 0 else 25 if days is not None and days <= 3
                   else 15 if t.get("bucket") == "this_week" else 5 if t.get("bucket") == "now" else 0)
        score = urgency + (4 - int(t.get("priority") or 3)) * 8
        if effort <= minutes:
            score += 10 * effort / max(minutes, 15)  # uses the time well
        elif effort <= minutes * 2 and t.get("quick"):
            score -= 5
        else:
            continue  # doesn't fit
        if t.get("quick") and minutes <= 30:
            score += 10
        entry = {"id": t["id"], "list": t["list"], "title": t["title"], "reminder": bool(t.get("reminder")),
                 "next_action": t.get("next_action") or "", "place": need["place"], "score": round(score, 1),
                 "why": _why(t, need, minutes)}
        (later if not_now else picks).append({**entry, "not_now": not_now})
    picks.sort(key=lambda x: -x["score"])
    later.sort(key=lambda x: -x["score"])
    if minutes < 10:
        lead = "You've hardly any time before your next thing: maybe just tick something quick."
    elif not picks:
        lead = "Nothing on your list fits right now."
    else:
        lead = f"You have {how_long}. Best fits:"
    return {"minutes": minutes, "place": place, "how_long": how_long, "lead": lead, "time": now.strftime("%H:%M"),
            "picks": picks[:limit], "later": later[:2]}


def as_text(s: dict) -> str:
    """For the assistant and the speakers."""
    lines = [s["lead"]]
    lines += [f"{i}. {p['title']} ({p['why']})" for i, p in enumerate(s["picks"], 1)]
    if s["later"]:
        lines.append("Not now: " + "; ".join(f"{p['title']} ({p['not_now']})" for p in s["later"]))
    return "\n".join(lines)

