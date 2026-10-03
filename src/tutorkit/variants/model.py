"""변형 문항 모델 — 생성기는 '의미 구조'만 만들고, 모양은 템플릿이 정한다."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

CIRCLED = ("①", "②", "③", "④", "⑤")
LETTERS = ("(a)", "(b)", "(c)", "(d)", "(e)")

RunKind = Literal["text", "ul", "box", "blank", "slot"]


class Run(BaseModel):
    """지문 안의 한 조각.

    text   그냥 글
    ul     밑줄 (label: ①~⑤ 또는 (a)~(e))
    box    네모 선택 '[ A / B ]' (label: (A)~(C), options: 보이는 순서)
    blank  빈칸
    slot   삽입 위치 '( ① )'
    """

    kind: RunKind
    text: str = ""
    label: str = ""
    options: list[str] = Field(default_factory=list)


class Paragraph(BaseModel):
    label: str = ""                       # 순서 문제의 (A)(B)(C)
    runs: list[Run] = Field(default_factory=list)


class Solution(BaseModel):
    """풀이 쪽 내용 — 문제 쪽에는 절대 나오지 않는다 (규칙 L406)."""

    answer_text: str                      # 예: "③ revealing → to reveal"
    lines: list[str] = Field(default_factory=list)   # 해설 줄 (한국어, `영어` 백틱 허용)


class Question(BaseModel):
    no: int = 0                           # 세트 안 번호 (세트 빌더가 매김)
    vtype: str                            # 생성기 ID (grammar, order, …)
    type_label: str                       # 예: 어법 · 밑줄
    stem: str                             # 발문 — <<강조>>는 밑줄
    given: list[Paragraph] = Field(default_factory=list)   # 주어진 문장·글
    body: list[Paragraph]
    foot: list[str] = Field(default_factory=list)
    choice_style: Literal["text", "inline", "combo", "write"] = "text"
    choices: list[str] = Field(default_factory=list)       # text·inline: 선지 5개
    combo_header: list[str] = Field(default_factory=list)  # combo: ["(A)", "(B)", "(C)"]
    combos: list[list[str]] = Field(default_factory=list)  # combo: 선지 5줄
    write_rows: int = 0                   # write: 답안 칸 수
    answer: int | None = None             # 0~4 (선택형), 서술형은 None
    solution: Solution
    source: str                           # 원 지문 (예: 2022.11 고1 21번)
    source_title: str = ""
    license: str | None = None
    meta: dict = Field(default_factory=dict)   # generator, seed, needs_review, notes

    @property
    def answer_mark(self) -> str:
        return CIRCLED[self.answer] if self.answer is not None else "서술형"


class Skipped(BaseModel):
    source: str
    vtype: str
    reason: str
    hint: str = ""


class QuestionSet(BaseModel):
    schema_: str = Field(default="tutorkit.questions/1", alias="schema")
    name: str
    seed: int
    questions: list[Question]
    skipped: list[Skipped] = Field(default_factory=list)
