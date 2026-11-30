"""목소리 — ElevenLabs(표준 라이브러리만) → 줄마다 받아 캐시 → 하나의 mp3로. 키는 환경 변수 ELEVENLABS_API_KEY로만.

같은 글 · 같은 목소리 · 같은 모델은 한 번만 산다 (voice/<sha1>.mp3). 길이는 ffmpeg로 wav로 풀어서 잰다.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

SR = 44100
LEAD, GAP, TAIL = 0.5, 0.45, 0.5           # 재생기(player.js)의 시간표와 같아야 한다
MAX_CHARS = 30000                          # 강의 한 편에 보낼 글자 상한


class TTSError(RuntimeError):
    pass


def fake() -> bool:
    return os.environ.get("MAJORKIT_FAKE") == "1"


def ready() -> bool:
    return fake() or bool(os.environ.get("ELEVENLABS_API_KEY", "").strip() and os.environ.get("MAJORKIT_VOICE", "").strip())


def _model() -> str:
    return os.environ.get("MAJORKIT_VOICE_MODEL", "").strip() or "eleven_v4"


def _fetch(text: str) -> bytes:
    key, voice = os.environ.get("ELEVENLABS_API_KEY", "").strip(), os.environ.get("MAJORKIT_VOICE", "").strip()
    if not key or not voice:
        raise TTSError("ElevenLabs 키 또는 목소리 ID가 없어요 — fly secrets set ELEVENLABS_API_KEY · MAJORKIT_VOICE")
    body = json.dumps({"text": text, "model_id": _model(), "language_code": "ko"}).encode()
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=mp3_44100_128"
    for attempt in range(4):
        req = urllib.request.Request(url, data=body, method="POST", headers={"xi-api-key": key, "content-type": "application/json", "accept": "audio/mpeg"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:      # noqa: S310 — 고정된 https 주소
                return r.read()
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")[:300]
            if e.code in (429, 500, 502, 503) and attempt < 3 and "quota" not in msg.lower():
                time.sleep(3 * 2 ** attempt)
                continue
            if "quota" in msg.lower():
                raise TTSError("ElevenLabs 이번 달 크레딧이 부족해요 — 받은 소리는 저장돼 있으니, 초기화된 뒤 다시 누르면 이어서 받아요") from None
            raise TTSError(f"ElevenLabs 오류 {e.code}: {msg}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < 3:
                time.sleep(3 * 2 ** attempt)
                continue
            raise TTSError(f"ElevenLabs에 연결하지 못했어요 ({e})") from None
    raise TTSError("ElevenLabs 요청 실패")


def _pcm(src: Path) -> bytes:
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"], capture_output=True)
    if out.returncode:
        raise TTSError("소리 파일을 읽지 못했어요: " + out.stderr.decode(errors="replace")[-200:])
    return out.stdout


def clip(text: str, cache: Path) -> tuple[bytes, bool]:
    """한 줄 → (PCM 16비트 모노, 새로 받았는지)."""
    if fake():
        return b"\x00\x00" * int(SR * max(1.0, len(text) * 0.02)), False
    cache.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha1(f"{os.environ.get('MAJORKIT_VOICE', '')}|{_model()}|{text}".encode()).hexdigest()[:20]
    path = cache / f"{name}.mp3"
    new = not path.exists()
    if new:
        data = _fetch(text)
        if not data:
            raise TTSError("ElevenLabs가 빈 소리를 보냈어요")
        path.write_bytes(data)
    return _pcm(path), new


def make(beats: list[dict], cache: Path, out_mp3: Path, say=lambda msg: None) -> tuple[list[float], int]:
    """비트들 → mp3 하나 + 비트별 길이(초). → (durs, 새로 보낸 글자 수)"""
    need = sum(len(b.get("tts") or "") for b in beats)
    if need > MAX_CHARS:
        raise TTSError(f"읽을 글이 {need:,}자예요 — 한 편 상한 {MAX_CHARS:,}자를 넘어요. 슬라이드를 나눠 올려 주세요")
    silence = lambda sec: b"\x00\x00" * int(SR * sec)     # noqa: E731
    parts, durs, sent = [silence(LEAD)], [], 0
    voiced = [b for b in beats if b.get("tts")]
    done = 0
    for b in beats:
        if b.get("tts"):
            pcm, new = clip(b["tts"], cache)
            sent += len(b["tts"]) if new else 0
            done += 1
            say(f"목소리 {done}/{len(voiced)}")
        else:
            pcm = silence(float(b.get("dur") or 3.0))
        durs.append(round(len(pcm) / 2 / SR, 3))
        parts += [pcm, silence(GAP)]
    parts.append(silence(TAIL))
    wav = out_mp3.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(b"".join(parts))
    res = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-ac", "1", "-b:a", "56k", str(out_mp3)], capture_output=True)
    wav.unlink(missing_ok=True)
    if res.returncode:
        raise TTSError("mp3로 만들지 못했어요: " + res.stderr.decode(errors="replace")[-200:])
    return durs, sent
