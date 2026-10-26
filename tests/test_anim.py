"""지문 내용 애니메이션 · 누르는 수업 페이지 · 합성 목소리(가짜 엔진) — 브라우저 없이. 실제 페이지 조작은 slow."""

from __future__ import annotations

import json
import re
import sys
import types

import pytest
from typer.testing import CliRunner

from tutorkit.cli import app
from tutorkit.io import load_passage
from tutorkit.rules import Context, Scope, run
from tutorkit.rules.video import VideoCheck
from tutorkit.video.anim import anim_script, distribute, panel_steps, say_in
from tutorkit.video.lesson import script_questions
from tutorkit.video.speech import native, normalize_ko, segments, sino, syllables
from tutorkit.video.timeline import LEAD, VPAD, build, plain
from tutorkit.video.voice import Voice

from .conftest import EXAMPLES

np = pytest.importorskip("numpy")
STORY = EXAMPLES / "original" / "02_first_speech.json"


@pytest.fixture(scope="module")
def story():
    return load_passage(STORY)


def data_rules(loaded) -> list:
    return run(Scope.PASSAGE, loaded, Context())


# ---------------------------------------------------------------------------
# 대본
# ---------------------------------------------------------------------------
def test_concept_script(original):
    p = original.passage
    s = anim_script(p)
    kinds = [sc.kind for sc in s.scenes]
    assert s.mode == "anim" and kinds[0] == "title" and kinds[-1] == "end"
    assert kinds.count("concept") == len(p.anim.panels)
    assert kinds[-3:] == ["summary", "ask", "end"]
    # 문장마다 해석 내레이션 + 영어 띠, 모든 문장을 한 번씩
    covered = [i for sc in s.scenes for i, _ in enumerate(sc.sents)]
    assert len(covered) == len(p.sents)
    said = " ".join(plain(b.say) for sc in s.scenes for b in sc.beats)
    for _, ko in p.sents:
        assert ko in said
    for _, desc in p.summary.flow:
        assert plain(desc) in said
    # 그림 단계는 장면마다 0..n-1 한 번씩
    for sc in (x for x in s.scenes if x.kind == "concept"):
        steps = sorted(int(d[5:]) for b in sc.beats for d in b.do if d.startswith("step:"))
        assert steps == list(range(panel_steps(sc.panel)))
    assert {v.rule for v in run(Scope.VIDEO, VideoCheck(s, build(s, Voice())), Context())} == set()


def test_story_script(story):
    p = story.passage
    s = anim_script(p)
    shots = [sc for sc in s.scenes if sc.kind == "shot"]
    assert len(shots) == len(p.anim.shots)
    teacher = shots[1]
    beat = next(b for b in teacher.beats if "say:kim" in b.do)
    assert "en:2" in beat.do                       # 대사가 있는 6번 문장에서 말풍선
    mina = shots[2].beats
    assert any("face:mina" in b.do for b in mina)  # 심경 변화
    assert {v.rule for v in run(Scope.VIDEO, VideoCheck(s, build(s, Voice())), Context())} == set()


def test_distribute_and_say_in():
    assert distribute(3, 2) == [1, 2] and distribute(3, 3) == [1, 1, 1] and distribute(3, 2, [2, 1]) == [2, 1]
    assert distribute(3, 2, [3, 1]) == [1, 2]       # 맞지 않으면 고르게
    assert say_in("You don't have to be perfect.", '"You don\'t have to be perfect," he said.')
    assert not say_in("You are perfect.", '"You don\'t have to be perfect," he said.')


def test_anim_script_requires_storyboard(examples):
    with pytest.raises(ValueError, match="스토리보드"):
        anim_script(examples[0].passage)


# ---------------------------------------------------------------------------
# 스토리보드 규칙 (M711~M715)
# ---------------------------------------------------------------------------
def test_storyboard_rules_pass(original, story):
    assert [v for v in data_rules(original) if v.rule.startswith("M71")] == []
    assert [v for v in data_rules(story) if v.rule.startswith("M71")] == []


def test_storyboard_rules_catch_mistakes(raw_original, make):
    a = raw_original["anim"]["panels"]
    a[1]["s"] = "1~2"                                # 앞 장면과 겹침
    a[0]["steps"] = [3, 1]                           # 단계 합이 안 맞음
    a[0]["ask"]["answer"] = 4                        # 선택지 2개인데 정답 4
    a[0]["ask"]["why"] = "통념 다음에는 반박이 와요."  # 문장 번호 없음
    a[0]["title"] = "아주 아주 긴 제목이 들어간 장면입니다"
    got = {v.rule for v in data_rules(make(raw_original))}
    assert {"M711", "M712", "M713", "M715"} <= got


def test_story_rules(make):
    raw = json.loads(STORY.read_text(encoding="utf-8"))
    shot = raw["anim"]["shots"][1]
    shot["actors"][0]["say"] = "You are the best speaker."      # 지문에 없는 대사
    shot["actors"].append({"id": "ghost"})                      # cast에 없는 인물
    raw["anim"]["shots"][2]["actors"][0]["change"] = 3          # 장면(7~9) 밖
    msgs = [v.message for v in data_rules(make(raw)) if v.rule == "M714"]
    assert len(msgs) == 3


# ---------------------------------------------------------------------------
# 수업 페이지 · 문항 은행
# ---------------------------------------------------------------------------
def test_script_questions_and_bank(original, tmp_path):
    from tutorkit import bank as B

    s = anim_script(original.passage)
    qs = script_questions(s, "망각", seed=1)
    asks = [sc.ask for sc in s.scenes if sc.ask is not None]
    assert len(qs.questions) == len(asks) and all(q.vtype == "anim" for q in qs.questions)
    assert [q.answer for q in qs.questions] == [a.answer for a in asks]
    set_id, _, created = B.save_set(qs, tmp_path, "2026-10-06")
    assert created and set_id == "2026-10-06_망각_s1"
    qset = B.load_set(tmp_path, set_id)
    line = "".join("①②③④⑤"[q.answer] for q in qset.questions)
    graded = B.grade(qset, B.parse_responses(line, qset))
    assert all(g.correct == 1 for g in graded)


def test_quiz_questions_carry_points(original):
    from tutorkit.video.script import passage_script

    qs = script_questions(passage_script(original.passage), "해설")
    assert qs.questions and all(q.vtype == "quiz" and q.meta["points"] for q in qs.questions)
    assert all(q.body[0].runs[1].kind == "box" for q in qs.questions)


def test_record_accepts_result_line(original, tmp_path):
    from tutorkit import bank as B

    qs = script_questions(anim_script(original.passage), "망각")
    set_id, _, _ = B.save_set(qs, tmp_path, "2026-10-06")
    wrong = "".join("②" if q.answer == 0 else "①" for q in qs.questions)
    res = CliRunner().invoke(app, ["record", "학생A", f"{set_id} {wrong}", "--data", str(tmp_path)])
    assert res.exit_code == 0, res.output
    assert f"0/{len(qs.questions)}" in res.output
    res = CliRunner().invoke(app, ["record", "학생A", set_id, "--data", str(tmp_path)])
    assert res.exit_code == 1 and "학생 답이 없음" in res.output


def test_interactive_html(original):
    from tutorkit.video.render import answer_key, build_html, encode_keys

    s = anim_script(original.passage)
    tl = build(s, Voice())
    html = build_html(s, tl, interactive=True, meta={"set_id": "2026-10-06_망각_s1", "lesson": "망각"})
    cues = json.loads(re.search(r"window\.CUES = (\{.*?\});</script>", html, re.S).group(1))
    keys = answer_key(s)
    assert cues["set_id"] == "2026-10-06_망각_s1" and cues["interactive"] is True
    assert len(cues["holds"]) == len(keys) and cues["keys"] == encode_keys(keys)
    assert all(h["t"] < h["resume"] for h in cues["holds"])
    assert 'class="pm"' in html and "tkPlayer" in html and "result-code" in html
    assert "data-answer" not in html                 # 정답 번호를 HTML 속성으로 쓰지 않는다
    video = build_html(s, tl)
    assert "tkPlayer" not in video and 'class="pm"' not in video


# ---------------------------------------------------------------------------
# 말할 글 · 합성 목소리 (가짜 엔진)
# ---------------------------------------------------------------------------
def test_korean_numbers():
    assert [sino(n) for n in (0, 1, 10, 11, 20, 105, 2022, 10000, 12345)] == \
        ["영", "일", "십", "십일", "이십", "백오", "이천이십이", "만", "만이천삼백사십오"]
    assert [native(n) for n in (1, 2, 3, 4, 20, 21, 45)] == ["한", "두", "세", "네", "스무", "스물한", "마흔다섯"]
    assert native(1, "번째") == "첫"
    assert normalize_ko("정답은 ③, 2번 문장") == "정답은 삼 번, 이 번 문장"
    assert normalize_ko("1~4번 문장") == "일 번부터 사 번 문장"
    assert normalize_ko("4문제 중 3문제, 30%") == "네 문제 중 세 문제, 삼십 퍼센트"


def test_segments_split_languages():
    segs = segments("정답은 ① `less`! 5번 문장에서 `Yet`으로 반박해요.")
    assert segs == [("ko", "정답은 일 번"), ("en", "less!"), ("ko", "오 번 문장에서"), ("en", "Yet"),
                    ("ko", "으로 반박해요.")]
    segs = segments("걱정은 nervous, 9번 문장의 안도감(relief)은 relieved.")
    assert ("en", "nervous,") in segs and segs[-1] == ("en", "relief, relieved.")
    assert ("ko", "구 번 문장의 안도감은,") in segs  # 괄호 속 말은 조사 뒤로
    assert syllables([("ko", "가나다"), ("en", "remember")]) == 3 + 3


class FakeEngine:
    sample_rate = 24000

    def __init__(self):
        self.calls = []

    def unsupported(self, text):
        return [c for c in text if c == "♪"]

    def synth(self, text, lang, seed, style="M4", speed=1.0):
        self.calls.append((text, lang, seed, style, speed))
        sr = self.sample_rate
        n = max(1, syllables([(lang, text)]))
        t = np.arange(int(sr * n / 6)) / sr
        tone = (0.3 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
        sil = np.zeros(int(sr * 0.3), dtype=np.float32)
        return np.concatenate([sil, tone, sil])


def test_supertonic_voice_with_fake_engine(original, tmp_path):
    from tutorkit.video.audio import dbfs, decode
    from tutorkit.video.supertonic import SupertonicVoice

    s = anim_script(original.passage)
    s.scenes[0].beats[0].spoken = "오늘은 그림으로 볼게요 ♪"
    eng = FakeEngine()
    v = SupertonicVoice(tmp_path / "v", engine=eng)
    tl = build(s, v)
    voiced = [b for sc in s.scenes for b in sc.beats if b.say and not b.mute]
    assert tl.voiced == len(voiced) == v.made
    assert eng.calls[0] == ("오늘은 그림으로 볼게요", "ko", 1000, "M4", 1.0)   # spoken · 모르는 글자 뺌 · 시드 1000부터
    assert {c[2] for c in eng.calls} == set(range(1000, 1000 + len(voiced)))
    b0 = tl.scenes[0].beats[0]
    assert b0.lead == pytest.approx(LEAD)
    want = max(s.scenes[0].beats[0].min_seconds, LEAD + len(b0.clip) / 44100 + VPAD)
    assert b0.end - b0.start == pytest.approx(want, abs=1e-6)
    man = json.loads((tmp_path / "v" / "manifest.json").read_text(encoding="utf-8"))
    assert man["settings"]["style"] == "M4" and man["settings"]["steps"] == 16 and man["settings"]["speed"] == 1.0
    first = man["clips"]["01-01"]
    assert first["dropped"] == ["♪"] and first["seed"] == 1000
    assert dbfs(decode(tmp_path / "v" / "01-01.wav")) == pytest.approx(-20.0, abs=0.3)
    # 다시 만들면 같은 글 · 같은 설정은 그대로 쓴다
    eng2 = FakeEngine()
    v2 = SupertonicVoice(tmp_path / "v", engine=eng2)
    build(s, v2)
    assert v2.made == 0 and eng2.calls == []
    s.scenes[1].beats[0].spoken = "바뀐 글"
    v3 = SupertonicVoice(tmp_path / "v", engine=FakeEngine())
    build(s, v3)
    assert v3.made == 1


def test_trim_and_normalize():
    from tutorkit.video.audio import normalize_rms, trim_silence

    sr = 1000
    x = np.concatenate([np.zeros(500), 0.5 * np.ones(1000), np.zeros(500)]).astype(np.float32)
    y = trim_silence(x, sr, head=0.03, tail=0.08)
    assert len(y) == 30 + 1000 + 80
    z = normalize_rms(np.full(100, 0.5, dtype=np.float32), db=-20)
    assert float(np.sqrt(np.mean(z ** 2))) == pytest.approx(0.1, rel=1e-3)
    assert len(trim_silence(np.zeros(100, dtype=np.float32), sr)) == 0


def test_guard_brotli(monkeypatch):
    from tutorkit.video.supertonic import guard_brotli

    monkeypatch.setitem(sys.modules, "brotli", types.SimpleNamespace(__version__="1.0.9"))
    assert guard_brotli() is True and sys.modules["brotli"] is None
    monkeypatch.setitem(sys.modules, "brotli", types.SimpleNamespace(__version__="1.2.0"))
    assert guard_brotli() is False


def test_make_voice_supertonic(tmp_path):
    from tutorkit.video.supertonic import SupertonicVoice
    from tutorkit.video.voice import make_voice

    v = make_voice("supertonic:F2", folder=tmp_path)
    assert isinstance(v, SupertonicVoice) and v.settings["style"] == "F2"
    with pytest.raises(ValueError):
        make_voice("supertonic:M4")                  # 폴더가 필요


# ---------------------------------------------------------------------------
# 명령 · 실제 페이지 (Chromium)
# ---------------------------------------------------------------------------
def test_cli_anim_script_only(tmp_path):
    res = CliRunner().invoke(app, ["video", "anim", str(STORY), "-o", str(tmp_path), "--script-only"])
    assert res.exit_code == 0, res.output
    assert (tmp_path / "02_first_speech_script.json").exists()
    qs = json.loads((tmp_path / "02_first_speech_questions.json").read_text(encoding="utf-8"))
    assert len(qs["questions"]) == 3
    res = CliRunner().invoke(app, ["video", "anim", str(EXAMPLES / "naesin" / "01_2211_21.json"), "-o",
                                   str(tmp_path), "--script-only"])
    assert res.exit_code == 1 and "스토리보드" in res.output
    res = CliRunner().invoke(app, ["video", "passage", str(STORY), "-o", str(tmp_path), "--bank", "--script-only"])
    assert res.exit_code != 0                         # --bank는 수업 페이지에서만


@pytest.mark.slow
def test_play_page_in_browser(tmp_path):
    from .test_video import _chromium_ok

    if not _chromium_ok():
        pytest.skip("Chromium 없음")
    from playwright.sync_api import sync_playwright

    res = CliRunner().invoke(app, ["video", "anim", str(STORY), "-o", str(tmp_path), "--bank", "--data",
                                   str(tmp_path / "data"), "--date", "2026-10-06"])
    assert res.exit_code == 0, res.output
    page_path = tmp_path / "02_first_speech_수업.html"
    for viewport in ({"width": 1280, "height": 720}, {"width": 390, "height": 844}):
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_page(viewport=viewport)
            errors: list[str] = []
            page.on("pageerror", lambda e, errs=errors: errs.append(str(e)))
            page.goto(page_path.as_uri())
            page.wait_for_function("window.tkPlayer !== undefined")
            page.click(".start-btn")
            picks = []
            while True:
                page.evaluate("window.tkPlayer.advance(900)")
                st = page.evaluate("window.tkPlayer.state()")
                if st["finished"]:
                    break
                q = st["hold"]
                assert q is not None
                portrait = viewport["width"] < viewport["height"]
                sel = ".panel-ask button" if portrait else f'.ask-opt[data-q="{q}"], .opt[data-q="{q}"]'
                page.locator(sel).first.click()
                picks.append("①")
                assert page.evaluate("window.tkPlayer.state()")["hold"] is None
            code = page.text_content(".result-code")
            assert code == "2026-10-06_02_first_speech_s1 " + "".join(picks)
            assert errors == []
            b.close()


@pytest.mark.slow
def test_play_page_phone_layouts(tmp_path):
    """휴대폰 — 세로: 아래 칸에 지금 읽는 영어 문장 / 가로: 오른쪽 칸에 같은 설명과 큰 선택지 (영상을 가리지 않는다)."""
    from .test_video import _chromium_ok

    if not _chromium_ok():
        pytest.skip("Chromium 없음")
    from playwright.sync_api import sync_playwright

    res = CliRunner().invoke(app, ["video", "anim", str(STORY), "-o", str(tmp_path)])
    assert res.exit_code == 0, res.output
    url = (tmp_path / "02_first_speech_수업.html").as_uri()
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        # 세로
        p = b.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        p.goto(url)
        p.wait_for_function("window.tkPlayer !== undefined")
        p.tap(".start-btn")
        seen = ""
        for _ in range(300):
            p.evaluate("window.tkPlayer.advance(0.5)")
            st = p.evaluate("window.tkPlayer.state()")
            if st["hold"] is not None:
                assert not p.is_visible(".panel-en")                    # 질문 중에는 선택지만
                p.evaluate(f"window.tkPlayer.answer({st['hold']}, 0)")
                continue
            en = p.evaluate("TK.en")
            if en:
                assert p.text_content(".panel-en") == en and p.is_visible(".panel-en")
                seen = en
                break
        assert seen.startswith("Mina stood backstage")
        # 가로 — 영상은 왼쪽, 설명 칸은 오른쪽(영상을 가리지 않는다). 질문은 그 칸의 큰 선택지로 답한다
        p = b.new_page(viewport={"width": 852, "height": 393}, is_mobile=True, has_touch=True)
        p.goto(url)
        p.wait_for_function("window.tkPlayer !== undefined")
        p.tap(".start-btn")
        answered, explained = 0, False
        for _ in range(900):
            p.evaluate("window.tkPlayer.advance(0.9)")
            st = p.evaluate("window.tkPlayer.state()")
            if st["finished"]:
                break
            if st["hold"] is None:
                if p.evaluate("TK.en") and p.is_visible(".panel-en"):
                    if not explained:                                   # 설명 칸은 영상 오른쪽, 조작 막대 위
                        side = p.evaluate("""() => {
                            const v = document.querySelector('.viewport').getBoundingClientRect();
                            const pn = document.querySelector('.panel').getBoundingClientRect();
                            const c = document.querySelector('.controls').getBoundingClientRect();
                            return [pn.left >= v.right - 1, pn.bottom <= c.top + 1, pn.width > 200];
                        }""")
                        assert side == [True, True, True]
                    explained = True
                continue
            hs = p.evaluate("[...document.querySelectorAll('.panel-ask button')]"
                            ".map(e => e.getBoundingClientRect().height)")
            assert len(hs) >= 2 and min(hs) >= 44
            p.locator(".panel-ask button").nth(1).tap()
            answered += 1
            assert p.evaluate("window.tkPlayer.state()")["hold"] is None
        assert st["finished"] and answered == 3 and explained
        b.close()


@pytest.mark.slow
def test_play_page_long_sentence_stays_in_box(tmp_path):
    """가로 휴대폰 — 긴 영어 문장 + 긴 해석이어도 설명이 상자 밖으로 삐져나오지 않고(상자가 줄어들지 않음),
    지금 읽는 설명이 칸 안에 보인다. 글씨는 최소 88%까지만 줄인다 (2.0.0.dev20)."""
    from .test_video import _chromium_ok

    if not _chromium_ok():
        pytest.skip("Chromium 없음")
    from playwright.sync_api import sync_playwright

    res = CliRunner().invoke(app, ["video", "anim", str(STORY), "-o", str(tmp_path)])
    assert res.exit_code == 0, res.output
    url = (tmp_path / "02_first_speech_수업.html").as_uri()
    en = ("Researchers who study daily habits suggest that the way we plan our mornings is not simply a matter of "
          "personal taste, like choosing a favorite color, nor is it only a reflection of how much sleep we got.")
    ko = ("일상 습관을 연구하는 연구자들은 우리가 아침을 계획하는 방식이 좋아하는 색을 고르는 것처럼 "
          "단순히 개인 취향의 "
          "문제도 아니고, 전날 밤 잠을 얼마나 잤는지를 반영할 뿐인 것도 아니라고 말한다.")
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for w, h in [(932, 430), (667, 375)]:
            p = b.new_page(viewport={"width": w, "height": h}, is_mobile=True, has_touch=True)
            p.goto(url)
            p.wait_for_function("window.tkPlayer !== undefined")
            p.tap(".start-btn")
            p.evaluate("""([en, ko]) => { document.querySelector('.panel-en').textContent = en;
                document.querySelector('.panel-sub').textContent = ko;
                dispatchEvent(new Event('resize')); }""", [en, ko])
            got = p.evaluate("""() => {
                const sub = document.querySelector('.panel-sub'), pn = document.querySelector('.panel');
                const s = sub.getBoundingClientRect(), r = pn.getBoundingClientRect();
                return [sub.textContent.length, sub.scrollHeight - sub.clientHeight, s.top >= r.top - 1,
                        s.bottom <= r.bottom + 1, parseFloat(getComputedStyle(sub).fontSize)];
            }""")
            assert got[0] > 0, (w, got)
            assert got[1] <= 1 and got[2] and got[3], (w, got)       # 상자 안 · 칸 안에 보인다
            assert got[4] >= 16 * 0.88 - 0.01, (w, got)              # 너무 작게 줄이지 않는다
        b.close()
