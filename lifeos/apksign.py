"""v0.25: the Life OS phone app (android/), signed by this household's own Life OS.

GitHub builds the app unsigned and publishes it with each release; the update feed (latest.json) records its SHA-256.
Life OS downloads it, checks it against the feed, signs it with a key that only this household has
(secrets/helper-signing.pem, made the first time and carried by backups and moves), and hands it to a signed-in grown-up.
So no signing key is ever on GitHub, and a newer app installs over the old one (Android needs the same key each time).

sign() is APK Signature Scheme v2 (Android 7+; the app needs Android 8): one RSA-2048 signer, SHA-256 chunk digests.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import struct
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import paths

log = logging.getLogger("lifeos.apksign")

CHUNK = 1 << 20
RSA_PKCS1_SHA256 = 0x0103
V2_ID = 0x7109871A
MAGIC = b"APK Sig Block 42"
EOCD = b"PK\x05\x06"
MAX_BYTES = 20 * 1024 * 1024
KEY_FILE = "helper-signing.pem"
CERT_FILE = "helper-signing.crt"
_LOCK = threading.Lock()


class HelperError(Exception):
    pass


def _lp(b: bytes) -> bytes:
    return struct.pack("<I", len(b)) + b


def _sections(apk: bytes) -> tuple[bytes, bytes, bytes]:
    """The zip entries, the central directory and the end record (an APK has no zip comment)."""
    at = apk.rfind(EOCD)
    if at < 0 or len(apk) - at != 22:
        raise HelperError("That isn't an unsigned app file.")
    cd_size, cd_off = struct.unpack_from("<II", apk, at + 12)
    if cd_off + cd_size != at:
        raise HelperError("That isn't an unsigned app file.")
    if apk[cd_off - 16:cd_off] == MAGIC:
        raise HelperError("The app file is already signed.")
    return apk[:cd_off], apk[cd_off:at], apk[at:]


def content_digest(*parts: bytes) -> bytes:
    chunks = []
    for p in parts:
        for i in range(0, len(p), CHUNK):
            c = p[i:i + CHUNK]
            chunks.append(hashlib.sha256(b"\xa5" + struct.pack("<I", len(c)) + c).digest())
    return hashlib.sha256(b"\x5a" + struct.pack("<I", len(chunks)) + b"".join(chunks)).digest()


def sign(apk: bytes, key, cert_der: bytes) -> bytes:
    """The APK with a v2 signing block between its entries and its central directory."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    entries, cd, eocd = _sections(apk)
    # The digest covers the end record as it is now: its central-directory offset is where the signing block will start
    digest = content_digest(entries, cd, eocd)
    signed_data = (_lp(_lp(struct.pack("<I", RSA_PKCS1_SHA256) + _lp(digest)))
                   + _lp(_lp(cert_der))
                   + _lp(b""))
    signature = key.sign(signed_data, padding.PKCS1v15(), hashes.SHA256())
    spki = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    signer = _lp(signed_data) + _lp(_lp(struct.pack("<I", RSA_PKCS1_SHA256) + _lp(signature))) + _lp(spki)
    value = _lp(_lp(signer))
    pair = struct.pack("<QI", 4 + len(value), V2_ID) + value
    size = len(pair) + 8 + len(MAGIC)
    block = struct.pack("<Q", size) + pair + struct.pack("<Q", size) + MAGIC
    new_eocd = eocd[:16] + struct.pack("<I", len(entries) + len(block)) + eocd[20:]
    return entries + block + cd + new_eocd


def household_key(folder: Path | None = None):
    """This household's signing key and certificate (made once; kept in secrets/, which backups and moves carry)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    folder = folder or paths.home() / "secrets"
    kf, cf = folder / KEY_FILE, folder / CERT_FILE
    with _LOCK:
        if kf.exists() and cf.exists():
            key = serialization.load_pem_private_key(kf.read_bytes(), password=None)
            return key, x509.load_pem_x509_certificate(cf.read_bytes()).public_bytes(serialization.Encoding.DER)
        folder.mkdir(parents=True, exist_ok=True)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Life OS phone app"),
                          x509.NameAttribute(NameOID.COUNTRY_NAME, "GB")])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
                .not_valid_after(now + timedelta(days=365 * 50)).sign(key, hashes.SHA256()))
        kf.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
        try:
            kf.chmod(0o600)
        except OSError:
            pass
        cf.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        log.info("made the phone app's signing key")
        return key, cert.public_bytes(serialization.Encoding.DER)


def _feed(svc) -> dict:
    try:
        return json.loads(svc.store.get_state("update_feed", "") or "{}")
    except ValueError:
        return {}


def available(svc) -> bool:
    h = (_feed(svc).get("helper") or {})
    return bool(h.get("url")) and not svc.settings.demo


def signed_app(svc, fetch=None, folder: Path | None = None) -> Path:
    """The phone app for this household: the latest unsigned build from the update feed, checked and signed here.
    Kept in data/helper/ so it's only signed once per version."""
    from . import updater
    if svc.settings.demo:
        raise HelperError("The sample household has no phone app. Use your own Life OS.")
    h = _feed(svc).get("helper") or {}
    if not h.get("url"):
        updater.check(svc, force=True)
        h = _feed(svc).get("helper") or {}
    version = str(h.get("version") or "")
    if not h.get("url") or not re.fullmatch(r"[0-9a-f]{64}", str(h.get("sha256", ""))) \
            or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise HelperError("The phone app isn't published yet. Try again after the next Life OS update.")
    out_dir = (folder or paths.home() / "data") / "helper"
    out = out_dir / f"LifeOS-{version}.apk"
    if out.exists():
        return out
    data = (fetch or _download)(h["url"])
    if hashlib.sha256(data).hexdigest() != h["sha256"]:
        raise HelperError("The phone app download didn't match the update feed. Try again later.")
    key, cert = household_key(None if folder is None else folder / "secrets")
    signed = sign(data, key, cert)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("LifeOS-*.apk"):
        old.unlink(missing_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(signed)
    tmp.replace(out)
    return out


def _download(url: str) -> bytes:
    import httpx
    if not url.startswith("https://"):
        raise HelperError("The phone app's address isn't https.")
    chunks, size = [], 0
    with httpx.stream("GET", url, timeout=60, follow_redirects=True) as r:
        r.raise_for_status()
        for chunk in r.iter_bytes():
            size += len(chunk)
            if size > MAX_BYTES:
                raise HelperError("The phone app download is larger than expected.")
            chunks.append(chunk)
    return b"".join(chunks)
