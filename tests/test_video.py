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
from tutorkit.video.timeline import CPS, INTRO, OUTRO, build, plain, srt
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
    q1 = s.scenes[1]
    assert q1.quiz.options[q1.quiz.answer] == "strengthens"
    assert "다시 풀어" in q1.beats[0].say
    assert "맞는 표현인데" in s.scenes[3].beats[0].say            # misjudged 안내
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
    assert tl.voiced == 1 and b0.end - b0.start == pytest.approx(0.15 + 2.5 + 0.40, abs=0.01)   # 앞 0.15 · 뒤 0.40
    assert b0.lead == pytest.approx(0.15)
    assert "M706" in rules_of(s, tl, voice="recorded")          # 02-01 녹음이 없음
    guide = recording_guide(s)
    assert "01-01" in guide and "02-01" in guide and "`" not in guide
    with pytest.raises(ValueError):
        make_voice("tts:없음")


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
