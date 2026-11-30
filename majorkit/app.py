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
            _set(row["id"], status=back, error=str(e)[:600], progress="")


# ---------------------------------------------------------------- 웹
BASE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{% block title %}MajorKit{% endblock %}</title><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;700&family=Noto+Sans+KR:wght@400;500;700;900&display=swap">
<style>:root{--bg:#f6efe1;--card:#fff;--ink:#2d2a3a;--dim:#857e6e;--line:#e6dcc6;--blue:#3f6fe6;--red:#d23c41;--green:#23915a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 "Noto Sans KR",sans-serif;padding:16px max(16px,env(safe-area-inset-right)) 48px max(16px,env(safe-area-inset-left))}
main{max-width:860px;margin:0 auto;display:grid;gap:14px}h1{font-size:24px;margin:6px 0}h2{font-size:18px;margin:10px 0 4px}a{color:var(--blue)}
.card{background:var(--card);border:2px solid var(--line);border-radius:16px;padding:16px;display:grid;gap:10px}
.btn{font:700 15px "Noto Sans KR",sans-serif;padding:9px 16px;border-radius:10px;border:2px solid var(--line);background:#fff;color:var(--ink);cursor:pointer;min-height:44px;text-decoration:none;display:inline-flex;align-items:center}
.btn.pri{background:var(--blue);border-color:var(--blue);color:#fff}.btn.danger{color:var(--red)}
input[type=text],input[type=password],select,textarea{font:inherit;padding:9px 12px;border-radius:10px;border:2px solid var(--line);width:100%;background:#fff;color:var(--ink)}
textarea{font:14px/1.5 "IBM Plex Mono",monospace;min-height:90px}.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.dim{color:var(--dim);font-size:14px}
.err{background:#ffdcd8;border-radius:12px;padding:10px 14px;white-space:pre-wrap}.ok{background:#d6f5e2;border-radius:12px;padding:10px 14px}
.tag{display:inline-block;font-size:12px;font-weight:900;padding:2px 10px;border-radius:999px;background:var(--line)}.bar{height:12px;border-radius:6px;background:var(--line);overflow:hidden}.bar i{display:block;height:100%;background:var(--blue)}
code{font:700 .93em "IBM Plex Mono",monospace;background:#f1e8d4;padding:1px 5px;border-radius:5px}</style></head><body><main>
<div class="row"><a href="/" style="font-weight:900;font-size:20px;text-decoration:none;color:var(--ink)">MajorKit</a><span class="dim" style="margin-left:auto">{% if session.get('in') %}AI 이번 달 ${{ '%.2f'|format(spent) }} / ${{ '%g'|format(cap) }} · <a href="/logout">나가기</a>{% endif %}</span></div>
{% block body %}{% endblock %}</main></body></html>"""

LOGIN = """{% extends base %}{% block body %}<form class="card" method="post"><h1>들어가기</h1>
{% if err %}<div class="err">{{ err }}</div>{% endif %}<input type="password" name="key" placeholder="키" autocomplete="current-password" autofocus>
<button class="btn pri">들어가기</button><p class="dim">키를 잊었으면 서버 콘솔에서 <code>python -m majorkit key</code>로 새로 만들어요.</p></form>{% endblock %}"""

HOME = """{% extends base %}{% block body %}
<form class="card" method="post" action="/upload" enctype="multipart/form-data"><h2>강의 슬라이드 올리기</h2><input type="hidden" name="csrf" value="{{ csrf }}">
<input type="file" name="pdf" accept="application/pdf" required>
<div class="row"><select name="model" style="width:auto">{% for k, v in models.items() %}<option value="{{ k }}" {{ 'selected' if k == default }}>{{ v[0] }}</option>{% endfor %}</select><button class="btn pri">올리고 대본 쓰기</button></div>
{% if not ai_ready %}<div class="err">Claude API 키가 서버에 없어요 — <code>fly secrets set ANTHROPIC_API_KEY=…</code></div>{% endif %}
{% if not tts_ready %}<div class="err">ElevenLabs 키 · 목소리 ID가 서버에 없어요 — <code>ELEVENLABS_API_KEY</code> · <code>MAJORKIT_VOICE</code></div>{% endif %}
<p class="dim">PDF {{ max_pages }}쪽 · 40MB까지. 대본이 나오면 먼저 읽어 보고 고친 다음 목소리를 받아요. 교수님 자료는 본인 공부용으로만.</p></form>
<div class="card"><h2>강의</h2>{% for l in lectures %}<div class="row"><a href="/l/{{ l.id }}" style="font-weight:700">{{ l.title }}</a><span class="tag">{{ names[l.status] }}</span>
<span class="dim">{{ l.pages }}쪽 · {{ l.created[:10] }}</span></div>{% else %}<p class="dim">아직 올린 강의가 없어요.</p>{% endfor %}
<div class="row"><a href="/sample/buffer-overflow/" style="font-weight:700">Buffer Overflow (손으로 만든 견본)</a><span class="tag">견본</span></div></div>{% endblock %}"""

STATUS = """{% extends base %}{% block title %}{{ l.title }}{% endblock %}{% block body %}<div class="card"><h1>{{ l.title }}</h1>
{% if l.error %}<div class="err">{{ l.error }}</div>{% endif %}
{% if l.status in ('writing','voicing') %}<p><b>{{ names[l.status] }}</b> — <span id="pg">{{ l.progress or '차례 기다리는 중' }}</span></p><div class="bar"><i id="pb" style="width:5%"></i></div>
<p class="dim">이 화면을 열어 두면 서버가 꺼지지 않아요. 닫았다가 다시 열어도 하던 곳부터 이어서 해요.</p>
<script>setInterval(function(){fetch('/l/{{ l.id }}/status.json').then(function(r){return r.json()}).then(function(d){if(d.status!=='{{ l.status }}'){location.reload();return}
document.getElementById('pg').textContent=d.progress||'차례 기다리는 중';var m=/(\\d+)\\/(\\d+)/.exec(d.progress||'');if(m)document.getElementById('pb').style.width=Math.max(5,100*m[1]/m[2])+'%'})},3000)</script>
{% else %}<form method="post" action="/l/{{ l.id }}/start" class="row"><input type="hidden" name="csrf" value="{{ csrf }}"><button class="btn pri">{{ '이어서 쓰기' if l.parts else '대본 쓰기' }}</button></form>{% endif %}
<form method="post" action="/l/{{ l.id }}/delete" onsubmit="return this.sure.checked" class="row"><input type="hidden" name="csrf" value="{{ csrf }}"><label class="dim"><input type="checkbox" name="sure"> 이 강의를 지워요</label><button class="btn danger">지우기</button></form></div>{% endblock %}"""

REVIEW = """{% extends base %}{% block title %}{{ l.title }}{% endblock %}{% block body %}
<div class="card"><h1>{{ l.title }}</h1>{% if l.error %}<div class="err">{{ l.error }}</div>{% endif %}{% if saved %}<div class="ok">저장했어요.</div>{% endif %}
<p>대본 {{ n.beats }}줄 · 읽을 글 {{ '{:,}'.format(n.chars) }}자 · 문제 기본 {{ n.problems[1] }} · 응용 {{ n.problems[2] }} · 심화 {{ n.problems[3] }} · 공책 {{ n.problems[4] }} · AI 비용 ${{ '%.2f'|format(l.spent) }}</p>
<form method="post" action="/l/{{ l.id }}/make" class="row"><input type="hidden" name="csrf" value="{{ csrf }}"><button class="btn pri">{{ '목소리 다시 받고 만들기' if l.durs else '목소리 받고 만들기' }}</button>{% if l.durs %}<a class="btn" href="/l/{{ l.id }}/play">보기</a>{% endif %}</form>
<p class="dim">먼저 아래 대본과 문제를 읽어 보세요. 틀린 설명은 고친 뒤에 목소리를 받아야 크레딧을 아껴요. <b>보충 · 비유 · 생각 넓히기</b> 표시는 슬라이드에 없는 내용이에요.</p></div>
<form method="post" action="/l/{{ l.id }}/script" class="card"><input type="hidden" name="csrf" value="{{ csrf }}">
{% for ch in script.chapters %}{% set ci = loop.index0 %}<h2>{{ ch.slides }}{{ '쪽 · ' if ch.slides }}{{ ch.title }}</h2>
{% for b in ch.beats %}{% set bi = loop.index0 %}{% if b.quiz %}<div class="dim"><span class="tag">영상 속 문제</span> {{ b.quiz.q }} → 정답 {{ 'ABCD'[b.quiz.a] }}. {{ b.quiz.o[b.quiz.a] }}</div>
{% else %}<div><span class="tag">{{ b.scene.badge or b.scene.type }}</span> <span class="dim">{{ b.scene.title }}</span><textarea name="say.{{ ci }}.{{ bi }}" rows="2" style="font:15px/1.5 'Noto Sans KR',sans-serif;min-height:0">{{ b.say }}</textarea></div>{% endif %}{% endfor %}
{% for p in ch.problems or [] %}<div class="dim"><span class="tag">{{ ['','기본','응용','심화','공책'][p.lv] }}</span> {{ p.q }}{% if p.o %} → 정답 {{ 'ABCD'[p.a] }}. {{ p.o[p.a] }}{% endif %}</div>{% endfor %}{% endfor %}
<details><summary>전체 JSON 고치기 (문제 · 장면 · 읽을 글)</summary><p class="dim">여기에 글을 넣으면 위 칸 대신 이 JSON으로 저장해요.</p><textarea name="json" rows="16" placeholder="비워 두면 위 칸의 자막만 저장"></textarea>
<p class="dim">지금 JSON: <a href="/l/{{ l.id }}/script.json">내려받기</a></p></details>
<div class="row"><button class="btn pri">저장</button></div><p class="dim">자막(say)을 고치면 읽을 글(tts)도 같은 글로 바뀌어요 — 영어 발음을 따로 적으려면 JSON에서 tts를 고쳐요.</p></form>
<form method="post" action="/l/{{ l.id }}/delete" onsubmit="return this.sure.checked" class="card row"><input type="hidden" name="csrf" value="{{ csrf }}"><label class="dim"><input type="checkbox" name="sure"> 이 강의를 지워요</label><button class="btn danger">지우기</button></form>{% endblock %}"""

PLAYER = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>{{ lec.title }} — MajorKit</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;700&family=Noto+Sans+KR:wght@400;500;700;900&display=swap"><link rel="stylesheet" href="/static/player.css?v={{ v }}">
<style>body{margin:0}[hidden]{display:none!important}#stage h1 em{font-style:normal;color:var(--blue)}#stage code.mono{background:#0000000d;padding:0 5px;border-radius:5px}.o code,.qq code,.why code,.sol code{font:700 .95em "IBM Plex Mono",monospace;background:#f1e8d4;padding:1px 5px;border-radius:5px}</style></head><body>
<div class="pw"><div class="ctl"><a href="/" style="font-weight:900;color:inherit;text-decoration:none">MajorKit</a><span style="font-weight:700">{{ lec.title }}</span><a href="/l/{{ lec.id }}" style="margin-left:auto;font-size:14px">대본 고치기</a></div>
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


def create_app() -> Flask:
    init()
    app = Flask(__name__, static_folder="static")
    app.secret_key = (DATA / "secret.key").read_bytes()
    app.config.update(MAX_CONTENT_LENGTH=MAX_PDF + 1024 * 1024, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      SESSION_COOKIE_SECURE=os.environ.get("MAJORKIT_INSECURE") != "1", PERMANENT_SESSION_LIFETIME=dt.timedelta(days=90))
    threading.Thread(target=worker, daemon=True).start()

    def page(tpl, **kw):
        return render_template_string(tpl, base=app.jinja_env.from_string(BASE), spent=spent(), cap=cap(), csrf=session.get("csrf", ""), names=NAMES, **kw)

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
        with db() as con:
            rows = con.execute("select * from lectures order by created desc").fetchall()
        return page(HOME, lectures=rows, models=ai.MODELS, default=ai.DEFAULT_MODEL, ai_ready=ai.key_ready(), tts_ready=tts.ready(), max_pages=MAX_PAGES)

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
            return page(HOME, lectures=[], models=ai.MODELS, default=ai.DEFAULT_MODEL, ai_ready=True, tts_ready=True, max_pages=MAX_PAGES), 400
        lid = "l_" + secrets.token_hex(5)
        (DATA / "pdf" / f"{lid}.pdf").write_bytes(data)
        try:
            n = len(_slides(lid, images=False))
        except Exception:                                            # noqa: BLE001 — 읽지 못하는 PDF
            (DATA / "pdf" / f"{lid}.pdf").unlink(missing_ok=True)
            abort(400)
        if n > MAX_PAGES:
            (DATA / "pdf" / f"{lid}.pdf").unlink(missing_ok=True)
            abort(400)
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
            return page(REVIEW, l=l, script=script, n=build.counts(script), saved=request.args.get("saved"))
        return page(STATUS, l=l)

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
