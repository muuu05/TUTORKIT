"""어휘 시험지 렌더러."""

from __future__ import annotations

import re

from markupsafe import Markup, escape

from ..vocab import CIRC
from . import Rendered, css, env, render


def vocab_stem(s: str) -> Markup:
    """문장: 빈칸 ___은 긴 밑줄로, <u>밑줄</u>만 HTML로 남기고 나머지는 모두 이스케이프."""
    out = str(escape(s))
    out = out.replace("&lt;u&gt;", "<u>").replace("&lt;/u&gt;", "</u>")
    out = re.sub(r"_{3,}", "<span style='letter-spacing:2px'>__________</span>", out, count=1)
    return Markup(out)


def html(test: dict) -> str:
    e = env()
    e.filters.setdefault("vocab_stem", vocab_stem)
    allq = test["blank"] + test["synonym"]
    return e.get_template("vocab.html.j2").render(
        t=test, r=test.get("round", 1), nb=len(test["blank"]), ns=len(test["synonym"]),
        allq=allq, circ=CIRC)


def render_test(test: dict) -> Rendered:
    return render("vocab", "teacher", html(test), css("vocab.css"), units=[test.get("range_label", "")])
