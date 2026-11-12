import re

import pytest

from tutorkit.cli import check_data
from tutorkit.rules import REGISTRY, Context, Scope, catalog_markdown, run


def ids(L, ctx=None):
    return {v.rule for v in run(Scope.PASSAGE, L, ctx or Context())}


def test_examples_and_original_are_clean(examples, original):
    rep = check_data([*examples, original], Context())
    assert rep.violations == [], rep.format()


def test_rule_ids_are_stable_and_categorized():
    for rid, r in REGISTRY.items():
        assert re.fullmatch(r"[DSPLVWMU]\d{3}", rid)
        assert r.title and r.check
    md = catalog_markdown()
    assert all(rid in md for rid in REGISTRY)


@pytest.mark.parametrize("mutate, rule", [
    (lambda d: d["sents"].__setitem__(1, [d["sents"][1][0].replace("[[1|", "[[2|"), d["sents"][1][1]]), "D101"),
    (lambda d: d["points"].pop(), "D102"),
    (lambda d: d["points"][0].__setitem__("s", 3), "D103"),
    (lambda d: d["points"][0].__setitem__("form", "forgetting plays an active role"), "D104"),
    (lambda d: d["sents"][0].__setitem__(1, " "), "D105"),
    (lambda d: d.__setitem__("done", "정답 <b>A</b>"), "D107"),
    (lambda d: d["sents"][0].__setitem__(0, "Most of us [[7|assume"), "D108"),
    (lambda d: d["points"][0].__setitem__("target", "play"), "D109"),
    (lambda d: d["points"][0].__setitem__("form", "forgetting [ {played} / playing ] an active role"), "D110"),
    (lambda d: d.__setitem__("summary", None), "D111"),
    (lambda d: d["summary"]["flow"].append(["9~12", "범위 밖"]), "D113"),
    (lambda d: d.__setitem__("para", [99]), "D114"),
    (lambda d: d.__setitem__("note", "") or d["summary"].__setitem__("gist", "제한 시간 2분 안에 풀기"), "D115"),
    (lambda d: d.__setitem__("keys", ["not in passage"]), "D116"),
    (lambda d: d["variants"]["blank"][0].__setitem__("answer", "a filter that is missing"), "D117"),
    (lambda d: d["variants"].__setitem__("order", {"split": [5, 3, 7]}), "D117"),
])
def test_each_data_rule_fires(make, raw_original, mutate, rule):
    mutate(raw_original)
    assert rule in ids(make(raw_original))


def test_points_count_is_a_warning(make, raw_original):
    raw_original["points"] = raw_original["points"][:4]
    for i, (en, ko) in enumerate(raw_original["sents"]):   # 번호표도 4개만 남긴다
        raw_original["sents"][i] = [re.sub(r"\[\[(5|6)\|(.+?)\]\]", r"\2", en), ko]
    vs = run(Scope.PASSAGE, make(raw_original), Context())
    assert {v.rule for v in vs} == {"D106"}
    assert all(v.severity.value == "warn" for v in vs)


def test_rules_ignore_in_data(make, raw_original):
    raw_original["keys"] = ["missing phrase"]
    raw_original["rules_ignore"] = ["D116"]
    L = make(raw_original)
    assert "D116" not in {v.rule for v in run(Scope.PASSAGE, L, Context(), ignore=L.passage.rules_ignore)}


def test_distribution_profile(original, examples):
    assert "P302" not in ids(examples[0])
    assert "P302" in ids(examples[0], Context(profile="distribute"))
    assert "P302" not in ids(original, Context(profile="distribute"))


def test_transcription_rule(examples):
    L = examples[1]
    p = L.passage
    from tutorkit import markup

    good = " ".join(markup.plain(en) for en, _ in p.sents)
    ctx = Context(sources={f"{p.exam_short}|{p.no}": good})
    assert not run(Scope.SOURCE, L, ctx)
    bad = good.replace("specialized", "specialised")
    ctx = Context(sources={f"{p.exam_short}|{p.no}": bad})
    assert [v.rule for v in run(Scope.SOURCE, L, ctx)] == ["S201"]


def test_duplicate_passages(examples):
    vs = run(Scope.PASSAGES, [examples[0], examples[0]], Context())
    assert [v.rule for v in vs] == ["D120"]


def test_d121_long_reasons_warn(original):
    p = original.passage.model_copy(deep=True)
    for pt in p.points:
        pt.why = "가" * 250


    import dataclasses

    vs = run(Scope.PASSAGE, dataclasses.replace(original, passage=p), Context())
    assert any(v.rule == "D121" for v in vs)
    assert not any(v.rule == "D121" for v in run(Scope.PASSAGE, original, Context()))
