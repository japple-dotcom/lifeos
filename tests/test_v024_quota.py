"""v0.24.3: Google's free Gemini allowances. Flash allows 5 requests a minute and 20 a day, Flash-Lite 15 and 500.

Background work starts on the light model, a model whose allowance is used up is skipped until it starts again, the
free tier's per-minute limit is kept to, and a used-up allowance is one plain sentence a day, not a raw error."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google.genai import types  # noqa: E402

from lifeos import aierrors, providers, scheduler  # noqa: E402
from lifeos.providers import GeminiProvider, GeminiQuotaSpent  # noqa: E402

FLASH, LITE = "gemini-3.8-flash", "gemini-3.5-flash-lite"
DAILY = ("429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota. Quota exceeded "
         "for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 20, model: "
         "gemini-3.8-flash', 'details': [{'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'}]}}")
MINUTE = ("429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'Please retry in 21.4s.', 'details': "
          "[{'quotaId': 'GenerateRequestsPerMinutePerProjectPerModel-FreeTier'}]}}")


class Quota(Exception):
    def __init__(self, msg):
        super().__init__(msg)
        self.code = 429


class Gem:
    """generate_content that answers "ok", except for models listed in `fail` (which raise that error)."""

    def __init__(self, fail=None):
        self.fail, self.calls = dict(fail or {}), []
        self.models = SimpleNamespace(generate_content=self._gen)

    def _gen(self, model, contents, config):
        self.calls.append(model)
        if model in self.fail:
            raise Quota(self.fail[model])
        return SimpleNamespace(candidates=[SimpleNamespace(
            content=types.Content(role="model", parts=[types.Part(text="ok")]))])


def ask(p, **kw):
    return p.chat("system", [], "hello", lambda *_: ("", False), **kw)


def test_background_work_starts_on_the_light_model_and_people_on_the_main_one():
    gem = Gem()
    p = GeminiProvider(client=gem, model=FLASH, model_deep=FLASH, fallbacks=(), light=LITE)
    assert ask(p, background=True) == "ok" and gem.calls == [LITE]
    assert ask(p, quick=True) == "ok" and gem.calls[-1] == LITE
    assert ask(p) == "ok" and gem.calls[-1] == FLASH
    assert p.chain(FLASH) == [FLASH, LITE] and p.chain(FLASH, background=True) == [LITE, FLASH]


def test_a_used_up_model_is_skipped_until_its_allowance_starts_again():
    gem = Gem({FLASH: DAILY})
    p = GeminiProvider(client=gem, model=FLASH, model_deep=FLASH, fallbacks=(), light=LITE)
    assert ask(p) == "ok" and gem.calls == [FLASH, LITE]  # Flash's 20 are gone: Flash-Lite answers
    until, daily = p.spent[FLASH]
    left = min(providers.DAILY_RECHECK, providers.next_pacific_midnight() - providers.time.time())
    assert daily and abs(until - providers.time.time() - left) < 5  # an hour at most, never past midnight in California
    assert ask(p) == "ok" and gem.calls == [FLASH, LITE, LITE]       # not asked again meanwhile


def test_a_limit_naming_both_minute_and_day_counts_as_a_minute():
    both = MINUTE.replace("}]}}", "}, {'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'}]}}")
    daily, secs = providers.quota_wait(Quota(both))
    assert not daily and secs < 30  # never left unused for the day by mistake


def test_a_per_minute_limit_waits_only_as_long_as_google_says():
    gem = Gem({FLASH: MINUTE})
    p = GeminiProvider(client=gem, model=FLASH, model_deep=FLASH, fallbacks=(), light=LITE)
    ask(p)
    until, daily = p.spent[FLASH]
    assert not daily and 20 < until - providers.time.time() <= 23


def test_everything_used_up_is_one_plain_sentence_not_a_raw_error():
    gem = Gem({FLASH: DAILY, LITE: DAILY})
    p = GeminiProvider(client=gem, model=FLASH, model_deep=FLASH, fallbacks=(), light=LITE)
    with pytest.raises(GeminiQuotaSpent) as e:
        ask(p)
    assert e.value.daily and e.value.models_tried == [FLASH, LITE]
    assert "starts again at 8am UK time" in aierrors.explain(e.value, "gemini")
    with pytest.raises(GeminiQuotaSpent):
        ask(p)
    assert gem.calls == [FLASH, LITE]  # the second time nobody was asked


def test_the_free_tier_keeps_under_each_models_requests_a_minute(monkeypatch):
    clock = {"t": 1_000_000.0}
    waits = []
    monkeypatch.setattr(providers.time, "time", lambda: clock["t"])

    def sleep(s):
        waits.append(s)
        clock["t"] += s
    monkeypatch.setattr(providers.time, "sleep", sleep)
    gem = Gem()
    p = GeminiProvider(client=gem, model=LITE, model_deep=LITE, fallbacks=(), light="", free_tier=True)
    for _ in range(16):
        ask(p)
    assert len(gem.calls) == 16 and len(waits) == 1 and 59 < waits[0] <= 61  # the 16th waited for a free slot
    # Someone waiting isn't held up when another model has room: Flash is full, so Flash-Lite answers at once.
    gem2 = Gem()
    q = GeminiProvider(client=gem2, model=FLASH, model_deep=FLASH, fallbacks=(), light=LITE, free_tier=True)
    for _ in range(6):
        ask(q)
    assert gem2.calls == [FLASH] * 5 + [LITE] and len(waits) == 1


def test_a_loop_that_hits_the_allowance_says_so_once_a_day(svc):
    agent = SimpleNamespace(svc=svc, provider=SimpleNamespace(name="gemini"))
    spent = GeminiQuotaSpent("Gemini's free daily allowance is used up (per day, free tier)", [FLASH, LITE], True)
    scheduler.tell_loop_failed(agent, "inbox_triage", spent)
    scheduler.tell_loop_failed(agent, "morning_brief", spent)
    assert len(svc.notifier.pushes) == 1
    note = svc.notifier.pushes[0]
    assert note["title"] == "Life OS assistant" and "8am UK" in note["message"] and "RESOURCE_EXHAUSTED" not in note["message"]
    scheduler.tell_loop_failed(agent, "inbox_triage", RuntimeError("Gmail said no"))
    assert svc.notifier.pushes[-1]["message"].startswith("Inbox triage didn't run:")
