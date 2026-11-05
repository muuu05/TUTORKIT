"""단원 워크북 — 교과서 · 부교재 한 과(여러 섹션)를 본문 없이 정리하는 내신 대비 활동지 (2.0.0.dev23).

선생님이 보내 준 '영어II 3과 내신 대비 워크북' 모양 그대로:
    표지(사용법 · 구성) → 섹션별 지문 분석(요지 · 흐름 역할 · 독해 포인트 · 문장별 구문 분석 · 의미 한 줄)
    → 단어 시험 ①영→한 ②한→영(첫 글자) → 섹션별 내신 체크(어법 선택 · 지시어 단서 · 서술형 조건영작)
    → 흐름 · 내용 확인(구조 지도 · 흐름 도식 · O/X) → 종합 문제

원칙
  * 교과서 본문은 PDF에 싣지 않는다 — 학생은 교과서를 옆에 펴고 문장 번호로 따라간다.
    본문(`text`)은 검사(어법 조각 · 단어 위치 대조, 본문이 통째로 실리지 않았는지)에만 쓴다 (규칙 U109 · U110).
  * '의미 한 줄' · 구문 분석 · 흐름은 해설지 해석이 아니라 Claude가 쓴 풀이 — 선생님이 확인(★)한 뒤에 쓴다
    (`confirmed`, 서버에서는 [확인했어요]). 해설지 해석을 바꿔 쓰는 '해석' 칸은 없다 (CLAUDE.md 4번과 겹치지 않게).
  * 정답(어법 · 지시어 · 조건영작 예시 · 흐름 빈칸 · O/X · 종합)은 교사용에만 (L406과 같은 원칙).

표기 (데이터 안)
    어법 선택 조각   "…in return ({for} / of) distributing…"   괄호 하나에 보기 2~3개, 정답에 { }
    흐름 도식       "달콤한 향이 동물을 {끌어들인다}"           { } 자리가 빈칸 (교사용은 채워서)
    한국어 속 영어   `in return for -ing`                      백틱 (지문 데이터와 같음)
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_ID = "tutorkit.unit/1"
ROLES = ("화제 제시", "주장", "이유·근거", "정의·설명", "예시", "대조·전환", "비유·환언", "방법·해결", "결론·정리")
ICONS = ("wave", "burst", "rings", "squiggle", "drop", "leaf", "star", "spiral")
QKINDS = ("주제", "제목", "요지", "주장", "내용 일치", "내용 불일치", "빈칸", "어휘", "어법", "기타")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Flow(_Strict):
    s: str = Field(description="문장 범위 '1-2' 또는 '7'")
    role: str = Field(description="역할: " + " · ".join(ROLES))
    text: str = Field(description="내용 한 줄")

    def span(self) -> tuple[int, int] | None:
        m = re.fullmatch(r"\s*(\d+)\s*(?:[-~–]\s*(\d+))?\s*", self.s)
        if not m:
            return None
        a = int(m.group(1))
        b = int(m.group(2) or a)
        return (a, b) if a <= b else None

    @property
    def label(self) -> str:
        sp = self.span()
        if not sp:
            return self.s
        return str(sp[0]) if sp[0] == sp[1] else f"{sp[0]}–{sp[1]}"


class Line(_Strict):
    s: int = Field(ge=1, description="문장 번호 (섹션 안에서 1부터)")
    syntax: str = Field(description="구문 분석 (한국어, 영어 구절은 백틱 또는 '…')")
    meaning: str = Field(description="의미 한 줄 (Claude가 쓴 풀이 — 선생님 확인 ★)")


class Pick(_Strict):
    s: int = Field(ge=1)
    frag: str = Field(description="짧은 조각 — 괄호 하나에 보기, 정답은 {}: '…in return ({for} / of) distributing…'")
    why: str = Field(default="", description="교사용: 고른 이유 한 줄")


class Ref(_Strict):
    s: int = Field(ge=1)
    q: str = Field(description="질문 (예: 문장 2의 They는 누구를 가리키나요?)")
    a: str = Field(description="교사용 답")


class Writing(_Strict):
    ko: str = Field(description="우리말 문장")
    cond: list[str] = Field(min_length=1, description="필수 표현")
    answer: str = Field(default="", description="교사용 예시 답")


class OX(_Strict):
    text: str
    answer: bool
    why: str = Field(default="", description="교사용: 근거 문장 번호와 한 줄")


class Section(_Strict):
    key: str = Field(description="표지 · 머리에 쓰는 이름: '도입', '§1' …")
    title: str = Field(description="섹션 영어 제목")
    ko: str = Field(default="", description="한 줄 부제 (예: 동물에게 먹힌다)")
    icon: str = Field(default="", description="아이콘: " + " · ".join(ICONS) + " (비우면 순서대로)")
    sents: int = Field(ge=1, description="문장 수 (교과서 문단의 문장 번호 1~n)")
    text: list[str] = Field(default_factory=list,
                            description="교과서 본문 문장 (워크북 PDF에는 싣지 않음 — 검사용. "
                                        "'지문 분석' 수업용 판에만 실림). "
                                        "있으면 sents와 개수가 같아야 함")
    trans: list[str] = Field(default_factory=list,
                             description="문장별 해석 — 교과서 · 자습서 해설에 있는 것 그대로 "
                                         "(Claude가 새로 쓰지 않음, "
                                         "모르는 문장은 빈 글). 있으면 sents와 개수가 같아야 함")
    para: list[int] = Field(default_factory=list,
                            description="새 문단이 시작하는 문장 번호 (2부터, 오름차순) — 문단을 나눠 보여 준다")
    gist: str = Field(default="", description="요지 (굵은 두 줄 안팎)")
    flow: list[Flow] = Field(default_factory=list)
    points: list[str] = Field(default_factory=list, description="독해 포인트 줄")
    analysis: list[Line] = Field(default_factory=list)
    grammar: list[Pick] = Field(default_factory=list)
    refs: list[Ref] = Field(default_factory=list)
    writing: list[Writing] = Field(default_factory=list)
    chain: list[str] = Field(default_factory=list, description="흐름 도식 줄 — 빈칸은 {답}")
    ox: list[OX] = Field(default_factory=list)

    def paragraphs(self) -> list[list[int]]:
        """문장 번호를 문단별로 — para가 없으면 한 문단."""
        starts = [1] + sorted({p for p in self.para if 1 < p <= self.sents})
        ends = starts[1:] + [self.sents + 1]
        return [list(range(a, b)) for a, b in zip(starts, ends, strict=True)]

    @property
    def has_check(self) -> bool:
        return bool(self.grammar or self.refs or self.writing)

    @property
    def has_flow(self) -> bool:
        return bool(self.flow or self.chain or self.ox)


class Word(_Strict):
    en: str
    ko: str
    sec: str = Field(description="섹션 key (예: §1, 도입)")
    s: int = Field(ge=1)
    ko_test: bool = Field(default=False, description="단어 시험 ② 한→영에도 낼지")
    note: str = Field(default="", description="핵심 어휘 정리표의 '내신 포인트' (파생 · 유의/반의 · 용법)")


class GRule(_Strict):
    name: str = Field(description="규칙 이름 (예: 부분부정 not all)")
    places: list[str] = Field(min_length=1, description="위치 '§2-1' 형식 (섹션 key 뒤에 -문장). 도입은 '도입-4'")
    point: str = Field(description="시험 포인트 한 줄")


class Phrase(_Strict):
    en: str = Field(description="핵심 구문 (예: have no choice but to-v)")
    ko: str = Field(description="뜻")


class Comprehensive(_Strict):
    kind: str = Field(description="유형: " + " · ".join(QKINDS))
    stem: str
    choices: list[str]
    answer: int = Field(ge=1, le=5, description="정답 번호 1~5")
    why: str = Field(default="", description="교사용 해설")


class Unit(_Strict):
    schema_: str = Field(default=SCHEMA_ID, alias="schema")
    title: str = Field(description="예: 영어 II · 3과")
    subtitle: str = Field(default="", description="과 제목 (영어)")
    book: str = Field(default="", description="교과서 (예: 2022 개정 천재(조수경))")
    license: Literal["restricted", "original", "licensed"] = "restricted"
    intro: str = Field(default="", description="표지 아래 안내 (범위에서 뺀 것 등)")
    sections: list[Section] = Field(min_length=1)
    words: list[Word] = Field(default_factory=list)
    questions: list[Comprehensive] = Field(default_factory=list)
    grammar_rules: list[GRule] = Field(default_factory=list, description="어법 출제 포인트 총정리표")
    phrases: list[Phrase] = Field(default_factory=list, description="핵심 구문 암기표")
    confirmed: bool = Field(default=False, description="선생님이 의미 한 줄 · 구문 분석을 확인했는지 (★)")
    rules_ignore: list[str] = Field(default_factory=list)
    note: str = ""

    @field_validator("schema_")
    @classmethod
    def _schema(cls, v: str) -> str:
        if v != SCHEMA_ID:
            raise ValueError(f"schema는 {SCHEMA_ID}")
        return v

    def section(self, key: str) -> Section | None:
        return next((s for s in self.sections if s.key == key), None)

    def icon_of(self, i: int) -> str:
        s = self.sections[i]
        return s.icon if s.icon in ICONS else ICONS[i % len(ICONS)]


# ---------------------------------------------------------------------------
# 표기
# ---------------------------------------------------------------------------
_GROUP = re.compile(r"\(([^()]*\{[^()]*\}[^()]*)\)")


def pick_parts(frag: str) -> tuple[str, list[str], int, str] | None:
    """'…in return ({for} / of) distributing…' → ('…in return ', ['for', 'of'], 0, ' distributing…').
    형식이 틀리면 None (U103)."""
    groups = _GROUP.findall(frag)
    if len(groups) != 1:
        return None
    m = _GROUP.search(frag)
    opts = [o.strip() for o in m.group(1).split("/")]
    marked = [i for i, o in enumerate(opts) if re.fullmatch(r"\{[^{}]+\}", o)]
    if len(marked) != 1 or not 2 <= len(opts) <= 3:
        return None
    clean = [o.strip("{}").strip() for o in opts]
    if any(not o or "{" in o or "}" in o for o in clean):
        return None
    return frag[: m.start()], clean, marked[0], frag[m.end():]


def filled(frag: str) -> str:
    """조각에 정답을 넣은 글 (본문 대조용)."""
    p = pick_parts(frag)
    if p is None:
        return frag
    before, opts, ans, after = p
    return f"{before}{opts[ans]}{after}"


_BLANK = re.compile(r"\{([^{}]+)\}")


def blanks(line: str) -> list[str]:
    return _BLANK.findall(line)


def underline_of(g: Pick) -> str:
    """'지문 분석' 판에서 밑줄 칠 곳 — 어법 선택 조각에 정답을 넣은 글(앞뒤 … 뺌)."""
    return filled(g.frag).replace("…", "").strip()


def mark_spans(sent: str, picks: list[tuple[int, str]]) -> list[tuple[str, int | None]]:
    """문장을 [(글, 번호 또는 None)] 조각으로 — picks = [(번호, 밑줄 글)]. 글자 그대로(대소문자 무시) 먼저 나오는 곳에,
    겹치거나 못 찾으면 그 밑줄은 빼고 (규칙 U113이 미리 알려 준다)."""
    low = sent.lower()
    spots = []
    for n, u in picks:
        i = low.find(u.lower()) if u else -1
        if i >= 0 and all(i + len(u) <= a or i >= b for a, b, _ in spots):
            spots.append((i, i + len(u), n))
    spots.sort()
    out, at = [], 0
    for a, b, n in spots:
        if a > at:
            out.append((sent[at:a], None))
        out.append((sent[a:b], n))
        at = b
    if at < len(sent):
        out.append((sent[at:], None))
    return out


def plain(text: str) -> str:
    """대조용 — 말줄임표 · 따옴표 모양 · 공백을 고르게, 소문자로."""
    t = text.replace("…", " ").replace("...", " ")
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return " ".join(t.split()).strip().lower()


def load(path: str | Path) -> Unit:
    import json

    return Unit.model_validate(json.loads(Path(path).read_text(encoding="utf-8-sig")))


def loads(text: str) -> Unit:
    import json

    return Unit.model_validate(json.loads(text.lstrip("﻿")))


# ---------------------------------------------------------------------------
# 문항 세트로 — 온라인 숙제 · 종이 답 입력 (어법 선택 · O/X · 종합 문제, 종이면 조건영작도)
# ---------------------------------------------------------------------------
def to_qset(u: Unit, *, online: bool = True, seed: int = 1, name: str = ""):
    """→ variants.model.QuestionSet. 어법 선택은 보기 2~3개, O/X는 2개 (V501 '선지 5개'는 이 세트에 쓰지 않는다).
    online=False면 서술형 조건영작도 (종이 답 입력에서 점수/만점으로)."""
    from .variants.model import Paragraph, Question, QuestionSet, Run, Solution, question_id

    qs: list[Question] = []
    src = u.title

    def add(q: Question) -> None:
        q.no = len(qs) + 1
        q.qid = question_id(q)
        qs.append(q)

    for sec in u.sections:
        where = f"{src} {sec.key}"
        for g in sec.grammar:
            p = pick_parts(g.frag)
            if p is None:
                continue
            before, opts, ans, after = p
            shown = f"{before}( {' / '.join(opts)} ){after}"
            add(Question(vtype="wb-grammar", type_label="어법 · 선택",
                         stem=f"{sec.key} 문장 {g.s}: 괄호 안에서 알맞은 것은?",
                         body=[Paragraph(runs=[Run(kind="text", text=shown)])], choice_style="inline", choices=opts,
                         answer=ans, solution=Solution(answer_text=opts[ans], lines=[g.why] if g.why else []),
                         source=where, source_title=sec.title, license=u.license))
        for o in sec.ox:
            add(Question(vtype="wb-ox", type_label="내용 확인 · O/X", stem=f"{sec.key} 내용 확인: 맞으면 O, 틀리면 X",
                         body=[Paragraph(runs=[Run(kind="text", text=o.text)])], choice_style="inline",
                         choices=["O", "X"],
                         answer=0 if o.answer else 1,
                         solution=Solution(answer_text="O" if o.answer else "X", lines=[o.why] if o.why else []),
                         source=where, source_title=sec.title, license=u.license))
        if not online:
            for w in sec.writing:
                add(Question(vtype="wb-write", type_label="서술형 · 조건영작", stem=f"{sec.key} 조건영작: {w.ko}",
                             body=[Paragraph(runs=[Run(kind="text", text="조건 · " + ", ".join(w.cond))])],
                             choice_style="write", write_rows=2, answer=None,
                             solution=Solution(answer_text=w.answer or "(예시 답 없음)"), source=where,
                             source_title=sec.title, license=u.license))
    for q in u.questions:
        add(Question(vtype="wb-mc", type_label=q.kind, stem=q.stem, body=[], choice_style="text", choices=q.choices,
                     answer=q.answer - 1, solution=Solution(answer_text="①②③④⑤"[q.answer - 1],
                                                            lines=[q.why] if q.why else []),
                     source=f"{src} 종합", source_title=u.subtitle, license=u.license))
    return QuestionSet(name=name or f"{u.title} 워크북", seed=seed, questions=qs)
