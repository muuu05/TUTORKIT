"""tutorkit 웹 서비스 — 학생별 코드로 들어와 수업 페이지·변형 숙제를 하고, 기록이 자동으로 쌓인다.

    tutorkit web init --data webdata      # 처음 한 번: 저장소 · 비밀 · 선생님 키(한 번만 보여 줌)
    tutorkit web serve --data webdata     # 내 컴퓨터에서 시험 (http://127.0.0.1:8000)
    배포: wsgi.py (PythonAnywhere) 또는 Dockerfile (Fly.io) — docs/WEB.md

화면
    /            학생: 코드 입력 → 내 과제 목록
    /a/<과제>     학생: 수업 페이지 · 숙제 (코드를 넣은 기기에서만)
    /t           선생님: 과제별로 누가 했는지 · 점수 · 다시 본 횟수 · 문항별 정답률, 학생 관리, 내보내기
    /api/t/…     명령줄용 (tutorkit web assign · status · sync) — 선생님 키로
"""

from __future__ import annotations

import datetime as dt
import os
import secrets
from pathlib import Path

from . import db
from .security import hash_key, new_teacher_key

SECRET_FILE = "secret.key"


def data_dir(data: str | Path | None = None) -> Path:
    return Path(data or os.environ.get("TUTORKIT_WEB_DATA") or "webdata").expanduser()


def prepare(data: str | Path | None = None) -> Path:
    """저장소 준비 (데이터베이스 · 비밀 · 코드 소금). 선생님 키는 만들지 않는다 — 여러 번 불러도 안전."""
    d = data_dir(data)
    d.mkdir(parents=True, exist_ok=True)
    secret = d / SECRET_FILE
    if not secret.exists():
        secret.write_text(secrets.token_hex(32), encoding="utf-8")
        try:
            os.chmod(secret, 0o600)
        except OSError:
            pass
    con = db.connect(d / db.DB_NAME)
    try:
        db.init(con)
        if not db.get_meta(con, "code_pepper"):
            db.set_meta(con, "code_pepper", secrets.token_hex(32))
    finally:
        con.close()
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


def create_app(data: str | Path | None = None, dev: bool = False, testing: bool = False):
    from flask import Flask, g
    from werkzeug.middleware.proxy_fix import ProxyFix

    from ..render import TEMPLATES, rich
    from ..render.variants import stem
    from . import student, teacher

    d = data_dir(data)
    if not (d / db.DB_NAME).exists() or not (d / SECRET_FILE).exists():
        raise RuntimeError(f"서버 저장소가 없습니다 ({d}) — 먼저 `tutorkit web init --data {d}`")
    app = Flask("tutorkit.web", template_folder=str(TEMPLATES), static_folder=str(TEMPLATES / "web" / "static"),
                static_url_path="/static")
    app.config.update(
        SECRET_KEY=(d / SECRET_FILE).read_text(encoding="utf-8").strip(), DATA=str(d), DB=str(d / db.DB_NAME),
        SESSION_COOKIE_NAME="tk", SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=not dev, PERMANENT_SESSION_LIFETIME=dt.timedelta(days=180),
        MAX_CONTENT_LENGTH=25 * 1024 * 1024, TESTING=testing, TEMPLATES_AUTO_RELOAD=dev, JSON_AS_ASCII=False)
    proxies = int(os.environ.get("TUTORKIT_WEB_PROXIES", "0" if dev or testing else "1"))
    if proxies:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxies, x_proto=proxies, x_host=proxies)

    env = app.jinja_env
    env.autoescape = True                      # .html.j2도 반드시 자동 이스케이프
    env.trim_blocks = env.lstrip_blocks = True
    env.filters.update(rich=rich, stem=stem, kst=db.kst_short)
    env.globals.update(circled=("①", "②", "③", "④", "⑤"))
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
                     "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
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
    app.register_blueprint(student.bp)
    app.register_blueprint(teacher.bp)
    app.register_blueprint(teacher.api)
    return app


def get_db():
    from flask import current_app, g

    if "con" not in g:
        g.con = db.connect(current_app.config["DB"])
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
