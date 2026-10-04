"""선생님 쪽 — 대시보드(누가 했는지) · 과제 · 학생 · 내보내기, 그리고 명령줄용 API.

로그인은 선생님 키 하나 (서버에는 해시만). 화면의 모든 POST는 CSRF 토큰을 확인한다.
API는 'Authorization: Bearer 선생님키' — 키는 PC의 환경 변수 TUTORKIT_TEACHER_KEY에만 둔다.
"""

from __future__ import annotations

import csv
import io
import json
import secrets
import shutil
import sqlite3
import tempfile
import time
from functools import wraps
from pathlib import Path

from flask import Blueprint, Response, abort, jsonify, redirect, render_template, request, send_file, session, url_for

from ..variants.model import QuestionSet
from . import db, get_db, limiter, public_url, service
from .security import check_key, client_ip
from .service import ServiceError

bp = Blueprint("teacher", __name__, url_prefix="/t")
api = Blueprint("teacher_api", __name__, url_prefix="/api/t")
TEACHER_DAYS = 30


def _key_ok(key: str) -> bool:
    return check_key(key, db.get_meta(get_db(), "teacher_key"))


def is_teacher() -> bool:
    return bool(session.get("teacher")) and session.get("teacher_until", 0) > time.time()


def teacher_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not is_teacher():
            return redirect(url_for("teacher.login", next=request.path))
        return f(*a, **kw)
    return wrapper


def csrf_token() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


def check_csrf() -> None:
    sent = request.form.get("csrf", "")
    if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
        abort(400, "CSRF 토큰이 맞지 않음 — 페이지를 새로 고친 뒤 다시")


@bp.app_context_processor
def _inject():
    return {"csrf_token": csrf_token, "is_teacher": is_teacher}


# ---------------------------------------------------------------------------
# 로그인
# ---------------------------------------------------------------------------
@bp.route("/login", methods=["GET", "POST"])
def login():
    nxt = request.values.get("next", "")
    if request.method == "GET":
        return render_template("web/t_login.html.j2", next=nxt, error=None)
    ip = client_ip(request)
    login_limiter, login_global = limiter("login"), limiter("login_all")
    if login_limiter.blocked(ip) or login_global.blocked("*"):
        return render_template("web/t_login.html.j2", next=nxt, error="여러 번 틀려서 10분 동안 막혔어요."), 429
    if not _key_ok(request.form.get("key", "")):
        login_limiter.fail(ip)
        login_global.fail("*")
        return render_template("web/t_login.html.j2", next=nxt, error="선생님 키가 맞지 않아요."), 401
    login_limiter.reset(ip)
    keep = {k: session[k] for k in ("sid", "sv") if k in session}
    session.clear()
    session.update(keep)
    session.permanent = True
    session["teacher"] = True
    session["teacher_until"] = time.time() + TEACHER_DAYS * 86400
    return redirect(nxt if nxt.startswith("/t") else url_for("teacher.dashboard"))


@bp.post("/logout")
@teacher_required
def logout():
    check_csrf()
    session.pop("teacher", None)
    session.pop("teacher_until", None)
    return redirect(url_for("teacher.login"))


# ---------------------------------------------------------------------------
# 대시보드 · 과제
# ---------------------------------------------------------------------------
@bp.get("/")
@teacher_required
def dashboard():
    con = get_db()
    cards = []
    for a in service.assignments(con, active_only=True):
        rows = service.status_rows(con, a["id"])
        cards.append({"a": a, "rows": rows, "sum": service.summary(rows)})
    closed = [a for a in service.assignments(con, active_only=False) if not a["active"]]
    return render_template("web/t_dash.html.j2", cards=cards, closed=closed, students=service.students(con),
                           today=db.today_kst())


@bp.get("/a/<aid>")
@teacher_required
def assignment(aid: str):
    con = get_db()
    a = service.assignment(con, aid) or abort(404)
    rows = service.status_rows(con, aid)
    assigned = {r.sid for r in rows if r.assigned}
    others = [s for s in service.students(con, active_only=True) if s["id"] not in assigned]
    return render_template("web/t_assignment.html.j2", a=a, rows=rows, sum=service.summary(rows),
                           items=service.item_stats(con, a), others=others,
                           link=public_url(url_for("student.open_assignment", aid=aid)), today=db.today_kst())


@bp.post("/a/<aid>")
@teacher_required
def assignment_edit(aid: str):
    check_csrf()
    con = get_db()
    service.assignment(con, aid) or abort(404)
    f = request.form
    try:
        title = " ".join(f.get("title", "").split())[:80]
        if title:                                            # 빈 제목은 그대로 둠
            service.update_assignment(con, aid, title=title)
        if "due" in f:
            service.update_assignment(con, aid, due=f["due"].strip())
        if "show_answers" in f:                              # 숨은 칸(0) + 체크 칸(1) → 둘 다 오면 켜짐
            service.update_assignment(con, aid, show_answers=1 if "1" in f.getlist("show_answers") else 0)
        if "active" in f:
            service.update_assignment(con, aid, active=1 if f["active"] == "1" else 0)
        known = {s["id"] for s in service.students(con)}
        add = [sid for sid in f.getlist("add") if sid in known]
        if add:
            service.add_targets(con, aid, add)
    except ServiceError as e:
        abort(400, str(e))
    return redirect(url_for("teacher.assignment", aid=aid))


@bp.post("/a/<aid>/reset/<sid>")
@teacher_required
def assignment_reset(aid: str, sid: str):
    check_csrf()
    service.reset_attempt(get_db(), aid, sid)
    return redirect(url_for("teacher.assignment", aid=aid))


@bp.get("/a/<aid>/preview")
@teacher_required
def assignment_preview(aid: str):
    from .student import homework_page, lesson_page

    a = service.assignment(get_db(), aid) or abort(404)
    if a["kind"] == "lesson":
        return lesson_page(a, None, None, preview=True)
    return homework_page(a, None, None, preview=True)


# ---------------------------------------------------------------------------
# 학생
# ---------------------------------------------------------------------------
@bp.get("/students")
@teacher_required
def students_page():
    return render_template("web/t_students.html.j2", students=service.students(get_db()), new=None, error=None)


@bp.post("/students")
@teacher_required
def students_add():
    check_csrf()
    con = get_db()
    try:
        s, code = service.add_student(con, request.form.get("alias", ""))
    except ServiceError as e:
        return render_template("web/t_students.html.j2", students=service.students(con), new=None, error=str(e)), 400
    return render_template("web/t_students.html.j2", students=service.students(con),
                           new={"alias": s["alias"], "code": code}, error=None)


@bp.get("/s/<sid>")
@teacher_required
def student_page(sid: str):
    con = get_db()
    s = service.student(con, sid) or abort(404)
    return render_template("web/t_student.html.j2", s=s, history=service.student_history(con, sid),
                           events=service.recent_events(con, sid), new_code=None)


@bp.post("/s/<sid>/code")
@teacher_required
def student_code(sid: str):
    check_csrf()
    con = get_db()
    s = service.student(con, sid) or abort(404)
    code = service.reissue_code(con, sid)
    return render_template("web/t_student.html.j2", s=s, history=service.student_history(con, sid),
                           events=service.recent_events(con, sid), new_code=code)


@bp.post("/s/<sid>/delete")
@teacher_required
def student_delete(sid: str):
    """학생과 그 학생의 모든 기록(시도 · 큰 통 이벤트)을 지운다 — 학생이 그만두거나 삭제를 원할 때."""
    check_csrf()
    con = get_db()
    s = service.student(con, sid) or abort(404)
    if request.form.get("confirm_alias", "").strip() != s["alias"]:
        abort(400, "확인용 별칭이 맞지 않음")
    service.delete_student(con, sid)
    return redirect(url_for("teacher.students_page"))


@bp.post("/s/<sid>/active")
@teacher_required
def student_active(sid: str):
    check_csrf()
    con = get_db()
    service.student(con, sid) or abort(404)
    service.set_active(con, sid, request.form.get("active") == "1")
    return redirect(url_for("teacher.student_page", sid=sid))


# ---------------------------------------------------------------------------
# 내보내기 — 큰 통(가명) · 문항 통계 · 백업
# ---------------------------------------------------------------------------
@bp.get("/export/events.jsonl")
@teacher_required
def export_events():
    con = get_db()
    body = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in service.export_events(con))
    return Response(body, mimetype="application/x-ndjson",
                    headers={"Content-Disposition": f"attachment; filename=tutorkit_events_{db.today_kst()}.jsonl"})


@bp.get("/export/items.csv")
@teacher_required
def export_items():
    con = get_db()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["assignment", "set_id", "no", "qid", "type", "source", "n", "right", "rate", "dist"])
    for a in service.assignments(con, active_only=False):
        full = service.assignment(con, a["id"])
        for it in service.item_stats(con, full):
            w.writerow([a["id"], a["set_id"], it["no"], it["qid"], it["type_label"], it["source"], it["n"],
                        it["right"], "" if it["rate"] is None else f"{it['rate']:.3f}", " ".join(map(str, it["dist"]))])
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=tutorkit_items_{db.today_kst()}.csv"})


@bp.get("/backup.db")
@teacher_required
def backup():
    """저장소 통째 백업 (SQLite 백업 기능으로 일관된 사본)."""
    tmp = Path(tempfile.mkdtemp(prefix="tk-backup-")) / f"tutorkit_{db.today_kst()}.db"
    src = get_db()
    dst = sqlite3.connect(str(tmp))
    src.backup(dst)
    dst.close()
    resp = send_file(tmp, as_attachment=True, download_name=tmp.name)
    resp.call_on_close(lambda: shutil.rmtree(tmp.parent, ignore_errors=True))
    return resp


# ---------------------------------------------------------------------------
# 명령줄용 API (Bearer 선생님 키)
# ---------------------------------------------------------------------------
@api.before_request
def _api_auth():
    ip = client_ip(request)
    api_limiter = limiter("api")
    if api_limiter.blocked(ip):
        return jsonify(error="잠시 후 다시"), 429
    auth = request.headers.get("Authorization", "")
    key = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if not _key_ok(key):
        api_limiter.fail(ip)
        return jsonify(error="선생님 키가 맞지 않음"), 401
    return None


@api.get("/ping")
def api_ping():
    con = get_db()
    return jsonify(ok=True, students=len(service.students(con)), assignments=len(service.assignments(con, False)))


@api.get("/students")
def api_students():
    return jsonify(students=[{"id": s["id"], "alias": s["alias"], "active": bool(s["active"])}
                             for s in service.students(get_db())])


@api.post("/students")
def api_students_add():
    payload = request.get_json(silent=True) or {}
    try:
        s, code = service.add_student(get_db(), payload.get("alias", ""))
    except ServiceError as e:
        return jsonify(error=str(e)), 400
    return jsonify(id=s["id"], alias=s["alias"], code=code)


@api.post("/assignments")
def api_assign():
    p = request.get_json(silent=True) or {}
    try:
        qset = QuestionSet.model_validate(p.get("qset") or {})
    except Exception as e:  # noqa: BLE001
        return jsonify(error=f"문항 세트를 읽지 못함: {str(e)[:200]}"), 400
    try:
        aid, missing = service.create_assignment(get_db(), p.get("kind", ""), p.get("title", ""), qset,
                                                 p.get("page"), p.get("students") or [], p.get("due"),
                                                 bool(p.get("show_answers", True)))
    except ServiceError as e:
        return jsonify(error=str(e)), 400
    return jsonify(id=aid, url=public_url(url_for("student.open_assignment", aid=aid)), missing=missing)


@api.get("/assignments")
def api_assignments():
    con = get_db()
    out = []
    for a in service.assignments(con, active_only=request.args.get("all") != "1"):
        rows = service.status_rows(con, a["id"])
        out.append({"id": a["id"], "kind": a["kind"], "title": a["title"], "set_id": a["set_id"], "due": a["due"],
                    "active": bool(a["active"]), "summary": service.summary(rows),
                    "url": public_url(url_for("student.open_assignment", aid=a["id"])),
                    "students": [{"alias": r.alias, "assigned": r.assigned, "status": r.status, "score": r.score,
                                  "total": r.total, "replays": r.replays, "finished_at": r.finished_at}
                                 for r in rows]})
    return jsonify(assignments=out)


@api.get("/sync")
def api_sync():
    con = get_db()
    after = request.args.get("after", "0")
    after_id = int(after) if after.isdigit() else 0
    events = list(service.export_events(con, after_id))
    return jsonify(records=service.finished_records(con), events=events,
                   students=[{"id": s["id"], "alias": s["alias"]} for s in service.students(con)],
                   last=events[-1]["id"] if events else after_id, server_time=db.now())
