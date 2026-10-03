"""원문 문장에서 출제 포인트(정답 선택지)의 정확한 위치를 찾고, 지문을 조각(Run)으로 만든다."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .. import markup
from ..model import Passage, Point, parse_forms
from .model import Paragraph, Run


@dataclass(frozen=True)
class Located:
    point: Point
    s: int                  # 문장 번호
    start: int              # 순수 텍스트 안 [start, end)
    end: int
    right: str
    wrongs: tuple[str, ...]

    @property
    def key(self) -> tuple[int, int]:
        return (self.s, self.start)


def _bounded(text: str, i: int, j: int) -> bool:
    """단어 중간이 아닌지 (앞뒤가 글자로 이어지지 않음)."""
    left_ok = i == 0 or not (text[i - 1].isalnum() and text[i].isalnum())
    right_ok = j == len(text) or not (text[j].isalnum() and text[j - 1].isalnum())
    return left_ok and right_ok


def _occurrences(text: str, sub: str) -> list[int]:
    out, i = [], text.find(sub)
    while i >= 0:
        if _bounded(text, i, i + len(sub)):
            out.append(i)
        i = text.find(sub, i + 1)
    return out


_GROUPS = re.compile(r"\[\s*([^\[\]]*?/[^\[\]]*?)\s*\]")


def _form_plain(s: str) -> str:
    """출제 형태 조각에서 '[ {정답} / 오답 ]'을 정답으로 바꾼 글."""
    def rep(m):
        parts = [p.strip() for p in m.group(1).split("/")]
        right = next((p[1:-1] for p in parts if p.startswith("{") and p.endswith("}")), parts[0])
        return right

    return " ".join(_GROUPS.sub(rep, s).replace("{", "").replace("}", "").split())


def _squash(s: str) -> str:
    return " ".join(s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').split()).lower()


def _common_suffix(a: str, b: str) -> int:
    n = 0
    while n < min(len(a), len(b)) and a[-1 - n] == b[-1 - n]:
        n += 1
    return n


def _common_prefix(a: str, b: str) -> int:
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n


def locate(passage: Passage, point: Point, tag_no: int | None = None) -> Located | None:
    """포인트의 정답 선택지가 문장 어디에 있는지. 확실하지 않으면 None (생성기가 건너뜀)."""
    o = point.options
    if o is None or not 1 <= point.s <= len(passage.sents):
        return None
    try:
        sp = markup.spans(passage.en(point.s))
    except markup.MarkupError:
        return None
    text = sp.text
    occ = _occurrences(text, o.right)
    if not occ:
        return None
    if tag_no is not None and tag_no in sp.tags:
        a, b = sp.tags[tag_no]
        inside = [i for i in occ if a <= i and i + len(o.right) <= b]
        if inside:
            occ = inside
    if len(occ) > 1:
        before, after = _squash(_form_plain(o.before)), _squash(_form_plain(o.after))
        def score(i: int) -> int:
            tail = _squash(text[i + len(o.right):])
            return _common_suffix(_squash(text[:i]), before) + _common_prefix(tail, after)

        scored = [(score(i), i) for i in occ]
        scored.sort(reverse=True)
        if scored[0][0] == scored[1][0]:
            return None
        occ = [scored[0][1]]
    i = occ[0]
    return Located(point, point.s, i, i + len(o.right), o.right, o.wrongs)


def candidates(passage: Passage, kinds: set[str]) -> list[Located]:
    """변형에 쓸 수 있는 포인트 (03 포인트 + 변형 전용), 위치 순, 겹치는 것은 앞의 것만."""
    found: list[Located] = []
    for n, pt in enumerate(passage.points, 1):
        if pt.kind in kinds and len(parse_forms(pt.form)) >= 1:
            loc = locate(passage, pt, tag_no=n)
            if loc:
                found.append(loc)
    for pt in passage.variants.extra_points:
        if pt.kind in kinds:
            loc = locate(passage, pt)
            if loc:
                found.append(loc)
    found.sort(key=lambda x: x.key)
    out: list[Located] = []
    for loc in found:
        if out and out[-1].s == loc.s and loc.start < out[-1].end:
            continue
        out.append(loc)
    return out


# ---------------------------------------------------------------------------
# 지문 → 조각
# ---------------------------------------------------------------------------
Edit = tuple[int, int, Run]


def _merge(runs: list[Run]) -> list[Run]:
    out: list[Run] = []
    for r in runs:
        if r.kind == "text" and out and out[-1].kind == "text":
            out[-1] = Run(kind="text", text=out[-1].text + r.text)
        elif r.kind != "text" or r.text:
            out.append(r)
    return out


def sentence_runs(text: str, edits: list[Edit]) -> list[Run]:
    runs, pos = [], 0
    for a, b, run in sorted(edits, key=lambda e: e[0]):
        if a < pos:
            raise ValueError("겹치는 편집")
        runs.append(Run(kind="text", text=text[pos:a]))
        runs.append(run)
        pos = b
    runs.append(Run(kind="text", text=text[pos:]))
    return _merge(runs)


def passage_runs(passage: Passage, sentences: list[int], edits: dict[int, list[Edit]] | None = None,
                 after: dict[int, list[Run]] | None = None, use_para: bool = True,
                 label: str = "") -> list[Paragraph]:
    """문장 번호 목록을 문단(Paragraph)들로. after[s]는 s번 문장 뒤에 끼울 조각 (삽입 위치 등)."""
    edits, after = edits or {}, after or {}
    paras = [Paragraph(label=label)]
    for k, s in enumerate(sentences):
        if use_para and k > 0 and s in passage.para:
            paras.append(Paragraph())
        runs = paras[-1].runs
        if runs:
            runs.append(Run(kind="text", text=" "))
        runs += sentence_runs(passage.en_plain(s), edits.get(s, []))
        for extra in after.get(s, []):
            runs += [Run(kind="text", text=" "), extra]
    for p in paras:
        p.runs = _merge(p.runs)
    return paras
