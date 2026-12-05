"""단원 워크북 렌더러 — 학생용 / 교사용 답지(정답 · 이유만 — dev56, 선생님 2026-12-05). workbook.Unit → PDF."""

from __future__ import annotations

from .. import workbook as WB
from . import Rendered, css, env, render

CIRCLED = ("①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧", "⑨")


def _split_blanks(line: str) -> list[dict]:
    out, last = [], 0
    for m in WB._BLANK.finditer(line):
        if m.start() > last:
            out.append({"blank": False, "text": line[last:m.start()]})
        out.append({"blank": True, "text": m.group(1)})
        last = m.end()
    if last < len(line):
        out.append({"blank": False, "text": line[last:]})
    return out


def _columns(items: list, n_cols: int = 2) -> list[list]:
    """왼쪽 열을 먼저 채우고 오른쪽 열 (보내 준 워크북처럼 위에서 아래로)."""
    rows = (len(items) + n_cols - 1) // n_cols
    cols = [items[i * rows:(i + 1) * rows] for i in range(n_cols)]
    return [[c[r] if r < len(c) else None for c in cols] for r in range(rows)]


def html(u: WB.Unit, teacher: bool) -> str:
    kinds: list[str] = []
    for q in u.questions:
        if q.kind not in kinds:
            kinds.append(q.kind)
    ko_words = [w for w in u.words if w.ko_test]
    name = "workbook_key.html.j2" if teacher else "workbook.html.j2"     # 교사용은 답지만
    return env().get_template(name).render(
        **_tables_ctx(u), u=u, teacher=teacher, circled=CIRCLED, roles=WB.ROLES, parts=WB.pick_parts,
        split_blanks=_split_blanks,
        words_rows=_columns(u.words), ko_words=ko_words, ko_rows=_columns(ko_words), qkinds=" · ".join(kinds))


def _tables_ctx(u: WB.Unit) -> dict:
    groups = []
    for sec in u.sections:
        ws = [w for w in u.words if w.sec == sec.key]
        if ws:
            groups.append({"name": sec.key if not sec.title or sec.key == sec.title else f"{sec.key} {sec.title}",
                           "words": sorted(ws, key=lambda w: w.s)})
    return {"vocab_groups": groups if any(w.note for w in u.words) else [], "phrase_rows": _columns(u.phrases)}


class AnalysisProblem(ValueError):
    """지문 분석 판을 만들 수 없음 (본문이 없는 섹션 등) — 화면에 보여 줄 한국어."""


def analysis_html(u: WB.Unit) -> str:
    """지문 분석 수업용 판 — 섹션마다 완성 지문 · 문장별 원문/해석(밑줄 ❶) · 구문 분석. 본문이 있어야 한다."""
    no_text = [s.key for s in u.sections if len(s.text) != s.sents]
    if no_text:
        raise AnalysisProblem("교과서 본문이 없는 섹션이 있어요: " + ", ".join(no_text)
                              + " — [교과서 본문 올리기]로 본문을 먼저 넣어 주세요")
    secs = []
    for s in u.sections:
        picks = sorted(s.grammar, key=lambda g: g.s)
        by_s: dict[int, list[tuple[int, str]]] = {}
        for n, g in enumerate(picks, 1):
            by_s.setdefault(g.s, []).append((n, WB.underline_of(g)))
        lines = []
        for i, sent in enumerate(s.text, 1):
            lines.append({"no": i, "plain": sent, "parts": WB.mark_spans(sent, by_s.get(i, [])),
                          "trans": s.trans[i - 1] if i - 1 < len(s.trans) else ""})
        paras = [[lines[i - 1] for i in grp] for grp in s.paragraphs()]
        secs.append({"s": s, "lines": lines, "paras": paras, "simple": not (s.gist or s.flow or s.points)})
    return env().get_template("analysis.html.j2").render(u=u, secs=secs, teacher=False, **_tables_ctx(u))


def render_analysis(u: WB.Unit) -> Rendered:
    return render("analysis", "student", analysis_html(u), css("workbook.css"), units=[s.key for s in u.sections])


def render_unit(u: WB.Unit, teacher: bool) -> Rendered:
    return render("workbook", "teacher" if teacher else "student", html(u, teacher), css("workbook.css"),
                  units=[s.key for s in u.sections])
