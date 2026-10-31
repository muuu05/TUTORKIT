"""설명 영상 — 대본 · 타임라인 · 소리 · 규칙 · HTML (브라우저 없이). 실제 렌더링은 맨 아래 slow 테스트."""

from __future__ import annotations

import json
import re
import shutil

import pytest
from typer.testing import CliRunner

from tutorkit.cli import app
from tutorkit.report import Miss
from tutorkit.rules import Context, Scope, run
from tutorkit.rules.video import VideoCheck
from tutorkit.video.model import Beat, Quiz, Scene, Script
from tutorkit.video.script import chunks, passage_script, review_script
from tutorkit.video.timeline import CPS, INTRO, LEAD, OUTRO, OUTRO_MIN, VPAD, build, gaps, outro, plain, srt
from tutorkit.video.voice import RecordedVoice, Voice, make_voice, recording_guide

np = pytest.importorskip("numpy")


def rules_of(script, tl=None, voice="silent"):
    return {v.rule for v in run(Scope.VIDEO, VideoCheck(script, tl, None, voice), Context())}


# ---------------------------------------------------------------------------
# 대본
# ---------------------------------------------------------------------------
def test_passage_script_structure(original):
    p = original.passage
    s = passage_script(p)
    kinds = [sc.kind for sc in s.scenes]
    assert kinds[0] == "title" and kinds[1] == "summary" and kinds[-2:] == ["recap", "end"]
    assert kinds.count("sentence") == len(p.sents)
    assert kinds.count("quiz") == 2
    sentences = [sc for sc in s.scenes if sc.kind == "sentence"]
    # 포인트가 있는 문장은 형광펜 구간 = 카드 수, 포인트마다 mark 비트
    for sc in sentences:
        marks = re.findall(r"\[\[(\d+)\|", sc.en)
        assert len(marks) == len(sc.cards)
        assert {d for b in sc.beats for d in b.do if d.startswith("mark:")} == {f"mark:{k}" for k in marks}
    assert sum(len(sc.cards) for sc in sentences) == len(p.points)
    recap = s.scenes[-2]
    assert len(recap.bullets) == len(p.points)
    assert rules_of(s, build(s, Voice())) == set()


def test_passage_script_uses_only_data(original):
    """내레이션은 데이터(해석·근거)에서만 — 근거 문장이 그대로 들어 있다."""
    p = original.passage
    said = " ".join(plain(b.say) for sc in passage_script(p).scenes for b in sc.beats)
    for pt in p.points:
        for part in chunks(pt.why):
            assert plain(part) in said
    for _, ko in p.sents:
        assert ko in said


def test_passage_script_deterministic(original):
    a = passage_script(original.passage, seed=3).model_dump_json()
    assert a == passage_script(original.passage, seed=3).model_dump_json()


def test_chunks_split_on_sentences():
    text = "첫 문장은 꽤 길게 써서 기준을 넘기도록 만든다. " * 3 + "`Mr. Kim. said` 안에서는 나누지 않는다."
    parts = chunks(text, limit=40)
    assert len(parts) > 1
    assert all(p.count("`") % 2 == 0 for p in parts)
    assert " ".join(parts).replace("  ", " ").strip() == text.strip()
    assert chunks("짧은 말.", limit=40) == ["짧은 말."]


def misses_for(ref: str) -> list[Miss]:
    return [
        Miss("2026-10-02", ref, 5, "strengthens", "strengthens", ["수일치"], False, "주어의 핵심은 The effort(단수).",
             "missed"),
        Miss("2026-10-02", ref, 5, "strengthens", "strengthens", ["수일치"], False, "중복 — 한 번만", "missed"),
        Miss("2026-10-01", ref, 3, "that", "that", ["관계사"], False, "선행사 details + 주어가 빠진 절.", "misjudged"),
        Miss("2026-10-01", "없는 지문 9번", 1, "x", "which", ["관계사"], True, "데이터가 없으면 근거만.", "missed"),
    ]


def test_review_script_retrieval_first(original):
    p = original.passage
    s = review_script("학생A", misses_for(p.ref), {p.ref: p})
    kinds = [sc.kind for sc in s.scenes]
    assert kinds == ["title", "quiz", "sentence", "quiz", "sentence", "summary", "recap", "end"]
    q1, q3 = s.scenes[1], s.scenes[3]              # 같은 지문은 문장 순서로 (3번 → 5번, 2026-10-31)
    assert q1.quiz.options[q1.quiz.answer] == "that" and q3.quiz.options[q3.quiz.answer] == "strengthens"
    assert "다시 풀어" in q1.beats[0].say
    assert "맞는 표현인데" in q1.beats[0].say                     # misjudged 안내
    assert "한 번 더 풀어" in q3.beats[0].say
    assert s.scenes[5].gist == "데이터가 없으면 근거만."
    assert len(s.scenes[-2].bullets) == 3                       # 중복 제거
    assert s.sources == [p.ref]
    assert rules_of(s, build(s, Voice())) == set()
    with pytest.raises(ValueError):
        review_script("학생A", [], {p.ref: p})


# ---------------------------------------------------------------------------
# 타임라인 · 자막 · 녹음
# ---------------------------------------------------------------------------
def tiny_script() -> Script:
    return Script(title="t", mode="passage", scenes=[
        Scene(kind="title", title="제목",
              beats=[Beat(say="안녕하세요 `hello` 여러분", do=["show:title"], min_seconds=1.0)]),
        Scene(kind="sentence", title="1번 문장", en="I [[1|like]] it.", ko="나는 그것을 좋아한다.",
              beats=[Beat(say="1번 문장.", do=["type:en"], min_seconds=2.0),
                     Beat(say="", do=["mark:1"], min_seconds=0.5)]),
    ])


def test_timeline_silent():
    s = tiny_script()
    tl = build(s, Voice())
    b0 = tl.scenes[0].beats[0]
    assert b0.start == pytest.approx(INTRO)
    assert b0.end - b0.start == pytest.approx(max(1.0, len(plain(b0.say)) / CPS + 0.35))
    assert tl.scenes[1].start == pytest.approx(tl.scenes[0].end)
    assert tl.total == pytest.approx(tl.scenes[-1].end)
    assert tl.scenes[1].beats[0].end - tl.scenes[1].beats[0].start == pytest.approx(2.0)
    assert tl.scenes[0].end == pytest.approx(b0.end + OUTRO)


def test_srt_plain_text():
    out = srt(build(tiny_script(), Voice()))
    assert out.startswith("1\n00:00:00,600 --> ")
    assert "`" not in out and "hello" in out
    assert out.count("-->") == 2                              # 말이 없는 비트는 자막 없음


def test_recorded_voice(tmp_path):
    from tutorkit.video import audio as A

    A.write_wav(tmp_path / "01-01.wav", np.zeros(int(A.SR * 2.5), dtype=np.float32) + 0.1)
    v = make_voice(f"recorded:{tmp_path}")
    assert isinstance(v, RecordedVoice)
    s = tiny_script()
    tl = build(s, v)
    b0 = tl.scenes[0].beats[0]
    assert tl.voiced == 1 and b0.end - b0.start == pytest.approx(LEAD + 2.5 + VPAD, abs=0.01)   # 앞 LEAD · 뒤 VPAD
    assert b0.lead == pytest.approx(LEAD)
    assert "M706" in rules_of(s, tl, voice="recorded")          # 02-01 녹음이 없음
    guide = recording_guide(s)
    assert "01-01" in guide and "02-01" in guide and "`" not in guide
    with pytest.raises(ValueError):
        make_voice("tts:없음")


def _two_sentence_script() -> Script:
    return Script(title="t", mode="passage", scenes=[
        Scene(kind="title", title="제목", beats=[Beat(say="첫째 문장.", do=["show:title"], min_seconds=1.0),
                                                 Beat(say="둘째 문장.", do=["ko"], min_seconds=1.0)])])


def _voice_with_two_clips(tmp_path, pause=None):
    from tutorkit.video import audio as A

    for stem, sec in (("01-01", 2.0), ("01-02", 1.5)):
        A.write_wav(tmp_path / f"{stem}.wav", np.full(int(A.SR * sec), 0.2, dtype=np.float32))
    v = make_voice(f"recorded:{tmp_path}")
    v.pause = pause
    return v


def _gap_between(tl) -> float:
    """첫째 소리가 끝난 때 → 둘째 소리가 시작하는 때 (초) = 문장 사이에 더한 쉬는 시간."""
    a, b = tl.scenes[0].beats
    return (b.start + b.lead) - (a.start + a.lead + len(a.clip) / 44100)


def test_pause_between_sentences_defaults(tmp_path):
    """문장 사이에 더하는 쉬는 시간의 기본값 = LEAD + VPAD (0.25초 — 예전 0.55초는 문장마다 끊겨 들렸다)."""
    tl = build(_two_sentence_script(), _voice_with_two_clips(tmp_path))
    assert _gap_between(tl) == pytest.approx(LEAD + VPAD) == pytest.approx(0.25)
    assert tl.scenes[0].beats[0].lead == pytest.approx(LEAD)
    assert LEAD + VPAD < 0.55 - 0.2                                      # 예전(0.15 + 0.40)보다 확실히 짧게


def test_pause_setting_changes_gap(tmp_path):
    """목소리의 pause(목소리 설정) · build(pause=)로 문장 사이를 줄이고 늘린다 — 소리 길이는 그대로."""
    s = _two_sentence_script()
    for pause in (0.10, 0.25, 0.55, 1.0):
        tl = build(s, _voice_with_two_clips(tmp_path, pause=pause))
        assert _gap_between(tl) == pytest.approx(pause)
        a = tl.scenes[0].beats[0]
        assert a.end - a.start == pytest.approx(a.lead + len(a.clip) / 44100 + (pause - a.lead))
    v = _voice_with_two_clips(tmp_path, pause=0.55)
    assert _gap_between(build(s, v, pause=0.10)) == pytest.approx(0.10)      # 인자가 목소리 설정보다 앞
    assert _gap_between(build(s, v)) == pytest.approx(0.55)
    assert _gap_between(build(s, _voice_with_two_clips(tmp_path, pause=0.0))) == pytest.approx(0.0)


def test_gaps_split():
    assert gaps(None) == (LEAD, VPAD)
    lead, vpad = gaps(0.25)
    assert (lead, vpad) == (pytest.approx(LEAD), pytest.approx(VPAD))
    lead, vpad = gaps(0.10)
    assert lead == pytest.approx(0.04) and lead + vpad == pytest.approx(0.10)       # 짧으면 앞도 비례해서
    lead, vpad = gaps(0.55)
    assert lead == pytest.approx(LEAD) and lead + vpad == pytest.approx(0.55)
    assert gaps(-1) == (0.0, 0.0)


def test_pause_does_not_shorten_below_min_seconds(tmp_path):
    """쉬는 시간을 줄여도 비트의 최소 길이(영어 읽는 시간 등)는 지킨다."""
    s = Script(title="t", mode="passage", scenes=[
        Scene(kind="title", title="제목", beats=[Beat(say="짧아요.", do=["show:title"], min_seconds=5.0)])])
    from tutorkit.video import audio as A

    A.write_wav(tmp_path / "01-01.wav", np.full(A.SR, 0.2, dtype=np.float32))
    v = make_voice(f"recorded:{tmp_path}")
    v.pause = 0.0
    b = build(s, v).scenes[0].beats[0]
    assert b.end - b.start == pytest.approx(5.0)


def test_outro_follows_pause(tmp_path):
    """장면 끝에 머무는 시간도 쉬는 시간에 맞춘다 — 지문 해설은 문장 하나가 장면 하나라 이게 길면 문장마다 끊긴다."""
    assert outro(0.55) == pytest.approx(OUTRO) and outro(1.0) == pytest.approx(OUTRO)      # 길게 = 예전 그대로
    assert outro(0.0) == pytest.approx(OUTRO_MIN) == pytest.approx(0.28)         # 사라지는 효과는 지킨다
    assert OUTRO_MIN < outro(0.10) < outro(None) < OUTRO and outro(None) == pytest.approx(outro(LEAD + VPAD))
    s = Script(title="t", mode="passage", scenes=[
        Scene(kind="title", title="가", beats=[Beat(say="첫째.", do=["show:title"], min_seconds=1.0)]),
        Scene(kind="title", title="나", beats=[Beat(say="둘째.", do=["show:title"], min_seconds=1.0)]),
        Scene(kind="title", title="다", beats=[Beat(say="", do=["show:title"], min_seconds=1.0)])])
    from tutorkit.video import audio as A

    for stem in ("01-01", "02-01"):                                       # 3번째 장면은 목소리 없음
        A.write_wav(tmp_path / f"{stem}.wav", np.full(A.SR, 0.2, dtype=np.float32))
    v = make_voice(f"recorded:{tmp_path}")
    for pause in (0.10, 0.25, 0.55):
        tl = build(s, v, pause=pause)
        for sc in tl.scenes[:2]:
            assert sc.end == pytest.approx(sc.beats[-1].end + outro(pause))
        assert tl.scenes[2].end == pytest.approx(tl.scenes[2].beats[-1].end + OUTRO)   # 목소리 없는 장면은 그대로


def test_long_pause_matches_old_timing(tmp_path):
    """'길게'(0.55초)는 2.0.0.dev17까지의 길이와 같다 — 앞 0.15 + 소리 + 뒤 0.40, 장면 끝 0.6."""
    s = _two_sentence_script()
    tl = build(s, _voice_with_two_clips(tmp_path, pause=0.55))
    a, b = tl.scenes[0].beats
    assert a.end - a.start == pytest.approx(0.15 + 2.0 + 0.40) and b.end - b.start == pytest.approx(0.15 + 1.5 + 0.40)
    assert tl.scenes[0].end == pytest.approx(b.end + 0.6)


def test_make_voice_carries_pause(tmp_path):
    from tutorkit.video.voices import VoiceSettings

    assert make_voice("silent").pause is None
    assert make_voice("silent", voices=VoiceSettings()).pause == pytest.approx(0.25)
    assert make_voice("silent", voices=VoiceSettings(pause=0.1)).pause == pytest.approx(0.1)
    assert make_voice(f"recorded:{tmp_path}", voices=VoiceSettings(pause=0.4)).pause == pytest.approx(0.4)


def test_fade_edges_soft_but_same_length():
    from tutorkit.video import audio as A

    x = np.full(A.SR, 0.5, dtype=np.float32)
    y = A.fade_edges(x)
    assert len(y) == len(x) and y.dtype == np.float32
    assert y[0] == 0.0 and y[-1] == pytest.approx(0.0, abs=1e-6)             # 가장자리는 0에서 시작해 0으로 끝
    assert np.all(np.diff(y[: int(0.006 * A.SR)]) >= 0)                      # 앞은 서서히 커지고
    assert np.all(np.diff(y[-int(0.03 * A.SR):]) <= 0)                       # 뒤는 서서히 줄어든다
    mid = y[int(0.01 * A.SR): -int(0.04 * A.SR)]
    assert np.all(mid == 0.5)                                                # 말소리 안쪽은 그대로
    assert np.all(x == 0.5)                                                  # 원본은 건드리지 않는다
    tiny = A.fade_edges(np.ones(10, dtype=np.float32))                       # 아주 짧은 조각도 길이 그대로
    assert len(tiny) == 10 and tiny[0] == 0.0 and tiny[-1] == pytest.approx(0.0, abs=1e-6)
    assert len(A.fade_edges(np.zeros(0, dtype=np.float32))) == 0


def test_timeline_clips_have_soft_edges(tmp_path):
    """타임라인에 놓이는 목소리 조각은 앞뒤가 부드럽다 (녹음 파일이 갑자기 시작해도 '딱' 소리가 안 나게)."""
    tl = build(_two_sentence_script(), _voice_with_two_clips(tmp_path))
    for b in tl.scenes[0].beats:
        assert b.clip[0] == 0.0 and abs(b.clip[-1]) < 1e-3 and b.clip[len(b.clip) // 2] == pytest.approx(0.2, abs=1e-3)


def test_audio_tones_and_mix(tmp_path):
    from tutorkit.video import audio as A

    for k in ("pop", "ding", "tick", "swish"):
        t = A.tone(k)
        assert t.dtype == np.float32 and 0 < len(t) < A.SR * 3 and np.abs(t).max() <= 1
    loud = np.ones(A.SR, dtype=np.float32)
    mixed = A.mix(2.0, [(0.0, loud), (0.5, loud)])
    assert len(mixed) == 2 * A.SR + 1 and np.abs(mixed).max() <= 0.98 + 1e-6
    p = A.write_wav(tmp_path / "x.wav", mixed)
    if shutil.which("ffmpeg"):
        back = A.decode(p)
        assert abs(len(back) - len(mixed)) < 50


# ---------------------------------------------------------------------------
# 규칙 (M7xx)
# ---------------------------------------------------------------------------
def test_m701_dangling_actions():
    s = tiny_script()
    s.scenes[1].beats[1].do = ["mark:2", "bullet:0", "mascot:dance", "sfx:boom", "jump"]
    s.scenes[0].beats[0].do = ["show:quiz", "count"]
    vs = [v for v in run(Scope.VIDEO, VideoCheck(s), Context()) if v.rule == "M701"]
    assert len(vs) == 7


def test_m704_quiz():
    s = tiny_script()
    s.scenes.append(Scene(kind="quiz", quiz=Quiz(before="a", options=["is", "Is "], answer=3, after="b"),
                          beats=[Beat(say="퀴즈", do=["show:quiz", "count", "answer"])]))
    vs = [v.message for v in run(Scope.VIDEO, VideoCheck(s), Context()) if v.rule == "M704"]
    assert len(vs) == 2 and any("같은 선택지" in m for m in vs) and any("범위" in m for m in vs)


def test_m702_m703_limits():
    s = tiny_script()
    s.scenes[0].beats[0].say = "가" * 130
    s.scenes[1].en = " ".join(["word"] * 50)
    tl = build(s, Voice())
    tl.total = 13 * 60
    assert {"M702", "M703"} <= rules_of(s, tl)


def test_m705_probe():
    from tutorkit.video.render import Probe

    s = tiny_script()
    probe = Probe([{"scene": 1, "k": 0.58, "ok": False, "h": 900, "w": 1620}],
                  [{"sub": 0, "cls": "sm", "ok": False, "h": 230}])
    vs = run(Scope.VIDEO_RENDER, VideoCheck(s, None, probe), Context())
    assert [v.rule for v in vs] == ["M705", "M705"]
    assert run(Scope.VIDEO_RENDER, VideoCheck(s, None, Probe([], [])), Context()) == []


# ---------------------------------------------------------------------------
# 화면 HTML (브라우저 없이)
# ---------------------------------------------------------------------------
def test_sentence_and_form_html():
    from tutorkit.video.render import form_html, sentence_html

    html = str(sentence_html("Yet it [[1|plays]] a role.", 1.0, {1: 3.0}))
    assert html.count('class="w"') == 5
    assert 'class="mk" data-t="3.000" data-a="hl"' in html
    assert 'data-b="3.000"' in html                            # 형광펜 때 단어가 살짝 뜀
    f = str(form_html("one two three four [ {plays} / playing ] an active role in"))
    assert "<b class='ok'>plays</b>" in f and "<s>playing</s>" in f
    assert f.startswith("… two three four") and f.endswith("an active role …")


def test_build_html(original):
    from tutorkit.video.render import build_html, subtitle_html

    s = passage_script(original.passage)
    tl = build(s, Voice())
    html = build_html(s, tl)
    assert html.count('<section class="scene') == len(s.scenes)
    cues = json.loads(re.search(r"window\.CUES = (\{.*?\});</script>", html, re.S).group(1))
    assert len(cues["scenes"]) == len(s.scenes) and cues["mouth"] == ""
    sent = next(sc for sc in s.scenes if sc.kind == "sentence")
    assert subtitle_html(sent, sent.ko) is None                 # 화면에 있는 해석을 말풍선에 또 쓰지 않음
    assert subtitle_html(sent, "3번 문장.") == "3번 문장."
    summary = s.scenes[1]
    assert subtitle_html(summary, f"1~2번 문장, {summary.bullets[0].split(' | ')[1]}") is None


def test_cli_script_only(tmp_path):
    res = CliRunner().invoke(app, ["video", "passage", "examples/original/01_forgetting.json", "-o", str(tmp_path),
                                   "--script-only"])
    assert res.exit_code == 0, res.output
    script = Script.model_validate_json((tmp_path / "01_forgetting_script.json").read_text(encoding="utf-8"))
    assert script.mode == "passage"
    assert (tmp_path / "01_forgetting_녹음대본.txt").exists()
    assert not list(tmp_path.glob("*.mp4"))


# ---------------------------------------------------------------------------
# 실제 렌더링 (Chromium + ffmpeg)
# ---------------------------------------------------------------------------
def _chromium_ok() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            pw.chromium.launch().close()
        from tutorkit.video.audio import ffmpeg_exe

        ffmpeg_exe()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.slow
def test_render_stills_and_video(tmp_path):
    if not _chromium_ok():
        pytest.skip("Chromium 또는 ffmpeg 없음")
    import subprocess

    from tutorkit.video.audio import ffmpeg_exe
    from tutorkit.video.render import Renderer

    s = tiny_script()
    with Renderer(s, fps=12, preview=True) as r:
        probe = r.probe()
        assert probe.ok and len(probe.scenes) == 2
        stills = r.stills(tmp_path / "st")
        assert len(stills) == 3 + 1                             # 비트 3개 + 미리보기 시트
        res = r.video(tmp_path / "t.mp4")
    assert res.path.exists() and res.captured < res.frames      # 안 바뀐 프레임은 다시 찍지 않음
    info = subprocess.run([ffmpeg_exe(), "-i", str(res.path)], capture_output=True, text=True).stderr
    h, m, sec = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info).groups()
    assert abs(int(h) * 3600 + int(m) * 60 + float(sec) - res.seconds) < 0.3
    assert "Video: h264" in info and "Audio: aac" in info


# ---------------------------------------------------------------------------
# 2.0.0.dev20 — 목소리 있는 수업이 문장마다 끊기지 않게 (장면 들어올 때 · "N번 문장." 뒤 · 자막만 줄)
# ---------------------------------------------------------------------------
def _one_sec(tmp_path, stems):
    from tutorkit.video import audio as A

    for stem in stems:
        A.write_wav(tmp_path / f"{stem}.wav", np.full(A.SR, 0.2, dtype=np.float32))
    return make_voice(f"recorded:{tmp_path}")


def test_voiced_scene_starts_without_waiting_for_entrance(tmp_path):
    from tutorkit.video.timeline import INTRO_VOICED, intro

    assert intro(None) == pytest.approx(INTRO_VOICED) == intro(0.10)
    assert intro(0.55) == pytest.approx(INTRO) == intro(1.0)                  # 길게 = 예전(dev17) 그대로
    assert INTRO_VOICED < intro(0.40) < INTRO
    s = Script(title="t", mode="passage", scenes=[
        Scene(kind="title", title="가", beats=[Beat(say="첫째.", do=["show:title"], min_seconds=0.5)]),
        Scene(kind="title", title="나", beats=[Beat(say="", do=["show:title"], min_seconds=0.5)])])
    tl = build(s, _one_sec(tmp_path, ["01-01"]))
    assert tl.scenes[0].beats[0].start - tl.scenes[0].start == pytest.approx(INTRO_VOICED)
    assert tl.scenes[1].beats[0].start - tl.scenes[1].start == pytest.approx(INTRO)   # 목소리 없는 장면은 그대로


def test_hold_replaces_reading_time_only_when_voiced(tmp_path):
    """"N번 문장."처럼 hold가 있는 비트: 목소리가 있으면 영어 읽는 시간(min_seconds)을 소리 없이 기다리지 않는다.
    자막만 수업은 예전처럼 min_seconds."""
    s = Script(title="t", mode="passage", scenes=[
        Scene(kind="sentence", title="1번 문장",
              beats=[Beat(say="1번 문장.", do=["type:en"], min_seconds=3.5, hold=0.9),
                     Beat(say="해석이에요.", do=["ko"])])])
    tl = build(s, _one_sec(tmp_path, ["01-01", "01-02"]), pause=0.25)
    b = tl.scenes[0].beats[0]
    assert b.end - b.start == pytest.approx(LEAD + 1.0 + VPAD)                 # 목소리 + 쉬는 시간뿐
    silent = build(s, Voice()).scenes[0].beats[0]
    assert silent.end - silent.start == pytest.approx(3.5)


def test_passage_openers_have_short_hold():
    from tutorkit.io import load_passage
    from tutorkit.video.script import OPEN_HOLD

    p = load_passage("examples/naesin/01_2211_21.json").passage
    opens = [sc.beats[0] for sc in passage_script(p).scenes if sc.kind == "sentence"]
    assert opens and all(b.hold == OPEN_HOLD and "type:en" in b.do for b in opens)
    assert all(b.min_seconds >= 2.0 for b in opens)                           # 자막만 수업의 읽는 시간은 그대로


def test_muted_run_is_capped_in_voiced_scene(tmp_path):
    from tutorkit.video.timeline import MUTE_FLOOR, MUTE_RUN

    beats = [Beat(say="정답은 1번!", do=["answer"], min_seconds=0.5),
             Beat(say="이미 들은 근거 하나.", mute=True, min_seconds=3.2),
             Beat(say="이미 들은 근거 둘.", mute=True, min_seconds=1.6)]
    s = Script(title="t", mode="passage", scenes=[Scene(kind="quiz", title="q", beats=beats)])
    tl = build(s, _one_sec(tmp_path, ["01-01"]))
    m1, m2 = tl.scenes[0].beats[1:]
    assert (m1.end - m1.start) + (m2.end - m2.start) == pytest.approx(MUTE_RUN, abs=0.01)
    assert (m1.end - m1.start) > (m2.end - m2.start) >= MUTE_FLOOR
    silent = build(s, Voice()).scenes[0].beats                                # 자막만 수업은 대본 그대로
    assert silent[1].end - silent[1].start == pytest.approx(3.2)
