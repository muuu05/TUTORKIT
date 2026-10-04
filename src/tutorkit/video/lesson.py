"""수업 페이지의 질문 → 문항 세트.

대본 속 퀴즈(문맥 속 두 갈래)와 질문 카드를 variants.model.Question으로 바꾼다.
문항 은행에 저장하면(--bank) 학생이 보낸 결과 줄을 `tutorkit record 별칭 세트ID "②①③"`로 그대로 기록할 수 있고,
리포트의 유형별·영역별 정답률과 놓친 포인트에도 들어간다.
"""

from __future__ import annotations

from ..variants.model import CIRCLED, Paragraph, Question, QuestionSet, Run, Solution, question_id
from .model import Script


def _source(script: Script, sub: str) -> str:
    if sub:
        return sub.split(" · ")[0]
    return script.sources[0] if script.sources else script.title


def script_questions(script: Script, name: str, seed: int = 1) -> QuestionSet:
    qs: list[Question] = []
    for sc in script.scenes:
        src = _source(script, sc.sub)
        if sc.kind == "quiz" and sc.quiz:
            q = sc.quiz
            kind = (q.point or {}).get("kind", "어법")
            body = [Paragraph(runs=[Run(kind="text", text=q.before + " "), Run(kind="box", options=list(q.options)),
                                    Run(kind="text", text=" " + q.after)])]
            qs.append(Question(
                vtype="quiz", type_label=f"퀴즈 · {kind}", stem=q.ask, body=body, choices=list(q.options),
                answer=q.answer, source=src,
                solution=Solution(answer_text=f"{CIRCLED[q.answer]} {q.options[q.answer]}",
                                  lines=[q.why] if q.why else []),
                meta={"generator": "video", "points": [q.point] if q.point else []}))
        elif sc.ask is not None:
            a = sc.ask
            qs.append(Question(
                vtype="anim", type_label=f"애니메이션 · {a.kind}", stem=a.q, body=[], choices=list(a.options),
                answer=a.answer, source=src,
                solution=Solution(answer_text=f"{CIRCLED[a.answer]} {a.options[a.answer]}",
                                  lines=[a.why] if a.why else []),
                meta={"generator": "video"}))
    for i, q in enumerate(qs, 1):
        q.no = i
        q.qid = question_id(q)
    return QuestionSet(name=name, seed=seed, questions=qs)
