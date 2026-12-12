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
