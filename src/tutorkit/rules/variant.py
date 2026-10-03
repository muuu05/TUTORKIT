"""V5xx — 변형 문항과 문항 세트."""

from __future__ import annotations

import math
from collections import Counter

from . import Finding, Scope, Severity, rule

E, W = Severity.ERROR, Severity.WARN
Q, QS = Scope.QUESTION, Scope.QUESTIONS

CIRCLED = ("①", "②", "③", "④", "⑤")


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


def _runs(q, kind, where="body"):
    paras = q.body if where == "body" else q.given
    return [r for p in paras for r in p.runs if r.kind == kind]


@rule("V501", "선택형 문항은 선지 5개", severity=E, scope=Q)
def five_choices(q, ctx):
    if q.choice_style in ("text", "inline") and len(q.choices) != 5:
        yield Finding(f"선지 {len(q.choices)}개")
    if q.choice_style == "combo":
        if len(q.combos) != 5:
            yield Finding(f"조합 선지 {len(q.combos)}줄")
        if any(len(row) != len(q.combo_header) for row in q.combos):
            yield Finding("조합 선지 칸 수가 머리글과 다름")


@rule("V502", "정답이 정확히 하나, 선지 범위 안", severity=E, scope=Q)
def one_answer(q, ctx):
    if q.choice_style == "write":
        if q.answer is not None or q.write_rows < 1:
            yield Finding("서술형인데 정답 번호가 있거나 답안 칸이 없음")
    elif q.answer is None or not 0 <= q.answer <= 4:
        yield Finding(f"정답 번호 {q.answer}")


@rule("V503", "선지끼리 겹치지 않음", severity=E, scope=Q)
def distinct_choices(q, ctx):
    if q.choice_style in ("text", "inline") and q.choices:
        norm = [_norm(c) for c in q.choices]
        dup = {c for c in norm if norm.count(c) > 1}
        if dup:
            yield Finding(f"중복 선지 {sorted(dup)}")
    if q.choice_style == "combo":
        rows = [tuple(map(_norm, r)) for r in q.combos]
        if len(set(rows)) != len(rows):
            yield Finding("중복 조합 선지")


_EXPECT = {
    # 생성기 ID: (표지 종류, 개수, 라벨)
    "grammar": ("ul", 5, CIRCLED),
    "vocab": ("ul", 5, CIRCLED),
    "grammar-abc": ("box", 3, ("(A)", "(B)", "(C)")),
    "vocab-abc": ("box", 3, ("(A)", "(B)", "(C)")),
    "blank": ("blank", 1, None),
    "insert": ("slot", 5, CIRCLED),
    "irrelevant": ("num", 5, CIRCLED),
    "arrange": ("blank", 1, ("(가)",)),
}


@rule("V504", "지문 속 표지(밑줄·네모·빈칸·위치)가 유형에 맞게 정확히", severity=E, scope=Q,
      principle="생성된 문항이 수능 형식과 같아야 실전 감각이 이어진다")
def marks_match(q, ctx):
    exp = _EXPECT.get(q.vtype)
    if exp:
        kind, n, labels = exp
        runs = _runs(q, kind)
        if len(runs) != n:
            yield Finding(f"{kind} 표지 {len(runs)}개 (기대 {n}개)")
        elif labels and tuple(r.label for r in runs) != tuple(labels):
            yield Finding(f"표지 순서 {[r.label for r in runs]}")
    if q.vtype == "order":
        if len(q.given) != 1 or [p.label for p in q.body] != ["(A)", "(B)", "(C)"]:
            yield Finding("주어진 글 1개 + (A)(B)(C) 세 덩어리가 아님")
    if q.vtype == "insert" and len(q.given) != 1:
        yield Finding("주어진 문장이 없음")
    if q.vtype == "summary":
        labels = [r.label for p in q.after for r in p.runs if r.kind == "blank"]
        if labels != ["(A)", "(B)"] or q.combo_header != ["(A)", "(B)"]:
            yield Finding(f"요약문 빈칸 {labels} — (A)(B) 두 개여야 함")
    if q.vtype == "arrange":
        words = [r.text for p in q.after if p.label == "단어" for r in p.runs]
        if not words:
            yield Finding("배열할 단어가 없음")


@rule("V505", "자동 추정한 부분은 선생님 확인 필요 (★)", severity=W, scope=Q,
      principle="★ 확인 지점에서는 반드시 멈추고 선생님의 확인을 받는다")
def needs_review(q, ctx):
    if q.meta.get("needs_review"):
        notes = "; ".join(q.meta.get("notes", [])) or "자동 추정"
        yield Finding(notes, hint="지문 데이터 variants에 직접 지정하면 경고가 사라짐")


def _answers(qs):
    return [q.answer for q in qs if q.choice_style != "write" and q.answer is not None]


@rule("V510", "정답 번호가 세 번 연속 같지 않음", severity=W, scope=QS,
      principle="정답 위치로 답을 짐작하지 못하게 (어휘 시험지 규칙을 변형 문제에도)")
def no_triple(qs, ctx):
    a = _answers(qs)
    for i in range(len(a) - 2):
        if a[i] == a[i + 1] == a[i + 2]:
            yield Finding(f"{i + 1}~{i + 3}번째 선택형 문항 정답이 모두 {CIRCLED[a[i]]}")


@rule("V511", "정답 번호가 한쪽으로 쏠리지 않음", severity=W, scope=QS)
def balanced(qs, ctx):
    a = _answers(qs)
    if len(a) < 5:
        return
    limit = max(2, math.ceil(len(a) * 0.3))
    for k, c in sorted(Counter(a).items()):
        if c > limit:
            yield Finding(f"정답 {CIRCLED[k]}가 {c}번 (선택형 {len(a)}문항 중, 기준 {limit}번 이하)")
