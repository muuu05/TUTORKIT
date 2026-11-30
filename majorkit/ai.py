"""AI 대본 작성 — Claude Messages API (표준 라이브러리만). 키는 환경 변수 ANTHROPIC_API_KEY로만.

흐름: plan(전체 슬라이드 글 → 제목 · 도입 · 챕터 묶음 · 마무리) → 묶음마다 write(그 슬라이드의 글 + 그림 → 챕터들).
검사(build.check)에 걸리면 걸린 곳을 돌려주고 한 번 고쳐 쓰게 한다. 쓴 토큰은 달러로 바꿔 한 달 상한에 센다.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import build

API = "https://api.anthropic.com/v1/messages"
# 달러 / 100만 토큰 (입력, 출력) — tutorkit과 같은 표 (2026-11 확인분). 바뀌면 여기를 고친다.
MODELS = {"claude-haiku-5-5": ("Haiku 5.5 — 가장 쌈", 0.10, 0.50), "claude-sonnet-5-5": ("Sonnet 5.5 — 권장", 2.0, 10.0),
          "claude-opus-5-5": ("Opus 5.5 — 가장 좋음", 4.0, 20.0)}
DEFAULT_MODEL = "claude-sonnet-5-5"
CHUNK = 5           # 한 번에 쓰는 슬라이드 수
GUIDE = (Path(__file__).parent / "guide.md").read_text(encoding="utf-8")


class AIError(RuntimeError):
    pass


def fake() -> bool:
    return os.environ.get("MAJORKIT_FAKE") == "1"


def key_ready() -> bool:
    return fake() or bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def cost(model: str, usage: dict) -> float:
    _, pin, pout = MODELS.get(model, MODELS[DEFAULT_MODEL])
    return (usage.get("input_tokens", 0) * pin + usage.get("output_tokens", 0) * pout) / 1e6


def _call(model: str, system: str, content: list, max_tokens: int = 16000) -> tuple[str, dict]:
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise AIError("Claude API 키가 없어요 — fly secrets set ANTHROPIC_API_KEY (키는 채팅 · 저장소에 적지 않기)")
    body = json.dumps({"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": content}]}).encode()
    for attempt in range(4):
        req = urllib.request.Request(API, data=body, method="POST", headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:      # noqa: S310 — 고정된 https 주소
                data = json.loads(r.read().decode())
            return "".join(c.get("text", "") for c in data.get("content", []) if c.get("type") == "text"), data.get("usage") or {}
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")[:300]
            if e.code in (429, 500, 502, 503, 529) and attempt < 3:
                time.sleep(4 * 2 ** attempt)
                continue
            if "credit" in msg.lower() or "billing" in msg.lower():
                raise AIError("Claude API 크레딧이 부족해요 — console.anthropic.com에서 충전해 주세요") from None
            raise AIError(f"Claude API 오류 {e.code}: {msg}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < 3:
                time.sleep(4 * 2 ** attempt)
                continue
            raise AIError(f"Claude API에 연결하지 못했어요 ({e})") from None
    raise AIError("Claude API 요청 실패")


def _json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("JSON을 찾지 못함")
    return json.loads(m.group(0))


def plan(model: str, slides: list[dict], spend) -> dict:
    """→ {title, intro{say,tts,kicker,question,outline}, groups[[쪽…]…], outro{say,tts,items}}"""
    if fake():
        n = len(slides)
        return {"title": "견본 강의", "intro": {"say": "견본 강의를 시작할게요.", "question": "이게 왜 될까?", "outline": ["첫째", "둘째"]},
                "groups": [list(range(i, min(n, i + CHUNK))) for i in range(0, n, CHUNK)], "outro": {"say": "정리할게요.", "items": ["핵심 하나"]}}
    text = "\n\n".join(f"[{s['n']}쪽]\n{s['text'][:1500]}" for s in slides)
    sys = ("너는 대학 전공 강의 슬라이드로 인강을 기획한다. JSON 하나만 낸다: "
           '{"title":"강의 제목","intro":{"say":"도입 1~3문장(해요체)","tts":"읽을 글","kicker":"오늘의 주제","question":"강의 전체를 꿰는 질문 한 줄","outline":["순서 3~5개"]},'
           '"groups":[[1,2],[3,4,5]],"outro":{"say":"마무리 2~3문장","tts":"읽을 글","items":["핵심 3~5개"]}} '
           f"groups는 슬라이드 쪽 번호를 순서대로, 내용이 이어지는 것끼리 {CHUNK}쪽 이하로 묶는다 (모든 쪽이 한 번씩 들어가야 한다). 슬라이드에 없는 사실은 쓰지 않는다.")
    out, usage = _call(model, sys, [{"type": "text", "text": text}], 4000)
    spend(cost(model, usage))
    p = _json(out)
    nums = [s["n"] for s in slides]
    flat = [n for g in p.get("groups") or [] for n in g]
    if sorted(flat) != nums:                 # 묶음이 이상하면 순서대로 자른다
        p["groups"] = [nums[i:i + CHUNK] for i in range(0, len(nums), CHUNK)]
    p["groups"] = [[nums.index(n) for n in g] for g in p["groups"]]
    return p


def write(model: str, title: str, slides: list[dict], before: str, spend) -> list[dict]:
    """한 묶음의 슬라이드 → 챕터들. 검사에 걸리면 한 번 고쳐 쓰게 한다."""
    if fake():
        s = slides[0]
        return [{"slides": "-".join(str(x["n"]) for x in (slides[0], slides[-1])) if len(slides) > 1 else str(s["n"]), "title": f"{s['n']}쪽부터",
                 "beats": [{"say": f"{s['n']}쪽 내용을 설명할게요.", "scene": {"type": "pts", "title": "핵심", "items": ["하나", "`둘`"], "show": 1}},
                           {"say": "이어서 두 번째예요.", "scene": {"type": "pts", "title": "핵심", "items": ["하나", "`둘`"], "show": 2}},
                           {"quiz": {"q": "1 + 1은?", "o": ["1", "2", "3", "4"], "a": 1, "why": "둘이에요.", "ask": {"say": "문제예요."}, "reveal": {"say": "정답은 2예요."}}},
                           {"say": "칸으로 보면 이래요.", "scene": {"type": "grid", "title": "칸", "rows": [{"label": "buf", "cells": ["31", "00"], "kind": ["ok", "bad"]}], "verdict": {"ok": False, "text": "넘침"}}}],
                 "problems": [{"lv": 1, "q": "기본?", "o": ["가", "나", "다", "라"], "a": 0, "why": "가예요."}, {"lv": 4, "q": "공책에 풀기", "sol": "풀이"}]}]
    content = [{"type": "text", "text": f"강의: {title}\n앞에서 다룬 내용: {before or '(처음)'}\n\n아래 슬라이드들로 chapters를 써라."}]
    for s in slides:
        content.append({"type": "text", "text": f"[{s['n']}쪽 글]\n{s['text'][:4000]}"})
        if s.get("png"):
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": s["png"]}})
    out, usage = _call(model, GUIDE, content)
    spend(cost(model, usage))
    for attempt in range(2):
        try:
            chs = _json(out).get("chapters") or []
            errs = build.check({"title": title, "chapters": chs})
        except (ValueError, AttributeError) as e:
            chs, errs = [], [f"JSON 형식 오류: {e}"]
        if not errs:
            return chs
        if attempt == 1:
            raise AIError("AI가 쓴 대본이 검사를 통과하지 못했어요: " + " / ".join(errs[:4]))
        out, usage = _call(model, GUIDE, content + [{"type": "text", "text": "방금 낸 결과:\n" + out[:60000] + "\n\n검사에서 걸린 곳을 고쳐서 전체 JSON을 다시 내라:\n" + "\n".join(errs[:30])}])
        spend(cost(model, usage))
    return []
