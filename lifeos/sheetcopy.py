"""A copy of what Life OS keeps, as a Google Sheet in one grown-up's Google Drive, so it can be read (and isn't lost)
even when the Life OS computer is off or gone. Brought up to date every hour when something has changed, and with
Settings > Backups > Update the spreadsheet now.

One tab per kind of thing: renewals, bills, chores done, dinners, to-do details, projects, contacts, tradespeople,
things bought and done, trips, gift memory, work hours, and so on (new kinds of record get a tab by themselves).
To-dos and calendar entries already live in Google Tasks and Google Calendar. Editing the sheet changes nothing in
Life OS: it's a copy to read, search and keep. Putting Life OS back on a computer is still the encrypted backup.

Never in it, because they never go to Google: the documents list, the home contents list, storage boxes, the freezer,
the Wi-Fi password, the babysitter sheet, private home-manual entries, attachments, chats with the assistant, keys,
sign-ins, and any field called a password, PIN, code, token or secret.

Google access: the drive.file permission, which reaches only files Life OS itself made (not the rest of the Drive),
and the Google Sheets API switched on in the Google Cloud project.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime

log = logging.getLogger("lifeos.sheetcopy")
STATE = "sheet_copy"
TITLE = "Life OS copy"
TABLES = {  # store table -> tab
    "renewals": "Renewals", "chore_log": "Chores done", "meals": "Dinners", "task_meta": "To-do details",
    "projects": "Projects", "home_details": "Home details", "contacts": "Contacts",
    "trade_requests": "Tradespeople requests", "activity": "Bought and done", "products": "Saved products",
    "notes": "Saved facts",
}
KINDS = {  # record kind -> tab (kinds not listed get "Records: <kind>")
    "bill": "Bills", "trip": "Trips", "profile": "Gift memory", "manual": "Home manual", "purchase": "Purchases",
    "subscription": "Subscriptions", "car": "Cars", "car_cost": "Car costs", "goal": "Pocket money goals",
    "reading": "Reading log", "homework": "Homework", "parcel": "Parcels", "meter_reading": "Meter readings",
    "party": "Parties", "datenight": "Date nights", "covered": "Childcare covered", "school_day": "School days",
    "christmas": "Christmas", "claim": "Claims and repairs", "guest_visit": "Guest visits", "clean_done": "Cleaning done",
    "energy_run": "Cheap energy runs", "vacuum_run": "Vacuum runs",
}
# Never sent to Google (CLAUDE.md): kept on the Life OS computer only.
PRIVATE_KINDS = {"document", "item", "box", "freezer", "file", "sitter", "livetest"}
SKIP_KINDS = {"todo_add"}  # bookkeeping only (adds already received from a phone), nothing worth keeping
SECRET_WORDS = {"password", "passcode", "pin", "code", "token", "secret", "wifi", "ssid", "alarm"}
MAX_CELL = 5000


def _secret(key: str) -> bool:
    return bool(SECRET_WORDS & set(str(key).lower().replace("-", "_").split("_")))


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False, separators=(", ", ": "))
    return str(v)[:MAX_CELL]


def _rows_from_dicts(items: list[dict]) -> list[list]:
    cols: list[str] = []
    for it in items:
        for k in it:
            if k not in cols and not _secret(k):
                cols.append(k)
    first = [c for c in ("id", "at", "updated_at") if c in cols]
    cols = first + [c for c in cols if c not in first]
    return [[c.replace("_", " ").capitalize() for c in cols]] + [[_cell(it.get(c)) for c in cols] for it in items]


def tabs(svc) -> dict[str, list[list]]:
    """Everything for the copy, tab by tab (first row of each is the header)."""
    out: dict[str, list[list]] = {}
    for table, title in TABLES.items():
        try:
            cols, rows = svc.store.table_rows(table)
        except Exception as e:  # noqa: BLE001 - one table that can't be read doesn't stop the rest
            log.warning("copy: %s skipped: %s", table, e)
            continue
        keep = [i for i, c in enumerate(cols) if not _secret(c)]
        if table == "notes" and "key" in cols:  # saved facts: leave out any called a password, code and so on
            k = cols.index("key")
            rows = [r for r in rows if not _secret(str(r[k]).replace(" ", "_"))]
        if table == "home_details":  # v0.27: details that look like a password, a code or the Wi-Fi
            from . import manual
            rows = [r for r in rows if not manual.looks_private(*r)]
        out[title] = [[cols[i].replace("_", " ").capitalize() for i in keep]] + [[_cell(r[i]) for i in keep] for r in rows]
    for kind in svc.store.record_kinds():
        if kind in PRIVATE_KINDS or kind in SKIP_KINDS:
            continue
        items = svc.store.records(kind)
        if kind == "manual":
            from . import manual
            items = [r for r in items if not manual.is_private(r)]
        if items:
            out[KINDS.get(kind, f"Records: {kind}")[:90]] = _rows_from_dicts(items)
    try:
        from . import workhours
        names = svc.settings.household.get("names") or {}
        out["Work hours"] = [["Person", "Usual hours", "Off on bank holidays"]] + [
            [names.get(p, p.title()), workhours.summary(v), "Yes" if v["bank_holidays_off"] else "No"]
            for p, v in workhours.cfg(svc).items()]
    except Exception as e:  # noqa: BLE001
        log.warning("copy: work hours skipped: %s", e)
    try:
        from . import routines
        def steps(c: dict, key: str) -> str:
            return ", ".join(s.get("text", "") for s in (c.get(key) or []))
        rows = [["Child", "Morning steps", "Bedtime steps", "Leave at", "Bed at"]]
        for kid, c in (routines.cfg(svc) or {}).items():
            rows.append([kid, steps(c, "morning"), steps(c, "bedtime"), c.get("leave_at", ""), c.get("bed_at", "")])
        if len(rows) > 1:
            out["Kids' routines"] = rows
    except Exception as e:  # noqa: BLE001
        log.warning("copy: routines skipped: %s", e)
    return out


def _about(at: str, counts: dict[str, int]) -> list[list]:
    return [["Life OS copy", ""],
            ["Last brought up to date", at],
            ["What this is", "A copy of what Life OS keeps, updated every hour when something changes. Editing it "
                             "changes nothing in Life OS. To-dos and calendar entries are in Google Tasks and Calendar."],
            ["Never in here", "The documents list, home contents, storage boxes, the freezer, the Wi-Fi password, the "
                              "babysitter sheet, private home-manual entries, attachments, chats, keys and passwords. "
                              "They stay on the Life OS computer (and in its encrypted backup)."],
            ["", ""], ["Tab", "Rows"]] + [[t, n] for t, n in counts.items()]


def _cfg(svc) -> dict:
    try:
        v = json.loads(svc.store.get_state(STATE, "") or "{}")
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def _save(svc, c: dict) -> None:
    svc.store.set_state(STATE, json.dumps(c))


def _can(g) -> bool:
    v = getattr(g, "has_sheets", False)
    return bool(v() if callable(v) else v)


def owner(svc) -> str | None:
    """Whose Google Drive the sheet lives in: the one chosen before, else the first grown-up whose sign-in allows it."""
    acc = svc.google
    if acc is None or not hasattr(acc, "status"):
        return None
    chosen = _cfg(svc).get("person")
    allowed = [st["person"] for st in acc.status() if st["connected"] and _can(acc.get(st["person"]))]
    return chosen if chosen in allowed else (allowed[0] if allowed else None)


def status(svc) -> dict:
    c = _cfg(svc)
    who = owner(svc)
    names = svc.settings.household.get("names") or {}
    connected = [st for st in (svc.google.status() if svc.google is not None and hasattr(svc.google, "status") else [])
                 if st["connected"]]
    return {"on": bool(c.get("on")), "url": c.get("url", ""), "at": c.get("at", ""), "error": c.get("error", ""),
            "person": who, "name": names.get(who, (who or "").title()) if who else "",
            "can": bool(who), "connected": [st["person"] for st in connected]}


def run(svc, force: bool = False, now: datetime | None = None) -> dict:
    """Brings the sheet up to date (making it the first time). Skipped when nothing has changed, unless forced."""
    c = _cfg(svc)
    if not (c.get("on") or force):
        return status(svc)
    who = owner(svc)
    if not who:
        c["error"] = ("Life OS needs permission to make one file in a Google Drive: in Settings, Google accounts, press "
                      "Connect again for yourself and tick the Google Drive box. In Google Cloud, switch on the Google "
                      "Sheets API too (console.cloud.google.com/apis/library/sheets.googleapis.com).")
        _save(svc, c)
        return status(svc)
    data = tabs(svc)
    digest = hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()
    if not force and c.get("hash") == digest and c.get("id") and not c.get("error"):
        return status(svc)
    g = svc.google.get(who)
    at = (now or datetime.now()).strftime("%d/%m/%Y %H:%M")
    try:
        if not c.get("id") or c.get("person") != who:
            made = g.sheet_create(TITLE)
            c.update(id=made["id"], url=made["url"], person=who)
        try:
            g.sheet_write(c["id"], {"About": _about(at, {t: len(r) - 1 for t, r in data.items()}), **data})
        except Exception as e:  # noqa: BLE001
            if "not found" not in str(e).lower() and "404" not in str(e):
                raise
            made = g.sheet_create(TITLE)  # the sheet was deleted in Drive: start a new one
            c.update(id=made["id"], url=made["url"], person=who)
            g.sheet_write(c["id"], {"About": _about(at, {t: len(r) - 1 for t, r in data.items()}), **data})
        c.update(on=True, hash=digest, at=at, error="")
    except Exception as e:  # noqa: BLE001
        from . import aierrors
        c["error"] = aierrors.explain_google(e)
        log.warning("spreadsheet copy failed: %s", e)
    _save(svc, c)
    return status(svc)


def turn(svc, on: bool, person: str | None = None) -> dict:
    c = _cfg(svc)
    c["on"] = bool(on)
    if person:
        c["person"] = person
    _save(svc, c)
    return run(svc, force=True) if on else status(svc)


def hourly(svc) -> None:
    try:
        run(svc)
    except Exception as e:  # noqa: BLE001 - the scheduler keeps going
        log.warning("spreadsheet copy: %s", e)
