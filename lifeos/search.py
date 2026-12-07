"""v0.24 search: one box in the app that finds the household's own things and says where they live.

The phone searches its screens and settings itself (web/search.js). This finds data: to-dos, list items (Shopping
and the other shared lists), renewals, dinners, projects, bills, the home manual, documents (where they're kept),
boxes, the freezer, the contents list, people and presents, trades and contacts, and home details.

Grown-ups only (the kids' tablet and the kitchen display can't call it). Nothing here goes to the assistant or to
Google: it reads what Life OS already shows the person, and each result says which screen and part to open.
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta

log = logging.getLogger(__name__)

PER_KIND = 6
MAX_QUERY = 60


def _norm(text) -> str:
    return re.sub(r"['’-]", "", str(text or "").lower())  # Wi-Fi = wifi, Leo's = leos


def words(q: str) -> list[str]:
    return [w for w in re.split(r"[^\w£]+", _norm((q or "")[:MAX_QUERY])) if w]


def _hit(ws: list[str], *texts) -> int:
    """0 = no match. Higher = better: every word must appear somewhere; the first text (the title) counts most."""
    title = _norm(texts[0])
    rest = _norm(" ".join(str(t or "") for t in texts[1:]))
    score = 0
    for w in ws:
        if title.startswith(w) or f" {w}" in f" {title}":
            score += 3
        elif w in title:
            score += 2
        elif w in rest:
            score += 1
        else:
            return 0
    return score


def _add(groups: dict, label: str, ws: list[str], title: str, detail: str, route: str, target: str = "",
         href: str = "", *more) -> None:
    score = _hit(ws, title, detail, *more)
    if score:
        groups.setdefault(label, []).append({"title": title, "detail": detail, "route": route, "target": target,
                                             "href": href, "score": score})


def _safely(name: str, fn) -> None:
    try:
        fn()
    except Exception as e:  # one part going wrong (Google not reachable, say) never stops the rest
        log.warning("search: %s failed: %s", name, e)


def find(svc, q: str) -> dict:
    ws = words(q)
    if not ws or len("".join(ws)) < 2:
        return {"query": q, "groups": [], "count": 0}
    s, store = svc.settings, svc.store
    groups: dict[str, list] = {}

    def todo_items():
        from . import todos
        for t in todos.list_todos(svc):
            detail = " · ".join(x for x in (t.get("category") or t.get("list"), _due_words(t.get("due")),
                                             f"Project: {t['project']}" if t.get("project") else "") if x)
            _add(groups, "To-dos", ws, t["title"], detail, "tasks", href=f"#tasks/{t['id']}")

    def list_items():
        if not svc.google:
            return
        g = svc.google.get(None)
        for name in s.task_lists:
            for t in g.list_tasks(name):
                if t.get("status") != "completed":
                    _add(groups, "Lists", ws, t["title"], f"On the {name} list", "tasks",
                         href=f"#tasks?sec=lists&list={_q(name)}")

    def renewals():
        for r in store.renewals():
            _add(groups, "Renewals", ws, r["name"], f"Due {_day(r['due_date'])}", "tasks", "renewals-title", "",
                 r.get("category"), r.get("notes"))

    def dinners():
        today = date.today()
        for m in store.meals_between((today - timedelta(days=7)).isoformat(), (today + timedelta(days=21)).isoformat()):
            _add(groups, "Dinners", ws, m["dinner"], _day(m["day"]), "tasks", "meals-title")

    def projects():
        for p in store.projects():
            _add(groups, "Projects", ws, p["name"], p.get("goal") or "Project", "tasks", href="#tasks?sec=projects")

    def bills():
        for b in store.records("bill"):
            _add(groups, "Bills", ws, b.get("provider", ""), f"£{b.get('amount', 0):.2f} {b.get('period', '')}".strip(),
                 "tasks", href="#tasks?sec=money")

    def manual():
        for m in store.records("manual"):
            _add(groups, "Home manual", ws, m.get("title", ""), _short(m.get("details", "")), "home", "manual-title",
                 "", m.get("section"))

    def documents():
        for d in store.records("document"):
            title = f"{d['whose']}'s {d['kind'].lower()}" if d.get("whose") else d.get("kind", "")
            _add(groups, "Documents", ws, title, f"Kept: {d.get('where', '')}", "home", "docs-title", "",
                 d.get("kind"), d.get("notes"))

    def boxes():
        for b in store.records("box"):
            items = b.get("items") or []
            got = [i for i in items if any(w in _norm(i) for w in ws)]
            detail = f"{b.get('where', '')}" + (f": {', '.join(got[:3])}" if got else "")
            _add(groups, "Boxes", ws, b.get("name", ""), detail, "home", "",
                 f"box.html?id={_q(b['id'])}", " ".join(items), b.get("notes"))

    def freezer():
        for f in store.records("freezer"):
            n = f.get("portions") or 1
            _add(groups, "Freezer", ws, f.get("name", ""), f"{n} portion{'s' if n != 1 else ''}"
                 + (f", {f['where']}" if f.get("where") else ""), "home", "freezer-title", "", f.get("notes"))

    def contents():
        for i in store.records("item"):
            _add(groups, "Contents list", ws, i.get("name", ""), i.get("room", ""), "home", "contents-title", "",
                 i.get("notes"))

    def people():
        for p in store.records("profile"):
            _add(groups, "People and presents", ws, p.get("name", ""), p.get("relation") or "Presents and sizes",
                 "home", "gifts-title", "", p.get("likes"),
                 " ".join(w.get("title", "") for w in p.get("wishlist") or []))

    def contacts():
        for c in store.contacts():
            detail = " · ".join(x for x in (c.get("trade", "").capitalize(), c.get("company"), c.get("phone")) if x)
            _add(groups, "Trades and contacts", ws, c["name"], detail, "home", "ct-title", "", c.get("notes"))

    def details():
        for d in store.home_details():
            _add(groups, "Home details", ws, f"{d['area']}: {d['item']}", _short(d["details"]), "home", "hd-title", "",
                 d["details"])

    for name, fn in (("to-dos", todo_items), ("lists", list_items), ("renewals", renewals), ("dinners", dinners),
                     ("projects", projects), ("bills", bills), ("manual", manual), ("documents", documents),
                     ("boxes", boxes), ("freezer", freezer), ("contents", contents), ("people", people),
                     ("contacts", contacts), ("details", details)):
        _safely(name, fn)
    out = []
    for label, items in groups.items():
        items.sort(key=lambda r: -r["score"])
        out.append({"label": label, "best": items[0]["score"],
                    "items": [{k: v for k, v in r.items() if k != "score"} for r in items[:PER_KIND]],
                    "more": max(0, len(items) - PER_KIND)})
    out.sort(key=lambda g: -g["best"])
    for g in out:
        g.pop("best")
    return {"query": q, "groups": out, "count": sum(len(g["items"]) for g in out)}


def _q(text: str) -> str:
    from urllib.parse import quote
    return quote(str(text), safe="")


def _short(text: str, n: int = 90) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _day(iso: str) -> str:
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return ""
    from .dates import fmt
    return d.strftime(fmt("%a %-d %b %Y"))


def _due_words(iso: str) -> str:
    return f"Due {_day(iso)}" if iso else ""
