"""내신 대비 지문 분석 자료 — 학생용/교사용 렌더러.

1쪽 자동 맞춤: 완성 지문 + 핵심 정리가 1쪽을 넘치면
  ① normal → ② tight (지문 줄 간격만 1.95) → ③ sum02 (핵심 정리를 2쪽 위로) 순서로 시도한다.
03 자동 맞춤(2.0.0.dev41): 출제 포인트(03)가 한 쪽을 넘치면 03의 여백 · 줄 간격만 조금 줄인다(pts_tight).
측정은 교사용(정답 줄이 있어 더 긴 쪽)으로 한다.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..model import Passage
from . import Rendered, css, env, page_of, render

MODES = ("normal", "tight", "sum02")
TIGHT_LINE_HEIGHT = 1.95
KIND_CLASS = {"어법": "g", "어휘": "v", "함축": "i", "흐름": "i"}


@dataclass
class Item:
    passage: Passage
    mode: str = "normal"
    tight_line_height: float = TIGHT_LINE_HEIGHT
    pts_tight: bool = False


def html(items: list[Item], teacher: bool, title: str = "내신 대비 자료") -> str:
    return env().get_template("naesin.html.j2").render(
        items=items, teacher=teacher, kind_class=KIND_CLASS, title=title)


def render_items(items: list[Item], teacher: bool, title: str = "내신 대비 자료") -> Rendered:
    return render(
        "naesin", "teacher" if teacher else "student", html(items, teacher, title), css("naesin.css"),
        units=[it.passage.ref for it in items],
        inline_line_heights=[it.tight_line_height for it in items if it.mode != "normal"],
    )


def fit(passage: Passage) -> Item:
    """02가 2쪽째에서 시작하는 첫 모드를 고른다 (못 맞추면 마지막 모드 — L401이 알린다)."""
    item = Item(passage)
    for mode in MODES:
        item = Item(passage, mode)
        r = render_items([item], teacher=True)
        if page_of(r, "p0-s02") == 1:
            break
    if page_of(r, "p0-s03") != page_of(r, "p0-end"):          # 03이 넘치면 03만 촘촘하게 (못 맞추면 L402가 알린다)
        item.pts_tight = True
    return item


def autofit(passages: list[Passage], log: Callable[[str], None] = print) -> list[Item]:
    items = []
    for p in passages:
        item = fit(p)
        log(f"  {p.ref} → {item.mode}" + (" · 03 촘촘" if item.pts_tight else ""))
        items.append(item)
    return items
