"""서버의 목소리 설정 — 폰에서 엔진 · 역할별 목소리 · 견본 듣기.

설정 파일은 서버 저장소의 voices.json (PC의 data/voices.json과 같은 모양 — `tutorkit web push --voices`로 옮길 수 있음).
ElevenLabs 키는 서버 비밀값(환경 변수 ELEVENLABS_API_KEY)으로만 — 화면에는 있는지만 보여 준다.
Voice Library 목소리는 내 목소리에 저장하지 않고 ID로 쓴다 (키에 '보이스 쓰기' 권한이 없어도 되게).
"""

from __future__ import annotations

from pathlib import Path

from ..video.voices import (
    LOOK_KO,
    LOOKS,
    PAUSE_CHOICES,
    PAUSE_DEFAULT,
    LookVoices,
    Role,
    VoiceSettings,
    load_settings,
    parse_pause,
    save_settings,
)

ROLES = ("narrator", *LOOKS)
ROLE_KO = {"narrator": "해설", **LOOK_KO}
# 역할별 견본 문장 — 해설은 한국어 + 영어가 섞인 설명, 인물은 지문 속 영어 대사
SAMPLE = {"narrator": "정답은 ① `less`! 5번 문장에서 나와요. 미나는 떨리는 손으로 발표 카드를 쥐었어요.",
          "boy": "I can't believe we actually won the game!", "girl": "What if I forget everything?",
          "man": "You don't have to be perfect.", "woman": "Take a deep breath and try again.",
          "grandpa": "When I was your age, we walked to school every day.",
          "grandma": "Come here, dear. Let me tell you a story."}
ENGINE_KO = {"elevenlabs": "ElevenLabs (유료 · 사람 같은 목소리)", "supertonic": "목소리 없음 (자막 + 효과음)"}


def settings(data: str | Path) -> VoiceSettings:
    return load_settings(Path(data))


def save(data: str | Path, vs: VoiceSettings) -> Path:
    return save_settings(Path(data), vs)


def key_ready() -> bool:
    from ..video.elevenlabs import api_key

    return bool(api_key())


def account() -> tuple[str, dict, str]:
    """요금제 (구분 free · paid · unknown, 받은 값, 까닭) — 크레딧 들지 않는 조회."""
    from ..video.elevenlabs import ElevenLabsClient, ElevenLabsError, plan_class

    try:
        sub = ElevenLabsClient(retries=1).subscription()
    except ElevenLabsError as e:
        return "unknown", {}, str(e)
    return plan_class(sub.get("tier")), sub, ""


def roles(vs: VoiceSettings) -> list[dict]:
    """역할 표 — ElevenLabs 설정 기준 (이름이 없으면 ID 앞부분)."""
    ev = vs.elevenlabs
    out = []
    for role in ROLES:
        if role == "narrator":
            voice, speed = (ev.narrator.voice, ev.narrator.speed) if ev.narrator else ("", 1.0)
        else:
            lv = ev.looks.get(role)
            voice, speed = (lv.voices[0], lv.speed) if lv else ("", 1.0)
        out.append({"role": role, "label": ROLE_KO[role], "voice": voice, "speed": speed,
                    "name": ev.names.get(voice) or (voice[:8] if voice else "")})
    return out


def set_role(vs: VoiceSettings, role: str, voice: str, name: str = "", speed: float | None = None) -> VoiceSettings:
    if role not in ROLES:
        raise ValueError(f"모르는 역할 {role}")
    ev = vs.elevenlabs
    names = dict(ev.names)
    if name:
        names[voice] = name
    if role == "narrator":
        sp = speed if speed is not None else (ev.narrator.speed if ev.narrator else 1.0)
        ev = ev.model_copy(update={"narrator": Role(voice=voice, speed=sp), "names": names})
    else:
        old = ev.looks.get(role)
        sp = speed if speed is not None else (old.speed if old else 1.0)
        looks = {**ev.looks, role: LookVoices(voices=[voice], speed=sp)}
        ev = ev.model_copy(update={"looks": looks, "names": names})
    return vs.with_engine("elevenlabs", ev)


def apply_plan(vs: VoiceSettings, plan: list[dict]) -> VoiceSettings:
    """voice popular의 고른 목록 → 설정 (엔진도 ElevenLabs로)."""
    for row in plan:
        if row.get("pick"):
            vs = set_role(vs, row["role"], row["pick"]["id"], row["pick"]["name"])
    return vs.model_copy(update={"engine": "elevenlabs"})


def set_engine(vs: VoiceSettings, engine: str, model: str = "") -> VoiceSettings:
    from ..video.voices import ELEVENLABS_MODELS

    if engine not in ENGINE_KO:
        raise ValueError("엔진은 elevenlabs 또는 supertonic(목소리 없음)")
    vs = vs.model_copy(update={"engine": engine})
    if model:
        if model not in ELEVENLABS_MODELS:
            raise ValueError(f"모르는 모델 {model}")
        vs = vs.with_engine("elevenlabs", vs.elevenlabs.model_copy(update={"model": model}))
    return vs


def pause_options(vs: VoiceSettings) -> list[dict]:
    """문장 사이 쉬는 시간 고르기 줄 — 짧게 · 보통 · 길게 (손으로 다른 값을 적어 둔 경우 그 값도 하나 더)."""
    rows = [{"value": v, "label": f"{n} ({v:g}초)" + (" — 기본" if v == PAUSE_DEFAULT else ""),
             "selected": abs(v - vs.pause) < 1e-6} for v, n in PAUSE_CHOICES]
    if not any(r["selected"] for r in rows):
        rows.append({"value": vs.pause, "label": f"직접 정한 값 ({vs.pause:g}초)", "selected": True})
    return rows


def set_pause(vs: VoiceSettings, value: str | float) -> VoiceSettings:
    """'짧게' · '보통' · '길게' 또는 초 단위 숫자(0~1.5)로 문장 사이 쉬는 시간을 바꾼다."""
    return vs.model_copy(update={"pause": parse_pause(value)})


def sample(data: str | Path, vs: VoiceSettings, role: str) -> dict:
    """그 역할 목소리로 견본 한 줄 → {"src": data URI, "text", "cost"} (받은 소리는 캐시 — 다시 들어도 다시 안 삼)."""
    from ..video.audio import data_uri
    from ..video.elevenlabs import ElevenLabsVoice

    r = next((x for x in roles(vs) if x["role"] == role), None)
    if r is None or not r["voice"]:
        raise ValueError(f"{ROLE_KO.get(role, role)} 목소리를 아직 정하지 않았어요")
    v = ElevenLabsVoice(Path(data) / "voice_cache" / "_samples", voice=r["voice"], voices=vs)
    clip, sr, sent = v.render(SAMPLE[role], r["voice"], r["speed"])
    return {"src": data_uri(clip, sr), "text": SAMPLE[role].replace("`", ""), "cost": v.cost_line(),
            "role": role, "name": r["name"]}
