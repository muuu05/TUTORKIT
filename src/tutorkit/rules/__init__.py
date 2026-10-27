"""규칙 엔진 — 자료 제작 원칙을 '검사 가능한 규칙'으로 고정한다.

규칙마다 고정 ID가 있다. ID는 한 번 정하면 바꾸지 않는다 (문서·데이터의 rules_ignore가 참조).

    D1xx  데이터 무결성        (지문 JSON)
    S2xx  원문 대조            (기출 원문과 전사 비교)
    P3xx  출처·배포            (license)
    L4xx  레이아웃·디자인      (렌더링 결과: HTML·CSS·PDF)
    V5xx  변형 문제            (생성된 문항·문항 세트)
    W6xx  어휘 시험지
    M7xx  설명 영상            (영상 대본·타임라인·화면 맞춤)

심각도: error — PDF를 만들지 않는다 / warn — 만들되 알린다 / info — 참고.
`tutorkit rules`로 전체 목록(= 디자인 원칙 문서)을 볼 수 있다.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from enum import Enum


class Severity(str, Enum):
    ERROR = "error"
    WARN = "warn"
    INFO = "info"


class Scope(str, Enum):
    PASSAGE = "passage"          # 지문 1개 (io.Loaded)
    PASSAGES = "passages"        # 지문 묶음 전체 (list[io.Loaded])
    SOURCE = "source"            # 지문 1개 + 기출 원문 (ctx.sources)
    DOCUMENT = "document"        # 렌더링 결과 (render.Rendered)
    QUESTION = "question"        # 변형 문항 1개
    QUESTIONS = "questions"      # 변형 문항 세트
    VOCAB = "vocab"              # 어휘 시험지 데이터
    VIDEO = "video"              # 영상 대본 + 타임라인 (rules.video.VideoCheck)
    VIDEO_RENDER = "video_render"  # 영상 화면 자동 맞춤 결과 (프레임 찍기 전)
    UNIT = "unit"                # 단원 워크북 데이터 (workbook.Unit)


@dataclass(frozen=True)
class Finding:
    message: str
    where: str = ""
    hint: str = ""


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: Severity
    scope: Scope
    principle: str
    check: Callable[..., Iterable[Finding]]
    applies_to: tuple[str, ...] = ()   # 문서 종류 제한 (naesin, variants, vocab, report). 비면 전부


@dataclass
class Violation:
    rule: str
    severity: Severity
    title: str
    where: str
    message: str
    hint: str = ""

    def line(self) -> str:
        mark = {"error": "✗", "warn": "!", "info": "·"}[self.severity.value]
        loc = f"{self.where} — " if self.where else ""
        hint = f"\n      → {self.hint}" if self.hint else ""
        return f"  {mark} [{self.rule}] {loc}{self.message}{hint}"


@dataclass
class Context:
    profile: str = "personal"                       # personal | distribute
    sources: dict[str, str] | None = None           # 원문 대조용
    ignore: set[str] = field(default_factory=set)   # 끌 규칙 ID
    doc_kind: str = ""                              # naesin | variants | vocab


REGISTRY: dict[str, Rule] = {}


def rule(rule_id: str, title: str, *, severity: Severity, scope: Scope, principle: str = "",
         applies_to: tuple[str, ...] = ()):
    """규칙 등록 데코레이터. 검사 함수는 Finding을 yield한다."""

    def deco(fn: Callable[..., Iterable[Finding]]):
        if rule_id in REGISTRY:
            raise ValueError(f"규칙 ID 중복: {rule_id}")
        REGISTRY[rule_id] = Rule(rule_id, title, severity, scope, principle, fn, applies_to)
        return fn

    return deco


def run(scope: Scope, subject, ctx: Context, where: str = "", ignore: Iterable[str] = ()) -> list[Violation]:
    """scope에 해당하는 규칙을 모두 돌린다. ignore는 대상별로 끌 규칙 (예: 지문의 rules_ignore)."""
    off = set(ctx.ignore) | set(ignore)
    out: list[Violation] = []
    for r in REGISTRY.values():
        if r.scope != scope or r.id in off:
            continue
        if r.applies_to and ctx.doc_kind and ctx.doc_kind not in r.applies_to:
            continue
        for f in r.check(subject, ctx):
            loc = " · ".join(x for x in (where, f.where) if x)
            out.append(Violation(r.id, r.severity, r.title, loc, f.message, f.hint))
    return out


@dataclass
class Report:
    violations: list[Violation] = field(default_factory=list)

    def extend(self, vs: Iterable[Violation]) -> Report:
        self.violations.extend(vs)
        return self

    @property
    def errors(self) -> list[Violation]:
        return [v for v in self.violations if v.severity == Severity.ERROR]

    @property
    def warnings(self) -> list[Violation]:
        return [v for v in self.violations if v.severity == Severity.WARN]

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        e, w = len(self.errors), len(self.warnings)
        return "통과" if not (e or w) else f"오류 {e} · 경고 {w}"

    def format(self, title: str = "") -> str:
        head = f"{title}: {self.summary()}" if title else self.summary()
        order = {Severity.ERROR: 0, Severity.WARN: 1, Severity.INFO: 2}
        body = [v.line() for v in sorted(self.violations, key=lambda v: (order[v.severity], v.rule))]
        return "\n".join([head, *body])

    def to_json(self) -> str:
        return json.dumps([{**asdict(v), "severity": v.severity.value} for v in self.violations],
                          ensure_ascii=False, indent=1)


def catalog_markdown() -> str:
    """규칙 목록 문서 (docs/RULES.md)."""
    groups = {"D": "데이터 무결성", "S": "원문 대조", "P": "출처·배포", "L": "레이아웃·디자인",
              "V": "변형 문제", "W": "어휘 시험지", "M": "설명 영상", "U": "단원 워크북"}
    lines = ["# 규칙 목록", "",
             "> `tutorkit rules --md`로 생성한 문서입니다. 규칙은 코드(`src/tutorkit/rules/`)가 원본입니다.", "",
             "심각도 — **error**: PDF·영상을 만들지 않음 · **warn**: 만들되 알림 · **info**: 참고", ""]
    for prefix, name in groups.items():
        rules = [r for r in REGISTRY.values() if r.id.startswith(prefix)]
        if not rules:
            continue
        lines += [f"## {prefix} — {name}", "", "| ID | 규칙 | 심각도 | 근거 |", "|---|---|---|---|"]
        for r in sorted(rules, key=lambda r: r.id):
            cells = [r.id, r.title, r.severity.value, r.principle or "—"]
            lines.append("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")
        lines.append("")
    return "\n".join(lines)


# 규칙 모듈 등록 (import 시 REGISTRY에 들어간다)
from . import data, layout, license, source, unit, variant, video, vocab  # noqa: E402,F401
