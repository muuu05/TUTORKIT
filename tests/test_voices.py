"""인물별 목소리 · 목소리 설정 · 발음 — 대사 비트, 배정, 빠르기, 발음 사전, `tutorkit voice` 명령."""
import json
import types

import pytest
from typer.testing import CliRunner

from tutorkit.cli import app
from tutorkit.io import load_passage
from tutorkit.rules import Context, Scope, run
from tutorkit.rules.video import VideoCheck
from tutorkit.video.anim import anim_script
from tutorkit.video.speech import segments
from tutorkit.video.timeline import build
from tutorkit.video.voices import (
    PAUSE_CHOICES,
    PAUSE_DEFAULT,
    EngineVoices,
    LexEntry,
    LookVoices,
    Role,
    VoiceSettings,
    cast_plan,
    describe,
    load_settings,
    parse_pause,
    pause_label,
    save_settings,
)

from .conftest import EXAMPLES

np = pytest.importorskip("numpy")
STORY = EXAMPLES / "original" / "02_first_speech.json"


@pytest.fixture(scope="module")
def story():
    return load_passage(STORY)


class FakeEngine:
    sample_rate = 24000

    def __init__(self):
        self.calls = []

    def unsupported(self, text):
        return []

    def synth(self, text, lang, seed, style="M4", speed=1.0):
        self.calls.append({"text": text, "lang": lang, "seed": seed, "style": style, "speed": speed})
        sr = self.sample_rate
        t = np.arange(int(sr * (0.4 + 0.05 * len(text)))) / sr
        tone = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        return np.concatenate([np.zeros(2400, np.float32), tone, np.zeros(2400, np.float32)])


# ---------------------------------------------------------------------------
# 대사 비트
# ---------------------------------------------------------------------------
def test_dialogue_beats_before_narration(story):
    s = anim_script(story.passage)
    shots = [sc for sc in s.scenes if sc.kind == "shot"]
    talk = [(si, bi, b) for si, sc in enumerate(shots) for bi, b in enumerate(sc.beats) if b.speaker]
    assert [(b.speaker, b.say) for _, _, b in talk] == [("mina", "`What if I forget everything?`"),
                                                         ("kim", "`You don't have to be perfect.`")]
    for si, bi, b in talk:
        nxt = shots[si].beats[bi + 1]
        k = next(d for d in b.do if d.startswith("en:"))
        assert f"say:{b.speaker}" in b.do and k in nxt.do         # 같은 문장 — 대사 다음에 해설이 해석을 읽는다
        assert not nxt.speaker and not any(d.startswith("say:") for d in nxt.do)
    assert run(Scope.VIDEO, VideoCheck(s, None), Context()) == []                  # M701 · M707 통과


def test_m707_wrong_speaker_or_line(story):
    s = anim_script(story.passage)
    sc = next(sc for sc in s.scenes if sc.kind == "shot")
    b = next(b for b in sc.beats if b.speaker)
    b.speaker = "kim"                                             # 첫 장면에는 김 선생님이 없다
    found = run(Scope.VIDEO, VideoCheck(s, None), Context())
    assert any(f.rule == "M707" and "없음" in f.message for f in found)
    b.speaker = "mina"
    b.say = "`I am fine.`"                                        # 말풍선과 다른 글
    found = run(Scope.VIDEO, VideoCheck(s, None), Context())
    assert any(f.rule == "M707" and "다름" in f.message for f in found)


# ---------------------------------------------------------------------------
# 목소리 배정
# ---------------------------------------------------------------------------
def test_cast_plan_by_look_distinct_and_override(story):
    s = anim_script(story.passage)
    plan = cast_plan(s, VoiceSettings())
    assert plan["mina"]["voice"] == "F2" and plan["kim"]["voice"] == "M1"         # girl · man 목록의 첫 목소리
    assert plan["mina"]["name"] == "Mina" and plan["kim"]["speed"] == 1.0
    # 같은 look의 인물이 둘 말하면 서로 다른 목소리, 해설 목소리와도 겹치지 않게
    vs = VoiceSettings(supertonic=EngineVoices(narrator=Role(voice="F2"),
                                               looks={"girl": LookVoices(voices=["F2", "F3", "F4"])}))
    for sc in s.scenes:
        if sc.shot and "kim" in sc.shot["cast"]:
            sc.shot["cast"]["kim"]["look"] = "girl"
    plan = cast_plan(s, vs)
    assert plan["mina"]["voice"] == "F3" and plan["kim"]["voice"] == "F4"
    # cast에 직접 적은 목소리 · 빠르기가 먼저
    for sc in s.scenes:
        if sc.shot and "kim" in sc.shot["cast"]:
            sc.shot["cast"]["kim"].update(voice="F3", speed=0.85)
    plan = cast_plan(s, vs)
    assert plan["kim"] == {"voice": "F3", "speed": 0.85, "name": "Mr. Kim", "look": "girl", "fallback": False}
    assert plan["mina"]["voice"] == "F4"


def test_supertonic_dialogue_voices_and_en_speed(story, tmp_path):
    from tutorkit.video.supertonic import SupertonicVoice

    s = anim_script(story.passage)
    eng = FakeEngine()
    vs = VoiceSettings(en_speed=0.9, supertonic=EngineVoices(narrator=Role(voice="M4"),
                                                             looks={"man": LookVoices(voices=["M3"], speed=0.95)}))
    v = SupertonicVoice(tmp_path / "v", engine=eng, voices=vs)
    tl = build(s, v)
    by_style = {}
    for c in eng.calls:
        by_style.setdefault(c["style"], []).append(c)
    assert {c["text"] for c in by_style["F2"]} == {"What if I forget everything?"}
    assert by_style["F2"][0]["speed"] == pytest.approx(0.9)                       # 영어 × en_speed
    kim = by_style["M3"][0]
    assert kim["text"] == "You don't have to be perfect." and kim["speed"] == pytest.approx(0.855)   # 0.95 × 0.9
    narr = by_style["M4"]
    assert all(c["speed"] == (pytest.approx(0.9) if c["lang"] == "en" else 1.0) for c in narr)
    man = json.loads((tmp_path / "v" / "manifest.json").read_text(encoding="utf-8"))
    talk = [c for c in man["clips"].values() if c["speaker"]]
    assert {(c["speaker"], c["voice"]) for c in talk} == {("mina", "F2"), ("kim", "M3")}
    assert man["cast"]["kim"]["voice"] == "M3" and v.describe() == "해설 M4 · Mina F2 · Mr. Kim M3(×0.95)"
    # 대사 비트는 자막 대신 말풍선 · 마스코트 입은 해설에만
    from tutorkit.video.render import build_html, mouth_track

    cues = json.loads(build_html(s, tl, 30, interactive=True).split("window.CUES = ", 1)[1].split(";</script>", 1)[0])
    assert not any("forget everything" in sub[2] for sub in cues["subs"])
    tb = next(b for ts in tl.scenes for b in ts.beats if b.speaker == "mina")
    fps = 30
    mouth = mouth_track(tl, fps)
    mid = int((tb.start + tb.lead + 0.3) * fps)
    assert set(mouth[mid:mid + 5]) == {"0"}
    # 인물 목소리를 바꾸면 그 인물의 대사만 다시 만든다
    girl5 = vs.supertonic.model_copy(update={"looks": {**vs.supertonic.looks, "girl": LookVoices(voices=["F5"])}})
    v2 = SupertonicVoice(tmp_path / "v", engine=FakeEngine(), voices=vs.with_engine("supertonic", girl5))
    build(s, v2)
    assert v2.made == 1


def test_recording_guide_names_speakers(story):
    from tutorkit.video.voice import recording_guide

    guide = recording_guide(anim_script(story.passage))
    assert "(Mina) What if I forget everything?" in guide and "(Mr. Kim) You don't have to be perfect." in guide


# ---------------------------------------------------------------------------
# 발음
# ---------------------------------------------------------------------------
def test_reading_rules_and_lexicon():
    assert segments("순서는 (A)-(C)-(B)예요.") == [("ko", "순서는 에이, 씨, 비예요.")]
    assert segments("②와 ④는 ①~⑤ 중") == [("ko", "이 번과 사 번은 일 번부터 오 번 중")]
    assert segments("정답은 ③번") == [("ko", "정답은 삼 번")]
    assert segments("`Mr. Kim smiled, e.g. at Dr. Lee.`") == [("en", "Mister Kim smiled, for example at Doctor Lee.")]
    lex = [("nodding", "nod ding"), ("Mina", "미나")]
    assert segments("`Her friends were NODDING.`", lex) == [("en", "Her friends were nod ding.")]
    assert segments("`Mina smiled.`", lex) == [("ko", "미나"), ("en", "smiled.")]        # 한글로 바꾸면 한국어로 읽는다
    assert segments("Mina는 웃었다", lex) == [("ko", "미나는 웃었다")]


# ---------------------------------------------------------------------------
# 설정 파일
# ---------------------------------------------------------------------------
def test_settings_file_roundtrip(tmp_path):
    assert load_settings(tmp_path).narrator().voice == "M4"                      # 파일이 없으면 기본값
    # 2.0.0.dev6 형식(맨 위 narrator · looks)은 Supertonic 설정으로 읽는다
    (tmp_path / "voices.json").write_text(json.dumps({"narrator": {"voice": "F1", "speed": 0.95},
                                                      "looks": {"girl": {"voices": ["F3"]}}}), encoding="utf-8")
    vs = load_settings(tmp_path)
    assert vs.narrator().voice == "F1" and vs.look("girl").voices == ["F3"] and vs.look("grandpa").speed == 0.9
    assert vs.elevenlabs.model == "eleven_v4" and vs.narrator("elevenlabs") is None
    assert vs.look("girl", "elevenlabs") is None
    vs = vs.model_copy(update={"lexicon": [LexEntry(**{"from": "Mr.", "to": "Mister"})]})
    save_settings(tmp_path, vs)
    saved = json.loads((tmp_path / "voices.json").read_text(encoding="utf-8"))
    assert saved["lexicon"] == [{"from": "Mr.", "to": "Mister"}]
    assert load_settings(tmp_path).lex() == [("Mr.", "Mister")]
    (tmp_path / "voices.json").write_text('{"narrator": {"voice": "F1", "speed": 3}}', encoding="utf-8")
    with pytest.raises(ValueError, match="목소리 설정"):
        load_settings(tmp_path)


def test_pause_setting(tmp_path):
    """문장 사이 쉬는 시간 — 기본 0.25초, 짧게 · 보통 · 길게 이름으로도, 범위는 0~1.5초."""
    assert VoiceSettings().pause == PAUSE_DEFAULT == 0.25
    assert [(v, n) for v, n in PAUSE_CHOICES] == [(0.10, "짧게"), (0.25, "보통"), (0.55, "길게")]
    assert parse_pause("짧게") == 0.10 and parse_pause(" 보통 ") == 0.25 and parse_pause("길게") == 0.55
    assert parse_pause("0.3") == 0.3 and parse_pause(0) == 0.0 and parse_pause("1.5") == 1.5
    for bad in ("-0.1", "1.6", "abc", "", None):
        with pytest.raises(ValueError, match="쉬는 시간"):
            parse_pause(bad)
    with pytest.raises(ValueError):
        VoiceSettings(pause=2)
    # 파일에 없으면 기본값 (예전 voices.json), 저장하면 적힌다
    assert load_settings(tmp_path).pause == 0.25
    (tmp_path / "voices.json").write_text(json.dumps({"engine": "elevenlabs"}), encoding="utf-8")
    assert load_settings(tmp_path).pause == 0.25
    save_settings(tmp_path, VoiceSettings(pause=0.1))
    assert json.loads((tmp_path / "voices.json").read_text(encoding="utf-8"))["pause"] == 0.1
    assert load_settings(tmp_path).pause == 0.1
    assert "문장 사이 쉬는 시간: 짧게 (0.1초)" in describe(VoiceSettings(pause=0.1))
    assert "문장 사이 쉬는 시간: 보통 (0.25초)" in describe(VoiceSettings())
    assert pause_label(0.3) == "0.3초" and pause_label(0.55) == "길게 (0.55초)"


# ---------------------------------------------------------------------------
# 명령: tutorkit voice …
# ---------------------------------------------------------------------------
def test_cli_voice_set_pause(tmp_path):
    r = CliRunner().invoke
    d = ["--data", str(tmp_path)]
    res = r(app, ["voice", "show", *d])
    assert res.exit_code == 0 and "문장 사이 쉬는 시간: 보통 (0.25초)" in res.output
    res = r(app, ["voice", "set", "pause", "짧게", *d])
    assert res.exit_code == 0, res.output
    assert load_settings(tmp_path).pause == 0.10 and "짧게 (0.1초)" in res.output
    assert r(app, ["voice", "set", "쉬기", "0.4", *d]).exit_code == 0 and load_settings(tmp_path).pause == 0.4
    assert r(app, ["voice", "set", "pause", "길게", *d]).exit_code == 0 and load_settings(tmp_path).pause == 0.55
    for bad in ("3", "빨리", ""):
        res = r(app, ["voice", "set", "pause", bad, *d])
        assert res.exit_code == 2 and "쉬는 시간" in res.output
    assert load_settings(tmp_path).pause == 0.55                                  # 잘못된 값은 저장하지 않는다


def test_cli_voice_set_show_fix(tmp_path):
    r = CliRunner().invoke
    d = ["--data", str(tmp_path)]
    res = r(app, ["voice", "show", *d])
    assert res.exit_code == 0 and "해설: M4" in res.output and "기본값" in res.output
    res = r(app, ["voice", "set", "girl", "f3,F4", "--speed", "1.05", *d])
    assert res.exit_code == 0, res.output
    res = r(app, ["voice", "set", "narrator", "M2", *d])
    assert res.exit_code == 0
    res = r(app, ["voice", "set", "en-speed", "0.9", *d])
    assert res.exit_code == 0
    vs = load_settings(tmp_path)
    assert vs.look("girl").voices == ["F3", "F4"] and vs.look("girl").speed == 1.05
    assert vs.narrator().voice == "M2" and vs.en_speed == 0.9
    assert json.loads((tmp_path / "voices.json").read_text(encoding="utf-8"))["supertonic"]["narrator"]["voice"] == "M2"
    assert r(app, ["voice", "set", "girl", "X9", *d]).exit_code == 2            # 모르는 목소리
    assert r(app, ["voice", "set", "dragon", "M1", *d]).exit_code == 2          # 모르는 대상
    assert r(app, ["voice", "set", "en-speed", "2", *d]).exit_code == 2
    res = r(app, ["voice", "fix", "Mr. Kim", "Mister Kim", *d])
    assert res.exit_code == 0 and load_settings(tmp_path).lex() == [("Mr. Kim", "Mister Kim")]
    res = r(app, ["voice", "fix", *d])
    assert "Mr. Kim → Mister Kim" in res.output
    res = r(app, ["voice", "fix", "Mr. Kim", "--remove", *d])
    assert res.exit_code == 0 and load_settings(tmp_path).lexicon == []


@pytest.fixture()
def fake_supertonic(monkeypatch):
    """Supertonic 대신 가짜 합성기 (모델 없이 명령 흐름만)."""
    from tutorkit.video import supertonic as st

    made = []

    def fake_engine(*a, **k):
        e = FakeEngine()
        made.append(e)
        return e

    monkeypatch.setattr(st, "supertonic_installed", lambda: True)
    monkeypatch.setattr(st, "SupertonicEngine", fake_engine)
    return types.SimpleNamespace(engines=made)


def test_cli_voice_say_and_audition(tmp_path, fake_supertonic):
    from tutorkit.video.audio import decode

    r = CliRunner().invoke
    d = ["--data", str(tmp_path / "data")]
    out = tmp_path / "say.wav"
    res = r(app, ["voice", "say", "정답은 ① `less`!", "--as", "girl", "-o", str(out), "--no-open", *d])
    assert res.exit_code == 0, res.output
    assert "[ko] 정답은 일 번 · [en] less!" in res.output and "여학생 F2" in res.output
    assert len(decode(out)) > 0
    calls = fake_supertonic.engines[-1].calls
    assert {c["style"] for c in calls} == {"F2"}
    page = tmp_path / "듣기.html"
    res = r(app, ["voice", "audition", "--voices", "M4,F2", "--speeds", "0.9,1.0", "-o", str(page), "--no-open", *d])
    assert res.exit_code == 0, res.output
    html = page.read_text(encoding="utf-8")
    assert html.count("<audio") == 2 * 3 * 2 and "data:audio/" in html and "What if I forget everything?" in html
    assert "해설" in html and "tutorkit voice set" in html


def test_cli_voice_needs_supertonic(tmp_path, monkeypatch):
    from tutorkit.video import supertonic as st

    monkeypatch.setattr(st, "supertonic_installed", lambda: False)
    res = CliRunner().invoke(app, ["voice", "say", "안녕", "--no-open", "--data", str(tmp_path)])
    assert res.exit_code == 2 and "pip install supertonic" in res.output


def test_auto_voice_uses_supertonic_when_installed(tmp_path, monkeypatch, fake_supertonic, story):
    from tutorkit.video.voice import Voice, make_voice

    assert type(make_voice("auto", folder=tmp_path)) is Voice              # TUTORKIT_VOICE=silent (conftest)
    monkeypatch.setenv("TUTORKIT_VOICE", "supertonic:F1")
    assert make_voice("auto", folder=tmp_path).settings["style"] == "F1"
    monkeypatch.delenv("TUTORKIT_VOICE")
    assert make_voice("auto", folder=tmp_path).name == "supertonic"
    monkeypatch.setattr("tutorkit.video.supertonic.supertonic_installed", lambda: False)
    assert type(make_voice("auto", folder=tmp_path)) is Voice
    res = CliRunner().invoke(app, ["video", "anim", str(STORY), "-o", str(tmp_path), "--script-only"])
    assert res.exit_code == 0 and "목소리 없음" not in res.output               # 대본만 만들 때는 안내도 없이
    # 설정 엔진이 ElevenLabs인데 키가 없으면 Supertonic으로 (까닭을 알려 줌)
    monkeypatch.setattr("tutorkit.video.supertonic.supertonic_installed", lambda: True)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    v = make_voice("auto", folder=tmp_path, voices=VoiceSettings(engine="elevenlabs"))
    assert v.name == "supertonic" and "ELEVENLABS_API_KEY" in v.note


def test_auto_voice_falls_back_when_model_missing(tmp_path, monkeypatch, story):
    """Supertonic은 깔렸는데 모델을 못 내려받으면(인터넷 없음 등) 자막 + 효과음으로 계속 만든다."""
    from tutorkit.video import supertonic as st

    def broken(*a, **k):
        raise ConnectionError("Failed to download model")

    monkeypatch.delenv("TUTORKIT_VOICE")
    monkeypatch.setattr(st, "supertonic_installed", lambda: True)
    monkeypatch.setattr(st, "SupertonicEngine", broken)
    res = CliRunner().invoke(app, ["video", "anim", str(STORY), "-o", str(tmp_path), "--play"])
    assert res.exit_code == 0, res.output
    assert "자막 + 효과음으로 만들어요" in res.output and (tmp_path / "02_first_speech_수업.html").exists()
    res = CliRunner().invoke(app, ["video", "anim", str(STORY), "-o", str(tmp_path), "--voice", "supertonic"])
    assert res.exit_code == 2 and "✗ 목소리" in res.output                       # 직접 고른 목소리는 멈춘다
