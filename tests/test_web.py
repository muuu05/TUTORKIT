"""웹 서비스 — 학생 코드 · 수업 페이지 기록 · 숙제 채점 · 선생님 화면 · 학습 분석 DB · 알림 · 웹 앱 · 명령줄 sync."""

from __future__ import annotations

import json
import re
import threading

import pytest
from typer.testing import CliRunner

from tutorkit.io import load_passage
from tutorkit.variants import build_set
from tutorkit.video.anim import anim_script
from tutorkit.video.lesson import script_questions
from tutorkit.video.render import build_html
from tutorkit.video.timeline import build
from tutorkit.video.voice import Voice

from .conftest import EXAMPLES

pytest.importorskip("flask")

from tutorkit.web import create_app, init_data, prepare, set_teacher_key  # noqa: E402
from tutorkit.web import db as wdb  # noqa: E402
from tutorkit.web.security import check_key, code_hash, norm_code  # noqa: E402
from tutorkit.web.service import objective_only  # noqa: E402

STORY = EXAMPLES / "original" / "02_first_speech.json"
XH = {"X-Requested-With": "tutorkit"}


def wait_js(page, expr: str, timeout: float = 10.0) -> None:
    """페이지에서 expr이 참이 될 때까지 (파이썬에서 물어봄). wait_for_function은 페이지 안에서 문자열을 실행해
    우리 CSP(unsafe-eval 없음)에 막힐 수 있다."""
    import time

    end = time.monotonic() + timeout
    while not page.evaluate(expr):
        if time.monotonic() > end:
            raise AssertionError(f"기다려도 참이 아님: {expr}")
        page.wait_for_timeout(100)


@pytest.fixture()
def server(tmp_path):
    """새 저장소 + 앱 + 선생님 키 + 학생 두 명."""
    data = tmp_path / "webdata"
    key = init_data(data)
    app = create_app(data, dev=True, testing=True)
    api = app.test_client()
    H = {"Authorization": f"Bearer {key}"}
    codes = {a: api.post("/api/t/students", json={"alias": a}, headers=H).json["code"] for a in ("민지", "현우")}
    return {"app": app, "key": key, "H": H, "codes": codes, "data": data, "api": api}


def lesson_payload():
    p = load_passage(STORY).passage
    s = anim_script(p)
    qs = script_questions(s, "첫 발표").model_copy(update={"set_id": "2026-10-06_첫-발표_s1"})
    page = build_html(s, build(s, Voice()), interactive=True, meta={"lesson": "첫 발표"})
    return qs, page


def homework_set(original):
    qs = build_set([original.passage], ["grammar", "vocab", "insert", "blank", "arrange"], 1, "망각 변형")
    qs, dropped = objective_only(qs)
    return qs.model_copy(update={"set_id": "2026-10-06_망각-변형_s1"}), dropped


def assign(srv, kind, qs, page=None, students=("민지", "현우"), **kw):
    r = srv["api"].post("/api/t/assignments", headers=srv["H"], json={
        "kind": kind, "title": kw.get("title", qs.name), "qset": json.loads(qs.model_dump_json(by_alias=True)),
        "page": page, "students": list(students), "due": kw.get("due"), "show_answers": kw.get("show_answers", True)})
    assert r.status_code == 200, r.json
    return r.json["id"]


def both(srv):
    """운영 DB + 학습 분석 DB(an)를 붙인 연결."""
    return wdb.connect(srv["data"] / wdb.DB_NAME, srv["data"] / wdb.ANALYTICS_NAME)


def student_client(srv, alias):
    c = srv["app"].test_client()
    r = c.post("/login", data={"code": srv["codes"][alias]})
    assert r.status_code == 302
    return c


# ---------------------------------------------------------------------------
# 열쇠 · 코드
# ---------------------------------------------------------------------------
def test_teacher_key_hashed_and_rotated(server):
    con = wdb.connect(server["data"] / wdb.DB_NAME)
    stored = wdb.get_meta(con, "teacher_key")
    assert server["key"] not in stored and stored.startswith("scrypt$")
    assert check_key(server["key"], stored) and not check_key("x" + server["key"], stored)
    new = set_teacher_key(server["data"])
    assert server["api"].get("/api/t/ping", headers=server["H"]).status_code == 401
    assert server["api"].get("/api/t/ping", headers={"Authorization": f"Bearer {new}"}).status_code == 200
    assert init_data(server["data"]) is None                    # 이미 키가 있으면 새로 만들지 않음


def test_key_command_refuses_missing_store(tmp_path, monkeypatch):
    """--data를 빠뜨려도 엉뚱한 폴더에 새 저장소(와 쓸모없는 키)를 만들지 않는다."""
    from tutorkit.cli import app as cli_app
    from tutorkit.web.__main__ import main as server_main

    monkeypatch.delenv("TUTORKIT_WEB_DATA", raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as e:
        server_main(["key"])
    assert "저장소가 없습니다" in str(e.value) and not (tmp_path / "webdata").exists()
    r = CliRunner().invoke(cli_app, ["web", "key", "--data", str(tmp_path / "nowhere")])
    assert r.exit_code == 2 and "저장소가 없습니다" in r.output and not (tmp_path / "nowhere").exists()


def test_codes_are_hashed_and_normalized(server):
    con = wdb.connect(server["data"] / wdb.DB_NAME)
    code = server["codes"]["민지"]
    assert re.fullmatch(r"[A-Z2-9]{3}-[A-Z2-9]{3}", code) and not set("01OIL") & set(code)
    rows = con.execute("SELECT code_hash FROM students").fetchall()
    assert all(code not in r["code_hash"] and norm_code(code) not in r["code_hash"] for r in rows)
    assert code_hash(wdb.get_meta(con, "code_pepper"), code.lower().replace("-", " ")) in [r[0] for r in rows]
    c = server["app"].test_client()
    assert c.post("/login", data={"code": code.lower().replace("-", "")}).status_code == 302
    assert "민지님" in c.get("/").get_data(as_text=True)


def test_wrong_codes_are_rate_limited(server):
    c = server["app"].test_client()
    codes = [c.post("/login", data={"code": "ZZZ-ZZ9"}).status_code for _ in range(21)]
    assert codes[:20] == [401] * 20 and codes[20] == 429
    assert c.post("/login", data={"code": server["codes"]["민지"]}).status_code == 429   # 막힌 동안은 맞는 코드도


def test_reissue_logs_out_old_devices(server):
    c = student_client(server, "민지")
    t = server["app"].test_client()
    t.post("/t/login", data={"key": server["key"]})
    sid = server["api"].get("/api/t/students", headers=server["H"]).json["students"][0]["id"]
    with t.session_transaction() as sess:
        token = sess.get("csrf") or "x"
    t.get(f"/t/s/{sid}")
    with t.session_transaction() as sess:
        token = sess["csrf"]
    html = t.post(f"/t/s/{sid}/code", data={"csrf": token}).get_data(as_text=True)
    new = re.search(r'class="codebox"[^>]*>([A-Z2-9]{3}-[A-Z2-9]{3})<', html).group(1)
    assert "코드를 넣어 주세요" in c.get("/").get_data(as_text=True)         # 이전 기기는 나가짐
    assert c.post("/login", data={"code": server["codes"]["민지"]}).status_code == 401
    assert c.post("/login", data={"code": new}).status_code == 302


# ---------------------------------------------------------------------------
# 수업 페이지
# ---------------------------------------------------------------------------
def test_lesson_flow_first_attempt_and_replays(server):
    qs, page = lesson_payload()
    aid = assign(server, "lesson", qs, page)
    c = student_client(server, "민지")
    html = c.get(f"/a/{aid}").get_data(as_text=True)
    assert "window.TK_REPORT = " in html and f"/api/a/{aid}/events" in html
    key0 = qs.questions[0].answer
    wrong0 = 1 - key0
    ev = [{"type": "start", "t": 0}, {"type": "answer", "q": 0, "choice": wrong0, "correct": True},
          {"type": "seek", "from": 50, "to": 10}, {"type": "answer", "q": 0, "choice": key0},
          {"type": "answer", "q": 1, "choice": qs.questions[1].answer}, {"type": "again"},
          {"type": "answer", "q": 9, "choice": 0}, {"type": "nope"}, {"type": "finish", "t": 200}]
    r = c.post(f"/api/a/{aid}/events", json={"events": ev}, headers=XH)
    assert r.status_code == 200 and r.json["finished"] and r.json["stored"] == 7
    con = wdb.connect(server["data"] / wdb.DB_NAME)
    att = con.execute("SELECT * FROM attempts").fetchone()
    assert json.loads(att["first"]) == {"0": wrong0, "1": qs.questions[1].answer}   # 페이지의 correct는 무시
    assert att["score"] == 1 and att["total"] == len(qs.questions) and att["replays"] == 2
    # 끝낸 직후 결과 화면은 '다시 봄'이 아니다
    c.get(f"/a/{aid}")
    assert con.execute("SELECT replays FROM attempts").fetchone()[0] == 2
    # 시간이 지나 다시 열고 답해도 첫 시도 점수는 그대로, 다시 본 횟수만 는다
    con.execute("UPDATE attempts SET finished_at = '2026-01-01T00:00:00.000Z'")
    c.get(f"/a/{aid}")
    c.post(f"/api/a/{aid}/events", json={"events": [{"type": "answer", "q": 2, "choice": qs.questions[2].answer},
                                                    {"type": "finish"}]}, headers=XH)
    att = con.execute("SELECT * FROM attempts").fetchone()
    assert att["score"] == 1 and "2" not in json.loads(att["first"]) and att["replays"] == 3
    rec = server["api"].get("/api/t/sync", headers=server["H"]).json["records"][0]
    assert rec["responses"] == [wrong0 + 1, qs.questions[1].answer + 1, None] and rec["student"] == "민지"


def test_events_need_login_and_same_origin(server):
    qs, page = lesson_payload()
    aid = assign(server, "lesson", qs, page)
    anon = server["app"].test_client()
    assert anon.post(f"/api/a/{aid}/events", json={"events": []}, headers=XH).status_code == 401
    c = student_client(server, "민지")
    c.get(f"/a/{aid}")
    evil = {"Origin": "https://evil.example"}
    assert c.post(f"/api/a/{aid}/events", json={"events": []}, headers=evil).status_code == 403
    assert c.post(f"/api/a/{aid}/events", json={"events": []}).status_code == 403          # 머리말도 Origin도 없음
    assert c.post(f"/api/a/{aid}/events", json={"events": []},
                  headers={"Origin": "http://localhost"}).status_code == 200
    assert anon.get(f"/a/{aid}").status_code == 302


# ---------------------------------------------------------------------------
# 숙제
# ---------------------------------------------------------------------------
def test_homework_hides_answers_until_submit(server, original):
    qs, dropped = homework_set(original)
    assert dropped == 1 and all(q.choice_style != "write" for q in qs.questions)
    aid = assign(server, "homework", qs)
    c = student_client(server, "민지")
    page = c.get(f"/a/{aid}").get_data(as_text=True)
    assert page.count('class="card hq"') == len(qs.questions)
    for q in qs.questions:                                      # 정답·해설은 제출 전 화면에 없다
        assert q.solution.answer_text not in page
        assert all(line not in page for line in q.solution.lines if len(line) > 12)
    assert "정답" not in page
    post = lambda q, ch: c.post(f"/api/a/{aid}/answer", json={"q": q, "choice": ch}, headers=XH)  # noqa: E731
    assert post(0, 9).status_code == 400 and post(99, 0).status_code == 400
    for i, q in enumerate(qs.questions):
        assert post(i, q.answer if i % 2 == 0 else (q.answer + 1) % 5).status_code == 200
    assert post(1, None).status_code == 200                     # 지우기
    r = c.post(f"/api/a/{aid}/submit", headers=XH)
    want = sum(1 for i, _ in enumerate(qs.questions) if i % 2 == 0)
    assert r.json["score"] == want and r.json["total"] == len(qs.questions)
    assert post(0, 0).status_code == 400                        # 제출 뒤에는 못 바꿈
    review = c.get(f"/a/{aid}").get_data(as_text=True)
    assert "정답" in review and qs.questions[0].solution.answer_text.split()[0] in review


def test_homework_hide_answers_option(server, original):
    qs, _ = homework_set(original)
    aid = assign(server, "homework", qs, show_answers=False)
    c = student_client(server, "현우")
    c.get(f"/a/{aid}")
    c.post(f"/api/a/{aid}/submit", headers=XH)
    review = c.get(f"/a/{aid}").get_data(as_text=True)
    assert "선생님과 함께 확인" in review and qs.questions[0].solution.answer_text not in review


def test_homework_rejects_write_questions(server, original):
    qs = build_set([original.passage], ["arrange"], 1, "배열")
    r = server["api"].post("/api/t/assignments", headers=server["H"], json={
        "kind": "homework", "title": "x", "qset": json.loads(qs.model_dump_json(by_alias=True)), "students": []})
    assert r.status_code == 400 and "선택형" in r.json["error"]


# ---------------------------------------------------------------------------
# 선생님 화면
# ---------------------------------------------------------------------------
def teacher_client(srv):
    t = srv["app"].test_client()
    assert t.post("/t/login", data={"key": srv["key"]}).status_code == 302
    t.get("/t/")
    with t.session_transaction() as sess:
        token = sess["csrf"]
    return t, token


def test_teacher_pages_and_csrf(server, original):
    qs, page = lesson_payload()
    aid = assign(server, "lesson", qs, page, due="2026-10-01")
    c = student_client(server, "민지")
    c.get(f"/a/{aid}")
    c.post(f"/api/a/{aid}/events", json={"events": [{"type": "answer", "q": i, "choice": q.answer}
                                                    for i, q in enumerate(qs.questions)] + [{"type": "finish"}]},
           headers=XH)
    anon = server["app"].test_client()
    assert anon.get("/t/").status_code == 302
    assert anon.post("/t/login", data={"key": "wrong"}).status_code == 401
    t, token = teacher_client(server)
    home = t.get("/t/").get_data(as_text=True)                  # 홈 = 학생 카드 (과제 카드는 /t/assignments)
    assert "민지" in home and "현우" in home and "student-card" in home and "완료 1/2" not in home
    dash = t.get("/t/assignments").get_data(as_text=True)
    assert "완료 1/2" in dash and "현우 안 함" in dash and "마감 10/01 지남" in dash
    detail = t.get(f"/t/a/{aid}").get_data(as_text=True)
    assert "100%" in detail and "/a/" + aid in detail
    assert t.post("/t/students", data={"alias": "지수"}).status_code == 400            # CSRF 없음
    added = t.post("/t/students", data={"alias": "지수", "csrf": token}).get_data(as_text=True)
    assert re.search(r'class="codebox"[^>]*>[A-Z2-9]{3}-[A-Z2-9]{3}<', added)
    preview = t.get(f"/t/a/{aid}/preview").get_data(as_text=True)
    assert "window.TK_REPORT = " not in preview                 # 미리보기는 기록하지 않음
    sid = [s for s in server["api"].get("/api/t/students", headers=server["H"]).json["students"]
           if s["alias"] == "민지"][0]["id"]
    assert "끝냄" in t.get(f"/t/s/{sid}?tab=work").get_data(as_text=True)
    t.post(f"/t/a/{aid}/reset/{sid}", data={"csrf": token})
    assert "완료 0/2" in t.get("/t/assignments").get_data(as_text=True)


def test_assignment_settings(server, original):
    qs, _ = homework_set(original)
    aid = assign(server, "homework", qs, students=("민지",), show_answers=False)
    t, token = teacher_client(server)
    con = wdb.connect(server["data"] / wdb.DB_NAME)
    sid_h = [s["id"] for s in server["api"].get("/api/t/students", headers=server["H"]).json["students"]
             if s["alias"] == "현우"][0]
    r = t.post(f"/t/a/{aid}", data={"csrf": token, "title": "   ", "due": "2026-10-20",
                                    "show_answers": ["0", "1"], "add": [sid_h, "s_없는학생"]})
    assert r.status_code == 302
    row = con.execute("SELECT * FROM assignments WHERE id = ?", (aid,)).fetchone()
    assert row["title"] == qs.name and row["due"] == "2026-10-20" and row["show_answers"] == 1   # 빈 제목은 그대로
    assert {x[0] for x in con.execute("SELECT student_id FROM targets WHERE assignment_id = ?", (aid,))} >= {sid_h}
    t.post(f"/t/a/{aid}", data={"csrf": token, "show_answers": "0", "due": ""})
    row = con.execute("SELECT * FROM assignments WHERE id = ?", (aid,)).fetchone()
    assert row["show_answers"] == 0 and row["due"] is None
    assert t.post(f"/t/a/{aid}", data={"csrf": token, "due": "10월 20일"}).status_code == 400


def test_delete_student_removes_everything(server):
    qs, page = lesson_payload()
    aid = assign(server, "lesson", qs, page)
    c = student_client(server, "민지")
    c.get(f"/a/{aid}")
    t, token = teacher_client(server)
    sid = server["api"].get("/api/t/students", headers=server["H"]).json["students"][0]["id"]
    assert t.post(f"/t/s/{sid}/delete", data={"csrf": token, "confirm_alias": "아무개"}).status_code == 400
    assert t.post(f"/t/s/{sid}/delete", data={"csrf": token, "confirm_alias": "민지"}).status_code == 302
    con = both(server)
    for table in ("students", "attempts", "targets", "push_subs"):
        assert con.execute(f"SELECT COUNT(*) FROM {table} WHERE {'id' if table == 'students' else 'student_id'} = ?",
                           (sid,)).fetchone()[0] == 0
    for table, col in (("events", "learner"), ("assigned", "learner"), ("learners", "id")):   # 학습 분석 DB에서도
        assert con.execute(f"SELECT COUNT(*) FROM an.{table} WHERE {col} = ?", (sid,)).fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM an.learners").fetchone()[0] == 1           # 다른 학생은 그대로


def test_export_is_pseudonymous(server):
    qs, page = lesson_payload()
    aid = assign(server, "lesson", qs, page)
    student_client(server, "민지").get(f"/a/{aid}")
    t, _ = teacher_client(server)
    body = t.get("/t/export/events.jsonl").get_data(as_text=True)
    rows = [json.loads(x) for x in body.splitlines()]
    assert rows and all(r["learner"].startswith("s_") for r in rows) and "민지" not in body
    contents = t.get("/t/export/contents.json").get_json()
    assert contents["contents"][0]["id"] == aid and contents["contents"][0]["items"][0]["qid"]
    assert t.get("/t/export/items.csv").status_code == 200 and t.get("/t/backup.db").status_code == 200
    blob = t.get("/t/export/analytics.db").data
    assert blob.startswith(b"SQLite format 3") and "민지".encode() not in blob
    page = t.get("/t/analytics").get_data(as_text=True)
    assert "학습자" in page and "built-in" not in page
    assert re.search(r"<b>(\d+)</b><span>문항</span>", page).group(1) == str(len(qs.questions))


def test_security_headers_and_robots(server):
    c = server["app"].test_client()
    r = c.get("/")
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Robots-Tag"].startswith("noindex")
    assert "Disallow: /" in c.get("/robots.txt").get_data(as_text=True)


# ---------------------------------------------------------------------------
# 명령줄 — assign · status · sync (실제 HTTP 서버로)
# ---------------------------------------------------------------------------
def test_cli_assign_status_sync(server, original, tmp_path, monkeypatch):
    from werkzeug.serving import make_server

    from tutorkit.cli import app as cli

    httpd = make_server("127.0.0.1", 0, server["app"])
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    monkeypatch.setenv("TUTORKIT_SERVER", base)
    monkeypatch.setenv("TUTORKIT_TEACHER_KEY", server["key"])
    data = tmp_path / "data"
    try:
        qs = build_set([original.passage], ["grammar", "vocab", "arrange"], 1, "망각 숙제")
        qfile = tmp_path / "망각_questions.json"
        qfile.write_text(qs.model_dump_json(by_alias=True), encoding="utf-8")
        run = CliRunner().invoke
        r = run(cli, ["web", "assign", str(qfile), "--students", "민지,없는애", "--data", str(data),
                      "--date", "2026-10-06", "--due", "2026-10-09"])
        assert r.exit_code == 0, r.output
        assert "서술형 1문항" in r.output and "없는애" in r.output
        aid = re.search(r"/a/([a-z0-9]{8})", r.output).group(1)
        sets = list((data / "sets").glob("*.json"))
        assert len(sets) == 1 and "온라인" in sets[0].name                # 선택형만 담은 세트를 내 은행에
        c = student_client(server, "민지")
        c.get(f"/a/{aid}")
        stored = json.loads(sets[0].read_text(encoding="utf-8"))
        for i, q in enumerate(stored["questions"]):
            c.post(f"/api/a/{aid}/answer", json={"q": i, "choice": q["answer"]}, headers=XH)
        c.post(f"/api/a/{aid}/submit", headers=XH)
        r = run(cli, ["web", "status"])
        assert r.exit_code == 0 and "완료 1/1" in r.output and "민지 2/2" in r.output
        (data / "web").mkdir(parents=True, exist_ok=True)                 # 2.0.0.dev4가 남긴 옛 파일
        (data / "web" / "events.jsonl").write_text(json.dumps(
            {"id": 0, "at": "2026-10-04T00:00:00.000Z", "student": "s_old", "assignment": "x", "set_id": "s",
             "type": "open", "q": None, "qid": None, "t": None, "data": {"note": "이전 판"}}, ensure_ascii=False)
            + "\n", encoding="utf-8")
        r = run(cli, ["web", "sync", "--data", str(data)])
        assert r.exit_code == 0, r.output
        lines = (data / "records" / "민지.jsonl").read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1 and json.loads(lines[0])["responses"] == [q["answer"] + 1 for q in stored["questions"]]
        events = (data / "analytics" / "events.jsonl").read_text(encoding="utf-8")
        assert '"learner": "s_' in events and "민지" not in events and "이전 판" in events   # 옛 파일도 옮겨 붙음
        assert not (data / "web" / "events.jsonl").exists()
        snap = json.loads((data / "analytics" / "contents.json").read_text(encoding="utf-8"))
        assert snap["contents"][0]["kind"] == "homework" and "민지" not in json.dumps(snap, ensure_ascii=False)
        assert "민지" in (data / "web" / "students.json").read_text(encoding="utf-8")      # ID ↔ 별칭은 data/web에만
        r = run(cli, ["web", "sync", "--data", str(data)])            # 두 번 해도 같은 기록을 또 쓰지 않음
        assert "기록 0줄" in r.output
        r = run(cli, ["report", "민지", "--data", str(data)])
        assert r.exit_code == 0 and "100%" in r.output
        monkeypatch.setenv("TUTORKIT_TEACHER_KEY", "wrong-key")
        r = run(cli, ["web", "status"])
        assert r.exit_code == 1 and "선생님 키" in r.output
    finally:
        httpd.shutdown()


@pytest.mark.slow
def test_lesson_page_reports_in_browser(server):
    """실제 브라우저(휴대폰 크기)에서 수업 페이지를 끝까지 → 서버에 첫 시도 답과 끝이 기록된다."""
    from werkzeug.serving import make_server

    from .test_video import _chromium_ok

    if not _chromium_ok():
        pytest.skip("Chromium 없음")
    from playwright.sync_api import sync_playwright

    qs, page = lesson_payload()
    aid = assign(server, "lesson", qs, page)
    httpd = make_server("127.0.0.1", 0, server["app"])
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            ctx = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            p = ctx.new_page()
            errors: list[str] = []
            p.on("pageerror", lambda e, errs=errors: errs.append(str(e)))
            p.goto(f"{base}/a/{aid}")
            p.fill("#code", server["codes"]["현우"])
            with p.expect_navigation():
                p.tap("button[type=submit]")
            wait_js(p, "window.tkPlayer !== undefined")
            p.tap(".start-btn")
            picks = []
            while True:
                p.evaluate("window.tkPlayer.advance(900)")
                st = p.evaluate("window.tkPlayer.state()")
                if st["finished"]:
                    break
                p.locator(".panel-ask button").first.tap()
                picks.append(0)
            wait_js(p, "document.querySelector('.rs-msg').textContent.includes('전달됐어요')")
            assert errors == []
            b.close()
    finally:
        httpd.shutdown()
    con = both(server)
    att = con.execute("SELECT * FROM attempts WHERE assignment_id = ?", (aid,)).fetchone()
    assert att["finished_at"] and json.loads(att["first"]) == {str(i): 0 for i in range(len(picks))}
    kinds = {r[0] for r in con.execute("SELECT type FROM an.events WHERE content = ?", (aid,))}
    assert {"open", "start", "hold", "answer", "scene", "finish"} <= kinds


# ---------------------------------------------------------------------------
# 학습 분석 DB — 운영 DB와 따로, 별칭 · 제목 · 문항 글 없이
# ---------------------------------------------------------------------------
def test_analytics_db_is_separate_and_alias_free(server, original):
    qs, page = lesson_payload()
    aid = assign(server, "lesson", qs, page, title="민지 보충 — 첫 발표", due="2026-10-20")
    hq, _ = homework_set(original)
    hid = assign(server, "homework", hq, students=("현우",))
    c = student_client(server, "민지")
    c.get(f"/a/{aid}")
    c.post(f"/api/a/{aid}/events", json={"events": [{"type": "answer", "q": 0, "choice": qs.questions[0].answer},
                                                    {"type": "finish"}]}, headers=XH)
    h = student_client(server, "현우")
    h.get(f"/a/{hid}")
    h.post(f"/api/a/{hid}/answer", json={"q": 0, "choice": hq.questions[0].answer}, headers=XH)
    h.post(f"/api/a/{hid}/submit", headers=XH)
    con = both(server)
    assert not wdb.has_table(con, "events")                               # 운영 DB에는 행동 기록이 없다
    assert con.execute("SELECT COUNT(*) FROM an.learners").fetchone()[0] == 2
    assert {r["kind"] for r in con.execute("SELECT kind FROM an.contents")} == {"lesson", "homework"}
    assert con.execute("SELECT COUNT(*) FROM an.assigned WHERE content = ?", (aid,)).fetchone()[0] == 2
    assert con.execute("SELECT due FROM an.contents WHERE id = ?", (aid,)).fetchone()[0] == "2026-10-20"
    items = con.execute("SELECT * FROM an.items WHERE content = ? ORDER BY n", (hid,)).fetchall()
    assert len(items) == len(hq.questions) and items[0]["qid"] == hq.questions[0].qid
    assert all("target" not in p and "why" not in p for it in items for p in json.loads(it["points"]))
    # 끝 · 제출 이벤트에 첫 시도 결과
    fin = con.execute("SELECT data FROM an.events WHERE content = ? AND type = 'finish'", (aid,)).fetchone()
    assert json.loads(fin[0]) == {"score": 1, "total": len(qs.questions), "first": {"0": qs.questions[0].answer}}
    sub = json.loads(con.execute("SELECT data FROM an.events WHERE content = ? AND type = 'submit'",
                                 (hid,)).fetchone()[0])
    assert sub["score"] == 1 and sub["first"] == {"0": hq.questions[0].answer}
    raw = (server["data"] / wdb.ANALYTICS_NAME).read_bytes()
    for secret in ("민지", "현우", "보충", qs.set_id, hq.questions[0].solution.answer_text):
        assert secret.encode() not in raw, secret                        # 별칭 · 제목 · 세트 이름 · 문항 글 없음
    t, token = teacher_client(server)                                     # 마감을 바꾸면 분석 DB도
    t.post(f"/t/a/{aid}", data={"csrf": token, "due": "2026-10-25"})
    assert con.execute("SELECT due FROM an.contents WHERE id = ?", (aid,)).fetchone()[0] == "2026-10-25"


def test_analytics_records_how_a_lesson_was_built(server, original):
    """수업 페이지에 든 만든 설정(버전 · 목소리 · 쉬는 시간 …)이 콘텐츠 줄에 기록된다 — 글은 없이."""
    from tutorkit.video.buildinfo import build_params
    from tutorkit.video.voices import VoiceSettings

    p = load_passage(STORY).passage
    s = anim_script(p)
    tl = build(s, Voice())
    meta = {"lesson": "첫 발표", "build": build_params(s, tl, Voice(), VoiceSettings())}
    qs = script_questions(s, "첫 발표").model_copy(update={"set_id": "2026-10-06_첫-발표_s1"})
    aid = assign(server, "lesson", qs, build_html(s, tl, interactive=True, meta=meta), title="민지 보충 — 첫 발표")
    plain_page = build_html(s, tl, interactive=True)                       # 설정이 없는 옛 페이지
    old = assign(server, "lesson", qs, plain_page, title="옛 수업 페이지")
    hq, _ = homework_set(original)
    hid = assign(server, "homework", hq, students=("현우",))
    con = both(server)
    params = {r["id"]: json.loads(r["params"]) for r in con.execute("SELECT id, params FROM an.contents")}
    assert params[aid] == meta["build"] and params[aid]["script"] == "anim" and params[aid]["v"]
    assert params[old] == {} and params[hid] == {}
    t, _ = teacher_client(server)
    snap = {c["id"]: c["params"] for c in t.get("/t/export/contents.json").get_json()["contents"]}
    assert snap[aid] == meta["build"] and snap[hid] == {}
    raw = (server["data"] / wdb.ANALYTICS_NAME).read_bytes()
    for text in (p.title, p.sents[0][1], "민지", "첫 발표", p.summary.gist if p.summary else p.sents[1][1]):
        assert text.encode() not in raw, text                           # 글 · 제목 · 별칭은 분석 DB에 없다


def test_old_analytics_db_gets_the_params_column(tmp_path):
    """학습 분석 DB 1판(contents에 params가 없음) → 켜면 칸을 더하고 기존 줄은 그대로, 두 번 켜도 안전."""
    data = tmp_path / "old"
    data.mkdir()
    old_schema = wdb.ANALYTICS_SCHEMA.replace(",\n  params TEXT NOT NULL DEFAULT '{}'", "")
    assert "params" not in old_schema.split("CREATE TABLE IF NOT EXISTS assigned")[0]
    con = wdb.connect(data / wdb.ANALYTICS_NAME)
    con.executescript(old_schema)
    con.execute("INSERT INTO meta VALUES ('schema', '1')")
    con.execute("INSERT INTO contents (id, kind, items, created_at) "
                "VALUES ('c1', 'lesson', 3, '2026-10-01T00:00:00.000Z')")
    con.close()
    prepare(data)
    prepare(data)
    con = wdb.connect(data / wdb.ANALYTICS_NAME)
    assert wdb.get_meta(con, "schema") == wdb.ANALYTICS_VERSION == "2"
    assert "params" in {r[1] for r in con.execute("PRAGMA table_info(contents)")}
    row = con.execute("SELECT * FROM contents WHERE id = 'c1'").fetchone()
    assert row["items"] == 3 and row["params"] == "{}"


def test_old_store_moves_events_to_analytics(tmp_path):
    """2.0.0.dev4 저장소(운영 DB 안의 events) → 켜면 학습 분석 DB로 옮기고 운영 DB에서는 없앤다."""
    data = tmp_path / "old"
    data.mkdir()
    (data / "secret.key").write_text("x" * 64, encoding="utf-8")
    con = wdb.connect(data / wdb.DB_NAME)
    con.executescript(wdb.SCHEMA + """
        CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, student_id TEXT NOT NULL,
          assignment_id TEXT NOT NULL, attempt_id TEXT, type TEXT NOT NULL, q INTEGER, t REAL,
          data TEXT NOT NULL DEFAULT '{}');""")
    con.execute("INSERT INTO meta VALUES ('schema', '1')")
    con.execute("INSERT INTO meta VALUES ('code_pepper', 'p')")
    con.execute("INSERT INTO students (id, alias, code_hash, created_at) "
                "VALUES ('s_a', '가', 'h', '2026-10-04T00:00:00.000Z')")
    for i in range(3):
        con.execute("INSERT INTO events (at, student_id, assignment_id, type, data) "
                    "VALUES (?, 's_a', 'x', 'open', '{}')",
                    (f"2026-10-04T00:00:0{i}.000Z",))
    con.close()
    prepare(data)
    con = wdb.connect(data / wdb.DB_NAME, data / wdb.ANALYTICS_NAME)
    assert not wdb.has_table(con, "events") and wdb.get_meta(con, "schema") == wdb.SCHEMA_VERSION
    assert [r[0] for r in con.execute("SELECT learner FROM an.events ORDER BY id")] == ["s_a"] * 3
    assert con.execute("SELECT id FROM an.learners").fetchone()[0] == "s_a"
    prepare(data)                                                         # 두 번 켜도 그대로
    assert con.execute("SELECT COUNT(*) FROM an.events").fetchone()[0] == 3


# ---------------------------------------------------------------------------
# 알림 — 암호화 · 서명 · 구독 · 보내기 · 마감 전날
# ---------------------------------------------------------------------------
def _browser_keys():
    """브라우저 쪽 구독 키 (가짜 기기)."""
    import os

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    from tutorkit.web import webpush

    priv = ec.generate_private_key(ec.SECP256R1())
    pub = priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth = os.urandom(16)
    return priv, auth, {"p256dh": webpush.b64u(pub), "auth": webpush.b64u(auth)}


def test_webpush_encryption_and_vapid_signature(tmp_path):
    http_ece = pytest.importorskip("http_ece")                           # 독립 구현으로 풀어 본다 (RFC 8188)
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

    from tutorkit.web import webpush

    priv, auth, keys = _browser_keys()
    msg = json.dumps({"title": "새 과제가 왔어요", "body": "첫 발표 · 마감 10/20"}, ensure_ascii=False).encode()
    body = webpush.encrypt(msg, keys["p256dh"], keys["auth"])
    assert http_ece.decrypt(body, private_key=priv, auth_secret=auth, version="aes128gcm") == msg
    with pytest.raises(ValueError):
        webpush.encrypt(b"x" * 4000, keys["p256dh"], keys["auth"])
    key = webpush.load_key(tmp_path / "vapid.pem")
    assert (tmp_path / "vapid.pem").stat().st_mode & 0o077 == 0
    auth_h = webpush.vapid_headers("https://web.push.apple.com/abc", key, "https://t.example")["Authorization"]
    jwt, k = auth_h[len("vapid t="):].split(", k=")
    head, claims, sig = jwt.split(".")
    raw = webpush.unb64u(sig)
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.unb64u(k))
    pub.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
               f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    c = json.loads(webpush.unb64u(claims))
    assert c["aud"] == "https://web.push.apple.com" and c["sub"] == "https://t.example" and k == webpush.public_key(key)
    assert webpush.endpoint_ok("https://fcm.googleapis.com/fcm/send/x")
    assert webpush.endpoint_ok("https://web.push.apple.com/QG1")
    for bad in ("http://fcm.googleapis.com/x", "https://169.254.169.254/x", "https://evil.example/push",
                "https://googleapis.com.evil.example/x", 42):
        assert not webpush.endpoint_ok(bad)


class FakePush:
    """가짜 푸시 서비스 — 받은 요청을 모아 두고, gone에 있는 주소는 410."""

    def __init__(self):
        self.got, self.gone = [], set()

    def __call__(self, environ, start_response):
        body = environ["wsgi.input"].read(int(environ.get("CONTENT_LENGTH") or 0))
        self.got.append({"path": environ["PATH_INFO"], "body": body,
                         "headers": {k[5:]: v for k, v in environ.items() if k.startswith("HTTP_")}
                         | {"CONTENT_ENCODING": environ.get("HTTP_CONTENT_ENCODING", "")}})
        start_response("410 Gone" if environ["PATH_INFO"] in self.gone else "201 Created", [("Content-Length", "0")])
        return [b""]


@pytest.fixture()
def pushsrv():
    from werkzeug.serving import make_server

    fake = FakePush()
    httpd = make_server("127.0.0.1", 0, fake)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    fake.base = f"http://127.0.0.1:{httpd.server_port}"
    yield fake
    httpd.shutdown()


def _subscribe(srv, client, fake, name):
    priv, auth, keys = _browser_keys()
    r = client.post("/api/push", json={"endpoint": f"{fake.base}/push/{name}", "keys": keys}, headers=XH)
    assert r.status_code == 200, r.json
    return priv, auth


def test_push_subscribe_send_and_cleanup(server, pushsrv):
    http_ece = pytest.importorskip("http_ece")
    app = server["app"]
    assert app.config["PUSH_READY"] and app.config["VAPID_PUBLIC"]
    c = student_client(server, "민지")
    assert app.config["VAPID_PUBLIC"] in c.get("/").get_data(as_text=True)      # 알림 켜기 카드
    keys = _browser_keys()[2]
    assert c.post("/api/push", json={"endpoint": "https://fcm.googleapis.com/fcm/send/a", "keys": keys}).status_code \
        == 403                                                            # 우리 페이지에서 온 요청만
    assert c.post("/api/push", json={"endpoint": "https://169.254.169.254/x", "keys": keys},
                  headers=XH).status_code == 400                         # 아무 주소나 받지 않는다
    assert c.post("/api/push", json={"endpoint": "https://fcm.googleapis.com/fcm/send/a",
                                     "keys": {"p256dh": "AAAA", "auth": "BBBB"}}, headers=XH).status_code == 400
    assert server["app"].test_client().post("/api/push", json={}, headers=XH).status_code == 401
    app.config["PUSH_ALLOW_ANY"] = True                                   # 가짜 푸시 서비스로
    priv, auth = _subscribe(server, c, pushsrv, "minji")
    _subscribe(server, student_client(server, "현우"), pushsrv, "hyunwoo")
    qs, page = lesson_payload()
    r = server["api"].post("/api/t/assignments", headers=server["H"], json={
        "kind": "lesson", "title": "첫 발표", "qset": json.loads(qs.model_dump_json(by_alias=True)), "page": page,
        "students": ["민지"], "due": "2026-10-20"})
    aid = r.json["id"]
    assert r.json["notified"] == ["민지"] and r.json["push"]
    assert [g["path"] for g in pushsrv.got] == ["/push/minji"]           # 받은 학생에게만
    got = pushsrv.got[0]
    assert got["headers"]["CONTENT_ENCODING"] == "aes128gcm" and got["headers"]["TTL"] == str(3 * 86400)
    assert got["headers"]["AUTHORIZATION"].startswith("vapid t=")
    payload = json.loads(http_ece.decrypt(got["body"], private_key=priv, auth_secret=auth, version="aes128gcm"))
    assert payload == {"title": "새 과제가 왔어요", "body": "첫 발표 · 마감 10/20", "url": f"/a/{aid}",
                       "tag": f"a-{aid}"}
    con = both(server)
    assert tuple(con.execute("SELECT kind, devices FROM notices WHERE assignment_id = ?", (aid,)).fetchone()) \
        == ("new", 1)
    assert con.execute("SELECT COUNT(*) FROM an.events WHERE content = ? AND type = 'notice'",
                       (aid,)).fetchone()[0] == 1
    # 대시보드: 학생 더하기 → 새로 받은 학생에게 / [안 한 학생에게 알림] → 30분에 한 번
    t, token = teacher_client(server)
    sid_h = [s["id"] for s in server["api"].get("/api/t/students", headers=server["H"]).json["students"]
             if s["alias"] == "현우"][0]
    t.post(f"/t/a/{aid}", data={"csrf": token, "add": [sid_h]})
    assert pushsrv.got[-1]["path"] == "/push/hyunwoo"
    assert "알림을 켠 학생 2/2명" in t.get(f"/t/a/{aid}").get_data(as_text=True)
    pushsrv.gone.add("/push/hyunwoo")                                    # 현우 기기의 구독이 사라짐
    r = t.post(f"/t/a/{aid}/remind", data={"csrf": token})
    assert "sent=2" in r.headers["Location"]
    assert con.execute("SELECT COUNT(*) FROM push_subs WHERE student_id = ?", (sid_h,)).fetchone()[0] == 0
    r = t.post(f"/t/a/{aid}/remind", data={"csrf": token})
    assert "push_error" in r.headers["Location"]                         # 곧바로 또는 안 됨
    # 다른 학생으로(로그아웃) · 코드 재발급 → 그 기기 알림 끊김
    c.post("/logout")
    assert con.execute("SELECT COUNT(*) FROM push_subs").fetchone()[0] == 0
    c2 = student_client(server, "민지")
    _subscribe(server, c2, pushsrv, "minji2")
    sid_m = [s["id"] for s in server["api"].get("/api/t/students", headers=server["H"]).json["students"]
             if s["alias"] == "민지"][0]
    t.get(f"/t/s/{sid_m}")
    assert "켬 · 기기 1대" in t.get(f"/t/s/{sid_m}?tab=admin").get_data(as_text=True)
    t.post(f"/t/s/{sid_m}/code", data={"csrf": token})
    assert con.execute("SELECT COUNT(*) FROM push_subs").fetchone()[0] == 0


def test_due_eve_reminder_once(server, pushsrv, monkeypatch):
    import datetime as dt

    from tutorkit.web import notify

    app = server["app"]
    app.config["PUSH_ALLOW_ANY"] = True
    _subscribe(server, student_client(server, "민지"), pushsrv, "m")
    h = student_client(server, "현우")
    _subscribe(server, h, pushsrv, "h")
    day = dt.datetime.now(wdb.KST).date() + dt.timedelta(days=2)          # 과제를 만든 지 하루 넘게 지난 날 저녁
    evening = dt.datetime.combine(day, dt.time(20, 0), wdb.KST)
    qs, page = lesson_payload()
    aid = assign(server, "lesson", qs, page, due=(day + dt.timedelta(days=1)).isoformat())
    h.get(f"/a/{aid}")
    h.post(f"/api/a/{aid}/events", json={"events": [{"type": "finish"}]}, headers=XH)   # 현우는 끝냄
    pushsrv.got.clear()
    cfg = {k: app.config[k] for k in ("DB", "ANALYTICS", "VAPID_KEY", "PUSH_SUBJECT")}
    assert notify.run_due(cfg, evening - dt.timedelta(hours=2)) == 0      # 아직 저녁 7시 전
    assert notify.run_due(cfg, evening) == 1 and [g["path"] for g in pushsrv.got] == ["/push/m"]
    assert notify.run_due(cfg, evening + dt.timedelta(hours=1)) == 0      # 한 번만
    # 방금 만든 과제는 새 과제 알림으로 충분 — 시각 조건(저녁 7시)은 위에서 확인했으니 여기서는 끄고
    # '만든 지 12시간' 조건만 본다 (지금 시각에 기대면 아침에 돌린 테스트만 실패한다)
    monkeypatch.setattr(notify, "DUE_HOUR", 0)
    soon = dt.datetime.now(wdb.KST) + dt.timedelta(hours=1)
    fresh = assign(server, "lesson", qs, page, due=(soon.date() + dt.timedelta(days=1)).isoformat())
    assert notify.run_due(cfg, soon) == 0
    assert both(server).execute("SELECT COUNT(*) FROM notices WHERE assignment_id = ? AND kind = 'due'",
                                (fresh,)).fetchone()[0] == 0


# ---------------------------------------------------------------------------
# 웹 앱 (홈 화면에 추가)
# ---------------------------------------------------------------------------
def test_pwa_manifest_worker_and_icons(server):
    c = server["app"].test_client()
    r = c.get("/manifest.webmanifest")
    m = json.loads(r.data)
    assert r.headers["Content-Type"].startswith("application/manifest+json")
    assert m["display"] == "standalone" and m["start_url"] == "/" and m["name"] == "tutorkit"
    assert any(i.get("purpose") == "maskable" for i in m["icons"])
    for icon in [i["src"] for i in m["icons"]] + ["/static/apple-touch-icon.png", "/static/badge-72.png",
                                                  "/static/icon-32.png"]:
        got = c.get(icon)
        assert got.status_code == 200 and got.data[:8] == b"\x89PNG\r\n\x1a\n", icon
    sw = c.get("/sw.js")
    assert sw.status_code == 200 and "javascript" in sw.headers["Content-Type"]
    assert sw.headers["Cache-Control"] == "no-cache"
    assert "showNotification" in sw.get_data(as_text=True)
    assert "인터넷에 연결되어 있지 않아요" in c.get("/offline").get_data(as_text=True)
    page = c.get("/").get_data(as_text=True)
    assert 'rel="manifest"' in page and "apple-touch-icon" in page and "/static/app.js" in page
    assert "worker-src 'self'" in c.get("/").headers["Content-Security-Policy"]


def test_teacher_app_manifest_and_pages(server):
    """선생님 앱: 학생 앱과 따로 설치(id · scope /t/), 먹색 아이콘, 바로 가기,
    선생님 화면 · 로그인 화면이 이 manifest를 씀."""
    anon = server["app"].test_client()
    r = anon.get("/t/manifest.webmanifest")                     # 로그인 없이 (브라우저가 쿠키 없이 가져감)
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("application/manifest+json")
    m = json.loads(r.data)
    assert (m["id"], m["scope"], m["start_url"], m["display"]) == ("/t/", "/t/", "/t/", "standalone")
    assert m["name"] == m["short_name"] == "tutorkit 선생님"
    assert [i["src"] for i in m["icons"]] == ["/static/teacher-icon-192.png", "/static/teacher-icon-512.png",
                                              "/static/teacher-icon-maskable-512.png"]
    for icon in [i["src"] for i in m["icons"]] + ["/static/teacher-apple-touch-icon.png"]:
        got = anon.get(icon)
        assert got.status_code == 200 and got.data[:8] == b"\x89PNG\r\n\x1a\n", icon
    urls = [x["url"] for x in m["shortcuts"]]
    assert urls == ["/t/import", "/t/passages", "/t/students"]
    login = anon.get("/t/login").get_data(as_text=True)
    assert 'rel="manifest" href="/t/manifest.webmanifest"' in login
    assert 'name="apple-mobile-web-app-title" content="tutorkit 선생님"' in login
    assert "teacher-apple-touch-icon" in login
    assert 'autocomplete="current-password"' in login and 'autocomplete="off"' not in login   # 비밀번호 관리자
    t, _ = teacher_client(server)
    for u in urls:
        assert t.get(u).status_code == 200, u
    dash = t.get("/t/more").get_data(as_text=True)               # 앱 설치 안내는 '더 보기'에
    assert 'href="/t/manifest.webmanifest"' in dash and 'id="app-card"' in dash and "선생님 앱으로 쓰기" in dash
    assert "쓸 때마다 로그인이 180일씩" in dash and 'class="app-push"' not in dash
    home = anon.get("/").get_data(as_text=True)                  # 학생 화면은 그대로 학생 앱
    assert 'rel="manifest" href="/manifest.webmanifest"' in home and "teacher-" not in home
    assert 'href=""' in anon.get("/offline").get_data(as_text=True)             # 다시 열기 = 보던 주소
    assert "tutorkit-v2" in anon.get("/sw.js").get_data(as_text=True)


def test_teacher_login_slides_with_use(server, monkeypatch):
    """선생님 로그인: 쓸 때마다 다시 180일 — 180일 넘게 안 쓰면 끝, 계속 써도 로그인한 날부터 1년이면 키를 다시."""
    from types import SimpleNamespace

    from tutorkit.web import teacher as T

    now = [1_800_000_000.0]
    monkeypatch.setattr(T, "time", SimpleNamespace(time=lambda: now[0]))
    t, _ = teacher_client(server)
    with t.session_transaction() as sess:
        assert sess["teacher_until"] - sess["teacher_since"] == 180 * T.DAY
    for _ in range(6):                                   # 두 달마다 한 번씩 쓰면 계속 로그인 (1년 안)
        now[0] += 59 * T.DAY
        assert t.get("/t/").status_code == 200
    now[0] += 12 * T.DAY                                 # 로그인한 날부터 366일 — 계속 썼어도 키를 다시
    r = t.get("/t/")
    assert r.status_code == 302 and "/t/login" in r.headers["Location"]
    t2, _ = teacher_client(server)                        # 새로 로그인 → 181일 동안 안 쓰면 끝
    now[0] += 181 * T.DAY
    assert t2.get("/t/").status_code == 302
    t3, _ = teacher_client(server)                        # 이 판 전에 들어온 기기(teacher_since 없음)는 지금부터
    with t3.session_transaction() as sess:
        del sess["teacher_since"]
    assert t3.get("/t/").status_code == 200
    with t3.session_transaction() as sess:
        assert sess["teacher_since"] == now[0]


KAKAO_ANDROID = ("Mozilla/5.0 (Linux; Android 14; SM-S921N Build/UP1A.231005.007; wv) AppleWebKit/537.36 "
                 "(KHTML, like Gecko) Version/4.0 Chrome/126.0.6478.71 Mobile Safari/537.36;KAKAOTALK 2510850")
KAKAO_IOS = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
             "Mobile/15E148 KAKAOTALK 25.8.5")


def test_kakao_inapp_teacher_blocked_student_banner(server):
    """카카오톡 안의 브라우저: 선생님 화면은 열지 않고(로그인 칸 없음), 학생 화면은 맨 위에 [인터넷 앱으로 열기]."""
    from urllib.parse import quote

    from tutorkit.web.inapp import in_kakao

    assert in_kakao(KAKAO_ANDROID) and in_kakao(KAKAO_IOS)
    assert not in_kakao("Mozilla/5.0 (Windows NT 10.0; Win64; x64) KAKAOTALK 4.2")      # PC 카톡은 그대로
    assert not in_kakao("Mozilla/5.0 (Linux; Android 14; Pixel 8) Chrome/126.0 Mobile Safari/537.36")
    t, _ = teacher_client(server)                                   # 로그인한 기기라도 카톡 안이면 막음
    for path in ("/t/", "/t/login", "/t/passages", "/t/import"):
        r = t.get(path, headers={"User-Agent": KAKAO_ANDROID})
        body = r.get_data(as_text=True)
        assert r.status_code == 200 and "카카오톡 안에서 열지 않아요" in body, path
        assert 'id="key"' not in body and "다른 브라우저로 열기" in body
        assert "kakaotalk://web/openExternal?url=" + quote("http://localhost" + path, safe="") in body
        assert r.headers["Cache-Control"] == "no-store"
    ios = t.get("/t/", headers={"User-Agent": KAKAO_IOS}).get_data(as_text=True)
    assert "<b>Safari</b>" in ios and "다른 브라우저로 열기" not in ios
    assert t.get("/t/").status_code == 200                           # 카톡 밖에서는 그대로
    anon = server["app"].test_client()
    assert anon.get("/t/manifest.webmanifest", headers={"User-Agent": KAKAO_IOS}).status_code == 200
    page = anon.get("/", headers={"User-Agent": KAKAO_ANDROID}).get_data(as_text=True)     # 학생: 코드 입력 + 안내
    assert "카카오톡 안에서 열렸어요" in page and 'id="code"' in page
    assert "kakaotalk://web/openExternal?url=" + quote("http://localhost/", safe="") in page
    s = server["app"].test_client()
    s.post("/login", data={"code": server["codes"]["민지"]}, headers={"User-Agent": KAKAO_IOS})
    home = s.get("/", headers={"User-Agent": KAKAO_IOS}).get_data(as_text=True)
    assert "카카오톡 안에서 열렸어요" in home and 'id="app-card"' not in home        # 카톡 안: 앱 카드 대신 안내
    plain = s.get("/").get_data(as_text=True)
    assert "카카오톡 안에서" not in plain and 'id="app-card"' in plain


@pytest.mark.slow
def test_teacher_app_card_in_browser(server):
    """실제 브라우저: 아이폰 · 안드로이드 크기로 과제 현황의 '선생님 앱으로 쓰기' 안내 — 알림 칸이 없어도 오류 없이."""
    from werkzeug.serving import make_server

    from .test_video import _chromium_ok

    if not _chromium_ok():
        pytest.skip("Chromium 없음")
    from playwright.sync_api import sync_playwright

    httpd = make_server("127.0.0.1", 0, server["app"])
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    uas = {"ios": ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
                   "Version/18.0 Mobile/15E148 Safari/604.1", ".ins-ios"),
           "android": ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/126.0 Mobile Safari/537.36", ".ins-other")}
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            for name, (ua, sel) in uas.items():
                ctx = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                    user_agent=ua)
                p = ctx.new_page()
                errors: list[str] = []
                p.on("pageerror", lambda e, errs=errors: errs.append(str(e)))
                p.goto(base + "/t/login")
                p.fill("#key", server["key"])
                with p.expect_navigation():
                    p.tap("button[type=submit]")
                p.goto(base + "/t/more")
                p.wait_for_selector("#app-card:not([hidden])")
                assert p.is_visible(sel), name
                assert p.evaluate("document.querySelector('link[rel=manifest]').getAttribute('href')") == \
                    "/t/manifest.webmanifest"
                assert p.evaluate("document.documentElement.scrollWidth") <= 390
                assert errors == [], (name, errors)
                ctx.close()
            b.close()
    finally:
        httpd.shutdown()


@pytest.mark.slow
def test_pwa_in_browser(server):
    """실제 브라우저(안드로이드 휴대폰 크기): 서비스 워커 등록 · '앱처럼 쓰기' 카드 · 인터넷이 끊기면 안내 화면."""
    from werkzeug.serving import make_server

    from .test_video import _chromium_ok

    if not _chromium_ok():
        pytest.skip("Chromium 없음")
    from playwright.sync_api import sync_playwright

    httpd = make_server("127.0.0.1", 0, server["app"])
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    ua = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/126.0 Mobile Safari/537.36")
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            ctx = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, user_agent=ua)
            p = ctx.new_page()
            errors: list[str] = []
            p.on("pageerror", lambda e, errs=errors: errs.append(str(e)))
            p.goto(base + "/")
            p.fill("#code", server["codes"]["민지"])
            with p.expect_navigation():
                p.tap("button[type=submit]")
            p.evaluate("navigator.serviceWorker.ready.then(() => true)")
            p.wait_for_selector("#app-card:not([hidden])")
            assert p.is_visible(".ins-other")                              # 안드로이드: 메뉴에서 홈 화면에 추가
            p.wait_for_selector(".app-push:not([hidden])")
            assert "막혀 있어요" in p.inner_text(".push-msg") and not p.is_visible(".push-on")   # 알림 거부 상태
            # 처음 쓰는 휴대폰처럼 (아직 묻지 않음) — 헤드리스 크로미움은 알림이 늘 '거부'라 흉내 낸다
            p.add_init_script("Object.defineProperty(Notification, 'permission', {get: () => 'default'})")
            p.reload()                                                     # + 서비스 워커가 화면을 맡은 뒤
            p.wait_for_selector(".push-on:not([hidden])")
            assert "새 과제와 마감 전날" in p.inner_text(".push-msg")
            wait_js(p, "navigator.serviceWorker.controller !== null")
            assert errors == []
            httpd.shutdown()                       # 서버에 닿지 않으면 (오프라인 흉내는 서비스 워커에 안 먹힘)
            p.goto(base + "/a/zzzz")
            assert "인터넷에 연결되어 있지 않아요" in p.content()
            b.close()
    finally:
        httpd.shutdown()


@pytest.mark.slow
def test_cli_assign_passage_file_builds_lesson(server, tmp_path, monkeypatch):
    """지문.json을 주면 수업 페이지(대사 비트 포함)를 만들어 문항 은행에 넣고 바로 올린다."""
    from werkzeug.serving import make_server

    from tutorkit.cli import app as cli

    httpd = make_server("127.0.0.1", 0, server["app"])
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv("TUTORKIT_SERVER", f"http://127.0.0.1:{httpd.server_port}")
    monkeypatch.setenv("TUTORKIT_TEACHER_KEY", server["key"])
    out, data = tmp_path / "out", tmp_path / "data"
    try:
        r = CliRunner().invoke(cli, ["web", "assign", str(STORY), "--students", "민지", "--voice", "silent",
                                     "-o", str(out), "--data", str(data), "--date", "2026-10-06"])
        assert r.exit_code == 0, r.output
        assert (out / "02_first_speech_수업.html").exists() and "수업 페이지 올림" in r.output
        aid = re.search(r"/a/([a-z0-9]{8})", r.output).group(1)
        sets = list((data / "sets").glob("2026-10-06_02_first_speech*.json"))
        assert len(sets) == 1
        page = student_client(server, "민지").get(f"/a/{aid}").get_data(as_text=True)
        assert "What if I forget everything?" in page
    finally:
        httpd.shutdown()


def test_delete_assignment(server):
    qs, page = lesson_payload()
    aid = assign(server, "lesson", qs, page)
    c = student_client(server, "민지")
    c.get(f"/a/{aid}")
    c.post(f"/api/a/{aid}/events", json={"events": [{"type": "answer", "q": 0, "choice": qs.questions[0].answer}]},
           headers=XH)
    t, token = teacher_client(server)
    assert t.post(f"/t/a/{aid}/delete", data={"confirm_title": qs.name}).status_code == 400          # CSRF 없음
    assert t.post(f"/t/a/{aid}/delete", data={"csrf": token, "confirm_title": "다른 제목"}).status_code == 400
    r = t.post(f"/t/a/{aid}/delete", data={"csrf": token, "confirm_title": qs.name})
    assert r.status_code == 302
    con = wdb.connect(server["data"] / wdb.DB_NAME)
    assert not con.execute("SELECT 1 FROM assignments WHERE id = ?", (aid,)).fetchone()
    assert not con.execute("SELECT 1 FROM attempts WHERE assignment_id = ?", (aid,)).fetchone()
    assert not con.execute("SELECT 1 FROM targets WHERE assignment_id = ?", (aid,)).fetchone()
    assert t.get(f"/t/a/{aid}").status_code == 404
    assert c.get(f"/a/{aid}").status_code == 404
    assert t.get("/t/more").status_code == 200


def test_grid_cards_have_no_sibling_margin():
    """여러 칸 격자 안 카드는 '.card + .card' 위 여백을 지워야 첫 칸만 커지지 않는다 (2.0.0.dev33)."""
    from pathlib import Path
    css = (Path(__file__).parent.parent / "src/tutorkit/templates/web/static/web.css").read_text(encoding="utf-8")
    assert ".student-grid > .card, .action-grid > .card { margin: 0; }" in css
    assert ".make-grid > .card { margin: 0; }" in css
