"""노트북에서 수업 자료 (2.0.0.dev22) — 인쇄용 PDF(내신 자료 · 시험지 · 보충 자료지 · 리포트 · 학부모용) ·
수업 화면(판서)."""

from __future__ import annotations

import json
import re
from io import BytesIO

import pytest

from tutorkit import trends as T
from tutorkit.report import Row

from .conftest import EXAMPLES

pytest.importorskip("flask")
pytest.importorskip("numpy")

from tutorkit.web import create_app, init_data, printing  # noqa: E402
from tutorkit.web import db as wdb  # noqa: E402

NAESIN = EXAMPLES / "naesin"
FORGET = EXAMPLES / "original" / "01_forgetting.json"
XH = {"X-Requested-With": "tutorkit"}


@pytest.fixture()
def srv(tmp_path):
    data = tmp_path / "webdata"
    key = init_data(data)
    app = create_app(data, dev=True, testing=True)
    api = app.test_client()
    H = {"Authorization": f"Bearer {key}"}
    codes = {a: api.post("/api/t/students", json={"alias": a}, headers=H).json["code"] for a in ("민지",)}
    t = app.test_client()
    assert t.post("/t/login", data={"key": key}).status_code == 302
    t.get("/t/")
    with t.session_transaction() as sess:
        token = sess["csrf"]
    sids = {s["alias"]: s["id"] for s in api.get("/api/t/students", headers=H).json["students"]}
    return {"app": app, "t": t, "csrf": token, "data": data, "codes": codes, "sids": sids}


def upload(srv, *paths):
    data = {"csrf": srv["csrf"], "files": [(BytesIO(p.read_bytes()), p.name) for p in paths]}
    srv["t"].post("/t/passages", data=data, content_type="multipart/form-data")
    con = wdb.connect(srv["data"] / wdb.DB_NAME)
    return {r["name"]: r["id"] for r in con.execute("SELECT id, name FROM passages")}


def follow(srv, r):
    while r.status_code == 302:
        r = srv["t"].get(r.headers["Location"])
    return r


def pdf_pages(raw: bytes) -> int:
    import pypdfium2

    return len(pypdfium2.PdfDocument(raw))


# ---------------------------------------------------------------------------
# 학생별 우선순위 (trends.personal)
# ---------------------------------------------------------------------------
def test_personal_priority_is_trend_times_weakness():
    st = T.stats([T.Item("어법", ["관계사"]), T.Item("어법", ["수일치"]), T.Item("빈칸 추론"), T.Item("글의 순서")])
    by_type = [Row("어법 · 밑줄", 1, 4, "grammar"), Row("글의 순서", 3, 3, "order"), Row("빈칸 추론", 0, 1, "blank")]
    by_tag = [Row("관계사", 0, 2), Row("수일치", 2, 2)]
    shares, gshare, rows = T.personal(st, by_type, by_tag)
    got = {r.name: r for r in rows}
    assert got["어법"].rate == 0.25 and got["어법"].weight == pytest.approx(0.5 * 1.75)
    assert got["글의 순서"].rate == 1.0 and got["글의 순서"].weight == pytest.approx(0.25 * 1.0)
    assert got["빈칸 추론"].rate is None and got["빈칸 추론"].weight == pytest.approx(0.25)    # 1문항은 판단하지 않음
    assert rows[0].name == "어법"
    assert gshare["관계사"] > gshare["수일치"]                                      # 약한 어법 영역이 크게
    # 기출 경향이 없으면 이 학생이 푼 유형끼리 약한 순서
    shares, _, rows = T.personal(T.stats([]), by_type, by_tag)
    assert [r.name for r in rows][:1] == ["어법"] and shares["글의 순서"] == 1.0
    assert T.gen_type("mc", "주제") == "주제" and T.gen_type("arrange") == "서술형"


def test_print_types_allow_write_questions():
    from tutorkit.io import load_passage
    from tutorkit.variants import build_picks, can_make

    p = load_passage(FORGET).passage
    assert not can_make(p, "arrange") and can_make(p, "arrange", online=False)
    qset = build_picks([(p, "arrange"), (p, "grammar")], seed=2, name="종이", online=False)
    assert [q.vtype for q in qset.questions] == ["arrange", "grammar"] and qset.questions[0].answer is None


# ---------------------------------------------------------------------------
# 수업 화면(판서)
# ---------------------------------------------------------------------------
def test_board_page(srv):
    ids = upload(srv, FORGET)
    pid = ids["01_forgetting"]
    assert srv["app"].test_client().get(f"/t/p/{pid}/board").status_code == 302          # 선생님만
    html = srv["t"].get(f"/t/p/{pid}/board").get_data(as_text=True)
    assert 'id="s1"' in html and "한 문장씩" in html and "포인트" in html and "해석" in html
    data = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S).group(1))
    assert len(data["sents"]) == html.count('class="bd-s"') and data["points"]
    assert all({"kind", "s", "target", "form", "why"} <= set(pt) for pt in data["points"])
    assert "수업 화면(판서) 열기" in srv["t"].get(f"/t/p/{pid}").get_data(as_text=True)


# ---------------------------------------------------------------------------
# 인쇄용 PDF
# ---------------------------------------------------------------------------
def test_naesin_pdf_from_web(srv):
    t = srv["t"]
    ids = upload(srv, NAESIN / "03_2211_29.json", FORGET)
    page = t.get("/t/print").get_data(as_text=True)
    assert "내신 자료 PDF" in page and "수업 화면" in page
    r = follow(srv, t.post("/t/print/naesin", data={"csrf": srv["csrf"], "pids": list(ids.values()),
                                                    "editions": ["student", "teacher"], "title": "중간 대비"}))
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "내신 자료 PDF 2개를 만들었어요" in html, html[-2000:]
    con = wdb.connect(srv["data"] / wdb.DB_NAME)
    rows = con.execute("SELECT * FROM all_prints ORDER BY edition").fetchall()
    assert [x["edition"] for x in rows] == ["student", "teacher"] and all(x["kind"] == "naesin" for x in rows)
    f = t.get(f"/t/prints/{rows[1]['id']}.pdf?dl=1")
    assert f.status_code == 200 and f.mimetype == "application/pdf" and "attachment" in f.headers["Content-Disposition"]
    assert pdf_pages(f.data) == rows[1]["pages"] >= 4
    assert srv["app"].test_client().get(f"/t/prints/{rows[1]['id']}.pdf").status_code == 302   # 선생님만
    # 지우기 → 파일도
    path = printing.path_of(srv["data"], rows[0])
    t.post(f"/t/prints/{rows[0]['id']}/delete", data={"csrf": srv["csrf"]})
    assert not path.exists() and t.get(f"/t/prints/{rows[0]['id']}.pdf").status_code == 404


def test_naesin_pdf_refuses_bad_input(srv):
    t = srv["t"]
    r = t.post("/t/print/naesin", data={"csrf": srv["csrf"], "editions": ["student"]})
    assert r.status_code == 400 and "골라 주세요" in r.get_data(as_text=True)
    ids = upload(srv, FORGET)
    r = t.post("/t/print/naesin", data={"csrf": srv["csrf"], "pids": list(ids.values())})
    assert r.status_code == 400 and "학생용 · 교사용" in r.get_data(as_text=True)
    con = wdb.connect(srv["data"] / wdb.DB_NAME)                       # 검사 오류가 있는 지문은 PDF로 만들지 않는다
    con.execute("UPDATE passages SET problems = ?", (json.dumps([{"severity": "error", "rule": "D101"}]),))
    r = t.post("/t/print/naesin", data={"csrf": srv["csrf"], "pids": list(ids.values()), "editions": ["student"]})
    assert r.status_code == 400 and "검사 오류" in r.get_data(as_text=True)


def test_draft_set_pdf_supplement_and_reports(srv):
    t = srv["t"]
    ids = upload(srv, FORGET, NAESIN / "03_2211_29.json", NAESIN / "10_2111_37.json")
    pid = ids["01_forgetting"]
    r = t.post(f"/t/p/{pid}/homework", data={"csrf": srv["csrf"], "types": ["grammar", "vocab", "insert"],
                                             "name": "망각 숙제"})
    did = r.headers["Location"].rsplit("/", 1)[-1]
    assert "종이 시험지 PDF" in t.get(f"/t/d/{did}").get_data(as_text=True)
    r = follow(srv, t.post(f"/t/d/{did}/pdf", data={"csrf": srv["csrf"], "editions": ["student", "teacher"],
                                                    "per_page": "1"}))
    assert "시험지 PDF 2개를 만들었어요" in r.get_data(as_text=True)
    # 학생이 풀고 나서 → 보충 자료지 · 리포트 · 학부모용
    sid = srv["sids"]["민지"]
    aid = t.post(f"/t/d/{did}/assign", data={"csrf": srv["csrf"], "sids": [sid]}).headers["Location"].rsplit("/", 1)[-1]
    c = srv["app"].test_client()
    c.post("/login", data={"code": srv["codes"]["민지"]})
    c.get(f"/a/{aid}")
    qs = json.loads(next((srv["data"] / "bank" / "sets").glob("*.json")).read_text(encoding="utf-8"))["questions"]
    for i, q in enumerate(qs):
        c.post(f"/api/a/{aid}/answer", json={"q": i, "choice": (q["answer"] + 1) % 5 if i % 2 else q["answer"]},
               headers=XH)
    c.post(f"/api/a/{aid}/submit", headers=XH)
    page = t.get(f"/t/s/{sid}/report").get_data(as_text=True)
    assert "보충 자료지 PDF" in page and "학부모용 분석지 PDF" in page and "교사용 리포트 PDF" in page
    r = follow(srv, t.post(f"/t/s/{sid}/supplement", data={"csrf": srv["csrf"], "scope": "all", "n": "5",
                                                          "write": "1"}))
    assert "보충 자료지 PDF 2개를 만들었어요" in r.get_data(as_text=True), r.get_data(as_text=True)[-1500:]
    r = follow(srv, t.post(f"/t/s/{sid}/report.pdf", data={"csrf": srv["csrf"], "kind": "report"}))
    assert "교사용 리포트 PDF 1개" in r.get_data(as_text=True)
    r = follow(srv, t.post(f"/t/s/{sid}/report.pdf", data={"csrf": srv["csrf"], "kind": "parent", "name": "김민지",
                                                          "note": "꾸준히 했어요", "plan": "어법 보충"}))
    assert "학부모용 분석지 PDF 1개" in r.get_data(as_text=True)
    con = wdb.connect(srv["data"] / wdb.DB_NAME)
    par = con.execute("SELECT * FROM all_prints WHERE kind = 'parent'").fetchone()
    raw = t.get(f"/t/prints/{par['id']}.pdf").data
    import pypdfium2

    text = "".join(pg.get_textpage().get_text_range() for pg in pypdfium2.PdfDocument(raw))
    assert "김민지" in text and "꾸준히 했어요" in text and "유형별 정답률" in text
    assert "forgetting" not in text.lower() and "망각 숙제" not in text        # 지문 글 · 세트 이름은 넣지 않는다
    # 이름 · 의견은 DB에 남지 않는다 (PDF만, 하루 뒤 지움)
    dump = "\n".join(con.iterdump())
    assert "김민지" not in dump and "꾸준히 했어요" not in dump
    others = con.execute("SELECT MIN(expires_at) FROM all_prints WHERE kind != 'parent'").fetchone()[0]
    assert par["expires_at"] < others
    # 기한이 지나면 지운다
    con.execute("UPDATE prints SET expires_at = '2000-01-01T00:00:00.000Z' WHERE kind = 'parent'")
    path = printing.path_of(srv["data"], par)
    t.get("/t/prints")
    assert not path.exists() and con.execute("SELECT COUNT(*) FROM all_prints WHERE kind = 'parent'").fetchone()[0] == 0


def test_print_job_error_is_shown(srv, monkeypatch):
    def boom(spec, data, timeout=0):
        raise RuntimeError("지문 검사에서 오류가 나서 만들지 않았어요")

    monkeypatch.setattr(printing, "run_job", boom)
    ids = upload(srv, FORGET)
    r = follow(srv, srv["t"].post("/t/print/naesin", data={"csrf": srv["csrf"], "pids": list(ids.values()),
                                                          "editions": ["student"]}))
    assert "지문 검사에서 오류" in r.get_data(as_text=True)
