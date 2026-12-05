"""교사용 자료는 따로 된 DB에 (dev56, 선생님 2026-12-05: 만든 PDF의 교사용 · 학생용을 자동으로 구분 —
각각의 파일이 다른 데이터베이스에 저장되도록).

    tutorkit.db          학생용 · 수업용 · 학부모용 · 올린 자료 (prints)
    teacher_prints.db    교사용 · 교사용 리포트 (prints) — 연결에 'tp'로 붙인다
"""

from __future__ import annotations

import sqlite3

import pytest

pytest.importorskip("flask")

from tutorkit.web import create_app, init_data, printing  # noqa: E402
from tutorkit.web import db as wdb  # noqa: E402


def rows_in(path, table="prints"):
    con = sqlite3.connect(str(path))
    try:
        return {r[0]: r[1] for r in con.execute(f"SELECT id, edition FROM {table}")}
    finally:
        con.close()


def fake_job(tmp_path, data):
    out = printing.root(data) / "r_test0001"
    out.mkdir(parents=True)
    for ed in ("student", "teacher"):
        (out / f"x_{ed}.pdf").write_bytes(b"%PDF-1.4 test")
    return out, [{"edition": "student", "file": "x_student.pdf", "pages": 3},
                 {"edition": "teacher", "file": "x_teacher.pdf", "pages": 1}]


@pytest.fixture()
def store(tmp_path):
    data = tmp_path / "webdata"
    init_data(data)
    con = wdb.connect(data / wdb.DB_NAME, data / wdb.ANALYTICS_NAME)
    yield data, con
    con.close()


def test_teacher_db_file_is_created_and_attached(store):
    data, con = store
    assert (data / wdb.TEACHER_NAME).exists()
    assert wdb.has_table(con, "prints", "tp")


def test_save_puts_teacher_edition_in_its_own_db(tmp_path, store):
    data, con = store
    out, files = fake_job(tmp_path, data)
    ids = printing.save(con, "j1", "set", "세트", out, files, meta={"fingerprint": "abc"})
    stu, tch = ids
    assert rows_in(data / wdb.DB_NAME) == {stu: "student"}
    assert rows_in(data / wdb.TEACHER_NAME) == {tch: "teacher"}
    # 화면 · 내려받기는 두 DB를 함께 본다
    assert {r["id"] for r in printing.items(con)} == {stu, tch}
    assert {r["id"] for r in printing.items(con, "j1")} == {stu, tch}
    assert printing.get(con, tch)["edition"] == "teacher"
    assert {r["id"] for r in printing.items(con, edition="teacher")} == {tch}
    assert {r["id"] for r in printing.items(con, edition="student")} == {stu}
    assert len(printing.duplicates(con, "abc")) == 2


def test_move_hide_and_delete_work_on_teacher_rows(tmp_path, store):
    data, con = store
    out, files = fake_job(tmp_path, data)
    stu, tch = printing.save(con, "j1", "set", "세트", out, files, meta={"fingerprint": "abc"})
    sid = wdb.new_id("s_")
    printing.file_to(con, tch, sid, "sub")
    row = printing.get(con, tch)
    assert row["student_id"] == sid and row["category"] == "sub" and row["expires_at"] is None
    assert printing.counts(con)[(sid, "sub")] == 1
    # 같은 내용을 다시 만들면 예전 교사용도 숨긴다
    out2 = printing.root(data) / "r_test0002"
    out2.mkdir()
    for f in files:
        (out2 / f["file"]).write_bytes(b"%PDF-1.4 test")
    printing.save(con, "j2", "set", "세트", out2, files, meta={"fingerprint": "abc"})
    assert printing.get(con, tch)["hidden"] == 1
    printing.delete(con, data, tch)
    assert printing.get(con, tch) is None
    assert tch not in rows_in(data / wdb.TEACHER_NAME)


def test_existing_teacher_rows_move_to_teacher_db(tmp_path):
    """예전 판(한 DB)에 쌓인 교사용 행은 서버를 켤 때 교사용 DB로 옮긴다 — 파일은 그대로."""
    data = tmp_path / "webdata"
    init_data(data)
    raw = sqlite3.connect(str(data / wdb.DB_NAME))
    for rid, ed in (("r_old1", "student"), ("r_old1_1", "teacher"), ("r_rep", "report")):
        raw.execute("INSERT INTO prints (id, job_id, kind, edition, title, file, created_at) "
                    "VALUES (?, 'j', 'set', ?, 't', 'r_old1/x.pdf', '2026-11-20T00:00:00.000Z')", (rid, ed))
    raw.commit()
    raw.close()
    init_data(data)                                  # 새 판으로 서버를 다시 켬
    assert rows_in(data / wdb.DB_NAME) == {"r_old1": "student"}
    assert rows_in(data / wdb.TEACHER_NAME) == {"r_old1_1": "teacher", "r_rep": "report"}


def test_prints_page_filters_by_edition(tmp_path):
    data = tmp_path / "webdata"
    key = init_data(data)
    app = create_app(data, dev=True, testing=True)
    t = app.test_client()
    assert t.post("/t/login", data={"key": key}).status_code == 302
    con = wdb.connect(data / wdb.DB_NAME, data / wdb.ANALYTICS_NAME)
    out, files = fake_job(tmp_path, data)
    printing.save(con, "j1", "set", "구분 세트", out, files)
    con.close()
    page = t.get("/t/prints").get_data(as_text=True)
    assert "구분 세트 · 변형 문제 · 학생용" in page and "구분 세트 · 변형 문제 · 교사용" in page
    page = t.get("/t/prints?e=teacher").get_data(as_text=True)
    assert "구분 세트 · 변형 문제 · 교사용" in page and "구분 세트 · 변형 문제 · 학생용" not in page
    page = t.get("/t/prints?e=student").get_data(as_text=True)
    assert "구분 세트 · 변형 문제 · 학생용" in page and "구분 세트 · 변형 문제 · 교사용" not in page
    assert t.get("/t/backup-teacher.db").status_code == 200
