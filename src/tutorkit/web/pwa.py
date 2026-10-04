"""웹 앱(PWA) — 홈 화면에 추가하면 앱처럼 열리고, 알림을 받는다. 스토어 · 앱 심사 없이.

    /manifest.webmanifest   앱 이름 · 아이콘 · 시작 화면 (이름은 환경 변수 TUTORKIT_APP_NAME, 기본 tutorkit)
    /sw.js                  서비스 워커 — 알림 보여 주기 · 누르면 과제 열기 · 인터넷이 끊겼을 때 안내 화면
    /offline                인터넷 끊김 안내 (학생 정보는 담지 않음 — 공용 기기에서도 안전하게 아무것도 저장하지 않는다)
"""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, make_response, render_template, send_from_directory

bp = Blueprint("pwa", __name__)


@bp.get("/manifest.webmanifest")
def manifest():
    name = current_app.config["APP_NAME"]
    icons = [{"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png"},
             {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png"},
             {"src": "/static/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}]
    resp = jsonify({"name": name, "short_name": name[:12], "lang": "ko", "start_url": "/", "scope": "/",
                    "id": "/", "display": "standalone", "background_color": "#fafaf7", "theme_color": "#fafaf7",
                    "description": "선생님이 보낸 수업 페이지와 숙제", "icons": icons})
    resp.headers["Content-Type"] = "application/manifest+json; charset=utf-8"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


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
