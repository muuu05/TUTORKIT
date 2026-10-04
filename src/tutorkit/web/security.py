"""열쇠와 코드 — 선생님 키(한 번만 보여 주고 해시만 저장) · 학생 코드 · 시도 횟수 제한.

- 선생님 키: 대시보드 로그인과 명령줄(tutorkit web …)에 쓰는 비밀. 서버에는 scrypt 해시만 남는다.
  채팅·저장소·대본에 붙이지 않는다. 잃어버리면 서버 콘솔에서 `python -m tutorkit.web key --data 저장소`로
  새로 만든다 (docs/WEB.md 4절).
- 학생 코드: 6자리(헷갈리는 0·O·1·I·L 제외). 서버에는 HMAC 해시만 남아, 다시 보여 줄 수 없고 재발급만 된다.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LEN = 6


def new_teacher_key() -> str:
    return secrets.token_urlsafe(18)                      # 24자


def hash_key(key: str, n: int = 2**14, r: int = 8, p: int = 1) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(key.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${dk.hex()}"


def check_key(key: str, stored: str | None) -> bool:
    if not key or not stored:
        return False
    try:
        algo, n, r, p, salt, want = stored.split("$")
        if algo != "scrypt":
            return False
        dk = hashlib.scrypt(key.encode("utf-8"), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                            dklen=len(bytes.fromhex(want)))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(dk.hex(), want)


def new_code() -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
    return f"{raw[:3]}-{raw[3:]}"


def norm_code(s: str) -> str:
    return "".join(ch for ch in (s or "").upper() if ch.isalnum())


def code_hash(pepper: str, code: str) -> str:
    return hmac.new(pepper.encode("utf-8"), norm_code(code).encode("utf-8"), hashlib.sha256).hexdigest()


class RateLimiter:
    """키(예: IP)마다 window초 안에 limit번까지만 실패를 허용한다 (메모리 — 서버 한 대 기준)."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, q: deque, t: float) -> None:
        while q and t - q[0] > self.window:
            q.popleft()

    def blocked(self, key: str) -> bool:
        with self._lock:
            q = self._hits[key]
            self._trim(q, time.monotonic())
            return len(q) >= self.limit

    def fail(self, key: str) -> None:
        with self._lock:
            q = self._hits[key]
            t = time.monotonic()
            self._trim(q, t)
            q.append(t)

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


def client_ip(request) -> str:
    """학생 기기 주소 (시도 횟수 제한용 — 저장하지 않음).

    서버 앞의 프록시가 덮어쓰는 머리말만 믿는다: TUTORKIT_WEB_IP_HEADER (Fly.io는 Fly-Client-IP,
    PythonAnywhere는 X-Real-IP). 정하지 않았으면 ProxyFix가 고친 연결 주소.
    """
    import os

    name = os.environ.get("TUTORKIT_WEB_IP_HEADER", "").strip()
    if name:
        real = request.headers.get(name, "").split(",")[0].strip()
        if real:
            return real
    return request.remote_addr or "?"
