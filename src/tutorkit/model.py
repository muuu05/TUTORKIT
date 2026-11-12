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
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import markup

SCHEMA_ID = "tutorkit.passage/2"

PointKind = Literal["어법", "어휘", "흐름", "함축"]
License = Literal["restricted", "original", "licensed"]

_RESTRICTED_HINT = re.compile(r"학력평가|학평|모의평가|모평|수학능력시험|수능|교과서|EBS|수능특강|수능완성")
_ORIGINAL_HINT = re.compile(r"자작|창작|original", re.I)
_MOCK_REF = re.compile(r"^(\d{4}\.\d{2} \S+) (41|43)번$")
_SET_RANGE = {"41": "41~42", "43": "43~45"}


def source_label(ref: str) -> str:
    """자료에 보여 줄 출처 번호 — 모의고사 장문은 묶음 번호로 ('2022.03 고1 41번' → '2022.03 고1 41~42번').
    보여 주기만 바꾼다: 문항 은행 · 리포트가 지문을 찾는 ref(source)는 그대로 둔다."""
    m = _MOCK_REF.match((ref or "").strip())
    return f"{m.group(1)} {_SET_RANGE[m.group(2)]}번" if m else (ref or "")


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


# ---------------------------------------------------------------------------
# 지문 내용 애니메이션 (스토리보드) — 개념 그림(설명문·논설문) · 이야기 연기(일화·이야기)
# ---------------------------------------------------------------------------
AskKind = Literal["예측", "확인", "추론"]
Feeling = Literal["normal", "happy", "sad", "angry", "surprised", "nervous", "relieved", "excited",
                  "worried", "proud", "embarrassed", "disappointed", "grateful", "confused", "bored"]


class AnimAsk(_Strict):
    """학생에게 묻는 질문 — 누르는 수업 페이지에서는 답을 눌러야 넘어가고, 영상에서는 3·2·1 뒤 공개."""

    q: str = Field(description="질문 (한국어, `영어` 표기 가능)")
    options: list[str] = Field(min_length=2, max_length=5)
    answer: int = Field(default=0, ge=0, le=4, description="정답 번호 (0부터)")
    why: str = Field(description="정답 근거 — 지문의 문장 번호·표현을 들어서")
    kind: AskKind = "확인"
    after: int | None = Field(default=None, ge=0,
                              description="장면 안 몇 번째 문장 뒤에 물을지 (0 = 장면 전 예측 질문, 비우면 끝)")


class AnimCard(_Strict):
    tag: str = Field(default="", description="작은 꼬리표 (예: 통념, 원인)")
    text: str
    icon: str = Field(default="", description="그림 이름 (선택): brain · book · star · bulb · clock · person · heart")


class _Panel(_Strict):
    s: str = Field(description='문장 범위 "1~2" 또는 "3"')
    title: str = Field(default="", description="장면 제목 (예: 통념 → 반박)")
    steps: list[int] = Field(default_factory=list, description="문장마다 드러낼 그림 단계 수 (비우면 고르게 나눔)")
    ask: AnimAsk | None = None


class ContrastPanel(_Panel):
    """A ✗ → B ✓ — 통념과 주장, 오해와 사실, 과거와 현재."""

    type: Literal["contrast"]
    a: AnimCard
    b: AnimCard
    cue: str = Field(default="", description="전환 신호어 (지문 속 표현, 예: Yet)")


class ChainPanel(_Panel):
    """원인 → 결과 (2~4칸)."""

    type: Literal["chain"]
    nodes: list[AnimCard] = Field(min_length=2, max_length=4)


class ProcessPanel(_Panel):
    """들어감 → 거름(처리) → 나옴 (+ 버려지는 것)."""

    type: Literal["process"]
    input: str
    box: str
    output: str
    drop: str = ""
    icon: str = Field(default="filter", description="가운데 그림 (filter · brain · book · bulb · heart)")


class CompareItem(_Strict):
    text: str
    level: int = Field(default=2, ge=1, le=3, description="상대적 크기 1~3 (숫자는 화면에 나오지 않음)")

    @field_validator("level", mode="before")
    @classmethod
    def _clamp_level(cls, v):
        # 막대 길이일 뿐 — 범위 밖 숫자는 가까운 끝으로 (이 숫자 하나로 41번 지문 전체가 저장되지 않았다, dev39)
        try:
            return min(3, max(1, int(v)))
        except (TypeError, ValueError):
            return v


class ComparePanel(_Panel):
    """두세 대상의 상대 비교 (막대)."""

    type: Literal["compare"]
    metric: str = Field(description="비교 기준 (예: 기억하는 양)")
    items: list[CompareItem] = Field(min_length=2, max_length=3)


class ClaimPanel(_Panel):
    """주장 — (subject =) not이 아니라 is."""

    type: Literal["claim"]
    subject: str = ""
    not_: str = Field(default="", alias="not")
    is_: str = Field(alias="is")


class ExamplePanel(_Panel):
    """예시 장면 — 인물 + 상황 + 생각 말풍선."""

    type: Literal["example"]
    who: Literal["boy", "girl", "man", "woman"] = "boy"
    text: str = Field(description="상황 (예: 어떤 사실이 생각나지 않을 때)")
    think: str = Field(default="", description="생각 말풍선")
    face: Feeling = "confused"
    to: Feeling | None = Field(default=None, description="생각 말풍선이 뜰 때 바뀌는 표정")


Panel = Annotated[ContrastPanel | ChainPanel | ProcessPanel | ComparePanel | ClaimPanel | ExamplePanel,
                  Field(discriminator="type")]


class Actor(_Strict):
    """이야기 등장인물."""

    id: str
    name: str = Field(default="", description="지문 속 이름 (없으면 비움)")
    look: Literal["boy", "girl", "man", "woman", "grandpa", "grandma"] = "boy"
    color: Literal["yellow", "blush", "blue", "green", "gray"] = "yellow"
    voice: str = Field(default="", pattern=r"^[A-Za-z0-9_.-]*$",
                       description="대사 목소리 이름 (예: F3) — 비우면 look에 맞춰 자동 (`tutorkit voice show`)")
    speed: float | None = Field(default=None, ge=0.7, le=1.5,
                                description="대사 말 빠르기 (1.0 보통, 0.9 = 10% 느리게) — 비우면 look 설정대로")


class ShotActor(_Strict):
    id: str
    at: float = Field(default=0.5, ge=0, le=1, description="가로 위치 (0 왼쪽 ~ 1 오른쪽)")
    face: Feeling = "normal"
    to: Feeling | None = Field(default=None, description="장면 중 바뀌는 표정 (심경 변화)")
    change: int | None = Field(default=None, ge=1, description="표정이 바뀌는 문장 번호 (비우면 장면 마지막 문장)")
    act: Literal["stand", "enter", "jump", "shake", "walk"] = "stand"
    say: str = Field(default="", description="말풍선 — 지문 속 대사(영어 원문 그대로)")
    tone: str = Field(default="", pattern=r"^[A-Za-z][A-Za-z ]{0,23}$|^$",
                      description="대사 말투 (예: whispers) — 지문에 근거가 있을 때만 (she whispered → whispers). "
                                  "ElevenLabs v3·v4 오디오 태그로 읽음")


class Shot(_Strict):
    """이야기 한 장면."""

    s: str = Field(description='문장 범위 "1~2"')
    title: str = ""
    place: Literal["classroom", "home", "street", "park", "stage", "night"] = "street"
    actors: list[ShotActor] = Field(min_length=1, max_length=3)
    ask: AnimAsk | None = None


class AnimData(_Strict):
    kind: Literal["concept", "story"] = "concept"
    panels: list[Panel] = Field(default_factory=list, description="개념 그림 장면 (kind = concept)")
    cast: list[Actor] = Field(default_factory=list, description="등장인물 (kind = story)")
    shots: list[Shot] = Field(default_factory=list, description="이야기 장면 (kind = story)")
    final: AnimAsk | None = Field(default=None, description="마지막 질문 (비우면 variants.mc 첫 문항)")


def sentence_range(spec: str) -> list[int]:
    """'1~3' → [1, 2, 3], '4' → [4]."""
    a, _, b = spec.replace(" ", "").partition("~")
    lo, hi = int(a), int(b or a)
    return list(range(lo, hi + 1))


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
    anim: AnimData | None = Field(default=None, description="지문 내용 애니메이션 스토리보드 (선택)")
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
