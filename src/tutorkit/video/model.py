"""영상 대본 모델 — 대본(데이터)과 화면(템플릿)을 나눈다.

대본은 장면(Scene)의 목록이고, 장면은 '비트(Beat)'의 목록이다.
비트 하나 = 내레이션 한 덩어리(say) + 그동안 화면에서 일어나는 동작(do).

do에 쓰는 동작
    show:title · show:gist · show:quiz      요소 등장 (제목 · 요지 · 퀴즈)
    type:en                                 영어 문장이 단어 단위로 등장
    ko                                      해석이 올라옴
    mark:N                                  N번째 표시 구간에 형광펜 + N번째 포인트 카드
    bullet:N                                N번째 줄 등장 (흐름 · 체크리스트)
    count                                   3·2·1 카운트다운 (퀴즈)
    answer                                  퀴즈 정답 공개
    mascot:normal|wave|point|think|happy|cheer   마스코트 표정·동작 (cheer = 마무리에서 계속 폴짝)
    sfx:pop|ding|tick|swish                 효과음

대본 JSON은 사람이 고칠 수 있다 (★ 내레이션 확인 후 `tutorkit video render`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SceneKind = Literal["title", "summary", "sentence", "quiz", "recap", "end"]


class Beat(BaseModel):
    say: str = ""
    do: list[str] = Field(default_factory=list)
    min_seconds: float = 1.2


class Card(BaseModel):
    """포인트 카드 — form 안의 {정답}을 강조하고 나머지 선택지는 지운다."""

    label: str
    form: str


class Quiz(BaseModel):
    before: str
    options: list[str] = Field(min_length=2, max_length=3)
    answer: int
    after: str
    ask: str = "둘 중 맞는 것은?"


class Scene(BaseModel):
    kind: SceneKind
    title: str = ""
    sub: str = ""
    en: str = ""                 # [[k|표현]]으로 형광펜 구간 표시 (k = 1부터)
    ko: str = ""
    gist: str = ""               # 흐름 장면의 요지 (한국어, `영어` 표기 가능)
    cards: list[Card] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)
    quiz: Quiz | None = None
    beats: list[Beat] = Field(default_factory=list)


class Script(BaseModel):
    schema_: str = Field(default="tutorkit.video/1", alias="schema")
    title: str
    mode: Literal["passage", "review"]
    student: str = ""
    sources: list[str] = Field(default_factory=list)
    scenes: list[Scene]
