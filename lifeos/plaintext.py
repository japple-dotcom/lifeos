"""v0.26.1: the assistant's words as plain text. Gemini and Claude like Markdown (**bold**, # headings, * bullets);
nothing in Life OS shows Markdown (the app, the kitchen display and notifications show text as it is), so the stars and
hashes would appear on screen. clean() keeps the words and the line breaks and drops the marks. Stdlib only."""
from __future__ import annotations

import re

_BOLD = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", re.S)
_ITALIC = re.compile(r"(?<![\w*])([*_])(?=[^\s*_])(.+?)(?<=[^\s*_])\1(?![\w*])")
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)")
_HEADING = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+", re.M)
_BULLET = re.compile(r"^([ \t]*)[*+-][ \t]+", re.M)
_RULE = re.compile(r"^[ \t]*([-*_])([ \t]*\1){2,}[ \t]*$\n?", re.M)
_QUOTE = re.compile(r"^[ \t]*>[ \t]?", re.M)
_CODE = re.compile(r"`{1,3}([^`]*)`{1,3}")


def clean(text: str) -> str:
    """'**Bins** go out tonight' -> 'Bins go out tonight'; '* milk' -> '• milk'; '## Today' -> 'Today'."""
    if not text or not any(c in text for c in "*_#`[>"):
        return text or ""
    t = _CODE.sub(r"\1", text)
    t = _RULE.sub("", t)
    t = _HEADING.sub("", t)
    t = _QUOTE.sub("", t)
    t = _BULLET.sub(lambda m: m.group(1) + "• ", t)
    t = _LINK.sub(lambda m: m.group(1) if m.group(1) == m.group(2) else f"{m.group(1)} ({m.group(2)})", t)
    for _ in range(2):  # bold inside italic and the other way round
        t = _BOLD.sub(r"\2", t)
        t = _ITALIC.sub(r"\2", t)
    t = t.replace("**", "")  # an unmatched pair left over
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()
