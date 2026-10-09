"""타임라인 — 비트마다 시작·끝 시각을 정한다.

목소리가 있으면 음성 길이에 맞추고, 없으면 자막 읽는 속도(글자 수)로 추정한다.
화면 애니메이션의 모든 시각은 여기서 정해진 비트 시각을 기준으로 한다 → 소리와 화면이 맞는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .. import markup
from .model import Script
from .voice import Voice

if TYPE_CHECKING:                  # numpy는 소리를 다룰 때만 (대본·규칙 검사는 numpy 없이)
    import numpy as np

INTRO = 0.6        # 장면이 들어오는 시간 (첫 비트 전)
OUTRO = 0.6        # 마지막 비트 뒤 머무는 시간
PAD = 0.35         # 자막만 있을 때 비트 끝 숨 고르기
LEAD = 0.15        # 목소리가 있을 때: 비트 시작 → 목소리 시작 (MAJOR 정리 문서의 타이밍)
VPAD = 0.40        # 목소리가 있을 때: 목소리 끝 → 다음 비트
CPS = 7.0          # 목소리가 없을 때 자막 읽는 속도 (글자/초)
SR = 44100         # audio.SR과 같다


def plain(say: str) -> str:
    """내레이션의 `영어` 표기를 걷어낸 글 (자막 파일·녹음 대본·글자 수)."""
    try:
        return markup.plain(say)
    except markup.MarkupError:
        return say


@dataclass
class TBeat:
    scene: int
    beat: int
    start: float
    end: float
    say: str
    do: list[str]
    clip: np.ndarray | None = None
    lead: float = 0.0        # 비트 시작에서 목소리가 시작하기까지 (초)
    speaker: str = ""        # 대사 비트: 말하는 인물 ID (자막 대신 말풍선)


@dataclass
class TScene:
    index: int
    start: float
    end: float
    beats: list[TBeat] = field(default_factory=list)

    @property
    def dur(self) -> float:
        return self.end - self.start


@dataclass
class Timeline:
    scenes: list[TScene]
    total: float
    voiced: int = 0          # 음성이 붙은 비트 수


def build(script: Script, voice: Voice) -> Timeline:
    t, scenes, voiced = 0.0, [], 0
    voice.prepare(script)
    for si, sc in enumerate(script.scenes):
        ts = TScene(si, t, t)
        t += INTRO
        for bi, b in enumerate(sc.beats):
            clip = None
            if b.say:
                path = voice.audio_for(si, bi, b.spoken or b.say, speaker=b.speaker, tone=b.tone)
                if path is not None:
                    from . import audio as A

                    clip = A.decode(path)
                    voiced += 1
            if clip is not None:
                lead, dur = LEAD, max(b.min_seconds, LEAD + len(clip) / SR + VPAD)
            else:
                lead, dur = 0.0, max(b.min_seconds, (len(plain(b.say)) / CPS if b.say else 0.0) + PAD)
            ts.beats.append(TBeat(si, bi, t, t + dur, b.say, list(b.do), clip, lead, b.speaker))
            t += dur
        t += OUTRO
        ts.end = t
        scenes.append(ts)
    return Timeline(scenes, t, voiced)


def audio_track(tl: Timeline, sfx: bool = True, voice: bool = True, pad: float = 0.0,
                speakers: bool = True) -> np.ndarray:
    """목소리 + 효과음을 한 줄로. pad = 끝에 덧붙일 무음(초) — 영상 프레임보다 소리가 짧아 잘리지 않게.
    speakers=False면 인물 대사는 빼고 해설만 (마스코트 입 모양용)."""
    from . import audio as A

    placements: list[tuple[float, np.ndarray]] = []
    for ts in tl.scenes:
        for b in ts.beats:
            if voice and b.clip is not None and (speakers or not b.speaker):
                placements.append((b.start + b.lead, b.clip))
            if sfx:
                for d in b.do:
                    if d.startswith("sfx:"):
                        placements.append((b.start, A.tone(d[4:])))
    return A.mix(tl.total + pad, placements)


def _ts(x: float) -> str:
    ms = int(round(x * 1000))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _wrap(text: str, width: int = 34) -> str:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return "\n".join(lines)


def srt(tl: Timeline) -> str:
    out, k = [], 0
    for ts in tl.scenes:
        for b in ts.beats:
            if b.say:
                k += 1
                out.append(f"{k}\n{_ts(b.start)} --> {_ts(b.end)}\n{_wrap(plain(b.say))}\n")
    return "\n".join(out)
