"""자료 속 지문 순서 — 낮은 번호부터 (2026-10-31, 선생님: 자료를 만들면 낮은 번호에서 높은 번호 순으로 자동 정렬).

    order_key(p)   지문 → 정렬 열쇠: 시험(치른 연월 → 이름) → 번호
    sort_passages  지문 목록을 그 순서로 (같은 열쇠는 원래 순서 그대로)

같은 시험이면 번호 순(18 → 45). 여러 시험이 섞이면 먼저 치른 시험부터, 연월을 모르는 것(교과서 · 자작)은 그 뒤에
이름의 자연 순서로('교과서 2과' → '교과서 10과').
"""

from __future__ import annotations

import re

from .trends import parse_ym


def _natural(s: str) -> tuple:
    return tuple(int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s or ""))


def order_key(p) -> tuple:
    ym = parse_ym(p.exam_short) or parse_ym(p.exam)
    return (0 if ym else 1, ym, _natural(p.exam or p.exam_short), int(p.no or 0))


def sort_passages(items: list, key=lambda x: x) -> list:
    """items를 지문 순서로 (key: 항목 → Passage). sorted는 안정 정렬이라 같은 지문의 항목은 원래 순서 그대로."""
    return sorted(items, key=lambda x: order_key(key(x)))
