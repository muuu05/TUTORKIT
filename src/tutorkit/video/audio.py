"""소리 — 음성 파일 읽기, 효과음 만들기, 한 줄 오디오 트랙으로 섞기.

효과음은 사인파·잡음으로 직접 합성한다 (저작권 걱정 없음).
"""

from __future__ import annotations

import math
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

SR = 44100


def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as e:  # noqa: BLE001
        raise RuntimeError("ffmpeg를 찾을 수 없음 — `pip install imageio-ffmpeg` 또는 ffmpeg 설치") from e


def decode(path: str | Path) -> np.ndarray:
    """아무 음성 파일 → 44.1kHz 모노 float32."""
    out = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype=np.float32).copy()


def _env(n: int, attack: float, decay: float) -> np.ndarray:
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-t / decay)


def tone(kind: str) -> np.ndarray:
    if kind == "pop":
        n = int(SR * 0.12)
        t = np.arange(n) / SR
        freq = 520 + 900 * (t / t[-1])
        phase = 2 * math.pi * np.cumsum(freq) / SR
        return (0.32 * np.sin(phase) * _env(n, 0.004, 0.035)).astype(np.float32)
    if kind == "ding":
        n = int(SR * 0.9)
        t = np.arange(n) / SR
        wave_ = 0.6 * np.sin(2 * math.pi * 1318.5 * t) + 0.4 * np.sin(2 * math.pi * 1975.5 * t)
        return (0.26 * wave_ * _env(n, 0.003, 0.28)).astype(np.float32)
    if kind == "tick":                       # 1초 간격 세 번 (3·2·1)
        n_total = int(SR * 2.2)
        out = np.zeros(n_total, dtype=np.float32)
        n = int(SR * 0.05)
        t = np.arange(n) / SR
        click = (0.22 * np.sin(2 * math.pi * 1800 * t) * _env(n, 0.001, 0.012)).astype(np.float32)
        for k in range(3):
            s = int(SR * k)
            out[s:s + n] += click
        return out
    if kind == "swish":                      # 형광펜 긋는 소리 — 부드러운 잡음
        n = int(SR * 0.24)
        noise = np.random.default_rng(7).standard_normal(n + 64).astype(np.float32)
        hp = np.diff(noise)[:n + 32]                         # 저음 덜기
        lp = np.convolve(hp, np.ones(24, dtype=np.float32) / 24, mode="valid")[:n]   # 고음 덜기
        env = np.sin(np.pi * np.arange(n) / n) ** 2
        return (0.5 * lp * env).astype(np.float32)
    raise ValueError(f"모르는 효과음 {kind}")


def mix(total_seconds: float, placements: list[tuple[float, np.ndarray]]) -> np.ndarray:
    buf = np.zeros(int(math.ceil(total_seconds * SR)) + 1, dtype=np.float32)
    for start, clip in placements:
        s = int(round(start * SR))
        if s >= len(buf):
            continue
        e = min(len(buf), s + len(clip))
        buf[s:e] += clip[: e - s]
    peak = float(np.max(np.abs(buf))) if len(buf) else 0.0
    if peak > 0.98:
        buf *= 0.98 / peak
    return buf


def write_wav(path: str | Path, samples: np.ndarray, sr: int = SR) -> Path:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(pcm.tobytes())
    return Path(path)


def trim_silence(x: np.ndarray, sr: int, db: float = -45.0, head: float = 0.03, tail: float = 0.08,
                 frame: float = 0.01) -> np.ndarray:
    """앞뒤 무음 자르기 — db보다 작은 소리를 무음으로 보고, 말 앞 head초 · 뒤 tail초만 남긴다."""
    n = max(1, int(sr * frame))
    k = len(x) // n
    if k == 0:
        return x
    rms = np.sqrt(np.mean(x[: k * n].reshape(k, n).astype(np.float64) ** 2, axis=1))
    loud = np.nonzero(rms > 10 ** (db / 20))[0]
    if len(loud) == 0:
        return x[:0]
    s = max(0, int(loud[0]) * n - int(head * sr))
    e = min(len(x), (int(loud[-1]) + 1) * n + int(tail * sr))
    return x[s:e]


def fade_edges(x: np.ndarray, sr: int = SR, fade_in: float = 0.006, fade_out: float = 0.03) -> np.ndarray:
    """조각의 앞 · 뒤를 짧게 서서히 키우고 줄인다 — 길이는 그대로.

    문장마다 따로 만든 소리를 이어 붙일 때 가장자리가 갑자기 시작하고 끝나서 '딱' 끊기는 느낌이 나지 않게.
    말소리 안쪽은 그대로다 (앞 6ms · 뒤 30ms만). 조각이 그보다 짧으면 반반씩."""
    n = len(x)
    if n == 0:
        return x
    a = min(int(fade_in * sr), n // 2)
    b = min(int(fade_out * sr), n - a)
    y = x.astype(np.float32, copy=True)
    if a > 0:
        y[:a] *= np.linspace(0.0, 1.0, a, endpoint=False, dtype=np.float32)
    if b > 0:
        y[n - b:] *= np.linspace(1.0, 0.0, b, endpoint=True, dtype=np.float32)
    return y


def normalize_rms(x: np.ndarray, db: float = -20.0, peak: float = 0.98) -> np.ndarray:
    """음량 맞추기 — 클립 전체 RMS를 db(dBFS)로. 봉우리가 peak를 넘으면 그만큼 덜 키운다."""
    if len(x) == 0:
        return x
    rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))
    if rms < 1e-6:
        return x
    g = 10 ** (db / 20) / rms
    top = float(np.max(np.abs(x))) * g
    if top > peak:
        g *= peak / top
    return (x * g).astype(np.float32)


def dbfs(x: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) if len(x) else 0.0
    return 20 * math.log10(rms) if rms > 0 else -120.0


def data_uri(samples: np.ndarray, sr: int = SR, bitrate: str = "64k") -> str:
    """소리 → mp3(모노) data: URI — 페이지 한 장에 넣기. mp3 인코더가 없는 ffmpeg면 m4a(AAC)로."""
    import base64
    import tempfile

    with tempfile.TemporaryDirectory(prefix="tutorkit-voice-") as d:
        wav = write_wav(Path(d) / "voice.wav", samples, sr)
        err = ""
        for ext, mime, codec in (("mp3", "audio/mpeg", ["-c:a", "libmp3lame"]),
                                 ("m4a", "audio/mp4", ["-c:a", "aac", "-movflags", "+faststart"])):
            out = Path(d) / f"voice.{ext}"
            res = subprocess.run([ffmpeg_exe(), "-v", "error", "-y", "-i", str(wav), "-ac", "1", *codec,
                                  "-b:a", bitrate, str(out)], capture_output=True)
            if res.returncode == 0 and out.exists():
                return f"data:{mime};base64," + base64.b64encode(out.read_bytes()).decode("ascii")
            err = res.stderr.decode(errors="replace")[-300:]
        raise RuntimeError(f"ffmpeg(목소리) 실패: {err}")
