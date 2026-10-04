"""Supertonic 목소리 — MAJOR 해설 영상과 같은 방식으로, 선생님 PC에서 음성을 만든다.

    pip install supertonic                                             # 처음 한 번
    tutorkit video voice out/이름_script.json --voice supertonic:M4     # 음성 파일 + 목록 (이름_목소리/)
    tutorkit video render out/이름_script.json --voice supertonic:M4 [--play]

- 설정 (MAJOR 정리 문서와 같게): 목소리 M4 · 속도 1.0 · 16단계 · 시드 1000+비트 번호,
  무음 자르기 −45 dB (말 앞 30ms · 뒤 80ms 남김) · 음량 RMS −20 dBFS.
  비트 안 타이밍(목소리 앞 0.15초 · 뒤 0.40초)은 timeline.LEAD · VPAD.
- 한국어는 ko, 영어 구절은 en으로 나눠 읽어 이어 붙인다 (speech.segments). 숫자·기호는 읽는 말로 바꾼다.
- 만든 파일은 `이름_목소리/` 폴더에 비트 번호(03-02.wav)로 두고, 읽을 글·설정이 같으면 다시 만들지 않는다.
  manifest.json에 비트마다 읽은 글 · 길이 · 말 빠르기(음절/초)를 남긴다 — 너무 느리거나 빠르면 표시.
- 로컬 모델이라 API 키가 필요 없다. 인터넷은 처음 모델을 내려받을 때만 쓴다 (Hugging Face).
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Protocol

from .speech import segments, syllables
from .voice import Voice

SETTINGS = {"model": "supertonic-3", "style": "M4", "speed": 1.0, "steps": 16, "seed0": 1000,
            "trim_db": -45.0, "head": 0.03, "tail": 0.08, "rms_db": -20.0}
SLOW, FAST = 3.8, 9.5          # 말 빠르기(음절/초)가 이 범위 밖이면 들어 보라고 표시
GAP_PUNCT, GAP = 0.12, 0.06    # 언어가 바뀌는 곳의 쉼 (앞 조각이 문장 부호로 끝나면 조금 길게)


class Engine(Protocol):
    """음성 합성기 — 진짜(SupertonicEngine)와 시험용 가짜가 같은 모양."""

    sample_rate: int

    def synth(self, text: str, lang: str, seed: int): ...

    def unsupported(self, text: str) -> list[str]: ...


def _version(v: str) -> tuple[int, ...]:
    out = []
    for part in v.split(".")[:3]:
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits or 0))
    return tuple(out)


def guard_brotli() -> bool:
    """Anaconda의 오래된 brotli(1.2.0 미만)는 없는 것으로 친다 — MAJOR 때와 같은 해결법. 막았으면 True."""
    if "brotli" in sys.modules and sys.modules["brotli"] is None:
        return True
    try:
        import brotli
    except ImportError:
        return False
    if _version(getattr(brotli, "__version__", "0")) < (1, 2, 0):
        sys.modules["brotli"] = None
        return True
    return False


class SupertonicEngine:
    def __init__(self, style: str = "M4", model: str = "supertonic-3", speed: float = 1.0, steps: int = 16):
        guard_brotli()
        try:
            from supertonic import TTS
        except ImportError as e:
            raise RuntimeError("Supertonic이 없습니다 — pip install supertonic "
                               "(처음 실행 때 모델을 내려받습니다)") from e
        self.tts = TTS(model=model, auto_download=True)
        if style not in self.tts.voice_style_names:
            raise ValueError(f"모르는 목소리 '{style}' — {', '.join(sorted(self.tts.voice_style_names))}")
        self.style = self.tts.get_voice_style(style)
        self.sample_rate = int(self.tts.sample_rate)
        self.speed, self.steps = speed, steps

    def unsupported(self, text: str) -> list[str]:
        return list(self.tts.model.text_processor.validate_text(text)[1])

    def synth(self, text: str, lang: str, seed: int):
        import numpy as np

        np.random.seed(seed)                      # 같은 글 · 같은 시드 → 같은 소리
        wav, _ = self.tts.synthesize(text, voice_style=self.style, total_steps=self.steps, speed=self.speed,
                                     lang=lang)
        return np.asarray(wav, dtype=np.float32).reshape(-1)


class SupertonicVoice(Voice):
    name = "supertonic"

    def __init__(self, folder: str | Path, style: str = "M4", engine: Engine | None = None, **settings):
        self.folder = Path(folder)
        self.settings = {**SETTINGS, "style": style, **settings}
        self._engine = engine
        self._index: dict[tuple[int, int], int] = {}
        self.manifest_path = self.folder / "manifest.json"
        self.clips: dict[str, dict] = {}
        if self.manifest_path.exists():
            try:
                self.clips = json.loads(self.manifest_path.read_text(encoding="utf-8")).get("clips", {})
            except (OSError, ValueError):
                self.clips = {}
        self.made = 0                              # 이번에 새로 만든 파일 수

    def engine(self) -> Engine:
        if self._engine is None:
            s = self.settings
            self._engine = SupertonicEngine(s["style"], s["model"], s["speed"], s["steps"])
        return self._engine

    def _key(self, segs: list[tuple[str, str]], seed: int) -> str:
        blob = json.dumps([segs, seed, self.settings], ensure_ascii=False, sort_keys=True)
        return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]

    def audio_for(self, scene: int, beat: int, text: str) -> Path | None:
        idx = self._index.setdefault((scene, beat), len(self._index))
        segs = segments(text)
        if not segs:
            return None
        seed = int(self.settings["seed0"]) + idx
        stem = f"{scene + 1:02d}-{beat + 1:02d}"
        path = self.folder / f"{stem}.wav"
        key = self._key(segs, seed)
        old = self.clips.get(stem)
        if path.exists() and old and old.get("key") == key:
            return path
        self.folder.mkdir(parents=True, exist_ok=True)
        clip, sr, dropped = self._render(segs, seed)
        if not len(clip):
            return None
        from .audio import write_wav

        write_wav(path, clip, sr)
        s = self.settings
        speech = max(0.05, len(clip) / sr - s["head"] - s["tail"])
        rate = syllables(segs) / speech
        flag = "느림" if rate < SLOW else "빠름" if rate > FAST else ""
        self.clips[stem] = {"key": key, "text": text, "segments": segs, "seed": seed,
                            "seconds": round(len(clip) / sr, 2), "rate": round(rate, 1), "flag": flag,
                            "dropped": dropped}
        self.made += 1
        self._save()
        return path

    def _render(self, segs: list[tuple[str, str]], seed: int):
        """조각마다 합성 → 조각 앞뒤 무음 정리 → 쉼을 두고 이어 붙임 → 전체 무음 자르기 → 음량 맞추기."""
        import numpy as np

        from .audio import normalize_rms, trim_silence

        eng, s = self.engine(), self.settings
        sr = int(eng.sample_rate)
        parts, dropped, prev = [], [], ""
        for k, (lang, text) in enumerate(segs):
            bad = set(eng.unsupported(text))
            if bad:                                   # 합성기가 모르는 글자는 빼고 읽는다 (목록에 남김)
                dropped += sorted(bad)
                text = "".join(ch for ch in text if ch not in bad).strip()
            if not any(ch.isalnum() for ch in text):
                continue
            x = eng.synth(text, lang, seed)
            x = trim_silence(x, sr, s["trim_db"], head=0.01 if k else s["head"],
                             tail=0.04 if k < len(segs) - 1 else s["tail"])
            if parts:
                gap = GAP_PUNCT if prev.rstrip()[-1:] in ",.!?…" else GAP
                parts.append(np.zeros(int(gap * sr), dtype=np.float32))
            parts.append(np.asarray(x, dtype=np.float32))
            prev = text
        if not parts:
            return np.zeros(0, dtype=np.float32), sr, dropped
        clip = trim_silence(np.concatenate(parts), sr, s["trim_db"], s["head"], s["tail"])
        return normalize_rms(clip, s["rms_db"]), sr, sorted(set(dropped))

    def _save(self) -> None:
        data = {"settings": self.settings, "clips": dict(sorted(self.clips.items()))}
        self.manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    def flagged(self) -> list[tuple[str, dict]]:
        return [(k, v) for k, v in sorted(self.clips.items()) if v.get("flag") or v.get("dropped")]
