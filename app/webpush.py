"""Notificaciones al celular/navegador aunque la página esté cerrada: Web Push estándar (RFC 8030) con VAPID (RFC 8292) y cifrado aes128gcm (RFC 8291).

Escrito con `cryptography` (ya está en requirements) para no sumar dependencias. Sin servicios de terceros de pago: el navegador de cada persona trae su
servicio de push (Google para Chrome/Android, Apple para iPhone con Orum en la pantalla de inicio, Mozilla para Firefox) y es gratis.

Llave: UN secreto, `WEBPUSH_VAPID_KEY` = la llave privada P-256 en base64url (32 bytes). La pública sale de ella. Sin la variable, el envío al celular
queda apagado (la campana y el correo siguen) y `enabled()` es False. Para generarla: `python scripts/webpush_keys.py` (docs/30, fase 1).

  public_key_b64() -> str                       la llave pública para `pushManager.subscribe({applicationServerKey})`
  send(endpoint, p256dh, auth, payload) -> int  código HTTP del servicio de push (201 = entregado; 404/410 = la suscripción ya no existe)
Nunca se registra en los logs el endpoint completo (identifica el navegador de una persona) ni el contenido.
"""
import base64
import json
import os
import struct
import time
from typing import Optional
from urllib.parse import urlparse

from cryptography.hazmat.primitives import hashes, hmac, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

TTL_SECONDS = 24 * 3600
TIMEOUT = 10


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64u(text: str) -> bytes:
    text = (text or "").strip()
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _private_key() -> Optional[ec.EllipticCurvePrivateKey]:
    raw = os.getenv("WEBPUSH_VAPID_KEY", "").strip()
    if not raw:
        return None
    try:
        return ec.derive_private_key(int.from_bytes(unb64u(raw), "big"), ec.SECP256R1())
    except Exception:  # noqa: BLE001 — llave mal copiada: se apaga el envío, no la app
        return None


def enabled() -> bool:
    return _private_key() is not None


def _raw_public(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def public_key_b64() -> str:
    key = _private_key()
    return b64u(_raw_public(key.public_key())) if key else ""


def new_private_key_b64() -> str:
    """Una llave nueva (para scripts/webpush_keys.py)."""
    key = ec.generate_private_key(ec.SECP256R1())
    return b64u(key.private_numbers().private_value.to_bytes(32, "big"))


def _hmac(key: bytes, data: bytes) -> bytes:
    h = hmac.HMAC(key, hashes.SHA256())
    h.update(data)
    return h.finalize()


def encrypt(payload: bytes, p256dh: str, auth: str, *, salt: Optional[bytes] = None, server_key: Optional[ec.EllipticCurvePrivateKey] = None) -> bytes:
    """Cuerpo cifrado aes128gcm (RFC 8291 §3-4): encabezado (salt, tamaño de registro, llave pública efímera) + un solo registro."""
    ua_public = unb64u(p256dh)
    auth_secret = unb64u(auth)
    salt = salt or os.urandom(16)
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_public = _raw_public(server_key.public_key())
    ecdh = server_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public))
    prk_key = _hmac(auth_secret, ecdh)
    ikm = _hmac(prk_key, b"WebPush: info\x00" + ua_public + as_public + b"\x01")
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    record = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + struct.pack(">I", 4096) + bytes([len(as_public)]) + as_public + record


def vapid_header(endpoint: str, now: Optional[int] = None) -> str:
    key = _private_key()
    if key is None:
        raise RuntimeError("WEBPUSH_VAPID_KEY no configurada")
    u = urlparse(endpoint)
    sub = os.getenv("WEBPUSH_SUBJECT", "").strip() or "mailto:soporte@golden-eventos.com"
    claims = {"aud": f"{u.scheme}://{u.netloc}", "exp": int(now or time.time()) + 12 * 3600, "sub": sub}
    signing_input = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode()) + "." + b64u(json.dumps(claims, separators=(",", ":")).encode())
    r, s = decode_dss_signature(key.sign(signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256())))
    token = signing_input + "." + b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={token}, k={public_key_b64()}"


def allowed_endpoint(endpoint: str) -> bool:
    """Solo https y servicios de push conocidos: el servidor no hace peticiones a direcciones que mande cualquiera (SSRF)."""
    try:
        u = urlparse(endpoint or "")
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    known = ("fcm.googleapis.com", "android.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com", "notify.windows.com")
    return u.scheme == "https" and len(endpoint) <= 1000 and any(host == k or host.endswith("." + k) for k in known)


def send(endpoint: str, p256dh: str, auth: str, payload: dict, *, urgency: str = "normal") -> int:
    import requests
    if not allowed_endpoint(endpoint):
        return 410
    body = encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8"), p256dh, auth)
    headers = {"Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(TTL_SECONDS), "Urgency": urgency,
               "Authorization": vapid_header(endpoint)}
    resp = requests.post(endpoint, data=body, headers=headers, timeout=TIMEOUT)
    return resp.status_code
