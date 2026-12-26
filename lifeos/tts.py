"""Turning a sentence into a short audio clip for a Google speaker, with no extra software or keys:

- Mac: the built-in voice (`say`, a British voice when there is one) as WAV.
- Windows: the built-in Windows voice (System.Speech, through PowerShell) as WAV.
- Linux: espeak-ng or pico2wave if installed, as WAV.
- Or, if chosen (or nothing above is available): Google Translate's voice as MP3 (needs the internet; the same voice
  Home Assistant uses by default).

Clips are kept in memory for ten minutes behind an unguessable link, so the speaker can fetch one once.
"""
from __future__ import annotations

import logging
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time

log = logging.getLogger("lifeos.tts")
KEEP_SECONDS = 600
MAX_CHARS = 1500
_CLIPS: dict[str, tuple[float, bytes, str]] = {}
_LOCK = threading.Lock()
UK_VOICES = ("Daniel", "Kate", "Serena", "Oliver", "Stephanie", "Jamie")


def _run(args: list[str], timeout: float = 30, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, timeout=timeout, check=False, env=env)


def _mac(text: str, voice: str = "") -> bytes | None:
    if sys.platform != "darwin" or not shutil.which("say"):
        return None
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "clip.wav")
        src = os.path.join(d, "text.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write(text)
        import re
        listed = _run(["say", "-v", "?"], timeout=10).stdout.decode("utf-8", "replace")
        british = [m.group(1).strip() for m in re.finditer(r"^(.+?)\s{2,}en_GB\b", listed, re.M)]
        voices = ([voice] if voice else []) + sorted(british, key=lambda v: (
            0 if "(Enhanced)" in v or "(Premium)" in v else 1, UK_VOICES.index(v.split(" (")[0])
            if v.split(" (")[0] in UK_VOICES else 99))
        for v in voices + [""]:
            args = ["say", *(["-v", v] if v else []), "--file-format=WAVE", "--data-format=LEI16@22050", "-o", out, "-f", src]
            r = _run(args)
            if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 1000:
                with open(out, "rb") as f:
                    return f.read()
    return None


def _windows(text: str) -> bytes | None:
    if sys.platform != "win32":
        return None
    ps = shutil.which("powershell") or shutil.which("pwsh")
    if not ps:
        return None
    with tempfile.TemporaryDirectory() as d:
        out, src = os.path.join(d, "clip.wav"), os.path.join(d, "text.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write(text)
        script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "try { $s.SelectVoiceByHints('NotSet', 'NotSet', 0, [Globalization.CultureInfo]'en-GB') } catch {}; "
                  "$s.SetOutputToWaveFile($env:LIFEOS_TTS_OUT); $s.Speak([IO.File]::ReadAllText($env:LIFEOS_TTS_IN)); "
                  "$s.Dispose()")
        env = {**os.environ, "LIFEOS_TTS_OUT": out, "LIFEOS_TTS_IN": src}
        r = _run([ps, "-NoProfile", "-NonInteractive", "-Command", script], env=env)
        if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 1000:
            with open(out, "rb") as f:
                return f.read()
    return None


def _linux(text: str) -> bytes | None:
    if not sys.platform.startswith("linux"):
        return None
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "clip.wav")
        # v0.27: "--" so text starting with "-" (a headline, say) is spoken, never read as an option
        for exe, args in (("espeak-ng", ["-v", "en-gb", "-w", out, "--", text]), ("pico2wave", ["-l", "en-GB", "-w", out, "--", text]),
                          ("espeak", ["-v", "en-gb", "-w", out, "--", text])):
            if shutil.which(exe):
                r = _run([exe, *args])
                if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 1000:
                    with open(out, "rb") as f:
                        return f.read()
    return None


def _chunks(text: str, size: int = 180) -> list[str]:
    import re
    out, cur = [], ""
    for part in re.split(r"(?<=[.!?,;:])\s+", text):
        while len(part) > size:
            cut = part.rfind(" ", 0, size) if " " in part[:size] else size
            out.append(part[:cut])
            part = part[cut:].strip()
        if len(cur) + len(part) + 1 > size:
            if cur:
                out.append(cur)
            cur = part
        else:
            cur = f"{cur} {part}".strip()
    if cur:
        out.append(cur)
    return [c for c in out if c.strip()]


def _google(text: str, http=None) -> bytes | None:
    import httpx
    client = http or httpx
    audio = b""
    for c in _chunks(text):
        r = client.get("https://translate.google.com/translate_tts",
                       params={"ie": "UTF-8", "tl": "en-GB", "client": "tw-ob", "q": c},
                       headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        if r.status_code != 200 or not r.content:
            return None
        audio += r.content  # MP3 frames join end to end
    return audio or None


def make(text: str, engine: str = "", voice: str = "", http=None) -> tuple[bytes, str, str]:
    """(audio, mime type, engine used). engine: '' (this computer first) or 'google'. Raises ValueError if none works."""
    text = " ".join((text or "").split())[:MAX_CHARS]
    if not text:
        raise ValueError("Nothing to say.")
    order = ["google", "local"] if engine == "google" else ["local", "google"]
    for e in order:
        try:
            if e == "local":
                audio = _mac(text, voice) or _windows(text) or _linux(text)
                if audio:
                    return audio, "audio/wav", "computer"
            else:
                audio = _google(text, http)
                if audio:
                    return audio, "audio/mpeg", "google"
        except Exception as ex:  # noqa: BLE001 - try the next voice
            log.warning("voice %s failed: %s", e, ex)
    raise ValueError("This computer has no voice Life OS can use, and Google Translate's voice couldn't be reached.")


def keep(audio: bytes, mime: str) -> str:
    """Holds a clip for ten minutes; returns its token."""
    token = secrets.token_urlsafe(24)
    now = time.time()
    with _LOCK:
        for k in [k for k, v in _CLIPS.items() if now - v[0] > KEEP_SECONDS]:
            _CLIPS.pop(k, None)
        if len(_CLIPS) > 50:
            _CLIPS.pop(next(iter(_CLIPS)), None)
        _CLIPS[token] = (now, audio, mime)
    return token


def clip(token: str) -> tuple[bytes, str] | None:
    with _LOCK:
        v = _CLIPS.get(token)
    if not v or time.time() - v[0] > KEEP_SECONDS:
        return None
    return v[1], v[2]


def ext(mime: str) -> str:
    return "mp3" if mime == "audio/mpeg" else "wav"
