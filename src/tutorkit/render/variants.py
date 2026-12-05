"""변형 문제 렌더러 — 학생용(문제만) / 교사용(문제 + 정답·해설).

    per_page=1  한 쪽에 한 문항 (기본)
    per_page=2  한 쪽에 두 문항 — 촘촘한 배치(@page compact), 문항을 이어서 (한 문항이 두 쪽에 걸치면 L407 오류)
    trial=True  시범 수업형 — 교사용에서 문제 바로 뒤에 풀이 쪽
"""

from __future__ import annotations

import re

from markupsafe import Markup, escape

from .. import markup
from ..variants.model import CIRCLED, QuestionSet
from . import Rendered, css, env, render


def stem(s: str) -> Markup:
    """발문: <<강조>>는 밑줄, 나머지는 그대로."""
    out = []
    for nd in markup.parse(s):
        if nd.kind == markup.FIX:
            out.append(f"<u>{escape(nd.plain())}</u>")
        else:
            out.append(str(escape(nd.plain())))
    return Markup("".join(out))


_HANGUL = re.compile(r"[가-힣]")


def html(qset: QuestionSet, teacher: bool, per_page: int = 1, trial: bool = False) -> str:
    e = env()
    e.filters.setdefault("stem", stem)
    e.tests.setdefault("hangul", lambda s: bool(_HANGUL.search(s or "")))
    return e.get_template("variants.html.j2").render(
        qset=qset, teacher=teacher, per_page=per_page, trial=trial, circled=CIRCLED,
        sources=len({q.source for q in qset.questions}))


def render_set(qset: QuestionSet, teacher: bool, per_page: int = 1, trial: bool = False) -> Rendered:
    return render("variants", "teacher" if teacher else "student",
                  html(qset, teacher, per_page, trial), css("variants.css"),
                  units=[f"{q.no}번 ({q.source} · {q.type_label})" for q in qset.questions])
