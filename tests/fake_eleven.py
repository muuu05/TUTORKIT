"""가짜 ElevenLabs API 서버 — 시험에서 요청 모양을 보고, 목소리 ID로 오류를 낼 수 있다.

test_elevenlabs · test_studio가 함께 쓴다 (fake 고정 장치는 conftest.py).
"""
import io
import json
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np

from tutorkit.video.voices import EngineVoices, LookVoices, Role, VoiceSettings

KEY = "test-key-not-real"

VOICES = [
    {"voice_id": "nar0000000000000000a", "name": "Jiyoung", "category": "professional",
     "labels": {"gender": "female", "age": "middle_aged", "accent": "korean"},
     "verified_languages": [{"language": "ko"}, {"language": "en"}]},
    {"voice_id": "girl000000000000000b", "name": "Seoyeon", "category": "professional",
     "labels": {"gender": "female", "age": "young"}, "verified_languages": [{"language": "ko"}]},
    {"voice_id": "man00000000000000000c", "name": "Minho", "category": "premade",
     "labels": {"gender": "male", "age": "middle_aged"}, "verified_languages": [{"language": "en"}]},
    {"voice_id": "man00000000000000000d", "name": "Minjun", "category": "premade", "labels": {},
     "verified_languages": []},
]


def _shared(owner, vid, name, gender, age, lang, users, rate=1, also=()):
    return {"public_owner_id": owner, "voice_id": vid, "name": name, "gender": gender, "age": age, "language": lang,
            "cloned_by_count": users, "usage_character_count_1y": users * 300, "rate": rate,
            "verified_languages": [{"language": x} for x in (lang, *also)], "category": "professional"}


SHARED = [                                   # Voice Library 흉내 — 할증(rate 2) 목소리는 빠져야 한다
    _shared("own01", "kor00000000000000001", "Hana", "female", "middle_aged", "ko", 9000, also=("en",)),
    _shared("own02", "kor00000000000000002", "Jisoo", "female", "young", "ko", 12000, rate=2),
    _shared("own03", "kor00000000000000003", "Dohyun", "male", "middle_aged", "ko", 7000),
    _shared("own04", "eng00000000000000001", "Liam", "male", "young", "en", 30000),
    _shared("own05", "eng00000000000000002", "Noah", "male", "young", "en", 20000),
    _shared("own06", "eng00000000000000003", "Emma", "female", "young", "en", 25000),
    _shared("own07", "eng00000000000000004", "James", "male", "middle_aged", "en", 15000),
    _shared("own08", "eng00000000000000005", "Grace", "female", "middle_aged", "en", 14000),
    _shared("own09", "eng00000000000000006", "Arthur", "male", "old", "en", 8000),
    _shared("own10", "eng00000000000000007", "Edith", "female", "old", "en", 6000),
    _shared("own11", "eng00000000000000008", "Olivia", "female", "middle_aged", "en", 50000, rate=2),
]


def tone_wav(seconds: float = 0.6, freq: float = 220.0) -> bytes:
    sr = 22050
    t = np.arange(int(sr * seconds)) / sr
    x = np.concatenate([np.zeros(2205), 0.3 * np.sin(2 * np.pi * freq * t), np.zeros(2205)])
    pcm = (x * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm)
    return buf.getvalue()


class FakeEleven:
    """ElevenLabs API 흉내 — 받은 요청을 모아 두고, 목소리 ID로 오류를 낼 수도 있다."""

    def __init__(self):
        self.got: list[dict] = []
        self.fail: dict[str, tuple[int, dict]] = {}       # voice_id → (상태, detail)
        self.busy = 0                                    # 처음 몇 번은 429
        self.tier = "starter"                            # GET /v1/user/subscription의 요금제
        self.sub_fail: tuple[int, dict] | None = None    # 요금제를 못 읽게 (키 권한 등)
        self.sub_calls = 0
        self.my = list(VOICES)                           # 내 목소리 (Voice Library에서 추가하면 늘어남)
        self.lib_queries: list[dict] = []
        self.lib_strict = False                          # True면 gender · age 거르기에 422 (서버가 값을 안 받을 때)
        self.added: list[tuple[str, str, str]] = []      # (올린 사람, 목소리, 새 이름)
        self.no_write = False                            # True면 키에 보이스 쓰기 권한이 없음 (추가 거절)

    def start(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body: bytes, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.headers.get("xi-api-key") != KEY:
                    return self._send(401, json.dumps({"detail": {"message": "Invalid API key"}}).encode())
                u = urlparse(self.path)
                if u.path == "/v2/voices":
                    return self._send(200, json.dumps({"voices": fake.my, "has_more": False}).encode())
                if u.path == "/v1/shared-voices":
                    q = parse_qs(u.query)
                    fake.lib_queries.append(q)
                    one = {k: v[0] for k, v in q.items()}
                    if fake.lib_strict and ("gender" in one or "age" in one):
                        return self._send(422, json.dumps({"detail": {"message": "bad filter"}}).encode())
                    rows = [v for v in SHARED
                            if (not one.get("language") or one["language"] == v["language"])
                            and all(not one.get(k) or one[k] == v[k] for k in ("gender", "age"))
                            and not (one.get("include_custom_rates") == "false" and v["rate"] > 1)]
                    key = one.get("sort", "created_date")
                    if key in ("cloned_by_count", "usage_character_count_1y"):
                        rows.sort(key=lambda v: -v[key])
                    rows = rows[:int(one.get("page_size", 30))]
                    return self._send(200, json.dumps({"voices": rows, "has_more": False}).encode())
                if u.path == "/v1/user/subscription":
                    fake.sub_calls += 1
                    if fake.sub_fail:
                        code, detail = fake.sub_fail
                        return self._send(code, json.dumps({"detail": detail}).encode())
                    free = fake.tier == "free"
                    return self._send(200, json.dumps({
                        "tier": fake.tier, "status": "free" if free else "active", "character_count": 1234,
                        "character_limit": 10000 if free else 30000,
                        "next_character_count_reset_unix": 1792540800}).encode())
                self._send(404, b"{}")

            def do_POST(self):
                u = urlparse(self.path)
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                if u.path.startswith("/v1/voices/add/"):
                    if self.headers.get("xi-api-key") != KEY:
                        return self._send(401, json.dumps({"detail": {"message": "Invalid API key"}}).encode())
                    if fake.no_write:
                        msg = "The API key you used is missing the permission voices_write to execute this operation."
                        return self._send(401, json.dumps({"detail": {"status": "missing_permissions",
                                                                      "message": msg}}).encode())
                    owner, vid = u.path.split("/")[-2:]
                    fake.added.append((owner, vid, body["new_name"]))
                    src = next(v for v in SHARED if v["voice_id"] == vid)
                    fake.my.append({"voice_id": vid, "name": body["new_name"], "category": "professional",
                                    "labels": {"gender": src["gender"], "age": src["age"]},
                                    "verified_languages": src["verified_languages"]})
                    return self._send(200, json.dumps({"voice_id": vid}).encode())
                vid = u.path.rsplit("/", 1)[-1]
                fake.got.append({"path": u.path, "voice": vid, "query": parse_qs(u.query), "body": body,
                                 "key": self.headers.get("xi-api-key")})
                if self.headers.get("xi-api-key") != KEY:
                    return self._send(401, json.dumps({"detail": {"message": "Invalid API key"}}).encode())
                if fake.busy > 0:
                    fake.busy -= 1
                    return self._send(429, json.dumps({"detail": {"message": "busy"}}).encode())
                if vid in fake.fail:
                    code, detail = fake.fail[vid]
                    return self._send(code, json.dumps({"detail": detail}).encode())
                self._send(200, tone_wav(0.3 + 0.02 * len(body["text"])), "audio/wav")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        return self


def settings(**kw) -> VoiceSettings:
    el = EngineVoices(model="eleven_v4", narrator=Role(voice="nar0000000000000000a"),
                      looks={"girl": LookVoices(voices=["girl000000000000000b"]),
                             "man": LookVoices(voices=["man00000000000000000c"], speed=0.95)},
                      names={"nar0000000000000000a": "Jiyoung", "girl000000000000000b": "Seoyeon",
                             "man00000000000000000c": "Minho"})
    return VoiceSettings(engine="elevenlabs", elevenlabs=el, **kw)
