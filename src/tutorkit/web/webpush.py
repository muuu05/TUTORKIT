"""웹 푸시 — 학생 휴대폰에 알림 한 통 보내기. 표준 라이브러리 + cryptography만 쓴다.

    RFC 8291  메시지 암호화 (aes128gcm) — 알림 내용은 푸시 서비스(구글 · 애플 · 모질라)도 읽지 못한다
    RFC 8292  VAPID — 우리 서버가 보낸 알림임을 서명으로 증명 (열쇠는 저장소 폴더의 vapid.pem)

    load_key(path)                         VAPID 열쇠 (없으면 만든다 — 저장소 폴더에만, 채팅·저장소에 남기지 않음)
    public_key(key)                        브라우저에 주는 공개 키 (applicationServerKey)
    encrypt(payload, p256dh, auth)         → 보낼 본문
    vapid_headers(endpoint, key, subject)  → Authorization 머리말
    send(endpoint, p256dh, auth, payload, key, subject) → HTTP 상태 (201 성공 · 404/410 구독 사라짐 · 0 연결 실패)
"""

from __future__ import annotations

import base64
import json
import os
import struct
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, hmac, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

RECORD_SIZE = 4096
MAX_PAYLOAD = 3000                  # 푸시 서비스 한도(4KB)보다 넉넉히 작게
# 알림을 받아 주는 곳(브라우저 회사의 푸시 서비스)만 — 엉뚱한 주소로 서버가 요청을 보내지 않게 (SSRF 방지)
PUSH_HOSTS = (".googleapis.com", ".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _point(pub: ec.EllipticCurvePublicKey) -> bytes:
    return pub.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def load_key(path: str | Path) -> ec.EllipticCurvePrivateKey:
    """VAPID 비밀 키 (P-256). 없으면 만들어 0600으로 저장한다."""
    path = Path(path)
    if not path.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        path.write_bytes(pem)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise ValueError("VAPID 키가 P-256 키가 아님")
    return key


def public_key(key: ec.EllipticCurvePrivateKey) -> str:
    return b64u(_point(key.public_key()))


def endpoint_ok(url: str, allow_any: bool = False) -> bool:
    if not isinstance(url, str) or len(url) > 1024:
        return False
    u = urlsplit(url)
    if allow_any:                                   # 시험용 (가짜 푸시 서버)
        return u.scheme in ("http", "https") and bool(u.netloc)
    host = (u.hostname or "").lower()
    return u.scheme == "https" and any(host.endswith(h) for h in PUSH_HOSTS)


def keys_ok(p256dh: str, auth: str) -> bool:
    try:
        pub, secret = unb64u(p256dh), unb64u(auth)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub)
    except (ValueError, TypeError):
        return False
    return len(pub) == 65 and len(secret) == 16


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    """HKDF-SHA256 (출력 32바이트 이하 — 한 블록이면 충분)."""
    h = hmac.HMAC(salt, hashes.SHA256())
    h.update(ikm)
    prk = h.finalize()
    h = hmac.HMAC(prk, hashes.SHA256())
    h.update(info + b"\x01")
    return h.finalize()[:length]


def encrypt(payload: bytes, p256dh: str, auth: str, *, salt: bytes | None = None,
            server_key: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """RFC 8291 — 받는 기기의 공개 키(p256dh)와 인증 비밀(auth)로 암호화한 본문 (aes128gcm 레코드 하나)."""
    ua_pub, secret = unb64u(p256dh), unb64u(auth)
    if len(ua_pub) != 65 or len(secret) != 16:
        raise ValueError("구독 키가 올바르지 않음")
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("알림 내용이 너무 김")
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub)
    as_key = server_key or ec.generate_private_key(ec.SECP256R1())     # 보낼 때마다 새 임시 키
    as_pub = _point(as_key.public_key())
    shared = as_key.exchange(ec.ECDH(), ua_key)
    ikm = _hkdf(secret, shared, b"WebPush: info\x00" + ua_pub + as_pub, 32)
    salt = salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)          # 0x02 = 마지막 레코드 표시
    return salt + struct.pack("!IB", RECORD_SIZE, len(as_pub)) + as_pub + body


def vapid_headers(endpoint: str, key: ec.EllipticCurvePrivateKey, subject: str, ttl_hours: int = 12) -> dict:
    """RFC 8292 — JWT(ES256)로 서명한 Authorization 머리말. aud = 푸시 서비스 주소, sub = 우리 사이트 주소."""
    u = urlsplit(endpoint)
    enc = lambda obj: b64u(json.dumps(obj, separators=(",", ":")).encode("utf-8"))  # noqa: E731
    signing = enc({"typ": "JWT", "alg": "ES256"}) + "." + enc(
        {"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + ttl_hours * 3600, "sub": subject})
    r, s = decode_dss_signature(key.sign(signing.encode("ascii"), ec.ECDSA(hashes.SHA256())))
    jwt = signing + "." + b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return {"Authorization": f"vapid t={jwt}, k={public_key(key)}"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):     # 푸시 서비스는 넘겨 주지 않는다 — 따라가지 않음
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def send(endpoint: str, p256dh: str, auth: str, payload: dict, key: ec.EllipticCurvePrivateKey, subject: str,
         ttl: int = 86400, urgency: str = "normal", timeout: float = 10) -> int:
    body = encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8"), p256dh, auth)
    headers = {"TTL": str(int(ttl)), "Urgency": urgency, "Content-Encoding": "aes128gcm",
               "Content-Type": "application/octet-stream"} | vapid_headers(endpoint, key, subject)
    req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0
