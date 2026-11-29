"""Claude API(Messages) — 표준 라이브러리(urllib)만 쓰는 작은 클라이언트.

    POST /v1/messages   (x-api-key · anthropic-version 2023-06-01)
    GET  /v1/models     키 확인 (토큰이 들지 않음)

요금표는 공식 요금 페이지(platform.claude.com/docs/en/about-claude/pricing, 2026-10-21 확인)의 값이고,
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
PRICES_CHECKED = "2026-10-21"
# 달러 / 100만 토큰: 입력 · 출력 · 캐시 쓰기(5분) · 캐시 읽기. 싼 것부터 (폰 화면의 모델 고르기 순서).
# 생각(thinking) 토큰도 출력 요금 — 응답의 output_tokens에 들어 있다
# (Opus 5.5는 늘 생각, Sonnet 5.5 · Haiku 5.5는 기본으로 생각).
# Haiku 5.5는 요청 하나의 입력(캐시 포함)이 10만 토큰을 넘으면 long 값 — 지문 하나는 2만 토큰 안팎이라 거의 해당 없음.
MODELS = {
    "claude-haiku-5-5": {"label": "Haiku 5.5 — 가장 쌈", "in": 0.10, "out": 0.50, "cw": 0.125, "cr": 0.01,
                         "long_at": 100_000, "long": {"in": 0.50, "out": 2.50, "cw": 0.625, "cr": 0.05}},
    "claude-sonnet-5-5": {"label": "Sonnet 5.5 — 중간", "in": 2.0, "out": 10.0, "cw": 2.5, "cr": 0.10},
    "claude-opus-5-5": {"label": "Opus 5.5 — 가장 좋음", "in": 4.0, "out": 20.0, "cw": 5.0, "cr": 0.20},
}
for _m in MODELS.values():
    _m["provider"] = "claude"
CLAUDE_MODELS = dict(MODELS)
# 기본은 가장 싼 것 (2026-10-21, 선생님: 비용이 너무 비싸다) — 안 된 번호만 좋은 모델로 다시
DEFAULT_MODEL = "claude-haiku-5-5"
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


def json_objects(text: str) -> list:
    """답 글에서 JSON 값을 차례로 모두 꺼낸다 — 모델이 객체를 둘 이상 이어 쓰거나 뒤에 설명을 붙여도 읽히게.
    (예전에는 처음 '{'부터 마지막 '}'까지를 한 번에 읽어서 'Extra data'로 실패했다 — 2.0.0.dev35)"""
    dec = json.JSONDecoder()
    t = text or ""
    out, i = [], 0
    while True:
        a = t.find("{", i)
        if a < 0:
            return out
        try:
            obj, end = dec.raw_decode(t, a)
        except ValueError:
            i = a + 1
            continue
        out.append(obj)
        i = end


def loads_lenient(t: str):
    """json.loads, 실패하면 글 안의 첫 JSON 객체. 아무것도 없으면 원래 오류를 낸다."""
    try:
        return json.loads(t)
    except ValueError:
        objs = json_objects(t)
        if objs:
            return objs[0]
        raise


def cost_usd(model: str, usage: dict) -> float:
    """응답 하나의 usage → 대략 달러 (모르는 모델은 가장 비싼 값으로 넉넉히). 요청마다 따로 계산해서 더한다
    (Haiku의 10만 토큰 넘는 값이 요청 하나 기준이라)."""
    p = MODELS.get(model) or max(MODELS.values(), key=lambda m: m["out"])
    n = {k: int(usage.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens",
                                             "cache_read_input_tokens")}
    prompt = n["input_tokens"] + n["cache_creation_input_tokens"] + n["cache_read_input_tokens"]
    if p.get("long_at") and prompt > p["long_at"]:
        p = {**p, **p["long"]}
    tok = (n["input_tokens"] * p["in"] + n["output_tokens"] * p["out"]
           + n["cache_creation_input_tokens"] * p["cw"] + n["cache_read_input_tokens"] * p["cr"])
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
    def __init__(self, key: str | None = None, base: str | None = None, timeout: float = 900.0, retries: int = 3,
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
                max_tokens: int = 32000) -> tuple[str, dict, str]:
        """→ (글, usage, stop_reason). system은 글 조각 목록 (마지막 조각에 cache_control을 붙이면 캐시).
        max_tokens는 생각 + 답 전체의 상한 — 지문 JSON(4~8천 토큰)이 생각 때문에 잘리지 않게 넉넉히 (쓴 만큼만 청구)."""
        data = self._call("POST", "/v1/messages", {"model": model, "max_tokens": max_tokens, "system": system,
                                                  "messages": messages}, model=model)
        text = "".join(c.get("text", "") for c in data.get("content") or [] if c.get("type") == "text")
        return text, dict(data.get("usage") or {}), str(data.get("stop_reason") or "")



# ---------------------------------------------------------------------------
# 여러 AI (2.0.0.dev50, 선생님: 상황에 따라 Claude · GPT를 내가 골라 쓰기)
# ---------------------------------------------------------------------------
def _merge_openai() -> None:
    from . import openai_api as O

    for k, v in O.MODELS.items():
        MODELS.setdefault(k, v)


PROVIDER_KO = {"claude": "Claude", "openai": "GPT"}


def provider_of(model: str) -> str:
    return (MODELS.get(model) or {}).get("provider", "claude")


def key_ok(provider: str) -> bool:
    if provider == "openai":
        from . import openai_api as O

        return bool(O.api_key())
    return bool(api_key())


def any_key() -> bool:
    return key_ok("claude") or key_ok("openai")


def ready_models() -> dict:
    """화면의 모델 고르기 — 키가 있는 쪽만 (둘 다 없으면 전부 보여 주고 '키 없음' 안내는 화면이)."""
    got = {k: v for k, v in MODELS.items() if key_ok(v.get("provider", "claude"))}
    return got or dict(MODELS)


def extend_est(table: dict) -> dict:
    """작업별 '대략 비용' 표에 GPT 모델을 더한다 — 같은 급 Claude 모델의 값에 출력 요금 비율을 곱해 (대략값)."""
    pairs = {"gpt-6-luna": "claude-haiku-5-5", "gpt-6.2-sol": "claude-sonnet-5-5", "gpt-6.2-astra": "claude-opus-5-5"}
    for g, c in pairs.items():
        if g in MODELS and c in table and g not in table:
            table[g] = round(table[c] * MODELS[g]["out"] / MODELS[c]["out"], 4)
    return table


class AIClient:
    """모델 이름을 보고 Claude · OpenAI로 나눠 보낸다 — 부르는 쪽은 지금처럼 message(model=…)만.
    클라이언트는 처음 쓸 때 만든다 (한쪽 키만 있어도 그쪽 모델은 쓸 수 있게)."""

    def __init__(self, claude: ClaudeClient | None = None, openai=None):
        self._c, self._o = claude, openai

    def _for(self, model: str):
        if provider_of(model) == "openai":
            if self._o is None:
                from . import openai_api as O

                self._o = O.OpenAIClient()
            return self._o
        if self._c is None:
            self._c = ClaudeClient()
        return self._c

    def message(self, *, model: str, system: list[dict], messages: list[dict],
                max_tokens: int = 32000) -> tuple[str, dict, str]:
        return self._for(model).message(model=model, system=system, messages=messages, max_tokens=max_tokens)


_merge_openai()
