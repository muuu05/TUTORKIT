"""Claude API(Messages) — 표준 라이브러리(urllib)만 쓰는 작은 클라이언트.

    POST /v1/messages   (x-api-key · anthropic-version 2023-06-01)
    GET  /v1/models     키 확인 (토큰이 들지 않음)

요금표는 공식 요금 페이지(platform.claude.com/docs/en/about-claude/pricing, 2026-10-13 확인)의 값이고,
화면에 '대략 비용'을 보여 주는 데만 쓴다. 실제 청구는 Console에서.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

KEY_ENV, BASE_ENV = "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"
API = "https://api.anthropic.com"
VERSION = "2023-06-01"
PRICES_CHECKED = "2026-10-13"
# 달러 / 100만 토큰: 입력 · 출력 · 캐시 쓰기(5분) · 캐시 읽기
MODELS = {
    "claude-opus-5-5": {"label": "Opus 5.5 — 가장 좋음", "in": 4.0, "out": 20.0, "cw": 5.0, "cr": 0.20},
    "claude-sonnet-5-5": {"label": "Sonnet 5.5 — 절반 값", "in": 2.0, "out": 10.0, "cw": 2.5, "cr": 0.10},
}
DEFAULT_MODEL = "claude-opus-5-5"
# 등급(usage tier)의 한 달 최대 사용액에 닿으면 429 + 이 error_code, retry-after 없음 — 다음 달까지 다시 하지 않는다
# (공식 문서 platform.claude.com/docs/en/api/rate-limits, 2026-10-13 확인)
TIER_CAP = "enforced_spend_limit_reached"


class ClaudeError(RuntimeError):
    """Claude API 요청 실패 — 선생님이 바로 고칠 수 있게 한국어로. code = HTTP 상태 (연결 실패는 None)."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


def api_key() -> str:
    """ANTHROPIC_API_KEY — Windows는 `tutorkit ai key`로 저장한 값을 먼저 (이미 열린 창에서도 바로)."""
    from .. import userenv

    return userenv.get(KEY_ENV)


def _base() -> str:
    base = os.environ.get(BASE_ENV, "").strip().rstrip("/") or API
    if not (base.startswith("https://") or base.startswith(("http://127.0.0.1", "http://localhost"))):
        raise ClaudeError(f"{BASE_ENV}는 https:// 주소만 쓸 수 있어요: {base}")   # 키를 엉뚱한 곳에 보내지 않게
    return base


def cost_usd(model: str, usage: dict) -> float:
    """응답의 usage → 대략 달러 (모르는 모델은 Opus 값으로 넉넉히)."""
    p = MODELS.get(model) or MODELS[DEFAULT_MODEL]
    tok = (usage.get("input_tokens", 0) * p["in"] + usage.get("output_tokens", 0) * p["out"]
           + usage.get("cache_creation_input_tokens", 0) * p["cw"] + usage.get("cache_read_input_tokens", 0) * p["cr"])
    return round(tok / 1_000_000, 4)


def add_usage(total: dict, usage: dict) -> dict:
    for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
        total[k] = total.get(k, 0) + int(usage.get(k) or 0)
    return total


def _detail(body: bytes) -> tuple[str, str, str]:
    """오류 응답 → (type, message, details.error_code)."""
    try:
        err = json.loads(body.decode("utf-8", "replace")).get("error") or {}
        det = err.get("details") if isinstance(err.get("details"), dict) else {}
        return str(err.get("type") or ""), str(err.get("message") or "")[:240], str(det.get("error_code") or "")
    except (ValueError, AttributeError):
        return "", body.decode("utf-8", "replace")[:240], ""


def _message(code: int, body: bytes, model: str = "") -> str:
    kind, why, ecode = _detail(body)
    low = why.lower()
    if ecode == TIER_CAP:            # 등급의 한 달 최대 사용액 — 다시 해 봐야 다음 달까지 안 됨
        return ("Claude API 등급(usage tier)의 한 달 최대 사용액에 닿았어요 — 다음 달 1일 00:00 UTC(한국 오전 9시)에 "
                f"풀려요. 더 써야 하면 Console에서 등급을 올려 주세요 ({why})")
    if "usage limits" in low:        # 선생님이 Console에서 정한 사용 한도 (Settings → Billing → Spend limits)
        return ("Console에서 정한 사용 한도(Spend limit)에 닿았어요 — Console → Settings → Billing → Spend limits에서 "
                f"한도를 올리거나 다음 달에 다시 해 주세요 ({why})")
    if "credit balance" in low or "billing" in low:
        return ("Claude API 크레딧이 부족해요 — Console(platform.claude.com) → 결제에서 충전하거나, Max 요금제라면 "
                f"claude.ai 설정 → 결제에서 월 API 크레딧을 연결해 주세요 ({why})")
    if code == 401:
        return ("Claude API 키가 맞지 않아요 — Console에서 새 키를 만들어 tutorkit ai key → tutorkit web secret "
                f"→ fly deploy ({why})")
    if code == 403:
        return f"이 Claude API 키로는 쓸 수 없어요 (권한 · 워크스페이스 · 지역) — Console에서 확인해 주세요 ({why})"
    if code == 404:
        return f"Claude 모델을 찾지 못했어요: {model} — 다른 모델을 골라 주세요 ({why})"
    if code == 413:
        return f"보내는 글이 너무 커요 — 번호를 나눠서 가져와 주세요 ({why})"
    if code == 429:
        return f"Claude API 요청이 몰려 잠시 막혔어요 — 몇 분 뒤 다시 해 주세요 ({why})"
    if code in (500, 502, 503, 504, 529) or kind == "overloaded_error":
        return f"Claude 서버가 바빠요 — 잠시 뒤 다시 해 주세요 ({why})"
    return f"Claude API 오류 {code}: {why}"


class ClaudeClient:
    def __init__(self, key: str | None = None, base: str | None = None, timeout: float = 600.0, retries: int = 3,
                 sleep=time.sleep):
        self.key = key if key is not None else api_key()
        if not self.key:
            raise ClaudeError("Claude API 키가 없어요 — PC에서 tutorkit ai key → tutorkit web secret → fly deploy "
                              "(키는 채팅 · 저장소 · 명령어에 적지 않기)")
        self.base = (base or _base()).rstrip("/")
        self.timeout, self.retries, self.sleep = timeout, retries, sleep

    def _call(self, method: str, path: str, body: dict | None = None, model: str = "") -> dict:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"x-api-key": self.key, "anthropic-version": VERSION, "accept": "application/json"}
        if data is not None:
            headers["content-type"] = "application/json"
        for attempt in range(self.retries + 1):
            req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:      # noqa: S310 — https 주소만 (_base)
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                payload = e.read()
                if (e.code in (429, 500, 502, 503, 504, 529) and attempt < self.retries
                        and TIER_CAP.encode() not in payload):
                    try:
                        wait = float(e.headers.get("retry-after") or 0)
                    except ValueError:
                        wait = 0.0
                    self.sleep(min(60.0, wait or 3.0 * 2 ** attempt))
                    continue
                raise ClaudeError(_message(e.code, payload, model), e.code) from None
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt < self.retries:
                    self.sleep(min(60.0, 3.0 * 2 ** attempt))
                    continue
                raise ClaudeError(f"Claude API에 연결하지 못했어요 ({getattr(e, 'reason', e)})") from None
            except ValueError as e:
                raise ClaudeError(f"Claude API 응답을 읽지 못했어요 ({e})") from None
        raise ClaudeError("Claude API 요청 실패")          # 도달하지 않음

    def models(self) -> list[str]:
        """키 확인 — 쓸 수 있는 모델 ID (토큰이 들지 않음)."""
        data = self._call("GET", "/v1/models?limit=100")
        return [m.get("id", "") for m in data.get("data") or [] if isinstance(m, dict)]

    def message(self, *, model: str, system: list[dict], messages: list[dict],
                max_tokens: int = 16000) -> tuple[str, dict, str]:
        """→ (글, usage, stop_reason). system은 글 조각 목록 (마지막 조각에 cache_control을 붙이면 캐시)."""
        data = self._call("POST", "/v1/messages", {"model": model, "max_tokens": max_tokens, "system": system,
                                                  "messages": messages}, model=model)
        text = "".join(c.get("text", "") for c in data.get("content") or [] if c.get("type") == "text")
        return text, dict(data.get("usage") or {}), str(data.get("stop_reason") or "")
