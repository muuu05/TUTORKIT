"""S2xx — 기출 원문 대조 (전사 오류 잡기)."""

from __future__ import annotations

import re

from .. import markup
from . import Finding, Scope, Severity, rule

_QUOTES = (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'), ("―", "-"), ("—", "-"), ("–", "-"))


def normalize(t: str) -> str:
    """PDF 추출 특유의 차이를 지운다: 소프트 하이픈, 둥근 따옴표, 줄바꿈 대시, 선지 기호, 밑줄 표지."""
    t = t.replace("­", "-")
    for a, b in _QUOTES:
        t = t.replace(a, b)
    t = re.sub(r"\s*-\s*", "-", t)
    t = re.sub(r"[①②③④⑤]", "", t)
    t = re.sub(r"\((?:[a-e])\)", "", t)
    t = re.sub(r"\s+", " ", t)
    return t.lower().strip()


def fragments(en: str, min_len: int = 4) -> list[str]:
    """정답 반영(<<..>>) 부분을 뺀 영어 조각들 (정규화)."""
    out, buf = [], []

    def walk(nodes):
        for nd in nodes:
            if nd.kind == markup.FIX:
                out.append("".join(buf))
                buf.clear()
            elif nd.kind == markup.TEXT:
                buf.append(nd.text)
            else:
                walk(nd.children)

    walk(markup.parse(en))
    out.append("".join(buf))
    frags = [normalize(f).strip(" .,") for f in out]
    return [f for f in frags if len(f) >= min_len]


@rule("S201", "완성 지문의 영어가 기출 원문과 글자 그대로 같음 (정답 반영 부분 제외)",
      severity=Severity.ERROR, scope=Scope.SOURCE,
      principle="원문은 손대지 않는다 — 전사 오류는 학생에게 그대로 전달된다")
def transcription(L, ctx):
    if ctx.sources is None:
        return
    p = L.passage
    raw = ctx.sources.get(f"{p.exam_short}|{p.no}")
    if raw is None:
        yield Finding("기출 원문 없음 — 대조 생략", hint="extract 결과 JSON을 --source로 지정")
        return
    original = normalize(raw.replace("\n", " "))
    sents = [en for en, _ in p.sents] + ([p.sumline[0]] if p.sumline else [])
    for si, en in enumerate(sents, 1):
        try:
            frags = fragments(en)
        except markup.MarkupError:
            continue
        for f in frags:
            if f not in original:
                yield Finding(f"{si}번 문장 조각이 원문에 없음: '{f[:80]}'")


def normalize_ko(t: str) -> str:
    """해석 대조용 — 마크업 기호 · 띄어쓰기 · 따옴표 · 줄임표 모양 차이를 지운다 (PDF 줄바꿈으로 띄어쓰기가 흔들림)."""
    for a, b in (*_QUOTES, ("…", "..."), ("∼", "~"), ("〜", "~"), ("·", "·")):
        t = t.replace(a, b)
    t = re.sub(r"\[\[\d+\||\]\]|<<|>>|`", "", t)
    return re.sub(r"\s+", "", t)


@rule("S202", "해석이 해설지 [해석]과 글자 그대로 같음 (띄어쓰기 · 따옴표 모양 제외)",
      severity=Severity.WARN, scope=Scope.SOURCE,
      principle="해석은 해설지 원본 그대로 — 다듬거나 새로 쓰지 않는다 (CLAUDE.md 4). 해설지를 함께 뽑았을 때만 대조")
def translation_verbatim(L, ctx):
    if ctx.sources is None:
        return
    p = L.passage
    raw = ctx.sources.get(f"{p.exam_short}|{p.no}|ko")
    if not raw:
        return
    whole = normalize_ko(raw)
    pairs = list(p.sents) + ([p.sumline] if p.sumline else [])
    for si, (_, ko) in enumerate(pairs, 1):
        k = normalize_ko(ko or "")
        if k and k not in whole:
            where = "요약문" if p.sumline and si == len(pairs) else f"{si}번 문장"
            yield Finding(f"{where} 해석이 해설지 [해석]에 없음: '{(ko or '')[:60]}'",
                          hint="해설지 [해석]에서 그 문장 부분을 글자 그대로 잘라 쓴다")
