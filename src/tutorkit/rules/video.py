"""M7xx — 설명 영상 규칙. 대본(video.model.Script)·타임라인과, 렌더링 직전의 자동 맞춤 결과를 검사한다.

    Scope.VIDEO          대본 + 타임라인 (영상 만들기 전, 브라우저 없이)
    Scope.VIDEO_RENDER   자동 맞춤 결과 (프레임을 찍기 전에 — 넘치면 찍지 않는다)
"""

from __future__ import annotations

from dataclasses import dataclass

from .. import markup
from . import Finding, Scope, Severity, rule

V, VR = Scope.VIDEO, Scope.VIDEO_RENDER

SHOW = {"show:title", "show:gist", "show:quiz"}
MASCOT = {"normal", "wave", "point", "think", "happy", "cheer"}
SFX = {"pop", "ding", "tick", "swish"}
MAX_WORDS, MAX_BULLETS, MAX_CARDS, MAX_SAY = 45, 7, 3, 120
MAX_SECONDS = {"review": 6 * 60, "passage": 12 * 60}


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


@rule("M701", "대본 구조 — 동작마다 화면에 대상이 있다", severity=Severity.ERROR, scope=V,
      principle="대본이 곧 화면 — 동작이 가리키는 요소가 없으면 그 순간은 빈 화면이 된다")
def script_structure(vc: VideoCheck, ctx):
    for i, sc in enumerate(vc.script.scenes):
        w = _where(i, sc)
        if not sc.beats:
            yield Finding("비트가 없음", where=w, hint="내레이션 한 줄 이상")
        if sc.kind == "sentence" and not sc.en:
            yield Finding("문장 장면에 영어 문장(en)이 없음", where=w)
        if sc.kind == "quiz" and sc.quiz is None:
            yield Finding("퀴즈 장면에 quiz가 없음", where=w)
        try:
            markup.parse(sc.en)
        except markup.MarkupError as e:
            yield Finding(f"영어 문장 표기 오류: {e}", where=w)
        n_marks = _marks(sc)
        for bi, b in enumerate(sc.beats):
            bw = f"{w} 비트 {bi + 1}"
            for d in b.do:
                verb, _, arg = d.partition(":")
                bad = ""
                if d in SHOW:
                    if d == "show:gist" and not sc.gist:
                        bad = "요지(gist)가 없는데 show:gist"
                    elif d == "show:quiz" and sc.quiz is None:
                        bad = "퀴즈가 없는데 show:quiz"
                elif d in ("count", "answer"):
                    bad = "" if sc.quiz is not None else f"퀴즈가 없는데 {d}"
                elif d == "type:en":
                    bad = "" if sc.en else "영어 문장이 없는데 type:en"
                elif d == "ko":
                    bad = "" if sc.ko else "해석이 없는데 ko"
                elif verb == "mark":
                    ok = arg.isdigit() and 1 <= int(arg) <= n_marks
                    bad = "" if ok else f"{d} — 문장의 형광펜 구간은 {n_marks}개"
                elif verb == "bullet":
                    ok = arg.isdigit() and int(arg) < len(sc.bullets)
                    bad = "" if ok else f"{d} — 줄은 {len(sc.bullets)}개 (0부터)"
                elif verb == "mascot":
                    bad = "" if arg in MASCOT else f"모르는 마스코트 동작 '{arg}' ({' · '.join(sorted(MASCOT))})"
                elif verb == "sfx":
                    bad = "" if arg in SFX else f"모르는 효과음 '{arg}' ({' · '.join(sorted(SFX))})"
                else:
                    bad = f"모르는 동작 '{d}'"
                if bad:
                    yield Finding(bad, where=bw, hint="docs/VIDEO.md의 동작 표 참고")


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


@rule("M703", "영상 길이 — 보충 6분 · 지문 해설 12분 이내", severity=Severity.WARN, scope=V,
      principle="보충 영상은 짧게 — 놓친 포인트만 골라 한 번에 끝까지 볼 수 있는 길이로")
def length_limit(vc: VideoCheck, ctx):
    if vc.timeline is None:
        return
    limit = MAX_SECONDS.get(vc.script.mode, 12 * 60)
    total = vc.timeline.total
    if total > limit:
        yield Finding(f"{int(total // 60)}분 {int(total % 60)}초 (기준 {limit // 60}분)",
                      hint="review는 --max로 포인트 수를, passage는 --quizzes로 퀴즈 수를 줄이기")


@rule("M704", "퀴즈 — 선택지가 서로 다르고 정답 번호가 선택지 안에", severity=Severity.ERROR, scope=V,
      principle="퀴즈는 정답이 하나 — 지문 데이터의 선택지를 그대로 쓴다")
def quiz_valid(vc: VideoCheck, ctx):
    for i, sc in enumerate(vc.script.scenes):
        q = sc.quiz
        if q is None:
            continue
        w = _where(i, sc)
        opts = [o.strip() for o in q.options]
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


@rule("M706", "녹음 파일이 빠진 비트 — 그 비트는 자막만 나간다", severity=Severity.WARN, scope=V,
      principle="목소리와 화면은 같이 — 빠진 녹음은 다시 녹음하거나 자막만 둘지 정한다")
def missing_recordings(vc: VideoCheck, ctx):
    if vc.timeline is None or vc.voice == "silent":
        return
    missing = [f"{b.scene + 1:02d}-{b.beat + 1:02d}" for ts in vc.timeline.scenes for b in ts.beats
               if b.say and b.clip is None]
    if missing:
        more = f" 외 {len(missing) - 8}개" if len(missing) > 8 else ""
        yield Finding(f"{len(missing)}개: {', '.join(missing[:8])}{more}",
                      hint="녹음 대본(_녹음대본.txt)의 파일 이름 확인")
