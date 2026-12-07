"""Moving Life OS to another computer (v0.24): from the Mac to an always-on server, with the same address.

On the computer Life OS is leaving (Settings > Move Life OS to a server):
  start()   a move code for the next hour (long, random, shown once). Before anything leaves, a full copy of the
            data, keys and sign-ins is kept in <home>/before-move-<time>/, so nothing can be lost.
  bundle()  the whole of Life OS (the same contents as an encrypted backup: database, .env, settings, sign-ins,
            attachments), encrypted with the move code. Only with the right code, at most three times, within the
            hour; wrong codes are counted and lock the move after ten.
  done()    the new computer says it has everything: this one goes off duty ("moved"). It keeps its data but runs
            no background jobs (no double reminders, emails or Google Tasks changes) and answers every /api call
            with "Life OS has moved", which the Cloudflare front door treats like "computer off".
  undo()    Settings on this computer itself (localhost only): use this computer again, exactly as it was.

On the new computer, scripts/movein.py waits with nothing in it, fetches the bundle through the Cloudflare address
(the front door sends /_mac/move/* to the old computer), puts it in place with offsite.stage_restore/apply_pending,
tells the old one it's done, and starts Life OS. Phones keep the same address, sign-ins and notifications.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import shutil
import time
from datetime import datetime
from pathlib import Path

from . import offsite, paths

log = logging.getLogger("lifeos.move")

STATE = "move"          # the current move code: {hash, expires, downloads, wrong}
MOVED = "moved"         # set when Life OS has moved away: {to, at, version}
CODE_MINUTES = 60
MAX_DOWNLOADS = 3
MAX_WRONG = 10
HEADER = "x-lifeos-move"
MOVED_HEADER = "X-LifeOS-Moved"
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I to misread


class MoveError(Exception):
    pass


def _hash(code: str) -> str:
    return hashlib.sha256(normalise(code).encode()).hexdigest()


def normalise(code: str) -> str:
    return "".join(ch for ch in (code or "").upper() if ch in ALPHABET)


def new_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(24))  # 24 x 5 bits = 120 bits
    return "-".join(raw[i:i + 4] for i in range(0, 24, 4))


def _load(svc) -> dict:
    try:
        return json.loads(svc.store.get_state(STATE) or "{}")
    except ValueError:
        return {}


def _save(svc, st: dict) -> None:
    svc.store.set_state(STATE, json.dumps(st))


def moved(svc) -> dict:
    try:
        return json.loads(svc.store.get_state(MOVED) or "{}")
    except ValueError:
        return {}


# ---------- on the computer Life OS is leaving ----------
def keep_copy(svc) -> str:
    """A plain copy of everything that matters, next to the live data, before any move. Never deleted by Life OS."""
    home = paths.home()
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    dest, n = home / f"before-move-{stamp}", 1
    while dest.exists():
        n += 1
        dest = home / f"before-move-{stamp}-{n}"
    dest.mkdir(parents=True)
    (dest / "data").mkdir()
    svc.store.backup_to(str(dest / "data" / "lifeos.db"))
    for rel in (".env", "config/settings.yaml"):
        if (home / rel).is_file():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(home / rel, dest / rel)
    for rel in ("secrets", "data/files"):
        if (home / rel).is_dir():
            shutil.copytree(home / rel, dest / rel)
    return str(dest)


def start(svc, person: str) -> dict:
    if moved(svc):
        raise MoveError("Life OS has already moved from this computer.")
    if not (svc.settings.public_url or "").startswith("https://"):
        raise MoveError("First set the address phones use (it starts with https://) in Settings > Keys and addresses.")
    kept = keep_copy(svc)
    code = new_code()
    _save(svc, {"hash": _hash(code), "expires": time.time() + CODE_MINUTES * 60, "downloads": 0, "wrong": 0,
                "by": person, "kept": kept})
    svc.store.log_event("move", f"move code made by {person}; copy kept in {kept}")
    return {"code": code, "minutes": CODE_MINUTES, "kept": kept, "source": svc.settings.public_url}


def _check(svc, code: str) -> dict:
    st = _load(svc)
    if not st.get("hash") or time.time() > st.get("expires", 0):
        raise MoveError("No move is waiting, or the move code has run out. Make a new one in Settings.")
    if st.get("wrong", 0) >= MAX_WRONG:
        raise MoveError("Too many wrong move codes. Make a new one in Settings.")
    if not hmac.compare_digest(st["hash"], _hash(code)):
        st["wrong"] = st.get("wrong", 0) + 1
        _save(svc, st)
        raise MoveError("That move code isn't right.")
    return st


def bundle(svc, code: str) -> bytes:
    st = _check(svc, code)
    if st.get("downloads", 0) >= MAX_DOWNLOADS:
        raise MoveError("This move code has been used. Make a new one in Settings.")
    st["downloads"] = st.get("downloads", 0) + 1
    _save(svc, st)
    data = offsite.encrypt(offsite._bundle(svc), normalise(code))
    svc.store.log_event("move", f"Life OS copied for the move ({len(data) // 1024} KB)")
    return data


def done(svc, code: str, to: str = "", version: str = "") -> dict:
    st = _check(svc, code)
    if not st.get("downloads"):
        raise MoveError("The new computer hasn't collected Life OS yet.")
    svc.store.set_state(MOVED, json.dumps({"to": to or svc.settings.public_url, "at": time.time(), "version": version,
                                           "kept": st.get("kept", "")}))
    svc.store.set_state(STATE, "")
    svc.store.log_event("move", f"Life OS now runs on the new computer ({version or 'unknown version'}); "
                                "this one is off duty")
    return {"ok": True}


def undo(svc, person: str) -> dict:
    """Use this computer again, as it was when Life OS moved (changes made on the server since are not here)."""
    was = moved(svc)
    svc.store.set_state(MOVED, "")
    svc.store.set_state(STATE, "")
    svc.store.log_event("move", f"{person} switched Life OS back on on this computer")
    return {"ok": True, "was": was}


# ---------- on the new computer (used by scripts/movein.py) ----------
def receive(blob: bytes, code: str, home: Path) -> dict:
    """Puts a moved Life OS in place in an empty home folder. Returns what came across."""
    import os
    if (home / ".env").exists() or (home / "data" / "lifeos.db").exists():
        raise MoveError("This computer already has a Life OS in it; nothing was changed.")
    if paths.home().resolve() != home.resolve():  # stage_restore works in Life OS's own home folder
        os.environ["LIFEOS_HOME"] = str(home)
    phrase = normalise(code)
    try:
        staged = offsite.stage_restore(blob, phrase)  # checks: decrypts, opens the database, counts rows
    except offsite.BackupError as e:
        raise MoveError(str(e)) from e
    offsite.apply_pending(home)
    for d in ("secrets", "data"):  # private to Life OS's own user, as a fresh set-up makes them
        if (home / d).is_dir():
            (home / d).chmod(0o700)
    if (home / ".env").exists():
        (home / ".env").chmod(0o600)
    _forget_old_backup_folder(home)
    return {"ok": True, "detail": staged.get("detail", ""), "counts": staged.get("counts", {})}


def _forget_old_backup_folder(home: Path) -> None:
    """The old computer's backup folder (a USB stick, a Mac folder) isn't on this one, and its passphrase never
    travels: the server's backups are set up afresh in Settings > Backups. Until then nothing fails every night."""
    import sqlite3
    db = home / "data" / "lifeos.db"
    if not db.exists():
        return
    con = sqlite3.connect(db)
    try:
        con.execute("UPDATE sync_state SET value='' WHERE key='offsite_folder'")
        con.commit()
    except sqlite3.Error:
        pass
    finally:
        con.close()
