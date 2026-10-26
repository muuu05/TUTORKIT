"""같은 말 줄이기 (2.0.0.dev19) — 말머리 돌려 쓰기 · 이미 읽은 설명은 자막으로만 · 반복 검사(M716) · 만든 설정 기록."""

from __future__ import annotations

import json
import re

import pytest

from tutorkit.io import load_passage
from tutorkit.rules import Context, Scope, run
from tutorkit.rules.video import VideoCheck
from tutorkit.video import variety as V
from tutorkit.video.anim import anim_script
from tutorkit.video.buildinfo import KEYS, build_params, clean, from_page
from tutorkit.video.model import Beat, Scene, Script
from tutorkit.video.render import build_html
from tutorkit.video.script import _said, chunks, passage_script, review_script
from tutorkit.video.timeline import build
from tutorkit.video.voice import Voice, recording_guide
from tutorkit.video.voices import VoiceSettings

from .conftest import EXAMPLES
from .test_video import misses_for

np = pytest.importorskip("numpy")

STORY = EXAMPLES / "original" / "02_first_speech.json"


def rules_of(script, tl=None, voice="silent") -> dict[str, list]:
    out: dict[str, list] = {}
    for v in run(Scope.VIDEO, VideoCheck(script, tl, None, voice), Context()):
        out.setdefault(v.rule, []).append(v)
    return out


def all_scripts(original, examples):
    """예시 지문 전부의 지문 해설 + 스토리보드가 있으면 내용 애니메이션 (이름, 대본)."""
    for L in [original, *examples, load_passage(STORY)]:
        p = L.passage
        yield f"{p.ref} 해설", passage_script(p)
        if p.anim is not None and (p.anim.panels or p.anim.shots):
            yield f"{p.ref} 애니메이션", anim_script(p)


def beats(script):
    return [(si, bi, b) for si, sc in enumerate(script.scenes) for bi, b in enumerate(sc.beats)]


# ---------------------------------------------------------------------------
# 말머리 표
# ---------------------------------------------------------------------------
def test_first_head_is_the_old_wording():
    """표의 첫 말은 2.0.0.dev18의 말 그대로 — 첫 등장은 바뀌지 않고, 받아 둔 목소리도 그대로 쓴다."""
    assert V.pick(V.SENTENCE_OPEN, 1, n="3") == "3번 문장."
    assert V.pick(V.POINT_HEAD, 1, t="which") == "여기, `which`!"
    assert V.pick(V.QUIZ_LEAD, 1) == "퀴즈!"
    assert V.pick(V.QUIZ_REDO, 1) == "다시 풀어 볼까요?"
    assert V.pick(V.ANSWER_HEAD, 1, a="`was`") == "정답은 `was`!"
    assert V.pick(V.FLOW_LEAD, 1) == "정리하면,"
    assert V.pick(V.FLOW_HEAD, 1, r="3~4") == "3~4번 문장,"
    assert V.pick(V.WHOLE_SENTENCE, 1) == "문장 전체로 다시 볼게요."


@pytest.mark.parametrize("table", [V.SENTENCE_OPEN, V.POINT_HEAD, V.QUIZ_LEAD, V.QUIZ_REDO, V.ANSWER_HEAD,
                                   V.FLOW_LEAD, V.FLOW_HEAD, V.WHOLE_SENTENCE])
def test_head_tables_rotate_without_neighbours_repeating(table):
    fill = dict(n="7", t="x", a="y", r="1")
    seq = [V.pick(table, no, **fill) for no in range(1, 2 * len(table) + 1)]
    assert len(set(seq[: len(table)])) == len(table)                    # 한 바퀴 안에서는 모두 다른 말
    assert seq[: len(table)] == seq[len(table):]                        # 번호가 같으면 늘 같은 말
    assert all(a != b for a, b in zip(seq, seq[1:], strict=False))      # 이웃한 번호는 다른 말


def test_heads_do_not_put_a_josa_after_english():
    """`영어` 낱말 뒤에 받침에 따라 달라지는 조사(은/는 · 이/가 · 을/를 · 과/와 · 이에요/예요)를 붙이지 않는다."""
    for table in (V.SENTENCE_OPEN, V.POINT_HEAD, V.QUIZ_LEAD, V.QUIZ_REDO, V.ANSWER_HEAD, V.FLOW_LEAD, V.FLOW_HEAD,
                  V.WHOLE_SENTENCE):
        for head in table:
            for m in re.finditer(r"\{[a-z]\}`?", head):
                nxt = head[m.end(): m.end() + 1]
                assert nxt not in "은는이가을를과와", head


def test_pick_skips_a_head_already_said():
    heard: set[str] = set()
    first = V.pick(V.POINT_HEAD, 2, heard, t="that")
    heard.add(V.key(first))
    again = V.pick(V.POINT_HEAD, 6, heard, t="that")                    # 번호 6 = 번호 2와 같은 차례, 낱말도 같음
    assert again != first and "that" in again
    assert V.pick(V.POINT_HEAD, 6, None, t="that") == first            # heard를 안 주면 그대로


# ---------------------------------------------------------------------------
# 문장 나누기 · 같은 말 찾기
# ---------------------------------------------------------------------------
def old_chunks(text: str, limit: int = 95) -> list[str]:
    """2.0.0.dev18의 chunks — sentences()로 바꿔도 같은 결과여야 한다."""
    from tutorkit import markup

    def plen(s):
        try:
            return len(markup.plain(s))
        except markup.MarkupError:
            return len(s)

    if plen(text) <= limit:
        return [text]
    parts, last = [], 0
    for m in re.finditer(r"(?<=[.!?])\s+", text):
        if text[: m.start()].count("`") % 2 == 0:
            parts.append(text[last: m.start()])
            last = m.end()
    parts.append(text[last:])
    out, cur = [], ""
    for part in (x for x in parts if x):
        if cur and plen(f"{cur} {part}") > limit:
            out.append(cur)
            cur = part
        else:
            cur = f"{cur} {part}".strip()
    if cur:
        out.append(cur)
    return out


def test_chunks_unchanged_by_refactor(original, examples):
    texts = []
    for L in [original, *examples]:
        p = L.passage
        texts += [pt.why for pt in p.points] + [ko for _, ko in p.sents]
        if p.summary:
            texts += [p.summary.gist] + [d for _, d in p.summary.flow]
    texts += ["첫 문장은 꽤 길게 써서 기준을 넘기도록 만든다. " * 3 + "`Mr. Kim. said` 안에서는 나누지 않는다.",
              "짧은 말."]
    assert len(texts) > 100
    for t in texts:
        for limit in (40, 95):
            assert chunks(t, limit) == old_chunks(t, limit), t


def test_sentences_and_key():
    assert V.sentences("가나다. 라마바! `Mr. Kim. said` 사아자?") == ["가나다.", "라마바!", "`Mr. Kim. said` 사아자?"]
    assert V.sentences("") == []
    assert V.key("정답은 `Was`!") == V.key("정답은  was ?") == "정답은was"
    assert V.key("① 이 생각") == "①이생각"
    assert V.is_long("열두 글자가 넘는 짧은 말이에요.") and not V.is_long("정답은 ②!")


def test_runs_marks_only_long_repeats():
    heard: set[str] = set()
    why = "동사 can be의 주어 자리이므로 동명사 forming. 동사원형은 주어가 될 수 없다."
    assert V.runs(why, heard) == [(False, why)]                         # 처음은 모두 새 말
    assert V.runs(f"새로운 설명이에요, 처음 나오는 말. {why}", heard) == [
        (False, "새로운 설명이에요, 처음 나오는 말."), (True, why)]       # 섞이면 새 말 · 읽은 말로 나뉜다
    short = "정답이에요."                                                 # 12자 미만은 우연히 같을 수 있어 세지 않는다
    assert V.runs(short, heard) == [(False, short)] and V.runs(short, heard) == [(False, short)]


def test_glance_is_short_but_readable():
    assert V.glance("짧아요") == V.MUTE_MIN
    assert V.glance("가" * 200) == V.MUTE_MAX
    assert V.MUTE_MIN < V.glance("가" * 28) < V.MUTE_MAX


# ---------------------------------------------------------------------------
# _said — 말머리는 늘 소리, 읽은 설명은 자막으로만
# ---------------------------------------------------------------------------
WHY = "동사 can be의 주어 자리이므로 동명사 forming. 동사원형은 주어가 될 수 없다."


def test_said_without_heard_is_as_before():
    bs = _said("여기, `x`!", WHY, ["mark:1"])
    assert len(bs) == 1 and bs[0].say == f"여기, `x`! {WHY}" and bs[0].do == ["mark:1"] and not bs[0].mute


def test_said_second_time_voices_head_and_mutes_the_explanation():
    heard: set[str] = set()
    first = _said("여기, `x`!", WHY, ["mark:1"], heard)
    assert [b.mute for b in first] == [False]
    again = _said("정답은 `x`!", WHY, ["answer", "sfx:ding"], heard)
    assert [(b.say, b.mute, b.do) for b in again] == [("정답은 `x`!", False, ["answer", "sfx:ding"]),
                                                      (WHY, True, [])]
    assert V.MUTE_MIN <= again[1].min_seconds <= V.MUTE_MAX


def test_said_silent_head_mutes_the_whole_line_with_a_pop():
    heard: set[str] = set()
    _said("정리하면,", WHY, ["mascot:point"], heard)
    bs = _said("3번 문장,", WHY, ["bullet:2"], heard, silent_head=True)
    assert len(bs) == 1 and bs[0].mute and bs[0].do == ["bullet:2", "sfx:pop"] and bs[0].min_seconds == 0.9
    assert bs[0].say == f"3번 문장, {WHY}"
    fresh = _said("4번 문장,", "처음 읽는 요약이에요, 아직 안 나온 말.", ["bullet:3"], heard, silent_head=True)
    assert len(fresh) == 1 and not fresh[0].mute                        # 처음 읽는 줄은 소리 그대로


def test_said_splits_a_long_muted_explanation_like_a_voiced_one():
    long_why = " ".join(f"{i}번째로 확인할 내용은 여기에 이렇게 길게 적혀 있어요." for i in range(1, 7))
    heard: set[str] = set()
    _said("먼저,", long_why, ["bullet:0"], heard)
    bs = _said("다시,", long_why, ["answer"], heard)
    assert bs[0].say == "다시," and not bs[0].mute
    assert len(bs) > 2 and all(b.mute and not b.do for b in bs[1:])
    assert all(V.sentences(b.say) and len(b.say) <= 130 for b in bs[1:])


# ---------------------------------------------------------------------------
# 대본 — 지문 해설 · 보충 · 내용 애니메이션
# ---------------------------------------------------------------------------
def test_no_script_reads_the_same_explanation_twice(original, examples):
    n = 0
    for name, s in all_scripts(original, examples):
        assert V.repeated(s) == [], name
        n += 1
    assert n >= 15


def test_every_script_still_passes_the_rules(original, examples):
    """새로 생기는 경고가 없다 — 번역문이 120자를 넘는 M702(예전부터 있던 경고)만 남을 수 있다."""
    for name, s in all_scripts(original, examples):
        assert set(rules_of(s, build(s, Voice()))) <= {"M702"}, name


def test_quiz_answer_is_spoken_but_the_reason_is_subtitle_only(original):
    p = original.passage
    s = passage_script(p)
    quizzes = [sc for sc in s.scenes if sc.kind == "quiz"]
    assert len(quizzes) == 2
    said = [b.say for sc in s.scenes if sc.kind == "sentence" for b in sc.beats if not b.mute]
    for sc in quizzes:
        why = sc.quiz.why
        ans = next(i for i, b in enumerate(sc.beats) if "answer" in b.do)
        head, rest = sc.beats[ans], sc.beats[ans + 1:]
        assert not head.mute and head.say.startswith(("정답", "답은", "자, 정답")) and why not in head.say
        assert rest and all(b.mute and not b.do for b in rest)
        assert " ".join(b.say for b in rest) == why                        # 근거는 글 그대로 (자막)
        assert any(why in t for t in said)                                 # 소리로는 문장 설명에서 이미 읽었다


def test_recap_lines_pop_in_silently(original):
    s = passage_script(original.passage)
    recap = s.scenes[-2]
    assert recap.kind == "recap"
    lead, lines = recap.beats[0], recap.beats[1:]
    assert not lead.mute and lead.do == ["show:title", "mascot:point"]
    assert [b.do[0] for b in lines] == [f"bullet:{i}" for i in range(len(recap.bullets))]
    assert all(b.mute and "sfx:pop" in b.do for b in lines)
    assert lines[-1].min_seconds > lines[0].min_seconds                    # 마지막 줄은 조금 더 머문다


def test_sentence_heads_vary_and_first_keeps_old_text(original):
    s = passage_script(original.passage)
    opens = [sc.beats[0].say for sc in s.scenes if sc.kind == "sentence"]
    assert opens[0] == "1번 문장."
    assert len(set(re.sub(r"\d+", "N", t) for t in opens)) >= min(4, len(opens))
    heads = [b.say for sc in s.scenes if sc.kind == "sentence" for b in sc.beats
             if any(d.startswith("mark:") for d in b.do)]
    assert heads[0].startswith("여기, `")
    assert len({h.split("`")[0] + h.split("`")[2][:6] for h in heads}) >= 3


def test_opening_summary_is_read_once_but_anim_summary_is_silent():
    p = load_passage(STORY).passage
    a = anim_script(p)
    summary = next(sc for sc in a.scenes if sc.kind == "summary")
    flows = [b for b in summary.beats if any(d.startswith("bullet:") for d in b.do)]
    assert len(flows) == len(p.summary.flow)
    assert all(b.mute and "sfx:pop" in b.do for b in flows)               # 장면마다 '정리하면,'으로 이미 읽어 준 줄
    assert not next(b for b in summary.beats if "show:gist" in b.do).mute  # 요지는 한 번 읽는다
    assert V.repeated(a) == []


def test_passage_summary_flow_is_voiced_the_first_time(original):
    s = passage_script(original.passage)
    summary = next(sc for sc in s.scenes if sc.kind == "summary")
    flows = [b for b in summary.beats if any(d.startswith("bullet:") for d in b.do)]
    assert flows and not any(b.mute for b in flows)                        # 처음 읽는 줄은 소리 그대로


def test_review_announces_each_kind_of_miss_once(original):
    p = original.passage
    miss = misses_for(p.ref)[:3]                                            # missed ×2(중복) + misjudged
    more = [miss[0].__class__("2026-10-03", p.ref, 7, "x", "x", ["수일치"], False, "다른 근거예요, 정말로 다른 문장.",
                              "missed")]
    s = review_script("학생A", miss + more, {p.ref: p})
    leads = [sc.beats[0].say for sc in s.scenes if sc.kind == "quiz"]
    assert len(leads) >= 2
    assert sum("틀린 곳을 찾지 못했던" in t for t in leads) <= 1             # 같은 안내를 퀴즈마다 되풀이하지 않는다
    assert V.repeated(s) == []
    recap = s.scenes[-2]
    assert all(b.mute for b in recap.beats[1:])


# ---------------------------------------------------------------------------
# 타임라인 · 녹음 대본 · 규칙
# ---------------------------------------------------------------------------
class ToneVoice(Voice):
    """어떤 글이든 1초짜리 소리를 주는 목소리 — 어느 비트에 목소리를 입혔는지 기록."""

    name = "tone"

    def __init__(self, folder):
        self.folder = folder
        self.calls: list[tuple[int, int, str]] = []

    def audio_for(self, scene, beat, text, speaker="", tone=""):
        from tutorkit.video import audio as A

        self.calls.append((scene, beat, text))
        path = self.folder / f"{scene:02d}-{beat:02d}.wav"
        A.write_wav(path, np.zeros(int(A.SR * 1.0), dtype=np.float32) + 0.1)
        return path


def small_script() -> Script:
    return Script(title="t", mode="passage", scenes=[
        Scene(kind="title", title="제목", beats=[
            Beat(say="정답은 `x`!", do=["show:title"], min_seconds=1.0),
            Beat(say="이미 읽어 준 설명을 자막으로만 보여 줘요.", mute=True, min_seconds=2.0),
            Beat(say="", do=["mascot:point"], min_seconds=0.5, mute=True)])])


def test_timeline_does_not_voice_muted_beats(tmp_path):
    v = ToneVoice(tmp_path)
    tl = build(small_script(), v)
    assert [c[:2] for c in v.calls] == [(0, 0)] and tl.voiced == 1
    b0, b1, b2 = tl.scenes[0].beats
    assert b0.clip is not None and not b0.mute
    assert b1.clip is None and b1.mute
    # 자막을 훑어볼 시간 = 대본의 min_seconds — 목소리가 있는 장면에서 이어진 자막만 줄은 합이 MUTE_RUN 안으로 (dev20)
    from tutorkit.video.timeline import MUTE_RUN

    assert b1.end - b1.start == pytest.approx(2.0 * MUTE_RUN / 2.5)     # 비율대로 줄이고
    assert b2.end - b2.start == pytest.approx(0.5)                     # 짧은 줄은 MUTE_FLOOR보다 줄이지 않는다
    sb = build(small_script(), Voice()).scenes[0].beats[1]
    assert sb.end - sb.start == pytest.approx(2.0)                     # 자막만 수업은 대본 그대로
    assert rules_of(small_script(), tl, voice="tone").get("M706") is None      # 소리 없는 줄은 '녹음 빠짐'이 아니다
    s = small_script()
    s.scenes[0].beats[1].mute = False                                       # 소리여야 하는 줄에 소리가 없으면 M706
    tl2 = build(s, Voice())
    assert "M706" in rules_of(s, tl2, voice="tone")


def test_muted_beats_are_in_subtitles_but_not_in_the_recording_script():
    s = small_script()
    guide = recording_guide(s)
    assert "정답은 x!" in guide and "이미 읽어 준 설명" not in guide
    from tutorkit.video.timeline import srt

    assert "이미 읽어 준 설명" in srt(build(s, Voice()))                          # 자막 파일에는 그대로


def page_cues(html: str) -> dict:
    return json.loads(re.search(r"window\.CUES = (\{.*?\});</script>", html, re.S).group(1))


def test_muted_subtitle_reaches_the_page_and_keeps_effects(original):
    s = passage_script(original.passage)
    tl = build(s, Voice())
    cues = page_cues(build_html(s, tl, interactive=True))
    quiz = next(sc for sc in s.scenes if sc.kind == "quiz")
    subs = [html for _, _, html, *_ in cues["subs"]]
    assert any(quiz.quiz.why[:14] in h for h in subs)                           # 근거가 자막 말풍선으로 나온다
    muted = [b for sc in tl.scenes for b in sc.beats if b.mute]
    assert len(muted) >= 4 and all(b.clip is None for b in muted)
    pops = [t for t, name in cues["sfx"] if name == "pop"]
    assert sum(1 for b in muted if "sfx:pop" in b.do) >= len(original.passage.points)
    assert len(pops) >= len(original.passage.points)                            # 소리 없는 줄에서도 효과음은 난다


def test_rule_m716_flags_a_repeated_voiced_sentence():
    why = "관계대명사 뒤에는 불완전한 절이 와야 해서 which가 맞아요."
    s = Script(title="t", mode="passage", scenes=[
        Scene(kind="title", title="가", beats=[Beat(say=f"여기, `which`! {why}")]),
        Scene(kind="title", title="나", beats=[Beat(say=f"정답은 `which`! {why}")])])
    found = rules_of(s)
    assert [v.where for v in found["M716"]] == ["장면 2 (나) 비트 1"] and "관계대명사" in found["M716"][0].message
    s.scenes[1].beats[0] = Beat(say=f"정답은 `which`! {why}", mute=True)       # 소리를 빼면 통과
    assert "M716" not in rules_of(s)


def test_rule_m716_ignores_prompts_translations_dialogue_and_short_lines():
    ask = "어법상 맞는 것은?"                       # 문제 그 자체 — 같은 유형이면 또 나와도 된다
    ko = "그녀는 아무 말도 하지 않고 조용히 문을 닫았다."    # 지문 번역 — 지문에 같은 문장이 두 번이면 두 번 읽는다
    s = Script(title="t", mode="passage", scenes=[
        Scene(kind="title", title="가", beats=[
            Beat(say=f"퀴즈! {ask}", do=["show:quiz"]), Beat(say=ko, do=["ko"]),
            Beat(say="정답은 ②!"), Beat(say="`I am fine, thank you.`", speaker="mina")]),
        Scene(kind="title", title="나", beats=[
            Beat(say=f"하나 더, 퀴즈! {ask}", do=["show:quiz"]), Beat(say=ko, do=["ko"]),
            Beat(say="정답은 ②!"), Beat(say="`I am fine, thank you.`", speaker="mina")])])
    assert V.repeated(s) == []
    assert V.repeated(Script(title="t", mode="passage", scenes=[
        Scene(kind="title", title="가", beats=[Beat(say="정리하면, 같은 설명을 두 번 읽는 줄이에요."),
                                              Beat(say="이어서 3번 문장, 같은 설명을 두 번 읽는 줄이에요.")])])) \
        == [(0, 1, "이어서 3번 문장, 같은 설명을 두 번 읽는 줄이에요.")]    # 짧은 말머리가 달라도 같은 설명이면 찾는다


# ---------------------------------------------------------------------------
# 비용 — 같은 말을 한 번만 사고, 예전에 받은 첫 등장은 그대로
# ---------------------------------------------------------------------------
def test_fewer_characters_are_bought_than_before(original, examples):
    """소리로 읽는 글자 수가 줄었다 (예전 대본 = 같은 대본의 읽은 설명을 다시 읽은 것)."""
    def voiced_chars(s):
        return sum(len(V._plain(b.spoken or b.say)) for _, _, b in beats(s) if b.say and not b.mute)

    def all_chars(s):
        return sum(len(V._plain(b.spoken or b.say)) for _, _, b in beats(s) if b.say)

    total_now = total_all = 0
    for _, s in all_scripts(original, examples):
        total_now += voiced_chars(s)
        total_all += all_chars(s)
    assert total_now < total_all * 0.93                                       # 적어도 7%는 더 안 산다
    muted = [b for _, _, b in beats(passage_script(original.passage)) if b.mute]
    assert len(muted) >= 4


# ---------------------------------------------------------------------------
# 만든 설정 기록
# ---------------------------------------------------------------------------
def test_buildinfo_clean_keeps_only_known_safe_values():
    raw = {"v": "2.0.0.dev19", "script": "passage", "engine": "elevenlabs", "model": "eleven_v4", "pause": 0.25,
           "voiced": 12, "title": "민지 보충", "voice": "한글 문장은 버린다", "scenes": True, "secs": float("nan"),
           "beats": -3, "chars": 123456789012, "speed": "1.0", "extra": {"x": 1}}
    assert clean(raw) == {"v": "2.0.0.dev19", "script": "passage", "engine": "elevenlabs", "model": "eleven_v4",
                          "pause": 0.25, "voiced": 12}
    assert clean("x") == {} and clean(None) == {} and set(clean({k: 1 for k in KEYS})) <= set(KEYS)


def test_buildinfo_records_settings_not_text(original, tmp_path):
    p = original.passage
    s = passage_script(p)
    v = ToneVoice(tmp_path)
    tl = build(s, v)
    vs = VoiceSettings()
    got = build_params(s, tl, v, vs)
    assert got["script"] == "passage" and got["engine"] == "tone" and got["scenes"] == len(s.scenes)
    assert got["voiced"] == tl.voiced and got["muted"] >= 4 and got["pause"] == 0.25 and got["secs"] > 60
    blob = json.dumps(got, ensure_ascii=False)
    assert not re.search(r"[가-힣]", blob) and p.title not in blob        # 글 · 제목이 없다
    narrator = {"voice": "AbC123", "speed": 1.1}
    el = VoiceSettings.model_validate({"engine": "elevenlabs", "pause": 0.1, "en_speed": 0.9,
                                       "elevenlabs": {"model": "eleven_v3", "narrator": narrator}})

    class El(Voice):
        name, pause = "elevenlabs", 0.1

    got = build_params(s, build(s, Voice()), El(), el)
    assert (got["engine"], got["model"], got["voice"], got["speed"], got["en_speed"], got["pause"]) \
        == ("elevenlabs", "eleven_v3", "AbC123", 1.1, 0.9, 0.1)


def test_buildinfo_survives_the_trip_through_a_page(original):
    s = passage_script(original.passage)
    tl = build(s, Voice())
    meta = {"lesson": "첫 발표", "build": build_params(s, tl, Voice(), VoiceSettings())}
    html = build_html(s, tl, interactive=True, meta=meta)
    assert from_page(html) == meta["build"] and from_page(html)["v"]
    assert from_page(build_html(s, tl, interactive=True)) == {}               # 옛 페이지 · 설정이 없으면 빈 칸
    assert from_page(None) == {} and from_page('"build": {broken') == {}
    assert from_page('x "build": {"v": "<script>", "scenes": 3} y') == {"scenes": 3}
