"""만든 설정 기록 — 수업 페이지를 만들 때의 설정(버전 · 대본 종류 · 목소리 · 쉬는 시간 …)을 숫자 위주로 모은다.

수업 페이지의 cues["build"]에 들어가고, 과제로 올릴 때 학습 분석 DB의 contents.params에 저장된다.
나중에 "이 설정으로 만든 수업을 본 학생들은 어땠나"를 비교할 수 있는 바탕이다 (docs/WEB.md '학습 기록').

넣는 것: 버전 · 대본 종류 · 목소리 방식 · 모델 · 해설 목소리와 빠르기 · 쉬는 시간 · 장면/비트/글자 수 · 길이.
넣지 않는 것: 문장 · 지문 · 제목 · 학생 이름 — 학습 분석 DB에는 글을 두지 않는다 (web/analytics.py의 원칙).
"""

from __future__ import annotations

import json
import math
import re

from .. import __version__

# 허용하는 칸과 값의 모양 — 이 밖의 것은 버린다 (글이 새어 들어가지 않게)
_TEXT = re.compile(r"[A-Za-z0-9_.\-:]{1,40}")
KEYS: dict[str, type] = {
    "v": str,           # tutorkit 버전
    "script": str,      # passage(지문 해설) · anim(내용 애니메이션) · review(보충)
    "engine": str,      # silent · recorded · supertonic · elevenlabs
    "model": str,       # ElevenLabs 모델
    "voice": str,       # 해설 목소리 (Supertonic 이름 · ElevenLabs 목소리 ID)
    "speed": float,     # 해설 빠르기
    "en_speed": float,  # 영어 구절 빠르기
    "pause": float,     # 문장 사이 쉬는 시간(초)
    "scenes": int,
    "beats": int,       # 말이 있는 비트 수
    "voiced": int,      # 그중 목소리가 입혀진 비트 수
    "muted": int,       # 그중 소리 없이 자막만 나가는 비트 수 (이미 읽은 설명 · 정리 줄)
    "chars": int,       # 목소리로 읽는 글자 수
    "secs": float,      # 수업 길이(초)
}
_PAGE = re.compile(r'"build":\s*(\{[^{}]*\})')


def clean(raw: object) -> dict:
    """허용한 칸만, 값의 모양이 맞는 것만 남긴다."""
    if not isinstance(raw, dict):
        return {}
    out: dict = {}
    for k, kind in KEYS.items():
        v = raw.get(k)
        if kind is str:
            if isinstance(v, str) and _TEXT.fullmatch(v):
                out[k] = v
        elif kind is int:
            if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 10**7:
                out[k] = v
        elif isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v < 10**5:
            out[k] = round(float(v), 3)
    return out


def build_params(script, tl, voice, vs=None) -> dict:
    """만든 설정 → 기록할 칸들. script = video.model.Script, tl = 타임라인, voice = 쓴 목소리, vs = 목소리 설정."""
    from .timeline import LEAD, VPAD, plain

    engine = getattr(voice, "name", "") or "silent"
    beats = [b for sc in script.scenes for b in sc.beats if b.say]
    voiced = [b for b in beats if not b.mute]
    pause = getattr(voice, "pause", None)
    raw: dict = {"v": __version__, "script": script.mode, "engine": engine, "scenes": len(script.scenes),
                 "beats": len(beats), "voiced": tl.voiced, "muted": len(beats) - len(voiced),
                 "chars": sum(len(plain(b.spoken or b.say)) for b in voiced), "secs": round(tl.total, 1),
                 "pause": LEAD + VPAD if pause is None else pause}
    if vs is not None and engine in ("elevenlabs", "supertonic"):
        role = vs.narrator(engine)
        raw["en_speed"] = vs.en_speed
        if engine == "elevenlabs":
            raw["model"] = vs.elevenlabs.model
        if role is not None:
            raw["voice"], raw["speed"] = role.voice, role.speed
    return clean(raw)


def from_page(page: str | None) -> dict:
    """수업 페이지 HTML에서 만든 설정을 읽는다 (옛 페이지 · 없으면 빈 칸)."""
    m = _PAGE.search(page or "")
    if not m:
        return {}
    try:
        return clean(json.loads(m.group(1)))
    except ValueError:
        return {}
