"""변형 문항 모델 — 생성기는 '의미 구조'만 만들고, 모양은 템플릿이 정한다."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

CIRCLED = ("①", "②", "③", "④", "⑤")
LETTERS = ("(a)", "(b)", "(c)", "(d)", "(e)")

RunKind = Literal["text", "ul", "box", "blank", "slot", "num"]


class Run(BaseModel):
    """지문 안의 한 조각.

    text   그냥 글
    ul     밑줄 (label: ①~⑤ 또는 (a)~(e))
    box    네모 선택 '[ A / B ]' (label: (A)~(C), options: 보이는 순서)
    blank  빈칸 (label이 있으면 '(A) ____' 처럼 표지와 함께)
    slot   삽입 위치 '( ① )'
    num    문장 번호만 (무관한 문장 유형: '① 문장…', 밑줄 없음)
    """

    kind: RunKind
    text: str = ""
    label: str = ""
    options: list[str] = Field(default_factory=list)
    width: int = 0                         # blank 너비(mm), 0이면 기본


class Paragraph(BaseModel):
    label: str = ""                       # 순서 문제의 (A)(B)(C)
    runs: list[Run] = Field(default_factory=list)


class Solution(BaseModel):
    """풀이 쪽 내용 — 문제 쪽에는 절대 나오지 않는다 (규칙 L406)."""

    answer_text: str                      # 예: "③ revealing → to reveal"
    lines: list[str] = Field(default_factory=list)   # 해설 줄 (한국어, `영어` 백틱 허용)


class Question(BaseModel):
    no: int = 0                           # 세트 안 번호 (세트 빌더가 매김)
    qid: str = ""                         # 내용 해시 — 같은 문항이면 같은 ID (문항 은행 중복 방지)
    vtype: str                            # 생성기 ID (grammar, order, …)
    type_label: str                       # 예: 어법 · 밑줄
    stem: str                             # 발문 — <<강조>>는 밑줄
    given: list[Paragraph] = Field(default_factory=list)   # 주어진 문장·글 (지문 앞)
    body: list[Paragraph]
    after: list[Paragraph] = Field(default_factory=list)   # 지문 뒤 상자 (요약문, 배열 단어·우리말)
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
    set_id: str = ""                      # 문항 은행에 저장할 때 매김 (날짜_이름_s시드)
    date: str = ""                        # 수업 날짜 (YYYY-MM-DD)
    questions: list[Question]
    skipped: list[Skipped] = Field(default_factory=list)
    study: list[str] = Field(default_factory=list)   # 답지 끝 '학습 정리' (# 제목 · - 항목 · 문단, dev58)
    pass_wrong: int | None = None         # 이만큼까지 틀리면 통과, 넘으면 '통과 못 함' (단어 시험, dev59)


def question_id(q: Question) -> str:
    """문항 내용(유형·출처·지문·선지·정답)으로 만든 12자리 해시."""
    import hashlib
    import json

    core = q.model_dump(include={"vtype", "source", "stem", "given", "body", "after", "choices", "combos", "answer"})
    return hashlib.sha1(json.dumps(core, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:12]
