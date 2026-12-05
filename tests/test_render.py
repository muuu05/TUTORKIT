"""렌더링 + 레이아웃 규칙 (느림: WeasyPrint)."""

import re

import pytest

from tutorkit.render import css, naesin, render, rich
from tutorkit.render.variants import render_set
from tutorkit.render.vocab import render_test
from tutorkit.rules import Context, Scope, run
from tutorkit.variants import GENERATORS, build_set

pytestmark = pytest.mark.slow

# v1.0으로 만든 PDF의 지문별 쪽수 — 디자인이 그대로인지 보는 회귀 기준
V1_PAGES = [4, 3, 3, 3, 4, 4, 4, 4, 3, 4, 4, 4]
V1_MODES = ["normal"] * 5 + ["sum02", "normal", "tight"] + ["normal"] * 4
# 위 두 줄은 파일 이름 순서(01~12) — 2026-10-31부터 자료는 낮은 번호 순서(시험 연월 → 번호)로
# 만들어지므로 파일 이름으로 짝짓는다
V1 = dict(zip([f"{i:02d}" for i in range(1, 13)], zip(V1_PAGES, V1_MODES, strict=True), strict=True))


def layout(r, kind):
    r.pdf = r.document.write_pdf()
    return run(Scope.DOCUMENT, r, Context(doc_kind=kind))


@pytest.mark.parametrize("teacher", [False, True])
def test_naesin_original_passes_layout(original, teacher):
    item = naesin.fit(original.passage)
    r = naesin.render_items([item], teacher)
    assert layout(r, "naesin") == []
    assert {"p0-start", "p0-s02", "p0-s03", "p0-end"} <= set(r.anchors)
    if not teacher:
        assert "class='ok'" not in r.html and "class='sans'" not in r.html


def test_naesin_examples_match_v1_layout(examples):
    items = naesin.autofit([L.passage for L in examples], log=lambda s: None)
    want = [V1[L.path.name[:2]] for L in examples]
    assert [it.mode for it in items] == [m for _, m in want]
    r = naesin.render_items(items, teacher=True)
    starts = [r.anchors[f"p{i}-start"] for i in range(len(items))] + [r.pages]
    assert [b - a for a, b in zip(starts, starts[1:], strict=False)] == [n for n, _ in want]
    assert layout(r, "naesin") == []


def test_variants_render_and_rules(original):
    qset = build_set([original.passage], list(GENERATORS), seed=7, name="t")
    for teacher in (False, True):
        r = render_set(qset, teacher)
        assert layout(r, "variants") == [], teacher
        assert ("class=\"sol" in r.html) == teacher
    r2 = render_set(qset, teacher=True, per_page=2, trial=True)
    assert layout(r2, "variants") == []


def test_variants_teacher_is_answer_key_only(original):
    """dev56 (선생님 2026-12-05): 교사용은 답지만 — 문제를 다시 싣지 않고 번호 · 정답 · 정답 이유."""
    qset = build_set([original.passage], list(GENERATORS), seed=7, name="t")
    s, t = render_set(qset, False), render_set(qset, True)
    assert 'class="q' not in t.html and "vbody" not in t.html            # 문제(지문 · 선지)는 없음
    assert len(re.findall(r'class="sol[ "]', t.html)) == len(qset.questions)
    assert "답지" in t.html and "keyline" in t.html
    for q in qset.questions:                                              # 정답 이유가 다 들어감
        for line in q.solution.lines:
            assert str(rich(line)) in t.html
    assert layout(t, "variants") == []
    assert t.pages < s.pages
    tr = render_set(qset, teacher=True, trial=True)                       # 시범 수업형은 그대로 (문제 바로 뒤 풀이)
    assert 'class="q' in tr.html and 'class="sol' in tr.html


def test_variants_two_per_page_halves_paper(original):
    """dev53: per_page=2는 촘촘한 배치 — 모의고사 길이 지문이면 한 쪽에 두 문항씩 (프린트 비용)."""
    import collections

    qset = build_set([original.passage], list(GENERATORS), seed=7, name="t")
    r = render_set(qset, teacher=False, per_page=2)
    assert layout(r, "variants") == []
    starts = collections.Counter(v for k, v in r.anchors.items() if k.endswith("-start") and k.startswith("q"))
    assert len(r.document.pages) <= (len(qset.questions) + 1) // 2 + 1
    assert max(starts.values()) >= 2


def test_grayscale_rule_catches_color():
    html = "<html><body><p style='color:#c00'>빨간 글자</p></body></html>"
    r = render("naesin", "teacher", html, css("naesin.css"), units=[])
    r.pdf = r.document.write_pdf()
    assert "L403" in {v.rule for v in run(Scope.DOCUMENT, r, Context(doc_kind="naesin"))}


def test_box_and_spacing_rules_catch_css():
    bad = css("naesin.css")[0] + "\n.full { border: 1pt solid #000; line-height: 1.4; }"
    r = render("naesin", "teacher", "<html><body></body></html>", [bad], units=[])
    rules = {v.rule for v in run(Scope.DOCUMENT, r, Context(doc_kind="naesin"))}
    assert {"L404", "L405"} <= rules


def test_answer_marks_on_problem_pages_are_caught(original):
    qset = build_set([original.passage], ["grammar"], seed=1, name="t")
    r = render_set(qset, teacher=False)
    r.html = r.html.replace('<div class="vbody">', '<div class="vbody"><span class="is-answer">③</span>')
    assert "L406" in {v.rule for v in run(Scope.DOCUMENT, r, Context(doc_kind="variants"))}


def test_vocab_renders():
    import json
    from pathlib import Path

    from tutorkit.vocab import prepared

    t = json.loads((Path(__file__).parent.parent / "examples/vocab/day29-39_t1.json").read_text(encoding="utf-8"))
    ctx = Context(doc_kind="vocab")
    assert run(Scope.VOCAB, t, ctx) == []
    r = render_test(prepared(t))
    assert layout(r, "vocab") == []
    assert r.pages >= 2


def test_report_pdf_is_grayscale(tmp_path, original, examples):
    from tutorkit import bank as B
    from tutorkit import report as R

    qset = build_set([original.passage], ["grammar", "grammar-abc", "order"], seed=2, name="리포트")
    sid, _, _ = B.save_set(qset, tmp_path, "2026-10-01")
    banked = B.load_set(tmp_path, sid)
    B.record(tmp_path, "학생A", banked, [1, 2, 3], "2026-10-01")
    con = B.open_index(tmp_path)
    rep = R.build_report(con, "학생A")
    r = R.render_pdf(rep, R.recommend(con, "학생A", examples))
    assert layout(r, "report") == []
    assert "학생A" in r.html and "다음 수업 제안" in r.html


@pytest.mark.slow
def test_section03_autofit_when_reasons_are_long():
    """근거가 길어 03이 두 쪽에 걸치면 03만 촘촘하게 (dev41, 2026.10 고2 39 · 40번 L402). 예시 지문은 그대로."""
    from tutorkit.io import load_passage
    from tutorkit.render import naesin, page_of

    from .conftest import EXAMPLES

    base = load_passage(EXAMPLES / "naesin" / "01_2211_21.json").passage
    assert naesin.fit(base).pts_tight is False
    p = base.model_copy(deep=True)
    for pt in p.points:
        pt.why += " 이 표현은 앞뒤 문장의 흐름과 대조해 확인한다." * 3
    item = naesin.fit(p)
    r = naesin.render_items([item], teacher=True)
    assert item.pts_tight and page_of(r, "p0-s03") == page_of(r, "p0-end")
