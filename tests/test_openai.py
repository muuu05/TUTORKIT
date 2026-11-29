"""OpenAI(GPT)도 골라 쓰기 (2.0.0.dev50, 선생님 2026-11-29: 상황에 따라 Claude · GPT를 내가 지정)."""

from __future__ import annotations

import base64
import json

import pytest

from tutorkit.ai import claude as C
from tutorkit.ai import openai_api as O


def test_models_registry_and_estimates():
    assert C.provider_of("gpt-6.2-sol") == "openai" and C.provider_of("claude-haiku-5-5") == "claude"
    assert C.DEFAULT_MODEL == "claude-haiku-5-5"                          # 기본은 그대로 (싼 Claude)
    from tutorkit.ai import craft, textbook
    from tutorkit.web import imports

    for table in (craft.EST_Q, textbook.EST_WRITE, imports.EST_PER_UNIT):
        assert set(C.MODELS) <= set(table)                               # 화면의 '대략 비용'이 빠지지 않게
    assert craft.EST_Q["gpt-6.2-astra"] == pytest.approx(craft.EST_Q["claude-opus-5-5"] * 2)
    # 비용: 캐시 읽은 입력은 싸게
    usd = C.cost_usd("gpt-6.2-sol", {"input_tokens": 1_000_000, "output_tokens": 1_000_000,
                                     "cache_read_input_tokens": 1_000_000})
    assert usd == pytest.approx(2.0 + 10.0 + 0.10)
    assert imports.stronger("gpt-6-luna") == "gpt-6.2-sol" and imports.stronger("claude-opus-5-5") == "claude-opus-5-5"


def test_request_shape():
    png = base64.b64encode(b"\x89PNG").decode()
    img = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": png}}
    msgs = [{"role": "user", "content": [{"type": "text", "text": "써 주세요"}, img]},
            {"role": "assistant", "content": [{"type": "text", "text": "{}"}]},
            {"role": "user", "content": [{"type": "text", "text": "   "}]}]          # 빈 글은 보내지 않음
    system = [{"type": "text", "text": "지침", "cache_control": {"type": "ephemeral"}}]
    body = O.to_request("gpt-6.2-sol", system, msgs, 24000)
    assert body["instructions"] == "지침" and body["max_output_tokens"] == 24000
    assert body["reasoning"] == {"effort": "medium"}
    assert [i["role"] for i in body["input"]] == ["user", "assistant"]
    assert body["input"][0]["content"][1] == {"type": "input_image", "image_url": f"data:image/png;base64,{png}"}
    assert body["input"][1]["content"][0]["type"] == "output_text"


def test_pdf_becomes_page_images():
    weasy = pytest.importorskip("weasyprint")
    pytest.importorskip("pypdfium2")
    pdf = weasy.HTML(string="<p>page one</p><p style='page-break-before:always'>two</p>").write_pdf()
    content = O._content([{"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                           "data": base64.b64encode(pdf).decode()}}], "user")
    assert len(content) == 2 and all(c["image_url"].startswith("data:image/png;base64,") for c in content)


def test_response_to_text_usage_stop():
    parts = [{"type": "output_text", "text": '{"a": '}, {"type": "output_text", "text": "1}"}]
    data = {"status": "completed", "output": [{"type": "reasoning", "summary": []},
                                              {"type": "message", "content": parts}],
        "usage": {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 400}, "output_tokens": 300}}
    text, usage, stop = O.from_response(data)
    assert json.loads(text) == {"a": 1} and stop == "end_turn"
    assert usage == {"input_tokens": 600, "output_tokens": 300, "cache_creation_input_tokens": 0,
                     "cache_read_input_tokens": 400}
    cut = O.from_response({"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
                           "output": [], "usage": {}})
    assert cut[2] == "max_tokens"


def test_router_sends_each_model_to_its_company():
    got = []

    class Fake:
        def __init__(self, name):
            self.name = name

        def message(self, *, model, system, messages, max_tokens):
            got.append((self.name, model))
            return "ok", {}, "end_turn"

    r = C.AIClient(claude=Fake("claude"), openai=Fake("openai"))
    r.message(model="claude-sonnet-5-5", system=[], messages=[])
    r.message(model="gpt-6-luna", system=[], messages=[])
    assert got == [("claude", "claude-sonnet-5-5"), ("openai", "gpt-6-luna")]


def test_errors_are_korean_and_caught_like_claude(monkeypatch):
    monkeypatch.delenv(O.KEY_ENV, raising=False)
    monkeypatch.setattr(O, "api_key", lambda: "")
    with pytest.raises(C.ClaudeError, match="OpenAI API 키가 없어요"):
        C.AIClient().message(model="gpt-6-luna", system=[], messages=[])
    assert "크레딧" in O._message(429, b'{"error": {"code": "insufficient_quota", "message": "quota"}}')
    assert "키가 맞지 않아요" in O._message(401, b'{"error": {"message": "bad"}}')


def test_ready_models_follow_keys(monkeypatch):
    monkeypatch.setattr(C, "api_key", lambda: "")
    monkeypatch.setattr(O, "api_key", lambda: "sk-test")
    assert set(C.ready_models()) == set(O.MODELS)
    monkeypatch.setattr(C, "api_key", lambda: "k")
    assert set(C.ready_models()) == set(C.MODELS)
