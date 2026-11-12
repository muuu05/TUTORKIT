"""tutorkit 웹 서비스 — 학생별 코드로 들어와 수업 페이지·변형 숙제를 하고, 기록이 자동으로 쌓인다.

    tutorkit web init --data webdata      # 처음 한 번: 저장소 · 비밀 · 선생님 키(한 번만 보여 줌)
    tutorkit web serve --data webdata     # 내 컴퓨터에서 시험 (http://127.0.0.1:8000)
    배포: Dockerfile + fly.toml (Fly.io) 또는 wsgi.py (PythonAnywhere) — docs/WEB.md

화면
    /            학생: 코드 입력 → 내 과제 목록 (홈 화면에 추가하면 앱처럼 · 알림 켜기)
    /a/<과제>     학생: 수업 페이지 · 숙제 (코드를 넣은 기기에서만)
    /t           선생님: 과제별로 누가 했는지 · 점수 · 다시 본 횟수 · 문항별 정답률, 학생 관리, 학습 분석 DB
    /t/passages  선생님(폰): 지문 올리기 → 수업 페이지(목소리) · 변형 숙제 만들기 → 미리보기 → 배정 (studio.py)
    /api/t/…     명령줄용 (tutorkit web assign · status · sync) — 선생님 키로

저장소 폴더 (TUTORKIT_WEB_DATA)
    tutorkit.db    운영 DB — 학생(별칭 · 코드 해시) · 과제 · 시도 · 알림 주소
    analytics.db   학습 분석 DB — 별칭 없이 학생 ID로 모은 행동 기록 (analytics.py)
    secret.key     세션 서명 비밀 · vapid.pem 알림 서명 열쇠 — 둘 다 이 폴더에만 (채팅 · 저장소에 남기지 않음)
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import secrets
from pathlib import Path

from . import db
from .security import hash_key, new_teacher_key

SECRET_FILE = "secret.key"
VAPID_FILE = "vapid.pem"
log = logging.getLogger("tutorkit.web")


def data_dir(data: str | Path | None = None) -> Path:
    return Path(data or os.environ.get("TUTORKIT_WEB_DATA") or "webdata").expanduser()


def _push_module():
    try:
        from . import webpush
    except ImportError:                                  # cryptography가 없는 서버 — 알림만 꺼진다
        return None
    return webpush


def prepare(data: str | Path | None = None) -> Path:
    """저장소 준비 — 운영 DB · 학습 분석 DB · 비밀 · 코드 소금 · 알림 열쇠, 이전 판 옮기기.

    선생님 키는 만들지 않는다. 여러 번 불러도 안전하다 (서버를 켤 때마다 부른다).
    """
    d = data_dir(data)
    d.mkdir(parents=True, exist_ok=True)
    secret = d / SECRET_FILE
    if not secret.exists():
        secret.write_text(secrets.token_hex(32), encoding="utf-8")
        try:
            os.chmod(secret, 0o600)
        except OSError:
            pass
    db.init_analytics(d / db.ANALYTICS_NAME)
    con = db.connect(d / db.DB_NAME, d / db.ANALYTICS_NAME)
    try:
        db.init(con)
        if not db.get_meta(con, "code_pepper"):
            db.set_meta(con, "code_pepper", secrets.token_hex(32))
        from . import analytics

        moved = analytics.migrate_old_events(con)           # 2.0.0.dev4 → 운영 DB 안의 events를 학습 분석 DB로
        if moved:
            log.info("행동 기록 %d개를 학습 분석 DB로 옮김", moved)
        analytics.backfill(con)
        from .. import __version__
        from . import jobs, library

        if db.get_meta(con, "checked_version") != __version__:      # 새 판 — 규칙이 바뀌었을 수 있어 지문 검사를 다시
            log.info("지문 %d개를 지금 규칙으로 다시 검사", library.recheck(con))
            db.set_meta(con, "checked_version", __version__)
        stopped = jobs.stop_stale(con)                     # 서버가 다시 켜지기 전에 하던 만들기
        if stopped:
            log.info("멈춘 만들기 작업 %d개", stopped)
    finally:
        con.close()
    wp = _push_module()
    if wp is not None:
        wp.load_key(d / VAPID_FILE)
    return d


def store_exists(data: str | Path | None = None) -> bool:
    """저장소가 이미 있는지 — 키를 바꿀 때 엉뚱한 폴더에 새 저장소를 만들지 않으려고."""
    d = data_dir(data)
    return (d / db.DB_NAME).exists() and (d / SECRET_FILE).exists()


def has_teacher_key(data: str | Path | None = None) -> bool:
    con = db.connect(data_dir(data) / db.DB_NAME)
    try:
        return bool(db.get_meta(con, "teacher_key"))
    finally:
        con.close()


def set_teacher_key(data: str | Path | None = None) -> str:
    """선생님 키를 새로 만들어 해시만 저장하고, 키를 돌려준다 (이때 한 번만 알 수 있음)."""
    d = prepare(data)
    key = new_teacher_key()
    con = db.connect(d / db.DB_NAME)
    try:
        db.set_meta(con, "teacher_key", hash_key(key))
    finally:
        con.close()
    return key


def init_data(data: str | Path | None = None, rotate_key: bool = False) -> str | None:
    """처음 한 번: 준비 + (없으면) 선생님 키. 새로 만든 키를 돌려준다."""
    prepare(data)
    if rotate_key or not has_teacher_key(data):
        return set_teacher_key(data)
    return None


def _fromjson(text):
    try:
        return json.loads(text or "null") or []
    except ValueError:
        return []


def usd(x) -> str:
    """달러 표시 — 1센트가 안 되는 값은 셋째 자리까지 ('$0.00'이면 공짜처럼 보여서).
    Haiku는 지문 하나가 1센트 안팎."""
    x = float(x or 0)
    return f"${x:.3f}" if 0 < x < 0.01 else f"${x:.2f}"


def create_app(data: str | Path | None = None, dev: bool = False, testing: bool = False):
    from flask import Flask, g
    from werkzeug.middleware.proxy_fix import ProxyFix

    from ..model import source_label
    from ..render import TEMPLATES, en_pair, form, rich
    from ..render.variants import stem
    from . import inapp, pwa, student, studio, teacher

    d = data_dir(data)
    if not store_exists(d):
        raise RuntimeError(f"서버 저장소가 없습니다 ({d}) — 먼저 `tutorkit web init --data {d}`")
    prepare(d)                                             # 새 판으로 올린 뒤 처음 켤 때 표 · 옮기기
    app = Flask("tutorkit.web", template_folder=str(TEMPLATES), static_folder=str(TEMPLATES / "web" / "static"),
                static_url_path="/static")
    app.config.update(
        SECRET_KEY=(d / SECRET_FILE).read_text(encoding="utf-8").strip(), DATA=str(d), DB=str(d / db.DB_NAME),
        ANALYTICS=str(d / db.ANALYTICS_NAME), VAPID_KEY=str(d / VAPID_FILE),
        SESSION_COOKIE_NAME="tk", SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=not dev, PERMANENT_SESSION_LIFETIME=dt.timedelta(days=180),
        MAX_CONTENT_LENGTH=25 * 1024 * 1024, TESTING=testing, TEMPLATES_AUTO_RELOAD=dev, JSON_AS_ASCII=False,
        APP_NAME=os.environ.get("TUTORKIT_APP_NAME", "").strip() or "tutorkit",
        PUSH_SUBJECT=os.environ.get("TUTORKIT_WEB_URL", "").strip().rstrip("/") or None,
        PUSH_INLINE=testing, PUSH_ALLOW_ANY=False)
    wp = _push_module()
    app.config["PUSH_READY"] = wp is not None and (d / VAPID_FILE).exists()
    app.config["VAPID_PUBLIC"] = wp.public_key(wp.load_key(d / VAPID_FILE)) if app.config["PUSH_READY"] else ""
    proxies = int(os.environ.get("TUTORKIT_WEB_PROXIES", "0" if dev or testing else "1"))
    if proxies:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxies, x_proto=proxies, x_host=proxies)

    env = app.jinja_env
    env.autoescape = True                      # .html.j2도 반드시 자동 이스케이프
    env.trim_blocks = env.lstrip_blocks = True
    env.filters.update(rich=rich, stem=stem, kst=db.kst_short, en_pair=en_pair, form=form, usd=usd,
                       fromjson=_fromjson, src=source_label)
    from .. import __version__

    env.globals.update(circled=("①", "②", "③", "④", "⑤"), app_name=app.config["APP_NAME"], version=__version__,
                       **inapp.context())
    env.tests["hangul"] = lambda s: any("가" <= ch <= "힣" for ch in (s or ""))

    @app.teardown_appcontext
    def _close(_exc):
        con = g.pop("con", None)
        if con is not None:
            con.close()

    @app.after_request
    def _headers(resp):
        h = resp.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("Referrer-Policy", "same-origin")
        h.setdefault("X-Robots-Tag", "noindex, nofollow")
        h.setdefault("Content-Security-Policy",
                     "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                     "img-src 'self' data:; media-src 'self' data: blob:; font-src 'self' data:; "
                     "connect-src 'self'; worker-src 'self'; manifest-src 'self'; frame-ancestors 'none'; "
                     "base-uri 'none'; form-action 'self'")
        return resp

    @app.get("/robots.txt")
    def _robots():
        return "User-agent: *\nDisallow: /\n", 200, {"Content-Type": "text/plain; charset=utf-8"}

    from .security import RateLimiter

    app.extensions["tutorkit"] = {                        # 시도 횟수 제한 (앱마다 따로 — 서버 한 대 기준)
        "code": RateLimiter(20, 600), "code_all": RateLimiter(200, 600),     # 학생 코드: 기기별 · 서버 전체
        "login": RateLimiter(5, 600), "login_all": RateLimiter(30, 600),     # 선생님 키
        "api": RateLimiter(10, 600),
    }
    app.register_blueprint(pwa.bp)
    app.register_blueprint(student.bp)
    app.register_blueprint(teacher.bp)
    app.register_blueprint(studio.bp)
    app.register_blueprint(teacher.api)
    if app.config["PUSH_READY"] and not testing and os.environ.get("TUTORKIT_WEB_REMINDERS", "1") != "0":
        from . import notify

        notify.start_timer(app)                           # 마감 전날 알림 (10분마다 확인)
    return app


def get_db():
    """요청마다 연결 하나 — 운영 DB에 학습 분석 DB를 붙여서."""
    from flask import current_app, g

    if "con" not in g:
        g.con = db.connect(current_app.config["DB"], current_app.config["ANALYTICS"])
    return g.con


def limiter(name: str):
    from flask import current_app

    return current_app.extensions["tutorkit"][name]


def public_url(path: str) -> str:
    """학생에게 보낼 주소. TUTORKIT_WEB_URL이 있으면 그것으로, 없으면 요청 주소로 — 배포 서버면 늘 https."""
    from flask import current_app, request

    base = os.environ.get("TUTORKIT_WEB_URL", "").strip() or request.host_url
    base = base.rstrip("/")
    host = base.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
    local = host in ("localhost", "127.0.0.1") or host.startswith("192.168.") or host.startswith("10.")
    if base.startswith("http://") and not local and not current_app.config.get("TESTING"):
        base = "https://" + base[len("http://"):]
    return base + path
