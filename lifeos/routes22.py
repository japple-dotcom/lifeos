"""Routes for v0.22: Life OS Radio (thin: the work is in radio.py)."""
from __future__ import annotations

import html
import logging
from types import SimpleNamespace

from fastapi import Body, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from . import localonly, radio

log = logging.getLogger("lifeos.routes22")
BODY = Body(...)


def _call(fn):
    try:
        return fn()
    except (radio.RadioError, ValueError, KeyError, TypeError) as e:
        raise HTTPException(400, str(e)) from e


def add_routes(app, svc, agent, d: SimpleNamespace) -> None:
    person_dep = d.current_person
    radio.use_agent(agent)

    def base_url(request: Request) -> str:
        if localonly.is_local(request):
            return str(request.base_url)
        pub = svc.settings.public_url or ""
        return pub if pub.startswith("https://") else str(request.base_url)

    @app.get("/api/radio")
    def api_radio(request: Request, person: str = Depends(person_dep)):
        return radio.overview(svc, person, base_url(request))

    @app.post("/api/radio/settings")
    def api_radio_settings(body: dict = BODY, person: str = Depends(person_dep)):
        return _call(lambda: radio.save_settings(svc, body))

    @app.post("/api/radio/shows")
    def api_radio_show(body: dict = BODY, person: str = Depends(person_dep)):
        return _call(lambda: radio.save_show(svc, body))

    @app.delete("/api/radio/shows/{sid}")
    def api_radio_show_delete(sid: str, person: str = Depends(person_dep)):
        return {"deleted": radio.delete_show(svc, sid)}

    @app.get("/api/radio/preview")
    def api_radio_preview(show: str = Query(...), person: str = Depends(person_dep)):
        return _call(lambda: {"text": radio.preview(svc, radio.find_show(svc, show), agent)})

    # ---------- Spotify ----------
    @app.post("/api/radio/spotify/connect")
    def api_radio_connect(request: Request, person: str = Depends(person_dep)):
        return _call(lambda: {"url": radio.connect_url(svc, person, radio.redirect_for(base_url(request)))})

    @app.post("/api/radio/spotify/disconnect")
    def api_radio_disconnect(person: str = Depends(person_dep)):
        radio.disconnect(svc, person)
        return {"ok": True}

    @app.get("/radio/spotify/callback", include_in_schema=False)
    def radio_callback(state: str = "", code: str = "", error: str = ""):
        problem = ""
        if error:
            problem = "Spotify sign-in was cancelled." if error == "access_denied" else f"Spotify said: {error}."
        else:
            try:
                radio.finish_connect(svc, state, code)
            except radio.RadioError as e:
                problem = str(e)
            except Exception as e:  # noqa: BLE001
                log.warning("spotify connect: %s", e)
                problem = "Spotify couldn't be reached. Try again in a minute."
        if not problem:
            return RedirectResponse("/app/#settings", status_code=303)
        return HTMLResponse(
            "<!doctype html><html lang='en-GB'><head><meta charset='utf-8'><meta name='viewport' "
            "content='width=device-width,initial-scale=1'><title>Spotify</title></head><body style='font:18px "
            f"system-ui;padding:24px'><h1>Spotify isn't connected</h1><p>{html.escape(problem)}</p>"
            "<p><a href='/app/#settings'>Back to Life OS</a></p></body></html>", status_code=400)

    @app.get("/api/radio/devices")
    def api_radio_devices(person: str = Depends(person_dep)):
        return _call(lambda: {"devices": radio.Spotify(svc, person).devices()})

    @app.get("/api/radio/playlists")
    def api_radio_playlists(person: str = Depends(person_dep)):
        return _call(lambda: {"playlists": radio.Spotify(svc, person).playlists()})

    # ---------- a show that's on ----------
    @app.post("/api/radio/start")
    def api_radio_start(body: dict = BODY, person: str = Depends(person_dep)):
        return _call(lambda: radio.start(svc, person, str(body.get("show") or "")))

    @app.post("/api/radio/stop")
    def api_radio_stop(body: dict = BODY, person: str = Depends(person_dep)):
        return {"stopped": radio.stop(svc, person, pause=body.get("pause", True) is not False)}

    @app.post("/api/radio/news-now")
    def api_radio_news_now(person: str = Depends(person_dep)):
        return _call(lambda: radio.break_now(svc, person))

    @app.post("/api/radio/break-done")
    def api_radio_break_done(body: dict = BODY, person: str = Depends(person_dep)):
        return {"now": radio.break_done(svc, person, str(body.get("id") or ""))}

    # ---------- the car (an automation app on the phone calls these when Bluetooth connects/disconnects) ----------
    @app.post("/api/radio/car-link")
    def api_radio_car_link(person: str = Depends(person_dep)):
        return {"token": radio.car_token(svc, make=True)}

    @app.post("/radio/car/{token}", include_in_schema=False)
    def radio_car(token: str, event: str = Query("connected")):
        if not radio.car_token_ok(svc, token):
            raise HTTPException(404, "Not found")
        return _call(lambda: radio.car_event(svc, event))

    # v0.25: the Life OS phone app (android/) does the same as the car links, signed in as the person who linked it
    @app.post("/api/radio/car")
    def api_radio_car(body: dict = BODY, person: str = Depends(person_dep)):
        return _call(lambda: radio.car_event(svc, str(body.get("event") or ""), helper=True))

    @app.get("/api/helper.apk", include_in_schema=False)
    def api_helper_apk(person: str = Depends(person_dep)):
        from . import apksign
        try:
            path = apksign.signed_app(svc)
        except apksign.HelperError as e:
            raise HTTPException(404, str(e)) from e
        except Exception as e:  # noqa: BLE001 - GitHub unreachable and the like
            log.warning("phone app: %s", e)
            raise HTTPException(503, "Couldn't get the phone app just now. Try again in a minute.") from e
        svc.store.log_event("helper_download", person)
        return FileResponse(path, media_type="application/vnd.android.package-archive", filename="LifeOS.apk")

    @app.get("/api/radio/now")
    def api_radio_now(listen: bool = False, person: str = Depends(person_dep)):
        return {"now": radio.now_view(svc, person, listening=listen)}
