"""M7xx — 설명 영상 규칙. 대본(video.model.Script)·타임라인과, 렌더링 직전의 자동 맞춤 결과를 검사한다.

    Scope.VIDEO          대본 + 타임라인 (영상 만들기 전, 브라우저 없이)
    Scope.VIDEO_RENDER   자동 맞춤 결과 (프레임을 찍기 전에 — 넘치면 찍지 않는다)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .. import markup
from . import Finding, Scope, Severity, rule

V, VR = Scope.VIDEO, Scope.VIDEO_RENDER

SHOW = {"show:title", "show:gist", "show:quiz"}
MASCOT = {"normal", "wave", "point", "think", "happy", "cheer", "oops", "answer"}
SFX = {"pop", "ding", "tick", "swish"}
MAX_WORDS, MAX_BULLETS, MAX_CARDS, MAX_SAY = 45, 7, 3, 120
MAX_SECONDS = {"review": 6 * 60, "passage": 12 * 60, "anim": 8 * 60}


@dataclass
class VideoCheck:
    """규칙 검사 대상 — 대본, 타임라인(있으면), 자동 맞춤 결과(있으면), 목소리 종류."""

    script: object                 # video.model.Script
    timeline: object | None = None  # video.timeline.Timeline
    probe: object | None = None     # video.render.Probe
    voice: str = "silent"


def _where(i: int, sc) -> str:
    return f"장면 {i + 1} ({sc.title or sc.kind})"


def _marks(sc) -> int:
    try:
        return len(markup.spans(sc.en).tags) if sc.en else 0
    except markup.MarkupError:
        return 0


def _plain(s: str) -> str:
    try:
        return markup.plain(s)
    except markup.MarkupError:
        return s


def _actor(sc, aid: str) -> dict | None:
    return next((a for a in (sc.shot or {}).get("actors", []) if a.get("id") == aid), None)


def _panel_steps(sc) -> int:
    from ..video.anim import panel_steps

    try:
        return panel_steps(sc.panel) if sc.panel else 0
    except (KeyError, TypeError):
        return 0


def _action_problem(sc, d: str, n_marks: int) -> str:
    """동작 d가 이 장면에서 가리킬 대상이 없으면 그 이유, 있으면 ''."""
    verb, _, arg = d.partition(":")
    has_q = sc.quiz is not None or sc.ask is not None
    if d in SHOW:
        if d == "show:gist" and not sc.gist:
            return "요지(gist)가 없는데 show:gist"
        if d == "show:quiz" and sc.quiz is None:
            return "퀴즈가 없는데 show:quiz"
        return ""
    if d in ("count", "answer"):
        return "" if has_q else f"퀴즈·질문이 없는데 {d}"
    if d == "ask":
        return "" if sc.ask is not None else "질문(ask)이 없는데 ask"
    if d == "type:en":
        return "" if sc.en else "영어 문장이 없는데 type:en"
    if d == "ko":
        return "" if sc.ko else "해석이 없는데 ko"
    if verb == "mark":
        return "" if arg.isdigit() and 1 <= int(arg) <= n_marks else f"{d} — 문장의 형광펜 구간은 {n_marks}개"
    if verb == "bullet":
        return "" if arg.isdigit() and int(arg) < len(sc.bullets) else f"{d} — 줄은 {len(sc.bullets)}개 (0부터)"
    if verb == "en":
        n = len(sc.sents)
        return "" if arg.isdigit() and 1 <= int(arg) <= n else f"{d} — 영어 띠 문장은 {n}개 (1부터)"
    if verb == "step":
        n = _panel_steps(sc)
        return "" if arg.isdigit() and int(arg) < n else f"{d} — 그림 단계는 {n}개 (0부터)"
    if verb in ("face", "say"):
        a = _actor(sc, arg)
        if a is None:
            return f"{d} — 이 장면에 '{arg}' 인물이 없음"
        if verb == "face" and not a.get("to"):
            return f"{d} — '{arg}'의 바뀔 표정(to)이 없음"
        if verb == "say" and not a.get("say"):
            return f"{d} — '{arg}'의 대사(say)가 없음"
        return ""
    if verb == "mascot":
        return "" if arg in MASCOT else f"모르는 마스코트 동작 '{arg}' ({' · '.join(sorted(MASCOT))})"
    if verb == "sfx":
        return "" if arg in SFX else f"모르는 효과음 '{arg}' ({' · '.join(sorted(SFX))})"
    return f"모르는 동작 '{d}'"


NEEDS = {"sentence": ("en", "영어 문장(en)"), "quiz": ("quiz", "quiz"), "concept": ("panel", "그림(panel)"),
         "shot": ("shot", "이야기 장면(shot)"), "ask": ("ask", "질문(ask)")}


@rule("M701", "대본 구조 — 동작마다 화면에 대상이 있다", severity=Severity.ERROR, scope=V,
      principle="대본이 곧 화면 — 동작이 가리키는 요소가 없으면 그 순간은 빈 화면이 된다")
def script_structure(vc: VideoCheck, ctx):
    for i, sc in enumerate(vc.script.scenes):
        w = _where(i, sc)
        if not sc.beats:
            yield Finding("비트가 없음", where=w, hint="내레이션 한 줄 이상")
        need = NEEDS.get(sc.kind)
        if need and not getattr(sc, need[0]):
            yield Finding(f"{sc.kind} 장면에 {need[1]}이 없음", where=w)
        try:
            markup.parse(sc.en)
        except markup.MarkupError as e:
            yield Finding(f"영어 문장 표기 오류: {e}", where=w)
        n_marks = _marks(sc)
        for bi, b in enumerate(sc.beats):
            for d in b.do:
                bad = _action_problem(sc, d, n_marks)
                if bad:
                    yield Finding(bad, where=f"{w} 비트 {bi + 1}", hint="docs/VIDEO.md의 동작 표 참고")


@rule("M702", "한 화면 읽을 거리 — 문장 45단어 · 줄 7개 · 카드 3장 · 내레이션 120자 이내", severity=Severity.WARN,
      scope=V, principle="영상은 한 번에 하나 — 읽을 거리가 많으면 장면이나 비트를 나눈다")
def screen_load(vc: VideoCheck, ctx):
    for i, sc in enumerate(vc.script.scenes):
        w = _where(i, sc)
        words = len(_plain(sc.en).split())
        if words > MAX_WORDS:
            yield Finding(f"영어 문장 {words}단어", where=w, hint="문장이 길면 글자가 작아짐 — 두 장면으로 나누기")
        if len(sc.bullets) > MAX_BULLETS:
            yield Finding(f"줄 {len(sc.bullets)}개", where=w, hint="정리 장면을 둘로 나누기")
        if len(sc.cards) > MAX_CARDS:
            yield Finding(f"포인트 카드 {len(sc.cards)}장", where=w, hint="카드가 많으면 글자가 작아짐")
        for bi, b in enumerate(sc.beats):
            n = len(_plain(b.say))
            if n > MAX_SAY:
                yield Finding(f"내레이션 {n}자", where=f"{w} 비트 {bi + 1}",
                              hint="말풍선이 3줄을 넘음 — 비트를 둘로 나누기")


@rule("M703", "영상 길이 — 보충 6분 · 내용 애니메이션 8분 · 지문 해설 12분 이내", severity=Severity.WARN, scope=V,
      principle="보충 영상은 짧게 — 놓친 포인트만 골라 한 번에 끝까지 볼 수 있는 길이로")
def length_limit(vc: VideoCheck, ctx):
    if vc.timeline is None:
        return
    limit = MAX_SECONDS.get(vc.script.mode, 12 * 60)
    total = vc.timeline.total
    if total > limit:
        yield Finding(f"{int(total // 60)}분 {int(total % 60)}초 (기준 {limit // 60}분)",
                      hint="review는 --max로 포인트 수를, passage는 --quizzes로 퀴즈 수를 줄이기")


@rule("M704", "퀴즈·질문 — 선택지가 서로 다르고 정답 번호가 선택지 안에", severity=Severity.ERROR, scope=V,
      principle="퀴즈는 정답이 하나 — 지문 데이터의 선택지를 그대로 쓴다")
def quiz_valid(vc: VideoCheck, ctx):
    for i, sc in enumerate(vc.script.scenes):
        for q in (sc.quiz, sc.ask):
            if q is None:
                continue
            w = _where(i, sc)
            opts = [_plain(o).strip() for o in q.options]
            if any(not o for o in opts):
                yield Finding("빈 선택지", where=w)
            if len({o.lower() for o in opts}) != len(opts):
                yield Finding(f"같은 선택지: {' / '.join(opts)}", where=w)
            if not 0 <= q.answer < len(opts):
                yield Finding(f"정답 번호 {q.answer}가 선택지 범위(0~{len(opts) - 1}) 밖", where=w)


@rule("M705", "화면 넘침 — 모든 장면과 말풍선이 화면 안에", severity=Severity.ERROR, scope=VR,
      principle="글자가 잘리면 설명이 끊긴다 — 자동 맞춤(글자 58%까지)으로도 안 되면 나눈다")
def no_overflow(vc: VideoCheck, ctx):
    if vc.probe is None:
        return
    scenes = vc.script.scenes
    for s in vc.probe.scenes:
        if not s["ok"]:
            sc = scenes[s["scene"]]
            yield Finding(f"글자를 {round(s['k'] * 100)}%로 줄여도 넘침", where=_where(s["scene"], sc),
                          hint="문장을 나누거나 카드·줄 수를 줄이기")
    for s in vc.probe.subs:
        if not s["ok"]:
            yield Finding(f"말풍선 {s['sub'] + 1}번이 4줄 이상 ({s['h']}px)", hint="내레이션을 두 비트로 나누기")
    for s in getattr(vc.probe, "asks", []):
        if not s["ok"]:
            yield Finding("질문 카드가 무대를 넘침", where=_where(s["scene"], scenes[s["scene"]]),
                          hint="질문·선택지를 줄이기")


@rule("M706", "녹음 파일이 빠진 비트 — 그 비트는 자막만 나간다", severity=Severity.WARN, scope=V,
      principle="목소리와 화면은 같이 — 빠진 녹음은 다시 녹음하거나 자막만 둘지 정한다")
def missing_recordings(vc: VideoCheck, ctx):
    if vc.timeline is None or vc.voice == "silent":
        return
    missing = [f"{b.scene + 1:02d}-{b.beat + 1:02d}" for ts in vc.timeline.scenes for b in ts.beats
               if b.say and b.clip is None and not b.mute]
    if missing:
        more = f" 외 {len(missing) - 8}개" if len(missing) > 8 else ""
        yield Finding(f"{len(missing)}개: {', '.join(missing[:8])}{more}",
                      hint="녹음 대본(_녹음대본.txt)의 파일 이름 확인")


@rule("M707", "대사 비트 — 말하는 인물(speaker)이 그 장면에 있고, 읽는 글이 그 인물의 대사", severity=Severity.ERROR,
      scope=V, principle="인물 목소리는 지문 속 대사에만 — 해설을 인물 목소리로 읽거나 없는 인물이 말하면 안 된다")
def dialogue_beats(vc: VideoCheck, ctx):
    for i, sc in enumerate(vc.script.scenes):
        w = _where(i, sc)
        for bi, b in enumerate(sc.beats):
            if not b.speaker:
                continue
            a = _actor(sc, b.speaker)
            if a is None:
                yield Finding(f"말하는 인물 '{b.speaker}'이 이 장면에 없음", where=f"{w} 비트 {bi + 1}",
                              hint="스토리보드 shots의 actors에 있는 인물만")
                continue
            said = _plain(b.say).strip().strip("`").strip()
            line = (a.get("say") or "").replace("`", "").strip()
            if not line or said.rstrip(".,!?;: ") != line.rstrip(".,!?;: "):
                yield Finding(f"'{b.speaker}'의 대사(say)와 비트 글이 다름: {said[:40]}", where=f"{w} 비트 {bi + 1}",
                              hint="대사 비트의 say는 그 인물의 말풍선 글 그대로 (발음만 고칠 때는 spoken)")


@rule("M716", "같은 설명은 소리로 한 번만 — 이미 읽은 문장은 자막으로만", severity=Severity.WARN, scope=V,
      principle="같은 말이 자꾸 들리면 지루하고 끊겨 들린다 — 한 번 읽어 준 설명은 소리 없이 자막으로만 보여 준다")
def repeated_narration(vc: VideoCheck, ctx):
    from ..video.variety import repeated

    for si, bi, text in repeated(vc.script):
        yield Finding(f"앞에서 이미 소리로 읽은 문장을 또 읽음: {_plain(text)[:40]}",
                      where=f"{_where(si, vc.script.scenes[si])} 비트 {bi + 1}",
                      hint='그 비트에 "mute": true (자막만) — 대본을 만드는 명령은 알아서 해 줌')


# ---------------------------------------------------------------------------
# M71x — 지문 내용 애니메이션의 스토리보드 (지문 JSON의 anim, `tutorkit check`에서 검사)
# ---------------------------------------------------------------------------
P = Scope.PASSAGE
LABEL_MAX = {"title": 16, "tag": 12, "text": 30, "think": 30}


def _anim_items(p):
    a = p.anim
    if a is None:
        return []
    return list(a.panels) if a.kind == "concept" else list(a.shots)


def _range(spec: str, n: int) -> list[int] | None:
    from ..model import sentence_range

    try:
        r = sentence_range(spec)
    except ValueError:
        return None
    return r if r and r[0] >= 1 and r[-1] <= n and r[0] <= r[-1] else None


def _asks(p):
    """(위치, 질문, 장면 문장 수 또는 None)."""
    out = []
    for i, it in enumerate(_anim_items(p), 1):
        if it.ask is not None:
            r = _range(it.s, len(p.sents))
            out.append((f"장면 {i} ({it.s})", it.ask, len(r) if r else None))
    if p.anim is not None and p.anim.final is not None:
        out.append(("마지막 질문", p.anim.final, None))
    return out


@rule("M711", "스토리보드 문장 범위 — 지문 안에서 차례대로, 겹치지 않게", severity=Severity.ERROR, scope=P,
      principle="그림은 지문을 따라간다 — 문장 순서를 건너뛰거나 되돌아가면 흐름이 끊긴다")
def storyboard_ranges(L, ctx):
    p = L.passage
    a = p.anim
    if a is None:
        return
    if a.kind == "concept" and (not a.panels or a.shots):
        yield Finding("kind가 concept이면 panels만 (shots 없이)", where="anim")
    if a.kind == "story" and (not a.shots or a.panels):
        yield Finding("kind가 story이면 shots만 (panels 없이)", where="anim")
    last = 0
    for i, it in enumerate(_anim_items(p), 1):
        w = f"anim 장면 {i} ({it.s})"
        r = _range(it.s, len(p.sents))
        if r is None:
            yield Finding(f"문장 범위 '{it.s}'가 올바르지 않음 (문장 1~{len(p.sents)})", where=w)
            continue
        if r[0] <= last:
            yield Finding(f"앞 장면(~{last}번)과 겹치거나 순서가 거꾸로", where=w)
        last = r[-1]
        if it.ask is not None and it.ask.after is not None and it.ask.after > len(r):
            yield Finding(f"ask.after {it.ask.after} — 이 장면의 문장은 {len(r)}개", where=w)
        steps = getattr(it, "steps", None)
        if steps:
            from ..video.anim import panel_steps

            total = panel_steps(it.model_dump(by_alias=True, mode="json"))
            if len(steps) != len(r) or sum(steps) != total:
                yield Finding(f"steps {steps} — 문장 {len(r)}개에 그림 단계 {total}개를 나눠야 함", where=w)


@rule("M712", "스토리보드 질문 — 정답이 선택지 안 · 선택지가 서로 다름", severity=Severity.ERROR, scope=P,
      principle="질문은 정답이 하나 — 학생이 누른 답을 그대로 채점한다")
def storyboard_asks(L, ctx):
    for w, ask, _ in _asks(L.passage):
        opts = [_plain(o).strip() for o in ask.options]
        if any(not o for o in opts):
            yield Finding("빈 선택지", where=w)
        if len({o.lower() for o in opts}) != len(opts):
            yield Finding(f"같은 선택지: {' / '.join(opts)}", where=w)
        if not 0 <= ask.answer < len(opts):
            yield Finding(f"정답 번호 {ask.answer}가 선택지 범위(0~{len(opts) - 1}) 밖", where=w)


@rule("M713", "질문의 근거(why)는 지문 문장 번호를 들어서", severity=Severity.WARN, scope=P,
      principle="정답 공개 때 읽는 근거 — 학생이 지문에서 직접 확인할 수 있어야 한다")
def storyboard_why(L, ctx):
    for w, ask, _ in _asks(L.passage):
        why = _plain(ask.why).strip()
        if not why:
            yield Finding("근거(why)가 비어 있음", where=w, hint="정답 공개 때 읽는 말 — 문장 번호와 표현을 들어서")
        elif not re.search(r"\d+\s*(?:~\s*\d+\s*)?번", why):
            yield Finding("근거에 문장 번호가 없음", where=w, hint="예: '5번 문장에서 …'")


@rule("M714", "이야기 장면 — 등장인물은 cast에, 대사(say)는 지문 원문 그대로", severity=Severity.ERROR, scope=P,
      principle="말풍선은 지문 속 대사만 — 지문에 없는 말을 지어내지 않는다")
def storyboard_story(L, ctx):
    from ..video.anim import say_in

    p = L.passage
    a = p.anim
    if a is None or a.kind != "story":
        return
    cast = {c.id for c in a.cast}
    if len(cast) != len(a.cast):
        yield Finding("cast의 id가 겹침", where="anim.cast")
    for i, shot in enumerate(a.shots, 1):
        w = f"anim 장면 {i} ({shot.s})"
        r = _range(shot.s, len(p.sents)) or []
        text = " ".join(_plain(p.sents[s - 1][0]) for s in r)
        for act in shot.actors:
            if act.id not in cast:
                yield Finding(f"'{act.id}'가 cast에 없음", where=w)
            if act.say and not say_in(act.say, text):
                yield Finding(f"대사 \"{act.say}\"가 장면의 문장({shot.s})에 그대로 없음", where=w,
                              hint="말풍선은 원문 대사를 그대로 (따옴표 안 부분)")
            if act.change is not None and r and act.change not in r:
                yield Finding(f"표정이 바뀌는 문장 {act.change}가 장면 범위({shot.s}) 밖", where=w)
            if act.change is not None and act.to is None:
                yield Finding(f"'{act.id}'에 change가 있는데 바뀔 표정(to)이 없음", where=w)


@rule("M715", "그림 속 글은 짧게 — 제목 16자 · 꼬리표 12자 · 카드 30자", severity=Severity.WARN, scope=P,
      principle="그림은 한눈에 — 글이 길면 글자가 작아지고 그림이 설명문이 된다")
def storyboard_labels(L, ctx):
    p = L.passage

    def check(w, kind, s):
        n = len(_plain(s))
        if s and n > LABEL_MAX[kind]:
            yield Finding(f"{kind} {n}자: {_plain(s)[:24]}…", where=w)

    for i, it in enumerate(_anim_items(p), 1):
        w = f"anim 장면 {i} ({it.s})"
        yield from check(w, "title", it.title)
        cards = []
        if getattr(it, "type", "") == "contrast":
            cards = [it.a, it.b]
        elif getattr(it, "type", "") == "chain":
            cards = list(it.nodes)
        for c in cards:
            yield from check(w, "tag", c.tag)
            yield from check(w, "text", c.text)
        t = getattr(it, "type", "")
        texts = {"process": [it.input, it.box, it.output, it.drop] if t == "process" else [],
                 "compare": [it.metric, *[x.text for x in it.items]] if t == "compare" else [],
                 "claim": [it.subject, it.not_, it.is_] if t == "claim" else [],
                 "example": [it.text] if t == "example" else []}.get(t, [])
        for s in texts:
            yield from check(w, "text", s)
        if t == "example":
            yield from check(w, "think", it.think)
