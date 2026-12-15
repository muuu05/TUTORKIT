"""학생 쪽 — 코드 입력 · 내 과제 · 수업 페이지 · 숙제, 그리고 페이지가 기록을 보내는 API.

학생은 자기 시도만 볼 수 있다: 서버는 페이지가 보낸 ID를 믿지 않고, 언제나 세션의 학생으로 찾는다.
"""

from __future__ import annotations

import json
from urllib.parse import urlsplit

from flask import (
    Blueprint,
    abort,
    current_app,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from . import db, get_db, limiter, notify, service, vocab
from .security import client_ip
from .service import ServiceError

bp = Blueprint("student", __name__)


def current_student():
    sid = session.get("sid")
    if not sid:
        return None
    s = service.student(get_db(), sid)
    if s is None or not s["active"] or session.get("sv") != s["ver"]:      # 코드 재발급 · 쉬게 하기 → 나가짐
        session.pop("sid", None)
        return None
    return s


def _safe_next(nxt: str) -> bool:
    return bool(nxt) and nxt.startswith("/") and not nxt.startswith("//") and "\\" not in nxt


def same_origin() -> bool:
    """다른 사이트가 학생 대신 기록을 보내지 못하게 — Origin · Sec-Fetch-Site · 우리 머리말 중 하나로 확인."""
    origin = request.headers.get("Origin")
    if origin:
        o, h = urlsplit(origin), urlsplit(request.host_url)
        return (o.scheme, o.netloc) == (h.scheme, h.netloc)
    site = request.headers.get("Sec-Fetch-Site")
    if site:
        return site in ("same-origin", "none")
    return request.headers.get("X-Requested-With") == "tutorkit"


@bp.get("/")
def home():
    s = current_student()
    if s is None:
        return render_template("web/code.html.j2", next=request.args.get("next", ""), error=None)
    items = service.student_assignments(get_db(), s["id"])
    todo = [i for i in items if i["status"] != "done"]
    done = [i for i in items if i["status"] == "done"]
    return render_template("web/home.html.j2", student=s, todo=todo, done=done, today=db.today_kst(),
                           words=vocab.today(get_db(), s["id"]))


@bp.get("/vocab")
def vocab_page():
    """오늘의 단어 — 한 번에 한 단어 (정답은 서버만 안다)."""
    s = current_student()
    if s is None:
        return redirect(url_for("student.home", next=request.path))
    con = get_db()
    card = vocab.next_card(con, s["id"])
    resp = make_response(render_template("web/vocab.html.j2", student=s, card=card, res=None,
                                         t=vocab.today(con, s["id"])))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.post("/vocab")
def vocab_answer():
    s = current_student()
    if s is None:
        return redirect(url_for("student.home"))
    if not same_origin():
        abort(403)
    con = get_db()
    try:
        res = vocab.answer(con, s["id"], int(request.form.get("wid") or 0), int(request.form.get("pick") or 0))
    except (vocab.VocabProblem, ValueError):
        return redirect(url_for("student.vocab_page"))
    resp = make_response(render_template("web/vocab.html.j2", student=s, card=None, res=res,
                                         t=vocab.today(con, s["id"])))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.post("/login")
def login():
    ip = client_ip(request)
    nxt = request.form.get("next", "")
    code_limiter, code_global = limiter("code"), limiter("code_all")    # 기기별 20번 · 서버 전체 200번 / 10분
    if code_limiter.blocked(ip) or code_global.blocked("*"):
        return render_template("web/code.html.j2", next=nxt,
                               error="여러 번 틀려서 잠시 막혔어요. 10분 뒤에 다시 해 주세요."), 429
    s = service.student_by_code(get_db(), request.form.get("code", ""))
    if s is None:
        code_limiter.fail(ip)
        code_global.fail("*")
        return render_template("web/code.html.j2", next=nxt,
                               error="코드가 맞지 않아요. 선생님께 받은 코드를 다시 확인해 주세요."), 401
    code_limiter.reset(ip)
    teacher = session.get("teacher")
    session.clear()
    if teacher:
        session["teacher"] = teacher
    session.permanent = True
    session["sid"] = s["id"]
    session["sv"] = s["ver"]
    return redirect(nxt if _safe_next(nxt) else url_for("student.home"))


@bp.post("/logout")
def logout():
    """다른 학생으로 — 이 기기에서 켠 알림도 끈다 (다음 학생이 앞 학생의 알림을 받지 않게)."""
    sid, endpoint = session.pop("sid", None), session.pop("push", None)
    if sid and endpoint:
        notify.unsubscribe(get_db(), sid, endpoint)
    return redirect(url_for("student.home"))


@bp.get("/a/<aid>")
def open_assignment(aid: str):
    s = current_student()
    if s is None:
        return redirect(url_for("student.home", next=f"/a/{aid}"))
    con = get_db()
    a = service.assignment(con, aid)
    if a is None or not a["active"]:
        return render_template("web/message.html.j2", title="과제를 찾을 수 없어요",
                               text="링크가 맞는지, 선생님이 과제를 닫지 않았는지 확인해 주세요."), 404
    att = service.open_attempt(con, a, s["id"])
    if a["kind"] == "lesson":
        return lesson_page(a, s, att)
    return homework_page(a, s, att)


def lesson_page(a, s, att, preview: bool = False):
    """저장된 수업 페이지에 기록 설정만 끼워 넣는다 (미리보기는 기록하지 않음)."""
    html = a["page"]
    if not preview:
        cfg = {"endpoint": url_for("student.api_events", aid=a["id"]), "home": url_for("student.home"),
               "student": s["alias"], "finished": bool(att["finished_at"])}
        tag = "<script>window.TK_REPORT = " + json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/") + ";</script>"
        html = html.replace("</head>", tag + "</head>", 1)
    resp = make_response(html)
    resp.headers["Cache-Control"] = "no-store"
    return resp


def homework_page(a, s, att, preview: bool = False):
    qset = service.qset_of(a)
    answers = json.loads(att["answers"]) if att else {}
    finished = att["finished_at"] if att else None
    first = json.loads(att["first"]) if att else {}
    results = [{"chosen": first.get(str(i)), "correct": first.get(str(i)) == q.answer}
               for i, q in enumerate(qset.questions)] if finished else None
    score = att["score"] if att else None
    resp = make_response(render_template(
        "web/homework.html.j2", a=a, student=s, qset=qset, answers=answers, finished=finished, results=results,
        show_answers=bool(a["show_answers"]), score=score, total=len(qset.questions), preview=preview,
        passed=service.passed(score, len(qset.questions), qset.pass_wrong) if finished else None))
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------------------
# API — 페이지가 기록을 보낸다
# ---------------------------------------------------------------------------
def _api_target(aid: str):
    s = current_student()
    if s is None:
        abort(make_response(jsonify(error="코드를 먼저 입력해 주세요"), 401))
    if not same_origin():
        abort(make_response(jsonify(error="다른 곳에서 온 요청"), 403))
    a = service.assignment(get_db(), aid)
    if a is None or not a["active"]:
        abort(make_response(jsonify(error="과제가 없음"), 404))
    return s, a


@bp.post("/api/a/<aid>/events")
def api_events(aid: str):
    s, a = _api_target(aid)
    payload = request.get_json(silent=True, force=True)     # sendBeacon은 Content-Type이 다를 수 있다
    events = payload.get("events") if isinstance(payload, dict) else None
    try:
        res = service.lesson_events(get_db(), a, s["id"], events)
    except ServiceError as e:
        return jsonify(error=str(e)), 400
    return jsonify(ok=True, **res)


@bp.post("/api/a/<aid>/answer")
def api_answer(aid: str):
    s, a = _api_target(aid)
    payload = request.get_json(silent=True) or {}
    try:
        service.save_answer(get_db(), a, s["id"], payload.get("q"), payload.get("choice"))
    except ServiceError as e:
        return jsonify(error=str(e)), 400
    return jsonify(ok=True)


@bp.post("/api/a/<aid>/submit")
def api_submit(aid: str):
    s, a = _api_target(aid)
    try:
        res = service.submit(get_db(), a, s["id"])
    except ServiceError as e:
        return jsonify(error=str(e)), 400
    return jsonify(ok=True, **res)


# ---------------------------------------------------------------------------
# 알림 켜기 · 끄기 — 학생이 누른 기기의 알림 주소(구독)만
# ---------------------------------------------------------------------------
def _push_student():
    s = current_student()
    if s is None:
        abort(make_response(jsonify(error="코드를 먼저 입력해 주세요"), 401))
    if not same_origin():
        abort(make_response(jsonify(error="다른 곳에서 온 요청"), 403))
    if not current_app.config.get("PUSH_READY"):
        abort(make_response(jsonify(error="이 서버는 알림을 보낼 수 없어요"), 503))
    return s


@bp.post("/api/push")
def api_push_on():
    s = _push_student()
    p = request.get_json(silent=True) or {}
    keys = p.get("keys") if isinstance(p.get("keys"), dict) else {}
    con = get_db()
    try:
        notify.subscribe(con, s["id"], p.get("endpoint"), keys.get("p256dh"), keys.get("auth"),
                         allow_any=bool(current_app.config.get("PUSH_ALLOW_ANY")))
    except ServiceError as e:
        return jsonify(error=str(e)), 400
    session["push"] = p["endpoint"]
    if request.host_url.startswith("https://"):            # 알림 서명(VAPID)의 '보낸 곳' — 우리 사이트 주소
        db.set_meta(con, "site_url", request.host_url.rstrip("/"))
    return jsonify(ok=True)


@bp.post("/api/push/off")
def api_push_off():
    s = _push_student()
    p = request.get_json(silent=True) or {}
    if isinstance(p.get("endpoint"), str):
        notify.unsubscribe(get_db(), s["id"], p["endpoint"])
    session.pop("push", None)
    return jsonify(ok=True)
