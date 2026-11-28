"""Each grown-up's usual work hours, kept on the Life OS computer. They count as busy everywhere Life OS looks for free
time (scheduling.busy_times): tradespeople visits, blocking time for a job, the admin hour, date night, the school
run, childcare gaps and "is anyone in for the parcel".

- Up to three blocks a day (a split day: 08:30-12:30 and 13:30-18:00), and night shifts (20:00-08:00 runs into the
  next morning).
- Not on bank holidays, if chosen (gov.uk's list for England and Wales, Scotland or Northern Ireland, fetched once a
  week and kept).
- Not on a day with an all-day entry in that person's calendar like "Annual leave", "Day off", "Holiday" or "Away".
- Anything else in the calendar (an extra shift, a course) is busy as it always was.
Only busy/free is used; nothing about the work itself is stored or sent anywhere.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, time, timedelta

log = logging.getLogger("lifeos.workhours")
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
REGIONS = {"england-and-wales": "England and Wales", "scotland": "Scotland", "northern-ireland": "Northern Ireland"}
OFF_WORDS = ("annual leave", "day off", "days off", "off work", "leave", "holiday", "away", "trip", "abroad",
             "not working", "lieu")
_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def _jget(svc, key: str) -> dict:
    try:
        v = json.loads(svc.store.get_state(key, "") or "{}")
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def cfg(svc) -> dict:
    """{person: {'days': {'mon': [['08:30', '17:30']], ...}, 'bank_holidays_off': bool}} for each adult."""
    saved = _jget(svc, "work_hours")
    out = {}
    for p in svc.settings.household.get("adults") or []:
        c = saved.get(p) or {}
        out[p] = {"days": {d: [list(b) for b in (c.get("days") or {}).get(d, [])] for d in DAYS},
                  "bank_holidays_off": bool(c.get("bank_holidays_off", True))}
    return out


def region(svc) -> str:
    r = _jget(svc, "work_hours").get("_region") or "england-and-wales"
    return r if r in REGIONS else "england-and-wales"


def save(svc, person: str, days: dict, bank_holidays_off: bool = True, region_name: str | None = None) -> dict:
    if person not in (svc.settings.household.get("adults") or []):
        raise ValueError("Choose one of the grown-ups.")
    clean: dict[str, list[list[str]]] = {}
    for d in DAYS:
        blocks = []
        for b in (days or {}).get(d) or []:
            if isinstance(b, dict):
                b = [b.get("start", ""), b.get("end", "")]
            start, end = (str(x or "").strip() for x in (list(b) + ["", ""])[:2])
            if not start and not end:
                continue
            if not (_TIME.fullmatch(start) and _TIME.fullmatch(end)):
                raise ValueError(f"{d.title()}: times look like 08:30.")
            if start == end:
                raise ValueError(f"{d.title()}: the start and finish are the same.")
            blocks.append([start, end])
        if len(blocks) > 3:
            raise ValueError(f"{d.title()}: up to three blocks a day.")
        blocks.sort()
        for (a1, b1), (a2, _) in zip(blocks, blocks[1:], strict=False):
            if b1 <= a1 or a2 < b1:  # a night shift runs past midnight, so nothing can start after it that day
                raise ValueError(f"{d.title()}: the blocks overlap.")
        clean[d] = blocks
    saved = _jget(svc, "work_hours")
    saved[person] = {"days": clean, "bank_holidays_off": bool(bank_holidays_off)}
    if region_name is not None:
        if region_name not in REGIONS:
            raise ValueError("Choose England and Wales, Scotland or Northern Ireland.")
        saved["_region"] = region_name
    svc.store.set_state("work_hours", json.dumps(saved))
    return cfg(svc)[person]


# ---------- bank holidays ----------
# gov.uk's list as at November 2026, used until the first fetch works (and in the sample household).
KNOWN = {
    "england-and-wales": [
        ("2026-01-01", "New Year's Day"), ("2026-04-03", "Good Friday"), ("2026-04-06", "Easter Monday"),
        ("2026-05-04", "Early May bank holiday"), ("2026-05-25", "Spring bank holiday"),
        ("2026-08-31", "Summer bank holiday"), ("2026-12-25", "Christmas Day"), ("2026-12-28", "Boxing Day"),
        ("2027-01-01", "New Year's Day"), ("2027-03-26", "Good Friday"), ("2027-03-29", "Easter Monday"),
        ("2027-05-03", "Early May bank holiday"), ("2027-05-31", "Spring bank holiday"),
        ("2027-08-30", "Summer bank holiday"), ("2027-12-27", "Christmas Day"), ("2027-12-28", "Boxing Day"),
        ("2028-01-03", "New Year's Day"), ("2028-04-14", "Good Friday"), ("2028-04-17", "Easter Monday"),
        ("2028-05-01", "Early May bank holiday"), ("2028-05-29", "Spring bank holiday"),
        ("2028-08-28", "Summer bank holiday"), ("2028-12-25", "Christmas Day"), ("2028-12-26", "Boxing Day")],
    "scotland": [
        ("2026-01-01", "New Year's Day"), ("2026-01-02", "2nd January"), ("2026-04-03", "Good Friday"),
        ("2026-05-04", "Early May bank holiday"), ("2026-05-25", "Spring bank holiday"),
        ("2026-06-15", "World Cup bank holiday"), ("2026-08-03", "Summer bank holiday"),
        ("2026-11-30", "St Andrew's Day"), ("2026-12-25", "Christmas Day"), ("2026-12-28", "Boxing Day"),
        ("2027-01-01", "New Year's Day"), ("2027-01-04", "2nd January"), ("2027-03-26", "Good Friday"),
        ("2027-05-03", "Early May bank holiday"), ("2027-05-31", "Spring bank holiday"),
        ("2027-08-02", "Summer bank holiday"), ("2027-11-30", "St Andrew's Day"), ("2027-12-27", "Christmas Day"),
        ("2027-12-28", "Boxing Day"), ("2028-01-03", "New Year's Day"), ("2028-01-04", "2nd January"),
        ("2028-04-14", "Good Friday"), ("2028-05-01", "Early May bank holiday"),
        ("2028-05-29", "Spring bank holiday"), ("2028-08-07", "Summer bank holiday"),
        ("2028-11-30", "St Andrew's Day"), ("2028-12-25", "Christmas Day"), ("2028-12-26", "Boxing Day")],
    "northern-ireland": [
        ("2026-01-01", "New Year's Day"), ("2026-03-17", "St Patrick's Day"), ("2026-04-03", "Good Friday"),
        ("2026-04-06", "Easter Monday"), ("2026-05-04", "Early May bank holiday"),
        ("2026-05-25", "Spring bank holiday"), ("2026-07-13", "Battle of the Boyne (Orangemen's Day)"),
        ("2026-08-31", "Summer bank holiday"), ("2026-12-25", "Christmas Day"), ("2026-12-28", "Boxing Day"),
        ("2027-01-01", "New Year's Day"), ("2027-03-17", "St Patrick's Day"), ("2027-03-26", "Good Friday"),
        ("2027-03-29", "Easter Monday"), ("2027-05-03", "Early May bank holiday"),
        ("2027-05-31", "Spring bank holiday"), ("2027-07-12", "Battle of the Boyne (Orangemen's Day)"),
        ("2027-08-30", "Summer bank holiday"), ("2027-12-27", "Christmas Day"), ("2027-12-28", "Boxing Day"),
        ("2028-01-03", "New Year's Day"), ("2028-03-17", "St Patrick's Day"), ("2028-04-14", "Good Friday"),
        ("2028-04-17", "Easter Monday"), ("2028-05-01", "Early May bank holiday"),
        ("2028-05-29", "Spring bank holiday"), ("2028-07-12", "Battle of the Boyne (Orangemen's Day)"),
        ("2028-08-28", "Summer bank holiday"), ("2028-12-25", "Christmas Day"), ("2028-12-26", "Boxing Day")],
}
FEED = "https://www.gov.uk/bank-holidays.json"


def holiday_list(svc, http=None, today: date | None = None) -> list[tuple[str, str]]:
    """(ISO date, name) of this region's bank holidays. gov.uk's list is fetched at most once a week and kept;
    offline, the last list (or the one Life OS came with) is used."""
    cache = _jget(svc, "bank_holidays")
    today = today or date.today()
    fetched = str(cache.get("fetched") or "")
    try:
        stale = not fetched or (today - date.fromisoformat(fetched)).days >= 7
    except ValueError:
        stale = True
    if stale and not svc.settings.demo and cache.get("tried") != today.isoformat():
        cache["tried"] = today.isoformat()  # one try a day, so an offline computer isn't kept waiting
        svc.store.set_state("bank_holidays", json.dumps(cache))
        try:
            import httpx
            r = (http or httpx).get(FEED, timeout=6, follow_redirects=False)
            if r.status_code == 200:
                data = r.json()
                fresh = {k: [[str(e["date"]), str(e.get("title") or "Bank holiday")]
                             for e in (data.get(k) or {}).get("events", []) if e.get("date")] for k in REGIONS}
                if any(fresh.values()):
                    cache = {"fetched": today.isoformat(), **fresh}
                    svc.store.set_state("bank_holidays", json.dumps(cache))
        except Exception as e:  # noqa: BLE001 - offline: keep the last list
            log.info("bank holidays not refreshed: %s", e)
    r = region(svc)
    rows = cache.get(r) or KNOWN[r]
    return [(str(a), str(b).replace("\u2019", "'")) for a, b in rows]


def bank_holidays(svc, http=None, today: date | None = None) -> set[str]:
    return {d for d, _ in holiday_list(svc, http, today)}


def next_holiday(svc, today: date | None = None) -> dict | None:
    today = today or date.today()
    for d, name in sorted(holiday_list(svc, today=today)):
        if d >= today.isoformat():
            return {"date": d, "name": name}
    return None


# ---------- the busy blocks ----------
def _off_day(summary: str) -> bool:
    low = (summary or "").lower()
    return any(re.search(rf"\b{re.escape(w)}\b", low) for w in OFF_WORDS)


def busy(svc, start: date, days: int, tz, all_day_events: list[dict] | None = None,
         http=None) -> dict[str, list[tuple[datetime, datetime]]]:
    """Work blocks per adult display name between `start` and `start + days`, skipping their days off."""
    c = cfg(svc)
    if not any(any(v["days"].values()) for v in c.values()):
        return {}
    names = svc.settings.household.get("names") or {}
    off: dict[str, set[str]] = {}
    for e in all_day_events or []:
        if not _off_day(e.get("summary", "")):
            continue
        s = date.fromisoformat(str(e["start"])[:10])
        f = date.fromisoformat(str(e.get("end") or "")[:10]) if e.get("end") else s + timedelta(days=1)
        for who in e.get("who") or []:
            d = s
            while d < f and (d - s).days < 400:
                off.setdefault(who, set()).add(d.isoformat())
                d += timedelta(days=1)
    holidays = bank_holidays(svc, http) if any(v["bank_holidays_off"] for v in c.values()) else set()
    out: dict[str, list[tuple[datetime, datetime]]] = {}
    for person, v in c.items():
        name = names.get(person, person.title())
        mine = off.get(name, set())
        for i in range(-1, days + 1):  # from the day before, for a night shift running into the first morning
            d = start + timedelta(days=i)
            if d.isoformat() in mine or (v["bank_holidays_off"] and d.isoformat() in holidays):
                continue
            for a, b in v["days"][DAYS[d.weekday()]]:
                s = datetime.combine(d, time.fromisoformat(a), tz)
                f = datetime.combine(d if b > a else d + timedelta(days=1), time.fromisoformat(b), tz)
                out.setdefault(name, []).append((s, f))
    return out


def summary(v: dict) -> str:
    """'Mon to Thu 08:30-17:30, Fri 08:30-13:00' for the settings screen."""
    def text(blocks):
        return ", ".join(f"{a}-{b}" for a, b in blocks)
    groups: list[list] = []
    for d in DAYS:
        t = text(v["days"][d])
        if not t:
            continue
        if groups and groups[-1][2] == t and DAYS.index(groups[-1][1]) == DAYS.index(d) - 1:
            groups[-1][1] = d
        else:
            groups.append([d, d, t])
    if not groups:
        return "No work hours set"
    def span(a, b):
        gap = DAYS.index(b) - DAYS.index(a)
        return a.title() if not gap else f"{a.title()} and {b.title()}" if gap == 1 else f"{a.title()} to {b.title()}"
    return ", ".join(f"{span(a, b)} {t}" for a, b, t in groups)


def overview(svc) -> dict:
    names = svc.settings.household.get("names") or {}
    people = [{"id": p, "name": names.get(p, p.title()), **v, "summary": summary(v)} for p, v in cfg(svc).items()]
    return {"people": people, "region": region(svc),
            "regions": [{"id": k, "name": v} for k, v in REGIONS.items()],
            "next_holiday": next_holiday(svc)}
