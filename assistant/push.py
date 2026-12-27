"""Notifications on the iPhone, also while the assistant's icon is closed there.

This is web push, as Apple offers it for icons on the Home Screen: free, without an account. The text is encrypted for that one
phone (RFC 8291), so the service that delivers it can't read it. Its proof of who sends it (RFC 8292) is a key made on this laptop.
"""

from __future__ import annotations

import base64
import json
import os
import struct
import time
from urllib.parse import urlsplit

import aiohttp
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from .trust import trusted

SERVICES = (".push.apple.com", "fcm.googleapis.com", ".push.services.mozilla.com")  # nothing goes anywhere else
CONTACT = "mailto:push@example.com"  # every sender must name one. Nobody's real address belongs there
KEEP_SECONDS = 12 * 3600  # how long the service tries, for a phone that is off


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def new_key() -> str:
    return b64(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, "big"))


def load(key: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(unb64(key), "big"), ec.SECP256R1())


def public(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def encrypt(text: bytes, p256dh: str, auth: str, salt: bytes | None = None, own: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    salt, own, phone = salt or os.urandom(16), own or ec.generate_private_key(ec.SECP256R1()), unb64(p256dh)
    derive = lambda salt, info, length, secret: HKDF(hashes.SHA256(), length, salt, info).derive(secret)
    shared = own.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), phone))
    secret = derive(unb64(auth), b"WebPush: info\0" + phone + public(own), 32, shared)
    key, nonce = derive(salt, b"Content-Encoding: aes128gcm\0", 16, secret), derive(salt, b"Content-Encoding: nonce\0", 12, secret)
    return salt + struct.pack(">IB", 4096, 65) + public(own) + AESGCM(key).encrypt(nonce, text + b"\x02", None)


_proofs: dict[tuple[str, str], tuple[float, str]] = {}


def proof(endpoint: str, key: str) -> str:
    """Signed for one service, and used again for some hours: Apple doesn't want a new one each time."""
    place = f"https://{urlsplit(endpoint).netloc}"
    made, header = _proofs.get((place, key), (0.0, ""))
    if time.time() - made > 6 * 3600:
        made, own = time.time(), load(key)
        claims = {"aud": place, "exp": int(made) + 12 * 3600, "sub": CONTACT}
        signed = ".".join(b64(json.dumps(part, separators=(",", ":")).encode()) for part in ({"typ": "JWT", "alg": "ES256"}, claims))
        r, s = decode_dss_signature(own.sign(signed.encode(), ec.ECDSA(hashes.SHA256())))
        header = f"vapid t={signed}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={b64(public(own))}"
        _proofs[place, key] = made, header
    return header


def allowed(endpoint: str) -> bool:
    where = urlsplit(endpoint)
    return where.scheme == "https" and any((where.hostname or "").endswith(s) if s[0] == "." else where.hostname == s for s in SERVICES)


async def send(phone: tuple[str, str, str], title: str, body: str, opens: str, key: str) -> int:
    """What the service answers: 201 when it has taken it, 404 or 410 when this phone doesn't want any more."""
    endpoint, p256dh, auth = phone
    # An iPhone since iOS 18.4 shows this by itself. For older ones and other browsers, sw.js does.
    message = {"web_push": 8030, "notification": {"title": title, "body": body, "navigate": opens, "tag": f"{time.time():.0f}"}}
    headers = {"TTL": str(KEEP_SECONDS), "Urgency": "high", "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
               "Authorization": proof(endpoint, key)}
    safe = aiohttp.TCPConnector(ssl=trusted())
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20), trust_env=True, connector=safe) as http:
        async with http.post(endpoint, data=encrypt(json.dumps(message).encode(), p256dh, auth), headers=headers) as answer:
            if answer.status >= 300:
                print("push:", answer.status, (await answer.text())[:200])
            return answer.status
