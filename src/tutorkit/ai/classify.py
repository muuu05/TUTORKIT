"""기출 경향 분류 — Claude API가 문항마다 독해 유형 · 어법 영역을 붙인다 (trends.py가 센다).

    passage(client, model, Passage)       서버에 올린 지문 하나 → {"type", "grammar"}
    paper(client, model, pdf, label)      내신 시험지 PDF 하나 → [{"no", "type", "form", "grammar"}, …]

원칙
  * 이름은 정해 둔 목록(trends.TYPES · trends.GRAMMAR)에서만 — 목록에 없는 이름은 버리고, 유형을 못 고르면 '기타'.
  * 시험지는 PDF를 그대로 보낸다(문서 블록) — Claude가 글자와 쪽 그림을 함께 읽어서 스캔본도 대개 읽힌다.
  * 문항 글 · 지문 글은 저장하지 않는다 — 결과는 번호 · 유형 · 형식 · 어법 영역뿐.
  * 비용은 응답의 토큰 수 × 공식 요금(claude.cost_usd). 기본 모델은 가장 싼 Haiku (CLAUDE.md).
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from pathlib import Path

from .. import trends as T
from ..model import Passage
from . import claude as C

MARK = "TUTORKIT-CLASSIFY"          # 가짜 서버(시험)가 분류 요청을 알아보는 표지
MAX_PAGES = 40
EST_PASSAGE = C.extend_est({"claude-haiku-5-5": 0.003, "claude-sonnet-5-5": 0.05, "claude-opus-5-5": 0.10})
EST_PAPER = C.extend_est({"claude-haiku-5-5": 0.02, "claude-sonnet-5-5": 0.35, "claude-opus-5-5": 0.70})


class ClassifyError(ValueError):
    """답을 읽지 못함 — 화면에 보여 줄 한국어."""


@dataclass
class Got:
    items: list[dict] = field(default_factory=list)
    exam: str = ""
    usage: dict = field(default_factory=dict)
    usd: float = 0.0


def _names() -> str:
    types = "\n".join(f"- {t}" for t in T.TYPES)
    grammar = "\n".join(f"- {g}" for g in T.GRAMMAR)
    return f"독해 유형 (하나만):\n{types}\n\n어법 영역 (여러 개 가능):\n{grammar}"


SYSTEM = f"""{MARK}
당신은 한국 고등학교 영어 시험 문항을 분류하는 도우미입니다. 문항마다 아래 목록의 이름만 써서 분류합니다.

{_names()}

규칙
- 독해 유형은 그 문항이 묻는 것으로 고릅니다 (예: '밑줄 친 부분 중 어법상 틀린 것' → 어법, '글의 순서' → 글의 순서).
  목록에 꼭 맞는 것이 없으면 '기타'. 서술형(영작 · 어법 고치기 · 요약 서술 등)은 '서술형'.
- 어법 영역은 그 문항이 실제로 묻는 어법만 적습니다 — 어법 문항이면 밑줄 · 네모 · 고칠 곳마다,
  서술형이면 조건에 든 어법.
  어법을 묻지 않는 문항은 빈 목록. 목록에 없는 어법이면 '어법(기타)'.
- 지어내지 않습니다. 읽을 수 없는 문항은 건너뜁니다.
- 답은 JSON 하나만. 설명 · 코드 블록 밖 글은 쓰지 않습니다.
"""


def _parse(text: str) -> dict:
    t = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if m:
        t = m.group(1)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise ClassifyError("Claude의 답에서 JSON을 찾지 못했어요")
    try:
        obj = C.loads_lenient(t[a:b + 1])
    except ValueError as e:
        raise ClassifyError(f"Claude의 답을 읽지 못했어요 ({e})") from e
    if not isinstance(obj, dict):
        raise ClassifyError("Claude의 답이 JSON 객체가 아니에요")
    return obj


def clean_item(raw: dict, default_type: str = "기타") -> dict | None:
    """답의 한 줄 → {"no", "type", "form", "grammar"} (이름은 목록에 있는 것만). 번호가 이상하면 None."""
    if not isinstance(raw, dict):
        return None
    try:
        no = int(raw.get("no") or 0)
    except (TypeError, ValueError):
        no = 0
    qtype = T.clean_type(str(raw.get("type") or "")) or default_type
    form = raw.get("form") if raw.get("form") in T.FORMS else ("서술형" if qtype == "서술형" else "객관식")
    grammar = T.clean_grammar(raw.get("grammar") or [])
    if qtype == "어법" and not grammar:
        grammar = ["어법(기타)"]
    return {"no": no, "type": qtype, "form": form, "grammar": grammar}


def _plain(en: str) -> str:
    """번호표 · 정답 반영 표시를 뗀 영어 문장."""
    return re.sub(r"<<|>>", "", re.sub(r"\[\[\d+\|([^\]]*)\]\]", r"\1", en))


def passage_task(p: Passage) -> str:
    sents = "\n".join(f"{i}. {_plain(en)}" for i, (en, _) in enumerate(p.sents, 1))
    points = "\n".join(f"- [{pt.kind}] {pt.s}번 문장 `{pt.target}` — {pt.why}" for pt in p.points) or "(없음)"
    return (f"아래는 기출 문항 하나의 지문 데이터입니다. 이 문항을 분류하세요.\n\n"
            f"시험: {p.exam_short} {p.no}번\n원래 유형(데이터에 적힌 것): {p.type}\n\n지문:\n{sents}\n\n"
            f"선생님이 정리한 출제 포인트(수업용 — 원래 문항이 묻는 것과 다를 수 있음):\n{points}\n\n"
            '답 형식: {"type": "독해 유형", "grammar": ["원래 문항이 묻는 어법 영역", …]}\n'
            "grammar는 원래 문항이 어법 문항일 때만 채웁니다.")


def passage(client: C.ClaudeClient, model: str, p: Passage) -> Got:
    text, usage, _ = client.message(model=model, system=[{"type": "text", "text": SYSTEM}],
                                    messages=[{"role": "user", "content": [{"type": "text",
                                                                            "text": passage_task(p)}]}],
                                    max_tokens=8000)
    got = Got(usage=usage, usd=C.cost_usd(model, usage))
    obj = _parse(text)
    item = clean_item({**obj, "no": p.no}, default_type=T.type_hint(p.type))
    got.items = [item] if item else []
    return got


def page_count(pdf: str | Path) -> int:
    import pdfplumber

    with pdfplumber.open(str(pdf)) as f:
        return len(f.pages)


def paper_task(label: str) -> str:
    return (f"첨부한 PDF는 한국 고등학교 영어 내신 시험지입니다 ({label}). 문항마다 분류하세요.\n"
            "문항 번호는 시험지에 적힌 번호 그대로. 듣기 문항 · 읽을 수 없는 문항은 빼세요.\n\n"
            '답 형식: {"exam": "시험지에 적힌 시험 이름(없으면 빈 글)", "items": [{"no": 1, "type": "독해 유형", '
            '"form": "객관식 또는 서술형", "grammar": ["어법 영역", …]}, …]}')


def paper(client: C.ClaudeClient, model: str, pdf: str | Path, label: str) -> Got:
    raw = Path(pdf).read_bytes()
    doc = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                          "data": base64.standard_b64encode(raw).decode("ascii")}}
    text, usage, stop = client.message(model=model, system=[{"type": "text", "text": SYSTEM}],
                                       messages=[{"role": "user", "content": [doc, {"type": "text",
                                                                                     "text": paper_task(label)}]}],
                                       max_tokens=24000)
    got = Got(usage=usage, usd=C.cost_usd(model, usage))
    obj = _parse(text)
    seen: set[int] = set()
    for r in obj.get("items") or []:
        it = clean_item(r)
        if it and it["no"] > 0 and it["no"] not in seen:
            seen.add(it["no"])
            got.items.append(it)
    if not got.items:
        why = " (답이 길어 잘렸어요 — 좋은 모델로 다시)" if stop == "max_tokens" else ""
        raise ClassifyError("시험지에서 문항을 하나도 분류하지 못했어요" + why)
    got.items.sort(key=lambda x: x["no"])
    got.exam = " ".join(str(obj.get("exam") or "").split())[:60]
    return got
