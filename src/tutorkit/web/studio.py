"""폰에서 만들기 — 지문 올리기 → 수업 페이지(목소리) · 변형 숙제 만들기 → 미리보기(★) → 학생 배정,
목소리 고르기 · 견본, 학생 리포트. 모두 선생님 화면(/t)에서, PC 없이.

    /t/passages            지문 목록 · 올리기 (Claude가 만든 JSON 파일 또는 붙여 넣기)
    /t/import              모의고사 PDF(문제지 · 해설지) + 번호 → 서버가 Claude API로 지문 JSON (→ 결과 · 정답표 그림)
    /t/p/<지문>             검사 결과 · [수업 페이지 만들기] · [변형 숙제 만들기]
    /t/jobs/<작업>          목소리 넣는 동안 진행 상황 → 끝나면 초안으로
    /t/d/<초안>             만든 정보 · 미리보기 · 학생 고르기 → 배정 (= 과제)
    /t/voices              엔진 · 역할별 목소리 · 인기 목소리 · 견본 듣기
    /t/s/<학생>/report      정답률 · 약한 유형/영역 · 다음 지문 제안 → 보강 숙제
    /api/t/passages · /api/t/voices   PC 명령(tutorkit web push)용 — 선생님 키로
"""

from __future__ import annotations

import json
import random
import re
from urllib.parse import quote

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from . import (
    builder,
    db,
    get_db,
    imports,
    inapp,
    jobs,
    library,
    notify,
    printing,
    public_url,
    reports,
    schools,
    service,
    trends,
    units,
    vocab,
    voicectl,
)
from .builder import BuildError
from .service import ServiceError
from .teacher import api, check_csrf, teacher_required

bp = Blueprint("studio", __name__, url_prefix="/t")


@bp.before_request
def _not_in_kakao():
    """선생님 화면은 카카오톡 안의 브라우저에서 열지 않는다 (inapp.py)."""
    if inapp.in_kakao():
        return inapp.teacher_blocked()
    return None
MAX_PASSAGE = 512 * 1024


def _data() -> str:
    return current_app.config["DATA"]


def _paths() -> dict:
    return {"db": current_app.config["DB"], "analytics": current_app.config["ANALYTICS"]}


def _inline() -> bool:
    return bool(current_app.config.get("TESTING")) or bool(current_app.config.get("JOBS_INLINE"))


# ---------------------------------------------------------------------------
# 지문
# ---------------------------------------------------------------------------
def _upload_items() -> list[tuple[str, str]]:
    """올린 파일들 + 붙여 넣은 글 → [(이름, JSON 글)]."""
    items = []
    for f in request.files.getlist("files"):
        if not f or not f.filename:
            continue
        raw = f.read(MAX_PASSAGE + 1)
        if len(raw) > MAX_PASSAGE:
            items.append((f.filename, ""))
            continue
        items.append((f.filename, raw.decode("utf-8", "replace")))
    text = request.form.get("text", "").strip()
    if text:
        items.append((request.form.get("name", "").strip() or "", text))
    return items


def _save_items(con, items: list[tuple[str, str]], fresh: bool = False) -> list[dict]:
    """fresh: 단원 섹션처럼 원문이 바뀐 지문 — 예전 원문(source)과 대조하지 않고 새로 (dev54: 섹션 나눈 뒤 S201)."""
    results = []
    for name, text in items:
        if not text:
            results.append({"name": name, "ok": False, "error": "파일이 비었거나 너무 커요 (512KB까지)"})
            continue
        if not name:
            try:
                L = builder.read_passage(text, "붙여넣기")
                name = L.passage.ref.replace(" ", "_")
            except BuildError as e:
                results.append({"name": "붙여 넣은 글", "ok": False, "error": str(e)})
                continue
        try:
            row, created = library.save_passage(con, name, text, sources={} if fresh else None)
        except BuildError as e:
            results.append({"name": name, "ok": False, "error": str(e)})
            continue
        probs = library.problems(row)
        results.append({"name": row["name"], "ok": True, "id": row["id"], "title": row["title"], "created": created,
                        "errors": sum(p["severity"] == "error" for p in probs),
                        "warnings": sum(p["severity"] == "warn" for p in probs)})
    return results


@bp.get("/passages")
@teacher_required
def passages_page():
    con = get_db()
    return render_template("web/t_passages.html.j2", nav="passages", rows=library.passages(con),
                           drafts=library.drafts(con, 60), results=None, problems=library.problems,
                           info=library.draft_info, make=MAKE, groups=_source_groups(con))


@bp.post("/passages")
@teacher_required
def passages_upload():
    check_csrf()
    con = get_db()
    items = _upload_items()
    results = _save_items(con, items) if items else [{"name": "", "ok": False,
                                                      "error": "파일을 고르거나 JSON을 붙여 넣어 주세요"}]
    status = 200 if all(r["ok"] for r in results) else 400
    if len(results) == 1 and results[0]["ok"]:
        return redirect(url_for("studio.passage_page", pid=results[0]["id"], saved=1))
    return render_template("web/t_passages.html.j2", nav="passages", rows=library.passages(con),
                           drafts=library.drafts(con, 10), results=results, problems=library.problems,
                           info=library.draft_info, make=MAKE, groups=_source_groups(con)), status


def _passage_or_404(pid: str):
    row = library.passage(get_db(), pid)
    if row is None:
        abort(404)
    return row


@bp.get("/p/<pid>")
@teacher_required
def passage_page(pid: str):
    con = get_db()
    row = _passage_or_404(pid)
    L = library.loaded(row)
    vs = voicectl.settings(_data())
    script = builder.script_of(L)
    est = builder.estimate_chars(script, vs)
    voice_on = vs.engine == "elevenlabs" and voicectl.key_ready()
    from ..video.elevenlabs import price

    origin = (row["origin"] or "").split(":")
    ai = {"model": origin[1], "iid": origin[2] if len(origin) > 2 else ""} if origin[0] == "ai" else None
    return render_template("web/t_passage.html.j2", nav="passages", row=row, p=L.passage, ai=ai,
                           problems=library.problems(row), anim=builder.has_anim(L),
                           scenes=len(script.scenes), est=est, voice_on=voice_on, engine=vs.engine,
                           model=vs.elevenlabs.model, cost=price(vs.elevenlabs.model, est),
                           types=builder.homework_types(L), saved=request.args.get("saved"),
                           today=db.today_kst(), drafts=[d for d in library.drafts(con, 50) if d["passage_id"] == pid])


def _attachment(filename: str) -> str:
    """내려받기 파일 이름 — 한글 이름은 RFC 5987(filename*)로. 그냥 넣으면 헤더 인코딩 오류로 500이 났다 (dev41)."""
    from urllib.parse import quote

    ascii_name = filename.encode("ascii", "ignore").decode() or "tutorkit.json"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


@bp.get("/p/<pid>.json")
@teacher_required
def passage_json(pid: str):
    row = _passage_or_404(pid)
    body = json.dumps(json.loads(row["body"]), ensure_ascii=False, indent=1)
    return Response(body, mimetype="application/json",
                    headers={"Content-Disposition": _attachment(f"{row['name']}.json")})


@bp.post("/p/<pid>/delete")
@teacher_required
def passage_delete(pid: str):
    check_csrf()
    _passage_or_404(pid)
    library.delete_passage(get_db(), pid)
    return redirect(url_for("studio.passages_page"))


# ---------------------------------------------------------------------------
# 만들기
# ---------------------------------------------------------------------------
@bp.post("/p/<pid>/lesson")
@teacher_required
def make_lesson(pid: str):
    """수업 페이지 만들기 — 목소리를 넣느라 오래 걸리니 뒤에서, 폰은 진행 화면으로."""
    check_csrf()
    con = get_db()
    row = _passage_or_404(pid)
    jid = jobs.create(con, "lesson", pid, title=f"{row['name']} · {row['title']}")
    data, name, today = _data(), row["name"], db.today_kst()
    body = row["body"]

    def work(c, progress) -> str:
        L = builder.read_passage(body, name)
        made = builder.build_lesson(L, data, name, date=today, progress=progress)
        return library.save_draft(c, "lesson", pid, made["title"], made["qset"], made["page"], made["info"])

    jobs.start(_paths(), jid, work, inline=_inline())
    return redirect(url_for("studio.job_page", jid=jid))


@bp.post("/p/<pid>/homework")
@teacher_required
def make_homework(pid: str):
    check_csrf()
    con = get_db()
    row = _passage_or_404(pid)
    types = [t for t in request.form.getlist("types") if t]
    try:
        seed = max(1, min(9999, int(request.form.get("seed") or 1)))
    except ValueError:
        seed = 1
    name = " ".join(request.form.get("name", "").split())[:60] or f"{row['name']} 변형"
    try:
        made = builder.build_homework([library.loaded(row)], types, _data(), name, seed=seed, date=db.today_kst())
    except BuildError as e:
        return render_template("web/t_message.html.j2", nav="passages", title="변형 숙제를 만들지 못했어요",
                               message=str(e), back=url_for("studio.passage_page", pid=pid)), 400
    did = library.save_draft(con, "homework", pid, made["title"], made["qset"], None, made["info"])
    return redirect(url_for("studio.draft_page", did=did))


@bp.get("/jobs/<jid>")
@teacher_required
def job_page(jid: str):
    con = get_db()
    job = jobs.get(con, jid) or abort(404)
    imp = imports.by_job(con, jid) if job["kind"] == "import" else None
    if job["kind"] == "print" and job["status"] in ("done", "error"):
        return redirect(url_for("studio.prints_page", job=jid))                # 내려받기 · 까닭은 PDF 목록 위에
    if job["kind"] == "wordtest" and job["status"] == "done" and "|" in job["progress"]:
        msg, aid = job["progress"].rsplit("|", 1)
        return redirect(url_for("teacher.assignment", aid=aid, made=msg))       # 보낸 과제 화면 (단어 시험, dev59)
    if job["kind"] == "vocab" and job["status"] == "done" and "|" in job["progress"]:
        msg, lid = job["progress"].rsplit("|", 1)
        return redirect(url_for("studio.vocab_list", lid=lid, msg=msg))
    if job["kind"] == "textbook-author" and job["status"] == "done" and "|" in job["progress"]:
        return redirect(url_for("studio.passage_page", pid=job["progress"].rsplit("|", 1)[1], saved=1))
    if job["kind"] == "textbook" and job["status"] == "done" and "|" in job["progress"]:
        return redirect(url_for("studio.unit_page", uid=job["progress"].rsplit("|", 1)[1], saved=1))
    if job["kind"].startswith("trends") and job["status"] in ("done", "error"):
        return redirect(url_for("studio.trends_page", job=jid))               # 결과 · 까닭은 경향 화면 위에
    if job["status"] == "done" and job["draft_id"]:
        return redirect(url_for("studio.draft_page", did=job["draft_id"]))
    if job["status"] in ("done", "error") and imp is not None:
        return redirect(url_for("studio.import_page", iid=imp["id"]))      # 결과 화면에 까닭 · 된 번호가 함께
    row = library.passage(con, job["passage_id"]) if job["passage_id"] else None
    resp = current_app.make_response(render_template("web/t_job.html.j2", nav="passages", job=job, row=row,
                                                     imp=imp, label=JOB_LABELS.get(job["kind"], "만들기"),
                                                     j=jobs.info(con, job), same=request.args.get("same"),
                                                     stall_min=jobs.STALL_SECONDS // 60))
    # 화면은 2초마다 작업 소식(JSON)만 물어 바뀐다 — 자바스크립트가 꺼져 있으면 noscript의 새로 고침으로
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/jobs/<jid>.json")
@teacher_required
def job_json(jid: str):
    con = get_db()
    job = jobs.get(con, jid) or abort(404)
    imp = imports.by_job(con, jid) if job["kind"] == "import" else None
    return jsonify(status=job["status"], progress=job["progress"], error=job["error"],
                   draft=url_for("studio.draft_page", did=job["draft_id"]) if job["draft_id"] else None,
                   result=url_for("studio.import_page", iid=imp["id"]) if imp else None,
                   live=jobs.info(con, job), page=url_for("studio.job_page", jid=jid))


@bp.get("/jobs-active.json")
@teacher_required
def jobs_active():
    """모든 선생님 화면 위 진행 띠 — 만드는 중 · 차례 기다리는 작업 (3초마다 물어봄)."""
    con = get_db()
    out = []
    for r in jobs.active(con):
        i = jobs.info(con, r)
        i["label"] = JOB_LABELS.get(r["kind"], "만들기") + (f" · {i['title']}" if i["title"] else "")
        i["page"] = url_for("studio.job_page", jid=r["id"])
        out.append(i)
    resp = jsonify(jobs=out, all=url_for("studio.jobs_page"))
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------------------
# 모의고사 PDF에서 가져오기 (Claude API)
# ---------------------------------------------------------------------------
def _import_form(status: int = 200, **extra):
    from ..ai import author as A
    from ..ai import claude as C

    con = get_db()
    used, cap = imports.month_usd(con), imports.monthly_cap()
    return render_template("web/t_import.html.j2", nav="passages", key=imports.key_ready(), used=used, cap=cap,
                           models=C.ready_models(), model=db.get_meta(con, "ai_model") or C.DEFAULT_MODEL,
                           est=imports.EST_PER_UNIT, prices_checked=C.PRICES_CHECKED, max_numbers=A.MAX_NUMBERS,
                           recent=imports.recent(con), poor=sorted(A.POOR_FIT.items()),
                           form=request.form if request.method == "POST" else {}, **extra), status


@bp.get("/import")
@teacher_required
def import_form():
    return _import_form()


@bp.post("/import")
@teacher_required
def import_start():
    check_csrf()
    con = get_db()
    mun, hsj = request.files.get("mun"), request.files.get("hsj")
    try:
        iid = imports.create(con, _data(), mun=mun.read(imports.MAX_PDF + 1) if mun else b"",
                             hsj=hsj.read(imports.MAX_PDF + 1) if hsj else b"",
                             numbers_text=request.form.get("numbers", ""), exam_short=request.form.get("exam", ""),
                             model=request.form.get("model", ""), variants=bool(request.form.get("variants")),
                             anim=bool(request.form.get("anim")))
    except imports.ImportProblem as e:
        return _import_form(400, error=str(e))
    return _start_import(con, iid)


def _start_import(con, iid: str):
    return redirect(url_for("studio.job_page", jid=import_job(con, iid)))


def import_job(con, iid: str) -> str:
    imp = con.execute("SELECT exam_short, numbers FROM imports WHERE id = ?", (iid,)).fetchone()
    nums = ", ".join(str(n) for n in json.loads(imp["numbers"] or "[]")) if imp else ""
    jid = jobs.create(con, "import", title=f"{imp['exam_short']} {nums}번" if imp else "")
    imports.set_job(con, iid, jid)
    data = _data()

    def work(c, progress):
        imports.run(c, data, iid, progress)
        return None

    jobs.start(_paths(), jid, work, inline=_inline())
    return jid


def _import_or_404(iid: str):
    row = imports.get(get_db(), iid)
    if row is None:
        abort(404)
    return row


@bp.get("/import/<iid>")
@teacher_required
def import_page(iid: str):
    from ..ai import claude as C

    con = get_db()
    row = _import_or_404(iid)
    job = jobs.get(con, row["job_id"]) if row["job_id"] else None
    if job is not None and job["status"] in ("queued", "running"):
        return redirect(url_for("studio.job_page", jid=job["id"]))
    return render_template("web/t_import_result.html.j2", nav="passages", imp=row, res=imports.result(row),
                           numbers=json.loads(row["numbers"]), job=job, models=C.ready_models(),
                           est=imports.EST_PER_UNIT,
                           retry_model=imports.stronger(row["model"] or C.DEFAULT_MODEL))


@bp.get("/import/<iid>/answers.png")
@teacher_required
def import_answers(iid: str):
    from flask import send_file

    _import_or_404(iid)
    png = imports.folder(_data(), iid) / "answers.png"
    if not png.exists():
        abort(404)
    resp = send_file(str(png), mimetype="image/png", max_age=0)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.post("/import/<iid>/retry")
@teacher_required
def import_retry(iid: str):
    """잘 안 된 번호만 다시 (된 번호는 그대로 — 다시 사지 않음)."""
    check_csrf()
    con = get_db()
    row = _import_or_404(iid)
    if not (imports.folder(_data(), iid) / "mun.pdf").exists():
        abort(410)
    if not imports.key_ready():
        return render_template("web/t_message.html.j2", nav="passages", title="다시 할 수 없어요",
                               message="서버에 Claude API 키가 없어요 — PC에서 tutorkit ai key → tutorkit web secret",
                               back=url_for("studio.import_page", iid=iid)), 400
    if imports.month_usd(con) >= imports.monthly_cap():
        return render_template("web/t_message.html.j2", nav="passages", title="이번 달 상한에 닿았어요",
                               message=f"Claude API 상한 ${imports.monthly_cap():.0f} — 다음 달에 다시 하거나 "
                                       f"fly.toml의 {imports.MONTHLY_ENV}를 바꿔 주세요",
                               back=url_for("studio.import_page", iid=row["id"])), 400
    if request.form.get("model"):
        imports.set_model(con, iid, request.form["model"])
    return _start_import(con, iid)


@bp.post("/import/<iid>/delete")
@teacher_required
def import_delete(iid: str):
    """가져오기 기록 · 올린 PDF만 지운다 (만든 지문은 [만들기]에 그대로)."""
    check_csrf()
    _import_or_404(iid)
    imports.delete(get_db(), _data(), iid)
    return redirect(url_for("studio.import_form"))


# ---------------------------------------------------------------------------
# 초안 → 미리보기 → 배정
# ---------------------------------------------------------------------------
def _draft_or_404(did: str):
    row = library.draft(get_db(), did)
    if row is None:
        abort(404)
    return row


@bp.get("/d/<did>")
@teacher_required
def draft_page(did: str):
    con = get_db()
    d = _draft_or_404(did)
    info = library.draft_info(d)
    qset = service.qset_of(d)
    return render_template("web/t_draft.html.j2", nav="passages", d=d, info=info, qset=qset,
                           students=service.students(con, active_only=True), pick=request.args.getlist("for"),
                           free=info.get("license") == "free", error=None,
                           row=library.passage(con, d["passage_id"]) if d["passage_id"] else None)


@bp.get("/d/<did>/preview")
@teacher_required
def draft_preview(did: str):
    from .student import homework_page, lesson_page

    a = library.as_assignment(_draft_or_404(did))
    return lesson_page(a, None, None, preview=True) if a["kind"] == "lesson" else homework_page(a, None, None,
                                                                                                  preview=True)


@bp.post("/d/<did>/assign")
@teacher_required
def draft_assign(did: str):
    check_csrf()
    con = get_db()
    d = _draft_or_404(did)
    if d["assignment_id"]:
        return redirect(url_for("teacher.assignment", aid=d["assignment_id"]))
    info = library.draft_info(d)
    f = request.form
    if info.get("license") == "free" and f.get("free_ok") != "1":
        return render_template("web/t_draft.html.j2", nav="passages", d=d, info=info, qset=service.qset_of(d),
                               students=service.students(con, active_only=True), pick=f.getlist("sids"), free=True,
                               row=None, error="무료 요금제로 만든 목소리예요 — 과외 수업에는 쓸 수 없어요 "
                                               "(시험으로만 올리려면 아래 칸을 체크)"), 400
    known = {s["id"]: s["alias"] for s in service.students(con)}
    aliases = [known[sid] for sid in f.getlist("sids") if sid in known]
    title = " ".join(f.get("title", "").split())[:80] or d["title"]
    try:
        aid, _missing = service.create_assignment(con, d["kind"], title, service.qset_of(d), d["page"], aliases,
                                                  f.get("due", "").strip() or None, f.get("show_answers") == "1"
                                                  or d["kind"] == "lesson")
    except ServiceError as e:
        abort(400, str(e))
    library.mark_assigned(con, did, aid)
    if f.get("notify") == "1" and current_app.config["PUSH_READY"] and aliases:
        jobs_ = notify.plan_new(con, aid, [s["id"] for s in service.targets(con, aid)])
        notify.dispatch(current_app, jobs_, aid)
    return redirect(url_for("teacher.assignment", aid=aid))


@bp.post("/d/<did>/delete")
@teacher_required
def draft_delete(did: str):
    check_csrf()
    d = _draft_or_404(did)
    library.delete_draft(get_db(), did)
    if d["passage_id"]:
        return redirect(url_for("studio.passage_page", pid=d["passage_id"]))
    return redirect(url_for("studio.passages_page"))


# ---------------------------------------------------------------------------
# 목소리
# ---------------------------------------------------------------------------
def _voices_page(status: int = 200, **extra):
    vs = voicectl.settings(_data())
    key = voicectl.key_ready()
    check_plan = extra.pop("check_plan", True)
    acct = voicectl.account() if key and check_plan else None
    resp = current_app.make_response((render_template(
        "web/t_voices.html.j2", nav="voices", vs=vs, roles=voicectl.roles(vs), key=key, acct=acct,
        engines=voicectl.ENGINE_KO, role_ko=voicectl.ROLE_KO, pauses=voicectl.pause_options(vs), **extra), status))
    if extra.get("results") or extra.get("plan"):                     # Voice Library 미리 듣기(ElevenLabs 주소)
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: https:; media-src 'self' data: blob: https:; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    return resp


@bp.get("/voices")
@teacher_required
def voices_page():
    return _voices_page()


@bp.post("/voices/engine")
@teacher_required
def voices_engine():
    check_csrf()
    try:
        vs = voicectl.set_engine(voicectl.settings(_data()), request.form.get("engine", ""),
                                 request.form.get("model", ""))
    except ValueError as e:
        return _voices_page(400, error=str(e))
    voicectl.save(_data(), vs)
    return redirect(url_for("studio.voices_page"))


@bp.post("/voices/pause")
@teacher_required
def voices_pause():
    """문장 사이 쉬는 시간 — 바꾼 뒤 수업 페이지를 다시 만들어야 적용된다 (받아 둔 소리는 그대로 써서 요금 없음)."""
    check_csrf()
    try:
        vs = voicectl.set_pause(voicectl.settings(_data()), request.form.get("pause", ""))
    except ValueError as e:
        return _voices_page(400, error=str(e), check_plan=False)
    voicectl.save(_data(), vs)
    return redirect(url_for("studio.voices_page") + "#pause")


@bp.get("/voices/popular")
@teacher_required
def voices_popular():
    """역할마다 가장 많은 사람이 추가한 목소리 — 먼저 보여 주고 [이대로 적용]."""
    from ..video.elevenlabs import ElevenLabsClient, ElevenLabsError, popular_plan

    try:
        plan = popular_plan(ElevenLabsClient(retries=1))
    except ElevenLabsError as e:
        return _voices_page(400, error=str(e), check_plan=False)
    return _voices_page(plan=plan, check_plan=False)


@bp.post("/voices/popular")
@teacher_required
def voices_popular_apply():
    check_csrf()
    vs = voicectl.settings(_data())
    picks = []
    for role in voicectl.ROLES:
        vid, name = request.form.get(f"{role}_id", ""), request.form.get(f"{role}_name", "")
        if vid:
            picks.append({"role": role, "pick": {"id": vid, "name": name}})
    voicectl.save(_data(), voicectl.apply_plan(vs, picks))
    return redirect(url_for("studio.voices_page"))


@bp.get("/voices/pick")
@teacher_required
def voices_pick():
    """한 역할의 목소리 바꾸기 — Voice Library에서 (많이 추가한 순, 그 역할의 성별 · 나이, 검색어)."""
    from ..video.elevenlabs import POPULAR_ROLES, ElevenLabsClient, ElevenLabsError, shared_row, shared_tags

    role = request.args.get("role", "narrator")
    if role not in voicectl.ROLES:
        abort(400)
    gender, age = next(((g, a) for r, g, a in POPULAR_ROLES if r == role), ("", ""))
    lang = request.args.get("lang", "ko" if role == "narrator" else "en")
    q = request.args.get("q", "").strip()[:40]
    try:
        rows = [shared_row(v) for v in ElevenLabsClient(retries=1).shared_voices(
            language=lang, gender="" if q else gender, age="" if q else age, search=q, size=15)]
        rows = [dict(r, tags=shared_tags(r)) for r in rows]
    except ElevenLabsError as e:
        return _voices_page(400, error=str(e), check_plan=False)
    return _voices_page(results=rows, pick_role=role, q=q, lang=lang, check_plan=False)


@bp.post("/voices/set")
@teacher_required
def voices_set():
    check_csrf()
    f = request.form
    try:
        vs = voicectl.set_role(voicectl.settings(_data()), f.get("role", ""), f.get("voice", "").strip(),
                               f.get("name", "").strip())
    except ValueError as e:
        return _voices_page(400, error=str(e))
    if not f.get("voice", "").strip():
        abort(400)
    voicectl.save(_data(), vs)
    return redirect(url_for("studio.voices_page"))


@bp.post("/voices/sample")
@teacher_required
def voices_sample():
    """견본 한 줄 (ElevenLabs — 받은 소리는 캐시, 한 줄 약 30~60자)."""
    check_csrf()
    from ..video.elevenlabs import ElevenLabsError

    try:
        s = voicectl.sample(_data(), voicectl.settings(_data()), request.form.get("role", ""))
    except (ValueError, ElevenLabsError, RuntimeError) as e:
        return _voices_page(400, error=str(e), check_plan=False)
    return _voices_page(sample=s, check_plan=False)


# ---------------------------------------------------------------------------
# 리포트
# ---------------------------------------------------------------------------
def _student_scope(con, s) -> str:
    """학생의 학교가 있으면 그 학교의 기출 묶음이 기본."""
    sc = schools.get(con, s["school_id"]) if s["school_id"] else None
    return schools.scope(sc) if sc else "all"


@bp.get("/s/<sid>/report")
@teacher_required
def report_page(sid: str):
    con = get_db()
    s = service.student(con, sid) or abort(404)
    from ..variants import GENERATORS

    rep, sug = reports.student_report(con, sid)
    refs = library.by_ref(con) if sug else {}
    labels = {k: g.label for k, g in GENERATORS.items()}
    types = [t for t in sug.types if t not in builder.WRITE_TYPES] if sug else []   # 온라인 숙제는 선택형만
    left_out = [labels.get(t, t) for t in sug.types if t in builder.WRITE_TYPES] if sug else []
    return render_template("web/t_report.html.j2", nav="students", s=s, rep=rep, sug=sug, refs=refs,
                           labels=labels, types=types, left_out=left_out, today=db.today_kst(), scopes=_scopes(con),
                           my_scope=_student_scope(con, s))


@bp.post("/s/<sid>/boost")
@teacher_required
def report_boost(sid: str):
    """제안대로 보강 숙제 만들기 → 초안 (이 학생이 골라진 채로)."""
    check_csrf()
    con = get_db()
    s = service.student(con, sid) or abort(404)
    rows = [library.passage(con, pid) for pid in request.form.getlist("pids")]
    rows = [r for r in rows if r is not None]
    types = [t for t in request.form.getlist("types") if t]
    if not rows:
        abort(400, "지문을 골라 주세요")
    name = f"{s['alias']} 보강 {db.today_kst()}"
    try:
        made = builder.build_homework([library.loaded(r) for r in rows], types, _data(), name,
                                      seed=int(db.today_kst().replace("-", "")) % 10000, date=db.today_kst())
    except BuildError as e:
        return render_template("web/t_message.html.j2", nav="students", title="보강 숙제를 만들지 못했어요",
                               message=str(e), back=url_for("studio.report_page", sid=sid)), 400
    did = library.save_draft(con, "homework", rows[0]["id"] if len(rows) == 1 else None, made["title"],
                             made["qset"], None, made["info"])
    return redirect(url_for("studio.draft_page", did=did, **{"for": sid}))


# ---------------------------------------------------------------------------
# 기출 경향 (web/trends.py) — 분류(Claude) → 묶음별로 세기 → 연습 숙제
# ---------------------------------------------------------------------------
def _scopes(con) -> list[tuple[str, str]]:
    out = [("all", "전체"), ("mock", "모의고사"), ("school", "내신")]
    seen = {g["grp"] for g in trends.groups(con)}
    names = [s["name"] for s in schools.items(con)]
    return out + [(f"grp:{n}", n) for n in dict.fromkeys(names + sorted(seen))]


def _trends_page(status: int = 200, **extra):
    from .. import trends as T
    from ..ai import classify as K
    from ..ai import claude as C

    con = get_db()
    scope = request.values.get("scope") or "all"
    known = dict(_scopes(con))
    if scope not in known:
        scope = "all"
    message = extra.pop("message", "")
    jid = request.args.get("job")
    if jid:
        job = jobs.get(con, jid)
        if job is not None and job["status"] == "error":
            extra.setdefault("error", job["error"])
        elif job is not None and job["status"] == "done":
            message = message or (job["progress"] if job["progress"] not in ("", "끝") else "분류를 마쳤어요")
    counts = {r["ref"]: r["n"] for r in con.execute(
        "SELECT ref, COUNT(*) AS n FROM trend_items WHERE src = 'paper' GROUP BY ref")}
    return render_template(
        "web/t_trends.html.j2", nav="passages", scope=scope, scopes=list(known.items()),
        scope_label=trends.scope_label(scope), st=T.stats(trends.scope_items(con, scope)), types=T.TYPES,
        key=imports.key_ready(), used=imports.month_usd(con), cap=imports.monthly_cap(), models=C.ready_models(),
        model=db.get_meta(con, "ai_model") or C.DEFAULT_MODEL, est_passage=K.EST_PASSAGE, est_paper=K.EST_PAPER,
        todo=len(trends.unclassified(con)), papers=trends.papers(con), counts=counts, groups=trends.groups(con),
        form=request.form if request.method == "POST" else {}, message=message, **extra), status


@bp.get("/trends")
@teacher_required
def trends_page():
    return _trends_page()


@bp.post("/trends/classify")
@teacher_required
def trends_classify():
    from ..ai import claude as C

    check_csrf()
    con = get_db()
    model = request.form.get("model", "")
    model = model if model in C.MODELS else C.DEFAULT_MODEL
    todo = trends.unclassified(con)
    if not todo:
        return _trends_page(message="분류할 지문이 없어요 (기출 지문은 모두 분류했어요)")
    try:
        trends.check_budget(con, trends.estimate_passages(len(todo), model))
    except trends.TrendProblem as e:
        return _trends_page(400, error=str(e))
    db.set_meta(con, "ai_model", model)
    jid = jobs.create(con, "trends-passages", title=f"기출 지문 {len(todo)}개 분류")

    def work(c, progress):
        res = trends.classify_passages(c, model, progress)
        progress(f"지문 {res['done']}개 분류" + (f" · 안 된 지문 {res['failed']}개" if res["failed"] else "")
                 + (" · " + " / ".join(res["messages"][:2]) if res["messages"] else ""))
        return None

    jobs.start(_paths(), jid, work, inline=_inline())
    return redirect(url_for("studio.job_page", jid=jid))


def _start_paper(con, pid: str):
    pr = trends.paper(con, pid)
    jid = jobs.create(con, "trends-paper", title=" · ".join(x for x in (pr["grp"], pr["exam"]) if x) if pr else "")
    trends.set_paper_job(con, pid, jid)
    data = _data()

    def work(c, progress):
        n = trends.classify_paper(c, data, pid, progress)
        progress(f"시험지에서 {n}문항을 분류했어요")
        return None

    jobs.start(_paths(), jid, work, inline=_inline())
    return redirect(url_for("studio.job_page", jid=jid))


@bp.post("/trends/paper")
@teacher_required
def trends_paper():
    check_csrf()
    con = get_db()
    f = request.files.get("pdf")
    try:
        pid = trends.add_paper(con, _data(), f.read(imports.MAX_PDF + 1) if f else b"",
                               grp=request.form.get("grp", ""), exam=request.form.get("exam", ""),
                               ym=request.form.get("ym", ""), model=request.form.get("model", ""))
    except trends.TrendProblem as e:
        return _trends_page(400, error=str(e))
    return _start_paper(con, pid)


@bp.post("/trends/paper/<pid>/retry")
@teacher_required
def trends_paper_retry(pid: str):
    from ..ai import claude as C

    check_csrf()
    con = get_db()
    row = trends.paper(con, pid) or abort(404)
    model = request.form.get("model", "")
    if model in C.MODELS:
        con.execute("UPDATE papers SET model = ? WHERE id = ?", (model, pid))
    try:
        trends.check_budget(con, 0.0)
    except trends.TrendProblem as e:
        return _trends_page(400, error=str(e))
    if row["status"] in ("queued", "running"):
        return redirect(url_for("studio.job_page", jid=row["job_id"]))
    return _start_paper(con, pid)


@bp.post("/trends/paper/<pid>/delete")
@teacher_required
def trends_paper_delete(pid: str):
    check_csrf()
    con = get_db()
    trends.paper(con, pid) or abort(404)
    trends.delete_paper(con, _data(), pid)
    return redirect(url_for("studio.trends_page"))


@bp.get("/trends/items")
@teacher_required
def trend_items_page(error: str | None = None):
    from .. import trends as T

    con = get_db()
    scope = request.values.get("scope") or "all"
    rows = trends.items(con)
    if scope in T.KINDS:
        rows = [r for r in rows if r["kind"] == scope]
    elif scope.startswith("grp:"):
        rows = [r for r in rows if r["grp"] == scope[4:]]
    names = {p["id"]: p["name"] for p in library.passages(con)}
    return render_template("web/t_trend_items.html.j2", nav="passages", rows=rows, scope=scope,
                           scope_label=trends.scope_label(scope), types=list(T.TYPES), grammar=T.GRAMMAR,
                           kinds=T.KINDS, names=names, error=error)


@bp.post("/trends/items/<int:tid>")
@teacher_required
def trend_item_edit(tid: int):
    check_csrf()
    con = get_db()
    trends.item(con, tid) or abort(404)
    f = request.form
    if f.get("delete") == "1":
        trends.delete_item(con, tid)
    else:
        try:
            trends.edit_item(con, tid, qtype=f.get("qtype", ""), grammar=f.getlist("grammar"),
                             grp=f.get("grp") if "grp" in f else None)
        except trends.TrendProblem as e:
            return trend_items_page(error=str(e)), 400
    return redirect(url_for("studio.trend_items_page", scope=f.get("scope") or "all") + f"#t{tid}")


@bp.post("/trends/practice")
@teacher_required
def trends_practice():
    check_csrf()
    con = get_db()
    scope = request.form.get("scope") or "all"
    try:
        n = int(request.form.get("n") or 10)
    except ValueError:
        n = 10
    name = " ".join(request.form.get("name", "").split())[:60] or f"{trends.scope_label(scope)} 경향 연습"
    seed = int(db.today_kst().replace("-", "")) % 10000
    try:
        made = trends.practice(con, _data(), scope, n, name, seed=seed, date=db.today_kst())
    except BuildError as e:
        return render_template("web/t_message.html.j2", nav="passages", title="연습 숙제를 만들지 못했어요",
                               message=str(e), back=url_for("studio.trends_page", scope=scope)), 400
    did = library.save_draft(con, "homework", None, made["title"], made["qset"], None, made["info"])
    return redirect(url_for("studio.draft_page", did=did))


# ---------------------------------------------------------------------------
# 노트북에서 수업 자료 (2.0.0.dev22) — 인쇄용 PDF · 수업 화면(판서) · 학생별 보충 · 학부모용 분석지
# ---------------------------------------------------------------------------
def _print_job(kind: str, title: str, spec: dict, set_id: str = "", meta: dict | None = None):
    """PDF 만들기 작업. 같은 내용의 작업이 만드는 중이면 그 작업으로, 같은 내용의 PDF가 이미 있으면 먼저 묻는다
    (선생님 2026-11-29: 중복 파일 — 알려 주고 고르게). 새로 만들면 예전 것은 목록에서 숨긴다."""
    con = get_db()
    meta = dict(meta or {})
    fp = printing.fingerprint(kind, spec)
    meta["fingerprint"] = fp
    meta.setdefault("source", printing.source_of(title, kind))
    meta.setdefault("category", printing.guess_category(kind, title))
    running = jobs.same_running(con, fp)
    if running is not None:
        return redirect(url_for("studio.job_page", jid=running["id"], same=1))
    dups = printing.duplicates(con, fp)
    if dups and request.form.get("again") != "1":
        alias = _aliases(con)
        return render_template("web/t_print_dup.html.j2", nav="passages", dups=dups, action=request.path,
                               fields=[(k, v) for k, vs in request.form.lists() for v in vs
                                       if k not in ("again", "csrf")],
                               name=lambda r: printing.nice_name(r, alias.get(r["student_id"], "")))
    eds = " · ".join(printing.EDITION_KO.get(e, e) for e in (spec.get("editions") or []))
    jid = jobs.create(con, "print", fingerprint=fp,
                      title=f"{printing.KIND_SHORT.get(kind, kind)} · {title}" + (f" ({eds})" if eds else ""))
    data = _data()

    def work(c, progress):
        printing.make(c, jid, data, kind, title, spec, progress, set_id, meta)
        return None

    jobs.start(_paths(), jid, work, inline=_inline())
    return redirect(url_for("studio.job_page", jid=jid))


def _aliases(con) -> dict:
    return {r["id"]: r["alias"] for r in con.execute("SELECT id, alias FROM students")}


def _unit_meta(row, u) -> dict:
    """단원으로 만든 PDF가 들어갈 자료함 — 단원에 정해 둔 학생 · 칸 (칸이 없으면 모의고사 / 교과서로 짐작)."""
    note = json.loads(row["body"]).get("note") or ""
    keys = row.keys()
    cat = (row["category"] if "category" in keys else "") or printing.guess_category("workbook", u.title, note)
    return {"student_id": row["student_id"] if "student_id" in keys else "", "category": cat, "source": u.title}


def _bank_save(qset):
    from .. import bank as B

    set_id, _, _ = B.save_set(qset, builder.bank_dir(_data()), db.today_kst())
    return B.load_set(builder.bank_dir(_data()), set_id)


def _title(default: str) -> str:
    return " ".join(request.form.get("title", "").split())[:60] or default


@bp.get("/print")
@teacher_required
def print_page():
    con = get_db()
    rows = _picker_rows(con, errors=True)
    pick = set(request.args.getlist("p"))
    return render_template("web/t_print.html.j2", nav="passages", rows=rows, problems=library.problems, pick=pick,
                           order=_order_ctx(request.args),
                           max_n=printing.MAX_PASSAGES, today=db.today_kst(), ready=printing.ready())


@bp.post("/print/naesin")
@teacher_required
def print_naesin():
    check_csrf()
    con = get_db()
    rows = [library.passage(con, pid) for pid in _ordered_pids(con, request.form, "pids")]
    rows = [r for r in rows if r is not None]
    title = _title(f"내신 자료 {db.today_kst()}")
    try:
        spec = printing.naesin_spec(rows, title, request.form.getlist("editions"))
        spec["keep_order"] = request.form.get("order") == "manual"
    except printing.PrintProblem as e:
        return render_template("web/t_message.html.j2", nav="passages", title="PDF를 만들 수 없어요", message=str(e),
                               back=url_for("studio.print_page")), 400
    return _print_job("naesin", title, spec)


@bp.post("/d/<did>/pdf")
@teacher_required
def draft_pdf(did: str):
    check_csrf()
    d = _draft_or_404(did)
    if d["kind"] != "homework":
        abort(400, "시험지 PDF는 숙제 초안만")
    title = _title(d["title"])
    try:
        per_page = int(request.form.get("per_page") or 1)
    except ValueError:
        per_page = 1
    try:
        spec = printing.set_spec(service.qset_of(d), title, request.form.getlist("editions"), per_page)
    except printing.PrintProblem as e:
        return render_template("web/t_message.html.j2", nav="passages", title="PDF를 만들 수 없어요", message=str(e),
                               back=url_for("studio.draft_page", did=did)), 400
    return _print_job("set", title, spec, service.qset_of(d).set_id)


NONE_BOX = "자료함을 정하지 않은 PDF"


@bp.get("/prints")
@teacher_required
def prints_page():
    """만든 PDF — 학생 자료함별로 (선생님 2026-11-29). ?s=학생ID · ?s=none(정하지 않음) · ?c=칸."""
    con = get_db()
    printing.sweep(con, _data())
    jid = request.args.get("job")
    job = jobs.get(con, jid) if jid else None
    new = printing.items(con, jid) if jid else []
    who = request.args.get("s", "")
    cat = request.args.get("c", "")
    cat = cat if cat in printing.CATEGORIES else ""
    ed = request.args.get("e", "")
    ed = ed if ed in printing.EDITIONS else ""          # 교사용(교사용 자료 DB) · 학생용(운영 DB)만 보기
    student = None if who in ("", "all") else ("" if who == "none" else who)
    rows = [r for r in printing.items(con, n=200, student=student, category=cat or None, edition=ed or None)
            if not jid or r["job_id"] != jid]
    alias = _aliases(con)
    studs = service.students(con)
    cnt = printing.counts(con)
    per = {s_["id"]: sum(n for (sid, _c), n in cnt.items() if sid == s_["id"]) for s_ in studs}
    groups = []
    if student is None:                       # 전체 — 학생별로 묶어서
        order = [s_["id"] for s_ in studs] + [""]
        for sid in order:
            g = [r for r in rows if r["student_id"] == sid]
            if g:
                groups.append((alias.get(sid, NONE_BOX) if sid else NONE_BOX, sid, g))
    else:
        groups.append((alias.get(student, NONE_BOX) if student else NONE_BOX, student, rows))
    return render_template("web/t_prints.html.j2", nav="passages", job=job, new=new, groups=groups,
                           kind_ko=printing.KIND_KO, ed_ko=printing.EDITION_KO, fromjson=json.loads,
                           students=studs, per=per, none_n=sum(n for (sid, _c), n in cnt.items() if not sid),
                           who=who or "all", cat=cat, cats=printing.CATEGORIES, copies=printing.copy_groups(con),
                           ed=ed, eds=printing.EDITIONS,
                           name=lambda r: printing.nice_name(r, alias.get(r["student_id"], "")))


@bp.get("/prints/<rid>.pdf")
@teacher_required
def print_file(rid: str):
    return _print_send(rid)


@bp.get("/prints/<rid>/file")
@teacher_required
def print_file_any(rid: str):
    """올린 자료(한글 · 워드 · 그림 등)도 같은 방식으로 — 이름은 자료 이름 규칙."""
    return _print_send(rid)


def _print_send(rid: str):
    from flask import send_file

    con = get_db()
    row = printing.get(con, rid) or abort(404)
    path = printing.path_of(_data(), row) or abort(404)
    alias = _aliases(con).get(row["student_id"], "")
    resp = send_file(path, mimetype=printing.mimetype_of(row), as_attachment=request.args.get("dl") == "1",
                     download_name=printing.download_name(row, alias), max_age=0)
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@bp.post("/prints/<rid>/file")
@teacher_required
def print_file_to(rid: str):
    """자료함 옮기기 — 학생 · 칸을 고른다 (학생을 정하면 30일 뒤에도 지우지 않음)."""
    check_csrf()
    con = get_db()
    printing.get(con, rid) or abort(404)
    sid = request.form.get("student_id", "")
    if sid and service.student(con, sid) is None:
        abort(400, "모르는 학생")
    printing.file_to(con, rid, sid, request.form.get("category", ""))
    return redirect(_safe_next(url_for("studio.prints_page")))


@bp.post("/prints/tidy")
@teacher_required
def prints_tidy():
    """같은 자료를 여러 번 만든 것 — 가장 새것만 두고 숨긴다 (파일은 그대로, 30일 규칙대로 지워짐)."""
    check_csrf()
    n = printing.hide_old_copies(get_db())
    return redirect(url_for("studio.prints_page", tidied=n))


@bp.post("/prints/<rid>/delete")
@teacher_required
def print_delete(rid: str):
    check_csrf()
    printing.delete(get_db(), _data(), rid)
    return redirect(_safe_next(url_for("studio.prints_page")))


def _safe_next(default: str) -> str:
    """돌아갈 화면 — 선생님 화면 안의 경로만 (다른 사이트로 넘기지 않게)."""
    nxt = request.form.get("next", "")
    return nxt if nxt.startswith("/t/") and "//" not in nxt and "\\" not in nxt else default


@bp.get("/p/<pid>/board")
@teacher_required
def board_page(pid: str):
    """수업 화면(판서) — 노트북 · 큰 화면에서 문장마다 넘기며 설명."""
    from ..render import form as form_html
    from ..render import rich as rich_html

    row = _passage_or_404(pid)
    p = library.loaded(row).passage
    data = {"sents": [{"ko": str(rich_html(ko))} for _en, ko in p.sents],
            "points": [{"kind": pt.kind, "s": pt.s, "target": pt.target, "form": str(form_html(pt.form)),
                        "why": str(rich_html(pt.why))} for pt in p.points]}
    return render_template("web/t_board.html.j2", nav="passages", row=row, p=p, data=data)


@bp.post("/s/<sid>/supplement")
@teacher_required
def report_supplement(sid: str):
    """학생별 보충 자료지 — 기출 경향 × 이 학생의 정답률 → 종이 시험지 (학생용 · 교사용)."""
    check_csrf()
    con = get_db()
    service.student(con, sid) or abort(404)
    f = request.form
    scope = f.get("scope") or "all"
    try:
        n = max(3, min(30, int(f.get("n") or 10)))
    except ValueError:
        n = 10
    seed = int(db.today_kst().replace("-", "")) % 10000
    try:
        qset, rows, notes = trends.supplement(con, sid, scope, n, write=f.get("write") == "1", seed=seed)
        qset = _bank_save(qset)                       # 종이 답을 나중에 넣을 수 있게 문항 은행에
        spec = printing.set_spec(qset, qset.name, ["student", "teacher"])
    except (BuildError, printing.PrintProblem) as e:
        return render_template("web/t_message.html.j2", nav="students", title="보충 자료지를 만들 수 없어요",
                               message=str(e), back=url_for("studio.report_page", sid=sid)), 400
    return _print_job("supplement", qset.name, spec, qset.set_id, {"student_id": sid, "category": "class"})


@bp.post("/s/<sid>/report.pdf")
@teacher_required
def report_pdf(sid: str):
    check_csrf()
    con = get_db()
    s = service.student(con, sid) or abort(404)
    rep, _ = reports.student_report(con, sid, with_suggestion=False)
    if not rep.sessions:
        abort(400, "아직 끝낸 과제가 없어요")
    kind = "parent" if request.form.get("kind") == "parent" else "report"
    title = f"{s['alias']} {'학습 결과 분석' if kind == 'parent' else '학습 리포트'} {db.today_kst()}"
    spec = {"kind": kind, "title": title, "report": printing.report_dict(rep), "date": db.today_kst()}
    if kind == "parent":                                   # 이름 · 의견은 이 PDF에만 (DB에 남기지 않음, 하루 뒤 지움)
        spec.update(name=printing.clean_text(request.form.get("name", ""), 20),
                    note=printing.clean_text(request.form.get("note", ""), 1200),
                    plan=printing.clean_text(request.form.get("plan", ""), 800))
        title = f"{s['alias']} 학습 결과 분석 {db.today_kst()}"
    src = f"{'학습 결과 분석' if kind == 'parent' else '학습 리포트'} {db.today_kst()}"
    return _print_job(kind, title, spec, meta={"student_id": sid, "category": "class", "source": src})


# ---------------------------------------------------------------------------
# 단원 워크북 (2.0.0.dev23) — 교과서 · 부교재 한 과를 본문 없이: 올리기 → 확인(★) → PDF · 온라인 숙제
# ---------------------------------------------------------------------------
def _units_page(status: int = 200, **extra):
    con = get_db()
    return render_template("web/t_units.html.j2", nav="passages", rows=units.items(con), problems=units.problems,
                           batch_kinds=BATCH_KINDS, **extra), status


@bp.get("/units")
@teacher_required
def units_page():
    return _units_page()


@bp.post("/units")
@teacher_required
def units_upload():
    check_csrf()
    con = get_db()
    items = _upload_items()
    if not items:
        return _units_page(400, error="단원 JSON 파일을 고르거나 붙여 넣어 주세요")
    results = []
    for name, text in items:
        if not text:
            results.append({"name": name, "ok": False, "error": "파일이 비었거나 너무 커요"})
            continue
        try:
            row, created = units.save(con, name, text)
        except units.UnitProblem as e:
            results.append({"name": name, "ok": False, "error": str(e)})
            continue
        results.append({"name": row["name"], "ok": True, "id": row["id"], "title": row["title"], "created": created,
                        "errors": len(units.errors(row))})
    if len(results) == 1 and results[0]["ok"]:
        return redirect(url_for("studio.unit_page", uid=results[0]["id"], saved=1))
    return _units_page(200 if all(r["ok"] for r in results) else 400, results=results)


def _unit_or_404(uid: str):
    row = units.get(get_db(), uid)
    if row is None:
        abort(404)
    return row


@bp.get("/u/<uid>")
@teacher_required
def unit_page(uid: str):
    row = _unit_or_404(uid)
    u = units.unit(row)
    probs = units.problems(row)
    con = get_db()
    return render_template("web/t_unit.html.j2", nav="passages", row=row, u=u, problems=probs, batch_kinds=BATCH_KINDS,
                           errs=[p for p in probs if p["severity"] == "error"], why=units.ready(row),
                           saved=request.args.get("saved"), ready=printing.ready(), today=db.today_kst(),
                           students=service.students(con), cats=printing.CATEGORIES, owner=_unit_meta(row, u),
                           owner_saved=request.args.get("owner"))


@bp.post("/u/<uid>/owner")
@teacher_required
def unit_owner(uid: str):
    """이 단원으로 만든 PDF가 들어갈 학생 자료함 · 칸 — '이미 만든 PDF도 옮기기'를 고르면 같은 출처의 PDF도."""
    check_csrf()
    con = get_db()
    row = _unit_or_404(uid)
    sid = request.form.get("student_id", "")
    if sid and service.student(con, sid) is None:
        abort(400, "모르는 학생")
    cat = request.form.get("category", "")
    cat = cat if cat in printing.CATEGORIES else ""
    con.execute("UPDATE units SET student_id = ?, category = ? WHERE id = ?", (sid, cat, uid))
    if request.form.get("move") == "1":
        u = units.unit(row)
        for r in con.execute("SELECT id FROM all_prints WHERE kind IN ('workbook', 'analysis') AND (source = ? OR "
                             "title IN (?, ?))", (u.title, f"{u.title} 워크북", f"{u.title} 지문 분석 (수업용)")):
            printing.file_to(con, r["id"], sid, cat or printing.guess_category(
                "workbook", u.title, json.loads(row["body"]).get("note") or ""))
    return redirect(url_for("studio.unit_page", uid=uid, owner=1))


def _textbook_form(status: int = 200, **extra):
    from ..ai import claude as C
    from ..ai import textbook as TB

    con = get_db()
    return render_template("web/t_textbook.html.j2", nav="passages", key=imports.key_ready(),
                           used=imports.month_usd(con), cap=imports.monthly_cap(), models=C.ready_models(),
                           est_read=TB.EST_READ, est_write=TB.EST_WRITE,
                           model=db.get_meta(con, "ai_model") or C.DEFAULT_MODEL, form=request.form,
                           max_files=TB.MAX_FILES, **extra), status


@bp.get("/textbook")
@teacher_required
def textbook_page():
    return _textbook_form()


def _start_textbook(con, work, label: str):
    return redirect(url_for("studio.job_page", jid=_textbook_job(con, work, label)))


def _textbook_job(con, work, label: str) -> str:
    jid = jobs.create(con, "textbook", title=label)

    def run(c, progress):
        uid = work(c, progress)
        progress(f"{label}를 만들었어요|{uid}")
        return None

    jobs.start(_paths(), jid, run, inline=_inline())
    return jid


def textbook_from_api(con, files: list[tuple[str, bytes]], *, name: str, book: str, model: str, write: bool) -> str:
    """PC(자동 업로더)에서 온 교과서 PDF → 단원 만들기 작업 ID. 웹 화면의 [올리고 만들기]와 같은 검사 · 예산."""
    from ..ai import claude as C

    model = model if model in C.MODELS else C.DEFAULT_MODEL
    name = " ".join((name or "").split())[:60]
    book = " ".join((book or "").split())[:60]
    if not name:
        raise units.UnitProblem("단원 이름을 적어 주세요 (예: 영어II 3과)")
    files = units.check_files([raw for _, raw in files])
    trends.check_budget(con, units.estimate(model, write) * max(1, sum(1 for k, _ in files if k == "application/pdf")))
    return _textbook_job(con, lambda c, progress: units.from_textbook(
        c, files, name=name, book=book, model=model, write=write, progress=progress), name)


@bp.post("/textbook")
@teacher_required
def textbook_upload():
    """교과서 사진 · PDF → 단원 (본문 + 선택 풀이) — 서버가 글자를 뽑아 단원 JSON을 만든다."""
    from ..ai import claude as C

    check_csrf()
    con = get_db()
    f = request.form
    model = f.get("model", "")
    model = model if model in C.MODELS else C.DEFAULT_MODEL
    write = f.get("write") == "1"
    name = " ".join(f.get("name", "").split())[:60]
    try:
        files = units.check_files([x.read(units.TB.MAX_BYTES + 1) for x in request.files.getlist("files")])
        if not name:
            raise units.UnitProblem("단원 이름을 적어 주세요 (예: 영어II 3과)")
        trends.check_budget(con, units.estimate(model, write))
    except (units.UnitProblem, trends.TrendProblem) as e:
        return _textbook_form(400, error=str(e))
    db.set_meta(con, "ai_model", model)
    book = " ".join(f.get("book", "").split())[:60]
    return _start_textbook(con, lambda c, progress: units.from_textbook(
        c, files, name=name, book=book, model=model, write=write, progress=progress), name)


@bp.post("/u/<uid>/solutions")
@teacher_required
def unit_solutions(uid: str):
    """본문만 있는 단원에 풀이(구문 분석 · 어법 · 어휘 …)를 Claude로 쓴다 — 본문 · 해석은 그대로, 확인(★)은 풀린다."""
    from ..ai import claude as C

    check_csrf()
    con = get_db()
    row = _unit_or_404(uid)
    model = request.form.get("model", "")
    model = model if model in C.MODELS else C.DEFAULT_MODEL
    try:
        trends.check_budget(con, units.TB.EST_WRITE.get(model, 1.2))
    except trends.TrendProblem as e:
        return _unit_refuse(uid, str(e))
    db.set_meta(con, "ai_model", model)
    return _start_textbook(con, lambda c, progress: units.write_solutions(c, uid, model, progress), row["title"])


@bp.get("/u/<uid>.json")
@teacher_required
def unit_json(uid: str):
    row = _unit_or_404(uid)
    body = json.dumps(json.loads(row["body"]), ensure_ascii=False, indent=1)
    return Response(body, mimetype="application/json",
                    headers={"Content-Disposition": _attachment(f"{row['name']}.json")})


@bp.post("/u/<uid>/confirm")
@teacher_required
def unit_confirm(uid: str):
    check_csrf()
    _unit_or_404(uid)
    units.confirm(get_db(), uid)
    if request.form.get("then") == "analysis":            # 확인하고 바로 지문 분석지 (모의고사 · 교과서)
        return _unit_analysis(uid)
    if request.form.get("then") == "batch":               # 확인하고 고른 자료를 한꺼번에 (dev42)
        bid = start_unit_batch(get_db(), [uid], request.form.getlist("kinds") or BATCH_DEFAULT,
                               request.form.get("model", ""), data=_data(), paths=_paths(), inline=_inline(),
                               today=db.today_kst())
        return redirect(url_for("studio.batch_page", bid=bid))
    return redirect(url_for("studio.unit_page", uid=uid))


@bp.post("/u/<uid>/para")
@teacher_required
def unit_para(uid: str):
    """섹션의 문단 시작 번호 저장 — 지문 분석지 · 지문으로 올린 자료에서 문단을 나눠 보여 준다."""
    check_csrf()
    _unit_or_404(uid)
    nums = [int(x) for x in re.findall(r"\d+", request.form.get("para", ""))]
    try:
        units.set_para(get_db(), uid, request.form.get("key", ""), nums)
    except units.UnitProblem as e:
        return _unit_refuse(uid, str(e))
    return redirect(url_for("studio.unit_page", uid=uid, saved=1))


@bp.post("/u/<uid>/split")
@teacher_required
def unit_split(uid: str):
    """섹션을 둘로 (교과서 소제목대로) — 그 섹션의 요약 풀이는 비워지고 확인(★)이 풀린다."""
    check_csrf()
    _unit_or_404(uid)
    try:
        at = int(request.form.get("at") or 0)
        units.split_section(get_db(), uid, request.form.get("key", ""), at, request.form.get("title", ""))
    except (units.UnitProblem, ValueError) as e:
        return _unit_refuse(uid, str(e) if isinstance(e, units.UnitProblem) else "나눌 문장 번호를 적어 주세요")
    return redirect(url_for("studio.unit_page", uid=uid, saved=1))


@bp.post("/u/<uid>/delete")
@teacher_required
def unit_delete(uid: str):
    check_csrf()
    _unit_or_404(uid)
    units.delete(get_db(), uid)
    return redirect(url_for("studio.units_page"))


def _unit_refuse(uid: str, why: str):
    return render_template("web/t_message.html.j2", nav="passages", title="만들 수 없어요", message=why,
                           back=url_for("studio.unit_page", uid=uid)), 400


@bp.post("/u/<uid>/pdf")
@teacher_required
def unit_pdf(uid: str):
    check_csrf()
    row = _unit_or_404(uid)
    why = units.ready(row)
    if why:
        return _unit_refuse(uid, why)
    u = units.unit(row)
    title = _title(f"{u.title} 워크북")
    try:
        spec = printing.workbook_spec(u, title, request.form.getlist("editions"))
    except printing.PrintProblem as e:
        return _unit_refuse(uid, str(e))
    qset = units.paper_set(row, _data(), db.today_kst())          # 종이 답을 나중에 넣을 세트
    return _print_job("workbook", title, spec, qset.set_id if qset else "", _unit_meta(row, u))


@bp.post("/u/<uid>/analysis")
@teacher_required
def unit_analysis(uid: str):
    """지문 분석 수업용 판 — 교과서 본문 · 해석 · 밑줄(어법 선택 번호) · 구문 분석. 본문이 없는 섹션이 있으면 안내."""
    check_csrf()
    return _unit_analysis(uid)


def _unit_analysis(uid: str):
    row = _unit_or_404(uid)
    why = units.ready(row)
    if why:
        return _unit_refuse(uid, why)
    u = units.unit(row)
    gap = [s.key for s in u.sections if len(s.text) != s.sents]
    if gap:
        return _unit_refuse(uid, "본문이 없는 섹션이 있어요: " + ", ".join(gap) + " — 본문을 먼저 넣어 주세요")
    return _print_job("analysis", _title(f"{u.title} 지문 분석 (수업용)"),
                      printing.analysis_spec(u, _title(f"{u.title} 지문 분석 (수업용)")), meta=_unit_meta(row, u))


@bp.post("/u/<uid>/passages")
@teacher_required
def unit_passages(uid: str):
    """섹션마다 지문으로 — 만들기의 지문 목록에 올라가 변형 문제 · 설명 영상을 만들 수 있다 (수업용 restricted)."""
    check_csrf()
    con = get_db()
    row = _unit_or_404(uid)
    try:
        items = units.to_passages(row)
    except units.UnitProblem as e:
        return _unit_refuse(uid, str(e))
    results = _save_items(con, items, fresh=True)
    return render_template("web/t_passages.html.j2", nav="passages", rows=library.passages(con),
                           drafts=library.drafts(con, 10), results=results, problems=library.problems,
                           info=library.draft_info, make=MAKE, groups=_source_groups(con)), \
        200 if all(r["ok"] for r in results) else 400


def _start_author(con, pids: list[str], model: str):
    names = [r["name"] for r in (library.passage(con, p) for p in pids[:3]) if r]
    more = f" 외 {len(pids) - 3}개" if len(pids) > 3 else ""
    jid = jobs.create(con, "textbook-author", title=" · ".join(names) + more)

    def run(c, progress):
        last, notes = units.author_passages(c, pids, model, progress)
        progress(("다 썼어요" + (" — " + " / ".join(notes)[:150] if notes else "")) + f"|{last}")
        return None

    jobs.start(_paths(), jid, run, inline=_inline())
    return redirect(url_for("studio.job_page", jid=jid))


def _author_model(con) -> str:
    from ..ai import claude as C

    model = request.form.get("model", "")
    return model if model in C.MODELS else (db.get_meta(con, "ai_model") or C.DEFAULT_MODEL)


@bp.post("/p/<pid>/author")
@teacher_required
def passage_author(pid: str):
    """교과서 지문 → 출제 포인트 · 요지 · 변형 데이터 · 스토리보드 (Claude) — 영상 · 변형 숙제를 만들 수 있게."""
    check_csrf()
    con = get_db()
    row = _passage_or_404(pid)
    if json.loads(row["body"]).get("type") != "교과서":
        abort(400, "교과서 지문만")
    try:
        trends.check_budget(con, 0.03 * 1)
    except trends.TrendProblem as e:
        return render_template("web/t_message.html.j2", nav="passages", title="쓸 수 없어요", message=str(e),
                               back=url_for("studio.passage_page", pid=pid)), 400
    return _start_author(con, [pid], _author_model(con))


@bp.post("/u/<uid>/author")
@teacher_required
def unit_author(uid: str):
    """단원 → 섹션마다 지문으로 올리고 → Claude가 영상 · 변형용 데이터까지 (확인 ★한 단원만)."""
    check_csrf()
    con = get_db()
    row = _unit_or_404(uid)
    if not row["confirmed_at"]:
        return _unit_refuse(uid, "본문 · 해석을 대조하고 [확인했어요 ★]를 먼저 눌러 주세요 "
                                 "— 틀린 본문에 돈을 쓰지 않게")
    try:
        items = units.to_passages(row)
        trends.check_budget(con, 0.03 * len(items))
    except (units.UnitProblem, trends.TrendProblem) as e:
        return _unit_refuse(uid, str(e))
    results = _save_items(con, items)
    bad = [r for r in results if not r["ok"]]
    if bad:
        return _unit_refuse(uid, "지문으로 올리지 못했어요: " + " / ".join(r["error"] for r in bad)[:400])
    return _start_author(con, [r["id"] for r in results], _author_model(con))


@bp.post("/u/<uid>/homework")
@teacher_required
def unit_homework(uid: str):
    check_csrf()
    con = get_db()
    row = _unit_or_404(uid)
    u = units.unit(row)
    name = _title(f"{u.title} 확인 숙제")
    try:
        made = units.homework(row, _data(), name, seed=int(db.today_kst().replace("-", "")) % 10000,
                              date=db.today_kst())
    except BuildError as e:
        return _unit_refuse(uid, str(e))
    did = library.save_draft(con, "homework", None, made["title"], made["qset"], None, made["info"])
    return redirect(url_for("studio.draft_page", did=did))


# ---------------------------------------------------------------------------
# 종이 답 입력 (2.0.0.dev23) — 종이로 푼 것을 넣으면 서버가 채점 → 리포트 · 학부모 분석지
# ---------------------------------------------------------------------------
PAPER_TYPES = [t for t in trends.T.TYPES if t != "기타"] + ["기타"]


def _bank_sets(n: int = 40):
    from .. import bank as B

    sets = B.list_sets(builder.bank_dir(_data()))
    sets.sort(key=lambda q: (q.date or "", q.set_id), reverse=True)
    return sets[:n]


@bp.get("/s/<sid>/paper")
@teacher_required
def paper_page(sid: str):
    con = get_db()
    s = service.student(con, sid) or abort(404)
    try:
        n = max(1, min(40, int(request.args.get("n") or 0)))
    except ValueError:
        n = 0
    printed = {r["set_id"] for r in con.execute("SELECT DISTINCT set_id FROM all_prints WHERE set_id != ''")}
    return render_template("web/t_paper.html.j2", nav="students", s=s, sets=_bank_sets(), printed=printed,
                           records=service.paper_records(con, sid), n=n if request.args.get("n") else 0,
                           types=PAPER_TYPES, today=db.today_kst(), circled=("①", "②", "③", "④", "⑤"))


def _parse_answers(qset, f) -> dict[int, object]:
    out: dict[int, object] = {}
    for i, q in enumerate(qset.questions):
        if q.choice_style == "write" or q.answer is None:
            sc, mx = f.get(f"w{i}_s", "").strip(), f.get(f"w{i}_m", "").strip()
            if sc == "":
                continue
            try:
                out[i] = [float(sc), float(mx or 1)]
            except ValueError:
                raise ServiceError(f"{i + 1}번 점수는 숫자로") from None
        else:
            v = f.get(f"a{i}", "")
            if v.isdigit():
                out[i] = int(v)
    return out


@bp.get("/s/<sid>/paper/<set_id>")
@teacher_required
def paper_entry(sid: str, set_id: str, error: str | None = None):
    from .. import bank as B

    con = get_db()
    s = service.student(con, sid) or abort(404)
    try:
        qset = B.load_set(builder.bank_dir(_data()), set_id)
    except B.BankError:
        abort(404)
    return render_template("web/t_paper_entry.html.j2", nav="students", s=s, qset=qset, today=db.today_kst(),
                           error=error, form=request.form, circled=("①", "②", "③", "④", "⑤")), (400 if error else 200)


@bp.post("/s/<sid>/paper/<set_id>")
@teacher_required
def paper_save(sid: str, set_id: str):
    from .. import bank as B

    check_csrf()
    con = get_db()
    service.student(con, sid) or abort(404)
    try:
        qset = B.load_set(builder.bank_dir(_data()), set_id)
    except B.BankError:
        abort(404)
    f = request.form
    try:
        service.record_paper(con, qset, sid, _parse_answers(qset, f), f.get("title", "") or qset.name,
                             f.get("date", "") or db.today_kst())
    except ServiceError as e:
        return paper_entry(sid, set_id, error=str(e))
    return redirect(url_for("studio.report_page", sid=sid, paper=1))


@bp.post("/s/<sid>/paper-custom")
@teacher_required
def paper_custom(sid: str):
    """직접 만든 시험(정답표 + 유형) — 세트를 문항 은행에 만들고 이 학생의 답을 바로 넣는다."""
    from ..variants.model import Question, QuestionSet, Solution, question_id

    check_csrf()
    con = get_db()
    service.student(con, sid) or abort(404)
    f = request.form
    title = " ".join(f.get("title", "").split())[:50] or f"종이 시험 {db.today_kst()}"
    try:
        n = max(1, min(40, int(f.get("n") or 0)))
    except ValueError:
        abort(400)
    qs, answers = [], {}
    circ = ("①", "②", "③", "④", "⑤")
    try:
        for i in range(n):
            qtype = f.get(f"t{i}", "") if f.get(f"t{i}", "") in PAPER_TYPES else "기타"
            key = f.get(f"k{i}", "")
            if key == "w":                                            # 서술형 — 만점 · 학생 점수
                mx = float(f.get(f"m{i}") or 1)
                q = Question(vtype="paper", type_label=qtype, stem=f"{i + 1}번 (서술형)", body=[], choice_style="write",
                             write_rows=max(1, int(mx)), answer=None, solution=Solution(answer_text=f"만점 {mx:g}"),
                             source=title)
                sc = f.get(f"s{i}", "").strip()
                if sc:
                    answers[i] = [float(sc), mx]
            elif key.isdigit() and 0 <= int(key) <= 4:
                q = Question(vtype="paper", type_label=qtype, stem=f"{i + 1}번", body=[], choice_style="inline",
                             choices=list(circ), answer=int(key), solution=Solution(answer_text=circ[int(key)]),
                             source=title)
                a = f.get(f"a{i}", "")
                if a.isdigit():
                    answers[i] = int(a)
            else:
                raise ServiceError(f"{i + 1}번 정답을 골라 주세요")
            q.no = i + 1
            q.qid = question_id(q)
            qs.append(q)
        qset = _bank_save(QuestionSet(name=title, seed=1, questions=qs))
        service.record_paper(con, qset, sid, answers, title, f.get("date", "") or db.today_kst())
    except (ServiceError, ValueError) as e:
        return render_template("web/t_message.html.j2", nav="students", title="종이 답을 넣지 못했어요",
                               message=str(e), back=url_for("studio.paper_page", sid=sid, n=n)), 400
    return redirect(url_for("studio.report_page", sid=sid, paper=1))


@bp.post("/s/<sid>/paper-delete/<aid>")
@teacher_required
def paper_delete(sid: str, aid: str):
    check_csrf()
    try:
        service.delete_paper(get_db(), aid)
    except ServiceError:
        abort(404)
    return redirect(url_for("studio.paper_page", sid=sid))


# ---------------------------------------------------------------------------
# PC 명령용 API (Bearer 선생님 키 — teacher.api의 인증을 그대로)
# ---------------------------------------------------------------------------
@api.post("/passages")
def api_passages():
    p = request.get_json(silent=True) or {}
    items = p.get("items") or [p]
    results = _save_items(get_db(), [(str(i.get("name", "")), str(i.get("text", ""))) for i in items])
    return jsonify(results=results), (200 if all(r["ok"] for r in results) else 400)


@api.put("/voices")
def api_voices():
    from pydantic import ValidationError

    from ..video.voices import VoiceSettings

    p = request.get_json(silent=True) or {}
    try:
        vs = VoiceSettings.model_validate(p.get("settings") or {})
    except ValidationError as e:
        return jsonify(error=f"목소리 설정을 읽지 못함: {str(e)[:300]}"), 400
    voicectl.save(_data(), vs)
    return jsonify(ok=True, engine=vs.engine, roles=[r["name"] for r in voicectl.roles(vs) if r["voice"]])


def links() -> dict:
    """대시보드에서 쓰는 주소 (템플릿용)."""
    return {"passages": url_for("studio.passages_page"), "voices": url_for("studio.voices_page"),
            "home": public_url("/")}


# ---------------------------------------------------------------------------
# 학교별 내신 기출 저장소 (2.0.0.dev24) — 학교마다 출제 스타일이 달라 시험지 · 경향 · 메모를 학교 단위로
# ---------------------------------------------------------------------------
def _school_or_404(sid: str):
    return schools.get(get_db(), sid) or abort(404)


def _schools_page(status: int = 200, **extra):
    con = get_db()
    return render_template("web/t_schools.html.j2", nav="more", rows=schools.items(con), **extra), status


@bp.get("/schools")
@teacher_required
def schools_page():
    return _schools_page()


@bp.post("/schools")
@teacher_required
def schools_add():
    check_csrf()
    con = get_db()
    try:
        row = schools.create(con, request.form.get("name", ""))
    except schools.SchoolProblem as e:
        return _schools_page(400, error=str(e))
    return redirect(url_for("studio.school_page", sid=row["id"]))


def _school_page(sid: str, status: int = 200, **extra):
    from ..ai import classify as K
    from ..ai import claude as C

    con = get_db()
    row = _school_or_404(sid)
    counts = {r["ref"]: r["n"] for r in con.execute(
        "SELECT ref, COUNT(*) AS n FROM trend_items WHERE src = 'paper' GROUP BY ref")}
    return render_template(
        "web/t_school.html.j2", nav="more", sc=row, style=schools.style(con, row),
        students=schools.students_of(con, sid),
        papers=schools.papers_of(con, row), counts=counts, scope=schools.scope(row), key=imports.key_ready(),
        used=imports.month_usd(con), cap=imports.monthly_cap(), models=C.ready_models(),
        model=db.get_meta(con, "ai_model") or C.DEFAULT_MODEL, est_paper=K.EST_PAPER, **extra), status


@bp.get("/school/<sid>")
@teacher_required
def school_page(sid: str):
    return _school_page(sid)


@bp.post("/school/<sid>")
@teacher_required
def school_edit(sid: str):
    check_csrf()
    con = get_db()
    _school_or_404(sid)
    f = request.form
    try:
        schools.update(con, sid, name=f.get("name"), note=f.get("note"))
    except schools.SchoolProblem as e:
        return _school_page(sid, 400, error=str(e))
    return redirect(url_for("studio.school_page", sid=sid, saved=1))


@bp.post("/school/<sid>/delete")
@teacher_required
def school_delete(sid: str):
    check_csrf()
    row = _school_or_404(sid)
    if request.form.get("confirm_name", "").strip() != row["name"]:
        return _school_page(sid, 400, error="확인용 학교 이름이 맞지 않아요")
    schools.delete(get_db(), sid)
    return redirect(url_for("studio.schools_page"))


@bp.post("/school/<sid>/paper")
@teacher_required
def school_paper(sid: str):
    """이 학교의 시험지 올리기 — 학교 이름이 묶음 이름이 된다."""
    check_csrf()
    con = get_db()
    row = _school_or_404(sid)
    f = request.files.get("pdf")
    try:
        pid = trends.add_paper(con, _data(), f.read(imports.MAX_PDF + 1) if f else b"", grp=row["name"],
                               exam=request.form.get("exam", ""), ym=request.form.get("ym", ""),
                               model=request.form.get("model", ""))
    except trends.TrendProblem as e:
        return _school_page(sid, 400, error=str(e))
    return _start_paper(con, pid)


# ---------------------------------------------------------------------------
# 유형 × 난이도 변형 문제 (2.0.0.dev25, ai/craft.py) — 선생님: 시험 전후로 많이 풀리기, 문제 수는 직접
# ---------------------------------------------------------------------------
from ..ai.craft import CELLS as CRAFT_CELLS  # noqa: E402

CRAFT_PRESETS = {
    "all1": {c: 1 for c in CRAFT_CELLS},
    "exam": {"title:고등(하)": 1, "topic:고등(하)": 1, "gist:고등(하)": 1, "blank:구 빈칸": 1, "summary:고등(하)": 1,
             "irrelevant:고등(하)": 1, "grammar:밑줄": 1, "vocab:밑줄": 1, "etc:순서": 1, "etc:삽입": 1},
    "hard": {"title:고등(상)": 1, "gist:고등(상)": 1, "blank:절 빈칸": 2, "summary:고등(상)": 1,
             "irrelevant:고등(상)": 1, "grammar:밑줄": 1, "grammar:양자택일": 1, "vocab:밑줄": 1,
             "etc:함축의미": 1, "etc:순서": 1, "etc:삽입": 1},
}


def _order_ctx(f) -> dict:
    """'내가 정한 순서'로 고른 경우 — {"manual": True, "pids": [...], "titles": {...}}
    (화면에 순서를 보여 주고 다음 단계로 넘긴다)."""
    pids = [p for p in (f.getlist("porder") or (f.getlist("p") if f.get("order") == "manual" else [])) if p]
    if f.get("order") != "manual" or not pids:
        return {"manual": False, "pids": [], "titles": {}}
    con = get_db()
    titles = {p: (library.passage(con, p) or {"title": "?"})["title"] for p in pids}
    return {"manual": True, "pids": list(dict.fromkeys(pids)), "titles": titles}


def _ordered_pids(con, f, field: str = "pid") -> list[str]:
    """POST 받은 지문들 → 순서: '내가 정한 순서'(order=manual + porder)면 그 순서, 아니면 낮은 번호부터."""
    checked = [p for p in dict.fromkeys(f.getlist(field)) if library.passage(con, p)]
    if f.get("order") == "manual":
        first = [p for p in dict.fromkeys(f.getlist("porder")) if p in checked]
        return first + [p for p in checked if p not in first]
    return _sorted_pids(con, checked)


def _sorted_pids(con, pids: list[str]) -> list[str]:
    """고른 지문 ID → 있는 것만, 낮은 번호부터 (ordering.py)."""
    from ..ordering import sort_passages

    rows = []
    for pid in dict.fromkeys(pids):
        row = library.passage(con, pid)
        if row is not None:
            try:
                rows.append((pid, library.loaded(row).passage))
            except Exception:  # noqa: BLE001 — 읽히지 않는 지문은 뺀다
                continue
    return [pid for pid, _ in sort_passages(rows, key=lambda x: x[1])]


def _picker_rows(con, errors: bool = False) -> list:
    """고르는 화면의 지문 목록 — 낮은 번호부터 (errors=False면 검사 오류가 없는 것만)."""
    from ..ordering import order_key

    out = []
    for r in library.passages(con):
        if not errors and any(x["severity"] == "error" for x in library.problems(r)):
            continue
        try:
            out.append((order_key(library.loaded(library.passage(con, r["id"])).passage), r))
        except Exception:  # noqa: BLE001
            continue
    return [r for _, r in sorted(out, key=lambda x: x[0])]


def _craft_source(row) -> str:
    if row["license"] == "original":
        return "자작"
    return "교과서" if (row["title"] or "").startswith("교과서") else "모의고사 · 기출"


def _craft_page(status: int = 200, **extra):
    from ..ai import claude as C
    from ..ai import craft as K

    con = get_db()
    rows = _picker_rows(con)
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(_craft_source(r), []).append(r)
    f = request.form if request.method == "POST" else request.args
    preset = CRAFT_PRESETS.get(request.args.get("preset", ""), {})
    counts = {c: (int(f.get("c:" + c) or 0) if (f.get("c:" + c) or "").isdigit() else preset.get(c, 0))
              for c in K.CELLS}
    picked = set(f.getlist("pid")) or set(request.args.getlist("p"))
    return render_template("web/t_craft.html.j2", nav="passages", groups=groups, groups_k=K.GROUPS, counts=counts,
                           order=_order_ctx(f),
                           picked=picked, key=imports.key_ready(), used=imports.month_usd(con),
                           cap=imports.monthly_cap(), models=C.ready_models(), est=K.EST_Q, max_total=K.MAX_TOTAL,
                           model=db.get_meta(con, "ai_model") or C.DEFAULT_MODEL, presets=CRAFT_PRESETS,
                           hard_pcts=K.HARD_PCTS, hard_pct=int(db.get_meta(con, "craft_hard_pct") or 20),
                           **extra), status


@bp.get("/craft")
@teacher_required
def craft_page():
    return _craft_page()


@bp.post("/craft")
@teacher_required
def craft_start():
    from ..ai import claude as C
    from ..ai import craft as K
    from ..variants.model import QuestionSet, Skipped

    check_csrf()
    con = get_db()
    f = request.form
    pids = _ordered_pids(con, f)
    counts = {c: max(0, min(10, int(f.get("c:" + c) or 0))) for c in K.CELLS if (f.get("c:" + c) or "0").isdigit()}
    want = K.expand(counts)
    exam = f.get("layout") == "exam"          # 실전 시험지형: 칸의 숫자 = 시험지 전체 문항 수 (dev57)
    total = len(want) if exam else len(want) * len(pids)
    model = f.get("model", "")
    model = model if model in C.MODELS else C.DEFAULT_MODEL
    if not pids:
        return _craft_page(400, error="지문을 하나 이상 골라 주세요")
    if not want:
        return _craft_page(400, error="만들 문항 수를 한 칸 이상 적어 주세요")
    if total > K.MAX_TOTAL:
        return _craft_page(400, error=f"한 번에 {K.MAX_TOTAL}문항까지예요 "
                                      f"(지금 지문 {len(pids)}개 × {len(want)}문항 = {total}) — "
                                      "나눠서 만들어 주세요")
    if exam and len(want) < len(pids):
        return _craft_page(400, error=f"실전 시험지형은 지문마다 한 문항 이상 — 칸 합({len(want)})을 "
                                      f"지문 수({len(pids)}) 이상으로 적어 주세요")
    try:
        trends.check_budget(con, K.estimate(total, model))
    except trends.TrendProblem as e:
        return _craft_page(400, error=str(e))
    db.set_meta(con, "ai_model", model)
    try:
        hard_pct = int(f.get("hard_pct") or (100 if f.get("hard") == "1" else 0))
    except ValueError:
        hard_pct = 0
    hard_pct = hard_pct if hard_pct in K.HARD_PCTS else 0
    db.set_meta(con, "craft_hard_pct", str(hard_pct))
    name = " ".join(f.get("name", "").split())[:60] or f"변형 문제 {total}문항"
    if hard_pct and "고난도" not in name:
        name = f"{name} · 고난도 {hard_pct}%"[:60]
    data = _data()
    seed = int(db.today_kst().replace("-", "")) % 10000 + len(pids) * 7 + total + (int(f.get("variant") or 0) * 101)
    focus = " ".join(f.get("focus", "").split())[:200]                     # 꼭 낼 포인트 (dev58)
    study = [x.rstrip() for x in f.get("study", "")[:6000].splitlines()]   # 답지 끝 학습 정리 (dev58)
    while study and not study[-1].strip():
        study.pop()
    if exam:
        plan = K.exam_plan(len(pids), want, seed)
        slots = K.hard_pairs(plan, hard_pct, seed)
    else:
        plan = [want] * len(pids)
        slots = K.hard_slots(len(pids), len(want), hard_pct, seed)
    jid = jobs.create(con, "craft", title=f"{name} — 지문 {len(pids)}개 · {total}문항")

    def work(c, progress):
        client = C.AIClient()
        planner = K.new_planner(seed)
        questions, skipped, notes = [], [], []
        for i, pid in enumerate(pids, 1):
            if imports.month_usd(c) >= imports.monthly_cap():
                notes.append(f"이번 달 상한(${imports.monthly_cap():.0f})에 닿아 멈췄어요")
                break
            p = library.loaded(library.passage(c, pid)).passage
            try:
                got = K.write_mixed(client, model, p, plan[i - 1], {j for a, j in slots if a == i - 1}, planner,
                                    progress=lambda m, i=i: progress(f"지문 {i}/{len(pids)} · {m}"), focus=focus)
            except C.ClaudeError as e:
                raise RuntimeError(f"{p.ref}에서 멈췄어요 — {e}") from e
            imports.add_month(c, got.usage, got.usd, calls=got.calls)
            questions += got.questions
            skipped += [Skipped(source=p.ref, vtype=K.label(cell), reason=why[:300]) for cell, why in got.failed]
        for n, q in enumerate(questions, 1):
            q.no = n
        questions, bad = builder.drop_bad_questions(questions, ignore={"V505"})   # 한 문항 오류로 묶음 전체를 잃지 않게
        skipped += [Skipped(source=q.source, vtype=q.type_label or q.vtype, reason=f"검사 오류로 뺌 — {why}")
                    for q, why in bad]
        for n, q in enumerate(questions, 1):
            q.no = n
        qset = QuestionSet(name=name, seed=seed, questions=questions, skipped=skipped, study=study)
        made = builder.finish_set(qset, data, name, db.today_kst(), ignore={"V505"})
        made["info"]["notes"] = notes
        return library.save_draft(c, "homework", pids[0] if len(pids) == 1 else None, made["title"], made["qset"],
                                  None, made["info"])

    jobs.start(_paths(), jid, work, inline=_inline())
    return redirect(url_for("studio.job_page", jid=jid))


# ---------------------------------------------------------------------------
# 단어 (2.0.0.dev25, web/vocab.py) — 목록 올리기 · 뜻 채우기 · 학생별 계획 · 종이 단어 시험
# ---------------------------------------------------------------------------
def _vocab_page(status: int = 200, **extra):
    from ..ai import claude as C

    con = get_db()
    return render_template("web/t_vocab.html.j2", nav="more", rows=vocab.lists(con), key=imports.key_ready(),
                           models=C.ready_models(), **extra), status


@bp.get("/vocab")
@teacher_required
def vocab_page():
    return _vocab_page()


def _vocab_text() -> str:
    f = request.files.get("file")
    raw = f.read(2 * 1024 * 1024 + 1) if f and f.filename else b""
    text = raw.decode("utf-8-sig", "replace") if raw else ""
    return (text + "\n" + request.form.get("text", "")).strip()


@bp.post("/vocab")
@teacher_required
def vocab_add():
    check_csrf()
    con = get_db()
    try:
        lid, n = vocab.save_list(con, request.form.get("name", ""), vocab.parse_list(_vocab_text()))
    except vocab.VocabProblem as e:
        return _vocab_page(400, error=str(e))
    found = vocab.find_contexts(con, lid)
    return redirect(url_for("studio.vocab_list", lid=lid, added=n, ctx=found))


def _vocab_list_page(lid: str, status: int = 200, **extra):
    from ..ai import claude as C
    from ..ai import words as AW

    con = get_db()
    row = vocab.get_list(con, lid) or abort(404)
    info = next((r for r in vocab.lists(con) if r["id"] == lid), None)
    days = [r[0] for r in con.execute("SELECT DISTINCT day FROM words WHERE list_id = ? ORDER BY day", (lid,))]
    q = " ".join(request.args.get("q", "").split())[:40]
    try:
        day = int(request.args["day"]) if "day" in request.args else (days[0] if days else None)
    except ValueError:
        day = None
    rows = vocab.words(con, lid, None if q else day, q)
    todo = sum(1 for w in vocab.words(con, lid) if not w["meaning"] or (not w["ctx_en"] and not w["ex_en"]))
    model = db.get_meta(con, "ai_model") or C.DEFAULT_MODEL
    return render_template("web/t_vocab_list.html.j2", nav="more", row=row, info=info, days=days, day=day, q=q,
                           rows=rows, todo=todo, key=imports.key_ready(), models=C.ready_models(), model=model,
                           est=AW.EST_WORD, args=request.args, **extra), status


@bp.get("/vocab/<lid>")
@teacher_required
def vocab_list(lid: str):
    return _vocab_list_page(lid)


@bp.post("/vocab/<lid>/add")
@teacher_required
def vocab_list_add(lid: str):
    check_csrf()
    con = get_db()
    vocab.get_list(con, lid) or abort(404)
    try:
        _, n = vocab.save_list(con, "", vocab.parse_list(_vocab_text()), lid=lid)
    except vocab.VocabProblem as e:
        return _vocab_list_page(lid, 400, error=str(e))
    return redirect(url_for("studio.vocab_list", lid=lid, added=n, ctx=vocab.find_contexts(con, lid)))


@bp.post("/vocab/<lid>/contexts")
@teacher_required
def vocab_contexts(lid: str):
    check_csrf()
    con = get_db()
    vocab.get_list(con, lid) or abort(404)
    return redirect(url_for("studio.vocab_list", lid=lid, ctx=vocab.find_contexts(con, lid, only_missing=False)))


@bp.post("/vocab/<lid>/fill")
@teacher_required
def vocab_fill(lid: str):
    from ..ai import claude as C
    from ..ai import words as AW

    check_csrf()
    con = get_db()
    vocab.get_list(con, lid) or abort(404)
    model = request.form.get("model", "")
    model = model if model in C.MODELS else C.DEFAULT_MODEL
    n = sum(1 for w in vocab.words(con, lid) if not w["meaning"] or (not w["ctx_en"] and not w["ex_en"]))
    try:
        trends.check_budget(con, AW.estimate(n, model))
    except trends.TrendProblem as e:
        return _vocab_list_page(lid, 400, error=str(e))
    jid = jobs.create(con, "vocab", title=f"{vocab.get_list(con, lid)['name']} — 뜻 · 예문 {n}개")

    def work(c, progress):
        res = vocab.fill_meanings(c, lid, model, progress)
        progress(f"문맥 {res['contexts']}개 · 뜻 · 예문 {res['filled']}개 채움 · 약 ${res['usd']:.3f}|{lid}")
        return None

    jobs.start(_paths(), jid, work, inline=_inline())
    return redirect(url_for("studio.job_page", jid=jid))


@bp.post("/vocab/w/<int:wid>")
@teacher_required
def vocab_word_edit(wid: int):
    check_csrf()
    con = get_db()
    w = con.execute("SELECT * FROM words WHERE id = ?", (wid,)).fetchone() or abort(404)
    if request.form.get("delete") == "1":
        con.execute("DELETE FROM vocab_cards WHERE word_id = ?", (wid,))
        con.execute("DELETE FROM words WHERE id = ?", (wid,))
    else:
        vocab.edit_word(con, wid, meaning=request.form.get("meaning", ""), pos=request.form.get("pos", ""))
    back = url_for("studio.vocab_list", lid=w["list_id"], day=w["day"], q=request.form.get("q", ""))
    return redirect(back + f"#w{wid}")


@bp.get("/vocab/<lid>.csv")
@teacher_required
def vocab_csv(lid: str):
    con = get_db()
    row = vocab.get_list(con, lid) or abort(404)
    return Response("\ufeff" + vocab.export_csv(con, lid), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(row['name'])}.csv"})


@bp.post("/vocab/<lid>/delete")
@teacher_required
def vocab_delete(lid: str):
    check_csrf()
    con = get_db()
    row = vocab.get_list(con, lid) or abort(404)
    if request.form.get("confirm_name", "").strip() != row["name"]:
        return _vocab_list_page(lid, 400, error="확인용 목록 이름이 맞지 않아요")
    vocab.delete_list(con, lid)
    return redirect(url_for("studio.vocab_page"))


# ---------------------------------------------------------------------------
# 단어 시험 (2.0.0.dev59, ai/wordtest.py) — 선생님 2026-12-15: 만들기 → 단어는 워드마스터 수능 2000으로 고정,
# DAY만 고르면 30문항(상우 단어 시험지 형식)을 학생 폰 숙제로 바로 — 미리보기 없이
# (선생님 결정, 서버 검사가 마지막 관문)
# ---------------------------------------------------------------------------
def _wordtest_model(con) -> str:
    from ..ai import claude as C

    ready = C.ready_models()
    saved = db.get_meta(con, "wordtest_model") or ""
    if saved in ready:
        return saved
    return "gpt-6.2-sol" if "gpt-6.2-sol" in ready else C.DEFAULT_MODEL


def _wordtest_page(status: int = 200, **extra):
    from ..ai import claude as C
    from ..ai import wordtest as W

    con = get_db()
    wl = vocab.wordmaster(con)
    days = vocab.day_counts(con, wl["id"]) if wl else []
    f = request.form if request.method == "POST" else request.args
    return render_template("web/t_wordtest.html.j2", nav="passages", wl=wl, days=days, name=vocab.WORDMASTER,
                           students=service.students(con, active_only=True), pick=set(f.getlist("sids")),
                           d1=f.get("d1", ""), d2=f.get("d2", ""), models=C.ready_models(), model=_wordtest_model(con),
                           est={m: W.estimate(sum(W.COUNTS.values()), m) for m in C.ready_models()},
                           counts=W.COUNTS, labels=W.LABEL, key=imports.key_ready(), used=imports.month_usd(con),
                           cap=imports.monthly_cap(), max_days=W.MAX_DAYS, max_missing=W.MAX_MISSING,
                           pass_wrong=W.PASS_WRONG, **extra), status


@bp.get("/wordtest")
@teacher_required
def wordtest_page():
    return _wordtest_page()


@bp.post("/wordtest")
@teacher_required
def wordtest_start():
    from ..ai import claude as C
    from ..ai import wordtest as W
    from ..variants.model import QuestionSet, Skipped

    check_csrf()
    con = get_db()
    f = request.form
    wl = vocab.wordmaster(con)
    if wl is None:
        return _wordtest_page(400, error=f"'{vocab.WORDMASTER}' 단어 목록이 서버에 없어요 — "
                                         "[단어 목록]에서 먼저 올려 주세요")
    try:
        d1, d2 = int(f.get("d1") or 0), int(f.get("d2") or f.get("d1") or 0)
    except ValueError:
        return _wordtest_page(400, error="DAY는 숫자로 골라 주세요")
    have = {d for d, _ in vocab.day_counts(con, wl["id"])}
    if d1 > d2:
        d1, d2 = d2, d1
    if d1 not in have or d2 not in have:
        return _wordtest_page(400, error="목록에 있는 DAY를 골라 주세요")
    if d2 - d1 + 1 > W.MAX_DAYS:
        return _wordtest_page(400, error=f"한 번에 DAY {W.MAX_DAYS}개까지예요")
    pool = vocab.day_words(con, wl["id"], d1, d2)
    total = sum(W.COUNTS.values())
    if len(pool) < total:
        return _wordtest_page(400, error=f"DAY {d1}~{d2}의 단어가 {len(pool)}개라 {total}문항을 낼 수 없어요 "
                                         "— DAY를 늘려 주세요")
    known = {s["id"]: s["alias"] for s in service.students(con, active_only=True)}
    sids = [s for s in dict.fromkeys(f.getlist("sids")) if s in known]
    if not sids:
        return _wordtest_page(400, error="보낼 학생을 골라 주세요")
    model = f.get("model", "")
    model = model if model in C.MODELS else _wordtest_model(con)
    if not C.key_ok(C.provider_of(model)):
        return _wordtest_page(400, error=f"{C.PROVIDER_KO[C.provider_of(model)]} API 키가 서버에 없어요")
    due = f.get("due", "").strip() or None
    try:
        trends.check_budget(con, W.estimate(total, model))
    except trends.TrendProblem as e:
        return _wordtest_page(400, error=str(e))
    db.set_meta(con, "wordtest_model", model)
    aliases = [known[s] for s in sids]
    span = f"DAY {d1}" + (f"~{d2}" if d2 != d1 else "")
    title = f"단어 시험 {span}"
    seed = int(db.today_kst().replace("-", "")) % 10000 + d1 * 31 + d2 + random.randrange(1000)
    data = _data()
    app = current_app._get_current_object()
    notify_on = f.get("notify") == "1"
    jid = jobs.create(con, "wordtest", title=f"{title} — {', '.join(aliases)} · {total}문항")

    def work(c, progress):
        got = W.Got()
        try:
            W.make(C.AIClient(), model, pool, (d1, d2), seed, progress=progress, got=got)
        finally:
            imports.add_month(c, got.usage, got.usd, calls=got.calls)      # 멈춰도 쓴 비용은 적는다
        problem = W.shortfall(got.questions)
        if problem:
            why = " · ".join(f"{k}: {w}" for k, w in got.failed[:3])
            raise RuntimeError(f"{problem} 보내지 않았어요 (쓴 비용 약 ${got.usd:.3f}) — 다시 만들어 주세요"
                               + (f" [{why}]" if why else ""))
        skipped = [Skipped(source=f"워드마스터 {span}", vtype=W.LABEL.get(next((k for k, p in W.PREFIX.items()
                                                                              if key.startswith(p)), "blank"), "어휘"),
                           reason=why[:300]) for key, why in got.failed]
        qset = QuestionSet(name=title, seed=seed, questions=got.questions, skipped=skipped, pass_wrong=W.PASS_WRONG)
        made = builder.finish_set(qset, data, title, db.today_kst())
        final = made["qset"].model_copy(update={"pass_wrong": W.PASS_WRONG})     # 6개 넘게 틀리면 '통과 못 함'
        aid, _ = service.create_assignment(c, "homework", title, final, None, aliases, due, True)
        if notify_on and app.config.get("PUSH_READY"):
            notify.dispatch(app, notify.plan_new(c, aid, sids), aid)
        progress(f"{len(got.questions)}문항을 {', '.join(aliases)}에게 보냈어요 · 선지 중 DAY 단어 "
                 f"{round(got.pool_share * 100)}% · 약 ${got.usd:.3f}|{aid}")
        return None

    jobs.start(_paths(), jid, work, inline=_inline())
    return redirect(url_for("studio.job_page", jid=jid))


@bp.post("/s/<sid>/vocab")
@teacher_required
def student_vocab_plan(sid: str):
    check_csrf()
    con = get_db()
    service.student(con, sid) or abort(404)
    f = request.form
    try:
        vocab.set_plan(con, sid, f.get("list_id", ""), int(f.get("daily_new") or 20), int(f.get("start_day") or 1),
                       active=f.get("active", "1") == "1")
    except (vocab.VocabProblem, ValueError) as e:
        abort(400, str(e))
    return redirect(url_for("teacher.student_page", sid=sid) + "#vocab")


@bp.get("/s/<sid>/vocab/test")
@teacher_required
def student_vocab_test(sid: str):
    """종이 단어 시험 (브라우저 인쇄) — 많이 틀린 것 · 상자가 낮은 것부터. 정답은 마지막 쪽에."""
    con = get_db()
    s = service.student(con, sid) or abort(404)
    try:
        n = int(request.args.get("n") or 30)
    except ValueError:
        n = 30
    rows = vocab.test_words(con, sid, n)
    rng = random.Random(sid + db.today_kst())
    items = [{"w": r, "mode": "ko" if i % 2 == 0 else "en"} for i, r in enumerate(rows)]
    rng.shuffle(items)
    return render_template("web/t_vocab_test.html.j2", s=s, items=items, today=db.today_kst())


# ---------------------------------------------------------------------------
# 모의고사 지문 → 단원 워크북 (2.0.0.dev27)
# ---------------------------------------------------------------------------
def _mock_unit_page(status: int = 200, **extra):
    from ..ai import claude as C
    from ..ai import textbook as TB

    con = get_db()
    rows = _picker_rows(con)
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(_craft_source(r), []).append(r)
    order = ["모의고사 · 기출", "교과서", "자작"]
    groups = {k: groups[k] for k in order if k in groups}
    f = request.form if request.method == "POST" else request.args
    picked = set(f.getlist("pid")) or set(request.args.getlist("p"))
    return render_template("web/t_unit_mock.html.j2", nav="passages", groups=groups, picked=picked,
                           order=_order_ctx(f),
                           key=imports.key_ready(), used=imports.month_usd(con), cap=imports.monthly_cap(),
                           models=C.ready_models(), est=TB.EST_WRITE, max_n=units.MAX_MOCK,
                           purpose="analysis" if f.get("purpose") == "analysis" else "workbook",
                           model=db.get_meta(con, "ai_model") or C.DEFAULT_MODEL, form=f, **extra), status


@bp.get("/units/mock")
@teacher_required
def unit_mock_page():
    return _mock_unit_page()


@bp.post("/units/mock")
@teacher_required
def unit_mock_start():
    """고른 지문들 → 단원 초안(영어 · 해석은 지문 그대로) → (선택) Claude가 풀이 →
    단원 화면에서 확인(★) → 워크북 PDF."""
    from ..ai import claude as C
    from ..ai import textbook as TB

    check_csrf()
    con = get_db()
    f = request.form
    pids = _ordered_pids(con, f)
    model = f.get("model", "")
    model = model if model in C.MODELS else C.DEFAULT_MODEL
    write = f.get("write") == "1"
    name = " ".join(f.get("name", "").split())[:60]
    purpose = "analysis" if f.get("purpose") == "analysis" else "workbook"
    try:
        units.mock_draft(con, pids, name, purpose)                # 미리 확인 (지문 수 · 해석)
        if write:
            trends.check_budget(con, round(TB.EST_WRITE.get(model, 1.2) * max(1, len(pids) / 2), 3))
    except (units.UnitProblem, trends.TrendProblem) as e:
        return _mock_unit_page(400, error=str(e))
    db.set_meta(con, "ai_model", model)
    return _start_textbook(con, lambda c, progress: units.from_mock(
        c, pids, name=name, model=model, write=write, progress=progress, purpose=purpose),
        name or ("지문 분석" if purpose == "analysis" else "워크북"))


# ---------------------------------------------------------------------------
# 만들기 = 자료 고르기 → 지문 고르기 (2.0.0.dev31, 선생님: 기능은 좋은데 난잡해서 쓰기 어려움 —
# 만들 자료를 먼저 고르고 그 안에서 지문을 고르게, 순서는 미리 정하거나 자동 오름차순)
# ---------------------------------------------------------------------------
MAKE = {
    # 종류: (이름, 한 줄 설명, 지문 수 'one' | 'many', 어디서)
    "lesson": ("수업 페이지 (설명 영상)", "지문 하나를 목소리 · 장면 · 퀴즈로 — 학생 폰으로 배정", "one", "학생 폰"),
    "homework": ("변형 숙제", "지문 하나로 어법 · 순서 · 삽입 … 온라인 숙제 — 학생 폰으로 배정", "one", "학생 폰"),
    "craft": ("유형 × 난이도 변형 문제", "여러 지문 · 칸마다 문제 수를 정해 많이 — 종이 PDF · 온라인 숙제",
              "many", "종이 · 폰"),
    "naesin": ("내신 자료 PDF", "완성 지문 · 핵심 정리 · 문장별 대조 · 출제 포인트 (학생용 · 교사용)", "many", "종이"),
    "analysis": ("지문 분석지", "문장별 원문 · 해석 · 밑줄 번호 · 구문 분석 · 핵심 어휘 (수업용)", "many", "종이"),
    "workbook": ("워크북", "본문 없이 문장 번호로: 단어 시험 · 어법 선택 · 조건영작 · O/X · 종합 문제",
                 "many", "종이 · 폰"),
    "board": ("수업 화면 (판서)", "지문 하나를 큰 화면에 띄워 문장마다 설명 (노트북 · 아이패드)", "one", "화면"),
}
MAKE_MAX = {"craft": 20, "naesin": 6, "analysis": 8, "workbook": 8}


def _source_groups(con) -> list[tuple[str, list[tuple[str, list]]]]:
    """지문 → [(출처, [(시험 이름, [(행, Passage)…])…])…] — 모의고사 · 기출은 시험별, 모두 낮은 번호부터."""
    from ..ordering import order_key

    items = []
    for r in library.passages(con):
        try:
            p = library.loaded(library.passage(con, r["id"])).passage
        except Exception:  # noqa: BLE001 — 읽히지 않는 지문은 뺀다
            continue
        items.append((order_key(p), r, p))
    items.sort(key=lambda x: x[0])
    out: dict[str, dict[str, list]] = {}
    for _, r, p in items:
        src = _craft_source(r)
        grp = p.exam if src != "자작" else "자작 지문"
        out.setdefault(src, {}).setdefault(grp, []).append((r, p))
    order = ["모의고사 · 기출", "교과서", "자작"]
    return [(s, list(out[s].items())) for s in order if s in out]


@bp.get("/make/<kind>")
@teacher_required
def make_pick(kind: str):
    """2단계: 이 자료에 쓸 지문 고르기 — 출처 · 시험별로 묶고 낮은 번호부터. 여러 지문이면 순서(자동 · 직접)도."""
    if kind not in MAKE:
        abort(404)
    con = get_db()
    name, desc, count, where = MAKE[kind]
    return render_template("web/t_make_pick.html.j2", nav="passages", kind=kind, name=name, desc=desc, count=count,
                           where=where, groups=_source_groups(con), problems=library.problems,
                           max_n=MAKE_MAX.get(kind, 1), error=request.args.get("error"))


@bp.get("/make/<kind>/go")
@teacher_required
def make_go(kind: str):
    """고른 지문을 들고 그 자료의 설정 화면으로."""
    if kind not in MAKE:
        abort(404)
    con = get_db()
    pids = [p for p in dict.fromkeys(request.args.getlist("p")) if library.passage(con, p)]
    manual = request.args.get("order") == "manual" and len(pids) > 1
    if not pids:
        return redirect(url_for("studio.make_pick", kind=kind, error="지문을 골라 주세요"))
    if MAKE[kind][2] == "one":
        pid = pids[0]
        if kind == "board":
            return redirect(url_for("studio.board_page", pid=pid))
        return redirect(url_for("studio.passage_page", pid=pid) + ("#lesson" if kind == "lesson" else "#homework"))
    if len(pids) > MAKE_MAX[kind]:
        return redirect(url_for("studio.make_pick", kind=kind,
                                error=f"{MAKE[kind][0]}는 지문 {MAKE_MAX[kind]}개까지예요 — 나눠서 만들어 주세요"))
    extra = {"order": "manual"} if manual else {}
    if kind == "craft":
        return redirect(url_for("studio.craft_page", p=pids, **extra))
    if kind == "naesin":
        return redirect(url_for("studio.print_page", p=pids, **extra))
    return redirect(url_for("studio.unit_mock_page", p=pids, **extra,
                            **({"purpose": "analysis"} if kind == "analysis" else {})))


# ---------------------------------------------------------------------------
# 한꺼번에 만들기 (2.0.0.dev42, 선생님: 명령 한 번이면 자동으로) — 확인(★)한 단원 → 고른 자료를 차례로
# ---------------------------------------------------------------------------
BATCH_KINDS = {"workbook": "워크북 PDF", "analysis": "지문 분석지 PDF", "homework": "확인 숙제 초안",
               "lesson": "수업 페이지"}
BATCH_DEFAULT = list(BATCH_KINDS)


def _batch_meta(con, bid: str) -> dict | None:
    raw = db.get_meta(con, f"batch:{bid}")
    return json.loads(raw) if raw else None


def batch_duplicates(con, uids: list[str], kinds: list[str]) -> list[dict]:
    """한꺼번에 만들기 전에 — 고른 단원 · PDF 종류 중 같은 내용의 PDF가 이미 있는 것."""
    out = []
    for uid in uids:
        row = units.get(con, uid)
        if row is None or units.ready(row):
            continue
        u = units.unit(row)
        for k in kinds:
            spec = _batch_pdf_spec(u, k)
            if spec is None:
                continue
            got = printing.duplicates(con, printing.fingerprint(k, spec))
            if got:
                out.append({"unit": u.title, "kind": BATCH_KINDS[k], "made": got[0]["created_at"]})
    return out


def _batch_pdf_spec(u, kind: str) -> dict | None:
    if kind == "workbook":
        return printing.workbook_spec(u, f"{u.title} 워크북", ["student", "teacher"])
    if kind == "analysis":
        return printing.analysis_spec(u, f"{u.title} 지문 분석 (수업용)")
    return None


def start_unit_batch(con, uids: list[str], kinds: list[str], model: str, *, data, paths: dict, inline: bool,
                     today: str, dup: str = "again") -> str:
    """dup: 같은 내용의 PDF가 이미 있을 때 — 'again' 새로 만들기(예전 것 숨김) · 'skip' 있는 것 쓰기."""
    """단원마다 고른 자료를 작업으로 줄 세운다 — 작업은 서버가 한 번에 하나씩(jobs 잠금), 하나가 실패해도 나머지는 계속.
    확인(★) 안 된 단원은 건너뛰고 까닭을 남긴다. → 묶음 ID (진행은 /t/batch/<ID>)."""
    from ..ai import claude as C

    kinds = [k for k in BATCH_KINDS if k in kinds] or BATCH_DEFAULT
    model = model if model in C.MODELS else (db.get_meta(con, "ai_model") or C.DEFAULT_MODEL)
    entries: list[dict] = []

    def add(uname, kind, **kw):
        entries.append({"unit": uname, "kind": kind, "label": BATCH_KINDS[kind], **kw})

    def job(kind: str, make_work, fp: str = "", title: str = "") -> str:
        """make_work(작업 ID) → work(con, progress). PDF는 작업 ID로 저장되니 ID를 먼저 만든다."""
        jid = jobs.create(con, kind, fingerprint=fp, title=title)
        jobs.start(paths, jid, make_work(jid), inline=inline)
        return jid

    for uid in uids:
        row = units.get(con, uid)
        if row is None:
            entries.append({"unit": uid, "kind": "-", "label": "단원", "status": "skip",
                            "note": "단원을 찾지 못했어요"})
            continue
        u = units.unit(row)
        why = units.ready(row)
        if why:
            for k in kinds:
                add(u.title, k, status="skip", note=why)
            continue
        for k in kinds:
            try:
                if k in ("workbook", "analysis"):
                    if k == "analysis":
                        gap = [s.key for s in u.sections if len(s.text) != s.sents]
                        if gap:
                            raise units.UnitProblem("본문이 없는 섹션이 있어요: " + ", ".join(gap))
                    title = f"{u.title} 워크북" if k == "workbook" else f"{u.title} 지문 분석 (수업용)"
                    spec = _batch_pdf_spec(u, k)
                    fp = printing.fingerprint(k, spec)
                    meta = {**_unit_meta(row, u), "fingerprint": fp}
                    if jobs.same_running(con, fp) is not None:
                        add(u.title, k, status="skip", note="같은 PDF를 이미 만드는 중이에요")
                        continue
                    if dup == "skip" and printing.duplicates(con, fp):
                        add(u.title, k, status="skip", note="같은 내용의 PDF가 이미 있어요 — 만든 PDF에서 열어 주세요")
                        continue
                    sid = ""
                    if k == "workbook":
                        qset = units.paper_set(row, data, today)
                        sid = qset.set_id if qset else ""
                    add(u.title, k, job=job("print", lambda jid, s=spec, t=title, q=sid, kk=k, m=meta: lambda c, p:
                                            printing.make(c, jid, data, kk, t, s, p, q, m), fp,
                                            f"{printing.KIND_SHORT.get(k, k)} · {title}"))
                elif k == "homework":
                    made = units.homework(row, data, f"{u.title} 확인 숙제", seed=int(today.replace("-", "")) % 10000,
                                          date=today)
                    did = library.save_draft(con, "homework", None, made["title"], made["qset"], None, made["info"])
                    add(u.title, k, status="done", draft=did)
                elif k == "lesson":
                    if (json.loads(row["body"]).get("note") or "").startswith("모의고사 지문에서"):
                        raise units.UnitProblem("모의고사 단원은 지문마다 [수업 페이지 만들기]로 — 지문이 이미 있어요")
                    items = units.to_passages(row)
                    trends.check_budget(con, 0.03 * len(items))
                    saved = _save_items(con, items)
                    bad = [r for r in saved if not r["ok"]]
                    if bad:
                        why = " / ".join(r["error"] for r in bad)[:300]
                        raise units.UnitProblem("지문으로 올리지 못했어요: " + why)
                    pids = [r["id"] for r in saved]
                    add(u.title, k, job=job("batch-lesson", lambda jid, w=_lesson_chain(pids, model, data, today): w,
                                            title=f"{u.title} — 수업 페이지 {len(pids)}개"))
            except (units.UnitProblem, printing.PrintProblem, trends.TrendProblem, BuildError) as e:
                add(u.title, k, status="error", note=str(e)[:300])
    bid = db.new_id("b_", 8)
    db.set_meta(con, f"batch:{bid}", json.dumps({"created": db.now(), "entries": entries}, ensure_ascii=False))
    return bid


def _lesson_chain(pids: list[str], model: str, data, today: str):
    """교과서 지문 → Claude가 영상 · 변형 데이터 → 지문마다 수업 페이지 초안 (미리보기 ★ 뒤 배정)."""
    def work(c, progress):
        _, notes = units.author_passages(c, pids, model, progress)
        made_n, fails = 0, []
        for i, pid in enumerate(pids, 1):
            prow = library.passage(c, pid)
            try:
                L = builder.read_passage(prow["body"], prow["name"])
                made = builder.build_lesson(L, data, prow["name"], date=today,
                                            progress=lambda m, i=i: progress(f"수업 페이지 {i}/{len(pids)}: {m}"))
                library.save_draft(c, "lesson", pid, made["title"], made["qset"], made["page"], made["info"])
                made_n += 1
            except Exception as e:  # noqa: BLE001 — 지문 하나가 안 돼도 나머지는 만든다
                fails.append(f"{prow['name']}: {str(e)[:120]}")
        msg = f"수업 페이지 초안 {made_n}개" + (" · 안 된 것: " + " / ".join(fails) if fails else "")
        if notes:
            msg += " · " + " / ".join(notes)[:150]
        progress(msg)
        if not made_n:
            raise RuntimeError(msg)
        return None
    return work


def batch_status(con, bid: str) -> dict | None:
    meta = _batch_meta(con, bid)
    if meta is None:
        return None
    rows = []
    for e in meta["entries"]:
        r = dict(e)
        if e.get("job"):
            j = jobs.get(con, e["job"])
            r["status"] = j["status"] if j else "error"
            r["progress"] = (j["progress"] or "").split("|")[0] if j else ""
            r["note"] = (j["error"] or "")[:300] if j and j["status"] == "error" else r.get("note", "")
        rows.append(r)
    left = sum(r.get("status") in ("queued", "running") for r in rows)
    return {"id": bid, "created": meta["created"], "rows": rows, "left": left,
            "done": sum(r.get("status") == "done" for r in rows),
            "failed": sum(r.get("status") == "error" for r in rows)}


@bp.post("/units/batch")
@teacher_required
def units_batch():
    check_csrf()
    con = get_db()
    uids = [x for x in request.form.getlist("units") if x]
    if not uids:
        return redirect(url_for("studio.units_page"))
    kinds = request.form.getlist("kinds")
    dup = request.form.get("dup", "")
    if dup not in ("again", "skip"):
        dups = batch_duplicates(con, uids, [k for k in BATCH_KINDS if k in kinds] or BATCH_DEFAULT)
        if dups:                                     # 같은 PDF가 이미 있으면 먼저 묻는다 (선생님 2026-11-29)
            return render_template("web/t_print_dup.html.j2", nav="passages", batch=dups, action=request.path,
                                   fields=[(k, v) for k, vs in request.form.lists() for v in vs
                                           if k not in ("dup", "csrf")])
        dup = "again"
    bid = start_unit_batch(con, uids, kinds, request.form.get("model", ""),
                           data=_data(), paths=_paths(), inline=_inline(), today=db.today_kst(), dup=dup)
    return redirect(url_for("studio.batch_page", bid=bid))


@bp.get("/batch/<bid>")
@teacher_required
def batch_page(bid: str):
    st = batch_status(get_db(), bid) or abort(404)
    resp = current_app.make_response(render_template("web/t_batch.html.j2", nav="passages", b=st))
    if st["left"]:
        resp.headers["Refresh"] = "4"
    return resp


@bp.get("/jobs")
@teacher_required
def jobs_page():
    """만드는 중 · 끝남 · 실패 — 최근 작업 (까닭까지)."""
    con = get_db()
    jobs.auto_tidy(con)
    rows = con.execute("SELECT * FROM jobs WHERE hidden = 0 ORDER BY created_at DESC LIMIT 40").fetchall()
    live = {r["id"]: jobs.info(con, r) for r in rows if r["status"] in ("queued", "running")}
    names = {r["id"]: jobs.describe(con, r) for r in rows}
    resp = current_app.make_response(render_template("web/t_jobs.html.j2", nav="passages", rows=rows,
                                                      labels=JOB_LABELS, live=live, names=names,
                                                      msg=request.args.get("msg", ""),
                                                      auto_days=jobs.AUTO_HIDE_DAYS))
    if any(r["status"] in ("queued", "running") for r in rows):
        resp.headers["Refresh"] = "5"
    return resp


JOB_LABELS = {"lesson": "수업 페이지", "batch-lesson": "수업 페이지(단원)", "print": "PDF",
              "import": "모의고사 가져오기", "textbook": "단원 (교과서 · 모의고사)", "textbook-author": "교과서 → 지문",
              "vocab": "단어", "classify": "기출 경향", "trends-passages": "기출 경향 분류",
              "trends-paper": "내신 시험지 분류", "craft": "유형 × 난이도 변형", "wordtest": "단어 시험"}


@bp.post("/jobs/<jid>/cancel")
@teacher_required
def job_cancel(jid: str):
    """작업 취소 — 기다리는 것은 바로, 만드는 중인 것은 지금 단계가 끝나면 (선생님 2026-12-04)."""
    check_csrf()
    con = get_db()
    state = jobs.cancel(con, jid)
    if state == "missing":
        abort(404)
    msg = {"queued": "취소했어요 — 시작하지 않아요", "running": "멈추는 중이에요 — 지금 단계가 끝나면 멈춰요",
           "over": "이미 끝난 작업이에요"}[state]
    back = request.form.get("back") or ""
    if not back.startswith("/t/") or back.startswith("//"):          # 다른 사이트로 보내지 않게
        back = url_for("studio.jobs_page")
    return redirect(f"{back}{'&' if '?' in back else '?'}msg={quote(msg)}")


@bp.post("/jobs/<jid>/hide")
@teacher_required
def job_hide(jid: str):
    """목록에서 지우기 — 끝난 · 실패한 작업만. 만든 초안 · PDF와 기록은 그대로."""
    check_csrf()
    con = get_db()
    jobs.get(con, jid) or abort(404)
    ok = jobs.hide(con, jid)
    msg = "목록에서 지웠어요" if ok else "만드는 중인 작업은 먼저 취소해 주세요"
    return redirect(url_for("studio.jobs_page", msg=msg))


@bp.post("/jobs/bulk")
@teacher_required
def jobs_bulk():
    """여러 작업 한꺼번에 — 취소 · 목록에서 지우기 (선생님 2026-12-04: 하나씩은 너무 귀찮다)."""
    check_csrf()
    con = get_db()
    ids = _bulk_ids()
    op = request.form.get("op", "")
    if op == "cancel":
        states = [jobs.cancel(con, j) for j in ids]
        msg = (f"취소 {states.count('queued')}개 · 멈추는 중 {states.count('running')}개"
               + (f" · 이미 끝난 것 {states.count('over')}개" if states.count("over") else ""))
    elif op == "hide":
        n = sum(jobs.hide(con, j) for j in ids)
        msg = f"{n}개를 목록에서 지웠어요"
        if n < len(ids):
            msg += f" (만드는 중인 {len(ids) - n}개는 먼저 취소해 주세요)"
    else:
        msg = "무엇을 할지 골라 주세요"
    return redirect(url_for("studio.jobs_page", msg=msg))


def _bulk_ids() -> list[str]:
    """여러 개 고르기 — 같은 ID는 한 번, 너무 많으면 잘라서."""
    return list(dict.fromkeys(x for x in request.form.getlist("ids") if x))[:300]


def _with_msg(url: str, msg: str) -> str:
    base, _, frag = url.partition("#")
    return f"{base}{'&' if '?' in base else '?'}msg={quote(msg)}" + (f"#{frag}" if frag else "")


@bp.post("/prints/bulk")
@teacher_required
def prints_bulk():
    """만든 PDF · 학생 자료함 — 고른 자료를 한꺼번에 옮기기 · 지우기."""
    check_csrf()
    con = get_db()
    ids = [r for r in _bulk_ids() if printing.get(con, r) is not None]
    op = request.form.get("op", "")
    back = _safe_next(url_for("studio.prints_page"))
    if not ids:
        return redirect(_with_msg(back, "고른 자료가 없어요"))
    if op == "move":
        sid = request.form.get("student_id", "")
        if sid and service.student(con, sid) is None:
            abort(400, "모르는 학생")
        cat = request.form.get("category", "")
        with db.Tx(con):
            for r in ids:
                printing.file_to(con, r, sid, cat)
        who = _aliases(con).get(sid, "") if sid else "정하지 않음"
        msg = f"{len(ids)}개를 옮겼어요 → {who} · {printing.CATEGORIES.get(cat, '칸 정하지 않음')}"
    elif op == "delete":
        for r in ids:
            printing.delete(con, _data(), r)
        msg = f"{len(ids)}개를 지웠어요"
    else:
        msg = "무엇을 할지 골라 주세요"
    return redirect(_with_msg(back, msg))


@bp.post("/drafts/bulk")
@teacher_required
def drafts_bulk():
    """배정 전 초안 여러 개 지우기 — 배정한 과제는 그대로 (delete_draft가 배정 안 한 것만 지운다)."""
    check_csrf()
    con = get_db()
    ids = _bulk_ids()
    if request.form.get("op") != "delete" or not ids:
        return redirect(_with_msg(url_for("studio.passages_page") + "#drafts", "고른 초안이 없어요"))
    before = con.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]
    for d in ids:
        library.delete_draft(con, d)
    n = before - con.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]
    return redirect(_with_msg(url_for("studio.passages_page") + "#drafts", f"초안 {n}개를 지웠어요"))


@bp.post("/jobs/clear")
@teacher_required
def jobs_clear():
    check_csrf()
    n = jobs.hide_finished(get_db())
    return redirect(url_for("studio.jobs_page", msg=f"끝난 작업 {n}개를 목록에서 지웠어요"))
