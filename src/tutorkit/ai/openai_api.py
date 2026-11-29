"""OpenAI API(Responses) — 표준 라이브러리(urllib)만 쓰는 작은 클라이언트.

(2.0.0.dev50, 선생님: 상황에 따라 Claude · GPT를 골라 쓰기)

    POST /v1/responses   (Authorization: Bearer)
    GET  /v1/models      키 확인 (토큰이 들지 않음)

Claude 클라이언트(ai/claude.py)와 같은 모양으로 부른다:
    message(model, system, messages, max_tokens) → (글, usage, stop)
  - system 조각 → instructions 한 덩어리 (cache_control은 OpenAI가 알아서 캐시하므로 뺀다)
  - 글 → input_text, 그림 → input_image(data URL), PDF → 쪽마다 그림으로 바꿔 input_image
    (모델 페이지에 입력은 '글 · 그림'만 적혀 있어서 — 2026-11-29 확인. 파일 입력을 쓰지 않는다)
  - usage → Claude 모양(input_tokens · output_tokens · cache_read_input_tokens)으로 바꿔 비용 · 한 달 상한을 같이 센다
요금표는 공식 페이지(developers.openai.com/api/docs/pricing · 모델 페이지, 2026-11-29 확인)의 Standard 값.
gpt-6-luna는 요금표(0.05 · 0.005 · 0.25)와 모델 페이지(0.10 · 0.01 · 0.50)가 달라서 높은 쪽으로 센다 (상한을 넘지 않게).
"""

from __future__ import annotations

import base64
import io
import json
import os
import time
import urllib.error
import urllib.request

from .claude import ClaudeError

KEY_ENV, BASE_ENV = "OPENAI_API_KEY", "OPENAI_BASE_URL"
API = "https://api.openai.com"
PRICES_CHECKED = "2026-11-29"
# 달러 / 100만 토큰: 입력 · 출력 · 캐시 쓰기(= 입력) · 캐시 읽기. 싼 것부터.
MODELS = {
    "gpt-6-luna": {"label": "GPT-6 Luna — 가장 쌈", "in": 0.10, "out": 0.50, "cw": 0.10, "cr": 0.01,
                   "provider": "openai"},
    "gpt-6.2-sol": {"label": "GPT-6.2 Sol — 중간", "in": 2.0, "out": 10.0, "cw": 2.0, "cr": 0.10, "provider": "openai"},
    "gpt-6.2-astra": {"label": "GPT-6.2 Astra — 가장 좋음", "in": 8.0, "out": 40.0, "cw": 8.0, "cr": 0.40,
                      "provider": "openai"},
}
EFFORT = "medium"            # 모델 안내(Using GPT-6.2)가 새로 붙일 때 권하는 값
PDF_PAGES = 30               # PDF는 쪽 그림으로 — 이만큼까지
PDF_SCALE = 1.6              # 약 115dpi — 교과서 글자가 읽히는 정도


class OpenAIError(ClaudeError):
    """OpenAI API 요청 실패 — Claude 오류와 같은 자리에서 잡히게 (화면 · 작업 실패 안내가 같은 길로)."""


def api_key() -> str:
    from .. import userenv

    return userenv.get(KEY_ENV)


def _base() -> str:
    base = os.environ.get(BASE_ENV, "").strip().rstrip("/") or API
    if not (base.startswith("https://") or base.startswith(("http://127.0.0.1", "http://localhost"))):
        raise OpenAIError(f"{BASE_ENV}는 https:// 주소만 쓸 수 있어요: {base}")
    return base


def _pdf_pages(data_b64: str) -> list[str]:
    """PDF → 쪽마다 PNG(base64). 서버에는 pypdfium2가 있다 (Dockerfile)."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(base64.b64decode(data_b64))
    out = []
    for i in range(min(len(doc), PDF_PAGES)):
        img = doc[i].render(scale=PDF_SCALE).to_pil()
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        out.append(base64.b64encode(buf.getvalue()).decode("ascii"))
    if len(doc) > PDF_PAGES:
        raise OpenAIError(f"PDF가 {len(doc)}쪽이에요 — GPT로는 {PDF_PAGES}쪽까지만 읽어요. "
                          "나눠서 올리거나 Claude로 해 주세요")
    return out


def _content(blocks, role: str) -> list[dict]:
    """Claude 내용 조각 → Responses 입력 조각."""
    if isinstance(blocks, str):
        blocks = [{"type": "text", "text": blocks}]
    out = []
    kind = "output_text" if role == "assistant" else "input_text"
    for b in blocks:
        t = b.get("type")
        if t == "text":
            if b.get("text", "").strip():
                out.append({"type": kind, "text": b["text"]})
        elif t == "image":
            src = b.get("source") or {}
            out.append({"type": "input_image", "image_url": f"data:{src.get('media_type', 'image/png')};base64,"
                                                            f"{src.get('data', '')}"})
        elif t == "document":
            src = b.get("source") or {}
            if src.get("media_type") == "application/pdf":
                for png in _pdf_pages(src.get("data", "")):
                    out.append({"type": "input_image", "image_url": f"data:image/png;base64,{png}"})
            elif src.get("type") == "text":
                out.append({"type": kind, "text": src.get("data", "")})
    return out


def to_request(model: str, system: list[dict], messages: list[dict], max_tokens: int) -> dict:
    instr = "\n\n".join(s.get("text", "") for s in system or [] if s.get("text"))
    items = []
    for m in messages:
        c = _content(m.get("content") or [], m.get("role", "user"))
        if c:
            items.append({"role": m.get("role", "user"), "content": c})
    body = {"model": model, "input": items, "max_output_tokens": max_tokens, "reasoning": {"effort": EFFORT}}
    if instr:
        body["instructions"] = instr
    return body


def from_response(data: dict) -> tuple[str, dict, str]:
    """→ (글, Claude 모양 usage, stop: 'end_turn' · 'max_tokens')."""
    text = []
    for item in data.get("output") or []:
        if item.get("type") == "message":
            text += [c.get("text", "") for c in item.get("content") or [] if c.get("type") == "output_text"]
    u = data.get("usage") or {}
    cached = int((u.get("input_tokens_details") or {}).get("cached_tokens") or 0)
    usage = {"input_tokens": max(0, int(u.get("input_tokens") or 0) - cached),
             "output_tokens": int(u.get("output_tokens") or 0),       # 생각(reasoning) 토큰도 여기에 들어 있다
             "cache_creation_input_tokens": 0, "cache_read_input_tokens": cached}
    reason = (data.get("incomplete_details") or {}).get("reason") or ""
    stop = "max_tokens" if data.get("status") == "incomplete" and "max_output_tokens" in reason else "end_turn"
    return "".join(text), usage, stop


def _detail(body: bytes) -> tuple[str, str]:
    try:
        err = json.loads(body.decode("utf-8", "replace")).get("error") or {}
        return str(err.get("code") or err.get("type") or ""), str(err.get("message") or "")[:240]
    except (ValueError, AttributeError):
        return "", body.decode("utf-8", "replace")[:240]


def _message(code: int, body: bytes, model: str = "") -> str:
    kind, why = _detail(body)
    if kind == "insufficient_quota" or "quota" in why.lower() or "billing" in why.lower():
        return ("OpenAI API 크레딧 · 사용 한도가 부족해요 — platform.openai.com → Billing에서 충전하거나 "
                f"한도를 올려 주세요 ({why})")
    if code == 401:
        return f"OpenAI API 키가 맞지 않아요 — 새 키를 만들어 tutorkit ai key --openai → tutorkit web secret ({why})"
    if code == 403:
        return f"이 OpenAI API 키로는 쓸 수 없어요 (권한 · 프로젝트 · 지역) — OpenAI 설정에서 확인해 주세요 ({why})"
    if code == 404:
        return f"OpenAI 모델을 찾지 못했어요: {model} — 다른 모델을 골라 주세요 ({why})"
    if code == 413:
        return f"보내는 글이 너무 커요 — 나눠서 해 주세요 ({why})"
    if code == 429:
        return f"OpenAI API 요청이 몰려 잠시 막혔어요 — 몇 분 뒤 다시 해 주세요 ({why})"
    if code in (500, 502, 503, 504):
        return f"OpenAI 서버가 바빠요 — 잠시 뒤 다시 해 주세요 ({why})"
    return f"OpenAI API 오류 {code}: {why}"


class OpenAIClient:
    def __init__(self, key: str | None = None, base: str | None = None, timeout: float = 900.0, retries: int = 3,
                 sleep=time.sleep):
        self.key = key if key is not None else api_key()
        if not self.key:
            raise OpenAIError("OpenAI API 키가 없어요 — PC에서 tutorkit ai key --openai → tutorkit web secret → "
                              "fly deploy (키는 채팅 · 저장소 · 명령어에 적지 않기)")
        self.base = (base or _base()).rstrip("/")
        self.timeout, self.retries, self.sleep = timeout, retries, sleep

    def _call(self, method: str, path: str, body: dict | None = None, model: str = "") -> dict:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Authorization": f"Bearer {self.key}", "accept": "application/json"}
        if data is not None:
            headers["content-type"] = "application/json"
        for attempt in range(self.retries + 1):
            req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:      # noqa: S310 — https 주소만 (_base)
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                payload = e.read()
                if (e.code in (429, 500, 502, 503, 504) and attempt < self.retries
                        and b"insufficient_quota" not in payload):
                    try:
                        wait = float(e.headers.get("retry-after") or 0)
                    except ValueError:
                        wait = 0.0
                    self.sleep(min(60.0, wait or 3.0 * 2 ** attempt))
                    continue
                raise OpenAIError(_message(e.code, payload, model), e.code) from None
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt < self.retries:
                    self.sleep(min(60.0, 3.0 * 2 ** attempt))
                    continue
                raise OpenAIError(f"OpenAI API에 연결하지 못했어요 ({getattr(e, 'reason', e)})") from None
            except ValueError as e:
                raise OpenAIError(f"OpenAI API 응답을 읽지 못했어요 ({e})") from None
        raise OpenAIError("OpenAI API 요청 실패")

    def models(self) -> list[str]:
        data = self._call("GET", "/v1/models")
        return [m.get("id", "") for m in data.get("data") or [] if isinstance(m, dict)]

    def message(self, *, model: str, system: list[dict], messages: list[dict],
                max_tokens: int = 32000) -> tuple[str, dict, str]:
        data = self._call("POST", "/v1/responses", to_request(model, system, messages, max_tokens), model=model)
        return from_response(data)
