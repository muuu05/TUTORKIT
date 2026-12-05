"""학생 자료함 · 자료 이름 규칙 · 중복 알림 · 작업 진행 실시간 (2.0.0.dev49, 선생님 2026-11-29)."""

from __future__ import annotations

import json
from io import BytesIO

import pytest

from .conftest import EXAMPLES

pytest.importorskip("flask")
pytest.importorskip("numpy")

from tutorkit.web import create_app, init_data, jobs, printing  # noqa: E402
from tutorkit.web import db as wdb  # noqa: E402

NAESIN = EXAMPLES / "naesin"
FORGET = EXAMPLES / "original" / "01_forgetting.json"


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    data = tmp_path / "webdata"
    key = init_data(data)
    app = create_app(data, dev=True, testing=True)
    api = app.test_client()
    H = {"Authorization": f"Bearer {key}"}
    for a in ("건희", "승우"):
        api.post("/api/t/students", json={"alias": a}, headers=H)
    t = app.test_client()
    assert t.post("/t/login", data={"key": key}).status_code == 302
    t.get("/t/")
    with t.session_transaction() as sess:
        token = sess["csrf"]
    sids = {s["alias"]: s["id"] for s in api.get("/api/t/students", headers=H).json["students"]}
    calls = []

    def fake_run(spec, data_, timeout=0):          # WeasyPrint 없이 — 판마다 작은 PDF 하나
        calls.append(spec["kind"])
        out = printing.root(data_) / wdb.new_id("r_", 8)
        out.mkdir(parents=True, exist_ok=True)
        files = []
        for ed in spec.get("editions") or ["student"]:
            (out / f"{ed}.pdf").write_bytes(b"%PDF-1.5\n")
            files.append({"edition": ed, "file": f"{ed}.pdf", "pages": 3, "errors": [], "warnings": []})
        return out, files

    monkeypatch.setattr(printing, "run_job", fake_run)
    return {"app": app, "t": t, "csrf": token, "data": data, "sids": sids, "calls": calls}


def con_of(srv):
    return wdb.connect(srv["data"] / wdb.DB_NAME)


def follow(srv, r):
    while r.status_code == 302:
        r = srv["t"].get(r.headers["Location"])
    return r


def upload_passages(srv, *paths):
    data = {"csrf": srv["csrf"], "files": [(BytesIO(p.read_bytes()), p.name) for p in paths]}
    srv["t"].post("/t/passages", data=data, content_type="multipart/form-data")
    return {r["name"]: r["id"] for r in con_of(srv).execute("SELECT id, name FROM passages")}


# ---------------------------------------------------------------------------
# 이름 규칙 · 지문 순서와 상관없는 지문(fingerprint)
# ---------------------------------------------------------------------------
def test_nice_name_rule():
    row = {"kind": "workbook", "edition": "teacher", "title": "2025.10 고1 (33~40) 워크북", "source": "",
           "file": "r_x/workbook_teacher.pdf"}

    class R(dict):
        def keys(self):
            return super().keys()

    r = R(row)
    assert printing.nice_name(r, "건희") == "건희 · 2025.10 고1 (33~40) · 워크북 · 교사용"
    ana = R(row | {"kind": "analysis", "edition": "student", "title": "Science for All 지문 분석 (수업용)"})
    assert printing.nice_name(ana) == "Science for All · 지문 분석 · 수업용"
    assert printing.download_name(r, "건희") == "건희_2025.10 고1 (33~40)_워크북_교사용.pdf"
    assert printing.download_name(R(row | {"title": 'a/b:c'}), "") == "a_b_c_워크북_교사용.pdf"


def test_fingerprint_ignores_title():
    spec = {"kind": "naesin", "title": "중간 대비", "editions": ["student"], "passages": [1]}
    a = printing.fingerprint("naesin", spec)
    b = printing.fingerprint("naesin", spec | {"title": "다른 이름"})
    c = printing.fingerprint("naesin", spec | {"editions": ["teacher"]})
    assert a == b and a != c


# ---------------------------------------------------------------------------
# 중복 — 알려 주고 고르게
# ---------------------------------------------------------------------------
def test_same_pdf_asks_before_making_again(srv):
    t = srv["t"]
    ids = upload_passages(srv, FORGET)
    form = {"csrf": srv["csrf"], "pids": list(ids.values()), "editions": ["student", "teacher"], "title": "중간 대비"}
    follow(srv, t.post("/t/print/naesin", data=form))
    assert srv["calls"] == ["naesin"]
    # 같은 내용(이름만 바꿈) → 먼저 묻는다
    r = t.post("/t/print/naesin", data=form | {"title": "이름만 바꿈"})
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and "이미 만든 자료가 있어요" in page and "그래도 새로 만들기" in page
    assert srv["calls"] == ["naesin"]
    assert 'name="again" value="1"' in page and 'name="pids"' in page
    # 그래도 새로 → 만들고 예전 것은 숨김
    follow(srv, t.post("/t/print/naesin", data=form | {"again": "1"}))
    assert srv["calls"] == ["naesin", "naesin"]
    con = con_of(srv)
    assert con.execute("SELECT COUNT(*) FROM all_prints WHERE hidden = 0").fetchone()[0] == 2
    assert con.execute("SELECT COUNT(*) FROM all_prints WHERE hidden = 1").fetchone()[0] == 2


def test_same_job_running_is_not_started_twice(srv):
    con = con_of(srv)
    fp = "abc"
    jid = jobs.create(con, "print", fingerprint=fp)
    assert jobs.same_running(con, fp)["id"] == jid
    con.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (jid,))
    assert jobs.same_running(con, fp) is None and jobs.same_running(con, "") is None


def test_tidy_hides_old_copies_of_old_prints(srv):
    con = con_of(srv)
    for i, t_ in enumerate(("2026-11-01T00:00:00.000Z", "2026-11-02T00:00:00.000Z", "2026-11-03T00:00:00.000Z")):
        con.execute("INSERT INTO prints (id, job_id, kind, edition, title, file, created_at) "
                    "VALUES (?, 'j', 'set', 'teacher', '승우 변형 ①', 'x/a.pdf', ?)", (f"r_{i}", t_))
    page = srv["t"].get("/t/prints").get_data(as_text=True)
    assert "2개</b> 있어요" in page
    follow(srv, srv["t"].post("/t/prints/tidy", data={"csrf": srv["csrf"]}))
    left = [r["id"] for r in con.execute("SELECT id FROM all_prints WHERE hidden = 0")]
    assert left == ["r_2"]                                                    # 가장 새것만


# ---------------------------------------------------------------------------
# 학생 자료함
# ---------------------------------------------------------------------------
def _unit(srv):
    body = EXAMPLES / "units" / "01_forgetting_unit.json"
    r = srv["t"].post("/t/units", data={"csrf": srv["csrf"], "name": "영어II 3과", "text": body.read_text("utf-8")})
    assert r.status_code in (200, 302)
    con = con_of(srv)
    uid = con.execute("SELECT id FROM units").fetchone()["id"]
    srv["t"].post(f"/t/u/{uid}/confirm", data={"csrf": srv["csrf"]})
    return uid


def test_unit_owner_files_pdfs_into_student_box(srv):
    t = srv["t"]
    uid = _unit(srv)
    gun = srv["sids"]["건희"]
    page = t.get(f"/t/u/{uid}").get_data(as_text=True)
    assert "이 단원의 자료함" in page
    follow(srv, t.post(f"/t/u/{uid}/owner", data={"csrf": srv["csrf"], "student_id": gun, "category": "textbook"}))
    follow(srv, t.post(f"/t/u/{uid}/pdf", data={"csrf": srv["csrf"], "editions": ["student", "teacher"]}))
    con = con_of(srv)
    rows = con.execute("SELECT * FROM all_prints").fetchall()
    assert len(rows) == 2 and {r["student_id"] for r in rows} == {gun} and {r["category"] for r in rows} == {"textbook"}
    assert all(r["expires_at"] is None for r in rows)                        # 자료함에 든 것은 지우지 않음
    box = t.get(f"/t/s/{gun}").get_data(as_text=True)                        # 기본 탭 = 자료함
    assert "자료함" in box and "교과서" in box and "건희 · " in box and "워크북 · 교사용" in box
    f = t.get(f"/t/prints/{rows[0]['id']}.pdf?dl=1")
    assert "%EA%B1%B4%ED%9D%AC" in f.headers["Content-Disposition"]            # 내려받는 이름도 규칙대로 (건희_…)
    # 다른 학생 자료함으로 옮기기 · 빼기 (빼면 30일 뒤 지움)
    t.post(f"/t/prints/{rows[0]['id']}/file", data={"csrf": srv["csrf"], "student_id": "", "category": ""})
    r0 = con.execute("SELECT * FROM all_prints WHERE id = ?", (rows[0]["id"],)).fetchone()
    assert r0["student_id"] == "" and r0["expires_at"]
    page = t.get("/t/prints").get_data(as_text=True)
    assert "자료함을 정하지 않은 PDF" in page and "건희" in page
    # next는 선생님 화면 안으로만
    r = t.post(f"/t/prints/{rows[0]['id']}/file", data={"csrf": srv["csrf"], "student_id": gun,
                                                        "category": "mock", "next": "https://evil.example/"})
    assert r.headers["Location"].startswith("/t/prints")


def test_batch_asks_about_duplicates(srv):
    t = srv["t"]
    uid = _unit(srv)
    form = {"csrf": srv["csrf"], "units": [uid], "kinds": ["workbook"]}
    follow(srv, t.post("/t/units/batch", data=form))
    assert srv["calls"] == ["workbook"]
    r = t.post("/t/units/batch", data=form)
    assert r.status_code == 200 and "있는 것은 그대로 쓰고" in r.get_data(as_text=True)
    follow(srv, t.post("/t/units/batch", data=form | {"dup": "skip"}))
    assert srv["calls"] == ["workbook"]                                       # 건너뜀
    follow(srv, t.post("/t/units/batch", data=form | {"dup": "again"}))
    assert srv["calls"] == ["workbook", "workbook"]


def test_upload_class_material_to_student_box(srv):
    t = srv["t"]
    gun = srv["sids"]["건희"]
    r = t.post(f"/t/s/{gun}/files", data={"csrf": srv["csrf"], "category": "sub", "name": "",
                                         "file": [(BytesIO(b"%PDF-1.5\n"), "수특 3강.pdf"),
                                                  (BytesIO(b"HWP"), "어휘 정리.hwp")]},
               content_type="multipart/form-data")
    assert r.status_code == 302
    page = follow(srv, r).get_data(as_text=True)
    assert "2개를 올렸어요" in page and "수특 3강" in page and "어휘 정리" in page and "부교재" in page
    con = con_of(srv)
    hwp = con.execute("SELECT * FROM all_prints WHERE orig_name = '어휘 정리.hwp'").fetchone()
    assert hwp["kind"] == "upload" and hwp["category"] == "sub" and hwp["expires_at"] is None
    f = t.get(f"/t/prints/{hwp['id']}/file?dl=1")
    assert f.status_code == 200 and f.data == b"HWP" and ".hwp" in f.headers["Content-Disposition"]
    bad = t.post(f"/t/s/{gun}/files", data={"csrf": srv["csrf"], "category": "sub",
                                           "file": [(BytesIO(b"x"), "virus.exe")]}, content_type="multipart/form-data")
    assert bad.status_code == 400 and "파일만 올릴 수 있어요" in bad.get_data(as_text=True)


def test_student_page_tabs(srv):
    t = srv["t"]
    gun = srv["sids"]["건희"]
    for tab, word in (("files", "수업 자료 올리기"), ("work", "아직 받은 과제가 없어요"), ("vocab", "단어 계획"),
                      ("log", "기록이 없어요"), ("admin", "코드 재발급")):
        page = t.get(f"/t/s/{gun}?tab={tab}").get_data(as_text=True)
        assert word in page, tab
        assert 'class="tabs"' in page


# ---------------------------------------------------------------------------
# 작업 진행 실시간
# ---------------------------------------------------------------------------
def test_job_info_log_and_fraction(srv):
    con = con_of(srv)
    jid = jobs.create(con, "import")
    jobs._say(con, jid, "차례를 기다리는 중")
    jobs._say(con, jid, "시작", status="running", started_at=wdb.now())
    jobs._say(con, jid, "33번 (3/8): Claude가 쓰는 중")
    jobs._say(con, jid, "33번 (3/8): Claude가 쓰는 중")                     # 같은 글은 한 줄
    i = jobs.info(con, jobs.get(con, jid))
    assert i["fraction"] == [3, 8] and i["status"] == "running" and not i["stalled"]
    assert [m for _t, m in i["log"]] == ["차례를 기다리는 중", "시작", "33번 (3/8): Claude가 쓰는 중"]
    con.execute("UPDATE jobs SET updated_at = '2020-01-01T00:00:00.000Z' WHERE id = ?", (jid,))
    assert jobs.info(con, jobs.get(con, jid))["stalled"]
    # 화면 · JSON · 모든 화면 위 띠
    t = srv["t"]
    page = t.get(f"/t/jobs/{jid}").get_data(as_text=True)
    assert 'id="joblive"' in page and "차례 기다림" in page and "3 / 8" in page and "멈춘 것 같아요" in page
    j = t.get(f"/t/jobs/{jid}.json").json
    assert j["live"]["fraction"] == [3, 8] and j["page"].endswith(jid)
    act = t.get("/t/jobs-active.json").json
    assert act["jobs"][0]["id"] == jid and act["jobs"][0]["label"] == "모의고사 가져오기"
    home = t.get("/t/").get_data(as_text=True)
    assert 'id="jobband"' in home and "live.js" in home
    assert "3/8" not in json.dumps(srv["app"].test_client().get("/t/jobs-active.json").status_code)  # 선생님만
    assert srv["app"].test_client().get("/t/jobs-active.json").status_code == 302


def test_finished_job_page_does_not_poll(srv):
    con = con_of(srv)
    jid = jobs.create(con, "import")
    jobs._say(con, jid, "시작", status="running", started_at=wdb.now())
    con.execute("UPDATE jobs SET status = 'error', error = '시험 실패', finished_at = ? WHERE id = ?", (wdb.now(), jid))
    page = srv["t"].get(f"/t/jobs/{jid}").get_data(as_text=True)
    assert 'id="joblive"' not in page and "시험 실패" in page
