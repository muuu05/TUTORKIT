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

    지문 내용 애니메이션 (concept · shot · ask 장면)
    en:K                                    K번째 문장(장면 안 순서)의 영어를 위쪽 띠에
    step:J                                  그림의 J번째 단계 (0부터)
    ask                                     질문 카드 — 누르는 수업 페이지에서는 다음 count에서 답을 기다림
    face:ID · say:ID                        이야기 장면: 인물 ID의 표정이 바뀜 · 말풍선

대사 비트: speaker(인물 ID)가 있으면 그 인물의 목소리로 say(지문 속 영어 대사)를 읽는다 — 화면에는 자막 대신
말풍선(say:ID). 인물 목소리는 data/voices.json의 look별 설정 또는 스토리보드 cast의 voice (video/voices.py).

대본 JSON은 사람이 고칠 수 있다 (★ 내레이션 확인 후 `tutorkit video render`).
목소리(supertonic)가 숫자·기호를 어색하게 읽으면 그 비트에 "spoken"(읽을 글)을 적는다 — 화면 글(say)은 그대로.

소리 없는 비트: mute가 true면 목소리를 입히지 않고 자막(say)만 보여 준다 (효과음 · 화면 동작은 그대로).
이미 한 번 읽어 준 설명을 다시 소리로 읽지 않게 할 때 쓴다 (video/variety.py의 trim_repeats가 정함).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SceneKind = Literal["title", "summary", "sentence", "quiz", "recap", "end", "concept", "shot", "ask"]


class Beat(BaseModel):
    say: str = ""
    do: list[str] = Field(default_factory=list)
    min_seconds: float = 1.2
    spoken: str = ""             # 목소리가 읽을 글 (비우면 say를 다듬어 읽음 — 숫자·기호 읽기가 어색할 때만 적는다)
    speaker: str = ""            # 대사 비트: 말하는 인물 ID (그 인물 목소리로 읽음, 자막 대신 말풍선). 비우면 해설
    tone: str = ""               # 대사 말투 (예: whispers) — ElevenLabs v3·v4가 오디오 태그 [whispers]로 읽음
    mute: bool = False           # 소리 없이 자막만 (이미 읽어 준 말 · 화면에 목록으로 뜨는 줄) — 목소리를 사지 않는다
    hold: float | None = None    # 목소리가 있을 때의 최소 초 (비우면 min_seconds) — min_seconds는 자막만 수업에서
                                 # 글을 읽을 시간. 목소리가 있으면 그만큼 기다리지 않고 다음 말로 (영어는 화면에 남는다)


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
    why: str = ""
    point: dict | None = None    # 출제 포인트 (문항 은행의 포인트 단위 기록용: s · kind · target · right · tags · why)


class Ask(BaseModel):
    """질문 카드 — 개념 그림·이야기 장면 위에 뜨거나(concept·shot), 그 자체가 장면(ask)."""

    q: str
    options: list[str] = Field(min_length=2, max_length=5)
    answer: int
    why: str = ""
    kind: str = "확인"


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
    sents: list[tuple[str, str]] = Field(default_factory=list)   # 개념 그림·이야기 장면이 다루는 문장 (영어, 해석)
    panel: dict | None = None    # 개념 그림 (지문 anim.panels의 한 장면) — kind = concept
    shot: dict | None = None     # 이야기 장면 (anim.shots의 한 장면 + 등장인물 cast) — kind = shot
    ask: Ask | None = None       # 질문 카드
    beats: list[Beat] = Field(default_factory=list)


class Script(BaseModel):
    schema_: str = Field(default="tutorkit.video/1", alias="schema")
    title: str
    mode: Literal["passage", "review", "anim"]
    student: str = ""
    sources: list[str] = Field(default_factory=list)
    scenes: list[Scene]
