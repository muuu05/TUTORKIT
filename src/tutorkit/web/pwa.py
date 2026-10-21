"""웹 앱(PWA) — 홈 화면에 추가하면 앱처럼 열리고, 알림을 받는다. 스토어 · 앱 심사 없이.

    /manifest.webmanifest   학생 앱 — 이름 · 아이콘 · 시작 화면 (이름은 환경 변수 TUTORKIT_APP_NAME, 기본 tutorkit)
    /t/manifest.webmanifest 선생님 앱 — 따로 설치(id · scope /t/), 아이콘을 누르면 바로 선생님 화면, 먹색 아이콘,
                            길게 누르면 바로 가기(가져오기 · 만들기 · 학생).
                            로그인 없이 읽힘 (브라우저가 쿠키 없이 가져감)
    /sw.js                  서비스 워커 — 알림 보여 주기 · 누르면 과제 열기 · 인터넷이 끊겼을 때 안내 화면
    /offline                인터넷 끊김 안내 (학생 정보는 담지 않음 — 공용 기기에서도 안전하게 아무것도 저장하지 않는다)
"""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, make_response, render_template, send_from_directory, url_for

bp = Blueprint("pwa", __name__)


def _icons(prefix: str = "") -> list[dict]:
    return [{"src": f"/static/{prefix}icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": f"/static/{prefix}icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": f"/static/{prefix}icon-maskable-512.png", "sizes": "512x512", "type": "image/png",
             "purpose": "maskable"}]


def _send(body: dict):
    resp = jsonify(body)
    resp.headers["Content-Type"] = "application/manifest+json; charset=utf-8"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


def teacher_name() -> str:
    return f"{current_app.config['APP_NAME']} 선생님"


@bp.get("/manifest.webmanifest")
def manifest():
    name = current_app.config["APP_NAME"]
    return _send({"name": name, "short_name": name[:12], "lang": "ko", "start_url": "/", "scope": "/",
                  "id": "/", "display": "standalone", "background_color": "#fafaf7", "theme_color": "#fafaf7",
                  "description": "선생님이 보낸 수업 페이지와 숙제", "icons": _icons()})


@bp.get("/t/manifest.webmanifest")
def teacher_manifest():
    """선생님 앱 — 학생 앱(scope /)과 따로 설치되게 id · scope를 /t/로.
    시작은 과제 현황 (로그인이 풀렸으면 로그인 화면)."""
    home = url_for("teacher.dashboard")
    name = teacher_name()
    shortcuts = [
        {"name": "모의고사 PDF에서 가져오기", "short_name": "가져오기", "url": url_for("studio.import_form")},
        {"name": "만들기 (지문 · 수업 페이지 · 숙제)", "short_name": "만들기", "url": url_for("studio.passages_page")},
        {"name": "학생", "short_name": "학생", "url": url_for("teacher.students_page")}]
    return _send({"name": name, "short_name": name[:12], "lang": "ko", "start_url": home, "scope": home, "id": home,
                  "display": "standalone", "background_color": "#fafaf7", "theme_color": "#fafaf7",
                  "description": "수업 자료 만들기 · 배정 · 학생 기록", "icons": _icons("teacher-"),
                  "shortcuts": shortcuts})


@bp.get("/sw.js")
def service_worker():
    resp = make_response(send_from_directory(current_app.static_folder, "sw.js", max_age=0))
    resp.headers["Content-Type"] = "text/javascript; charset=utf-8"
    resp.headers["Cache-Control"] = "no-cache"                   # 새 판이 바로 퍼지게
    return resp


@bp.get("/offline")
def offline():
    resp = make_response(render_template("web/offline.html.j2"))
    resp.headers["Cache-Control"] = "no-cache"
    return resp
