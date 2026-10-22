"""카카오톡 안의 브라우저(인앱 브라우저) — 선생님 화면은 열지 않고, 학생 화면은 위에 [인터넷 앱으로 열기].

선생님 결정(2026-10-21): "카카오톡에서는 학생의 폰만 뜨게" → 학생 화면만 열리게.
카톡은 링크를 자기 안의 브라우저로 연다. 설치한 tutorkit 앱 · 폰 인터넷 앱과 로그인(쿠키)이 따로라
코드를 다시 넣어야 하고, 알림 · 홈 화면에 추가도 안 된다. 그래서
  - 선생님 화면(/t/…)은 카톡 안에서 열지 않는다 — 카톡 안에 선생님 키를 넣을 일이 없게. 인터넷 앱으로 여는 안내만.
  - 학생 화면은 그대로 열되, 맨 위에 [인터넷 앱으로 열기] (기록은 어디서 풀어도 같은 학생으로 쌓인다).
사용자 에이전트에 'KAKAOTALK'가 있고 휴대폰이면 카톡 안으로 본다 (PC 카톡은 휴대폰이 아니라 그대로 둔다).
밖으로 여는 주소 kakaotalk://web/openExternal?url=… 은 카카오 공식 문서에는 없고 개발자들이 널리 쓰는 방식이라
(2026-10-21 확인) 안 열리는 폰을 위해 메뉴 안내를 함께 둔다.
"""

from __future__ import annotations

from urllib.parse import quote

from flask import make_response, render_template, request

KAKAO = "KAKAOTALK"
PHONES = ("ANDROID", "IPHONE", "IPAD", "IPOD")


def in_kakao(ua: str | None = None) -> bool:
    ua = (request.headers.get("User-Agent", "") if ua is None else ua).upper()
    return KAKAO in ua and any(p in ua for p in PHONES)


def is_ios(ua: str | None = None) -> bool:
    ua = (request.headers.get("User-Agent", "") if ua is None else ua).upper()
    return any(p in ua for p in ("IPHONE", "IPAD", "IPOD"))


def open_external(url: str) -> str:
    """카톡 안에서 이 주소를 폰의 기본 인터넷 앱으로 (주소 전체를 한 덩어리로 인코딩)."""
    return "kakaotalk://web/openExternal?url=" + quote(url, safe="")


def teacher_blocked():
    """선생님 화면 대신 — 로그인 칸 없이 [인터넷 앱으로 열기]와 메뉴 안내."""
    resp = make_response(render_template("web/kakao_teacher.html.j2", out=open_external(request.url), ios=is_ios()))
    resp.headers["Cache-Control"] = "no-store"
    return resp


def context() -> dict:
    return {"in_kakao": in_kakao, "kakao_out": open_external, "kakao_ios": is_ios}
