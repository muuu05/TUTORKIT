"""기출 경향 — 분류 이름 정리 · 세기(최근 가중) · 문항 나누기 · 연습 숙제 고르기, 그리고 서버 흐름
(지문 분류 · 내신 시험지 분류 · 고치기 · 연습 숙제 → 초안). 진짜 Claude 대신 가짜 서버(fake_claude.py)."""

from __future__ import annotations

import datetime as dt
import json
from io import BytesIO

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
