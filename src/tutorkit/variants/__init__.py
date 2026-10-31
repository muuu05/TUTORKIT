"""변형 문제 — 지문 데이터(출제 포인트·작성 데이터)로 수능형 문항을 만든다.

    from tutorkit.variants import build_set
    qset = build_set(passages, ["grammar", "order", "insert"], seed=1, name="2학기 중간 변형")
"""

from __future__ import annotations

import random

from ..model import Passage
from .generators import GENERATORS, NotApplicable
from .model import Question, QuestionSet, Skipped, question_id

__all__ = ["GENERATORS", "AnswerPlanner", "NotApplicable", "Question", "QuestionSet", "build_set"]


class AnswerPlanner:
    """정답 번호 배분 — 가장 덜 쓴 번호 중에서 고르되, 같은 번호 3연속은 피한다."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.history: list[int] = []
        self.counts = [0] * 5

    def next(self) -> int:
        h = self.history
        allowed = [i for i in range(5) if not (len(h) >= 2 and h[-1] == h[-2] == i)]
        low = min(self.counts[i] for i in allowed)
        return self.rng.choice([i for i in allowed if self.counts[i] == low])

    def commit(self, answer: int) -> None:
        self.history.append(answer)
        self.counts[answer] += 1


def build_set(passages: list[Passage], types: list[str], seed: int = 1, name: str = "변형 문제") -> QuestionSet:
    unknown = [t for t in types if t not in GENERATORS]
    if unknown:
        raise ValueError(f"모르는 유형 {unknown} — 가능한 유형: {', '.join(GENERATORS)}")
    from ..ordering import sort_passages

    planner = AnswerPlanner(random.Random(f"{seed}:answers"))
    questions: list[Question] = []
    skipped: list[Skipped] = []
    for p in sort_passages(passages):
        for t in types:
            rng = random.Random(f"{seed}:{p.ref}:{t}")
            try:
                made = GENERATORS[t].fn(p, rng, planner.next)
            except NotApplicable as e:
                skipped.append(Skipped(source=p.ref, vtype=t, reason=e.reason, hint=e.hint))
                continue
            for q in made:
                if q.answer is not None:
                    planner.commit(q.answer)
                q.meta = {"generator": t, "seed": seed, **q.meta}
                q.qid = question_id(q)
                questions.append(q)
    for i, q in enumerate(questions, 1):
        q.no = i
    return QuestionSet(name=name, seed=seed, questions=questions, skipped=skipped)


def _split(gen: str) -> tuple[str, str]:
    """'mc:제목' → ('mc', '제목'), 'grammar' → ('grammar', '')."""
    gid, _, kind = gen.partition(":")
    return gid, kind


def make_one(p: Passage, gen: str, rng: random.Random, nxt, online: bool = True) -> list[Question]:
    """생성기 하나로 이 지문의 문항 — gen이 'mc:제목'이면 그 kind만. 못 만들면 NotApplicable.
    online이면 정답이 있는 선택형만 (온라인 숙제), 아니면 서술형도 (종이 자료)."""
    gid, kind = _split(gen)
    if gid not in GENERATORS:
        raise ValueError(f"모르는 유형 {gid}")
    made = GENERATORS[gid].fn(p, rng, nxt)
    if kind:
        made = [q for q in made if q.meta.get("kind") == kind]
    if online:
        made = [q for q in made if q.answer is not None and q.choice_style != "write"]     # 온라인 숙제는 선택형만
    if not made:
        raise NotApplicable(f"{gen} 문항 없음" if not online else f"{gen} 선택형 문항 없음")
    return made


def can_make(p: Passage, gen: str, online: bool = True) -> bool:
    try:
        return bool(make_one(p, gen, random.Random(0), lambda: 0, online))
    except NotApplicable:
        return False
    except Exception:  # noqa: BLE001 — 데이터가 이상한 지문은 고르지 않는다
        return False


def build_picks(picks: list[tuple[Passage, str]], seed: int = 1, name: str = "연습 문제",
                online: bool = True) -> QuestionSet:
    """(지문, 생성기) 짝마다 문항 하나 — 기출 경향 연습 숙제 (trends.plan). 정답 번호는 세트 전체에서 고르게.
    문항은 지문 번호 순서로 (같은 지문 안에서는 고른 순서)."""
    from ..ordering import sort_passages

    picks = sort_passages(list(picks), key=lambda pg: pg[0])
    planner = AnswerPlanner(random.Random(f"{seed}:answers"))
    questions: list[Question] = []
    skipped: list[Skipped] = []
    for p, gen in picks:
        rng = random.Random(f"{seed}:{p.ref}:{gen}")
        try:
            made = make_one(p, gen, rng, planner.next, online)
        except NotApplicable as e:
            skipped.append(Skipped(source=p.ref, vtype=gen, reason=e.reason, hint=e.hint))
            continue
        q = made[0]
        if q.answer is not None:
            planner.commit(q.answer)
        q.meta = {"generator": _split(gen)[0], "seed": seed, **q.meta}
        q.qid = question_id(q)
        questions.append(q)
    for i, q in enumerate(questions, 1):
        q.no = i
    return QuestionSet(name=name, seed=seed, questions=questions, skipped=skipped)
