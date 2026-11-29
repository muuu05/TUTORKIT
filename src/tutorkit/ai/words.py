"""단어 뜻 · 예문 채우기 (Claude API) — 2.0.0.dev25.

    fill(client, model, words)   [{"id", "word", "need_ex"}] → {id: {"pos", "meaning", "ex_en", "ex_ko"}}

원칙
  * 뜻은 고등학교 · 수능에서 자주 쓰는 뜻을 먼저, 짧게 (쉼표로 2~3개). 모르는 단어는 비워 둔다 — 지어내지 않는다.
  * 예문은 올린 지문에서 문맥 문장을 못 찾은 단어만 (need_ex) — 짧은 새 문장 + 해석. 화면에 '예문(작성)'으로 구분한다.
  * 선생님이 목록 화면에서 고칠 수 있다. 기본 모델은 가장 싼 Haiku (CLAUDE.md).
"""

from __future__ import annotations

import json
import re

from . import claude as C

MARK = "TUTORKIT-WORDS"
BATCH = 60
EST_WORD = C.extend_est({"claude-haiku-5-5": 0.0004, "claude-sonnet-5-5": 0.006, "claude-opus-5-5": 0.012})

SYSTEM = f"""{MARK}
당신은 한국 고등학생의 수능 영어 단어장을 만드는 도우미입니다. 단어마다 품사와 한국어 뜻을 씁니다.

규칙
- 뜻은 수능 · 모의고사 지문에서 가장 자주 쓰이는 뜻부터 쉼표로 1~3개, 짧게 (예: "제공하다, 공급하다").
- pos는 하나: 동사 · 명사 · 형용사 · 부사 · 전치사 · 접속사 · 구 중에서 (여러 품사면 가장 흔한 것).
- need_ex가 true인 단어만 예문을 씁니다: 고등학생 수준의 짧은 영어 문장(8~16단어,
  그 단어를 그대로 또는 활용형으로 포함) + 자연스러운 해석.
  need_ex가 false면 ex_en · ex_ko는 빈 글.
- 확실하지 않은 단어(철자가 이상하거나 모르는 단어)는 meaning을 빈 글로 — 지어내지 않습니다.
- 답은 JSON 하나만: {{"words": [{{"id": 1, "pos": "동사", "meaning": "…", "ex_en": "…", "ex_ko": "…"}}, …]}}
"""


class WordsError(ValueError):
    """화면에 보여 줄 한국어."""


def _parse(text: str) -> list[dict]:
    t = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if m:
        t = m.group(1)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise WordsError("Claude의 답에서 JSON을 찾지 못했어요")
    try:
        obj = C.loads_lenient(t[a:b + 1])
    except ValueError as e:
        raise WordsError(f"Claude의 답을 읽지 못했어요 ({e})") from e
    return [w for w in (obj.get("words") or []) if isinstance(w, dict)]


def fill(client: C.ClaudeClient, model: str, items: list[dict], progress=lambda m: None) -> tuple[dict, dict, float]:
    """→ ({단어 ID: 채울 값}, usage 합, 달러)."""
    out: dict[int, dict] = {}
    usage: dict = {}
    usd = 0.0
    system = [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}]
    for start in range(0, len(items), BATCH):
        chunk = items[start:start + BATCH]
        progress(f"뜻 · 예문 쓰는 중 {start + len(chunk)}/{len(items)}")
        task = "아래 단어들:\n" + "\n".join(json.dumps({"id": w["id"], "word": w["word"], "need_ex": w["need_ex"]},
                                                     ensure_ascii=False) for w in chunk)
        text, u, _ = client.message(model=model, system=system,
                                    messages=[{"role": "user", "content": [{"type": "text", "text": task}]}],
                                    max_tokens=16000)
        C.add_usage(usage, u)
        usd = round(usd + C.cost_usd(model, u), 4)
        want = {w["id"]: w for w in chunk}
        for r in _parse(text):
            try:
                wid = int(r.get("id"))
            except (TypeError, ValueError):
                continue
            if wid not in want:
                continue
            meaning = " ".join(str(r.get("meaning") or "").split())[:120]
            ex_en = " ".join(str(r.get("ex_en") or "").split())[:240] if want[wid]["need_ex"] else ""
            ex_ko = " ".join(str(r.get("ex_ko") or "").split())[:240] if ex_en else ""
            out[wid] = {"pos": " ".join(str(r.get("pos") or "").split())[:10], "meaning": meaning,
                        "ex_en": ex_en, "ex_ko": ex_ko}
    return out, usage, usd


def estimate(n: int, model: str) -> float:
    return round(n * EST_WORD.get(model, max(EST_WORD.values())), 3)
