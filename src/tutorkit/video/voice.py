"""목소리 부품 — 비트마다 읽을 문장을 음성 파일로 바꾼다.

    silent              목소리 없음 (자막 + 효과음). 비트 길이는 글자 수로 추정
    recorded:폴더       선생님이 녹음한 파일 — 파일 이름은 '장면-비트' 번호 (예: 03-02.m4a)
                        `tutorkit video ... --script-only`가 만드는 녹음 대본에 이름과 읽을 문장이 나온다

새 방식(예: MAJOR에서 쓴 음성 서비스)은 Voice를 상속해 audio_for만 구현하면 된다.
"""

from __future__ import annotations

from pathlib import Path

from .model import Script

AUDIO_EXT = (".wav", ".mp3", ".m4a", ".ogg", ".aac", ".flac")


class Voice:
    """기본: 목소리 없음."""

    name = "silent"

    def audio_for(self, scene: int, beat: int, text: str) -> Path | None:
        return None


class RecordedVoice(Voice):
    name = "recorded"

    def __init__(self, folder: str | Path):
        self.folder = Path(folder)
        if not self.folder.is_dir():
            raise ValueError(f"녹음 폴더가 없음: {self.folder}")

    def audio_for(self, scene: int, beat: int, text: str) -> Path | None:
        stem = f"{scene + 1:02d}-{beat + 1:02d}"
        for ext in AUDIO_EXT:
            p = self.folder / f"{stem}{ext}"
            if p.exists():
                return p
        return None


def make_voice(spec: str) -> Voice:
    spec = (spec or "silent").strip()
    if spec == "silent":
        return Voice()
    if spec.startswith("recorded:"):
        return RecordedVoice(spec.split(":", 1)[1])
    raise ValueError(f"모르는 목소리 '{spec}' — silent 또는 recorded:폴더")


def recording_guide(script: Script) -> str:
    """녹음 대본 — 파일 이름과 읽을 문장."""
    from .timeline import plain

    lines = [f"# {script.title} — 녹음 대본",
             "# 한 줄마다 파일 하나로 녹음해 같은 폴더에 두고 --voice recorded:폴더 로 렌더링하세요.",
             "# 파일 형식: wav · mp3 · m4a (휴대폰 음성 메모도 됨)", ""]
    for si, sc in enumerate(script.scenes):
        for bi, b in enumerate(sc.beats):
            if b.say:
                lines.append(f"{si + 1:02d}-{bi + 1:02d}  [{sc.title or sc.kind}]  {plain(b.say)}")
    return "\n".join(lines) + "\n"
