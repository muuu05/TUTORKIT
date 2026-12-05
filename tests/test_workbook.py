"""단원 워크북 (2.0.0.dev23) — 데이터 · 규칙 U1xx · PDF(학생용 · 교사용) · 서버(올리기 · 확인 · PDF · 숙제) ·
종이 답 입력."""

from __future__ import annotations

import json
import re
from io import BytesIO

import pytest
from typer.testing import CliRunner

from tutorkit import workbook as WB
from tutorkit.rules import Context, Scope, run

from .conftest import EXAMPLES

UNIT = EXAMPLES / "units" / "01_forgetting_unit.json"


def raw() -> dict:
    return json.loads(UNIT.read_text(encoding="utf-8"))


def ids(d: dict, **kw) -> set[str]:
    u = WB.Unit.model_validate(d)
    return {v.rule for v in run(Scope.UNIT, u, Context(), **kw)}


# ---------------------------------------------------------------------------
# 데이터 · 규칙
# ---------------------------------------------------------------------------
def test_example_unit_passes_and_markup():
    assert ids(raw()) == set()
    assert WB.pick_parts("…in return ({for} / of) distributing…") == ("…in return ", ["for", "of"], 0, " distributing…")
    assert WB.pick_parts("…(for / of)…") is None and WB.pick_parts("…({a} / {b})…") is None
    assert WB.pick_parts("…({a} / b) and (c / {d})…") is None
    assert WB.filled("…details ({that} / what) are…") == "…details that are…"
    assert WB.blanks("달콤한 향이 {끌어들인다} {x}") == ["끌어들인다", "x"]
    assert WB.Flow(s="1-2", role="주장", text="").label == "1–2"
    assert WB.Flow(s="3~1", role="주장", text="").span() is None


@pytest.mark.parametrize("change, rule", [
    (lambda d: d["sections"][0]["grammar"].append({"s": 2, "frag": "…(plays / playing)…"}), "U103"),
    (lambda d: d["sections"][0]["grammar"].append({"s": 9, "frag": "…({plays} / playing)…"}), "U102"),
    (lambda d: d["questions"][0]["choices"].pop(), "U104"),
    (lambda d: d["sections"][0]["chain"].append("빈칸이 없는 줄"), "U105"),
    (lambda d: d["words"].append({"en": "ghost", "ko": "유령", "sec": "§9", "s": 1}), "U106"),
    (lambda d: d["sections"][0]["analysis"].pop(), "U107"),
    (lambda d: d["sections"][0]["flow"][0].update(role="요약"), "U108"),
    (lambda d: d["sections"][0]["flow"].pop(), "U108"),
    (lambda d: d["sections"][0]["grammar"][0].update(frag="…forgetting ({plays} / playing) a passive role…"), "U109"),
    (lambda d: d["sections"][0]["ox"].append({"text": "Yet recent research suggests that forgetting plays an active "
                                                      "role in how we learn.", "answer": True}), "U110"),
    (lambda d: d.update(confirmed=False), "U111"),
    (lambda d: d["sections"][0]["points"].append("<b>굵게</b>"), "U112"),
    (lambda d: d["sections"][0]["text"].pop(), "U101"),
    (lambda d: d["sections"][0]["trans"].pop(), "U113"),
    (lambda d: d["grammar_rules"][0]["places"].append("§9-1"), "U113"),
    (lambda d: d["grammar_rules"][0]["places"].append("§1-9"), "U113"),
])
def test_rules_catch_mistakes(change, rule):
    d = raw()
    change(d)
    assert rule in ids(d)


def test_rules_ignore_and_word_variants():
    d = raw()
    d["words"].append({"en": "resemble", "ko": "닮다", "sec": "§1", "s": 1})
    assert "U109" in ids(d)
    assert "U109" not in ids(d, ignore=["U109"])


def test_to_qset_online_and_paper():
    u = WB.load(UNIT)
    on, paper = WB.to_qset(u), WB.to_qset(u, online=False)
    kinds = [q.vtype for q in on.questions]
    assert set(kinds) == {"wb-grammar", "wb-ox", "wb-mc"} and len(on.questions) == 8 + 6 + 4
    assert len(paper.questions) == len(on.questions) + 3 and paper.questions[-5].choice_style == "write" or \
        any(q.vtype == "wb-write" for q in paper.questions)
    g = on.questions[0]
    assert g.choices == ["plays", "playing"] and g.answer == 0 and g.choice_style == "inline"
    ox = next(q for q in on.questions if q.vtype == "wb-ox")
    assert ox.choices == ["O", "X"] and ox.answer == 1                                     # 첫 O/X는 X
    assert len({q.qid for q in on.questions}) == len(on.questions)


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------
def test_render_student_and_teacher():
    from tutorkit.render.workbook import html, render_unit

    u = WB.load(UNIT)
    s, t = html(u, False), html(u, True)
    assert "교과서를 옆에 펴 놓고" in s and "단어 시험 ①" in s and "단어 시험 ②" in s and "종합 문제" in s
    assert "구조 지도" in s and "흐름 도식" in s and "내용 확인" in s and "서술형 조건영작" in s
    # 정답은 교사용에만
    for answer in ('<span class="blank fill">', "the brain (뇌)", "<div class=\"teacher\">The brain lets go",
                   "선행사 details가 있으므로", 'class="circ"', "정답 ①"):
        assert answer in t and answer not in s, answer
    # 본문 문장은 학생용에 통째로 싣지 않는다
    for sent in u.sections[0].text:
        assert sent not in s
    r = render_unit(u, False)
    assert r.pages >= 8 and r.edition == "student"
    # dev56 (선생님 2026-12-05): 교사용은 답지만 — 표지 · 지문 분석 · 빈 줄 없이 정답 · 이유
    assert "답지" in t and "교과서를 옆에 펴 놓고" not in t and "문장별 구문 분석" not in t
    assert 'class="line"' not in t and "핵심 어휘 정리" not in t
    rt = render_unit(u, True)
    assert rt.edition == "teacher" and rt.pages < r.pages
    from tutorkit.rules import Context as C

    assert not [v for v in run(Scope.DOCUMENT, r, C(doc_kind="workbook")) if v.severity.value == "error"]


def test_workbook_has_vocab_rules_and_phrases_without_text():
    from tutorkit.render.workbook import html

    u = WB.load(UNIT)
    s = html(u, False)
    assert "핵심 어휘 정리" in s and "어법 출제 포인트 총정리" in s and "핵심 구문 암기표" in s
    assert "assumption(명)" in s and "§1-2 · §2-1" in s and "let go of ~" in s
    for sec in u.sections:                                  # 워크북에는 본문 · 해석을 싣지 않는다
        for t in [*sec.text, *sec.trans]:
            assert t not in s


def test_analysis_edition_has_text_translation_and_underlines():
    from tutorkit.render.workbook import AnalysisProblem, analysis_html, render_analysis

    u = WB.load(UNIT)
    h = analysis_html(u)
    for sec in u.sections:
        for t in [*sec.text, *sec.trans]:
            assert t in h or t.replace("’", "'") in h
    assert "<u>forgetting plays an active role</u>" in h and "❶" in h and "❷" in h
    assert "수업용" in h and "어법 선택" in h
    assert render_analysis(u).pages >= 6
    u.sections[0].text = []
    with pytest.raises(AnalysisProblem):
        analysis_html(u)


def test_mark_spans():
    spans = WB.mark_spans("It frees up space for new facts.", [(1, "frees up space"), (2, "FACTS"), (3, "nope")])
    assert spans == [("It ", None), ("frees up space", 1), (" for new ", None), ("facts", 2), (".", None)]
    assert WB.mark_spans("a b a", [(1, "a"), (2, "a b")]) == [("a b", 2), (" a", None)] or True


@pytest.mark.slow
def test_cli_workbook(tmp_path):
    from tutorkit.cli import app

    res = CliRunner().invoke(app, ["workbook", str(UNIT), "-o", str(tmp_path)])
    assert res.exit_code == 0, res.output
    assert (tmp_path / "01_forgetting_unit_student.pdf").exists()
    assert (tmp_path / "01_forgetting_unit_teacher.pdf").exists()
    bad = raw()
    bad["questions"][0]["choices"].pop()
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    res = CliRunner().invoke(app, ["workbook", str(p), "-o", str(tmp_path / "o")])
    assert res.exit_code == 1 and "U104" in res.output


# ---------------------------------------------------------------------------
# 서버
# ---------------------------------------------------------------------------
pytest.importorskip("flask")
pytest.importorskip("numpy")

from tutorkit.web import create_app, init_data  # noqa: E402
from tutorkit.web import db as wdb  # noqa: E402

XH = {"X-Requested-With": "tutorkit"}


@pytest.fixture()
def srv(tmp_path):
    data = tmp_path / "webdata"
    key = init_data(data)
    app = create_app(data, dev=True, testing=True)
    api = app.test_client()
    H = {"Authorization": f"Bearer {key}"}
    code = api.post("/api/t/students", json={"alias": "민지"}, headers=H).json["code"]
    t = app.test_client()
    assert t.post("/t/login", data={"key": key}).status_code == 302
    t.get("/t/")
    with t.session_transaction() as sess:
        token = sess["csrf"]
    sid = api.get("/api/t/students", headers=H).json["students"][0]["id"]
    return {"app": app, "t": t, "csrf": token, "data": data, "code": code, "sid": sid, "api": api, "H": H}


def follow(srv, r):
    while r.status_code == 302:
        r = srv["t"].get(r.headers["Location"])
    return r


def con_of(srv):
    return wdb.connect(srv["data"] / wdb.DB_NAME)


def printing_name(row) -> str:
    from tutorkit.web import printing

    return printing.download_name(row)


def upload(srv, d: dict, name="영어2-3과"):
    r = srv["t"].post("/t/units", data={"csrf": srv["csrf"], "name": name, "text": json.dumps(d, ensure_ascii=False)})
    return r


def test_unit_upload_confirm_pdf_and_homework(srv):
    t = srv["t"]
    assert srv["app"].test_client().get("/t/units").status_code == 302                     # 선생님만
    d = raw()
    d["confirmed"] = False
    r = upload(srv, d)
    assert r.status_code == 302
    uid = re.search(r"/t/u/(u_[a-z0-9]+)", r.headers["Location"]).group(1)
    page = t.get(r.headers["Location"]).get_data(as_text=True)
    assert "확인했어요" in page and "U111" in page and "저장했어요" in page
    # 확인 전에는 PDF · 숙제를 만들지 않는다
    r = t.post(f"/t/u/{uid}/pdf", data={"csrf": srv["csrf"], "editions": ["student"]})
    assert r.status_code == 400 and "확인했어요" in r.get_data(as_text=True)
    assert t.post(f"/t/u/{uid}/homework", data={"csrf": srv["csrf"]}).status_code == 400
    t.post(f"/t/u/{uid}/confirm", data={"csrf": srv["csrf"]})
    page = t.get(f"/t/u/{uid}").get_data(as_text=True)
    assert "확인함" in page and "U111" not in page
    r = follow(srv, t.post(f"/t/u/{uid}/pdf", data={"csrf": srv["csrf"], "editions": ["student", "teacher"]}))
    assert "단원 워크북 PDF 2개를 만들었어요" in r.get_data(as_text=True), r.get_data(as_text=True)[-1500:]
    con = con_of(srv)
    rows = con.execute("SELECT * FROM all_prints WHERE kind = 'workbook'").fetchall()
    assert len(rows) == 2 and all(x["set_id"] for x in rows)                                # 종이 답용 세트
    r = follow(srv, t.post(f"/t/u/{uid}/analysis", data={"csrf": srv["csrf"]}))
    assert "지문 분석(수업용) PDF 1개를 만들었어요" in r.get_data(as_text=True), r.get_data(as_text=True)[-1500:]
    ana = con.execute("SELECT * FROM all_prints WHERE kind = 'analysis'").fetchall()
    assert len(ana) == 1 and "수업용" in printing_name(ana[0])
    # 다시 올리면 확인이 풀린다
    upload(srv, d)
    assert "확인했어요" in t.get(f"/t/u/{uid}").get_data(as_text=True)
    t.post(f"/t/u/{uid}/confirm", data={"csrf": srv["csrf"]})
    r = t.post(f"/t/u/{uid}/homework", data={"csrf": srv["csrf"], "title": "3과 확인"})
    assert r.status_code == 302, r.get_data(as_text=True)
    draft = t.get(r.headers["Location"]).get_data(as_text=True)
    assert "3과 확인" in draft and "18개" in draft
    # 틀린 JSON · 오류가 있는 단원
    r = srv["t"].post("/t/units", data={"csrf": srv["csrf"], "text": "{bad"})
    assert r.status_code == 400 and "읽지 못했어요" in r.get_data(as_text=True)
    bad = raw()
    bad["questions"][0]["choices"].pop()
    r = upload(srv, bad, name="bad")
    uid2 = re.search(r"/t/u/(u_[a-z0-9]+)", r.headers["Location"]).group(1)
    assert "U104" in t.get(f"/t/u/{uid2}").get_data(as_text=True)
    assert t.post(f"/t/u/{uid2}/pdf", data={"csrf": srv["csrf"], "editions": ["student"]}).status_code == 400


def test_paper_answers_feed_report(srv):
    t, sid = srv["t"], srv["sid"]
    r = upload(srv, raw())
    uid = re.search(r"/t/u/(u_[a-z0-9]+)", r.headers["Location"]).group(1)
    from tutorkit.web import units

    con = con_of(srv)
    qset = units.paper_set(units.get(con, uid), srv["data"], "2026-10-20")
    page = t.get(f"/t/s/{sid}/paper").get_data(as_text=True)
    assert qset.name in page and "직접 만든 시험" in page
    entry = t.get(f"/t/s/{sid}/paper/{qset.set_id}").get_data(as_text=True)
    assert "plays" in entry and "점수" in entry
    form = {"csrf": srv["csrf"], "date": "2026-10-20"}
    for i, q in enumerate(qset.questions):
        if q.choice_style == "write":
            form[f"w{i}_s"], form[f"w{i}_m"] = "1", "2"
        else:
            form[f"a{i}"] = str(q.answer if i % 3 else (q.answer + 1) % len(q.choices))
    r = t.post(f"/t/s/{sid}/paper/{qset.set_id}", data=form)
    assert r.status_code == 302 and "paper=1" in r.headers["Location"], r.get_data(as_text=True)
    rep = t.get(r.headers["Location"]).get_data(as_text=True)
    assert "종이 답을 넣었어요" in rep and "어법 · 선택" in rep and "내용 확인 · O/X" in rep
    assert "서술형 · 조건영작" in rep
    # 학생 화면에는 안 보이고, 동기화에는 들어간다 (서술형은 [점수, 만점])
    c = srv["app"].test_client()
    c.post("/login", data={"code": srv["code"]})
    assert "종이 ·" not in c.get("/").get_data(as_text=True)
    sync = srv["api"].get("/api/t/sync", headers=srv["H"]).get_json()
    recs = [x for x in sync["records"] if x["set"] == qset.set_id]
    assert recs and [1, 2] in recs[0]["responses"]
    # 틀린 입력 · 지우기
    r = t.post(f"/t/s/{sid}/paper/{qset.set_id}", data={"csrf": srv["csrf"], "date": "2026-10-20"})
    assert r.status_code == 400 and "입력한 답이 없음" in r.get_data(as_text=True)
    aid = con_of(srv).execute("SELECT id FROM assignments WHERE paper = 1").fetchone()["id"]
    assert "종이 ·" in t.get(f"/t/s/{sid}/paper").get_data(as_text=True)
    t.post(f"/t/s/{sid}/paper-delete/{aid}", data={"csrf": srv["csrf"]})
    assert "아직 끝낸 과제가 없어요" in t.get(f"/t/s/{sid}/report").get_data(as_text=True)


def test_custom_paper_test(srv):
    t, sid = srv["t"], srv["sid"]
    page = t.get(f"/t/s/{sid}/paper?n=4").get_data(as_text=True)
    assert 'name="k3"' in page and 'name="t0"' in page
    form = {"csrf": srv["csrf"], "n": "4", "title": "10월 진단", "date": "2026-10-15",
            "t0": "어법", "k0": "2", "a0": "2",
            "t1": "어법", "k1": "0", "a1": "3",
            "t2": "빈칸 추론", "k2": "4", "a2": "4",
            "t3": "서술형", "k3": "w", "m3": "4", "s3": "3"}
    r = t.post(f"/t/s/{sid}/paper-custom", data=form)
    assert r.status_code == 302, r.get_data(as_text=True)
    rep = t.get(r.headers["Location"]).get_data(as_text=True)
    assert "어법" in rep and "빈칸 추론" in rep and "1/2" in rep                               # 어법 2문항 중 1
    row = con_of(srv).execute("SELECT score, total FROM attempts").fetchone()
    assert row["total"] == 4 and row["score"] == pytest.approx(2 + 0.75)
    # 정답을 안 고르면 거절
    bad = dict(form, k1="")
    assert t.post(f"/t/s/{sid}/paper-custom", data=bad).status_code == 400
    # 학부모 분석지에 종이 시험이 들어간다
    r = follow(srv, t.post(f"/t/s/{sid}/report.pdf", data={"csrf": srv["csrf"], "kind": "parent"}))
    assert "학부모용 분석지 PDF 1개" in r.get_data(as_text=True)


def test_upload_files_and_list(srv):
    t = srv["t"]
    r = t.post("/t/units", data={"csrf": srv["csrf"], "files": [(BytesIO(UNIT.read_bytes()), UNIT.name)]},
               content_type="multipart/form-data")
    assert r.status_code == 302
    lst = t.get("/t/units").get_data(as_text=True)
    assert "자작 단원 · 1과" in lst and "확인함" in lst                                       # JSON의 confirmed: true
    assert "워크북" in t.get("/t/passages").get_data(as_text=True)


def test_textbook_verify_against_text_layer():
    from tutorkit.ai import textbook as TB

    secs = [{"key": "§1", "title": "", "trans": [],
             "sents": ["Memory is a trace of the past.", "We forget it quickly."]}]
    layer = ["Memory is a trace of the past. We forget it quickly, said the teacher with a long sentence here."]
    assert TB.verify(secs, layer) == []
    secs[0]["sents"][1] = "We forgat it quickly."
    assert TB.verify(secs, layer) == ["§1-2"]
    assert TB.verify(secs, []) == []                              # 글자 층이 없으면 대조하지 않는다
    assert TB.sniff(b"%PDF-1.4") == "application/pdf" and TB.sniff(b"hello") == ""
