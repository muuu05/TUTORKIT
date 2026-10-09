"""ElevenLabs 목소리 — 가짜 API 서버로: 요청 모양 · 인물 목소리 · 말투 태그 · 다시 사지 않기 · 상한 · 오류 · 명령."""
import io
import json
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest
from typer.testing import CliRunner

from tutorkit.cli import app
from tutorkit.io import load_passage
from tutorkit.video.anim import anim_script
from tutorkit.video.timeline import build
from tutorkit.video.voices import EngineVoices, LookVoices, Role, VoiceSettings, load_settings

from .conftest import EXAMPLES

np = pytest.importorskip("numpy")
STORY = EXAMPLES / "original" / "02_first_speech.json"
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
                    return self._send(200, json.dumps({"voices": VOICES, "has_more": False}).encode())
                self._send(404, b"{}")

            def do_POST(self):
                u = urlparse(self.path)
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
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


@pytest.fixture()
def fake(monkeypatch):
    f = FakeEleven().start()
    monkeypatch.setenv("ELEVENLABS_BASE_URL", f.base)
    monkeypatch.setenv("ELEVENLABS_API_KEY", KEY)
    yield f
    f.httpd.shutdown()


def settings(**kw) -> VoiceSettings:
    el = EngineVoices(model="eleven_v4", narrator=Role(voice="nar0000000000000000a"),
                      looks={"girl": LookVoices(voices=["girl000000000000000b"]),
                             "man": LookVoices(voices=["man00000000000000000c"], speed=0.95)},
                      names={"nar0000000000000000a": "Jiyoung", "girl000000000000000b": "Seoyeon",
                             "man00000000000000000c": "Minho"})
    return VoiceSettings(engine="elevenlabs", elevenlabs=el, **kw)


def test_story_page_voices_tags_and_cache(fake, tmp_path):
    from tutorkit.video.elevenlabs import ElevenLabsVoice

    s = anim_script(load_passage(STORY).passage)
    v = ElevenLabsVoice(tmp_path / "v", voices=settings(en_speed=0.9))
    tl = build(s, v)
    voiced = [b for sc in s.scenes for b in sc.beats if b.say]
    assert tl.voiced == len(voiced) == v.made == v.requests == len(fake.got)
    assert all(g["key"] == KEY and g["query"]["output_format"] == ["mp3_44100_128"] for g in fake.got)
    assert all(g["body"]["model_id"] == "eleven_v4" for g in fake.got)
    by_voice = {}
    for g in fake.got:
        by_voice.setdefault(g["voice"], []).append(g["body"])
    mina = by_voice["girl000000000000000b"]
    assert [b["text"] for b in mina] == ["[whispers] What if I forget everything?"]       # 지문의 she whispered
    assert mina[0]["language_code"] == "en" and mina[0]["voice_settings"]["speed"] == pytest.approx(0.9)
    kim = by_voice["man00000000000000000c"][0]
    assert kim["text"] == "You don't have to be perfect." and kim["voice_settings"]["speed"] == pytest.approx(0.855)
    narr = by_voice["nar0000000000000000a"]
    assert all(not b["text"].startswith("[") for b in narr)                  # 해설에는 말투 태그 없음
    ko = [b for b in narr if b.get("language_code") == "ko"]
    assert ko and all("voice_settings" not in b for b in ko)                  # 빠르기 1.0이면 보내지 않음
    mixed = [b for b in narr if "language_code" not in b]          # 한국어 + 영어 섞인 비트는 한 번에, 언어 지정 없이
    assert mixed and any("nervous" in b["text"] or "relief" in b["text"] for b in mixed)
    assert v.sent == sum(len(g["body"]["text"]) for g in fake.got)
    assert "정가 약 $" in v.cost_line() and v.describe().startswith("해설 Jiyoung · Mina Seoyeon")
    man = json.loads((tmp_path / "v" / "manifest.json").read_text(encoding="utf-8"))
    assert man["engine"] == "elevenlabs" and man["cast"]["mina"]["voice"] == "girl000000000000000b"
    assert len(list((tmp_path / "v" / "_api").glob("*.wav"))) == len(fake.got)
    # 다시 만들면 한 번도 요청하지 않는다 (요금이 다시 나가지 않게)
    n = len(fake.got)
    v2 = ElevenLabsVoice(tmp_path / "v", voices=settings(en_speed=0.9))
    build(s, v2)
    assert len(fake.got) == n and v2.made == 0 and v2.sent == 0
    # 비트 하나를 고치면 그 비트만 — 그리고 앞에 비트가 늘어도 나머지는 다시 사지 않는다 (시드가 글에서 나옴)
    s.scenes[1].beats[0].spoken = "바뀐 해설"
    s.scenes[0].beats.insert(0, s.scenes[0].beats[0].model_copy(update={"say": "새로 넣은 인사", "spoken": ""}))
    v3 = ElevenLabsVoice(tmp_path / "v", voices=settings(en_speed=0.9))
    build(s, v3)
    assert v3.requests == 2 and len(fake.got) == n + 2


def test_max_chars_guard_and_missing_narrator(fake, tmp_path):
    from tutorkit.video.elevenlabs import ElevenLabsError, ElevenLabsVoice

    s = anim_script(load_passage(STORY).passage)
    v = ElevenLabsVoice(tmp_path / "v", voices=settings(), max_chars=200)
    with pytest.raises(ElevenLabsError, match="상한"):
        build(s, v)
    assert v.sent <= 200
    with pytest.raises(ValueError, match="해설 목소리"):
        ElevenLabsVoice(tmp_path / "w", voices=VoiceSettings(engine="elevenlabs"))
    # look 목소리를 안 정한 인물은 해설 목소리로 (알림)
    vs = settings()
    vs = vs.with_engine("elevenlabs", vs.elevenlabs.model_copy(update={"looks": {}}))
    v = ElevenLabsVoice(tmp_path / "x", voices=vs)
    v.prepare(s)
    assert v.plan["mina"]["fallback"] and v.plan["mina"]["voice"] == "nar0000000000000000a"


def test_client_errors_and_retry(fake, monkeypatch):
    from tutorkit.video.elevenlabs import ElevenLabsClient, ElevenLabsError

    c = ElevenLabsClient(sleep=lambda s: None)
    fake.busy = 2                                                            # 429 두 번 뒤 성공
    data, ctype = c.tts("nar0000000000000000a", "안녕하세요", "eleven_v4")
    assert data[:4] == b"RIFF" and len(fake.got) == 3
    fake.fail["gone0000000000000000"] = (404, {"status": "voice_not_found", "message": "voice not found"})
    with pytest.raises(ElevenLabsError, match="목소리를 찾지 못했어요"):
        c.tts("gone0000000000000000", "x", "eleven_v4")
    fake.fail["poor0000000000000000"] = (401, {"status": "quota_exceeded", "message": "quota exceeded"})
    with pytest.raises(ElevenLabsError):
        c.tts("poor0000000000000000", "x", "eleven_v4")
    with pytest.raises(ElevenLabsError, match="API 키가 맞지"):
        ElevenLabsClient(key="wrong", sleep=lambda s: None).tts("nar0000000000000000a", "x", "eleven_v4")
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    with pytest.raises(ElevenLabsError, match="setx ELEVENLABS_API_KEY"):
        ElevenLabsClient()
    monkeypatch.setenv("ELEVENLABS_API_KEY", KEY)
    monkeypatch.setenv("ELEVENLABS_BASE_URL", "http://example.com")           # 키를 엉뚱한 곳에 보내지 않게
    with pytest.raises(ElevenLabsError, match="https"):
        ElevenLabsClient()


def test_resolve_names():
    from tutorkit.video.elevenlabs import resolve, voice_row

    rows = [voice_row(v) for v in VOICES]
    assert resolve("jiyoung", rows)["id"] == "nar0000000000000000a"
    assert resolve("man00000000000000000d", rows)["name"] == "Minjun"
    assert rows[0]["languages"] == ["en", "ko"] and rows[0]["gender"] == "female"
    with pytest.raises(ValueError, match="여럿"):
        resolve("Min", rows)
    with pytest.raises(ValueError, match="Voice Library"):
        resolve("Nobody", rows)


def test_cli_engine_list_set_say_and_page(fake, tmp_path, monkeypatch):
    r = CliRunner().invoke
    d = ["--data", str(tmp_path / "data")]
    res = r(app, ["voice", "engine", "elevenlabs", *d])
    assert res.exit_code == 0 and "voice list" in res.output
    assert load_settings(tmp_path / "data").engine == "elevenlabs"
    res = r(app, ["voice", "list", "--lang", "ko", *d])
    assert res.exit_code == 0 and "Jiyoung" in res.output and "Seoyeon" in res.output and "Minho" not in res.output
    assert r(app, ["voice", "say", "안녕", "--no-open", *d]).exit_code == 2           # 해설 목소리를 아직 안 정함
    assert r(app, ["voice", "set", "narrator", "jiyoung", *d]).exit_code == 0
    assert r(app, ["voice", "set", "girl", "Seoyeon", *d]).exit_code == 0
    res = r(app, ["voice", "set", "man", "Min", *d])
    assert res.exit_code == 2 and "여럿" in res.output
    assert r(app, ["voice", "set", "man", "Minho", "--speed", "0.9", *d]).exit_code == 0
    vs = load_settings(tmp_path / "data")
    assert vs.elevenlabs.narrator.voice == "nar0000000000000000a"
    assert vs.elevenlabs.names["girl000000000000000b"] == "Seoyeon"
    assert vs.look("man").speed == 0.9 and vs.supertonic.narrator.voice == "M4"           # Supertonic 설정은 그대로
    res = r(app, ["voice", "show", *d])
    assert "ElevenLabs" in res.output and "해설: Jiyoung" in res.output and "API 키" in res.output
    assert KEY not in res.output                                                       # 키 값은 보이지 않게
    out = tmp_path / "say.wav"
    res = r(app, ["voice", "say", "What if I forget everything?", "--as", "girl", "--tone", "whispers", "-o", str(out),
                  "--no-open", *d])
    assert res.exit_code == 0, res.output
    assert "[whispers] What if I forget everything?" in res.output and "정가 약 $" in res.output and out.exists()
    page = tmp_path / "듣기.html"
    res = r(app, ["voice", "audition", "-o", str(page), "--no-open", *d])
    assert res.exit_code == 0, res.output
    html = page.read_text(encoding="utf-8")
    assert html.count("<audio") == 3 * 3 and "ElevenLabs" in html and "Jiyoung" in html             # 설정한 목소리 3개
    # 수업 페이지 — auto가 ElevenLabs를 고르고 비용을 알려 준다
    monkeypatch.delenv("TUTORKIT_VOICE")
    res = r(app, ["video", "anim", str(STORY), "-o", str(tmp_path / "out"), *d])
    assert res.exit_code == 0, res.output
    assert "목소리 ElevenLabs 해설 Jiyoung · Mina Seoyeon" in res.output and "새로 보낸 글" in res.output
    assert (tmp_path / "out" / "02_first_speech_수업.html").stat().st_size > 50_000
    # 크레딧이 떨어지면 (auto) Supertonic → 없으면 자막으로 계속
    fake.fail["nar0000000000000000a"] = (402, {"message": "insufficient credits"})
    monkeypatch.setattr("tutorkit.video.supertonic.supertonic_installed", lambda: False)
    res = r(app, ["video", "anim", str(STORY), "-o", str(tmp_path / "out2"), *d])
    assert res.exit_code == 0 and "크레딧이 부족" in res.output and "자막 + 효과음으로" in res.output
    res = r(app, ["video", "anim", str(STORY), "-o", str(tmp_path / "out3"), "--voice", "elevenlabs", *d])
    assert res.exit_code == 2 and "크레딧이 부족" in res.output                              # 직접 고르면 멈춤
    assert r(app, ["voice", "engine", "supertonic", *d]).exit_code == 0


def test_supertonic_ignores_elevenlabs_cast_voice(tmp_path):
    """스토리보드 cast에 ElevenLabs 목소리 ID를 적어도 Supertonic에는 보내지 않는다 (거꾸로도)."""
    from tutorkit.video.voices import cast_plan

    s = anim_script(load_passage(STORY).passage)
    for sc in s.scenes:
        if sc.shot and "mina" in sc.shot["cast"]:
            sc.shot["cast"]["mina"]["voice"] = "girl000000000000000b"
    assert cast_plan(s, VoiceSettings(), "supertonic")["mina"]["voice"] == "F2"
    assert cast_plan(s, settings(), "elevenlabs")["mina"]["voice"] == "girl000000000000000b"
    for sc in s.scenes:
        if sc.shot and "mina" in sc.shot["cast"]:
            sc.shot["cast"]["mina"]["voice"] = "F5"
    assert cast_plan(s, settings(), "elevenlabs")["mina"]["voice"] == "girl000000000000000b"   # F5는 무시하고 look 목록
