"""Talking to Google speakers (Nest Mini, Nest Audio, Nest Hub, speaker groups) directly over the home network, with
no Home Assistant: find them (mDNS, `_googlecast._tcp`) and play a short audio clip on one (the Cast v2 protocol:
TLS on port 8009, length-prefixed protobuf frames, the Default Media Receiver). Standard library only.

Playing a clip interrupts whatever that speaker was playing, as any cast does.
"""
from __future__ import annotations

import json
import logging
import random
import select
import socket
import ssl
import struct
import time

log = logging.getLogger("lifeos.cast")
SERVICE = "_googlecast._tcp.local"
MDNS = ("224.0.0.251", 5353)
DEFAULT_MEDIA_RECEIVER = "CC1AD845"
NS_CONN = "urn:x-cast:com.google.cast.tp.connection"
NS_HEART = "urn:x-cast:com.google.cast.tp.heartbeat"
NS_RECV = "urn:x-cast:com.google.cast.receiver"
NS_MEDIA = "urn:x-cast:com.google.cast.media"


# ---------- finding speakers (multicast DNS) ----------
def _qname(name: str) -> bytes:
    return b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"


def query_packet(service: str = SERVICE) -> bytes:
    """A one-question mDNS query for the service's PTR records."""
    return struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0) + _qname(service) + struct.pack(">HH", 12, 1)


def _read_name(data: bytes, i: int, depth: int = 0) -> tuple[str, int]:
    labels, jumped, end = [], False, i
    while True:
        if i >= len(data) or depth > 20:
            raise ValueError("bad name")
        n = data[i]
        if n == 0:
            i += 1
            break
        if n & 0xC0 == 0xC0:
            ptr = ((n & 0x3F) << 8) | data[i + 1]
            if not jumped:
                end = i + 2
            name, _ = _read_name(data, ptr, depth + 1)
            labels.append(name)
            jumped = True
            break
        labels.append(data[i + 1:i + 1 + n].decode("utf-8", "replace"))
        i += 1 + n
    return ".".join(x for x in labels if x), (end if jumped else i)


def parse_response(data: bytes) -> dict:
    """Records from one mDNS reply: {'ptr': [...], 'srv': {name: (host, port)}, 'txt': {name: {}}, 'a': {host: ip}}."""
    out: dict = {"ptr": [], "srv": {}, "txt": {}, "a": {}}
    if len(data) < 12:
        return out
    _, flags, qd, an, ns, ar = struct.unpack(">HHHHHH", data[:12])
    i = 12
    for _ in range(qd):
        _, i = _read_name(data, i)
        i += 4
    for _ in range(an + ns + ar):
        name, i = _read_name(data, i)
        rtype, _, _, rdlen = struct.unpack(">HHIH", data[i:i + 10])
        i += 10
        rd, start = data[i:i + rdlen], i
        if rtype == 12:  # PTR
            out["ptr"].append(_read_name(data, start)[0])
        elif rtype == 33 and rdlen >= 7:  # SRV
            port = struct.unpack(">H", rd[4:6])[0]
            out["srv"][name] = (_read_name(data, start + 6)[0], port)
        elif rtype == 16:  # TXT
            kv, j = {}, 0
            while j < len(rd):
                ln = rd[j]
                item = rd[j + 1:j + 1 + ln].decode("utf-8", "replace")
                j += 1 + ln
                if "=" in item:
                    k, v = item.split("=", 1)
                    kv[k] = v
            out["txt"][name] = kv
        elif rtype == 1 and rdlen == 4:  # A
            out["a"][name] = socket.inet_ntoa(rd)
        i += rdlen
    return out


def speakers_from(replies: list[tuple[bytes, str]]) -> list[dict]:
    """Speakers from collected replies (data, sender ip): name, host (ip), port, id, model. Groups included."""
    ptr, srv, txt, a = set(), {}, {}, {}
    sender: dict[str, str] = {}
    for data, ip in replies:
        try:
            r = parse_response(data)
        except (ValueError, IndexError, struct.error):
            continue
        for p in r["ptr"]:
            ptr.add(p)
            sender.setdefault(p, ip)
        srv.update(r["srv"])
        txt.update(r["txt"])
        a.update(r["a"])
        for n in r["srv"]:
            sender.setdefault(n, ip)
    out, seen = [], set()
    for inst in sorted(ptr | set(srv)):
        if not inst.endswith(SERVICE) or inst not in srv:
            continue
        host_name, port = srv[inst]
        ip = a.get(host_name) or sender.get(inst, "")
        t = txt.get(inst, {})
        key = t.get("id") or inst
        if not ip or key in seen:
            continue
        seen.add(key)
        out.append({"name": t.get("fn") or inst.split("._googlecast")[0], "host": ip, "port": port,
                    "id": t.get("id", ""), "model": t.get("md", ""), "group": t.get("md", "") == "Google Cast Group"})
    return sorted(out, key=lambda s: (s["group"], s["name"].lower()))


def discover(timeout: float = 2.5) -> list[dict]:
    """The Google speakers (and speaker groups) on this network."""
    replies: list[tuple[bytes, str]] = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.bind(("", 0))
        pkt = query_packet()
        end = time.monotonic() + timeout
        for _ in range(2):
            s.sendto(pkt, MDNS)
            sub_end = min(end, time.monotonic() + timeout / 2)
            while (left := sub_end - time.monotonic()) > 0:
                ready, _, _ = select.select([s], [], [], left)
                if not ready:
                    break
                data, (ip, _) = s.recvfrom(9000)
                replies.append((data, ip))
    except OSError as e:
        log.warning("speaker search failed: %s", e)
    finally:
        s.close()
    return speakers_from(replies)


# ---------- talking to one (Cast v2) ----------
def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _field(num: int, value) -> bytes:
    if isinstance(value, int):
        return _varint(num << 3) + _varint(value)
    raw = value.encode() if isinstance(value, str) else value
    return _varint((num << 3) | 2) + _varint(len(raw)) + raw


def encode(source: str, dest: str, namespace: str, payload: dict) -> bytes:
    """One CastMessage, length-prefixed."""
    body = (_field(1, 0) + _field(2, source) + _field(3, dest) + _field(4, namespace) + _field(5, 0)
            + _field(6, json.dumps(payload, separators=(",", ":"))))
    return struct.pack(">I", len(body)) + body


def decode(body: bytes) -> dict:
    """A CastMessage body -> {source, dest, namespace, payload (dict)}."""
    out: dict = {}
    i = 0

    def varint():
        nonlocal i
        shift = n = 0
        while True:
            b = body[i]
            i += 1
            n |= (b & 0x7F) << shift
            shift += 7
            if not b & 0x80:
                return n
    names = {2: "source", 3: "dest", 4: "namespace", 6: "payload"}
    while i < len(body):
        key = varint()
        num, wire = key >> 3, key & 7
        if wire == 0:
            varint()
        elif wire == 2:
            ln = varint()
            raw = body[i:i + ln]
            i += ln
            if num in names:
                out[names[num]] = raw.decode("utf-8", "replace")
        else:
            break
    try:
        out["payload"] = json.loads(out.get("payload") or "{}")
    except ValueError:
        out["payload"] = {}
    return out


class _Conn:
    def __init__(self, host: str, port: int, timeout: float):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # Google speakers use their own device certificates on the home network
        raw = socket.create_connection((host, port), timeout=timeout)
        self.sock = ctx.wrap_socket(raw, server_hostname=host)
        self.sock.settimeout(timeout)
        self.buf = b""

    def send(self, dest: str, ns: str, payload: dict, source: str = "sender-0") -> None:
        self.sock.sendall(encode(source, dest, ns, payload))

    def recv(self, deadline: float) -> dict | None:
        while True:
            if len(self.buf) >= 4:
                n = struct.unpack(">I", self.buf[:4])[0]
                if n > 1_000_000:
                    raise OSError("message too large")
                if len(self.buf) >= 4 + n:
                    body, self.buf = self.buf[4:4 + n], self.buf[4 + n:]
                    return decode(body)
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(65536)
            except TimeoutError:
                return None
            if not chunk:
                raise OSError("the speaker closed the connection")
            self.buf += chunk

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def play(host: str, url: str, content_type: str, port: int = 8009, title: str = "Life OS",
         timeout: float = 12.0, volume: float | None = None) -> dict:
    """Plays one clip on the speaker. Returns {'ok': True} once it's accepted, or raises OSError."""
    conn = _Conn(host, port, timeout)
    deadline = time.monotonic() + timeout
    req = random.randint(1000, 900000)
    try:
        conn.send("receiver-0", NS_CONN, {"type": "CONNECT"})
        if volume is not None:
            conn.send("receiver-0", NS_RECV, {"type": "SET_VOLUME", "volume": {"level": max(0.0, min(1.0, volume))},
                                               "requestId": req})
            req += 1
        conn.send("receiver-0", NS_RECV, {"type": "LAUNCH", "appId": DEFAULT_MEDIA_RECEIVER, "requestId": req})
        transport = session = ""
        while not transport:
            m = conn.recv(deadline)
            if m is None:
                raise OSError("the speaker didn't start its media player")
            p = m["payload"]
            if p.get("type") == "PING":
                conn.send(m.get("source") or "receiver-0", NS_HEART, {"type": "PONG"})
            elif p.get("type") == "LAUNCH_ERROR":
                raise OSError(f"the speaker refused: {p.get('reason', 'unknown')}")
            elif p.get("type") == "RECEIVER_STATUS":
                for a in (p.get("status") or {}).get("applications") or []:
                    if a.get("appId") == DEFAULT_MEDIA_RECEIVER and a.get("transportId"):
                        transport, session = a["transportId"], a.get("sessionId", "")
        conn.send(transport, NS_CONN, {"type": "CONNECT"})
        conn.send(transport, NS_MEDIA, {
            "type": "LOAD", "requestId": req + 1, "sessionId": session, "autoplay": True, "currentTime": 0,
            "media": {"contentId": url, "contentType": content_type, "streamType": "BUFFERED",
                      "metadata": {"metadataType": 0, "title": title}}})
        while True:
            m = conn.recv(deadline)
            if m is None:
                raise OSError("the speaker didn't confirm it was playing")
            p = m["payload"]
            if p.get("type") == "PING":
                conn.send(m.get("source") or transport, NS_HEART, {"type": "PONG"})
            elif p.get("type") in ("LOAD_FAILED", "LOAD_CANCELLED", "INVALID_REQUEST"):
                raise OSError("the speaker couldn't load the clip (can it reach this computer on port 8800?)")
            elif p.get("type") == "MEDIA_STATUS" and p.get("status"):
                return {"ok": True, "state": p["status"][0].get("playerState", "")}
    finally:
        conn.close()


def address_towards(host: str) -> str:
    """This computer's own address on the network the speaker is on (speakers can't look up .local names)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((host, 9))  # no packet is sent: this only picks the right network interface
        return s.getsockname()[0]
    finally:
        s.close()
