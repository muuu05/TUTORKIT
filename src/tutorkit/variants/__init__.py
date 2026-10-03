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
    planner = AnswerPlanner(random.Random(f"{seed}:answers"))
    questions: list[Question] = []
    skipped: list[Skipped] = []
    for p in passages:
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
