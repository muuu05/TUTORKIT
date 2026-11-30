"""MajorKit 웹 — 혼자 쓰는 서비스: 키 하나로 로그인 → PDF 올리기 → AI 대본 → 확인 · 고치기 → 목소리 → 재생.

저장소(MAJORKIT_DATA, 기본 ./data): majorkit.db · secret.key · key.hash · pdf/ · audio/ · voice/(받은 소리 캐시)
작업은 일꾼 스레드 하나가 차례로 한다. 서버가 꺼졌다 켜지면(쓸 때만 켜지는 Fly 기계) 하던 작업을 이어서 한다 —
AI는 묶음마다, 목소리는 줄마다 저장해 두어 같은 것을 두 번 사지 않는다.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from flask import Flask, abort, g, jsonify, redirect, render_template_string, request, send_file, session, url_for

from . import __version__, ai, build, tts
from .pages import BASE, HOME, LOGIN, REVIEW, STATUS

# 서버 콘솔(fly ssh)에는 환경 변수가 없을 수 있다 — /data 디스크가 있으면 그곳을 쓴다 (2026-11-30: 키가 엉뚱한 곳에 만들어져 로그인이 안 됐음)
DATA = Path(os.environ.get("MAJORKIT_DATA") or ("/data" if Path("/data").is_dir() else "data"))
MAX_PDF = 40 * 1024 * 1024
MAX_PAGES = 60
SCHEMA = """
create table if not exists lectures(id text primary key, title text, status text, model text, created text, pages integer,
  plan text, parts text, script text, compiled text, durs text, progress text, error text, spent real default 0, chars integer default 0);
create table if not exists results(lecture text, key text, val integer, at text, primary key(lecture, key));
create table if not exists spend(month text primary key, usd real);
create table if not exists fails(at real);
"""
# status: uploaded → writing → review → voicing → ready  (error: 멈춘 곳은 progress · error에)


def db() -> sqlite3.Connection:
    con = sqlite3.connect(DATA / "majorkit.db", timeout=30)
    con.row_factory = sqlite3.Row
    return con


def init() -> None:
    for d in ("pdf", "audio", "voice"):
        (DATA / d).mkdir(parents=True, exist_ok=True)
    with db() as con:
        con.executescript(SCHEMA)
    if not (DATA / "secret.key").exists():
        (DATA / "secret.key").write_bytes(secrets.token_bytes(32))


def new_key() -> str:
    """새 로그인 키를 만들고 해시만 저장한다 (키는 한 번만 보여 준다)."""
    init()
    key = secrets.token_urlsafe(18)
    salt = secrets.token_hex(8)
    (DATA / "key.hash").write_text(salt + ":" + hashlib.sha256((salt + key).encode()).hexdigest())
    (DATA / "secret.key").write_bytes(secrets.token_bytes(32))       # 예전 로그인은 모두 풀림
    return key


def key_ok(key: str) -> bool:
    try:
        salt, digest = (DATA / "key.hash").read_text().strip().split(":")
    except (OSError, ValueError):
        return False
    return hmac.compare_digest(digest, hashlib.sha256((salt + key.strip()).encode()).hexdigest())


def month() -> str:
    return dt.datetime.utcnow().strftime("%Y-%m")


def cap() -> float:
    try:
        return float(os.environ.get("MAJORKIT_AI_MONTHLY_USD", "10"))
    except ValueError:
        return 10.0


def spent() -> float:
    with db() as con:
        r = con.execute("select usd from spend where month=?", (month(),)).fetchone()
    return float(r["usd"]) if r else 0.0


# ---------------------------------------------------------------- 작업
_wake = threading.Event()


def _set(lid: str, **kw) -> None:
    with db() as con:
        con.execute(f"update lectures set {', '.join(k + '=?' for k in kw)} where id=?", (*kw.values(), lid))


def _slides(lid: str, images: bool) -> list[dict]:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(DATA / "pdf" / f"{lid}.pdf"))
    out = []
    for i in range(len(doc)):
        page = doc[i]
        text = page.get_textpage().get_text_range() or ""
        s = {"n": i + 1, "text": text.strip()}
        if images:
            import io

            img = page.render(scale=1.2).to_pil().convert("RGB")
            img.thumbnail((1100, 1100))
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            s["png"] = base64.b64encode(buf.getvalue()).decode()
        out.append(s)
    return out


def _write(row) -> None:
    lid, model = row["id"], row["model"]

    def spend(usd: float) -> None:
        with db() as con:
            con.execute("insert into spend(month, usd) values(?, ?) on conflict(month) do update set usd = usd + excluded.usd", (month(), usd))
            con.execute("update lectures set spent = spent + ? where id=?", (usd, lid))
        if spent() > cap():
            raise ai.AIError(f"이번 달 AI 상한(${cap():g})을 넘었어요 — 지금까지 쓴 부분은 저장돼 있어요. 상한을 올리거나 다음 달에 [이어서 쓰기]")

    if spent() > cap():
        raise ai.AIError(f"이번 달 AI 상한(${cap():g})을 이미 넘었어요")
    slides = _slides(lid, images=False)
    plan = json.loads(row["plan"]) if row["plan"] else None
    if not plan:
        _set(lid, progress="강의 구성 잡는 중")
        plan = ai.plan(model, slides, spend)
        _set(lid, plan=json.dumps(plan, ensure_ascii=False), title=plan.get("title") or row["title"])
    parts = json.loads(row["parts"]) if row["parts"] else []
    pics = None
    for gi, group in enumerate(plan["groups"]):
        if gi < len(parts):
            continue                                              # 이미 쓴 묶음 (꺼졌다 켜져도 다시 사지 않게)
        _set(lid, progress=f"대본 쓰는 중 {gi}/{len(plan['groups'])}")
        pics = pics or _slides(lid, images=not ai.fake())
        before = " · ".join(ch["title"] for part in parts for ch in part)[-600:]
        parts.append(ai.write(model, plan.get("title") or "", [pics[i] for i in group], before, spend))
        _set(lid, parts=json.dumps(parts, ensure_ascii=False))
    script = {"title": plan.get("title") or row["title"], "intro": plan.get("intro") or {}, "chapters": [ch for part in parts for ch in part], "outro": plan.get("outro") or {}}
    build.compile_lecture(script)                                  # 통과해야 확인 화면으로
    _set(lid, script=json.dumps(script, ensure_ascii=False), status="review", progress="", error="")


def _voice(row) -> None:
    lid = row["id"]
    comp = build.compile_lecture(json.loads(row["script"]))
    durs, sent = tts.make(comp["beats"], DATA / "voice", DATA / "audio" / f"{lid}.mp3", say=lambda m: _set(lid, progress=m))
    _set(lid, compiled=json.dumps(comp, ensure_ascii=False), durs=json.dumps(durs), status="ready", progress="", error="", chars=(row["chars"] or 0) + sent)
    with db() as con:
        con.execute("delete from results where lecture=?", (lid,))   # 문제가 바뀌었을 수 있으니 풀이 기록은 새로


def worker() -> None:
    while True:
        try:
            with db() as con:
                row = con.execute("select * from lectures where status in ('writing','voicing') order by created limit 1").fetchone()
        except sqlite3.Error:                                        # 저장소가 잠깐 안 보여도 일꾼은 죽지 않는다
            time.sleep(2)
            continue
        if not row:
            _wake.wait(timeout=5)
            _wake.clear()
            continue
        try:
            (_write if row["status"] == "writing" else _voice)(row)
        except Exception as e:                                       # noqa: BLE001 — 까닭을 화면에 보여 주고 멈춘다
            back = "uploaded" if row["status"] == "writing" else "review"
            try:
                _set(row["id"], status=back, error=str(e)[:600], progress="")
            except sqlite3.Error:
                time.sleep(2)


# ---------------------------------------------------------------- 웹
PLAYER = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>{{ lec.title }} — MajorKit</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;700&family=Noto+Sans+KR:wght@400;500;700;900&display=swap"><link rel="stylesheet" href="/static/player.css?v={{ v }}">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+KR:wght@400;500;600;700&display=swap"><style>body{margin:0}[hidden]{display:none!important}:root{--p-bg:#f3f5fa;--p-card:#fff;--p-ink:#1b2140;--p-dim:#5d6585;--p-line:#dfe3ef}body,.pb,.chap,.o{font-family:"IBM Plex Sans KR","Noto Sans KR",sans-serif!important}.mk{font:700 20px/1 "IBM Plex Sans KR",sans-serif;letter-spacing:-.02em;text-decoration:none;color:inherit;background:linear-gradient(transparent 55%,#ffdd55 55%);padding:0 3px}#frame{border-color:#1b2140;border-radius:10px}#tl{background:#cfd5e6;border-radius:3px;height:14px}#tlf{background:#1b2140;border-radius:3px}#tl i{background:#f3f5fa}#tl b{background:#ffdd55;border-color:#1b2140}.pb{border-radius:8px;border-color:#1b2140}.pb.pri{background:#1b2140;border-color:#1b2140}.chap{border-radius:6px;font-weight:500;border-color:#dfe3ef}.chap.on{background:#1b2140;border-color:#1b2140}#panel{border-radius:10px;border-color:#1b2140}.o{border-radius:8px;background:#fff}.why,.nb{border-radius:8px}.why{background:#eef1f8}#stage h1 em{font-style:normal;color:var(--blue)}#stage code.mono{background:#0000000d;padding:0 5px;border-radius:5px}.o code,.qq code,.why code,.sol code{font:700 .95em "IBM Plex Mono",monospace;background:#f1e8d4;padding:1px 5px;border-radius:5px}</style></head><body>
<div class="pw"><div class="ctl"><a href="/" class="mk">MajorKit</a><span style="font-weight:700">{{ lec.title }}</span><a href="/l/{{ lec.id }}" style="margin-left:auto;font-size:14px">대본 고치기</a></div>
<div id="frame"><div id="stage"><div id="bar"></div><div id="flash"></div><div id="badge"></div><div class="chap">MAJORKIT</div>
<div class="scene" id="s-title" style="display:flex;flex-direction:column;justify-content:center"><div id="tt-k" style="color:var(--blue);font-size:24px;font-weight:900;margin-bottom:6px"></div><h1 id="tt-h" style="font-size:72px"></h1><div class="q" id="tt-s" style="margin:18px 0 30px"></div><div id="tt-p"></div></div>
<div class="scene" id="s-pts"><h2><span id="ptst"></span></h2><div class="row"><div id="ptsl" style="display:none"></div><div id="ptsr" style="flex:1;min-width:0"></div></div></div>
<div class="scene" id="s-grid"><h2><span id="gridt"></span></h2><div class="row"><div style="width:330px"><div class="panel" style="padding:14px 20px"><pre id="gnote" style="font-size:17px;white-space:pre-wrap"></pre></div><div style="margin-top:18px;min-height:60px"><span class="verdict" id="gverdict" style="opacity:0"></span></div></div><div class="g2" id="g2"></div></div></div>
<div class="scene" id="s-quiz" style="display:flex;align-items:center"><div class="quiz" style="width:100%"><div class="qtag" id="qtag"></div><div class="qtext" id="qtext"></div><div class="opts" id="opts"></div><div class="timer" id="timer"><i id="timeri"></i></div><div class="think" id="think"></div></div></div>
<div id="mas"><div class="body"></div><div class="eye" id="ey1" style="left:21px"></div><div class="eye" id="ey2" style="right:21px"></div><div class="mouth" id="mouth"></div><div class="q" id="masq">?</div></div><div class="cap"><div id="cap"></div></div></div>
<button id="start"><span>▶</span>눌러서 시작</button></div>
<div id="tl" role="slider" aria-label="재생 위치" tabindex="0"><div id="tlf"></div></div>
<div class="ctl"><button class="pb pri" id="play">▶ 재생</button><button class="pb" id="speed">1배</button><span class="keys">← → 5초 · Shift 30초 · 스페이스 재생/멈춤</span><span id="time">0:00 / 0:00</span></div>
<div id="panel" hidden></div><div id="chaps" aria-label="슬라이드별 챕터"></div>
<p class="note">문제가 나오면 영상이 멈추고, 답을 고르면 이어져요. 보충 · 비유 · 생각 넓히기 표시와 문제는 슬라이드에 없는 내용을 포함할 수 있어요 — AI가 쓴 것이니 시험 공부는 슬라이드와 필기를 기준으로 하세요.</p></div>
<audio id="au" src="/l/{{ lec.id }}/audio.mp3?v={{ av }}" preload="auto"></audio><script>window.LEC={{ data|safe }};</script><script src="/static/player.js?v={{ v }}"></script></body></html>"""

NAMES = {"uploaded": "올림", "writing": "대본 쓰는 중", "review": "대본 확인", "voicing": "목소리 받는 중", "ready": "완성"}
STEPS = ["슬라이드 올림", "대본 쓰기", "대본 확인", "목소리 받기", "완성"]
STEP_AT = {"uploaded": 1, "writing": 1, "review": 2, "voicing": 3, "ready": 5}


def _mmss(sec: float) -> str:
    return f"{int(sec // 60)}:{int(sec % 60):02d}"


def card(l, res: dict) -> dict:
    """홈의 강의 한 줄 — 완성된 강의는 타임라인 띠(챕터 비율 · 문제 자리 · 푼 문제)를 그린다."""
    c = {"title": l["title"], "href": f"/l/{l['id']}", "state": NAMES[l["status"]], "live": l["status"] in ("writing", "voicing"),
         "meta": f"{l['pages']}쪽", "strip": None, "dots": [], "line": "", "action": "", "primary": False}
    if l["status"] == "ready" and l["compiled"] and l["durs"]:
        comp, durs = json.loads(l["compiled"]), json.loads(l["durs"])
        starts, t = [], 0.5
        for d in durs:
            starts.append(t)
            t += d + 0.45
        total = t + 0.5
        marks = [starts[bi] for bi, _ in comp["chapters"]] + [total]
        tried = {s["key"]: [res.get(f"{s['key']}.{k}") for k in range(len(s["items"]))] for s in comp["stops"]}
        done_until = max([starts[min(s["at"], len(starts) - 1)] for s in comp["stops"] if all(v is not None for v in tried[s["key"]])], default=0)
        c["strip"] = [(round(marks[i + 1] - marks[i], 1), marks[i + 1] <= done_until + 1) for i in range(len(marks) - 1)]
        for s in comp["stops"]:
            v = tried[s["key"]]
            x = 100 * (starts[s["at"]] if s["at"] < len(starts) else total) / total
            c["dots"].append((round(x, 2), "" if any(a is None for a in v) else "ok" if all(a == 1 for a in v) else "no"))
        n = sum(len(s["items"]) for s in comp["stops"])
        solved = sum(1 for v in tried.values() for a in v if a is not None)
        right = sum(1 for v in tried.values() for a in v if a == 1)
        c.update(href=f"/l/{l['id']}/play", meta=f"{l['pages']}쪽 {_mmss(total)}", action="이어 보기" if solved else "보기", primary=True,
                 line=f"문제 {n}개 중 {solved}개 풀었고 {right}개 맞았어요." if solved else f"챕터 {len(comp['chapters'])}개, 문제 {n}개가 기다리고 있어요.")
    elif l["status"] == "review":
        c.update(line="대본이 나왔어요. 읽어 보고 목소리를 받으세요.", action="대본 확인", primary=True)
    elif c["live"]:
        c.update(line=l["progress"] or "차례를 기다리는 중이에요.", action="진행 보기")
    else:
        c.update(line=(l["error"] or "대본을 아직 쓰지 않았어요.")[:120], action="열기")
    return c



def create_app() -> Flask:
    init()
    app = Flask(__name__, static_folder="static")
    app.secret_key = (DATA / "secret.key").read_bytes()
    app.config.update(MAX_CONTENT_LENGTH=MAX_PDF + 1024 * 1024, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      SESSION_COOKIE_SECURE=os.environ.get("MAJORKIT_INSECURE") != "1", PERMANENT_SESSION_LIFETIME=dt.timedelta(days=90))
    threading.Thread(target=worker, daemon=True).start()

    def page(tpl, **kw):
        return render_template_string(tpl, base=app.jinja_env.from_string(BASE), spent=spent(), cap=cap(), csrf=session.get("csrf", ""), names=NAMES, v=__version__,
                                      steps=STEPS, **kw)

    @app.before_request
    def gate():
        if request.endpoint in ("login", "static", "health") or session.get("in"):
            if request.method == "POST" and request.endpoint != "login":
                tok = request.form.get("csrf") or request.headers.get("X-CSRF") or ""
                if not hmac.compare_digest(tok, session.get("csrf", "")):
                    abort(400)
            return None
        return redirect(url_for("login"))

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        if request.endpoint not in ("static", "audio", "sample"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/health")
    def health():
        return "ok"

    @app.route("/login", methods=["GET", "POST"])
    def login():
        err = ""
        if request.method == "POST":
            with db() as con:
                con.execute("delete from fails where at < ?", (time.time() - 900,))
                n = con.execute("select count(*) c from fails").fetchone()["c"]
            if n >= 8:
                err = "틀린 시도가 많아요 — 15분 뒤에 다시 해 주세요."
            elif key_ok(request.form.get("key", "")):
                session.clear()
                session.permanent = True
                session.update({"in": 1, "csrf": secrets.token_urlsafe(16)})
                return redirect("/")
            else:
                with db() as con:
                    con.execute("insert into fails values(?)", (time.time(),))
                time.sleep(1)
                err = "키가 맞지 않아요."
        return page(LOGIN, err=err)

    @app.get("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    def home():
        return home_page()

    def home_page(msg: str = "", code: int = 200):
        with db() as con:
            rows = con.execute("select * from lectures order by created desc").fetchall()
            res: dict = {}
            for r in con.execute("select lecture, key, val from results"):
                res.setdefault(r["lecture"], {})[r["key"]] = r["val"]
        cards = [card(l, res.get(l["id"], {})) for l in rows]
        cards.append({"title": "Buffer Overflow", "href": "/sample/buffer-overflow/", "state": "견본", "live": False, "meta": "29쪽 23:07", "strip": [(1, False)], "dots": [],
                      "line": "손으로 만든 견본이에요. 풀이 기록은 이 브라우저에만 남아요.", "action": "보기", "primary": not rows})
        return page(HOME, cards=cards, msg=msg, models=ai.MODELS, default=ai.DEFAULT_MODEL, ai_ready=ai.key_ready(), tts_ready=tts.ready(), max_pages=MAX_PAGES), code

    def lecture(lid):
        with db() as con:
            row = con.execute("select * from lectures where id=?", (lid,)).fetchone()
        if not row:
            abort(404)
        return row

    @app.post("/upload")
    def upload():
        f = request.files.get("pdf")
        data = f.read(MAX_PDF + 1) if f else b""
        if not data.startswith(b"%PDF") or len(data) > MAX_PDF:
            return home_page("PDF 파일이 아니거나 40MB를 넘어요. 슬라이드를 PDF로 저장해서 다시 올려 주세요.", 400)
        lid = "l_" + secrets.token_hex(5)
        (DATA / "pdf" / f"{lid}.pdf").write_bytes(data)
        try:
            n = len(_slides(lid, images=False))
        except Exception:                                            # noqa: BLE001 — 읽지 못하는 PDF
            (DATA / "pdf" / f"{lid}.pdf").unlink(missing_ok=True)
            return home_page("이 PDF를 읽지 못했어요. 암호가 걸려 있거나 파일이 깨졌을 수 있어요.", 400)
        if n > MAX_PAGES:
            (DATA / "pdf" / f"{lid}.pdf").unlink(missing_ok=True)
            return home_page(f"슬라이드가 {n}쪽이에요. {MAX_PAGES}쪽까지 올릴 수 있으니 나눠서 올려 주세요.", 400)
        model = request.form.get("model") if request.form.get("model") in ai.MODELS else ai.DEFAULT_MODEL
        title = Path(f.filename or "강의").stem[:60] or "강의"
        with db() as con:
            con.execute("insert into lectures(id, title, status, model, created, pages) values(?,?,?,?,?,?)",
                        (lid, title, "writing", model, dt.datetime.utcnow().isoformat(timespec="seconds"), n))
        _wake.set()
        return redirect(f"/l/{lid}")

    @app.get("/l/<lid>")
    def view(lid):
        l = lecture(lid)
        if l["status"] in ("review", "ready") and l["script"]:
            script = json.loads(l["script"])
            return page(REVIEW, l=l, script=script, n=build.counts(script), saved=request.args.get("saved"), at=STEP_AT[l["status"]])
        return page(STATUS, l=l, at=STEP_AT[l["status"]])

    @app.get("/l/<lid>/status.json")
    def status(lid):
        l = lecture(lid)
        return jsonify(status=l["status"], progress=l["progress"] or "")

    @app.post("/l/<lid>/start")
    def start(lid):
        l = lecture(lid)
        if l["status"] == "uploaded":
            _set(lid, status="writing", error="")
            _wake.set()
        return redirect(f"/l/{lid}")

    @app.get("/l/<lid>/script.json")
    def script_json(lid):
        return app.response_class(lecture(lid)["script"] or "{}", mimetype="application/json")

    @app.post("/l/<lid>/script")
    def save_script(lid):
        l = lecture(lid)
        if l["status"] not in ("review", "ready") or not l["script"]:
            abort(409)
        raw = (request.form.get("json") or "").strip()
        try:
            if raw:
                script = json.loads(raw)
            else:
                script = json.loads(l["script"])
                for ci, ch in enumerate(script["chapters"]):
                    for bi, b in enumerate(ch["beats"]):
                        new = request.form.get(f"say.{ci}.{bi}")
                        if new is not None and "quiz" not in b and new.strip() and new.strip() != b["say"]:
                            b["say"] = new.strip()
                            b["tts"] = new.strip()
            build.compile_lecture(script)
        except (ValueError, KeyError, TypeError) as e:
            _set(lid, error="저장하지 못했어요 — " + str(e)[:500])
            return redirect(f"/l/{lid}")
        _set(lid, script=json.dumps(script, ensure_ascii=False), title=script.get("title") or l["title"], status="review", error="")
        return redirect(f"/l/{lid}?saved=1")

    @app.post("/l/<lid>/make")
    def make(lid):
        l = lecture(lid)
        if l["status"] in ("review", "ready") and l["script"]:
            _set(lid, status="voicing", error="", progress="")
            _wake.set()
        return redirect(f"/l/{lid}")

    @app.get("/l/<lid>/play")
    def play(lid):
        l = lecture(lid)
        if not l["durs"] or not l["compiled"]:
            return redirect(f"/l/{lid}")
        comp = json.loads(l["compiled"])
        with db() as con:
            res = {r["key"]: r["val"] for r in con.execute("select key, val from results where lecture=?", (lid,))}
        data = {"id": lid, "title": comp["title"], "beats": comp["beats"], "chapters": comp["chapters"], "stops": comp["stops"], "durs": json.loads(l["durs"]),
                "results": res, "result_url": f"/l/{lid}/result", "csrf": session.get("csrf", "")}
        mp3 = DATA / "audio" / f"{lid}.mp3"
        return render_template_string(PLAYER, lec={"id": lid, "title": comp["title"]}, v=__version__, av=int(mp3.stat().st_mtime) if mp3.exists() else 0,
                                      data=json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))

    @app.get("/l/<lid>/audio.mp3")
    def audio(lid):
        lecture(lid)
        path = DATA / "audio" / f"{lid}.mp3"
        if not path.exists():
            abort(404)
        return send_file(path.resolve(), mimetype="audio/mpeg", conditional=True, max_age=3600)

    @app.post("/l/<lid>/result")
    def result(lid):
        lecture(lid)
        d = request.get_json(silent=True) or {}
        key, val = str(d.get("key") or "")[:40], 1 if d.get("val") == 1 else 0
        if not key:
            abort(400)
        with db() as con:
            con.execute("insert or ignore into results(lecture, key, val, at) values(?,?,?,?)", (lid, key, val, dt.datetime.utcnow().isoformat(timespec="seconds")))
        return jsonify(ok=True)

    @app.post("/l/<lid>/delete")
    def delete(lid):
        lecture(lid)
        if request.form.get("sure"):
            with db() as con:
                con.execute("delete from lectures where id=?", (lid,))
                con.execute("delete from results where lecture=?", (lid,))
            for p in (DATA / "pdf" / f"{lid}.pdf", DATA / "audio" / f"{lid}.mp3"):
                p.unlink(missing_ok=True)
        return redirect("/")

    @app.get("/sample/<name>/")
    @app.get("/sample/<name>/<path:rest>")
    def sample(name, rest="index.html"):
        root = (Path(__file__).parent / "samples").resolve()
        path = (root / name / rest).resolve()
        if root not in path.parents or not path.is_file():
            abort(404)
        if path.name == "index.html":      # 견본은 조각 파일 — 문서로 감싸서
            return ('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
                    "<style>body{margin:0}img{max-width:100%}[hidden]{display:none!important}</style></head><body>" + path.read_text(encoding="utf-8") + "</body></html>")
        return send_file(path, conditional=True, max_age=3600)

    return app
