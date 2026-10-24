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
from .voices import PAUSE_LONG

if TYPE_CHECKING:                  # numpy는 소리를 다룰 때만 (대본·규칙 검사는 numpy 없이)
    import numpy as np

INTRO = 0.6        # 장면이 들어오는 시간 (첫 비트 전)
OUTRO = 0.6        # 마지막 비트 뒤 머무는 시간 (목소리가 있는 장면은 쉬는 시간에 맞춰 줄인다 — outro())
OUTRO_MIN = 0.28   # 장면이 사라지는 효과(video.js의 0.28초)는 끝까지 보여 준다
PAD = 0.35         # 자막만 있을 때 비트 끝 숨 고르기
LEAD = 0.10        # 목소리가 있을 때: 비트 시작 → 목소리 시작 (화면이 먼저 바뀌고 목소리가 따라온다)
VPAD = 0.15        # 목소리가 있을 때: 목소리 끝 → 다음 비트
# LEAD + VPAD = 문장 사이에 더하는 쉬는 시간 (목소리 설정 pause의 기본값 0.25).
# 소리 조각 양 끝에 남은 무음(앞 0.03 · 뒤 0.08초)이 더해져 실제 문장 사이는 0.36초쯤 —
# 2.0.0.dev17까지는 0.15 + 0.40이라 0.66초나 비어서 문장마다 끊겨 들렸다.
CPS = 7.0          # 목소리가 없을 때 자막 읽는 속도 (글자/초)
SR = 44100         # audio.SR과 같다


def gaps(pause: float | None = None) -> tuple[float, float]:
    """(LEAD, VPAD) — 문장 사이 쉬는 시간 pause(초)를 목소리 앞 · 뒤로 나눈다. None이면 기본값.

    앞(화면이 바뀐 뒤 목소리가 시작하기까지)은 최대 LEAD, 나머지는 뒤. pause가 작으면 앞도 비례해서 줄인다."""
    if pause is None:
        return LEAD, VPAD
    pause = max(0.0, float(pause))
    lead = min(LEAD, 0.4 * pause)
    return lead, pause - lead


def outro(pause: float | None = None) -> float:
    """목소리가 있는 장면 끝에 머무는 시간 — 쉬는 시간 pause(초)에 맞춰 OUTRO_MIN~OUTRO 사이.

    길게(0.55초) 이상이면 예전과 같은 OUTRO, 0이면 OUTRO_MIN. None이면 기본값(LEAD + VPAD).
    지문 해설은 문장 하나가 장면 하나라서, 장면 사이가 길면 문장마다 끊겨 들린다."""
    p = LEAD + VPAD if pause is None else max(0.0, float(pause))
    return OUTRO_MIN + (OUTRO - OUTRO_MIN) * min(1.0, p / PAUSE_LONG)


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
    mute: bool = False       # 소리 없이 자막만 (목소리를 입히지 않은 비트)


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


def build(script: Script, voice: Voice, pause: float | None = None) -> Timeline:
    """pause = 문장 사이 쉬는 시간(초). 비우면 목소리의 pause(목소리 설정), 그것도 없으면 기본값."""
    t, scenes, voiced = 0.0, [], 0
    pause = pause if pause is not None else getattr(voice, "pause", None)
    lead_s, vpad = gaps(pause)
    voice.prepare(script)
    for si, sc in enumerate(script.scenes):
        ts = TScene(si, t, t)
        t += INTRO
        for bi, b in enumerate(sc.beats):
            clip = None
            if b.say and not b.mute:                  # mute = 이미 읽어 준 말 — 목소리를 사지 않고 자막만
                path = voice.audio_for(si, bi, b.spoken or b.say, speaker=b.speaker, tone=b.tone)
                if path is not None:
                    from . import audio as A

                    clip = A.fade_edges(A.decode(path), SR)       # 가장자리를 부드럽게 — 문장이 '딱' 끊기지 않게
                    voiced += 1
            if clip is not None:
                lead, dur = lead_s, max(b.min_seconds, lead_s + len(clip) / SR + vpad)
            elif b.mute:                              # 자막을 훑어볼 시간은 대본(min_seconds)이 정해 둔다
                lead, dur = 0.0, max(b.min_seconds, PAD)
            else:
                lead, dur = 0.0, max(b.min_seconds, (len(plain(b.say)) / CPS if b.say else 0.0) + PAD)
            ts.beats.append(TBeat(si, bi, t, t + dur, b.say, list(b.do), clip, lead, b.speaker, b.mute))
            t += dur
        t += outro(pause) if any(b.clip is not None for b in ts.beats) else OUTRO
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
