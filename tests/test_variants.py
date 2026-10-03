import random

import pytest

from tutorkit.rules import Context, Scope, run
from tutorkit.variants import GENERATORS, AnswerPlanner, NotApplicable, build_set
from tutorkit.variants.model import CIRCLED


def text_of(paragraphs, show=lambda r: r.text):
    return "".join(show(r) if r.kind in ("text", "ul") else "" for p in paragraphs for r in p.runs)


@pytest.fixture(scope="module")
def full_set(original):
    return build_set([original.passage], list(GENERATORS), seed=7, name="t")


def test_all_types_from_original(full_set, original):
    vtypes = [q.vtype for q in full_set.questions]
    assert list(dict.fromkeys(vtypes)) == list(GENERATORS)          # 유형 순서 그대로
    assert vtypes.count("mc") == len(original.passage.variants.mc)   # 작성형은 작성한 개수만큼
    assert full_set.skipped == []
    assert len({q.qid for q in full_set.questions}) == len(full_set.questions)


def test_questions_pass_variant_rules(full_set):
    ctx = Context(doc_kind="variants")
    vs = [v for q in full_set.questions for v in run(Scope.QUESTION, q, ctx)]
    vs += run(Scope.QUESTIONS, full_set.questions, ctx)
    assert vs == [], [v.line() for v in vs]


def test_deterministic(original):
    a = build_set([original.passage], list(GENERATORS), seed=3, name="t").model_dump_json()
    b = build_set([original.passage], list(GENERATORS), seed=3, name="t").model_dump_json()
    c = build_set([original.passage], list(GENERATORS), seed=4, name="t").model_dump_json()
    assert a == b and a != c


def _q(qset, vtype):
    return next(q for q in qset.questions if q.vtype == vtype)


def test_grammar_underline_has_exactly_one_wrong(full_set, original):
    q = _q(full_set, "grammar")
    p = original.passage
    uls = [r for para in q.body for r in para.runs if r.kind == "ul"]
    assert [r.label for r in uls] == list(CIRCLED)
    rights = [pt["right"] for pt in q.meta["points"]]
    changed = [i for i, (r, right) in enumerate(zip(uls, rights, strict=True)) if r.text != right]
    assert changed == [q.answer]
    wrong_options = {w for pt in p.all_points() if pt.options for w in pt.options.wrongs}
    assert uls[q.answer].text in wrong_options


def test_abc_answer_row_is_all_right_options(full_set, original):
    q = _q(full_set, "grammar-abc")
    rights = [pt["right"] for pt in q.meta["points"]]
    assert q.combos[q.answer] == rights
    assert sum(row == rights for row in q.combos) == 1


def test_order_answer_restores_original(full_set, original):
    q = _q(full_set, "order")
    p = original.passage
    seq = q.choices[q.answer].replace("(", "").replace(")", "").split(" – ")
    chunks = {para.label.strip("()"): text_of([para]) for para in q.body}
    restored = text_of(q.given) + " " + " ".join(chunks[x] for x in seq)
    assert restored == " ".join(p.en_plain(s) for s in range(1, len(p.sents) + 1))


def test_insert_answer_slot_is_original_position(full_set, original):
    q = _q(full_set, "insert")
    p = original.passage
    given = text_of(q.given)
    parts, cur = [], []
    for para in q.body:
        for r in para.runs:
            if r.kind == "slot":
                parts.append(("".join(cur), r.label))
                cur = []
            else:
                cur.append(r.text)
    before_answer = "".join(t for t, lab in parts[: q.answer + 1])
    rebuilt = (before_answer.rstrip() + " " + given + " "
               + "".join(t for t, _ in parts[q.answer + 1:]) + "".join(cur))
    rebuilt = " ".join(rebuilt.split())
    assert rebuilt == " ".join(p.en_plain(s) for s in range(1, len(p.sents) + 1))


def test_blank_answer_choice(full_set, original):
    q = _q(full_set, "blank")
    assert q.choices[q.answer] == original.passage.variants.blank[0].answer
    assert sum(r.kind == "blank" for para in q.body for r in para.runs) == 1


def test_grammar_fix_is_written(full_set):
    q = _q(full_set, "grammar-fix")
    assert q.choice_style == "write" and q.answer is None and q.write_rows == 3


def test_real_examples_generate_or_explain(examples):
    ctx = Context(doc_kind="variants")
    qset = build_set([L.passage for L in examples], list(GENERATORS), seed=1, name="x")
    for s in qset.skipped:
        assert s.reason, s
    assert all(s.hint for s in qset.skipped if s.vtype in ("grammar", "vocab", "blank"))
    vs = [v for q in qset.questions for v in run(Scope.QUESTION, q, ctx) if v.severity.value == "error"]
    assert vs == [], [v.line() for v in vs]
    made = {q.vtype for q in qset.questions}
    assert {"grammar-abc", "order", "insert", "grammar-fix"} <= made


def test_original_order_split_is_used_for_order_passages(examples):
    L = next(L for L in examples if "순서" in L.passage.type)
    q = GENERATORS["order"].fn(L.passage, random.Random(0), lambda: 0)[0]
    assert q.meta["needs_review"] is False
    assert q.meta["split"] == sorted(L.passage.para)[:3]


def test_not_applicable_has_actionable_hint(examples):
    p = examples[0].passage                       # 어휘 포인트 2개
    with pytest.raises(NotApplicable) as e:
        GENERATORS["vocab"].fn(p, random.Random(0), lambda: 0)
    assert "extra_points" in e.value.hint


def test_answer_planner_balances_and_avoids_triples():
    pl = AnswerPlanner(random.Random(5))
    for _ in range(50):
        pl.commit(pl.next())
    h = pl.history
    assert not any(h[i] == h[i + 1] == h[i + 2] for i in range(len(h) - 2))
    assert max(pl.counts) - min(pl.counts) <= 1
