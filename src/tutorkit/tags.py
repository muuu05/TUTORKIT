"""출제 포인트 태그 — 학생 기록을 '어법 영역별'로 모아 보기 위한 분류.

포인트에 tags를 직접 적으면 그것을 쓰고, 비어 있으면 근거(why) 문장의 핵심어로 추정한다.
추정은 보조 수단이다 — 리포트에는 '자동 분류'로 표시되고, 틀리면 데이터에 tags를 적어 바로잡는다.
"""

from __future__ import annotations

import re

from .model import Point

# (태그, 근거 문장에서 찾을 핵심어) — 수능 어법 영역 기준
GRAMMAR_TAGS: list[tuple[str, re.Pattern]] = [
    ("수일치", re.compile(r"수일치|단수|복수|주어의 핵심")),
    ("태", re.compile(r"수동|능동")),
    ("분사", re.compile(r"분사")),
    ("동사·준동사", re.compile(r"to부정사|부정사|동명사|동사원형|동사 자리|동사가 될 수")),
    ("관계사", re.compile(r"관계대명사|관계부사|선행사")),
    ("접속사·전치사", re.compile(r"전치사|접속사")),
    ("대명사", re.compile(r"(?<!관계)대명사|대동사")),
    ("형용사·부사", re.compile(r"형용사|(?<!관계)부사(?!구)|보어")),
    ("병렬", re.compile(r"병렬")),
    ("가정법", re.compile(r"가정법")),
    ("도치", re.compile(r"도치")),
    ("비교", re.compile(r"원급|비교급|배수사")),
    ("가주어·가목적어", re.compile(r"가주어|가목적어|진주어|진목적어")),
    ("어순", re.compile(r"어순")),
]
ALL_TAGS = [t for t, _ in GRAMMAR_TAGS] + ["어휘", "흐름", "함축"]


def infer(point: Point) -> list[str]:
    if point.kind != "어법":
        return [point.kind]
    found = [tag for tag, pat in GRAMMAR_TAGS if pat.search(point.why)]
    return found or ["어법(기타)"]


def point_tags(point: Point) -> tuple[list[str], bool]:
    """(태그 목록, 자동 추정 여부)."""
    if point.tags:
        return list(point.tags), False
    return infer(point), True
