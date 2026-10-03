"""지문 데이터 모델 — schema v2 (내신 지문 1개 = JSON 1개).

v1 JSON을 그대로 읽는다(하위 호환). v2에서 달라진 점:
  * license   출처 이용 범위 — restricted(기출·교과서, 본인 수업용) / original(자작) / licensed(이용 허락)
               비워 두면 시험 이름으로 추정한다.
  * variants  변형 문제 생성을 위한 작성 데이터 (선택)
  * HTML 금지  한국어 문장 속 영어 구절은 `백틱`으로 감싼다 (규칙 D107)
  * 자동 맞춤 상태(tight 등)는 데이터가 아니라 render 계층이 갖는다

디자인은 템플릿에 고정하고, 데이터는 내용만 담는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import markup

SCHEMA_ID = "tutorkit.passage/2"

PointKind = Literal["어법", "어휘", "흐름", "함축"]
License = Literal["restricted", "original", "licensed"]

_RESTRICTED_HINT = re.compile(r"학력평가|학평|모의평가|모평|수학능력시험|수능|교과서|EBS|수능특강|수능완성")
_ORIGINAL_HINT = re.compile(r"자작|창작|original", re.I)


# ---------------------------------------------------------------------------
# 출제 형태 "… [ {정답} / 오답 ] …" 파싱
# ---------------------------------------------------------------------------
_GROUP = re.compile(r"\[\s*([^\[\]]*?/[^\[\]]*?)\s*\]")


@dataclass(frozen=True)
class FormOptions:
    """출제 형태에서 뽑아낸 선택지. options[correct]가 정답."""

    before: str
    after: str
    options: tuple[str, ...]
    correct: int

    @property
    def right(self) -> str:
        return self.options[self.correct]

    @property
    def wrongs(self) -> tuple[str, ...]:
        return tuple(o for i, o in enumerate(self.options) if i != self.correct)


def parse_forms(form: str) -> list[FormOptions]:
    """출제 형태 안의 '[ {정답} / 오답 ]' 묶음을 모두 뽑는다 (형식이 틀린 묶음은 건너뜀)."""
    found = []
    for m in _GROUP.finditer(form):
        parts = [p.strip() for p in m.group(1).split("/")]
        marked = [i for i, p in enumerate(parts) if p.startswith("{") and p.endswith("}")]
        if len(marked) != 1 or len(parts) < 2:
            continue
        opts = tuple(p[1:-1].strip() if i == marked[0] else p for i, p in enumerate(parts))
        if all(opts):
            found.append(FormOptions(form[: m.start()], form[m.end() :], opts, marked[0]))
    return found


def parse_form(form: str, target: str | None = None) -> FormOptions | None:
    """대표 묶음 하나. 묶음이 여럿이면 정답이 target 안에 들어 있는 묶음을 고른다."""
    groups = parse_forms(form)
    if len(groups) == 1:
        return groups[0]
    if target:
        inside = [g for g in groups if g.right in target]
        if len(inside) == 1:
            return inside[0]
    return None


# ---------------------------------------------------------------------------
# 모델
# ---------------------------------------------------------------------------
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Point(_Strict):
    """어법·어휘 출제 포인트. form 안의 {..}가 정답 선택지."""

    kind: PointKind
    s: int = Field(ge=1, description="문장 번호 (1부터)")
    target: str = Field(description="문장 속 표현 (번호표 [[n|표현]]의 표현과 같게)")
    form: str = Field(description="출제 형태: '… [ {정답} / 오답 ] …'")
    why: str = Field(description="근거")
    tags: list[str] = Field(default_factory=list,
                            description="어법 영역 태그 (예: 수일치, 관계사). 비우면 근거 문장으로 자동 추정")

    @property
    def options(self) -> FormOptions | None:
        return parse_form(self.form, self.target)


class Summary(_Strict):
    gist: str = Field(description="요지 한 문장")
    flow: list[tuple[str, str]] = Field(default_factory=list, description='[["1~6", "흐름 설명"], ...]')


class BlankSpec(_Strict):
    """빈칸 추론 변형 — 정답 표현과 오답 선지 4개는 직접 작성한다."""

    s: int = Field(ge=1)
    answer: str = Field(description="문장 s 안에 그대로 있는 표현 (빈칸이 된다)")
    distractors: list[str] = Field(description="오답 선지 4개", min_length=4, max_length=4)
    why: str = ""


class OrderSpec(_Strict):
    """글의 순서 변형 — (A)(B)(C) 덩어리가 시작하는 문장 번호 3개 (정답 순서 기준)."""

    split: tuple[int, int, int]


class InsertSpec(_Strict):
    """문장 삽입 변형 — 주어진 문장으로 뺄 문장 번호."""

    s: int = Field(ge=2)


MCKind = Literal["주제", "제목", "요지", "주장", "일치", "불일치"]


class MCSpec(_Strict):
    """작성형 객관식 — 주제·제목·요지·주장·내용 일치/불일치. choices[answer]가 정답."""

    kind: MCKind
    choices: list[str] = Field(min_length=5, max_length=5)
    answer: int = Field(default=0, ge=0, le=4)
    why: str = ""


class SummarySpec(_Strict):
    """요약문 완성 — sentence에 (A)와 (B)를 그대로 쓴다."""

    sentence: str
    answer: tuple[str, str]
    distractors: list[tuple[str, str]] = Field(min_length=4, max_length=4)
    why: str = ""


class IrrelevantSpec(_Strict):
    """무관한 문장 — after번 문장 뒤에 끼울, 흐름과 관계없는 문장."""

    after: int = Field(ge=1)
    sentence: str
    why: str = ""


class ArrangeSpec(_Strict):
    """서술형 배열 영작 — s번 문장을 단어 배열 문제로 (ko를 비우면 그 문장의 해석을 쓴다)."""

    s: int = Field(ge=1)
    ko: str = ""


class VariantData(_Strict):
    extra_points: list[Point] = Field(default_factory=list, description="변형 전용 포인트 (03에 표시 안 함)")
    blank: list[BlankSpec] = Field(default_factory=list)
    order: OrderSpec | None = None
    insert: InsertSpec | None = None
    mc: list[MCSpec] = Field(default_factory=list)
    summary: SummarySpec | None = None
    irrelevant: IrrelevantSpec | None = None
    arrange: list[ArrangeSpec] = Field(default_factory=list)


class Passage(_Strict):
    schema_: str = Field(default=SCHEMA_ID, alias="schema")
    exam: str = Field(description="예: 2022년 11월 고1 전국연합학력평가")
    exam_short: str = Field(description="예: 2022.11 고1")
    no: int
    type: str = Field(description="원래 유형 (예: 빈칸 추론)")
    title: str
    license: License | None = None
    keys: list[str] = Field(default_factory=list, description="01 완성 지문에서 강조할 표현")
    sents: list[tuple[str, str]] = Field(description='[["영어 문장", "해설지 해석"], ...]', min_length=1)
    para: list[int] = Field(default_factory=list, description="새 문단이 시작하는 문장 번호")
    plabel: dict[str, str] = Field(default_factory=dict, description='문단 앞 표지 {"2": "(C)"}')
    sumline: tuple[str, str] | None = None
    foot: list[str] = Field(default_factory=list)
    summary: Summary | None = None
    done: str = Field(default="", description="정답 반영 내용 (교사용에만)")
    points: list[Point] = Field(default_factory=list)
    variants: VariantData = Field(default_factory=VariantData)
    rules_ignore: list[str] = Field(default_factory=list, description="이 지문에서 끌 규칙 ID")
    note: str = ""

    @field_validator("sents", mode="before")
    @classmethod
    def _pairs(cls, v):
        # {"en": .., "ko": ..} 형식도 받아 준다
        if isinstance(v, list):
            return [(x["en"], x["ko"]) if isinstance(x, dict) else x for x in v]
        return v

    # ---- 편의 속성 -------------------------------------------------------
    @property
    def ref(self) -> str:
        return f"{self.exam_short} {self.no}번"

    @property
    def effective_license(self) -> License | None:
        if self.license:
            return self.license
        if _ORIGINAL_HINT.search(self.exam):
            return "original"
        if _RESTRICTED_HINT.search(self.exam):
            return "restricted"
        return None

    def en(self, s: int) -> str:
        return self.sents[s - 1][0]

    def en_plain(self, s: int) -> str:
        return markup.plain(self.sents[s - 1][0])

    def all_points(self) -> list[Point]:
        """03에 나오는 포인트 + 변형 전용 포인트."""
        return [*self.points, *self.variants.extra_points]


def json_schema() -> dict:
    return Passage.model_json_schema(by_alias=True)
