"""v0.22: Life OS Radio. Shows (set times, or before work hours), news feeds on chosen topics, Spotify sign-in with
PKCE, and a show running: songs counted, a break between two songs (on the speaker, or played by the phone app while
it's open), then the next song from the start."""
from __future__ import annotations

import json
import struct
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_v016_features import client_for, household_svc  # noqa: E402

from lifeos import radio, workhours  # noqa: E402

TZ = ZoneInfo("Europe/London")
RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>BBC</title>
<item><title>Budget: what it means for you</title><link>https://bbc.co.uk/1</link></item>
<item><title>Milton Keynes station to get new platform</title><link>https://bbc.co.uk/2</link></item>
<item><title>NHS waiting lists fall</title><link>https://bbc.co.uk/3</link></item>
<item><title>Storm warning for the weekend</title><link>https://bbc.co.uk/4</link></item>
</channel></rss>"""
ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Tech</title>
<entry><title>New phone launched</title><link href="https://example.com/a"/></entry></feed>"""


@pytest.fixture(autouse=True)
def _clean():
    radio._SESSIONS.clear()
    radio._FEEDS.clear()
    radio._CAR["pending"] = None
    radio.RETRY_WAIT = 0
    yield
    radio._SESSIONS.clear()
    radio._FEEDS.clear()
    radio.HTTP = None


def ready(svc):
    household_svc(svc)
    svc.settings.behaviour.setdefault("notifications", {})["quiet_hours"] = ""
    radio.save_settings(svc, {"client_id": "a" * 32, "topics": "Milton Keynes, NHS",
                              "feeds": [{"name": "BBC", "url": "https://feeds.example.com/rss"}]})
    radio._FEEDS["https://feeds.example.com/rss"] = (radio.clock(), radio.parse_feed(RSS))
    return svc


def wav(seconds: float) -> bytes:
    rate, data = 8000, b"\0" * int(8000 * seconds)
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate, 1, 8)
    return (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<I", 16) + fmt + b"data" +
            struct.pack("<I", len(data)) + data)


class FakeSpotify:
    def __init__(self, devices=None):
        self.calls, self.track, self.playing = [], "song1", True
        self._devices = devices if devices is not None else [
            {"id": "ph", "name": "Joe's Pixel", "type": "Smartphone", "active": True},
            {"id": "sp", "name": "Kitchen speaker", "type": "Speaker", "active": False}]

    def devices(self):
        return self._devices

    def state(self):
        return {"is_playing": self.playing, "device": {"id": "ph", "name": "Joe's Pixel"},
                "item": {"id": self.track, "name": f"Track {self.track}", "artists": [{"name": "Fleetwood Mac"}]}}

    def play(self, device_id, context_uri=""):
        self.calls.append(("play", device_id, context_uri))

    def pause(self, device_id):
        self.calls.append(("pause", device_id))

    def seek_start(self, device_id):
        self.calls.append(("seek", device_id))

    def shuffle(self, device_id, on):
        self.calls.append(("shuffle", device_id, on))

    def playlists(self):
        return [{"name": "Driving", "uri": "spotify:playlist:37i9dQZF1DX0XUsuxWHRQd"}]


# ---------- settings and shows ----------
def test_playlist_links_and_uris():
    assert radio.playlist_uri("https://open.spotify.com/playlist/37i9dQZF1DX0XUsuxWHRQd?si=abc") == \
        "spotify:playlist:37i9dQZF1DX0XUsuxWHRQd"
    assert radio.playlist_uri("https://open.spotify.com/intl-de/album/4aawyAB9vmqN3uQ7FjRGTy") == \
        "spotify:album:4aawyAB9vmqN3uQ7FjRGTy"
    assert radio.playlist_uri("spotify:artist:0OdUWJ0sBjDrqHygGUXeCF") == "spotify:artist:0OdUWJ0sBjDrqHygGUXeCF"
    assert radio.playlist_uri("") == ""
    for bad in ("https://evil.example/playlist/37i9dQZF1DX0XUsuxWHRQd", "javascript:alert(1)", "spotify:track:x"):
        with pytest.raises(radio.RadioError):
            radio.playlist_uri(bad)


def test_default_shows_and_saving_one(svc):
    household_svc(svc)
    ids = [s["id"] for s in radio.shows(svc)]
    assert ids == ["commute", "home", "breakfast", "weekend"]
    assert radio.shows(svc)[0]["mode"] == "work" and radio.shows(svc)[0]["person"] == "me"
    s = radio.save_show(svc, {"name": "School run", "mode": "time", "at": "08:15", "days": ["mon", "fri", "xxx"],
                              "length": 20, "person": "wife", "device": "phone", "every": 2,
                              "parts": ["time", "kit", "nope"], "playlist": "https://open.spotify.com/playlist/37i9dQZF1DX0XUsuxWHRQd"})
    assert s["id"] == "school-run" and s["days"] == ["mon", "fri"] and s["parts"] == ["time", "kit"]
    assert s["playlist"] == "spotify:playlist:37i9dQZF1DX0XUsuxWHRQd"
    again = radio.save_show(svc, {**s, "name": "School run", "length": 25})
    assert again["id"] == "school-run" and len(radio.shows(svc)) == 5 and radio.find_show(svc, "school-run")["length"] == 25
    for bad in ({"name": ""}, {"name": "X", "days": []}, {"name": "X", "days": ["mon"], "person": "stranger"},
                {"name": "X", "days": ["mon"], "parts": []}, {"name": "X", "days": ["mon"], "every": 50, "parts": ["time"]},
                {"name": "X", "days": ["mon"], "at": "7pm", "parts": ["time"]}):
        with pytest.raises(radio.RadioError):
            radio.save_show(svc, bad)
    assert radio.delete_show(svc, "school-run") and len(radio.shows(svc)) == 4


def test_settings_are_checked(svc):
    household_svc(svc)
    c = radio.save_settings(svc, {"topics": "NHS, nhs, Milton  Keynes", "news_count": 9, "presenter": True})
    assert c["topics"] == ["NHS", "Milton Keynes"] and c["news_count"] == 5 and c["presenter"]
    for bad in ({"client_id": "not an id!"}, {"feeds": [{"name": "x", "url": "http://insecure.example/rss"}]},
                {"feeds": [{"name": "x", "url": "file:///etc/passwd"}]}):
        with pytest.raises(radio.RadioError):
            radio.save_settings(svc, bad)
    assert "shows" not in radio.cfg(svc)


# ---------- news ----------
def test_feeds_are_read_and_bombs_refused():
    assert [h["title"] for h in radio.parse_feed(RSS)][:2] == ["Budget: what it means for you",
                                                               "Milton Keynes station to get new platform"]
    assert radio.parse_feed(ATOM) == [{"title": "New phone launched", "link": "https://example.com/a"}]
    bomb = b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">]><rss><channel><item><title>&lol;</title></item></channel></rss>'
    with pytest.raises(radio.RadioError):
        radio.parse_feed(bomb)
    with pytest.raises(radio.RadioError):
        radio.parse_feed(b"not xml at all <")


def test_headlines_on_your_topics_come_first(svc):
    ready(svc)
    titles = [h["title"] for h in radio.headlines(svc)]
    assert titles[:2] == ["Milton Keynes station to get new platform", "NHS waiting lists fall"]
    assert "Budget: what it means for you" in titles
    said = {"news:" + titles[0]}
    assert [h["title"] for h in radio.news_for_break(svc, said)][0] == "NHS waiting lists fall"


def test_feed_fetch_refuses_private_addresses():
    with pytest.raises(radio.RadioError):
        radio._fetch("https://127.0.0.1/rss")
    assert radio.feed_items("https://127.0.0.1/rss") == []  # a broken feed just has nothing to say


# ---------- when shows start ----------
def test_commute_starts_before_work_but_not_on_bank_holidays(svc):
    household_svc(svc)
    workhours.save(svc, "me", {"thu": [["09:00", "17:30"]], "fri": [["08:30", "17:00"]]})
    commute = radio.find_show(svc, "commute")
    t = radio.start_time(svc, commute, date(2026, 12, 3))  # a Thursday
    assert t == datetime(2026, 12, 3, 8, 15, tzinfo=TZ)
    assert radio.start_time(svc, commute, date(2026, 12, 2)) is None  # no work hours on Wednesday
    assert radio.start_time(svc, commute, date(2026, 12, 25)) is None  # Christmas Day is a Friday bank holiday
    weekend = radio.find_show(svc, "weekend")
    assert radio.start_time(svc, weekend, date(2026, 12, 5)) == datetime(2026, 12, 5, 9, 0, tzinfo=TZ)
    assert radio.start_time(svc, weekend, date(2026, 12, 3)) is None
    assert radio.next_start(svc, weekend, datetime(2026, 12, 3, 12, 0, tzinfo=TZ)) == "Saturday at 09:00"


# ---------- Spotify sign-in ----------
class Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body or {}
        self.content = json.dumps(self._body).encode() if body is not None else b""

    def json(self):
        return self._body


class FakeHTTP:
    def __init__(self):
        self.posts, self.requests = [], []

    def post(self, url, data=None, timeout=None):
        self.posts.append((url, data))
        return Resp(200, {"access_token": f"acc{len(self.posts)}", "refresh_token": "ref", "expires_in": 3600})

    def request(self, method, url, params=None, json=None, timeout=None, headers=None):
        self.requests.append((method, url, params, json, headers))
        if url.endswith("/me/player/devices"):
            return Resp(200, {"devices": [{"id": "d1", "name": "Pixel", "type": "Smartphone", "is_active": True}]})
        if url.endswith("/me/player/pause"):
            return Resp(403, {"error": {"status": 403, "message": "Player command failed: Premium required",
                                        "reason": "PREMIUM_REQUIRED"}})
        return Resp(204)


def test_spotify_sign_in_uses_pkce_and_keeps_tokens(svc):
    ready(svc)
    radio.HTTP = http = FakeHTTP()
    redirect = radio.redirect_for("http://localhost:8800/")
    assert redirect == "http://127.0.0.1:8800/radio/spotify/callback"
    url = radio.connect_url(svc, "me", redirect)
    q = parse_qs(urlparse(url).query)
    assert q["code_challenge_method"] == ["S256"] and q["redirect_uri"] == [redirect] and "client_secret" not in q
    who = radio.finish_connect(svc, q["state"][0], "the-code")
    assert who == "me" and radio.connected(svc, "me") and not radio.connected(svc, "wife")
    sent = http.posts[0][1]
    assert sent["code_verifier"] and sent["grant_type"] == "authorization_code"
    with pytest.raises(radio.RadioError):  # a state can only be used once
        radio.finish_connect(svc, q["state"][0], "the-code")
    with pytest.raises(radio.RadioError):
        radio.connect_url(svc, "me", "http://lifeos.example/radio/spotify/callback")  # Spotify needs https
    sp = radio.Spotify(svc, "me")
    assert sp.devices() == [{"id": "d1", "name": "Pixel", "type": "Smartphone", "active": True}]
    assert http.requests[0][4]["Authorization"] == "Bearer acc1"
    with pytest.raises(radio.SpotifyError, match="Premium"):
        sp.pause("d1")
    radio.disconnect(svc, "me")
    assert not radio.connected(svc, "me")


# ---------- a show running ----------
def patch_audio(monkeypatch, said, spoken=None):
    def make_clip(svc, text):
        said.append(text)
        return {"token": f"tok{len(said)}xxxxxxxx", "mime": "audio/wav", "ext": "wav", "seconds": 4.0}
    monkeypatch.setattr(radio, "make_clip", make_clip)
    monkeypatch.setattr(radio, "cast_clip", lambda svc, clip: (spoken if spoken is not None else []).append(clip))


def connect(svc, person="me"):
    radio._keep_token(svc, person, {"access_token": "x", "refresh_token": "r", "expires_in": 3600})


def test_speaker_show_breaks_between_songs_then_the_next_song_starts_again(svc, monkeypatch):
    ready(svc)
    connect(svc)
    said, spoken = [], []
    patch_audio(monkeypatch, said, spoken)
    t = [1000.0]
    monkeypatch.setattr(radio, "clock", lambda: t[0])
    sp = FakeSpotify()
    show = radio.save_show(svc, {"name": "Kitchen", "days": ["mon"], "device": "speaker", "device_name": "Kitchen",
                                 "every": 2, "parts": ["time", "news"], "intro": True, "shuffle": True,
                                 "playlist": "spotify:playlist:37i9dQZF1DX0XUsuxWHRQd"})
    view = radio.start(svc, "me", show["id"], sp=sp)
    assert view["state"] == "break" and view["device"] == "Kitchen speaker" and view["break"] is None  # speaker, not phone
    assert "Good" in said[0] and "Milton Keynes station" in said[0] and len(spoken) == 1
    assert ("shuffle", "sp", True) in sp.calls and not any(c[0] == "pause" for c in sp.calls)  # nothing was playing yet
    s = radio._SESSIONS["me"]
    t[0] += 10
    radio.tick(svc, s, sp)
    assert ("play", "sp", "spotify:playlist:37i9dQZF1DX0XUsuxWHRQd") in sp.calls and s["state"] == "playing"
    radio.tick(svc, s, sp)  # first song seen
    sp.track = "song2"
    radio.tick(svc, s, sp)
    assert s["songs"] == 1 and s["state"] == "playing"
    sp.track = "song3"
    radio.tick(svc, s, sp)
    assert s["state"] == "break" and ("pause", "ph") in sp.calls and len(spoken) == 2
    assert "Coming up: Track song3 by Fleetwood Mac." in said[-1] and "Milton Keynes station" not in said[-1]
    sp.calls.clear()
    t[0] += 6
    radio.tick(svc, s, sp)
    assert sp.calls == [("play", "ph", ""), ("seek", "ph")] and s["state"] == "playing" and s["breaks"] == 2
    assert radio.stop(svc, "me", sp=sp) and sp.calls[-1] == ("pause", "ph") and radio.now_view(svc, "me")["state"] == "ended"


def test_phone_show_plays_breaks_only_while_the_app_is_open(svc, monkeypatch):
    ready(svc)
    connect(svc)
    said = []
    patch_audio(monkeypatch, said)
    t = [1000.0]
    monkeypatch.setattr(radio, "clock", lambda: t[0])
    sp = FakeSpotify()
    show = radio.save_show(svc, {"name": "Drive", "days": ["mon"], "device": "phone", "every": 1,
                                 "parts": ["time"], "intro": False})
    view = radio.start(svc, "me", show["id"], sp=sp)
    assert view["state"] == "playing" and view["device"] == "Joe's Pixel" and sp.calls[-1] == ("play", "ph", "")
    s = radio._SESSIONS["me"]
    radio.tick(svc, s, sp)
    t[0] += 60  # nobody has the Radio open any more
    sp.track = "song2"
    radio.tick(svc, s, sp)
    assert s["state"] == "playing" and s["missed"] == 1 and not any(c[0] == "pause" for c in sp.calls)
    radio.now_view(svc, "me", listening=True)  # the phone is listening again
    sp.track = "song3"
    radio.tick(svc, s, sp)
    view = radio.now_view(svc, "me")
    assert view["state"] == "break" and view["break"]["url"].startswith("/voice/clip/tok") and ("pause", "ph") in sp.calls
    assert radio.break_done(svc, "me", "wrong")["state"] == "break"
    view = radio.break_done(svc, "me", view["break"]["id"], sp=sp)
    assert view["state"] == "playing" and sp.calls[-2:] == [("play", "ph", ""), ("seek", "ph")]
    # News now: a break straight away, and the same song carries on afterwards (no jump back to its start)
    radio.break_now(svc, "me", sp=sp)
    b = radio.now_view(svc, "me", listening=True)["break"]
    sp.calls.clear()
    radio.break_done(svc, "me", b["id"], sp=sp)
    assert sp.calls == [("play", "ph", "")]


def test_paused_by_hand_is_left_alone_and_a_finished_show_lets_the_music_play(svc, monkeypatch):
    ready(svc)
    connect(svc)
    patch_audio(monkeypatch, [])
    t = [1000.0]
    monkeypatch.setattr(radio, "clock", lambda: t[0])
    sp = FakeSpotify()
    show = radio.save_show(svc, {"name": "Short", "days": ["mon"], "device": "phone", "every": 1, "length": 10,
                                 "parts": ["time"], "intro": False})
    radio.start(svc, "me", show["id"], sp=sp)
    s = radio._SESSIONS["me"]
    radio.tick(svc, s, sp)
    sp.playing, sp.track = False, "song2"
    radio.tick(svc, s, sp)
    assert s["songs"] == 0 and s["state"] == "playing"
    sp.playing, sp.track, t[0] = True, "song3", t[0] + 11 * 60
    radio.tick(svc, s, sp)
    assert s["state"] == "ended" and "carries on" in s["note"] and not any(c[0] == "pause" for c in sp.calls)


def test_no_device_gives_plain_help(svc):
    ready(svc)
    connect(svc)
    with pytest.raises(radio.RadioError, match="Open the Spotify app"):
        radio.start(svc, "me", "commute", sp=FakeSpotify(devices=[]))


def test_shows_start_by_themselves_once_and_not_in_quiet_hours(svc, monkeypatch):
    ready(svc)
    started = []
    monkeypatch.setattr(radio, "start", lambda svc, person, sid, sp=None, auto=False: started.append((person, sid, auto)))
    radio.save_show(svc, {"id": "breakfast", "name": "Breakfast", "auto": True, "days": ["thu"], "at": "07:00",
                          "device": "speaker", "parts": ["time"]})
    at = datetime(2026, 12, 3, 7, 1, tzinfo=TZ)
    assert radio.auto_tick(svc, at) == []  # Spotify not connected yet
    svc.store.set_state("radio_auto:breakfast:2026-12-03", "")
    connect(svc)
    assert radio.auto_tick(svc, at) == []  # Home Assistant says nobody's in: no music to an empty kitchen
    svc.store.set_state("radio_auto:breakfast:2026-12-03", "")
    svc.ha = None  # nobody's whereabouts known
    assert radio.auto_tick(svc, at) == ["breakfast"] and started == [("me", "breakfast", True)]
    assert radio.auto_tick(svc, at) == []  # only once a day
    svc.settings.behaviour["notifications"]["quiet_hours"] = "06:00-08:00"
    svc.store.set_state("radio_auto:breakfast:2026-12-03", "")
    assert radio.auto_tick(svc, at) == []
    svc.settings.behaviour["notifications"]["quiet_hours"] = ""
    svc.store.set_state("radio_auto:breakfast:2026-12-03", "")
    assert radio.auto_tick(svc, datetime(2026, 12, 3, 7, 30, tzinfo=TZ)) == []  # missed its 15 minutes


def test_the_first_break_says_your_day(svc, monkeypatch):
    from lifeos import household
    ready(svc)
    today = household.today_local(svc.settings)
    svc.store.set_meal(today.isoformat(), "Fish pie", [], "")
    show = radio.save_show(svc, {"name": "Tea time", "days": ["mon"], "parts": ["time", "dinner", "news"]})
    text = radio.preview(svc, show)
    assert "Dinner tonight: Fish pie." in text and "on Life OS Radio" in text and "In the news." in text


def test_clip_length_from_the_wav_header():
    assert abs(radio.clip_seconds(wav(2.5), "audio/wav") - 2.5) < 0.01
    assert radio.clip_seconds(b"\0" * 4000, "audio/mpeg") == 1.0


# ---------- the app ----------
def test_radio_routes(svc):
    ready(svc)
    c = client_for(svc)
    r = c.get("/api/radio").json()
    assert [s["id"] for s in r["shows"]] == ["commute", "home", "breakfast", "weekend"] and r["connected"] == {"me": False, "wife": False}
    assert r["redirect"].endswith("/radio/spotify/callback") and r["settings"]["topics"] == ["Milton Keynes", "NHS"]
    assert c.post("/api/radio/shows", json={"name": ""}).status_code == 400
    s = c.post("/api/radio/shows", json={"name": "Bath time", "days": ["sun"], "parts": ["time"]}).json()
    assert s["id"] == "bath-time"
    assert c.get("/api/radio/preview", params={"show": "bath-time"}).json()["text"].startswith("Good")
    assert c.post("/api/radio/start", json={"show": "bath-time"}).status_code == 400  # Spotify not connected
    assert c.get("/api/radio/now").json() == {"now": None}
    bad = c.get("/radio/spotify/callback", params={"state": "made-up-state-123", "code": "x"})
    assert bad.status_code == 400 and "Spotify isn't connected" in bad.text
    assert c.get("/radio/spotify/callback", params={"error": "access_denied"}).status_code == 400
    assert c.delete("/api/radio/shows/bath-time").json() == {"deleted": True}
    c.cookies.clear()
    assert c.get("/api/radio").status_code == 401


def test_radio_ships_with_the_app():
    from lifeos import __version__
    root = Path(__file__).resolve().parent.parent
    assert __version__ >= "0.22.0"
    index = (root / "web" / "index.html").read_text()
    for needed in ('src="radio.js"', 'id="today-radio"', 'id="radio-dialog"', 'id="radio-show-dialog"', 'id="radio-settings"'):
        assert needed in index
    sw = (root / "web" / "sw.js").read_text()
    import re
    assert int(re.search(r'"lifeos-shell-v(\d+)"', sw).group(1)) >= 34 and '"radio.js"' in sw
    assert '"radio.js", window.LifeOSRadio' in (root / "web" / "app.js").read_text()


def test_a_programme_can_pick_a_playlist_at_random(svc, monkeypatch):
    ready(svc)
    connect(svc)
    patch_audio(monkeypatch, [])
    pool = ["spotify:playlist:37i9dQZF1DX0XUsuxWHRQd", "https://open.spotify.com/playlist/1LTcdfraDf3OyWjqerfPa1?si=x"]
    show = radio.save_show(svc, {"name": "Mix", "days": ["mon"], "device": "phone", "parts": ["time"], "intro": False,
                                 "playlists": pool + [pool[0]]})
    assert show["playlists"] == ["spotify:playlist:37i9dQZF1DX0XUsuxWHRQd", "spotify:playlist:1LTcdfraDf3OyWjqerfPa1"]
    seen = set()
    for _ in range(40):
        radio._SESSIONS.clear()
        sp = FakeSpotify()
        radio.start(svc, "me", show["id"], sp=sp)
        seen.add(next(c[2] for c in sp.calls if c[0] == "play"))
    assert seen == set(show["playlists"])
    with pytest.raises(radio.RadioError):
        radio.save_show(svc, {"name": "Bad", "days": ["mon"], "parts": ["time"], "playlists": ["https://evil.example/x"]})


def test_commute_minutes_by_day_and_the_commute_home(svc):
    household_svc(svc)
    workhours.save(svc, "me", {"mon": [["08:00", "16:30"]], "tue": [["10:30", "20:00"]], "thu": [["13:30", "20:00"]]})
    commute = radio.save_show(svc, {**radio.find_show(svc, "commute"), "before": 30,
                                    "before_days": {"tue": 45, "wed": "45", "xxx": 5, "fri": ""}})
    assert commute["before_days"] == {"tue": 45, "wed": 45} and commute["fit"]
    mon, tue, thu = date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 10)
    assert radio.start_time(svc, commute, mon) == datetime(2026, 12, 7, 7, 30, tzinfo=TZ)
    assert radio.start_time(svc, commute, tue) == datetime(2026, 12, 8, 9, 45, tzinfo=TZ)
    assert radio.start_time(svc, commute, thu) == datetime(2026, 12, 10, 13, 0, tzinfo=TZ)
    assert radio.length_for(commute, tue) == 45 and radio.length_for(commute, mon) == 30
    home = radio.save_show(svc, {**radio.find_show(svc, "home"), "before": 30, "before_days": {"tue": 45}})
    assert radio.start_time(svc, home, mon) == datetime(2026, 12, 7, 16, 30, tzinfo=TZ)
    assert radio.start_time(svc, home, tue) == datetime(2026, 12, 8, 20, 0, tzinfo=TZ)
    assert radio.start_time(svc, home, date(2026, 12, 9)) is None  # no work on Wednesday in this test
    assert radio.length_for(home, tue) == 45
    assert radio.length_for({**home, "fit": False, "length": 60}, tue) == 60
    with pytest.raises(radio.RadioError):
        radio.save_show(svc, {**commute, "before_days": {"mon": 999}})


def test_a_remembered_phone_wins_over_one_with_the_same_name(svc):
    household_svc(svc)
    devices = [{"id": "aaaaaaaaaaaaaaaaaaaa", "name": "Pixel 10", "type": "Smartphone", "active": True},
               {"id": "bbbbbbbbbbbbbbbbbbbb", "name": "Pixel 10", "type": "Smartphone", "active": False}]
    show = radio.save_show(svc, {"name": "Drive", "days": ["mon"], "device": "phone", "device_name": "Pixel 10",
                                 "device_id": "bbbbbbbbbbbbbbbbbbbb", "parts": ["time"]})
    assert radio.pick_device(svc, show, devices)["id"] == "bbbbbbbbbbbbbbbbbbbb"
    assert radio.pick_device(svc, show, devices[:1]) is None  # never someone else's phone instead
    assert radio.pick_device(svc, {**show, "device_id": ""}, devices)["id"] == "aaaaaaaaaaaaaaaaaaaa"
    with pytest.raises(radio.RadioError):
        radio.save_show(svc, {**show, "device_id": "not an id!"})


def test_a_late_spotify_still_starts_the_commute(svc, monkeypatch):
    ready(svc)
    connect(svc)
    svc.ha = None
    pushed, tries = [], []
    monkeypatch.setattr(svc.notifier, "push", lambda msg, **kw: pushed.append((msg, kw)), raising=False)

    def start(svc, person, sid, sp=None, auto=False):
        tries.append(sid)
        if len(tries) < 3:
            raise radio.RadioError("Spotify can't see your phone. Open the Spotify app on it.")
    monkeypatch.setattr(radio, "start", start)
    radio.save_show(svc, {"id": "breakfast", "name": "Drive", "auto": True, "days": ["thu"], "at": "07:30",
                          "device": "phone", "parts": ["time"]})
    t = datetime(2026, 12, 3, 7, 30, tzinfo=TZ)
    assert radio.auto_tick(svc, t) == [] and len(pushed) == 1 and "keep" not in pushed[0][0]
    assert radio.auto_tick(svc, t + timedelta(minutes=1)) == [] and len(pushed) == 1  # told once only
    assert radio.auto_tick(svc, t + timedelta(minutes=2)) == ["breakfast"]
    assert pushed[-1][1]["actions"][0]["url"].endswith("/app/#today?radio=1")
    assert radio.auto_tick(svc, t + timedelta(minutes=3)) == [] and len(tries) == 3


def test_the_car_starts_and_stops_its_programme(svc, monkeypatch):
    ready(svc)
    connect(svc)
    pushed = []
    monkeypatch.setattr(svc.notifier, "push", lambda msg, **kw: pushed.append((msg, kw)), raising=False)
    workhours.save(svc, "me", {"mon": [["08:00", "16:30"]]})
    radio.save_show(svc, {**radio.find_show(svc, "commute"), "start_on": "car", "before": 30})
    radio.save_show(svc, {**radio.find_show(svc, "home"), "start_on": "car", "before": 30})
    started = []

    def start(svc, person, sid, sp=None, auto=False):
        started.append(sid)
        radio._SESSIONS[person] = {"show": radio.find_show(svc, sid), "person": person, "state": "playing",
                                   "device_id": "ph"}
        return {"show": sid}
    monkeypatch.setattr(radio, "start", start)
    stopped = []
    monkeypatch.setattr(radio, "stop", lambda svc, person, pause=True, sp=None: stopped.append((person, pause))
                        or radio._SESSIONS[person].update(state="ended") or True)
    morning = datetime(2026, 12, 7, 7, 34, tzinfo=TZ)  # a Monday
    assert radio.car_show(svc, morning)["id"] == "commute"
    assert radio.car_show(svc, datetime(2026, 12, 7, 16, 40, tzinfo=TZ))["id"] == "home"
    assert radio.auto_tick(svc, datetime(2026, 12, 7, 7, 30, tzinfo=TZ)) == []  # car programmes never start by time
    assert radio.car_event(svc, "connected", morning)["done"] == "started" and started == ["commute"]
    assert pushed[-1][1]["actions"][0]["url"].endswith("#today?radio=1")
    assert radio.car_event(svc, "connected", morning)["done"] == "already"
    assert radio.car_event(svc, "disconnected")["done"] == "stopped" and stopped == [("me", True)]
    assert radio.car_event(svc, "connected", morning)["done"] == "nothing"  # Bluetooth blips straight back: ignored
    with pytest.raises(radio.RadioError):
        radio.car_event(svc, "explode")


def test_car_link_routes_need_the_secret(svc):
    ready(svc)
    c = client_for(svc)
    assert c.post("/radio/car/whatever?event=connected").status_code == 404  # no link made yet
    token = c.post("/api/radio/car-link").json()["token"]
    assert len(token) > 20 and c.get("/api/radio").json()["car_token"] == token
    assert "car_token" not in c.get("/api/radio").json()["settings"]
    assert c.post(f"/radio/car/{token}x?event=connected").status_code == 404
    r = c.post(f"/radio/car/{token}?event=connected")
    assert r.status_code == 200 and r.json()["done"] == "nothing"  # no programme starts in the car yet
    assert c.post(f"/radio/car/{token}?event=sideways").status_code == 400
    new = c.post("/api/radio/car-link").json()["token"]
    assert new != token and c.post(f"/radio/car/{token}?event=connected").status_code == 404


def test_phone_breaks_use_the_phones_own_voice_unless_changed(svc, monkeypatch):
    ready(svc)
    connect(svc)
    patch_audio(monkeypatch, [])
    t = [1000.0]
    monkeypatch.setattr(radio, "clock", lambda: t[0])
    show = radio.save_show(svc, {"name": "Drive", "days": ["mon"], "device": "phone", "every": 1, "parts": ["time"],
                                 "intro": False})
    radio.start(svc, "me", show["id"], sp=(sp := FakeSpotify()))
    radio.break_now(svc, "me", sp=sp)
    assert radio.now_view(svc, "me")["break"]["speak"] is True
    radio.save_settings(svc, {"phone_voice": "computer"})
    radio._SESSIONS.clear()
    radio.start(svc, "me", show["id"], sp=(sp := FakeSpotify()))
    radio.break_now(svc, "me", sp=sp)
    assert radio.now_view(svc, "me")["break"]["speak"] is False
    with pytest.raises(radio.RadioError):
        radio.save_settings(svc, {"phone_voice": "robot"})


def test_nothing_is_said_twice_in_one_journey(svc, monkeypatch):
    ready(svc)
    feed = b"""<rss><channel>
<item><title>Milton Keynes station to get new platform</title></item>
<item><title>New platform planned for Milton Keynes station</title></item>
<item><title>NHS waiting lists fall</title></item>
<item><title>Storm warning for the weekend</title></item>
<item><title>Budget: what it means for you</title></item>
</channel></rss>"""
    radio._FEEDS["https://feeds.example.com/rss"] = (radio.clock(), radio.parse_feed(feed))
    radio.save_settings(svc, {"news_count": 2})
    said: set = set()
    first = radio.news_for_break(svc, said)
    assert [h["title"] for h in first] == ["Milton Keynes station to get new platform", "NHS waiting lists fall"]
    said |= {"news:" + h["title"] for h in first}
    second = [h["title"] for h in radio.news_for_break(svc, said)]
    assert "New platform planned for Milton Keynes station" not in second and "NHS waiting lists fall" not in second
    assert len(second) == 2
    # the diary: each item once
    now = datetime.now(TZ).replace(hour=7, minute=0, second=0, microsecond=0)
    soon = (now + timedelta(minutes=30)).isoformat()

    class G:
        def events_all(self, days=1):
            return [{"start": soon, "summary": "Dentist", "who": []}]

        def display_name(self, p):
            return p
    svc.google = G()
    show = {"person": "me", "parts": ["diary"]}
    seen: set = set()
    one = radio.life_parts(svc, show, now, True, seen)
    two = radio.life_parts(svc, show, now, False, seen)
    assert "Dentist" in one[0]["text"] and two == []


def test_spotify_already_playing_again_after_a_break_is_fine(svc, monkeypatch):
    ready(svc)
    connect(svc)
    patch_audio(monkeypatch, [])
    t = [1000.0]
    monkeypatch.setattr(radio, "clock", lambda: t[0])

    class CarRestarts(FakeSpotify):
        def play(self, device_id, context_uri=""):
            self.calls.append(("play", device_id, context_uri))
            if len(self.calls) > 2:  # after the first start, the car has already restarted the music
                raise radio.SpotifyError("Spotify answered 403: Player command failed: Restriction violated.", 403)
    sp = CarRestarts()
    show = radio.save_show(svc, {"name": "Drive", "days": ["mon"], "device": "phone", "every": 1, "parts": ["time"],
                                 "intro": False})
    radio.start(svc, "me", show["id"], sp=sp)
    radio.break_now(svc, "me", sp=sp)
    b = radio.now_view(svc, "me", listening=True)["break"]
    view = radio.break_done(svc, "me", b["id"], sp=sp)
    assert view["state"] == "playing" and not view["note"]
    sp.playing = False  # and if it really isn't playing: keep the show going, say what to do

    class Stuck(CarRestarts):
        def state(self):
            return {**super().state(), "is_playing": False}
    sp2 = Stuck()
    sp2.calls = list(sp.calls)
    radio.break_now(svc, "me", sp=sp2)
    b = radio.now_view(svc, "me", listening=True)["break"]
    view = radio.break_done(svc, "me", b["id"], sp=sp2)
    assert view["state"] == "playing" and "press play" in view["note"]


def test_the_car_waits_for_spotify_to_see_the_phone(svc, monkeypatch):
    ready(svc)
    connect(svc)
    pushed = []
    monkeypatch.setattr(svc.notifier, "push", lambda msg, **kw: pushed.append(msg), raising=False)
    radio.save_show(svc, {**radio.find_show(svc, "commute"), "start_on": "car"})
    t = [5000.0]
    monkeypatch.setattr(radio, "clock", lambda: t[0])
    seen = {"phone": False}

    def start(svc, person, sid, sp=None, auto=False):
        if not seen["phone"]:
            raise radio.RadioError("Spotify can't see your phone. Open the Spotify app on it.")
        radio._SESSIONS[person] = {"show": radio.find_show(svc, sid), "person": person, "state": "playing"}
        return {}
    monkeypatch.setattr(radio, "start", start)
    assert radio.car_event(svc, "connected")["done"] == "waiting" and pushed == []
    assert radio.car_event(svc, "connected")["done"] == "waiting"
    t[0] += 12
    radio.car_retry(svc)
    assert radio._CAR["pending"] and pushed == []
    seen["phone"] = True
    t[0] += 12
    radio.car_retry(svc)
    assert radio._CAR["pending"] is None and radio._SESSIONS["me"]["car"] and "is on" in pushed[-1]
    # never seen within 3 minutes: one message, then it stops trying
    radio._SESSIONS.clear()
    seen["phone"] = False
    t[0] += 1000
    assert radio.car_event(svc, "connected")["done"] == "waiting"
    t[0] += 200
    radio.car_retry(svc)
    assert radio._CAR["pending"] is None and "couldn't start" in pushed[-1]
    # leaving the car cancels a wait
    t[0] += 1000
    radio.car_event(svc, "connected")
    radio.car_event(svc, "disconnected")
    assert radio._CAR["pending"] is None


def test_a_car_start_says_hello_when_the_phone_opens_the_radio(svc, monkeypatch):
    ready(svc)
    connect(svc)
    said = []
    patch_audio(monkeypatch, said)
    t = [1000.0]
    monkeypatch.setattr(radio, "clock", lambda: t[0])
    sp = FakeSpotify()
    show = radio.save_show(svc, {"name": "Drive", "days": ["mon"], "device": "phone", "every": 3, "parts": ["time"],
                                 "intro": True})
    radio.start(svc, "me", show["id"], sp=sp, auto=True)
    s = radio._SESSIONS["me"]
    radio.tick(svc, s, sp)
    assert said == [] and s["state"] == "playing"  # nobody listening yet
    radio.now_view(svc, "me", listening=True)
    radio.tick(svc, s, sp)
    assert s["state"] == "break" and said and "Good" in said[0] and ("pause", "ph") in sp.calls
    b = radio.now_view(svc, "me", listening=True)["break"]
    sp.calls.clear()
    radio.break_done(svc, "me", b["id"], sp=sp)
    assert sp.calls == [("play", "ph", "")]  # the song carries on where it was
