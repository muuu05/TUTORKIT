"""작성형·서술형 변형 (mc · summary · irrelevant · arrange)과 포인트 태그."""

import random

import pytest

from tutorkit.model import Point
from tutorkit.tags import infer, point_tags
from tutorkit.variants import GENERATORS, NotApplicable, build_set
from tutorkit.variants.model import CIRCLED


@pytest.fixture(scope="module")
def qs(original):
    return build_set([original.passage], ["mc", "summary", "irrelevant", "arrange"], seed=11, name="t").questions


def test_mc_answer_is_the_authored_correct_choice(qs, original):
    specs = original.passage.variants.mc
    mcs = [q for q in qs if q.vtype == "mc"]
    assert len(mcs) == len(specs)
    for q, spec in zip(mcs, specs, strict=True):
        assert q.choices[q.answer] == spec.choices[spec.answer]
        assert sorted(q.choices) == sorted(spec.choices)
    assert [q.type_label for q in mcs] == ["주제", "요지", "내용 불일치"]


def test_summary_answer_row(qs, original):
    q = next(q for q in qs if q.vtype == "summary")
    spec = original.passage.variants.summary
    assert q.combos[q.answer] == list(spec.answer)
    assert [r.label for p in q.after for r in p.runs if r.kind == "blank"] == ["(A)", "(B)"]


def test_irrelevant_answer_is_the_inserted_sentence(qs, original):
    q = next(q for q in qs if q.vtype == "irrelevant")
    nums = [r for p in q.body for r in p.runs if r.kind == "num"]
    assert [r.label for r in nums] == list(CIRCLED)
    assert nums[q.answer].text == original.passage.variants.irrelevant.sentence
    first = q.body[0].runs[0]
    assert first.kind == "text"                       # 첫 문장에는 번호를 붙이지 않는다


def test_arrange_words_are_a_permutation(qs, original):
    q = next(q for q in qs if q.vtype == "arrange")
    s = original.passage.variants.arrange[0].s
    sentence = original.passage.en_plain(s)
    words = next(r.text for p in q.after if p.label == "단어" for r in p.runs).split(" / ")
    expected = sentence.rstrip(".").split()
    expected[0] = expected[0][0].lower() + expected[0][1:]
    assert sorted(words) == sorted(expected) and words != expected
    assert sentence not in "".join(r.text for p in q.body for r in p.runs)   # 지문에서는 빈칸
    assert q.choice_style == "write" and q.answer is None


def test_authored_types_explain_what_to_write(examples):
    p = examples[0].passage
    for vtype in ("mc", "summary", "irrelevant"):
        with pytest.raises(NotApplicable) as e:
            GENERATORS[vtype].fn(p, random.Random(0), lambda: 0)
        assert f"variants.{vtype}" in e.value.hint


def test_arrange_auto_choice_needs_review(examples):
    q = GENERATORS["arrange"].fn(examples[0].passage, random.Random(0), lambda: 0)[0]
    assert q.meta["needs_review"] is True


def test_point_metadata_carries_tags(original):
    q = build_set([original.passage], ["grammar"], seed=1, name="t").questions[0]
    for pt in q.meta["points"]:
        assert pt["tags"] and pt["right"] and pt["why"]


@pytest.mark.parametrize("why, tags", [
    ("주어의 핵심은 The effort(단수)이고 of recalling ~ 은 수식어", ["수일치"]),
    ("앞에 선행사가 없고 관계대명사 what", ["관계사"]),
    ("장소 부사구가 문장 앞에 나와 도치된 문장. 주어는 headpieces(복수)", ["수일치", "도치"]),
    ("make O C(형용사)의 수동태", ["태", "형용사·부사"]),
    ("A rather than B에서 A와 B는 병렬", ["병렬"]),
])
def test_tag_inference(why, tags):
    p = Point(kind="어법", s=1, target="x", form="[ {x} / y ]", why=why)
    assert infer(p) == tags


def test_explicit_tags_win():
    p = Point(kind="어법", s=1, target="x", form="[ {x} / y ]", why="관계대명사", tags=["특수구문"])
    assert point_tags(p) == (["특수구문"], False)
