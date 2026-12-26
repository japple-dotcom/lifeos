"""v0.24 routes: moving Life OS to another computer (lifeos/move.py), added from create_app.

/api/move/start       grown-up: a move code (a copy of everything is kept on this computer first)
/api/move/bundle      the new computer, with the code (header X-LifeOS-Move): everything, encrypted with the code
/api/move/done        the new computer, with the code: it has everything; this computer goes off duty
/api/move/status      grown-up: is a move waiting, has Life OS moved
/api/move/undo        this computer only (localonly.is_local): use this computer again
/moved                this computer only, after a move: what happened, and the button to use it again
/api/search           grown-up: the household's own things matching some words, and where each one lives (search.py)
"""
from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from starlette.concurrency import run_in_threadpool

from . import move, search
from .localonly import is_local


def _restart():
    from . import desktop
    ctl = desktop.controller
    if ctl:
        ctl.request_restart()
        return True
    return False


def add_routes(app: FastAPI, svc, agent, deps) -> None:
    current_person = deps.current_person

    @app.get("/api/search")
    def api_search(q: str = "", person: str = Depends(current_person)):
        return search.find(svc, q)

    signed_in_adult = getattr(deps, "signed_in_adult", None) or current_person

    @app.post("/api/move/start")
    def api_move_start(person: str = Depends(signed_in_adult)):
        try:
            r = move.start(svc, person)
        except move.MoveError as e:
            raise HTTPException(400, str(e)) from e
        try:  # v0.27: a move code unlocks a full copy of Life OS, so every grown-up hears that one was made
            svc.notifier.push(f"{person.title()} made a code to move Life OS to another computer. If that wasn't "
                              "you, someone else knows the household key. The code stops working after an hour.",
                              title="Life OS move code made", priority=5)
        except Exception as e:  # noqa: BLE001 - telling people must never stop the move
            import logging
            logging.getLogger("lifeos.move").warning("couldn't tell everyone about the move code: %s", e)
        return r

    @app.get("/api/move/status")
    def api_move_status(person: str = Depends(current_person)):
        st = move._load(svc)
        import time
        return {"waiting": bool(st.get("hash")) and time.time() < st.get("expires", 0),
                "collected": st.get("downloads", 0), "moved": move.moved(svc)}

    @app.get("/api/move/bundle")
    def api_move_bundle(request: Request):
        try:
            data = move.bundle(svc, request.headers.get(move.HEADER, ""))
        except move.MoveError as e:
            raise HTTPException(403, str(e)) from e
        return Response(data, media_type="application/octet-stream",
                        headers={"Cache-Control": "no-store", "Content-Disposition": "attachment"})

    @app.post("/api/move/done")
    async def api_move_done(request: Request):
        try:
            body = await request.json()
        except ValueError:
            body = {}
        try:  # v0.27: in a worker thread (it writes to the database), not on the server's own thread
            r = await run_in_threadpool(move.done, svc, request.headers.get(move.HEADER, ""),
                                        str(body.get("to", ""))[:200], str(body.get("version", ""))[:40])
        except move.MoveError as e:
            raise HTTPException(403, str(e)) from e
        r["restart"] = _restart()  # off duty: no background jobs after the restart
        return r

    @app.post("/api/move/undo")
    def api_move_undo(request: Request):
        if not is_local(request):
            raise HTTPException(403, "Do this on the computer itself (it isn't reachable from phones after a move).")
        r = move.undo(svc, "this computer")
        r["restart"] = _restart()
        return r

    @app.get("/moved")
    def moved_page(request: Request):
        info = move.moved(svc)
        if not info or not is_local(request):
            raise HTTPException(404)
        return HTMLResponse(MOVED_PAGE.replace("{{to}}", _esc(info.get("to", ""))).replace(
            "{{kept}}", _esc(info.get("kept", ""))))


def _esc(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


MOVED_PAGE = """<!doctype html>
<html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Life OS has moved</title>
<style>
body{font:1.1rem/1.5 system-ui,sans-serif;max-width:36rem;margin:2rem auto;padding:0 1rem;color:#1b1f23;background:#fff}
@media (prefers-color-scheme:dark){body{color:#e8eaed;background:#16181b}a{color:#7fd8c8}}
button{font:inherit;min-height:48px;padding:.6rem 1.2rem;border-radius:10px;border:2px solid currentColor;
background:transparent;color:inherit;cursor:pointer}
code{overflow-wrap:anywhere}
</style></head>
<body><main>
<h1>Life OS has moved</h1>
<p>Life OS now runs on the server, at <a href="{{to}}/app/">{{to}}</a>. Phones use that address as before.</p>
<p>This computer is off duty: it keeps its copy of Life OS but runs nothing, so nothing happens twice.
A full copy from just before the move is in <code>{{kept}}</code>.</p>
<h2>Go back to this computer</h2>
<p>Only if the server has gone wrong: this switches Life OS back on here, as it was at the move.
Anything changed on the server since then stays on the server.</p>
<p><strong>Switch the server off first</strong> (stop it in Oracle Cloud), so Life OS never runs in two places at once.</p>
<p><button type="button" id="undo">Use this computer again</button></p>
<p id="status" role="status" aria-live="polite"></p>
</main>
<script>
document.getElementById("undo").addEventListener("click", async (e) => {
  const st = document.getElementById("status");
  e.currentTarget.disabled = true;
  st.textContent = "Switching Life OS back on here…";
  try {
    const r = await fetch("/api/move/undo", { method: "POST" });
    if (!r.ok) throw new Error((await r.json()).detail || "That didn't work.");
    st.textContent = "Done. Life OS is starting again on this computer; open it in a few seconds.";
    setTimeout(() => { location.href = "/app/"; }, 8000);
  } catch (err) { st.textContent = err.message; e.currentTarget.disabled = false; }
});
</script></body></html>"""
