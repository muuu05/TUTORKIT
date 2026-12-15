"""선생님 쪽 — 대시보드(누가 했는지) · 과제 · 학생 · 알림 · 학습 분석 DB, 그리고 명령줄용 API.

로그인은 선생님 키 하나 (서버에는 해시만). 화면의 모든 POST는 CSRF 토큰을 확인한다.
API는 'Authorization: Bearer 선생님키' — 키는 PC의 환경 변수 TUTORKIT_TEACHER_KEY에만 둔다.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import secrets
import shutil
import sqlite3
import tempfile
import time
from functools import wraps
from pathlib import Path

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from ..variants.model import QuestionSet
from . import analytics, db, get_db, inapp, limiter, notify, printing, public_url, schools, service, vocab
from .security import check_key, client_ip
from .service import ServiceError

bp = Blueprint("teacher", __name__, url_prefix="/t")
api = Blueprint("teacher_api", __name__, url_prefix="/api/t")
# 로그인 유지 (선생님 결정 2026-10-21: 쓸 때마다 연장) — 마지막으로 쓴 날부터 TEACHER_DAYS, 그래도 로그인한 날부터
# TEACHER_MAX_DAYS가 지나면 키를 다시. 폰을 잃어버리면 서버 콘솔에서 키를 새로 만들어 모든 기기를 로그아웃(kmark).
TEACHER_DAYS = 180                # 쿠키도 180일(PERMANENT_SESSION_LIFETIME, 쓸 때마다 다시)
TEACHER_MAX_DAYS = 365
DAY = 86400


@bp.before_request
def _not_in_kakao():
    """선생님 화면은 카카오톡 안의 브라우저에서 열지 않는다 — 로그인 칸도 (inapp.py)."""
    if inapp.in_kakao():
        return inapp.teacher_blocked()
    return None


def _key_ok(key: str) -> bool:
    return check_key(key, db.get_meta(get_db(), "teacher_key"))


def _key_mark() -> str:
    """지금 선생님 키(저장된 해시)의 표식 — 로그인할 때 세션에 넣어 두고, 키를 새로 만들면 표식이 바뀌어
    그 전에 들어온 기기(잃어버린 폰 등)는 모두 다시 로그인해야 한다. 해시의 해시라 키를 알아낼 수 없다."""
    stored = db.get_meta(get_db(), "teacher_key") or ""
    return hashlib.sha256(stored.encode("utf-8")).hexdigest()[:20] if stored else ""


def is_teacher() -> bool:
    now = time.time()
    if not session.get("teacher") or session.get("teacher_until", 0) <= now:
        return False
    since = float(session.get("teacher_since") or now)        # 이 판 전에 들어온 기기는 지금부터 센다
    if now - since > TEACHER_MAX_DAYS * DAY:
        return False
    mark = _key_mark()
    if not (mark and hmac.compare_digest(str(session.get("kmark", "")), mark)):
        return False
    _slide(now, since)
    return True


def _slide(now: float, since: float) -> None:
    """쓸 때마다 다시 TEACHER_DAYS (로그인한 날부터 TEACHER_MAX_DAYS까지만) — 세션은 하루에 한 번만 고친다."""
    until = min(now + TEACHER_DAYS * DAY, since + TEACHER_MAX_DAYS * DAY)
    if "teacher_since" not in session or until - float(session.get("teacher_until", 0)) > DAY:
        session["teacher_since"], session["teacher_until"] = since, until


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
    now = time.time()
    session["teacher_since"], session["teacher_until"] = now, now + TEACHER_DAYS * DAY
    session["kmark"] = _key_mark()                       # 키를 새로 만들면 이 로그인은 끝난다
    return redirect(nxt if nxt.startswith("/t") else url_for("teacher.dashboard"))


@bp.post("/logout")
@teacher_required
def logout():
    check_csrf()
    for k in ("teacher", "teacher_until", "teacher_since", "kmark"):
        session.pop(k, None)
    return redirect(url_for("teacher.login"))


# ---------------------------------------------------------------------------
# 대시보드 · 과제
# ---------------------------------------------------------------------------
@bp.get("/")
@teacher_required
def dashboard():
    """홈 — 학생 카드만 (2.0.0.dev24, 선생님: 정보가 너무 많아 눈이 불편). 학생을 누르면 그 학생을 관리한다."""
    con = get_db()
    return render_template("web/t_home.html.j2", cards=service.student_overview(con),
                           open_count=len(service.assignments(con, active_only=True)))


@bp.get("/assignments")
@teacher_required
def assignments_page():
    """전체 과제 — 예전 홈 (과제 카드 · 닫은 과제)."""
    con = get_db()
    cards = []
    for a in service.assignments(con, active_only=True):
        rows = service.status_rows(con, a["id"])
        cards.append({"a": a, "rows": rows, "sum": service.summary(rows)})
    closed = [a for a in service.assignments(con, active_only=False) if not a["active"]]
    return render_template("web/t_assignments.html.j2", cards=cards, closed=closed, students=service.students(con),
                           today=db.today_kst())


@bp.get("/more")
@teacher_required
def more_page():
    return render_template("web/t_more.html.j2", teacher_days=TEACHER_DAYS)


@bp.post("/a/<aid>/delete")
@teacher_required
def assignment_delete(aid: str):
    """만든 과제 지우기 — 학생 화면에서도 사라진다. 제목을 그대로 적어야 지운다 (되돌릴 수 없음)."""
    check_csrf()
    con = get_db()
    a = service.assignment(con, aid) or abort(404)
    if " ".join(request.form.get("confirm_title", "").split()) != " ".join(a["title"].split()):
        abort(400, "확인용 제목이 맞지 않음")
    service.delete_assignment(con, aid)
    nxt = request.form.get("next") or ""
    return redirect(nxt if nxt.startswith("/t/") else url_for("teacher.assignments_page"))


@bp.get("/a/<aid>")
@teacher_required
def assignment(aid: str):
    con = get_db()
    a = service.assignment(con, aid) or abort(404)
    rows = service.status_rows(con, aid)
    assigned = {r.sid for r in rows if r.assigned}
    others = [s for s in service.students(con, active_only=True) if s["id"] not in assigned]
    devices = notify.device_counts(con)
    pass_wrong = service.qset_of(a).pass_wrong                        # 단어 시험: 이만큼까지 틀리면 통과
    verdict = {r.sid: service.passed(r.score, r.total, pass_wrong) for r in rows if r.status == "done"}
    return render_template("web/t_assignment.html.j2", a=a, rows=rows, sum=service.summary(rows),
                           pass_wrong=pass_wrong, verdict=verdict,
                           passed_n=sum(1 for r in rows if r.assigned and verdict.get(r.sid) is True),
                           items=service.item_stats(con, a), others=others, devices=devices,
                           notices=notify.recent_notices(con, aid), push_ready=current_app.config["PUSH_READY"],
                           sent=request.args.get("sent"), push_error=request.args.get("push_error"),
                           made=" ".join(request.args.get("made", "").split())[:200],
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
            added = service.add_targets(con, aid, add)
            notify.dispatch(current_app, notify.plan_new(con, aid, added), aid)     # 새로 받은 학생에게 알림
    except ServiceError as e:
        abort(400, str(e))
    return redirect(url_for("teacher.assignment", aid=aid))


@bp.post("/a/<aid>/remind")
@teacher_required
def assignment_remind(aid: str):
    """[안 한 학생에게 알림] — 알림을 켠 학생 중 아직 끝내지 않은 학생에게 (같은 과제는 30분에 한 번)."""
    check_csrf()
    con = get_db()
    service.assignment(con, aid) or abort(404)
    if not current_app.config["PUSH_READY"]:
        return redirect(url_for("teacher.assignment", aid=aid, push_error="이 서버는 알림을 보낼 수 없어요"))
    try:
        jobs = notify.plan_manual(con, aid)
    except ServiceError as e:
        return redirect(url_for("teacher.assignment", aid=aid, push_error=str(e)))
    if not jobs:
        return redirect(url_for("teacher.assignment", aid=aid, push_error="알림을 켠 학생 중 안 한 학생이 없어요"))
    notify.dispatch(current_app, jobs, aid)
    return redirect(url_for("teacher.assignment", aid=aid, sent=len(jobs)))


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
    con = get_db()
    return render_template("web/t_students.html.j2", students=service.students(con), new=None, error=None,
                           devices=notify.device_counts(con))


@bp.post("/students")
@teacher_required
def students_add():
    check_csrf()
    con = get_db()
    try:
        s, code = service.add_student(con, request.form.get("alias", ""))
    except ServiceError as e:
        return render_template("web/t_students.html.j2", students=service.students(con), new=None, error=str(e),
                               devices=notify.device_counts(con)), 400
    return render_template("web/t_students.html.j2", students=service.students(con),
                           new={"alias": s["alias"], "code": code}, error=None, devices=notify.device_counts(con))


STUDENT_TABS = {"files": "자료함", "work": "과제", "vocab": "단어", "log": "기록", "admin": "관리"}


def _student_ctx(con, sid: str, s, new_code=None, **extra) -> dict:
    """학생 화면 — 탭으로 나눠 한 번에 하나만 (선생님 2026-11-29: 너무 난잡해)."""
    tab = request.args.get("tab", "files")
    tab = tab if tab in STUDENT_TABS else "files"
    if new_code:
        tab = "admin"
    cat = request.args.get("c", "")
    cat = cat if cat in printing.CATEGORIES or cat == "none" else ""
    cnt = printing.counts(con)
    by_cat = {k: cnt.get((sid, k), 0) for k in printing.CATEGORIES}
    files = printing.items(con, n=300, student=sid, category=None if cat in ("", "none") else cat)
    if cat == "none":
        files = [r for r in files if not r["category"]]
    history = service.student_history(con, sid)
    alias = s["alias"]
    school = next((sc["name"] for sc in schools.items(con) if sc["id"] == s["school_id"]), "")
    return dict(s=s, tab=tab, tabs=STUDENT_TABS, history=history, events=service.recent_events(con, sid),
                new_code=new_code, devices=notify.device_counts(con).get(sid, 0), schools=schools.items(con),
                school=school, vp=vocab.progress(con, sid), word_lists=vocab.lists(con), files=files, cat=cat,
                by_cat=by_cat, none_n=cnt.get((sid, ""), 0), n_files=sum(n for (x, _c), n in cnt.items() if x == sid),
                todo=sum(h["status"] != "done" for h in history if h["assigned"]), cats=printing.CATEGORIES,
                students=service.students(con), fromjson=json.loads,
                fname=lambda r: printing.nice_name(r, alias), **extra)


@bp.get("/s/<sid>")
@teacher_required
def student_page(sid: str):
    con = get_db()
    s = service.student(con, sid) or abort(404)
    return render_template("web/t_student.html.j2", **_student_ctx(con, sid, s,
                                                                  uploaded=request.args.get("uploaded")))


@bp.post("/s/<sid>/files")
@teacher_required
def student_upload(sid: str):
    """학생 자료함에 수업 자료 올리기 (PDF · 한글 · 워드 · 그림) — 여러 개 한꺼번에."""
    check_csrf()
    con = get_db()
    s = service.student(con, sid) or abort(404)
    cat = request.form.get("category", "class")
    got, errs = 0, []
    many = [f for f in request.files.getlist("file") if f and f.filename]
    for f in many:
        try:
            name = request.form.get("name", "") if len(many) == 1 else ""
            printing.save_upload(con, current_app.config["DATA"], sid, cat, name, f.filename,
                                 f.read(printing.UPLOAD_MAX + 1))
            got += 1
        except printing.PrintProblem as e:
            errs.append(f"{f.filename}: {e}")
    if errs or not got:
        return render_template("web/t_student.html.j2", **_student_ctx(
            con, sid, s, upload_error=" / ".join(errs) or "파일을 골라 주세요")), 400
    return redirect(url_for("teacher.student_page", sid=sid, tab="files", c=cat, uploaded=got))


@bp.post("/s/<sid>/school")
@teacher_required
def student_school(sid: str):
    """학생이 다니는 학교 고르기 (빈 값 = 없음)."""
    check_csrf()
    con = get_db()
    service.student(con, sid) or abort(404)
    try:
        schools.set_student_school(con, sid, request.form.get("school_id", ""))
    except schools.SchoolProblem as e:
        abort(400, str(e))
    return redirect(url_for("teacher.student_page", sid=sid, tab="admin"))


@bp.post("/s/<sid>/code")
@teacher_required
def student_code(sid: str):
    check_csrf()
    con = get_db()
    s = service.student(con, sid) or abort(404)
    code = service.reissue_code(con, sid)
    return render_template("web/t_student.html.j2", **_student_ctx(con, sid, s, new_code=code))


@bp.post("/s/<sid>/delete")
@teacher_required
def student_delete(sid: str):
    """학생과 그 학생의 모든 기록(시도 · 알림 주소 · 학습 분석 DB의 행동)을 지운다 — 그만두거나 삭제를 원할 때."""
    check_csrf()
    con = get_db()
    s = service.student(con, sid) or abort(404)
    if request.form.get("confirm_alias", "").strip() != s["alias"]:
        abort(400, "확인용 별칭이 맞지 않음")
    for r in con.execute("SELECT id FROM all_prints WHERE student_id = ?", (sid,)).fetchall():
        printing.file_to(con, r["id"], "", "")        # 자료함의 자료는 '정하지 않음'으로 (30일 뒤 지워짐)
    con.execute("UPDATE units SET student_id = '' WHERE student_id = ?", (sid,))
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
# 학습 분석 DB · 내보내기 · 백업
# ---------------------------------------------------------------------------
@bp.get("/analytics")
@teacher_required
def analytics_page():
    con = get_db()
    return render_template("web/t_analytics.html.j2", st=analytics.stats(con))


@bp.get("/export/events.jsonl")
@teacher_required
def export_events():
    """학습 분석 DB의 행동 기록 — 별칭 없이 학생 ID로."""
    con = get_db()
    body = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in analytics.export(con))
    return Response(body, mimetype="application/x-ndjson",
                    headers={"Content-Disposition": f"attachment; filename=tutorkit_events_{db.today_kst()}.jsonl"})


@bp.get("/export/contents.json")
@teacher_required
def export_contents():
    body = json.dumps(analytics.snapshot(get_db()), ensure_ascii=False, indent=1)
    return Response(body, mimetype="application/json",
                    headers={"Content-Disposition": f"attachment; filename=tutorkit_contents_{db.today_kst()}.json"})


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


def _sqlite_copy(src: sqlite3.Connection, name: str, schema: str = "main"):
    """SQLite 백업 기능으로 일관된 사본을 내려받게."""
    tmp = Path(tempfile.mkdtemp(prefix="tk-backup-")) / f"{name}_{db.today_kst()}.db"
    dst = sqlite3.connect(str(tmp))
    src.backup(dst, name=schema)
    dst.close()
    resp = send_file(tmp, as_attachment=True, download_name=tmp.name)
    resp.call_on_close(lambda: shutil.rmtree(tmp.parent, ignore_errors=True))
    return resp


@bp.get("/backup.db")
@teacher_required
def backup():
    """운영 DB 백업 (학생 별칭 · 코드 해시 · 과제 · 시도)."""
    return _sqlite_copy(get_db(), "tutorkit")


@bp.get("/backup-teacher.db")
@teacher_required
def backup_teacher():
    """교사용 자료 DB 백업 (교사용 · 교사용 리포트 PDF 목록 — 파일은 /data/prints)."""
    return _sqlite_copy(get_db(), "tutorkit_teacher_prints", schema="tp")


@bp.get("/export/analytics.db")
@teacher_required
def export_analytics_db():
    """학습 분석 DB 파일 통째로 (별칭 없음)."""
    return _sqlite_copy(get_db(), "tutorkit_analytics", schema="an")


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
    con = get_db()
    try:
        aid, missing = service.create_assignment(con, p.get("kind", ""), p.get("title", ""), qset,
                                                 p.get("page"), p.get("students") or [], p.get("due"),
                                                 bool(p.get("show_answers", True)))
    except ServiceError as e:
        return jsonify(error=str(e)), 400
    notified: list[str] = []
    if p.get("notify", True) and current_app.config["PUSH_READY"]:
        jobs = notify.plan_new(con, aid, [s["id"] for s in service.targets(con, aid)])
        notify.dispatch(current_app, jobs, aid)
        names = {s["id"]: s["alias"] for s in service.students(con)}
        notified = [names[sid] for sid, _ in jobs]
    return jsonify(id=aid, url=public_url(url_for("student.open_assignment", aid=aid)), missing=missing,
                   notified=notified, push=bool(current_app.config["PUSH_READY"]))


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


@api.post("/textbook")
def api_textbook():
    """교과서 PDF(들) → 단원 만들기 시작 (자동 업로더 · `tutorkit web textbook`). 끝나면 단원 화면에서 확인(★)."""
    import base64
    import binascii

    from . import studio, trends, units

    p = request.get_json(silent=True) or {}
    try:
        files = [(str(x.get("name", "")), base64.b64decode(x.get("b64", ""), validate=True))
                 for x in (p.get("files") or []) if isinstance(x, dict)]
    except (binascii.Error, ValueError):
        return jsonify(error="파일을 읽지 못함 (base64)"), 400
    con = get_db()
    try:
        jid = studio.textbook_from_api(con, files, name=p.get("name", ""), book=p.get("book", ""),
                                       model=p.get("model", ""), write=bool(p.get("write", True)))
    except (units.UnitProblem, trends.TrendProblem) as e:
        return jsonify(error=str(e)), 400
    return jsonify(job=jid, url=public_url(url_for("studio.job_page", jid=jid)))


@api.get("/jobs/<jid>")
def api_job(jid: str):
    from . import jobs

    row = jobs.get(get_db(), jid)
    if row is None:
        return jsonify(error="작업을 찾지 못함"), 404
    msg, _, ref = (row["progress"] or "").partition("|")
    out = {"id": jid, "kind": row["kind"], "status": row["status"], "progress": msg}
    if row["status"] == "error":
        out["error"] = (row["error"] or "")[:500]
    if row["kind"] == "textbook" and row["status"] == "done" and ref:
        out["unit"] = ref
        out["unit_url"] = public_url(url_for("studio.unit_page", uid=ref))
    return jsonify(out)


@api.get("/units")
def api_units():
    from . import units

    return jsonify(units=[{"id": r["id"], "name": r["name"], "title": r["title"],
                           "confirmed": bool(r["confirmed_at"])} for r in units.items(get_db())])


@api.post("/units/batch")
def api_units_batch():
    """확인(★)한 단원 → 고른 자료를 한꺼번에 (단원은 ID 또는 이름). → 묶음 ID · 진행 주소."""
    from . import studio, units

    p = request.get_json(silent=True) or {}
    con = get_db()
    want = [str(x) for x in (p.get("units") or [])]
    rows = units.items(con)
    uids = []
    for w in want:
        hit = next((r["id"] for r in rows if w in (r["id"], r["name"], r["title"])), None)
        if hit is None:
            return jsonify(error=f"단원을 찾지 못함: {w}"), 404
        uids.append(hit)
    if not uids:
        return jsonify(error="단원을 하나 이상"), 400
    bid = studio.start_unit_batch(con, uids, p.get("kinds") or [], p.get("model", ""),
                                  data=current_app.config["DATA"], paths=studio._paths(), inline=studio._inline(),
                                  today=db.today_kst())
    return jsonify(batch=bid, url=public_url(url_for("studio.batch_page", bid=bid)))


@api.get("/batch/<bid>")
def api_batch(bid: str):
    from . import studio

    st = studio.batch_status(get_db(), bid)
    return (jsonify(st), 200) if st else (jsonify(error="묶음을 찾지 못함"), 404)


@api.post("/import")
def api_import():
    """모의고사 문제지 · 해설지 PDF(base64) + 번호 → 가져오기 작업 (웹 화면의 가져오기와 같은 검사 · 예산)."""
    import base64
    import binascii

    from . import imports, studio

    p = request.get_json(silent=True) or {}
    try:
        mun = base64.b64decode(p.get("mun", ""), validate=True)
        hsj = base64.b64decode(p.get("hsj", ""), validate=True)
    except (binascii.Error, ValueError):
        return jsonify(error="파일을 읽지 못함 (base64)"), 400
    con = get_db()
    try:
        iid = imports.create(con, current_app.config["DATA"], mun=mun, hsj=hsj, numbers_text=str(p.get("numbers", "")),
                             exam_short=str(p.get("exam", "")), model=str(p.get("model", "")),
                             variants=bool(p.get("variants", True)), anim=bool(p.get("anim", True)))
    except imports.ImportProblem as e:
        return jsonify(error=str(e)), 400
    jid = studio.import_job(con, iid)
    return jsonify(job=jid, url=public_url(url_for("studio.import_page", iid=iid)))


@api.get("/sync")
def api_sync():
    con = get_db()
    after = request.args.get("after", "0")
    after_id = int(after) if after.isdigit() else 0
    events = list(analytics.export(con, after_id))
    sets = {r["set_id"]: json.loads(r["qset"]) for r in con.execute(
        "SELECT set_id, qset FROM assignments WHERE set_id != '' GROUP BY set_id")}   # 서버에서 만든 세트도 PC 은행에
    return jsonify(records=service.finished_records(con), events=events, analytics=analytics.snapshot(con),
                   students=[{"id": s["id"], "alias": s["alias"]} for s in service.students(con)],
                   last=events[-1]["id"] if events else after_id, server_time=db.now(), sets=sets)
