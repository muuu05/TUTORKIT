"""ElevenLabs 목소리 — 가짜 API 서버로: 요청 모양 · 인물 목소리 · 말투 태그 · 다시 사지 않기 · 상한 · 오류 · 명령 ·
요금제(무료 요금제 소리는 상업적 이용 불가 → 표시 · 유료로 바꾸면 다시 받기 · 올리지 않기)."""
import json

import pytest
from typer.testing import CliRunner

from tutorkit.cli import app
from tutorkit.io import load_passage
from tutorkit.video.anim import anim_script
from tutorkit.video.timeline import build
from tutorkit.video.voices import VoiceSettings, load_settings

from .conftest import EXAMPLES
from .fake_eleven import KEY, VOICES, settings

np = pytest.importorskip("numpy")
STORY = EXAMPLES / "original" / "02_first_speech.json"


def test_cache_key_is_stable_and_ignores_pacing(tmp_path):
    """이미 산 목소리를 다시 사지 않는 약속 — 받아 둔 소리의 키는 글 · 목소리 · 빠르기 · 받은 소리 설정에서만 정해진다.
    쉬는 시간(pause)은 이어 붙일 때만 쓰니 키에 들어가면 안 된다.
    아래 값은 2.0.0.dev17의 값 — 바뀌면 이미 산 소리를 다시 사게 되니, 일부러 바꿀 때만 고칠 것."""
    from tutorkit.video.elevenlabs import ElevenLabsVoice

    args = ("안녕하세요 `hello`", "ko", 12345, "nar0000000000000000a", 1.0)
    keys = {ElevenLabsVoice(tmp_path / str(i), voices=settings(**kw))._key(*args)
            for i, kw in enumerate(({}, {"pause": 0.1}, {"pause": 0.55}, {"pause": 0.0}))}
    assert keys == {"1023a74674e5d367"}


def test_story_page_voices_tags_and_cache(fake, tmp_path):
    from tutorkit.video.elevenlabs import ElevenLabsVoice

    s = anim_script(load_passage(STORY).passage)
    v = ElevenLabsVoice(tmp_path / "v", voices=settings(en_speed=0.9))
    tl = build(s, v)
    voiced = [b for sc in s.scenes for b in sc.beats if b.say and not b.mute]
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
    with pytest.raises(ElevenLabsError, match="크레딧이 부족"):                 # 401이어도 키 문제가 아니라 크레딧
        c.tts("poor0000000000000000", "x", "eleven_v4")
    fake.fail["libr0000000000000000"] = (402, {"status": "payment_required",
                                              "message": "Free users cannot use library voices via the API"})
    with pytest.raises(ElevenLabsError, match="무료 요금제에서는"):
        c.tts("libr0000000000000000", "x", "eleven_v4")
    fake.fail["perm0000000000000000"] = (401, {"status": "missing_permissions",
                                              "message": "The API key is missing the permission text_to_speech"})
    with pytest.raises(ElevenLabsError, match="권한"):
        c.tts("perm0000000000000000", "x", "eleven_v4")
    with pytest.raises(ElevenLabsError, match="API 키가 맞지"):
        ElevenLabsClient(key="wrong", sleep=lambda s: None).tts("nar0000000000000000a", "x", "eleven_v4")
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    with pytest.raises(ElevenLabsError, match="tutorkit voice key"):
        ElevenLabsClient()
    monkeypatch.setenv("ELEVENLABS_API_KEY", KEY)
    monkeypatch.setenv("ELEVENLABS_BASE_URL", "http://example.com")           # 키를 엉뚱한 곳에 보내지 않게
    with pytest.raises(ElevenLabsError, match="https"):
        ElevenLabsClient()


def test_free_plan_audio_is_marked_and_renewed_after_upgrade(fake, tmp_path):
    """무료 요금제 소리는 상업적 이용 불가 (나중에 유료로 바꿔도) — 표시해 두고, 유료로 바꾸면 그 소리만 다시 받는다."""
    from tutorkit.video.elevenlabs import ElevenLabsClient, ElevenLabsVoice

    s = anim_script(load_passage(STORY).passage)
    fake.tier = "free"
    v = ElevenLabsVoice(tmp_path / "v", voices=settings())
    build(s, v)
    n = v.requests
    assert n > 0 and v.license() == "free" and "무료 요금제 크레딧에서" in v.cost_line() and fake.sub_calls == 1
    api = tmp_path / "v" / "_api"
    assert len(list(api.glob("*.free.wav"))) == n and not list(api.glob("*.paid.wav"))
    man = json.loads((tmp_path / "v" / "manifest.json").read_text(encoding="utf-8"))
    assert {c["plan"] for c in man["clips"].values()} == {"free"}
    # 아직 무료면 다시 사지 않는다
    v2 = ElevenLabsVoice(tmp_path / "v", voices=settings())
    build(s, v2)
    assert v2.requests == 0 and v2.license() == "free"
    # 유료로 바꾸면 무료 때 받은 소리를 다시 받는다 (그때 만든 소리는 계속 상업적 이용 불가라서)
    fake.tier = "starter"
    got = len(fake.got)
    v3 = ElevenLabsVoice(tmp_path / "v", voices=settings())
    build(s, v3)
    assert v3.requests == v3.renewed == n and len(fake.got) == got + n and v3.license() == "paid"
    assert len(list(api.glob("*.paid.wav"))) == n and "정가 약 $" in v3.cost_line()
    # 유료 소리만 남으면 요금제를 묻지도 않는다 — 인터넷이 없어도 그대로 만들어짐
    dead = ElevenLabsClient(base="http://127.0.0.1:9", retries=0)
    v4 = ElevenLabsVoice(tmp_path / "v", voices=settings(), client=dead)
    build(s, v4)
    assert v4.requests == 0 and v4.license() == "paid" and v4._account is None


def test_unknown_plan_when_key_cannot_read_subscription(fake, tmp_path):
    """키 권한 등으로 요금제를 못 읽으면 'unknown'으로 적고 알린다 — 유료로 확인되면 다시 받는다."""
    from tutorkit.video.elevenlabs import ElevenLabsVoice, plan_class

    assert [plan_class(t) for t in ("free", "Free", "starter", "creator", "", None)] == [
        "free", "free", "paid", "paid", "unknown", "unknown"]
    s = anim_script(load_passage(STORY).passage)
    fake.sub_fail = (401, {"status": "missing_permissions",
                           "message": "The API key you used is missing the permission user_read"})
    v = ElevenLabsVoice(tmp_path / "v", voices=settings())
    build(s, v)
    assert v.requests > 0 and v.license() == "unknown" and "권한" in v.account_error
    assert len(list((tmp_path / "v" / "_api").glob("*.unknown.wav"))) == v.requests
    fake.sub_fail, fake.tier = None, "creator"
    v2 = ElevenLabsVoice(tmp_path / "v", voices=settings())
    build(s, v2)
    assert v2.renewed == v.requests and v2.license() == "paid"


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


def test_cli_free_plan_warns_marks_page_and_blocks_assign(fake, tmp_path, monkeypatch):
    """무료 요금제: voice show · 목소리 보고에 알리고, 수업 페이지에 표시 → web assign이 올리지 않는다.
    유료로 바꾼 뒤 다시 만들면 그 소리만 다시 받고 표시가 없어진다."""
    from tutorkit.video.voices import save_settings

    r = CliRunner().invoke
    d = ["--data", str(tmp_path / "data")]
    save_settings(tmp_path / "data", settings())
    fake.tier = "free"
    monkeypatch.delenv("TUTORKIT_VOICE")
    res = r(app, ["voice", "show", *d])
    assert res.exit_code == 0 and "무료(free) — 상업적 이용 불가" in res.output and "1,234 / 10,000" in res.output
    assert KEY not in res.output
    res = r(app, ["voice", "list", *d])
    assert res.exit_code == 0 and "Voice Library에서 추가한 목소리는 API로 쓸 수 없어요" in res.output
    out = tmp_path / "out"
    res = r(app, ["video", "anim", str(STORY), "-o", str(out), *d])
    assert res.exit_code == 0, res.output
    assert "무료 요금제로 만든 소리예요" in res.output and "무료 요금제 크레딧에서" in res.output
    page = out / "02_first_speech_수업.html"
    assert '"voiceLicense": "free"' in page.read_text(encoding="utf-8")
    monkeypatch.setenv("TUTORKIT_SERVER", "http://127.0.0.1:9")                 # 막히면 서버까지 가지 않는다
    monkeypatch.setenv("TUTORKIT_TEACHER_KEY", "not-a-real-key")
    res = r(app, ["web", "assign", str(page), "--students", "민지", *d])
    assert res.exit_code == 1 and "무료 요금제로 만들었어요" in res.output and "--free-voice-ok" in res.output
    assert "서버에 연결하지 못했습니다" not in res.output
    res = r(app, ["web", "assign", str(page), "--students", "민지", "--free-voice-ok", *d])
    assert "시험용으로만" in res.output and "서버에 연결하지 못했습니다" in res.output        # 막지 않고 올리러 감
    # 유료로 바꾸고 다시 만들면 그 소리만 다시 받고, 페이지 표시가 없어진다
    fake.tier = "starter"
    res = r(app, ["video", "anim", str(STORY), "-o", str(out), *d])
    assert res.exit_code == 0 and "지금 요금제로 다시 받았어요" in res.output and "무료 요금제로 만든" not in res.output
    assert "voiceLicense" not in page.read_text(encoding="utf-8")
    res = r(app, ["voice", "show", *d])
    assert "요금제: starter — 상업적 이용 가능" in res.output


def test_cli_voice_library_and_popular(fake, tmp_path):
    """가장 많은 사람이 추가한(cloned_by_count) 목소리 — 해설은 한국어, 인물 look은 영어,
    할증 목소리는 빼고, 겹치지 않게. --apply는 내 목소리에 추가하고 data/voices.json에 저장
    (두 번 해도 다시 추가하지 않음)."""
    from tutorkit.video.elevenlabs import ElevenLabsClient, popular_plan

    r = CliRunner().invoke
    d = ["--data", str(tmp_path / "data")]
    res = r(app, ["voice", "library", "--lang", "ko"])
    assert res.exit_code == 0, res.output
    assert res.output.index("Hana") < res.output.index("Dohyun") and "Jisoo" not in res.output
    assert "9,000명" in res.output
    q = fake.lib_queries[-1]
    assert q["sort"] == ["cloned_by_count"] and q["include_custom_rates"] == ["false"] and q["language"] == ["ko"]
    res = r(app, ["voice", "popular", *d])
    assert res.exit_code == 0, res.output
    assert "해설 (ko): Hana" in res.output and "여학생 (en · female · young): Emma" in res.output
    assert "남학생 (en · male · young): Liam" in res.output and "다음 후보: Noah 20,000명" in res.output
    assert "Olivia" not in res.output and not fake.added and not (tmp_path / "data" / "voices.json").exists()
    res = r(app, ["voice", "popular", "--apply", *d])
    assert res.exit_code == 0, res.output
    assert [a[2] for a in fake.added] == ["Hana", "Liam", "Emma", "James", "Grace", "Arthur", "Edith"]
    assert fake.added[0][:2] == ("own01", "kor00000000000000001")
    vs = load_settings(tmp_path / "data")
    assert vs.elevenlabs.narrator.voice == "kor00000000000000001"
    assert vs.elevenlabs.names["eng00000000000000006"] == "Arthur"
    assert vs.look("girl", "elevenlabs").voices == ["eng00000000000000003"] and vs.engine == "supertonic"
    assert "voice engine elevenlabs" in res.output and "voice audition" in res.output
    res = r(app, ["voice", "popular", "--apply", *d])
    assert res.exit_code == 0 and len(fake.added) == 7 and "이미 내 목소리에 있음" in res.output
    # 서버가 성별 · 나이 거르기를 받지 않아도(422) 거르기 없이 받아 여기서 골라 같은 결과
    fake.lib_strict = True
    plan = popular_plan(ElevenLabsClient(sleep=lambda s: None))
    assert [p["pick"]["name"] for p in plan] == ["Hana", "Liam", "Emma", "James", "Grace", "Arthur", "Edith"]


def test_cli_popular_without_voices_write(fake, tmp_path):
    """키에 '보이스 쓰기' 권한이 없으면 내 목소리에 추가하지 않고 Voice Library ID 그대로 저장 (저장은 선택 사항)."""
    from tutorkit.video.elevenlabs import _message

    why = "The API key you used is missing the permission voices_write"
    msg = _message(401, json.dumps({"detail": {"status": "missing_permissions", "message": why}}).encode())
    assert "'보이스(Voices) 쓰기' 권한이 없어요" in msg and "편집" in msg
    fake.no_write = True
    d = ["--data", str(tmp_path / "data")]
    res = CliRunner().invoke(app, ["voice", "popular", "--apply", *d])
    assert res.exit_code == 0, res.output
    assert "Voice Library ID 그대로 저장: Hana, Liam, Emma, James, Grace, Arthur, Edith" in res.output
    assert not fake.added
    vs = load_settings(tmp_path / "data")
    assert vs.elevenlabs.narrator.voice == "kor00000000000000001"
    assert vs.elevenlabs.names["eng00000000000000001"] == "Liam"
    out = tmp_path / "say.wav"
    res = CliRunner().invoke(app, ["voice", "say", "안녕하세요", "-o", str(out), "--no-open",
                                   "--engine", "elevenlabs", *d])
    assert res.exit_code == 0, res.output
    assert fake.got[-1]["voice"] == "kor00000000000000001"                    # Voice Library ID로 바로 소리 만들기


def test_cli_voice_key_checks_then_saves(fake, monkeypatch):
    """키는 입력 칸으로만 받는다 — ElevenLabs에 확인한 뒤 저장, 틀리면 저장하지 않음, 화면에는 값이 나오지 않음."""
    saved: dict = {}
    monkeypatch.setattr("tutorkit.userenv.save", lambda name, value: saved.__setitem__(name, value))
    r = CliRunner().invoke
    monkeypatch.setattr("tutorkit.userenv.read_secret", lambda prompt: KEY)
    res = r(app, ["voice", "key"])
    assert res.exit_code == 0, res.output
    assert saved == {"ELEVENLABS_API_KEY": KEY} and "요금제: starter — 상업적 이용 가능" in res.output
    assert KEY not in res.output and fake.sub_calls == 1
    saved.clear()
    monkeypatch.setattr("tutorkit.userenv.read_secret", lambda prompt: "wrong-key-0000000000000000")
    res = r(app, ["voice", "key"])
    assert res.exit_code == 2 and not saved and "저장하지 않았어요" in res.output and "API 키가 맞지" in res.output
    monkeypatch.setattr("tutorkit.userenv.read_secret", lambda prompt: "")
    assert r(app, ["voice", "key"]).exit_code == 2 and not saved
    monkeypatch.setattr("tutorkit.userenv.read_secret", lambda prompt: "sk_ab cd")         # 덜 복사된 모양
    assert r(app, ["voice", "key"]).exit_code == 2 and not saved
    res = r(app, ["voice", "key", "--remove"])
    assert res.exit_code == 0 and saved == {"ELEVENLABS_API_KEY": None}


def test_userenv_outside_windows(monkeypatch):
    """Windows가 아니면 프로세스 환경 변수만 읽고, 저장은 안내만 (키 값은 어디에도 출력하지 않음)."""
    import getpass

    from tutorkit import userenv

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("TUTORKIT_TEST_SECRET", " abc ")
    assert userenv.get("TUTORKIT_TEST_SECRET") == "abc" and userenv.get("TUTORKIT_NOT_SET_X") == ""
    with pytest.raises(RuntimeError, match="Windows"):
        userenv.save("TUTORKIT_TEST_SECRET", "x")
    monkeypatch.setattr(getpass, "getpass", lambda prompt: "  pasted-secret  ")
    assert userenv.read_secret("키: ") == "pasted-secret"
    monkeypatch.setattr(getpass, "getpass", lambda prompt: "\x1b[200~pasted-secret\x1b[201~")   # 붙여 넣기 표시
    assert userenv.read_secret("키: ") == "pasted-secret"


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
