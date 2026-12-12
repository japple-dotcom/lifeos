"""v0.25: the Life OS phone app (android/) — starts the car programme when the phone joins the car's Bluetooth."""
from __future__ import annotations

import hashlib
import io
import json
import struct
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_v016_features import client_for  # noqa: E402
from test_v022_radio import _clean, connect, ready  # noqa: E402,F401

from lifeos import apksign, radio, workhours  # noqa: E402

TZ = ZoneInfo("Europe/London")
ROOT = Path(__file__).resolve().parents[1]


def car_shows(svc, monkeypatch):
    ready(svc)
    connect(svc)
    workhours.save(svc, "me", {"mon": [["08:00", "16:30"]]})
    radio.save_show(svc, {**radio.find_show(svc, "commute"), "start_on": "car", "before": 30})
    started = []

    def start(svc, person, sid, sp=None, auto=False):
        started.append(sid)
        radio._SESSIONS[person] = {"show": radio.find_show(svc, sid), "person": person, "state": "playing",
                                   "device_id": "ph"}
        return {"show": sid}
    monkeypatch.setattr(radio, "start", start)
    monkeypatch.setattr(radio, "stop", lambda svc, person, pause=True, sp=None:
                        radio._SESSIONS[person].update(state="ended") or True)
    pushed = []
    monkeypatch.setattr(svc.notifier, "push", lambda msg, **kw: pushed.append((msg, kw)), raising=False)
    return started, pushed


def test_the_phone_app_starts_the_car_programme_signed_in(svc, monkeypatch):
    started, pushed = car_shows(svc, monkeypatch)
    monkeypatch.setattr(radio, "car_show", lambda svc, now=None: radio.find_show(svc, "commute"))
    c = client_for(svc)
    r = c.post("/api/radio/car", json={"event": "connected"})
    assert r.status_code == 200 and r.json()["done"] == "started" and started == ["commute"]
    assert pushed == []  # the phone app says the breaks itself: no "open the Radio" notification
    assert c.post("/api/radio/car", json={"event": "disconnected"}).json()["done"] == "stopped"
    assert c.post("/api/radio/car", json={"event": "sideways"}).status_code == 400


def test_the_phone_app_route_needs_a_signed_in_adult(svc):
    ready(svc)
    c = client_for(svc)
    c.cookies.clear()
    assert c.post("/api/radio/car", json={"event": "connected"}).status_code == 401


def test_the_car_links_still_send_the_open_the_radio_notification(svc, monkeypatch):
    started, pushed = car_shows(svc, monkeypatch)
    morning = datetime(2026, 12, 7, 7, 34, tzinfo=TZ)  # a Monday
    assert radio.car_event(svc, "connected", morning)["done"] == "started"
    assert pushed and pushed[-1][1]["actions"][0]["url"].endswith("#today?radio=1")


def test_a_late_spotify_start_from_the_phone_app_stays_quiet(svc, monkeypatch):
    ready(svc)
    connect(svc)
    pushed = []
    monkeypatch.setattr(svc.notifier, "push", lambda msg, **kw: pushed.append((msg, kw)), raising=False)
    radio._CAR["pending"] = {"id": "commute", "name": "Commute", "person": "me", "until": radio.clock() + 60,
                             "next": 0, "error": "", "helper": True}
    monkeypatch.setattr(radio, "start", lambda svc, person, sid, sp=None, auto=False:
                        radio._SESSIONS.__setitem__(person, {"show": {"name": "Commute"}, "state": "playing"}))
    radio.car_retry(svc)
    assert radio._CAR["pending"] is None and radio._SESSIONS["me"]["car"] is True and pushed == []


def unsigned_apk() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr("AndroidManifest.xml", b"\x03\x00\x08\x00" + bytes(range(256)) * 4)
        z.writestr("classes.dex", b"dex\n035\x00" + bytes(range(256)) * 9000)  # over 2 MB: three 1 MB chunks
    return buf.getvalue()


def read_v2(apk: bytes) -> tuple[bytes, bytes, bytes, bytes, int]:
    """Takes a signed APK apart the way Android does: (content digest, signed data, signature, cert, cd offset)."""
    at = apk.rfind(b"PK\x05\x06")
    cd_off = struct.unpack_from("<I", apk, at + 16)[0]
    assert apk[cd_off - 16:cd_off] == b"APK Sig Block 42"
    size = struct.unpack_from("<Q", apk, cd_off - 24)[0]
    start = cd_off - size - 8
    assert struct.unpack_from("<Q", apk, start)[0] == size
    pairs, i = apk[start + 8:cd_off - 24], 0
    found = None
    while i < len(pairs):
        n, pid = struct.unpack_from("<QI", pairs, i)
        if pid == apksign.V2_ID:
            found = pairs[i + 12:i + 8 + n]
        i += 8 + n
    assert found is not None

    def lp(b, j):
        n = struct.unpack_from("<I", b, j)[0]
        return b[j + 4:j + 4 + n], j + 4 + n
    signers, _ = lp(found, 0)
    signer, _ = lp(signers, 0)
    signed, j = lp(signer, 0)
    sigs, j = lp(signer, j)
    digests, k = lp(signed, 0)
    certs, _ = lp(signed, k)
    d0, _ = lp(digests, 0)
    digest, _ = lp(d0, 4)
    cert, _ = lp(certs, 0)
    s0, _ = lp(sigs, 0)
    sig, _ = lp(s0, 4)
    return digest, signed, sig, cert, start


def test_the_household_signs_the_phone_app_as_android_checks_it(tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    raw = unsigned_apk()
    key, cert = apksign.household_key(tmp_path)
    signed = apksign.sign(raw, key, cert)
    digest, data, sig, cert_der, block_at = read_v2(signed)
    assert cert_der == cert and signed[:block_at] == raw[:block_at]  # the entries are untouched
    # Android's digest: entries, central directory, and the end record pointing at the signing block
    eocd = signed[signed.rfind(b"PK\x05\x06"):]
    eocd = eocd[:16] + struct.pack("<I", block_at) + eocd[20:]
    cd = signed[signed.rfind(b"APK Sig Block 42") + 16:signed.rfind(b"PK\x05\x06")]
    assert digest == apksign.content_digest(signed[:block_at], cd, eocd)
    x509.load_der_x509_certificate(cert_der).public_key().verify(sig, data, padding.PKCS1v15(), hashes.SHA256())
    assert zipfile.ZipFile(io.BytesIO(signed)).testzip() is None
    with pytest.raises(apksign.HelperError):
        apksign.sign(signed, key, cert)  # never twice
    again, cert2 = apksign.household_key(tmp_path)
    assert cert2 == cert  # the same key every time: a newer app installs over the old one
    assert oct((tmp_path / apksign.KEY_FILE).stat().st_mode)[-3:] == "600"


def test_settings_offers_the_phone_app_once_the_feed_lists_it(svc, tmp_path, monkeypatch):
    ready(svc)
    c = client_for(svc)
    assert c.get("/api/radio").json()["helper_apk"] == ""
    raw = unsigned_apk()
    feed = {"version": "0.25.0", "helper": {"url": "https://github.com/x/y/releases/download/v0.25.0/"
                                                  "LifeOS-Helper-unsigned.apk",
                                           "sha256": hashlib.sha256(raw).hexdigest(), "version": "0.25.0"}}
    svc.store.set_state("update_feed", json.dumps(feed))
    assert c.get("/api/radio").json()["helper_apk"] == "/api/helper.apk"
    got = []
    monkeypatch.setattr(apksign, "_download", lambda url: got.append(url) or raw)
    monkeypatch.setattr(apksign.paths, "home", lambda: tmp_path)
    r = c.get("/api/helper.apk")
    assert r.status_code == 200 and r.headers["content-type"] == "application/vnd.android.package-archive"
    assert "LifeOS.apk" in r.headers["content-disposition"] and read_v2(r.content)
    assert c.get("/api/helper.apk").content == r.content and len(got) == 1  # signed once per version
    assert (tmp_path / "secrets" / apksign.KEY_FILE).exists()


def test_a_phone_app_that_doesnt_match_the_feed_is_refused(svc, tmp_path):
    ready(svc)
    feed = {"helper": {"url": "https://example.com/a.apk", "sha256": "0" * 64, "version": "0.25.0"}}
    svc.store.set_state("update_feed", json.dumps(feed))
    with pytest.raises(apksign.HelperError, match="didn't match"):
        apksign.signed_app(svc, fetch=lambda url: unsigned_apk(), folder=tmp_path)
    assert not list((tmp_path).rglob("*.apk"))
    c = client_for(svc)
    c.cookies.clear()
    assert c.get("/api/helper.apk").status_code == 401  # grown-ups only


def test_the_feed_lists_the_unsigned_phone_app(tmp_path):
    sys.path.insert(0, str(ROOT / "packaging"))
    import make_update
    upd = tmp_path / "lifeos-update.zip"
    upd.write_bytes(b"zip")
    apk = tmp_path / make_update.HELPER_FILE
    apk.write_bytes(unsigned_apk())
    f = make_update.feed(upd, "https://github.com/x/y/releases/download/v1", {}, apk)
    assert f["helper"]["url"].endswith("/v1/LifeOS-Helper-unsigned.apk")
    assert f["helper"]["sha256"] == hashlib.sha256(apk.read_bytes()).hexdigest()
    assert "helper" not in make_update.feed(upd, "https://x", {}, None)


@pytest.mark.parametrize("name", ["AndroidManifest.xml", "build.sh"])
def test_the_phone_app_source_is_in_the_repo(name):
    assert (ROOT / "android" / name).exists()


def test_the_phone_app_only_asks_for_what_it_needs():
    manifest = (ROOT / "android" / "AndroidManifest.xml").read_text()
    asked = {line.split('"')[1] for line in manifest.splitlines() if "<uses-permission" in line}
    assert asked == {"android.permission.INTERNET", "android.permission.BLUETOOTH",
                     "android.permission.BLUETOOTH_CONNECT", "android.permission.FOREGROUND_SERVICE",
                     "android.permission.FOREGROUND_SERVICE_CONNECTED_DEVICE",
                     "android.permission.POST_NOTIFICATIONS", "android.permission.WAKE_LOCK"}
    assert 'package="uk.lifeos.helper"' in manifest and radio.HELPER_PACKAGE == "uk.lifeos.helper"
    assert "usesCleartextTraffic=\"false\"" in manifest


def test_the_phone_app_only_talks_to_the_radio():
    """The app's whole reach into Life OS: sign in with a one-time code, the car event, the radio's now/break-done/stop."""
    src = "".join(p.read_text() for p in (ROOT / "android" / "src").rglob("*.java"))
    import re
    paths = set(re.findall(r'"(/api/[a-z/\-]+)', src))
    assert paths == {"/api/login", "/api/radio/car", "/api/radio/now", "/api/radio/break-done", "/api/radio/stop"}
    assert "https://" in src and "startsWith(\"https://\")" in src  # links only to https addresses
