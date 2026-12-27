"""Google accounts for each adult in the household (for example you and your wife).

Each person connects their own account from the app and chooses whether Life OS may use their Gmail.
Tokens live in secrets/google_token_<person>.json. Calendars are merged; tasks and email are per person.
"""
from __future__ import annotations

import copy
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from collections.abc import Callable

log = logging.getLogger("lifeos.accounts")


class _Serialised:
    """Google's API client is not thread-safe. The app and scheduled routines run in different threads, so every call
    on one person's account goes through a lock. v0.27: one lock per Google service (each service has its own
    connection), so the calendar and the to-do lists are read at the same time, and a slow Gmail read or the hourly
    spreadsheet copy no longer holds up the to-do list.

    Reads are also remembered for a short time (CACHE_SECONDS), so opening the app doesn't wait on the same Google
    requests again and again. A change through Life OS forgets what it affects (v0.27: only that list, or only the
    calendar; it used to forget everything), so the next read shows it."""

    CACHE_SECONDS = 60
    READS = {"list_tasks", "list_names", "events"}
    WRITES = {"add_task", "complete_task", "move_task_due", "add_event", "delete_event", "delete_task", "send_email",
              "update_task", "create_draft", "delete_draft", "send_draft", "delete_list"}
    LIST_WRITES = {"add_task", "complete_task", "move_task_due", "delete_task", "update_task", "delete_list"}
    SERVICE = {
        "events": "calendar", "add_event": "calendar", "delete_event": "calendar",
        "search_mail": "gmail", "mark_handled": "gmail", "relabel": "gmail", "message_text": "gmail",
        "get_draft": "gmail", "create_draft": "gmail", "send_email": "gmail", "thread_messages": "gmail",
        "draft_exists": "gmail", "delete_draft": "gmail", "send_draft": "gmail",
        "sheet_create": "sheets", "sheet_write": "sheets",
    }  # anything else is Tasks

    def __init__(self, inner):
        self._inner = inner
        self._locks = {k: threading.RLock() for k in ("tasks", "calendar", "gmail", "sheets")}
        self._cache_lock = threading.Lock()
        self._cache: dict = {}
        self._gen = 0  # v0.27: bumped by forget(): a read that started before a Refresh isn't remembered after it

    def _lock_for(self, name: str):
        return self._locks[self.SERVICE.get(name, "tasks")]

    def __getattr__(self, name):
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr

        def call(*args, **kwargs):
            with self._lock_for(name):
                if name in self.READS:
                    key = (name, args, tuple(sorted(kwargs.items())))
                    hit = self._recall(key)
                    if hit is not None:
                        return hit
                    gen = self._gen
                    result = attr(*args, **kwargs)
                    self._remember(key, result, gen)
                    return result
                try:
                    return attr(*args, **kwargs)
                finally:  # even when Google answered with an error: the change may have happened
                    if name in self.WRITES:
                        self._forget_for(name, args, kwargs)
        return call

    def _recall(self, key):
        with self._cache_lock:
            hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < self.CACHE_SECONDS:
            return copy.deepcopy(hit[1])
        return None

    def _remember(self, key, result, gen: int | None = None) -> None:
        now = time.monotonic()
        value = (now, copy.deepcopy(result))
        with self._cache_lock:
            if gen is not None and gen != self._gen:
                return  # Refresh was pressed while this was being read: it may be the old answer
            if len(self._cache) > 200:  # keys with dates in them (calendar look-ups) would otherwise pile up for good
                self._cache = {k: v for k, v in self._cache.items() if now - v[0] < self.CACHE_SECONDS}
            self._cache[key] = value

    def _forget_for(self, name: str, args: tuple, kwargs: dict) -> None:
        """What a change makes out of date: that list (and the list names, which adding can change), or the
        calendar. Gmail and the spreadsheet aren't remembered, so their changes forget nothing."""
        with self._cache_lock:
            if name in self.LIST_WRITES:
                list_name = args[0] if args else kwargs.get("list_name")
                if not isinstance(list_name, str):
                    self._cache.clear()
                    return
                wanted = list_name.lower()
                self._cache = {k: v for k, v in self._cache.items()
                               if not (k[0] == "list_names" or (k[0] == "list_tasks" and k[1]
                                                                and str(k[1][0]).lower() == wanted))}
            elif self.SERVICE.get(name) == "calendar":
                self._cache = {k: v for k, v in self._cache.items() if k[0] != "events"}

    def list_tasks_many(self, list_names) -> dict:
        """v0.27: several lists at once (one batch request to Google for the ones not remembered). Each name maps to
        its tasks or to the error that list gave; lists read this way are remembered as list_tasks(name) is."""
        with self._locks["tasks"]:
            out: dict = {}
            missing = []
            for name in dict.fromkeys(list_names):
                hit = self._recall(("list_tasks", (name,), ()))
                if hit is not None:
                    out[name] = hit
                else:
                    missing.append(name)
            if missing:
                gen = self._gen
                many = getattr(self._inner, "list_tasks_many", None)
                if many is not None:
                    got = many(missing)
                else:  # a client without batches (the demo, tests): one at a time
                    got = {}
                    for name in missing:
                        try:
                            got[name] = self._inner.list_tasks(name)
                        except Exception as e:
                            got[name] = e
                for name in missing:
                    res = got.get(name, RuntimeError(f"No answer for the list {name}"))
                    if not isinstance(res, Exception):
                        self._remember(("list_tasks", (name,), ()), res, gen)
                    out[name] = res
            return {name: out[name] for name in dict.fromkeys(list_names)}

    def forget(self) -> None:
        with self._cache_lock:
            self._gen += 1
            self._cache.clear()


def _worth_retrying(e: Exception) -> bool:
    """A network or server problem (try again later), not a revoked or expired sign-in (needs reconnecting)."""
    text = f"{type(e).__name__} {e}".lower()
    if "invalid_grant" in text or "unauthorized" in text or "invalid_client" in text:
        return False
    return any(w in text for w in ("transport", "timeout", "timed out", "connection", "temporar", "unavailable",
                                   "503", "502", "500", "name resolution", "network"))


class GoogleAccounts:
    def __init__(self, settings, factory: Callable | None = None, people: dict | None = None):
        """people lets tests inject ready-made clients: {'me': FakeGoogle(), 'wife': FakeGoogle()}."""
        self.settings = settings
        self._factory = factory
        self.people: dict = dict(people) if people is not None else {}
        self._retry: dict = {}
        self._retry_lock = threading.Lock()
        if people is None:
            self.reload()

    # ---------- people ----------
    @property
    def person_ids(self) -> list[str]:
        return list(self.settings.household.get("adults") or ["me"])

    def display_name(self, person: str) -> str:
        return (self.settings.household.get("names") or {}).get(person, person.title())

    @property
    def owner(self) -> str:
        """Whose Google Tasks hold the shared household lists."""
        return self.settings.household.get("tasks_owner") or self.person_ids[0]

    def token_path(self, person: str) -> Path:
        return Path(self.settings.google_token_file).parent / f"google_token_{person}.json"

    def _make(self, token_file: str):
        if self._factory:
            return _Serialised(self._factory(token_file))
        from .integrations.google import Google

        return _Serialised(Google(token_file, "primary"))

    def reload(self) -> None:
        # v0.27: the new set is built first, then swapped in (requests meanwhile used to see nobody connected); an
        # account that can't load because Google couldn't be reached is tried again when it's next needed
        people, retry = {}, {}
        legacy = Path(self.settings.google_token_file)
        for person in self.person_ids:
            path = self.token_path(person)
            if not path.exists() and person == self.person_ids[0] and legacy.exists():
                path = legacy  # token made by scripts/google_auth.py before multi-account support
            if path.exists():
                started = time.monotonic()  # the wait before the next try counts from here, not from the failure
                try:
                    people[person] = self._make(str(path))
                except Exception as e:  # a revoked or broken token should not stop the service
                    log.warning("Google account for %s could not load: %s", person, e)
                    if _worth_retrying(e):
                        retry[person] = (str(path), started)
        self.people = people
        self._retry = retry

    def retry_pending(self) -> list[str]:
        """v0.27, every 5 minutes from the scheduler: accounts that couldn't load because Google was unreachable
        (most screens check who's connected before asking, so waiting to be asked would never come). Returns who
        loaded."""
        loaded = []
        for person in list(self._retry):
            self._try_again(person)
            if person in self.people:
                loaded.append(person)
        return loaded

    def _try_again(self, person: str) -> None:
        """An account that failed to load because Google was unreachable: tried again, at most every 5 minutes."""
        waiting = self._retry.get(person)
        if not waiting or time.monotonic() - waiting[1] < 280:  # the job runs every 300 s: a little slack
            return
        if not self._retry_lock.acquire(blocking=False):
            return  # already being tried
        try:
            self._load_again(person, waiting)
        finally:
            self._retry_lock.release()

    def _load_again(self, person: str, waiting: tuple) -> None:
        started = time.monotonic()
        try:
            self.people[person] = self._make(waiting[0])
            self._retry.pop(person, None)
            log.info("Google account for %s loaded on a second try", person)
        except Exception as e:
            log.warning("Google account for %s still couldn't load: %s", person, e)
            self._retry[person] = (waiting[0], started) if _worth_retrying(e) else None
            if self._retry[person] is None:
                self._retry.pop(person, None)

    def forget_cached(self) -> None:
        """Drop remembered Google reads (the app's Refresh button)."""
        for g in self.people.values():
            if hasattr(g, "forget"):
                g.forget()

    def disconnect(self, person: str) -> None:
        self.token_path(person).unlink(missing_ok=True)
        self.people.pop(person, None)

    # ---------- access ----------
    def get(self, person: str | None = None):
        person = person or self.owner
        if person not in self.people:
            self._try_again(person)
        if person not in self.people:
            raise RuntimeError(f"{self.display_name(person)}'s Google account is not connected yet. "
                               "Connect it in the app under Settings.")
        return self.people[person]

    def status(self) -> list[dict]:
        return [{"person": p, "name": self.display_name(p), "connected": p in self.people,
                 "gmail": bool(p in self.people and getattr(self.people[p], "has_gmail", True))}
                for p in self.person_ids]

    def __bool__(self) -> bool:
        return bool(self.people)

    # ---------- merged calendar ----------
    def events_all(self, days: int = 1) -> list[dict]:
        merged: dict[str, dict] = {}

        def add(events, who):
            for e in events:
                key = e.get("uid") or e.get("id")
                if key in merged:
                    if who not in merged[key]["who"]:
                        merged[key]["who"].append(who)
                else:
                    merged[key] = {**e, "who": [who]}

        # Each person's calendar is fetched at the same time (they have separate locks).
        jobs = [(self.display_name(p), g, None) for p, g in self.people.items()]
        family = self.settings.family_calendar_id
        if family and family != "primary" and self.owner in self.people:
            jobs.append(("Family", self.people[self.owner], family))

        def fetch(job):
            who, g, cal = job
            try:
                return who, (g.events(days=days, calendar_id=cal) if cal else g.events(days=days))
            except Exception as e:
                log.warning("calendar for %s failed: %s", who, e)
                return who, []

        with ThreadPoolExecutor(max_workers=max(1, len(jobs))) as pool:
            for who, events in pool.map(fetch, jobs):
                add(events, who)
        return sorted(merged.values(), key=lambda e: e.get("start") or "")
