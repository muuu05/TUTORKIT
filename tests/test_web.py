"""웹 서비스 — 학생 코드 · 수업 페이지 기록 · 숙제 채점 · 선생님 화면 · API · 명령줄 sync (Flask 시험 클라이언트)."""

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

from tutorkit.web import create_app, init_data, set_teacher_key  # noqa: E402
from tutorkit.web import db as wdb  # noqa: E402
from tutorkit.web.security import check_key, code_hash, norm_code  # noqa: E402
from tutorkit.web.service import objective_only  # noqa: E402

STORY = EXAMPLES / "original" / "02_first_speech.json"
XH = {"X-Requested-With": "tutorkit"}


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
    dash = t.get("/t/").get_data(as_text=True)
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
    assert "끝냄" in t.get(f"/t/s/{sid}").get_data(as_text=True)
    t.post(f"/t/a/{aid}/reset/{sid}", data={"csrf": token})
    assert "완료 0/2" in t.get("/t/").get_data(as_text=True)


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
    con = wdb.connect(server["data"] / wdb.DB_NAME)
    for table in ("students", "attempts", "events", "targets"):
        assert con.execute(f"SELECT COUNT(*) FROM {table} WHERE {'id' if table == 'students' else 'student_id'} = ?",
                           (sid,)).fetchone()[0] == 0


def test_export_is_pseudonymous(server):
    qs, page = lesson_payload()
    aid = assign(server, "lesson", qs, page)
    student_client(server, "민지").get(f"/a/{aid}")
    t, _ = teacher_client(server)
    body = t.get("/t/export/events.jsonl").get_data(as_text=True)
    rows = [json.loads(x) for x in body.splitlines()]
    assert rows and all(r["student"].startswith("s_") for r in rows) and "민지" not in body
    assert t.get("/t/export/items.csv").status_code == 200 and t.get("/t/backup.db").status_code == 200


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
        r = run(cli, ["web", "sync", "--data", str(data)])
        assert r.exit_code == 0, r.output
        lines = (data / "records" / "민지.jsonl").read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1 and json.loads(lines[0])["responses"] == [q["answer"] + 1 for q in stored["questions"]]
        assert (data / "web" / "events.jsonl").exists() and "민지" not in (data / "web" / "events.jsonl").read_text(
            encoding="utf-8")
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
            p.wait_for_function("window.tkPlayer !== undefined")
            p.tap(".start-btn")
            picks = []
            while True:
                p.evaluate("window.tkPlayer.advance(900)")
                st = p.evaluate("window.tkPlayer.state()")
                if st["finished"]:
                    break
                p.locator(".panel-ask button").first.tap()
                picks.append(0)
            p.wait_for_function("document.querySelector('.rs-msg').textContent.includes('전달됐어요')", timeout=10000)
            assert errors == []
            b.close()
    finally:
        httpd.shutdown()
    con = wdb.connect(server["data"] / wdb.DB_NAME)
    att = con.execute("SELECT * FROM attempts WHERE assignment_id = ?", (aid,)).fetchone()
    assert att["finished_at"] and json.loads(att["first"]) == {str(i): 0 for i in range(len(picks))}
    kinds = {r[0] for r in con.execute("SELECT type FROM events WHERE assignment_id = ?", (aid,))}
    assert {"open", "start", "hold", "answer", "scene", "finish"} <= kinds
