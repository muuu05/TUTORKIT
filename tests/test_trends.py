"""기출 경향 — 분류 이름 정리 · 세기(최근 가중) · 문항 나누기 · 연습 숙제 고르기, 그리고 서버 흐름
(지문 분류 · 내신 시험지 분류 · 고치기 · 연습 숙제 → 초안). 진짜 Claude 대신 가짜 서버(fake_claude.py)."""

from __future__ import annotations

import datetime as dt
import json
from io import BytesIO
from pathlib import Path

import pytest

from tutorkit import trends as T
from tutorkit.io import load_passage

from .conftest import EXAMPLES

NAESIN = EXAMPLES / "naesin"
GRAMMAR_P = NAESIN / "03_2211_29.json"      # 어법 판단
BLANK_P = NAESIN / "02_2211_32.json"        # 빈칸 추론
ORDER_P = NAESIN / "10_2111_37.json"        # 글의 순서
FORGET = EXAMPLES / "original" / "01_forgetting.json"


# ---------------------------------------------------------------------------
# 이름 정리
# ---------------------------------------------------------------------------
def test_type_names_are_cleaned():
    assert T.type_hint("어법 판단") == "어법" and T.type_hint("빈칸 추론(어구)") == "빈칸 추론"
    assert T.type_hint("제목 추론 (41~42 장문)") == "제목" and T.type_hint("주어진 문장의 위치") == "문장 삽입"
    assert T.type_hint("함축 의미 추론") == "함축 의미" and T.type_hint("???") == "기타"
    assert T.clean_type("빈칸추론") == "빈칸 추론" and T.clean_type("내용 일치/불일치") == "내용 일치 · 불일치"
    assert T.clean_type("없는 유형") is None
    assert T.clean_grammar(["관계사", "관계사", "동사 · 준동사", "없는영역", "어법(기타)"]) == \
        ["관계사", "동사·준동사", "어법(기타)"]
    assert T.parse_ym("2025.09 고2") == "2025-09" and T.parse_ym("2024년 6월") == "2024-06"
    assert T.parse_ym("2023 1학기 중간") == "2023-01" and T.parse_ym("중간고사") == ""
    for gens in T.TYPES.values():                       # 연결한 생성기는 모두 있는 것
        from tutorkit.variants import GENERATORS

        assert all(g.split(":")[0] in GENERATORS for g in gens)


def test_recent_exams_weigh_more():
    today = dt.date(2026, 10, 1)
    assert T.weight("2026-10", today) == pytest.approx(1.0)
    assert T.weight("2025-10", today) == pytest.approx(0.5)
    assert T.weight("2024-10", today) == pytest.approx(0.25)
    assert T.weight("", today) == 1.0 and T.weight("이상해", today) == 1.0
    items = [T.Item("어법", ["관계사"], ym="2026-09"), T.Item("어법", ["수일치"], ym="2026-09"),
             T.Item("빈칸 추론", ym="2026-09"),
             *[T.Item("글의 순서", ym="2022-09") for _ in range(3)]]          # 오래된 시험은 많아도 작게
    st = T.stats(items, today)
    assert st.items == 6 and st.grammar_items == 2
    assert [r.name for r in st.types][:2] == ["어법", "빈칸 추론"]
    assert sum(r.share for r in st.types) == pytest.approx(1.0)
    order = next(r for r in st.types if r.name == "글의 순서")
    assert order.count == 3 and order.share < 0.15
    assert {r.name: r.share for r in st.grammar} == {"관계사": pytest.approx(0.5), "수일치": pytest.approx(0.5)}


def test_allocate_is_exact():
    assert T.allocate({"a": 0.5, "b": 0.3, "c": 0.2}, 10) == {"a": 5, "b": 3, "c": 2}
    got = T.allocate({"a": 1, "b": 1, "c": 1}, 10)
    assert sum(got.values()) == 10 and sorted(got.values()) == [3, 3, 4]
    assert T.allocate({"a": 0.9, "b": 0.1, "z": 0}, 3) == {"a": 3}
    assert T.allocate({}, 5) == {} and T.allocate({"a": 1}, 0) == {}


def test_plan_picks_online_types_and_frequent_grammar():
    from tutorkit.variants import build_picks, can_make

    pool = [load_passage(p).passage for p in sorted(NAESIN.glob("*.json"))] + [load_passage(FORGET).passage]
    items = [T.Item("어법", ["관계사"]), T.Item("어법", ["관계사", "동사·준동사"]), T.Item("글의 순서"),
             T.Item("함축 의미"), T.Item("서술형", ["태"], form="서술형")]
    st = T.stats(items)
    picks, notes = T.plan(st, pool, 6, seed=3, can=can_make)
    kinds = [p.qtype for p in picks]
    assert set(kinds) <= {"어법", "글의 순서"} and kinds.count("어법") == 4 and kinds.count("글의 순서") == 2
    assert len({id(p.passage) for p in picks if p.qtype == "어법"}) == kinds.count("어법")     # 지문마다 하나
    assert any("함축 의미" in n and "서술형" in n for n in notes)                     # 온라인으로 못 내는 유형
    gshare = {r.name: r.share for r in st.grammar}
    gram = [p.passage for p in picks if p.qtype == "어법"]
    others = [p for p in pool if can_make(p, "grammar") and p not in gram]
    if others:                                                                        # 자주 나온 영역이 많은 지문부터
        assert min(T.grammar_score(p, gshare) for p in gram) >= max(T.grammar_score(p, gshare) for p in others)
    qset = build_picks([(p.passage, p.gen) for p in picks], seed=3, name="연습")
    assert len(qset.questions) == 6 and all(q.answer is not None and q.qid for q in qset.questions)
    assert [q.no for q in qset.questions] == list(range(1, 7))
    assert build_picks([(p.passage, p.gen) for p in picks], seed=3, name="연습").questions[0].qid == \
        qset.questions[0].qid                                                       # 같은 seed면 같은 문항


def test_plan_says_when_passages_run_out():
    from tutorkit.variants import can_make

    pool = [load_passage(GRAMMAR_P).passage]
    picks, notes = T.plan(T.stats([T.Item("빈칸 추론")]), pool, 5, can=can_make)
    assert picks == [] and any("빈칸 추론" in n and "0개" in n for n in notes)
    assert any("0문항까지만" in n for n in notes)


def test_fill_moves_missing_share_to_other_types():
    assert T.fill({"a": 0.5, "b": 0.3, "c": 0.2}, {"a": 1, "b": 9, "c": 9}, 10) == {"a": 1, "b": 5, "c": 4}
    assert T.fill({"a": 0.5, "b": 0.5}, {"a": 0, "b": 2}, 10) == {"b": 2}             # 지문이 다 떨어지면 거기까지
    assert T.fill({"a": 1.0}, {"a": 5}, 3) == {"a": 3}
    assert T.fill({"a": 1.0}, {}, 3) == {}
    # 빈칸 지문이 없으면 그 몫을 어법으로 — 문항 수는 그대로
    from tutorkit.variants import can_make

    pool = [load_passage(p).passage for p in sorted(NAESIN.glob("*.json"))]
    st = T.stats([T.Item("빈칸 추론"), T.Item("빈칸 추론"), T.Item("어법", ["관계사"])])
    caps = {g: sum(can_make(p, gen) for p in pool) for g, gen in (("빈칸 추론", "blank"), ("어법", "grammar"))}
    picks, notes = T.plan(st, pool, 4, can=can_make)
    if caps["빈칸 추론"] == 0 and caps["어법"] >= 4:
        assert [p.qtype for p in picks] == ["어법"] * 4 and any("다른 유형으로 채웠어요" in n for n in notes)


def test_mc_kind_filter():
    from tutorkit.variants import can_make, make_one

    p = load_passage(FORGET).passage
    kinds = {spec.kind for spec in p.variants.mc}
    for k in kinds:
        qs = make_one(p, f"mc:{k}", __import__("random").Random(0), lambda: 0)
        assert qs and all(q.meta["kind"] == k for q in qs)
    assert not can_make(p, "mc:없는것") and not can_make(p, "arrange")             # 서술형은 온라인 숙제에서 빠짐


# ---------------------------------------------------------------------------
# Claude 답 정리 (ai/classify.py)
# ---------------------------------------------------------------------------
def test_clean_item_keeps_only_known_names():
    from tutorkit.ai import classify as K

    assert K.clean_item({"no": "7", "type": "어법", "grammar": ["모름"]}) == \
        {"no": 7, "type": "어법", "form": "객관식", "grammar": ["어법(기타)"]}
    assert K.clean_item({"no": 3, "type": "이상한 유형", "grammar": ["수일치"]}, default_type="빈칸 추론")["type"] == \
        "빈칸 추론"
    assert K.clean_item({"no": 9, "type": "서술형"})["form"] == "서술형"
    assert K.clean_item("문자열") is None
    with pytest.raises(K.ClassifyError):
        K._parse("JSON이 없어요")
    assert K._parse('설명\n```json\n{"type": "주제"}\n```') == {"type": "주제"}
    task = K.passage_task(load_passage(GRAMMAR_P).passage)
    assert "[[" not in task and "<<" not in task and "원래 유형(데이터에 적힌 것): 어법" in task
    assert K.MARK in K.SYSTEM and all(t in K.SYSTEM for t in T.TYPES) and all(g in K.SYSTEM for g in T.GRAMMAR)


# ---------------------------------------------------------------------------
# 서버
# ---------------------------------------------------------------------------
pytest.importorskip("flask")

from tutorkit.web import create_app, init_data  # noqa: E402
from tutorkit.web import db as wdb  # noqa: E402

from .fake_claude import KEY, FakeClaude  # noqa: E402


@pytest.fixture()
def claude(monkeypatch):
    f = FakeClaude().start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f.base)
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    yield f
    f.httpd.shutdown()


@pytest.fixture()
def srv(tmp_path):
    data = tmp_path / "webdata"
    key = init_data(data)
    app = create_app(data, dev=True, testing=True)
    t = app.test_client()
    assert t.post("/t/login", data={"key": key}).status_code == 302
    t.get("/t/")
    with t.session_transaction() as sess:
        token = sess["csrf"]
    return {"app": app, "t": t, "csrf": token, "data": data, "key": key}


def con_of(srv):
    return wdb.connect(srv["data"] / wdb.DB_NAME)


def upload(srv, *paths):
    data = {"csrf": srv["csrf"], "files": [(BytesIO(p.read_bytes()), p.name) for p in paths]}
    r = srv["t"].post("/t/passages", data=data, content_type="multipart/form-data")
    assert r.status_code in (200, 302)


def follow(srv, r):
    while r.status_code == 302:
        r = srv["t"].get(r.headers["Location"])
    return r


def fake_paper(tmp_path, pages: int = 2) -> bytes:
    """가상의 '내신 시험지' PDF (지어낸 글) — 진짜 기출을 쓰지 않는다."""
    from weasyprint import HTML

    body = "".join(f"<section style='page-break-after:always'><h1>가상고 2학년 영어 {i + 1}쪽</h1>"
                   f"<p>{18 + i}. 다음 글의 밑줄 친 부분 중, 어법상 틀린 것은? (지어낸 연습 문장)</p></section>"
                   for i in range(pages))
    out = tmp_path / "paper.pdf"
    HTML(string=f"<html><body>{body}</body></html>").write_pdf(str(out))
    return out.read_bytes()


def test_classify_server_passages(srv, claude):
    t = srv["t"]
    upload(srv, GRAMMAR_P, BLANK_P, ORDER_P, FORGET)
    page = t.get("/t/trends").get_data(as_text=True)
    assert "분류하지 않은 기출 3개" in page                             # 자작(original) 지문은 빼고
    r = follow(srv, t.post("/t/trends/classify", data={"csrf": srv["csrf"], "model": "claude-haiku-5-5"}))
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "지문 3개 분류" in html
    rows = con_of(srv).execute("SELECT * FROM trend_items ORDER BY qtype").fetchall()
    assert sorted(r["qtype"] for r in rows) == ["글의 순서", "빈칸 추론", "어법"]
    g = next(r for r in rows if r["qtype"] == "어법")
    assert json.loads(g["grammar"]) == ["관계사", "동사·준동사"]               # 모르는 영역은 버림
    assert {r["kind"] for r in rows} == {"mock"} and all(r["ym"] for r in rows)
    assert all(b["model"] == "claude-haiku-5-5" for b in claude.got)
    usd = con_of(srv).execute("SELECT usd, calls FROM ai_usage").fetchone()
    assert usd["calls"] == 3 and usd["usd"] > 0
    # 다시 눌러도 이미 분류한 지문은 다시 사지 않는다
    calls = claude.calls
    r = t.post("/t/trends/classify", data={"csrf": srv["csrf"], "model": "claude-haiku-5-5"})
    assert "분류할 지문이 없어요" in r.get_data(as_text=True) and claude.calls == calls
    page = t.get("/t/trends?scope=mock").get_data(as_text=True)
    assert "문항 3개" in page and "어법" in page and "관계사" in page
    # 지문을 지우면 그 분류도
    con = con_of(srv)
    pid = con.execute("SELECT ref FROM trend_items WHERE qtype = '어법'").fetchone()["ref"]
    t.post(f"/t/p/{pid}/delete", data={"csrf": srv["csrf"]})
    assert con_of(srv).execute("SELECT COUNT(*) FROM trend_items").fetchone()[0] == 2
    # 학습 분석 DB에는 아무것도 넣지 않는다
    an = wdb.connect(srv["data"] / wdb.ANALYTICS_NAME)
    assert not wdb.has_table(an, "trend_items") and not wdb.has_table(an, "papers")


def test_school_paper_flow(srv, claude, tmp_path):
    t = srv["t"]
    raw = fake_paper(tmp_path)
    form = {"csrf": srv["csrf"], "pdf": (BytesIO(raw), "중간.pdf"), "grp": " 가상고   2학년 ",
            "exam": "2026 1학기 중간",
            "ym": "2026-04", "model": "claude-haiku-5-5"}
    r = follow(srv, t.post("/t/trends/paper", data=form, content_type="multipart/form-data"))
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "6문항을 분류" in html
    body = claude.got[-1]
    doc = body["messages"][0]["content"][0]
    assert doc["type"] == "document" and doc["source"]["media_type"] == "application/pdf"
    con = con_of(srv)
    p = con.execute("SELECT * FROM papers").fetchone()
    assert p["grp"] == "가상고 2학년" and p["status"] == "done" and p["pages"] == 2 and p["ym"] == "2026-04"
    assert (srv["data"] / "papers" / f"{p['id']}.pdf").exists()
    rows = con.execute("SELECT * FROM trend_items WHERE src = 'paper' ORDER BY no").fetchall()
    assert [r["no"] for r in rows] == [18, 19, 20, 21, 22, 23]                 # 같은 번호는 한 번만
    assert [r["qtype"] for r in rows] == ["어법", "어법", "빈칸 추론", "글의 순서", "서술형", "기타"]
    assert all(r["kind"] == "school" and r["grp"] == "가상고 2학년" for r in rows)
    assert rows[4]["form"] == "서술형"
    page = t.get("/t/trends?scope=grp:가상고 2학년").get_data(as_text=True)
    assert "가상고 2학년" in page and "문항 6개" in page and "관계사" in page
    # 선생님이 고친 줄은 다시 분류해도 그대로
    tid = rows[5]["id"]
    r = t.post(f"/t/trends/items/{tid}", data={"csrf": srv["csrf"], "qtype": "어휘", "grammar": [],
                                                 "grp": "가상고 2학년"})
    assert r.status_code == 302
    follow(srv, t.post(f"/t/trends/paper/{p['id']}/retry", data={"csrf": srv["csrf"], "model": "claude-haiku-5-5"}))
    rows = con_of(srv).execute("SELECT * FROM trend_items WHERE src = 'paper' ORDER BY no").fetchall()
    assert len(rows) == 6 and next(r for r in rows if r["no"] == 23)["qtype"] == "어휘"
    assert next(r for r in rows if r["no"] == 23)["edited"] == 1
    assert "고침" in t.get("/t/trends/items?scope=school").get_data(as_text=True)
    # 연습 숙제 → 초안 (지문이 있어야 문항을 만든다)
    upload(srv, GRAMMAR_P, ORDER_P, FORGET, NAESIN / "07_2206_29.json")
    r = t.post("/t/trends/practice", data={"csrf": srv["csrf"], "scope": "grp:가상고 2학년", "n": "5", "name": ""})
    assert r.status_code == 302 and "/t/d/" in r.headers["Location"]
    d = follow(srv, r).get_data(as_text=True)
    assert "기출 경향" in d and "가상고 2학년" in d
    draft = con_of(srv).execute("SELECT * FROM drafts").fetchone()
    qs = json.loads(draft["qset"])["questions"]
    assert 1 <= len(qs) <= 5 and all(q["answer"] is not None for q in qs)
    assert {q["meta"]["generator"] for q in qs} <= {"grammar", "grammar-abc", "blank", "order", "vocab", "vocab-abc"}
    assert json.loads(draft["info"])["trend"]["label"] == "가상고 2학년"
    # 지우기 — PDF와 분류 줄까지
    t.post(f"/t/trends/paper/{p['id']}/delete", data={"csrf": srv["csrf"]})
    assert not (srv["data"] / "papers" / f"{p['id']}.pdf").exists()
    assert con_of(srv).execute("SELECT COUNT(*) FROM trend_items WHERE src = 'paper'").fetchone()[0] == 0


def test_paper_checks_and_errors(srv, claude, tmp_path, monkeypatch):
    t = srv["t"]

    def post(raw, **kw):
        form = {"csrf": srv["csrf"], "pdf": (BytesIO(raw), "x.pdf"), "grp": "가상고 1학년", "exam": "", "ym": "",
                "model": "claude-haiku-5-5", **kw}
        return t.post("/t/trends/paper", data=form, content_type="multipart/form-data")

    assert "PDF 파일이 아니에요" in post(b"hello").get_data(as_text=True)
    assert "학교 · 학년 칸" in post(fake_paper(tmp_path, 1), grp=" ").get_data(as_text=True)
    monkeypatch.setattr("tutorkit.ai.classify.MAX_PAGES", 1)
    assert "쪽이 너무 많아요" in post(fake_paper(tmp_path, 2)).get_data(as_text=True)
    monkeypatch.setattr("tutorkit.ai.classify.MAX_PAGES", 40)
    claude.mode = "classify_garbage"
    r = follow(srv, post(fake_paper(tmp_path, 1)))
    assert "JSON을 찾지 못했어요" in r.get_data(as_text=True)
    assert con_of(srv).execute("SELECT status FROM papers").fetchone()["status"] == "error"
    monkeypatch.setenv("TUTORKIT_AI_MONTHLY_USD", "0")
    assert "상한을 넘어요" in post(fake_paper(tmp_path, 1)).get_data(as_text=True)
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert "API 키가 없어요" in post(fake_paper(tmp_path, 1)).get_data(as_text=True)


def test_practice_without_items_explains(srv):
    r = srv["t"].post("/t/trends/practice", data={"csrf": srv["csrf"], "scope": "all", "n": "10"})
    assert r.status_code == 400 and "분류한 문항이 없어요" in r.get_data(as_text=True)
    assert srv["app"].test_client().get("/t/trends").status_code == 302                # 선생님만
    assert srv["t"].post("/t/trends/classify", data={"model": "x"}).status_code == 400   # CSRF 없음


def test_edit_item_rejects_unknown_type(srv, claude):
    upload(srv, GRAMMAR_P)
    follow(srv, srv["t"].post("/t/trends/classify", data={"csrf": srv["csrf"], "model": "claude-haiku-5-5"}))
    tid = con_of(srv).execute("SELECT id FROM trend_items").fetchone()["id"]
    r = srv["t"].post(f"/t/trends/items/{tid}", data={"csrf": srv["csrf"], "qtype": "없는유형"})
    assert r.status_code == 400 and "모르는 유형" in r.get_data(as_text=True)
    r = srv["t"].post(f"/t/trends/items/{tid}", data={"csrf": srv["csrf"], "qtype": "어법", "grammar": []})
    assert json.loads(con_of(srv).execute("SELECT grammar FROM trend_items").fetchone()["grammar"]) == ["어법(기타)"]
    srv["t"].post(f"/t/trends/items/{tid}", data={"csrf": srv["csrf"], "delete": "1"})
    assert con_of(srv).execute("SELECT COUNT(*) FROM trend_items").fetchone()[0] == 0


def test_schools_flow(srv, claude, tmp_path):
    """학교 만들기 → 시험지를 학교에서 올리기 → 스타일 숫자 · 학생 연결 · 이름 바꾸기 · 지우기."""
    t, csrf = srv["t"], srv["csrf"]
    r = t.post("/t/schools", data={"csrf": csrf, "name": " 가상고 "})
    assert r.status_code == 302
    sid = r.headers["Location"].rsplit("/", 1)[1]
    assert "이미 있어요" in t.post("/t/schools", data={"csrf": csrf, "name": "가상고"}).get_data(as_text=True)
    form = {"csrf": csrf, "pdf": (BytesIO(fake_paper(tmp_path)), "x.pdf"), "exam": "2026 1학기 중간", "ym": "2026-04",
            "model": "claude-haiku-5-5"}
    r = follow(srv, t.post(f"/t/school/{sid}/paper", data=form, content_type="multipart/form-data"))
    assert "6문항을 분류" in r.get_data(as_text=True)
    page = t.get(f"/t/school/{sid}").get_data(as_text=True)
    assert "시험 1회 · 문항 6개" in page and "서술형 17%" in page
    # 학생에게 학교를 정하면 보충 자료지의 기본 묶음이 그 학교
    t.post("/t/students", data={"csrf": csrf, "alias": "가나"})
    stu = con_of(srv).execute("SELECT id FROM students").fetchone()["id"]
    assert t.post(f"/t/s/{stu}/school", data={"csrf": csrf, "school_id": sid}).status_code == 302
    rep = t.get(f"/t/s/{stu}/report").get_data(as_text=True)
    assert '<option value="grp:가상고" selected>' in rep
    assert "가나" in t.get(f"/t/school/{sid}").get_data(as_text=True)
    # 이름 바꾸면 시험지 · 분류 줄의 묶음도 같이
    assert t.post(f"/t/school/{sid}", data={"csrf": csrf, "name": "새빛고", "note": "서술형 많음"}).status_code == 302
    con = con_of(srv)
    assert {r["grp"] for r in con.execute("SELECT grp FROM papers")} == {"새빛고"}
    assert {r["grp"] for r in con.execute("SELECT grp FROM trend_items")} == {"새빛고"}
    # 지울 때는 이름을 그대로 적어야 하고, 시험지는 남는다
    assert t.post(f"/t/school/{sid}/delete", data={"csrf": csrf, "confirm_name": "틀림"}).status_code == 400
    assert t.post(f"/t/school/{sid}/delete", data={"csrf": csrf, "confirm_name": "새빛고"}).status_code == 302
    con = con_of(srv)
    assert con.execute("SELECT COUNT(*) AS n FROM papers").fetchone()["n"] == 1
    assert con.execute("SELECT school_id FROM students").fetchone()["school_id"] == ""


# ---------------------------------------------------------------------------
# 교과서 사진 · PDF → 단원
# ---------------------------------------------------------------------------
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64


def _textbook(srv, **kw):
    form = {"csrf": srv["csrf"], "name": "영어II 3과", "book": "", "write": "1", "model": "claude-haiku-5-5",
            "files": [(BytesIO(PNG), "p1.png")], **kw}
    return srv["t"].post("/t/textbook", data=form, content_type="multipart/form-data")


def test_textbook_upload_reads_and_writes(srv, claude):
    t = srv["t"]
    r = follow(srv, _textbook(srv))
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "영어II 3과" in html
    assert "사진에서 읽은 글이에요" in html                 # PNG에는 글자 층이 없으니 대조하라는 안내
    con = con_of(srv)
    row = con.execute("SELECT * FROM units").fetchone()
    body = json.loads(row["body"])
    assert row["license"] == "restricted" and row["confirmed_at"] is None and body["confirmed"] is False
    assert all("TAMPERED" not in x for s in body["sections"] for x in s["text"])      # 본문은 읽은 그대로 잠김
    assert body["sections"][0]["trans"] and body["sections"][0]["analysis"]           # 해석(지면에 있던 것) + 풀이
    img = claude.got[0]["messages"][0]["content"][0]
    assert img["type"] == "image" and img["source"]["media_type"] == "image/png"
    assert con.execute("SELECT calls FROM ai_usage").fetchone()["calls"] >= 2
    # 풀이 없이 본문만 → 단원 화면에 [풀이 쓰기]
    r = follow(srv, _textbook(srv, name="본문만", write="0"))
    assert "풀이 쓰기" in r.get_data(as_text=True)
    uid = con_of(srv).execute("SELECT id FROM units WHERE name = '본문만'").fetchone()["id"]
    r = follow(srv, t.post(f"/t/u/{uid}/solutions", data={"csrf": srv["csrf"], "model": "claude-haiku-5-5"}))
    assert r.status_code == 200
    got = con_of(srv).execute("SELECT body FROM units WHERE id = ?", (uid,)).fetchone()["body"]
    assert json.loads(got)["sections"][0]["analysis"]


def test_textbook_no_translation_stays_empty(srv, claude):
    claude.textbook_trans = False
    follow(srv, _textbook(srv, write="0"))
    body = json.loads(con_of(srv).execute("SELECT body FROM units").fetchone()["body"])
    assert all(s["trans"] == [] for s in body["sections"])           # 해석을 지어내지 않는다


def test_textbook_checks(srv, claude, monkeypatch):
    assert "사진(JPG" in _textbook(srv, files=[(BytesIO(b"hello"), "x.png")]).get_data(as_text=True)
    assert "골라 주세요" in _textbook(srv, files=[]).get_data(as_text=True)
    assert "이름을 적어" in _textbook(srv, name=" ").get_data(as_text=True)
    claude.mode = "textbook_garbage"
    r = follow(srv, _textbook(srv))
    assert "JSON을 찾지 못했어요" in r.get_data(as_text=True)
    assert con_of(srv).execute("SELECT COUNT(*) AS n FROM units").fetchone()["n"] == 0
    monkeypatch.setenv("TUTORKIT_AI_MONTHLY_USD", "0")
    assert "상한을 넘어요" in _textbook(srv).get_data(as_text=True)


def test_textbook_unit_to_passages(srv, claude):
    t = srv["t"]
    follow(srv, _textbook(srv, write="0"))
    uid = con_of(srv).execute("SELECT id FROM units").fetchone()["id"]
    r = t.post(f"/t/u/{uid}/passages", data={"csrf": srv["csrf"]})
    assert r.status_code == 200
    con = con_of(srv)
    rows = con.execute("SELECT name, license, body FROM passages ORDER BY name").fetchall()
    assert len(rows) == 2 and {x["license"] for x in rows} == {"restricted"}
    assert json.loads(rows[0]["body"])["sents"][0][1]                          # 해석도 단원에 있던 그대로
    # 교과서 본문은 기출이 아니라 분류 대상에서 빠진다
    from tutorkit.web import trends as TR
    assert TR.unclassified(con) == []
    # 해석이 없으면 만들지 않는다
    claude.textbook_trans = False
    follow(srv, _textbook(srv, name="해석없음", write="0"))
    uid2 = con_of(srv).execute("SELECT id FROM units WHERE name = '해석없음'").fetchone()["id"]
    r = t.post(f"/t/u/{uid2}/passages", data={"csrf": srv["csrf"]})
    assert r.status_code == 400 and "해석이 없는 문장" in r.get_data(as_text=True)


def test_textbook_passage_author(srv, claude):
    """교과서 지문(본문 · 해석만) → [데이터 쓰기] → 출제 포인트 · 요지 · 변형 · 장면이 채워지고 유형 · 제목은 그대로."""
    from tutorkit import markup

    from .fake_claude import FORGET

    d = json.loads(FORGET.read_text(encoding="utf-8"))
    body = {"schema": d["schema"], "exam": "교과서 6과", "exam_short": "교과서", "no": 2, "type": "교과서",
            "title": "2001: A Space Odyssey", "license": "restricted",
            "sents": [[markup.plain(en), ko] for en, ko in d["sents"]]}
    t = srv["t"]
    t.post("/t/passages", data={"csrf": srv["csrf"], "name": "교과서_6과_2",
                                "text": json.dumps(body, ensure_ascii=False)})
    con = con_of(srv)
    pid = con.execute("SELECT id FROM passages").fetchone()["id"]
    page = t.get(f"/t/p/{pid}").get_data(as_text=True)
    assert "D112" not in page and "데이터 쓰기" in page                 # 교과서는 '정답 반영' 검사 제외
    r = follow(srv, t.post(f"/t/p/{pid}/author", data={"csrf": srv["csrf"]}))
    assert r.status_code == 200
    got = json.loads(con_of(srv).execute("SELECT body, origin FROM passages WHERE id = ?", (pid,)).fetchone()["body"])
    assert got["points"] and got["summary"]["gist"]
    assert got["type"] == "교과서" and got["title"] == "2001: A Space Odyssey" and got["done"] == ""
    assert "type: 교과서" in claude.got[-1]["messages"][0]["content"][-1]["text"]


def test_angle_title_is_not_html(srv):
    from tutorkit import markup

    assert markup.html_tags("영화 <Minority Report>는") == []
    assert markup.html_tags("<b>굵게</b>") == ["<b>", "</b>"]


# ---------------------------------------------------------------------------
# 유형 × 난이도 변형 문제 (ai/craft.py)
# ---------------------------------------------------------------------------
def test_craft_verify_rejects_changed_text():
    from tutorkit.ai import craft as K

    orig = "Memory fades over time. We forget most things quickly."
    assert K.verify("title:고등(상)", {"text": orig, "choices": list("abcde"), "answer": 1, "why": ["x"]}, orig) == []
    bad = K.verify("title:고등(상)", {"text": orig.replace("most", "many"), "choices": list("abcde"), "answer": 1,
                                       "why": ["x"]}, orig)
    assert any("원문과 달라요" in e for e in bad)
    q = {"text": "[①|Memory] [②|fade] over [③|time]. We [④|forget] most [⑤|things] quickly.", "fix": "fades",
         "answer": 2, "why": ["수일치"]}
    assert K.verify("grammar:밑줄", q, orig) == []
    assert K.verify("grammar:밑줄", {**q, "answer": 3}, orig)              # 다른 번호를 고치면 원문과 다름


def test_craft_why_follows_shuffled_choices():
    """선지를 섞으면 해설의 ①~⑤도 같은 선지를 가리켜야 한다 (2026-11-22 승우 변형 해설 번호 어긋남)."""
    from tutorkit.ai import craft as K
    p = load_passage(FORGET).passage
    text = " ".join(p.en_plain(i) for i in range(1, len(p.sents) + 1))
    choices = ["A title", "B title", "C title", "D title", "E title"]
    q = {"text": text, "choices": choices, "answer": 4,
         "why": ["④가 글 전체를 아우릅니다.", "①은 A, ②는 B, ③은 C, ⑤는 E라서 틀립니다."]}
    for k in range(5):
        got = K.to_question("title:고등(상)", q, p, lambda k=k: k)
        assert got.answer == k and got.choices[k] == "D title"
        first, rest = got.solution.lines[0], got.solution.lines[1]
        assert first.startswith(K.CIRCLED[k])                         # 정답 번호
        for letter in "ABCE":                                            # 오답 설명도 그 선지를 가리킴
            i = got.choices.index(f"{letter} title")
            assert f"{K.CIRCLED[i]}" in rest and rest.index(K.CIRCLED[i]) < rest.index(f" {letter}")
    # 숫자로 쓴 번호('3번이 불일치', '1번은')도 바꾸고, 출처('교과서 3번')는 그대로
    m = {**q, "answer": 3, "why": ["3번이 불일치이다.", "1번은 A, 2번은 B와 일치. 교과서 3번 참고"]}
    got = K.to_question("mismatch:고등(상)", m, p, lambda: 0)
    assert got.choices[0] == "C title"
    assert got.solution.lines[0].startswith("①이") and got.solution.lines[1].startswith("②은 A, ③은 B")
    assert "교과서 3번" in got.solution.lines[1]
    # 요약(조합)도 같은 규칙
    combos = [["a", "1"], ["b", "2"], ["c", "3"], ["d", "4"], ["e", "5"]]
    s = {"text": text, "after": "In short, (A) leads to (B).", "combos": combos,
         "answer": 1, "why": ["①이 맞고 ②는 틀림"]}
    got = K.to_question("summary:고등(상)", s, p, lambda: 3)
    assert got.combos[3] == ["a", "1"] and got.solution.lines[0].startswith("④이 맞고 ①는")


def test_craft_page_and_job(srv, claude):
    t = srv["t"]
    upload(srv, FORGET)
    pid = con_of(srv).execute("SELECT id FROM passages").fetchone()["id"]
    page = t.get(f"/t/craft?p={pid}&preset=exam").get_data(as_text=True)
    assert "유형 × 난이도" in page and 'value="1"' in page
    form = {"csrf": srv["csrf"], "pid": pid, "model": "claude-haiku-5-5", "name": "시험 대비"}
    from tutorkit.ai import craft as K
    for c in K.CELLS:
        form["c:" + c] = "1"
    form["c:title:고등(상)"] = "2"
    claude.mode = "craft_bad_first"
    r = follow(srv, t.post("/t/craft", data=form))
    html = r.get_data(as_text=True)
    assert r.status_code == 200, html[:2000]
    con = con_of(srv)
    d = con.execute("SELECT * FROM drafts").fetchone()
    q = json.loads(d["qset"])["questions"]
    kinds = {x["meta"]["craft"] for x in q}
    assert len(q) == len(K.CELLS) + 1 and kinds == set(K.CELLS)
    assert claude.calls >= 4                                            # 첫 답이 원문과 달라 고쳐 쓰기
    ans = [x["answer"] for x in q if x["choice_style"] in ("text", "combo") and x["vtype"] != "order"]
    assert len(set(ans)) >= 3                                           # 정답 번호를 서버가 고르게
    assert "(A) – (B)" not in "".join(q[0]["choices"])
    # 미리보기에 정답 표시가 없고, 너무 많으면 막는다
    form2 = {**form, "c:title:고등(상)": "10", "c:blank:절 빈칸": "10", "c:etc:순서": "10", "c:etc:삽입": "10"}
    form2.update({f"c:{c}": "10" for c in K.CELLS[:6]})
    assert "까지예요" in t.post("/t/craft", data=form2).get_data(as_text=True)
    # dev57 실전 시험지형: 칸 합이 곧 전체 문항 수 (지문 1개 × 칸 합 3 = 3문항)
    form3 = {"csrf": srv["csrf"], "pid": pid, "model": "claude-haiku-5-5", "name": "실전형", "layout": "exam",
             "c:title:고등(상)": "1", "c:gist:고등(상)": "1", "c:etc:순서": "1"}
    claude.mode = ""
    follow(srv, t.post("/t/craft", data=form3))
    d3 = con.execute("SELECT * FROM drafts ORDER BY created_at DESC, rowid DESC").fetchone()
    q3 = json.loads(d3["qset"])["questions"]
    assert {x["meta"]["craft"] for x in q3} == {"title:고등(상)", "gist:고등(상)", "etc:순서"} and len(q3) == 3


# ---------------------------------------------------------------------------
# 단어 (web/vocab.py)
# ---------------------------------------------------------------------------
def test_vocab_parse_and_forms():
    from tutorkit.web import vocab as V

    rows = V.parse_list("DAY 01\nprovide\ndevelop, 개발하다\nday,word,meaning\n2,cultural,문화의\n"
                        "DAY 3\nimprove - 향상시키다")
    assert [(r["day"], r["word"], r["meaning"]) for r in rows] == [
        (1, "provide", ""), (1, "develop", "개발하다"), (2, "cultural", "문화의"), (3, "improve", "향상시키다")]
    assert V.forms("decide").search("She decided to go") and V.forms("carry").search("he carried it")
    assert V.forms("stop").search("it stopped") and not V.forms("art").search("a smart idea")


def test_vocab_flow(srv, claude):
    """목록 올리기 → 지문 문맥 · 뜻 채우기 → 학생 계획 → 오늘의 단어(맞힘 · 틀림 · 다시) → 선생님 숫자 · 종이 시험."""
    t, csrf = srv["t"], srv["csrf"]
    upload(srv, FORGET)                                          # 문맥 문장을 찾을 지문
    text = "DAY 01\nmemory\nforget\nlearning, 학습\nrecall\nfilter\nstudent"
    r = t.post("/t/vocab", data={"csrf": csrf, "name": "수능 필수", "text": text})
    assert r.status_code == 302
    lid = r.headers["Location"].split("/t/vocab/")[1].split("?")[0]
    con = con_of(srv)
    w = {x["word"]: x for x in con.execute("SELECT * FROM words")}
    assert "forget" in w["forget"]["ctx_en"].lower() and w["forget"]["ctx_src"]          # 지문 속 문장 · 출처
    r = follow(srv, t.post(f"/t/vocab/{lid}/fill", data={"csrf": csrf, "model": "claude-haiku-5-5"}))
    assert r.status_code == 200
    w = {x["word"]: x for x in con_of(srv).execute("SELECT * FROM words")}
    assert all(x["meaning"] for x in w.values()) and w["learning"]["meaning"] == "학습"   # 선생님 뜻은 그대로
    t.post("/t/students", data={"csrf": csrf, "alias": "가나"})
    sid = con_of(srv).execute("SELECT id FROM students").fetchone()["id"]
    assert t.post(f"/t/s/{sid}/vocab", data={"csrf": csrf, "list_id": lid, "daily_new": "3", "start_day": "1",
                                             "active": "1"}).status_code == 302
    # 학생으로
    from tutorkit.web import service
    from tutorkit.web import vocab as V
    con = con_of(srv)
    code = service.reissue_code(con, sid)
    s = srv["app"].test_client()
    s.post("/login", data={"code": code})
    assert "오늘의 단어" in s.get("/").get_data(as_text=True)
    seen = []
    for _ in range(10):
        card = V.next_card(con_of(srv), sid)
        if card is None:
            break
        page = s.get("/vocab").get_data(as_text=True)
        assert card["word"] in page or card["meaning"] in page
        wrong = next(o["id"] for o in card["options"] if o["id"] != card["wid"])
        pick = wrong if card["wid"] not in seen and len(seen) == 0 else card["wid"]
        seen.append(card["wid"])
        r = s.post("/vocab", data={"wid": card["wid"], "pick": pick}, headers={"Origin": "http://localhost"})
        assert r.status_code == 200
    con = con_of(srv)
    assert con.execute("SELECT COUNT(*) FROM vocab_cards").fetchone()[0] == 3          # 하루 새 단어 3개
    assert seen.count(seen[0]) == 2                                                     # 틀린 단어는 오늘 다시
    day = con.execute("SELECT * FROM vocab_days").fetchone()
    assert day["new"] == 3 and day["answered"] == 4 and day["correct"] == 3 and day["done"] == 1
    assert "오늘 단어 끝" in s.get("/vocab").get_data(as_text=True)
    page = t.get(f"/t/s/{sid}?tab=vocab").get_data(as_text=True)
    assert "외움" in page and "자주 틀리는 단어" in page
    assert "정답" in t.get(f"/t/s/{sid}/vocab/test").get_data(as_text=True)
    # 다른 사이트에서 보낸 답은 막는다
    assert s.post("/vocab", data={"wid": 1, "pick": 1}, headers={"Origin": "https://evil.example"}).status_code == 403


def test_new_version_rechecks_saved_passages(srv):
    """규칙이 바뀐 새 판이 켜지면 저장된 지문의 옛 오류(예: 꺾쇠 제목을 HTML로 본 D107)가 사라진다."""
    from tutorkit.web import prepare

    upload(srv, FORGET)
    con = con_of(srv)
    con.execute("UPDATE passages SET problems = ?", (json.dumps([{"rule": "D107", "severity": "error",
                                                                   "message": "옛 오류", "where": "", "hint": ""}]),))
    con.execute("UPDATE meta SET v = 'old' WHERE k = 'checked_version'")
    con.commit()
    prepare(srv["data"])
    probs = json.loads(con_of(srv).execute("SELECT problems FROM passages").fetchone()["problems"])
    assert not any(p["rule"] == "D107" for p in probs)


# ---------------------------------------------------------------------------
# 모의고사 지문 → 단원 워크북
# ---------------------------------------------------------------------------
def test_mock_unit_from_passages(srv, claude):
    from tutorkit import markup
    from tutorkit import workbook as WB
    from tutorkit.render import workbook as RW

    t = srv["t"]
    upload(srv, BLANK_P, GRAMMAR_P)
    con = con_of(srv)
    rows = con.execute("SELECT id, name FROM passages ORDER BY name").fetchall()
    pids = [r["id"] for r in rows]
    assert "모의고사 지문으로 워크북" in t.get(f"/t/units/mock?p={pids[0]}").get_data(as_text=True)
    # 본문만 (풀이 없이)
    r = follow(srv, t.post("/t/units/mock", data={"csrf": srv["csrf"], "pid": pids, "name": "11월 고1 워크북",
                                                  "model": "claude-haiku-5-5"}))
    assert r.status_code == 200 and "11월 고1 워크북" in r.get_data(as_text=True)
    u = json.loads(con_of(srv).execute("SELECT body, license FROM units").fetchone()["body"])
    assert sorted(s["key"] for s in u["sections"]) == ["29번", "32번"]
    p = json.loads(BLANK_P.read_text(encoding="utf-8"))
    sec = next(s for s in u["sections"] if s["key"] == f"{p['no']}번")
    assert sec["text"] == [markup.plain(a) for a, _ in p["sents"]] and sec["trans"][0] == markup.plain(p["sents"][0][1])
    assert u["license"] == "restricted" and u["confirmed"] is False
    RW.html(WB.Unit.model_validate(u), teacher=True)                       # 템플릿이 '32번' 같은 key로 그려짐
    # 풀이까지 (가짜 Claude) — 영어 · 해석은 그대로 잠김
    r = follow(srv, t.post("/t/units/mock", data={"csrf": srv["csrf"], "pid": pids[:1], "name": "한 지문",
                                                  "write": "1", "model": "claude-haiku-5-5"}))
    assert r.status_code == 200
    u2 = json.loads(con_of(srv).execute("SELECT body FROM units WHERE name = '한 지문'").fetchone()["body"])
    assert all("TAMPERED" not in x for s in u2["sections"] for x in s["text"])
    assert any("TUTORKIT-TEXTBOOK-WRITE" in b["system"][0]["text"] for b in claude.got)
    # 너무 많으면 막는다
    upload(srv, *sorted(NAESIN.glob("*.json"))[:9])
    allp = [r["id"] for r in con_of(srv).execute("SELECT id FROM passages")]
    many = {"csrf": srv["csrf"], "pid": allp, "name": "x"}
    assert "까지예요" in t.post("/t/units/mock", data=many).get_data(as_text=True)


def test_materials_are_in_number_order(srv, claude):
    """자료를 만들면 낮은 번호부터 — 고른 순서 · 올린 순서와 상관없이 (2026-10-31 선생님)."""
    from tutorkit.model import Passage
    from tutorkit.ordering import sort_passages
    from tutorkit.variants import build_set

    base = json.loads(FORGET.read_text(encoding="utf-8"))
    def P(exam, short, no):
        return Passage.model_validate({**base, "exam": exam, "exam_short": short, "no": no})
    ps = [P("2025년 9월 고2 전국연합학력평가", "2025.09 고2", 31), P("교과서 10과", "교과서", 1),
          P("2025년 9월 고2 전국연합학력평가", "2025.09 고2", 21),
          P("2024년 11월 고1 전국연합학력평가", "2024.11 고1", 40),
          P("교과서 2과", "교과서", 3)]
    assert [(p.exam_short, p.no) for p in sort_passages(ps)] == [
        ("2024.11 고1", 40), ("2025.09 고2", 21), ("2025.09 고2", 31), ("교과서", 3), ("교과서", 1)]
    qs = build_set([ps[0], ps[2]], ["mc"], seed=1).questions
    assert [q.source for q in qs][0].endswith("21번")
    # 서버: 높은 번호부터 골라도 워크북 섹션은 낮은 번호부터
    t = srv["t"]
    upload(srv, GRAMMAR_P, BLANK_P)                         # 29번 · 32번
    rows = {json.loads(r["body"])["no"]: r["id"] for r in con_of(srv).execute("SELECT id, body FROM passages")}
    follow(srv, t.post("/t/units/mock", data={"csrf": srv["csrf"], "pid": [rows[32], rows[29]], "name": "순서",
                                              "model": "claude-haiku-5-5"}))
    u = json.loads(con_of(srv).execute("SELECT body FROM units").fetchone()["body"])
    assert [s["key"] for s in u["sections"]] == ["29번", "32번"]


def test_pc_commands_load_in_number_order():
    """PC 명령(tutorkit naesin · variant · video …)도 파일 순서가 아니라 낮은 번호부터."""
    from tutorkit.io import load_passages

    got = [(L.passage.exam_short, L.passage.no) for L in load_passages([str(NAESIN)])]
    assert got == sorted(got, key=lambda x: (x[0][:7], x[1])) and got[0] == ("2021.11 고1", 30)


def test_mock_analysis_sheet(srv, claude):
    """모의고사 지문 분석지 — 이름 기본값 '… 지문 분석', 단원 화면 [확인하고 지문 분석지 PDF]로 확인과 PDF를 한 번에."""
    t = srv["t"]
    upload(srv, BLANK_P)
    pid = con_of(srv).execute("SELECT id FROM passages").fetchone()["id"]
    page = t.get(f"/t/units/mock?p={pid}&purpose=analysis").get_data(as_text=True)
    assert "모의고사 지문 분석지" in page and 'name="purpose" value="analysis"' in page
    follow(srv, t.post("/t/units/mock", data={"csrf": srv["csrf"], "pid": pid, "purpose": "analysis",
                                              "model": "claude-haiku-5-5"}))
    assert con_of(srv).execute("SELECT title FROM units").fetchone()["title"].endswith("지문 분석")
    # 다 쓴 단원(예시)으로: 확인 + 지문 분석지 PDF를 한 번에
    from tutorkit.ai import textbook as TB

    body = {**json.loads(TB.EXAMPLE.read_text(encoding="utf-8")), "confirmed": False}
    r = t.post("/t/units", data={"csrf": srv["csrf"], "name": "예시", "text": json.dumps(body, ensure_ascii=False)})
    uid = r.headers["Location"].split("/t/u/")[1].split("?")[0]
    assert "확인하고 지문 분석지 PDF" in t.get(f"/t/u/{uid}").get_data(as_text=True)
    r = follow(srv, t.post(f"/t/u/{uid}/confirm", data={"csrf": srv["csrf"], "then": "analysis"}))
    con = con_of(srv)
    assert con.execute("SELECT confirmed_at FROM units WHERE id = ?", (uid,)).fetchone()["confirmed_at"]
    job = con.execute("SELECT status, error FROM jobs WHERE kind = 'print'").fetchone()
    assert job["status"] == "done", job["error"]


# ---------------------------------------------------------------------------
# 만들기 = 자료 고르기 → 지문 고르기 (2.0.0.dev31)
# ---------------------------------------------------------------------------
def test_make_flow_pick_material_then_passages(srv, claude):
    t = srv["t"]
    upload(srv, BLANK_P, GRAMMAR_P, ORDER_P)                    # 2022.11 32번 · 29번, 2021.11 37번
    home = t.get("/t/passages").get_data(as_text=True)
    assert "무엇을 만들까요?" in home and "/t/make/naesin" in home and "/t/make/craft" in home
    page = t.get("/t/make/naesin").get_data(as_text=True)
    i21, i22 = page.index("2021년"), page.index("2022년")
    assert i21 < i22                                            # 먼저 치른 시험부터
    a, b = page.index(">29<", i22), page.index(">32<", i22)
    assert a < b                                                # 같은 시험은 낮은 번호부터
    ids = {json.loads(r["body"])["no"]: r["id"] for r in con_of(srv).execute("SELECT id, body FROM passages")}
    # 지문 하나짜리 자료는 지문 화면의 그 칸으로
    r = t.get(f"/t/make/lesson/go?p={ids[32]}")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/t/p/{ids[32]}#lesson")
    assert "지문을 골라" in follow(srv, t.get("/t/make/craft/go")).get_data(as_text=True)
    # 여러 지문 — 자동이면 그냥, 직접이면 순서를 들고 감
    r = t.get(f"/t/make/naesin/go?p={ids[32]}&p={ids[29]}")
    assert "/t/print?" in r.headers["Location"] and "order=manual" not in r.headers["Location"]
    r = follow(srv, t.get(f"/t/make/craft/go?order=manual&p={ids[32]}&p={ids[29]}"))
    html = r.get_data(as_text=True)
    assert "순서: 내가 고른 순서" in html and html.index('name="porder" value="' + ids[32]) < \
        html.index('name="porder" value="' + ids[29])
    # 직접 정한 순서(32 → 29)대로 문항이 나온다
    form = {"csrf": srv["csrf"], "pid": [ids[29], ids[32]], "order": "manual", "porder": [ids[32], ids[29]],
            "c:title:고등(하)": "1", "model": "claude-haiku-5-5"}
    follow(srv, t.post("/t/craft", data=form))
    qs = json.loads(con_of(srv).execute("SELECT qset FROM drafts").fetchone()["qset"])["questions"]
    assert [q["source"][-3:] for q in qs] == ["32번", "29번"]
    # 너무 많이 고르면 돌려보냄
    r = follow(srv, t.get("/t/make/naesin/go?" + "&".join(f"p={x}" for x in ids.values()) + "&p=x1&p=x2"))
    assert r.status_code == 200


# ---------------------------------------------------------------------------
# 문단 · 섹션 나누기 (2.0.0.dev32)
# ---------------------------------------------------------------------------
def test_textbook_read_keeps_paragraphs():
    from tutorkit.ai import textbook as TB

    class Fake:
        def message(self, **kw):
            body = {"title": "T", "sections": [
                {"key": "§1", "title": "A", "paragraphs": [{"sents": ["One.", "Two."], "trans": ["하나.", "둘."]},
                                                          {"sents": ["Three."], "trans": ["셋."]}]},
                {"key": "§2", "title": "B", "sents": ["Four.", "Five."], "trans": []}]}
            return json.dumps(body), {"input_tokens": 1, "output_tokens": 1}, "end_turn"

    got = TB.read_text(Fake(), "claude-haiku-5-5", [("image/png", b"x")], "x")
    s1, s2 = got.sections
    assert s1["sents"] == ["One.", "Two.", "Three."] and s1["para"] == [3] and s1["trans"][2] == "셋."
    assert s2["para"] == [] and s2["trans"] == []
    d = TB.draft_unit("T", got.sections)
    assert d["sections"][0]["para"] == [3]


def _unit_with(srv, body):
    text = json.dumps(body, ensure_ascii=False)
    r = srv["t"].post("/t/units", data={"csrf": srv["csrf"], "name": "구성", "text": text})
    return r.headers["Location"].split("/t/u/")[1].split("?")[0]


def test_unit_para_and_split(srv):
    from tutorkit import workbook as WB
    from tutorkit.ai import textbook as TB
    from tutorkit.render import workbook as RW

    t, csrf = srv["t"], srv["csrf"]
    body = json.loads(TB.EXAMPLE.read_text(encoding="utf-8"))
    uid = _unit_with(srv, body)
    first = body["sections"][0]
    page = t.get(f"/t/u/{uid}").get_data(as_text=True)
    assert "본문 구성" in page and "섹션 나누기" in page
    # 문단: 확인(★)은 그대로, 지문 분석지에 '문단 2'
    assert t.post(f"/t/u/{uid}/para", data={"csrf": csrf, "key": first["key"], "para": "3"}).status_code == 302
    row = con_of(srv).execute("SELECT body, confirmed_at FROM units WHERE id = ?", (uid,)).fetchone()
    u = WB.Unit.model_validate(json.loads(row["body"]))
    assert u.sections[0].para == [3] and row["confirmed_at"]
    html = RW.analysis_html(u)
    assert "문단 2" in html and html.count('<p class="whole">') >= 2
    bad = t.post(f"/t/u/{uid}/para", data={"csrf": csrf, "key": first["key"], "para": "99"})
    assert "2~" in bad.get_data(as_text=True)
    # 섹션 나누기: 뒤쪽 문장 · 구문 분석 · 단어가 새 섹션으로, key는 §n 차례로, 확인은 풀림
    n = first["sents"]
    words_after = [w for w in body.get("words", []) if w["sec"] == first["key"] and w["s"] >= 3]
    assert t.post(f"/t/u/{uid}/split", data={"csrf": csrf, "key": first["key"], "at": "3", "title": "Part B"}
                  ).status_code == 302
    row = con_of(srv).execute("SELECT body, confirmed_at FROM units WHERE id = ?", (uid,)).fetchone()
    nb = json.loads(row["body"])
    a, b = nb["sections"][0], nb["sections"][1]
    assert row["confirmed_at"] is None and nb["confirmed"] is False
    assert a["sents"] == 2 and b["sents"] == n - 2 and b["title"] == "Part B"
    assert b["text"][0] == first["text"][2] and all(x["s"] <= n - 2 for x in b["analysis"])
    assert [s["key"] for s in nb["sections"]][:3] == ["§1", "§2", "§3"] if first["key"] == "§1" else True
    assert sum(1 for w in nb.get("words", []) if w["sec"] == b["key"]) >= len(words_after)
    probs = json.loads(con_of(srv).execute("SELECT problems FROM units WHERE id = ?", (uid,)).fetchone()["problems"])
    assert not [p for p in probs if p["rule"] in ("U113", "U114")]          # 어법 총정리 위치도 함께 옮김
    assert "풀이 쓰기" in t.get(f"/t/u/{uid}").get_data(as_text=True)


def test_paragraphs_carry_into_passages_and_mock_units(srv, claude):
    t = srv["t"]
    upload(srv, ORDER_P)                                     # para [2, 4, 6]
    pid = con_of(srv).execute("SELECT id FROM passages").fetchone()["id"]
    follow(srv, t.post("/t/units/mock", data={"csrf": srv["csrf"], "pid": pid, "model": "claude-haiku-5-5"}))
    u = json.loads(con_of(srv).execute("SELECT body FROM units").fetchone()["body"])
    assert u["sections"][0]["para"] == [2, 4, 6]
    from tutorkit.web import units
    row = con_of(srv).execute("SELECT * FROM units").fetchone()
    name, text = units.to_passages(row)[0]
    assert json.loads(text)["para"] == [2, 4, 6]


def test_textbook_reader_accepts_two_json_objects():
    """PDF 두 개 → 모델이 파일마다 JSON 객체를 이어 쓰기도 한다. 'Extra data'로 실패하지 않고 섹션을 합친다."""
    from tutorkit.ai import claude as C
    from tutorkit.ai import textbook as TB

    sec = '{"key": "%s", "title": "A", "paragraphs": [{"sents": ["One."], "trans": ["하나."]}]}'
    a = '{"title": "3과", "sections": [%s]}' % (sec % "3과")
    b = '{"title": "4과", "sections": [%s]}' % (sec % "4과")
    obj = TB._json(f"```json\n{a}\n```\n\n```json\n{b}\n```")
    assert [s["key"] for s in obj["sections"]] == ["3과", "4과"]
    assert TB._json(a + "\n설명: 끝")["title"] == "3과"
    assert C.loads_lenient(a + "}")["title"] == "3과"


def test_textbook_reads_each_pdf_separately():
    """PDF 여러 개는 파일마다 따로 읽고 섹션을 잇는다 — 하나가 실패해도 나머지는 남는다 (dev37)."""
    from tutorkit.ai import textbook as TB

    class Fake:
        calls = 0

        def message(self, **kw):
            Fake.calls += 1
            if Fake.calls == 3:
                return '{"sections": [', {"input_tokens": 1, "output_tokens": 1}, "max_tokens"
            body = {"title": f"T{Fake.calls}", "sections": [
                {"key": "본문", "title": "A", "paragraphs": [{"sents": [f"Line {Fake.calls}."], "trans": ["줄."]}]}]}
            return json.dumps(body), {"input_tokens": 1, "output_tokens": 1}, "end_turn"

    pdf = ("application/pdf", b"%PDF-1.5 x")
    got = TB.read_text(Fake(), "claude-haiku-5-5", [pdf, pdf, pdf], "공통영어2")
    assert Fake.calls == 3
    assert [s["key"] for s in got.sections] == ["본문", "본문 (2)"]
    assert any("파일 3" in p and "잘렸어요" in p for p in got.problems)
    assert got.unit["title"] == "T1" and got.usage["output_tokens"] == 3       # 실패한 호출의 비용도 셈
    Fake.calls = 2
    with pytest.raises(TB.TextbookError) as e:
        TB.read_text(Fake(), "claude-haiku-5-5", [pdf], "x")
    assert e.value.usage["output_tokens"] == 1


def test_api_textbook_upload_and_job(srv, claude):
    """자동 업로더용 입구 — 선생님 키(Bearer)로만, 웹 화면과 같은 검사 · 예산, 작업 상태로 단원 주소를 돌려준다."""
    import base64

    api = srv["app"].test_client()
    body = {"name": "공통영어2 YBM 박준언 3과", "book": "YBM(박준언) 공통영어2", "model": "claude-haiku-5-5",
            "files": [{"name": "p1.png", "b64": base64.b64encode(PNG).decode()}]}
    assert api.post("/api/t/textbook", json=body).status_code == 401
    H = {"Authorization": f"Bearer {srv['key']}"}
    assert api.post("/api/t/textbook", json={**body, "name": ""}, headers=H).status_code == 400
    assert api.post("/api/t/textbook", json={**body, "files": [{"b64": "!!"}]}, headers=H).status_code == 400
    r = api.post("/api/t/textbook", json=body, headers=H)
    assert r.status_code == 200, r.json
    j = api.get(f"/api/t/jobs/{r.json['job']}", headers=H).json
    assert j["status"] == "done" and j["unit"] and j["unit_url"].endswith(f"/t/u/{j['unit']}")
    row = con_of(srv).execute("SELECT name, confirmed_at FROM units").fetchone()
    assert row["name"] == "공통영어2 YBM 박준언 3과" and row["confirmed_at"] is None      # 확인(★)은 선생님이


def test_exam4you_textbook_filename():
    from tutorkit.cli import textbook_meta

    assert textbook_meta("(2022개정)2025년_공통영어2_YBM(박준언)_3과_본문.pdf") == \
        ("공통영어2 YBM 박준언 3과", "YBM(박준언) 공통영어2")
    assert textbook_meta("C:/x/(2022개정)2025년_영어II_천재(조수경)_Special Lesson_본문.pdf")[0] == \
        "영어II 천재 조수경 Special Lesson"
    assert textbook_meta("5주차_회의록.pdf") is None
    import unicodedata  # 풀어쓴 한글(NFD) 파일 이름도 (맥에서 만든 파일 · 일부 다운로드)
    nfd = unicodedata.normalize("NFD", "(2022개정)2025년_공통영어2_YBM(박준언)_3과_본문.pdf")
    assert textbook_meta(nfd) == ("공통영어2 YBM 박준언 3과", "YBM(박준언) 공통영어2")
    assert textbook_meta("(2022개정)2025년_공통영어2_YBM(박준언)_3과_예상문제.pdf") is None


def test_web_watch_uploads_only_exam4you_textbooks_once(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from tutorkit import cli

    folder = tmp_path / "dl"
    folder.mkdir()
    (folder / "(2022개정)2025년_공통영어2_YBM(박준언)_4과_본문.pdf").write_bytes(b"%PDF-1.5 x")
    (folder / "5주차_회의록.pdf").write_bytes(b"%PDF-1.5 y")
    import os
    import time

    for f in folder.iterdir():                          # 막 생긴 파일(3초 안)은 내려받는 중으로 보고 건너뜀
        os.utime(f, (time.time() - 60, time.time() - 60))
    sent = []
    monkeypatch.setattr(cli.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setattr(cli, "_upload_textbook", lambda files, name, book, model, write, server:
                        sent.append((files[0].name, name, model)) or "j_x")
    monkeypatch.setattr(cli, "_wait_job", lambda jid, server: {"status": "done", "unit_url": "u"})
    run = CliRunner().invoke
    assert run(cli.app, ["web", "watch", str(folder), "--once"]).exit_code == 0
    assert sent == []                                   # 켜기 전부터 있던 파일은 --existing일 때만
    r = run(cli.app, ["web", "watch", str(folder), "--once", "--existing", "--model", "opus"], input="n\n")
    assert r.exit_code == 0 and sent == [] and "4과_본문.pdf" in r.output     # 목록을 보여 주고 묻는다 — 아니요
    r = run(cli.app, ["web", "watch", str(folder), "--once", "--existing", "--match", "미래엔", "-y"])
    assert sent == [] and "올릴 교과서 파일이 없어요" in r.output
    r = run(cli.app, ["web", "watch", str(folder), "--once", "--existing", "--model", "opus", "--match", "YBM", "-y"])
    assert r.exit_code == 0, r.output
    assert sent == [("(2022개정)2025년_공통영어2_YBM(박준언)_4과_본문.pdf", "공통영어2 YBM 박준언 4과", "opus")]
    r = run(cli.app, ["web", "watch", str(folder), "--once", "--existing", "-y", "-v"])
    assert len(sent) == 1 and "이미 올림" in r.output                               # 같은 파일은 한 번만


def test_web_watch_does_not_record_failed_upload(tmp_path, monkeypatch):
    import os
    import time

    import typer
    from typer.testing import CliRunner

    from tutorkit import cli

    folder = tmp_path / "dl"
    folder.mkdir()
    f = folder / "(2022개정)2025년_공통영어2_YBM(박준언)_3과_본문.pdf"
    f.write_bytes(b"%PDF-1.5 x")
    os.utime(f, (time.time() - 60, time.time() - 60))
    monkeypatch.setattr(cli.Path, "home", staticmethod(lambda: tmp_path))

    def fail(*a, **k):
        raise typer.Exit(2)

    monkeypatch.setattr(cli, "_upload_textbook", fail)
    r = CliRunner().invoke(cli.app, ["web", "watch", str(folder), "--once", "--existing", "-y"])
    assert r.exit_code == 2 and "다시 실행하면" in r.output
    assert not (tmp_path / ".tutorkit" / "watch.json").exists()      # 실패는 '올림'으로 남지 않음


def test_json_download_with_korean_name(srv):
    """한글 이름 지문 · 단원 JSON 내려받기가 500이 나던 것 (헤더 인코딩) — RFC 5987 이름으로 (dev41)."""
    from tutorkit.web import units

    con = con_of(srv)
    body = (EXAMPLES / "units" / "01_forgetting_unit.json").read_text(encoding="utf-8")
    row, _ = units.save(con, "공통영어2 3과", body)
    r = srv["t"].get(f"/t/u/{row['id']}.json")
    assert r.status_code == 200 and "filename*=UTF-8''" in r.headers["Content-Disposition"]
    upload(srv, EXAMPLES / "naesin" / "01_2211_21.json")
    pid = con_of(srv).execute("SELECT id FROM passages").fetchone()["id"]
    con_of(srv).execute("UPDATE passages SET name = '모의고사 21번' WHERE id = ?", (pid,))
    assert srv["t"].get(f"/t/p/{pid}.json").status_code == 200


def test_unit_batch_makes_everything_in_order(srv, claude, monkeypatch):
    """확인(★)한 단원 → [한꺼번에 만들기] — 워크북 · 분석지 PDF · 확인 숙제 초안 · 수업 페이지 초안을 차례로.
    확인 전 단원은 건너뛰고, 하나가 실패해도 나머지는 계속 (dev42)."""
    from tutorkit.web import printing

    calls = []

    def fake_run(spec, data, timeout=0):
        calls.append(spec["kind"])
        if spec["kind"] == "analysis":
            raise RuntimeError("분석지 실패 (시험)")
        out = printing.root(data) / f"r_{len(calls)}"
        out.mkdir(parents=True, exist_ok=True)
        (out / "a.pdf").write_bytes(b"%PDF-1.5")
        return out, [{"file": "a.pdf", "label": "학생용", "pages": 1, "errors": []}]

    monkeypatch.setattr(printing, "run_job", fake_run)
    follow(srv, _textbook(srv))
    follow(srv, _textbook(srv, name="확인 안 함"))
    con = con_of(srv)
    ids = {r["name"]: r["id"] for r in con.execute("SELECT id, name FROM units")}
    uid, other = ids["영어II 3과"], ids["확인 안 함"]
    t = srv["t"]
    assert "한꺼번에 만들기" not in t.get("/t/units").get_data(as_text=True)          # 확인한 단원이 없으면 안 보임
    t.post(f"/t/u/{uid}/confirm", data={"csrf": srv["csrf"]})
    assert "고른 단원 만들기" in t.get("/t/units").get_data(as_text=True)
    assert "고른 자료 만들기" in t.get(f"/t/u/{uid}").get_data(as_text=True)
    r = t.post("/t/units/batch", data={"csrf": srv["csrf"], "units": [uid, other],
                                       "kinds": ["workbook", "analysis", "homework", "lesson"]})
    assert r.status_code == 302 and "/t/batch/" in r.headers["Location"]
    page = follow(srv, r).get_data(as_text=True)
    assert calls == ["workbook", "analysis"]
    assert page.count("끝남") >= 3 and "분석지 실패" in page and "건너뜀" in page
    drafts = {d["kind"] for d in con_of(srv).execute("SELECT kind FROM drafts")}
    assert drafts == {"homework", "lesson"}
    jobs_page = t.get("/t/jobs").get_data(as_text=True)
    assert "수업 페이지(단원)" in jobs_page and "실패" in jobs_page
    # PC 명령 · 자동화용 API — 단원 이름으로
    api = srv["app"].test_client()
    H = {"Authorization": f"Bearer {srv['key']}"}
    names = [u["name"] for u in api.get("/api/t/units", headers=H).json["units"]]
    assert "영어II 3과" in names
    b = api.post("/api/t/units/batch", json={"units": ["영어II 3과"], "kinds": ["homework"]}, headers=H).json
    st = api.get(f"/api/t/batch/{b['batch']}", headers=H).json
    assert st["done"] == 1 and st["left"] == 0
    assert api.post("/api/t/units/batch", json={"units": ["없는 단원"]}, headers=H).status_code == 404


def test_mock_role_from_first_page():
    from tutorkit.cli import mock_role

    assert mock_role("2026학년도 10월 고2 전국연합학력평가 문제지 영어 영역 제 3 교시") == ("mun", "2026.10 고2")
    assert mock_role("2026학년도 10월 고2 전국연합학력평가 정답 및 해설 • 3교시 영어 영역 •") == ("hsj", "2026.10 고2")
    assert mock_role("2026학년도 10월 고2 전국연합학력평가 문제지 수학 영역") is None
    assert mock_role("팀프로젝트 중간 보고서") is None


def test_watch_install_writes_startup_launcher(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from tutorkit import cli

    monkeypatch.setenv("APPDATA", str(tmp_path))
    run = CliRunner().invoke
    r = run(cli.app, ["web", "watch", "--install", "--model", "opus"])
    f = tmp_path / "Microsoft/Windows/Start Menu/Programs/Startup/tutorkit-watch.cmd"
    assert r.exit_code == 0 and f.exists() and "-m tutorkit web watch --model opus" in f.read_text(encoding="utf-8")
    run(cli.app, ["web", "watch", "--uninstall"])
    assert not f.exists()


def test_write_unit_in_chunks_and_retries_empty_reply():
    """문장이 많은 단원(모의고사 지문 6개 등)은 섹션 묶음마다 풀이를 쓰고 합친다. 빈 답이 오면 빈 글을 대화에 넣지
    않고 처음 질문으로 다시 (API 400 'text content blocks must be non-empty' — dev44)."""
    from tutorkit.ai import textbook as TB

    secs = [{"key": f"§{i}", "title": f"T{i}", "sents": 10, "text": ["One."] * 10, "trans": ["하나."] * 10, "para": []}
            for i in range(1, 5)]
    draft = TB.draft_unit("고1 모의고사", [{"key": s["key"], "title": s["title"], "sents": s["text"],
                                          "trans": s["trans"], "para": []} for s in secs])
    calls = []

    class Fake:
        def message(self, model, system, messages, max_tokens):
            for m in messages:
                for c in m["content"]:
                    assert c.get("text", "x").strip(), "빈 글을 보냄"
            task = messages[0]["content"][0]["text"]
            sub = json.loads(task.split("```json\n", 1)[1].rsplit("\n```", 1)[0])
            calls.append([s["key"] for s in sub["sections"]])
            if len(calls) == 1:
                return "", {"input_tokens": 1, "output_tokens": 0}, "end_turn"
            unit = {**sub, "words": [{"en": "same", "ko": "같은", "sec": sub["sections"][0]["key"], "s": 1}],
                    "questions": []}
            return json.dumps(unit, ensure_ascii=False), {"input_tokens": 1, "output_tokens": 1}, "end_turn"

    got = TB.write_unit(Fake(), "claude-haiku-5-5", draft)
    assert calls[0] == calls[1] == ["§1", "§2"] and calls[-1] == ["§3", "§4"]
    assert [s["key"] for s in got.unit["sections"]] == ["§1", "§2", "§3", "§4"]
    assert [w["en"] for w in got.unit["words"]] == ["same"]                  # 같은 단어는 한 번
    # 짧은 섹션이 많아도 한 번에 3개까지 (dev47 — 모의고사 지문 5개 묶음이 잘림)
    many = [{"key": f"§{i}", "sents": 5} for i in range(1, 8)]
    assert [len(c) for c in TB._chunks(many)] == [3, 3, 1]


def test_echo_survives_cp949_console(monkeypatch):
    """Windows PowerShell(cp949)에서 '—'를 찍다 업로드 뒤에 죽던 것 (2026-11-28, web mock)."""
    import io
    import sys

    from tutorkit import cli

    buf = io.BytesIO()
    out = io.TextIOWrapper(buf, encoding="cp949", errors="strict")
    monkeypatch.setattr(sys, "stdout", out)
    cli._echo("  올림 — 모의고사 33-40번 ✓")
    out.flush()
    assert "올림" in buf.getvalue().decode("cp949")


def test_craft_order_answer_as_letters_does_not_crash():
    """dev51: 순서 문항의 answer가 'C-A-B'로 와도 to_question이 멈추지 않는다 (2026-12-01 묶음 3개가 사라졌음)."""
    from types import SimpleNamespace

    from tutorkit.ai import craft as K

    orig = "One. Two. Three. Four."
    q = {"given": "One.", "parts": {"(A)": "Three.", "(B)": "Four.", "(C)": "Two."}, "order": "C-A-B",
         "answer": "C-A-B", "why": ["x"]}
    assert K.verify("etc:순서", q, orig) == []
    p = SimpleNamespace(ref="t", title="t", effective_license="own", foot=[])
    out = K.to_question("etc:순서", q, p, lambda: 0)
    assert out.choices[out.answer] == "(C) – (A) – (B)"


def test_craft_summary_needs_a_before_b():
    """dev53: 요약문 빈칸이 (B) · (A) 순서면 문항 단계에서 걸러 고쳐 쓰게 (묶음 검사 V504로 전체가 멈추지 않게)."""
    from tutorkit.ai import craft as K

    orig = "Memory fades over time. We forget most things quickly."
    q = {"text": orig, "after": "We (B) things because memory (A).", "combos": [["a", "b"]] * 5, "answer": 1,
         "why": ["x"]}
    assert any("(A)가 (B)보다 앞에" in e for e in K.verify("summary:고등(상)", q, orig))
    ok = {**q, "after": "Memory (A) and we (B) things."}
    assert not any("(A)가 (B)보다 앞에" in e for e in K.verify("summary:고등(상)", ok, orig))


def test_drop_bad_questions_keeps_the_rest():
    from tutorkit.variants.model import Paragraph, Question, Run, Solution
    from tutorkit.web import builder

    body = [Paragraph(runs=[Run(kind="text", text="x")])]
    good = Question(vtype="title", type_label="제목", source="t", stem="s", body=body,
                    choice_style="text", choices=list("abcde"), answer=0, solution=Solution(answer_text="① a"))
    bad = Question(vtype="summary", type_label="요약문 완성", source="t", stem="s",
                   body=[Paragraph(runs=[Run(kind="text", text="x")])],
                   after=[Paragraph(runs=[Run(kind="blank", label="(B)"), Run(kind="blank", label="(A)")])],
                   choice_style="combo", combo_header=["(A)", "(B)"], combos=[["a", "b"]] * 5, answer=0,
                   solution=Solution(answer_text="① a – b"))
    keep, dropped = builder.drop_bad_questions([good, bad])
    assert keep == [good] and len(dropped) == 1 and "V504" in dropped[0][1]


def test_craft_hard_mode_adds_guide_to_system():
    """dev53 고난도 모드: 시스템 지시에 HARD_GUIDE가 붙고, write(hard=True)가 그대로 보낸다."""
    from tutorkit.ai import craft as K
    from tutorkit.io import load_passage

    assert K.HARD_GUIDE not in K.system_text() and K.system_text(hard=True).endswith(K.HARD_GUIDE)
    seen = []

    class Fake:
        def message(self, **kw):
            seen.append(kw["system"][0]["text"])
            return "{}", {"input_tokens": 1, "output_tokens": 1}, "end_turn"

    p = load_passage(Path(__file__).parent.parent / "examples/original/01_forgetting.json").passage
    for hard in (False, True):
        K.write(Fake(), "claude-haiku-5-5", p, ["title:고등(상)"], K.new_planner(1), hard=hard)
    assert K.HARD_GUIDE not in seen[0] and K.HARD_GUIDE in seen[-1]


def test_craft_hard_share_is_spread_and_mixed():
    """dev53: 고난도는 전체의 일부(예 20%)만 — 지문 · 유형에 고르게, 보통 · 고난도 칸을 따로 부른다."""
    import collections

    from tutorkit.ai import craft as K
    from tutorkit.io import load_passage

    s = K.hard_slots(8, 10, 20, seed=5)
    assert len(s) == 16 and s == K.hard_slots(8, 10, 20, seed=5)
    assert max(collections.Counter(j for _, j in s).values()) <= 2           # 유형마다 고르게
    assert K.hard_slots(8, 10, 0, 1) == set() and len(K.hard_slots(3, 4, 100, 1)) == 12
    seen = []

    class Fake:
        def message(self, **kw):
            seen.append((K.HARD_GUIDE in kw["system"][0]["text"], kw["messages"][0]["content"][0]["text"]))
            return "{}", {"input_tokens": 1, "output_tokens": 1}, "end_turn"

    p = load_passage(Path(__file__).parent.parent / "examples/original/01_forgetting.json").passage
    K.write_mixed(Fake(), "claude-haiku-5-5", p, ["title:고등(상)", "gist:고등(상)"], {1}, K.new_planner(1))
    assert [h for h, _ in seen][:1] == [False] and seen[-1][0] is True
    seen.clear()
    K.write_mixed(Fake(), "claude-haiku-5-5", p, ["title:고등(상)"], set(), K.new_planner(1))
    assert all(not h for h, _ in seen)


def test_craft_exam_plan_spreads_cells_over_passages():
    """dev57 실전 시험지형: 칸 합 = 시험지 전체, 지문마다 고르게(차이 1 이하) · 한 지문에 같은 유형 없이."""
    import collections

    from tutorkit.ai import craft as K

    cells = K.expand({"grammar:밑줄": 3, "grammar:양자택일": 1, "vocab:밑줄": 4, "match:고등(상)": 2,
                      "mismatch:고등(상)": 2, "blank:절 빈칸": 2, "blank:구 빈칸": 1,
                      "title:고등(상)": 3, "summary:고등(상)": 2, "etc:순서": 2,
                      "topic:고등(상)": 2, "etc:함축의미": 1, "etc:삽입": 1, "gist:고등(상)": 1})
    plan = K.exam_plan(13, cells, seed=3)
    assert sorted(c for x in plan for c in x) == sorted(cells) and len(cells) == 27
    sizes = [len(x) for x in plan]
    assert max(sizes) - min(sizes) <= 1 and min(sizes) >= 2
    for x in plan:
        kinds = collections.Counter(c.split(":")[0] for c in x)
        assert max(kinds.values()) == 1, x
    assert plan == K.exam_plan(13, cells, seed=3) and plan != K.exam_plan(13, cells, seed=4)
    hard = K.hard_pairs(plan, 20, seed=3)
    assert len(hard) == round(27 * 0.2) and all(j < len(plan[i]) for i, j in hard)


def test_craft_focus_and_study_notes():
    """dev58: '꼭 낼 포인트'는 어법 · 어휘 칸이 있을 때만 지시에 들어가고, '학습 정리'는 교사용 답지 끝에만 실린다."""
    from tutorkit.ai import craft as K
    from tutorkit.io import load_passage
    from tutorkit.render.variants import html as vhtml
    from tutorkit.variants import GENERATORS, build_set

    p = load_passage(Path(__file__).parent.parent / "examples/original/01_forgetting.json").passage
    assert "가정법" in K.task_text(p, ["grammar:밑줄"], "가정법")
    assert "가정법" not in K.task_text(p, ["title:고등(상)"], "가정법")
    assert "꼭 내라고" not in K.task_text(p, ["grammar:밑줄"])
    qset = build_set([p], list(GENERATORS)[:3], seed=1, name="t")
    qset = qset.model_copy(update={"study": ["# 가정법 정리", "- `without` + 명사 = `if it had not been for`", "문단"]})
    key, stu = vhtml(qset, teacher=True), vhtml(qset, teacher=False)
    assert "학습 정리" in key and "<h3>가정법 정리</h3>" in key and 'class="li"' in key
    assert "학습 정리" not in stu
