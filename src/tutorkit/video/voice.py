"""목소리 부품 — 비트마다 읽을 문장을 음성 파일로 바꾼다.

    auto                환경 변수 TUTORKIT_VOICE가 있으면 그것. 없으면 data/voices.json의 engine
                        (elevenlabs면 API 키가 있을 때) → Supertonic이 깔려 있으면 supertonic → silent (기본값).
                        목소리를 못 만들면(모델 내려받기 실패 등) 자막으로 계속
    silent              목소리 없음 (자막 + 효과음). 비트 길이는 글자 수로 추정
    recorded:폴더       선생님이 녹음한 파일 — 파일 이름은 '장면-비트' 번호 (예: 03-02.m4a)
                        `tutorkit video ... --script-only`가 만드는 녹음 대본에 이름과 읽을 문장이 나온다
    supertonic[:M4]     MAJOR와 같은 방식의 합성 목소리 (선생님 PC에서, pip install supertonic) — supertonic.py
                        :M4를 붙이면 그 대본만 해설 목소리를 바꾼다 (인물 목소리 · 빠르기 · 발음은 data/voices.json)
    elevenlabs[:ID]     유료 합성 목소리 ElevenLabs v4 (API 키는 환경 변수 ELEVENLABS_API_KEY) — elevenlabs.py

새 방식은 Voice를 상속해 audio_for만 구현하면 된다 (대사 비트는 speaker = 인물 ID, tone = 말투).
"""

from __future__ import annotations

from pathlib import Path

from .model import Script

AUDIO_EXT = (".wav", ".mp3", ".m4a", ".ogg", ".aac", ".flac")


class Voice:
    """기본: 목소리 없음."""

    name = "silent"
    note = ""                 # auto가 다른 방식으로 바꾼 까닭 (명령이 알려 줌)
    pause: float | None = None    # 문장 사이 쉬는 시간(초, voices.json의 pause) — None이면 timeline의 기본값

    def prepare(self, script: Script) -> None:
        """비트를 읽기 전에 한 번 — 대본 전체를 보고 정할 것 (인물 목소리 배정 등)."""

    def audio_for(self, scene: int, beat: int, text: str, speaker: str = "", tone: str = "") -> Path | None:
        return None


class RecordedVoice(Voice):
    name = "recorded"

    def __init__(self, folder: str | Path):
        self.folder = Path(folder)
        if not self.folder.is_dir():
            raise ValueError(f"녹음 폴더가 없음: {self.folder}")

    def audio_for(self, scene: int, beat: int, text: str, speaker: str = "", tone: str = "") -> Path | None:
        stem = f"{scene + 1:02d}-{beat + 1:02d}"
        for ext in AUDIO_EXT:
            p = self.folder / f"{stem}{ext}"
            if p.exists():
                return p
        return None


def resolve(spec: str, voices=None) -> tuple[str, str]:
    """auto → (실제 방식, 안내).

    환경 변수 TUTORKIT_VOICE → 설정의 엔진(elevenlabs는 키가 있을 때) → supertonic(깔려 있으면) → silent.
    """
    import os

    spec = (spec or "auto").strip()
    if spec != "auto":
        return spec, ""
    env = os.environ.get("TUTORKIT_VOICE", "").strip()
    if env and env != "auto":
        return env, ""
    from .supertonic import supertonic_installed

    note = ""
    if voices is not None and getattr(voices, "engine", "") == "elevenlabs":
        from .elevenlabs import KEY_ENV, api_key

        if api_key():
            return "elevenlabs", ""
        note = f"ElevenLabs API 키(환경 변수 {KEY_ENV})가 없어서 "
    if supertonic_installed():
        return "supertonic", (note + "Supertonic으로 만듭니다") if note else ""
    return "silent", (note + "자막 + 효과음으로 만듭니다") if note else ""


def make_voice(spec: str, folder: str | Path | None = None, voices=None) -> Voice:
    """목소리 고르기. folder = 합성 목소리 파일을 둘 폴더, voices = data/voices.json 설정 (voices.load_settings).

    auto에서 다른 방식으로 바꿨으면 그 까닭을 돌려준 목소리의 note에 둔다 (명령이 알려 줌).
    """
    spec, note = resolve(spec, voices)
    v = _make(spec, folder, voices)
    v.note = note
    if voices is not None:
        v.pause = voices.pause
    return v


def _make(spec: str, folder: str | Path | None, voices) -> Voice:
    if spec == "silent":
        return Voice()
    if spec.startswith("recorded:"):
        return RecordedVoice(spec.split(":", 1)[1])
    if spec in ("supertonic", "elevenlabs") or spec.startswith(("supertonic:", "elevenlabs:")):
        if folder is None:
            raise ValueError("합성 목소리는 파일을 둘 폴더가 필요함")
        if spec.startswith("elevenlabs"):
            from .elevenlabs import ElevenLabsVoice

            return ElevenLabsVoice(folder, voice=spec.partition(":")[2], voices=voices)
        from .supertonic import SupertonicVoice

        return SupertonicVoice(folder, style=spec.partition(":")[2], voices=voices)
    raise ValueError(f"모르는 목소리 '{spec}' — auto · silent · recorded:폴더 · supertonic[:M4] · elevenlabs[:ID]")


def recording_guide(script: Script) -> str:
    """녹음 대본 — 파일 이름과 읽을 문장."""
    from .timeline import plain

    lines = [f"# {script.title} — 녹음 대본",
             "# 한 줄마다 파일 하나로 녹음해 같은 폴더에 두고 --voice recorded:폴더 로 렌더링하세요.",
             "# 파일 형식: wav · mp3 · m4a (휴대폰 음성 메모도 됨). (이름) 줄은 그 인물의 대사예요.", ""]
    names: dict[str, str] = {}
    for sc in script.scenes:
        for cid, c in ((sc.shot or {}).get("cast") or {}).items():
            names[cid] = c.get("name") or cid
    for si, sc in enumerate(script.scenes):
        for bi, b in enumerate(sc.beats):
            if b.say and not b.mute:               # mute 비트는 녹음하지 않는다 (자막만)
                who = f"({names.get(b.speaker, b.speaker)}) " if b.speaker else ""
                lines.append(f"{si + 1:02d}-{bi + 1:02d}  [{sc.title or sc.kind}]  {who}{plain(b.spoken or b.say)}")
    return "\n".join(lines) + "\n"
