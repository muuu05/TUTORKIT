"""단원 워크북 렌더러 — 학생용 / 교사용(정답 · 이유를 채워서). workbook.Unit → PDF."""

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
    return env().get_template("workbook.html.j2").render(
        u=u, teacher=teacher, circled=CIRCLED, roles=WB.ROLES, parts=WB.pick_parts, split_blanks=_split_blanks,
        words_rows=_columns(u.words), ko_words=ko_words, ko_rows=_columns(ko_words), qkinds=" · ".join(kinds))


def render_unit(u: WB.Unit, teacher: bool) -> Rendered:
    return render("workbook", "teacher" if teacher else "student", html(u, teacher), css("workbook.css"),
                  units=[s.key for s in u.sections])
