"""Speaking on Google speakers directly (no Home Assistant): finding them over mDNS, the Cast v2 conversation with
a speaker (against a fake speaker speaking the real protocol over TLS), the clip link, and voice.speak using it."""
from __future__ import annotations

import datetime as dt
import json
import socket
import ssl
import struct
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_v016_features import client_for  # noqa: E402

from lifeos import cast, tts, voice  # noqa: E402


# ---------- mDNS ----------
def _name(n: str) -> bytes:
    return b"".join(bytes([len(p)]) + p.encode() for p in n.split(".")) + b"\0"


def _rr(name: bytes, rtype: int, rdata: bytes) -> bytes:
    return name + struct.pack(">HHIH", rtype, 0x8001, 120, len(rdata)) + rdata


def reply(fn: str, ip: str, uuid: str, port: int = 8009, model: str = "Google Nest Mini") -> bytes:
    inst = f"Google-Nest-Mini-{uuid}._googlecast._tcp.local"
    host = f"{uuid}.local"
    txt = b"".join(bytes([len(x)]) + x for x in (f"id={uuid}".encode(), f"md={model}".encode(), f"fn={fn}".encode()))
    answers = [_rr(_name("_googlecast._tcp.local"), 12, _name(inst))]
    extra = [_rr(_name(inst), 33, struct.pack(">HHH", 0, 0, port) + _name(host)), _rr(_name(inst), 16, txt),
             _rr(_name(host), 1, socket.inet_aton(ip))]
    return struct.pack(">HHHHHH", 0, 0x8400, 0, len(answers), 0, len(extra)) + b"".join(answers + extra)


def test_finds_google_speakers_and_groups_from_mdns_replies():
    q = cast.query_packet()
    assert q[12:].startswith(b"\x0b_googlecast\x04_tcp\x05local\x00") and q[-4:] == b"\x00\x0c\x00\x01"
    found = cast.speakers_from([(reply("Kitchen speaker", "192.168.1.40", "aaa1"), "192.168.1.40"),
                                (reply("Downstairs", "192.168.1.41", "ggg1", 32187, "Google Cast Group"), "192.168.1.41"),
                                (reply("Kitchen speaker", "192.168.1.40", "aaa1"), "192.168.1.40"),
                                (b"\x00\x01garbage", "192.168.1.99")])
    assert [(s["name"], s["host"], s["port"], s["group"]) for s in found] == [
        ("Kitchen speaker", "192.168.1.40", 8009, False), ("Downstairs", "192.168.1.41", 32187, True)]


def test_cast_messages_round_trip():
    framed = cast.encode("sender-0", "receiver-0", cast.NS_RECV, {"type": "LAUNCH", "appId": "CC1AD845", "requestId": 7})
    n = struct.unpack(">I", framed[:4])[0]
    m = cast.decode(framed[4:4 + n])
    assert m["source"] == "sender-0" and m["dest"] == "receiver-0" and m["namespace"] == cast.NS_RECV
    assert m["payload"] == {"type": "LAUNCH", "appId": "CC1AD845", "requestId": 7}
    big = cast.encode("a", "b", "c", {"t": "x" * 500})  # lengths over 127 need two-byte varints
    assert cast.decode(big[4:])["payload"]["t"] == "x" * 500


# ---------- a fake Google speaker (real protocol, over TLS) ----------
def _cert(tmp: Path) -> tuple[str, str]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "fake-cast")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=1))
            .sign(key, hashes.SHA256()))
    c, k = tmp / "c.pem", tmp / "k.pem"
    c.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    k.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    return str(c), str(k)


class FakeSpeaker:
    def __init__(self, tmp: Path, fail_load: bool = False):
        self.got: list[dict] = []
        self.fail_load = fail_load
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(*_cert(tmp))
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.ctx = ctx
        self.t = threading.Thread(target=self.run, daemon=True)
        self.t.start()

    def send(self, conn, src, dst, ns, payload):
        conn.sendall(cast.encode(src, dst, ns, payload))

    def run(self):
        raw, _ = self.srv.accept()
        conn = self.ctx.wrap_socket(raw, server_side=True)
        buf = b""
        while True:
            try:
                chunk = conn.recv(65536)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while len(buf) >= 4 and len(buf) >= 4 + struct.unpack(">I", buf[:4])[0]:
                n = struct.unpack(">I", buf[:4])[0]
                m, buf = cast.decode(buf[4:4 + n]), buf[4 + n:]
                self.got.append(m)
                p = m["payload"]
                if p.get("type") == "LAUNCH":
                    self.send(conn, "receiver-0", "sender-0", cast.NS_HEART, {"type": "PING"})
                    self.send(conn, "receiver-0", "sender-0", cast.NS_RECV, {"type": "RECEIVER_STATUS", "status": {
                        "applications": [{"appId": "CC1AD845", "transportId": "web-5", "sessionId": "sess-1"}]}})
                elif p.get("type") == "LOAD":
                    if self.fail_load:
                        self.send(conn, "web-5", "sender-0", cast.NS_MEDIA, {"type": "LOAD_FAILED"})
                    else:
                        self.send(conn, "web-5", "sender-0", cast.NS_MEDIA, {"type": "MEDIA_STATUS", "status": [
                            {"playerState": "BUFFERING", "mediaSessionId": 1}]})


def test_plays_a_clip_on_a_speaker(tmp_path):
    sp = FakeSpeaker(tmp_path)
    r = cast.play("127.0.0.1", "http://192.168.1.10:8800/voice/clip/abc.wav", "audio/wav", port=sp.port, timeout=5)
    assert r == {"ok": True, "state": "BUFFERING"}
    kinds = [(m["dest"], m["payload"].get("type")) for m in sp.got]
    assert ("receiver-0", "CONNECT") in kinds and ("receiver-0", "LAUNCH") in kinds
    assert ("receiver-0", "PONG") in kinds  # answered the heartbeat
    load = next(m["payload"] for m in sp.got if m["payload"].get("type") == "LOAD")
    assert load["sessionId"] == "sess-1" and load["media"]["contentId"].endswith("/voice/clip/abc.wav")
    assert load["media"]["contentType"] == "audio/wav" and load["media"]["streamType"] == "BUFFERED"
    sp2 = FakeSpeaker(tmp_path, fail_load=True)
    with pytest.raises(OSError, match="couldn't load"):
        cast.play("127.0.0.1", "http://x/y.wav", "audio/wav", port=sp2.port, timeout=5)


def test_speak_goes_straight_to_the_google_speaker_and_the_clip_is_served(svc, tmp_path, monkeypatch):
    sp = FakeSpeaker(tmp_path)
    monkeypatch.setattr(tts, "make", lambda text, engine="", voice="", http=None: (b"RIFF" + text.encode() + b"\0" * 2000,
                                                                                 "audio/wav", "computer"))
    svc.ha = None
    assert voice.speak(svc, "Hello", force=True) is False and "Choose a speaker" in voice.LAST_PROBLEM["text"]
    with pytest.raises(ValueError):
        voice.save_cast(svc, {"name": "x", "host": "not-an-ip"})
    voice.save_cast(svc, {"name": "Kitchen speaker", "host": "127.0.0.1", "port": sp.port, "id": "aaa1"})
    assert voice.speak(svc, "Bins tonight: **recycling**.", force=True) is True
    load = next(m["payload"] for m in sp.got if m["payload"].get("type") == "LOAD")
    url = load["media"]["contentId"]
    assert url.startswith("http://127.0.0.1:8800/voice/clip/") and url.endswith(".wav")
    c = client_for(svc)
    got = c.get(url.split(":8800", 1)[1])
    assert got.status_code == 200 and got.headers["content-type"] == "audio/wav" and b"Bins tonight: recycling." in got.content
    assert c.get("/voice/clip/nope.wav").status_code == 404
    v = c.get("/api/voice").json()
    assert v["cast"]["name"] == "Kitchen speaker"


def test_a_speaker_that_moved_address_is_found_again(svc, tmp_path, monkeypatch):
    sp = FakeSpeaker(tmp_path)
    monkeypatch.setattr(tts, "make", lambda *a, **k: (b"RIFF" + b"\0" * 2000, "audio/wav", "computer"))
    monkeypatch.setattr(cast, "discover", lambda timeout=2.5: [{"name": "Kitchen speaker", "host": "127.0.0.1",
                                                                "port": sp.port, "id": "aaa1", "group": False}])
    svc.ha = None
    with socket.socket() as dead:
        dead.bind(("127.0.0.1", 0))
        gone = dead.getsockname()[1]  # nothing listens here once closed
    voice.save_cast(svc, {"name": "Kitchen speaker", "host": "127.0.0.1", "port": gone, "id": "aaa1"})
    assert voice.speak(svc, "Hello", force=True) is True
    assert voice.cast_cfg(svc)["port"] == sp.port


def test_google_translate_voice_is_chunked_and_joined():
    class Http:
        def __init__(self):
            self.qs = []

        def get(self, url, params=None, headers=None, timeout=None):
            from types import SimpleNamespace
            self.qs.append(params["q"])
            return SimpleNamespace(status_code=200, content=b"MP3" + str(len(self.qs)).encode())
    http = Http()
    text = "This is a long sentence about the bins. " * 12
    audio, mime, used = tts.make(text, engine="google", http=http)
    assert used == "google" and mime == "audio/mpeg" and len(http.qs) > 1 and all(len(q) <= 180 for q in http.qs)
    assert audio.startswith(b"MP31MP32")
    with pytest.raises(ValueError):
        tts.make("   ")


def test_settings_find_and_save_a_speaker(svc, monkeypatch):
    monkeypatch.setattr(cast, "discover", lambda timeout=2.5: [{"name": "Kitchen speaker", "host": "192.168.1.40",
                                                                "port": 8009, "id": "aaa1", "group": False}])
    c = client_for(svc)
    s = c.get("/api/voice/cast/speakers").json()["speakers"]
    assert s[0]["name"] == "Kitchen speaker"
    assert c.post("/api/voice/cast", json={"speaker": s[0], "engine": "google"}).json()["engine"] == "google"
    assert c.post("/api/voice/cast", json={"engine": "robot"}).status_code == 400
    assert json.loads(svc.store.get_state("voice_cast"))["host"] == "192.168.1.40"
