"""영상 대본 만들기 — 지문 데이터와 학생 기록에서 장면·비트를 뽑는다.

    passage_script(지문)
        지문 전체 해설: 제목 → 흐름 → 문장별(해석·형광펜·포인트 카드) → 확인 퀴즈 → 정리
    review_script(학생, 놓친 포인트, 지문들)
        보충 설명: 놓친 포인트마다 다시 풀기(3·2·1) → 정답과 근거 → 문장 전체 → 체크리스트

내레이션은 지문 데이터(해석·근거·요지)와 학생 기록에서만 가져온다 — 데이터에 없는 설명을 지어내지 않는다.
말투는 대본 JSON에서 다듬을 수 있다 (★ 렌더링 전에 확인).
"""

from __future__ import annotations

import random
import re

from .. import markup
from ..model import Passage, Point
from ..tags import point_tags
from ..variants.locate import locate
from .model import Beat, Card, Quiz, Scene, Script

ASK = {"어법": "어법상 맞는 것은?", "어휘": "문맥상 알맞은 낱말은?"}
SAY_LIMIT = 95          # 말풍선 한 번에 이 글자 수를 넘으면 문장 단위로 나눈다 (규칙 M702 기준은 120)


def mark_text(text: str, spans: list[tuple[int, int]]) -> str:
    """순수 텍스트에 [[k|..]] 형광펜 표시를 넣는다 (k는 앞에서부터 1, 2, …)."""
    out, pos = [], 0
    for k, (a, b) in enumerate(sorted(spans), 1):
        if a < pos:
            continue
        out += [text[pos:a], f"[[{k}|{text[a:b]}]]"]
        pos = b
    out.append(text[pos:])
    return "".join(out)


def _plain_len(s: str) -> int:
    try:
        return len(markup.plain(s))
    except markup.MarkupError:
        return len(s)


def chunks(text: str, limit: int = SAY_LIMIT) -> list[str]:
    """긴 내레이션을 문장 끝(. ! ?)에서 나눈다. `영어` 표기 안에서는 나누지 않는다."""
    if _plain_len(text) <= limit:
        return [text]
    parts, last = [], 0
    for m in re.finditer(r"(?<=[.!?])\s+", text):
        if text[: m.start()].count("`") % 2 == 0:
            parts.append(text[last: m.start()])
            last = m.end()
    parts.append(text[last:])
    out, cur = [], ""
    for part in (x for x in parts if x):
        if cur and _plain_len(f"{cur} {part}") > limit:
            out.append(cur)
            cur = part
        else:
            cur = f"{cur} {part}".strip()
    if cur:
        out.append(cur)
    return out


def _said(first: str, rest: str, do: list[str], **kw) -> list[Beat]:
    """first + rest를 말하는 비트들 — 동작(do)은 첫 비트에, 길면 문장 단위로 이어지는 비트."""
    parts = chunks(f"{first} {rest}".strip())
    return [Beat(say=parts[0], do=do, **kw)] + [Beat(say=x) for x in parts[1:]]


def _context(text: str, a: int, b: int, words: int = 7) -> tuple[str, str]:
    left = text[:a].split()
    right = text[b:].split()
    before = ("… " if len(left) > words else "") + " ".join(left[-words:])
    after = " ".join(right[:words]) + (" …" if len(right) > words else "")
    return before, after


def _quiz_for(passage: Passage, point: Point, rng: random.Random, tag_no: int | None = None) -> tuple[Quiz, str] | None:
    loc = locate(passage, point, tag_no)
    if loc is None or not loc.wrongs:
        return None
    text = passage.en_plain(loc.s)
    before, after = _context(text, loc.start, loc.end)
    options = [loc.right, loc.wrongs[0]]
    rng.shuffle(options)
    tags, auto = point_tags(point)
    meta = {"s": loc.s, "kind": point.kind, "target": point.target, "right": loc.right, "tags": tags,
            "auto_tags": auto, "why": point.why}
    quiz = Quiz(before=before, options=options, answer=options.index(loc.right), after=after,
                ask=ASK.get(point.kind, "둘 중 맞는 것은?"), why=point.why, point=meta)
    return quiz, loc.right


def _reading(en: str) -> float:
    """영어 문장이 타이핑되고 한 번 훑어볼 시간 (단어 수 기준)."""
    return round(max(2.0, 0.8 + 0.13 * len(en.split())), 2)


def _quiz_beats(quiz: Quiz, right: str, why: str, lead: str = "퀴즈!") -> list[Beat]:
    return [
        Beat(say=f"{lead} {quiz.ask}", do=["show:quiz", "mascot:think", "sfx:pop"]),
        Beat(say="", do=["count", "sfx:tick"], min_seconds=3.2),
        *_said(f"정답은 `{right}`!", why, ["answer", "mascot:happy", "sfx:ding"]),
    ]


def _title(title: str, sub: str, say: str) -> Scene:
    return Scene(kind="title", title=title, sub=sub,
                 beats=[Beat(say=say, do=["show:title", "mascot:wave", "sfx:pop"], min_seconds=2.4)])


def _end(say: str) -> Scene:
    return Scene(kind="end", title="수고했어요!",
                 beats=[Beat(say=say, do=["mascot:cheer", "sfx:ding"], min_seconds=2.6)])


# ---------------------------------------------------------------------------
# 지문 전체 해설
# ---------------------------------------------------------------------------
def passage_script(p: Passage, quizzes: int = 2, seed: int = 1) -> Script:
    rng = random.Random(f"{seed}:{p.ref}")
    scenes = [_title(p.title, p.ref, f"오늘은 「{p.title}」 지문을 같이 정리해 볼게요.")]
    if p.summary:
        beats = _said("먼저 큰 그림부터 볼게요. 이 글의 요지는,", p.summary.gist, ["show:gist", "mascot:point"])
        for i, (rng_label, desc) in enumerate(p.summary.flow):
            beats += _said(f"{rng_label}번 문장,", desc, [f"bullet:{i}"])
        scenes.append(Scene(kind="summary", title="한눈에 보는 흐름", sub=p.ref, gist=p.summary.gist,
                            bullets=[f"{r} | {d}" for r, d in p.summary.flow], beats=beats))
    for s, (en, ko) in enumerate(p.sents, 1):
        sp = markup.spans(en)
        nums = [n for n in sorted(sp.tags, key=lambda n: sp.tags[n][0]) if 1 <= n <= len(p.points)]
        cards, beats = [], [Beat(say=f"{s}번 문장.", do=["type:en"], min_seconds=_reading(sp.text)),
                            Beat(say=ko, do=["ko"])]
        for k, n in enumerate(nums, 1):
            pt = p.points[n - 1]
            tags, _ = point_tags(pt)
            cards.append(Card(label=" · ".join(tags), form=pt.form))
            beats += _said(f"여기, `{pt.target}`!", pt.why, [f"mark:{k}", "mascot:point", "sfx:swish"])
        scenes.append(Scene(kind="sentence", title=f"{s}번 문장", sub=p.ref,
                            en=mark_text(sp.text, [sp.tags[n] for n in nums]), ko=ko, cards=cards, beats=beats))
    pool = [(n, pt) for n, pt in enumerate(p.points, 1) if pt.options]
    rng.shuffle(pool)
    made = 0
    for n, pt in pool:
        if made >= quizzes:
            break
        got = _quiz_for(p, pt, rng, tag_no=n)
        if got:
            quiz, right = got
            scenes.append(Scene(kind="quiz", title="확인 퀴즈", sub=f"{p.ref} · {pt.s}번 문장", quiz=quiz,
                                beats=_quiz_beats(quiz, right, pt.why)))
            made += 1
    if p.points:
        bullets = [f"{pt.target} | {' · '.join(point_tags(pt)[0])}" for pt in p.points]
        beats = [Beat(say="오늘 본 출제 포인트를 정리해 볼게요.", do=["show:title", "mascot:point"])]
        beats += [Beat(say=pt.target, do=[f"bullet:{i}"], min_seconds=0.9) for i, pt in enumerate(p.points)]
        scenes.append(Scene(kind="recap", title="출제 포인트 정리", sub=p.ref, bullets=bullets, beats=beats))
    scenes.append(_end("수고했어요! 오늘 정리한 포인트는 다음 수업에서 다시 확인해 볼게요."))
    return Script(title=f"{p.title} — 지문 해설", mode="passage", sources=[p.ref], scenes=scenes)


# ---------------------------------------------------------------------------
# 학생 보충 설명 (놓친 포인트) — 먼저 다시 풀고(인출), 정답·근거를 들은 뒤, 문장 전체로 확인
# ---------------------------------------------------------------------------
INTRO = {
    "missed": "지난 수업에서 틀린 곳을 찾지 못했던 문제예요.",
    "misjudged": "맞는 표현인데 틀렸다고 골랐던 문제예요.",
}


def _find_point(p: Passage, s: int, right: str) -> tuple[Point | None, int | None]:
    for n, pt in enumerate(p.points, 1):
        if pt.s == s and pt.options and pt.options.right == right:
            return pt, n
    for pt in p.variants.extra_points:
        if pt.s == s and pt.options and pt.options.right == right:
            return pt, None
    return None, None


def review_script(student: str, misses: list, pool: dict[str, Passage], max_points: int = 5,
                  seed: int = 1) -> Script:
    """misses: report.Miss 목록 (최근 순). pool: {지문 ref: Passage}."""
    seen, picked = set(), []
    for m in misses:
        key = (m.source, m.s, m.right)
        if key in seen:
            continue
        seen.add(key)
        picked.append(m)
        if len(picked) >= max_points:
            break
    if not picked:
        raise ValueError(f"{student}: 놓친 포인트가 없어요 — 보충 영상이 필요 없어요")
    scenes = [_title(f"{student} 보충 설명", f"놓친 포인트 {len(picked)}개",
                     f"{student}, 지난 수업에서 헷갈렸던 부분만 골라서 다시 볼게요.")]
    sources = []
    for m in picked:
        p = pool.get(m.source)
        intro = INTRO.get(m.outcome, INTRO["missed"])
        if not (p and 1 <= m.s <= len(p.sents)):
            scenes.append(Scene(kind="summary", title=f"'{m.right}' 다시 보기", sub=m.source, gist=m.why,
                                beats=_said(f"`{m.right}`.", m.why, ["show:gist", "mascot:point"])))
            continue
        sources.append(p.ref)
        rng = random.Random(f"{seed}:{student}:{m.source}:{m.s}:{m.right}")
        point, n = _find_point(p, m.s, m.right)
        got = _quiz_for(p, point, rng, tag_no=n) if point else None
        if got:
            quiz, right = got
            scenes.append(Scene(kind="quiz", title="다시 풀기", sub=f"{m.source} · {m.s}번 문장", quiz=quiz,
                                beats=_quiz_beats(quiz, right, m.why, lead=f"{intro} 다시 풀어 볼까요?")))
        text, ko = p.en_plain(m.s), p.sents[m.s - 1][1]
        loc = locate(p, point, n) if point else None
        a, b = (loc.start, loc.end) if loc else (text.find(m.right), text.find(m.right) + len(m.right))
        spans = [(a, b)] if a >= 0 else []
        cards = [Card(label=" · ".join(m.tags), form=point.form)] if point else []
        beats = [Beat(say="문장 전체로 다시 볼게요." if got else intro, do=["type:en", "mascot:point"],
                      min_seconds=max(2.2, _reading(text))),
                 Beat(say=ko, do=["ko"])]
        if spans and got:
            beats.append(Beat(say=f"`{m.right}`, 이 자리를 기억해 두세요.", do=["mark:1", "sfx:swish"]))
        elif spans:
            beats += _said(f"여기, `{m.right}`!", m.why, ["mark:1", "sfx:swish"])
        scenes.append(Scene(kind="sentence", title=f"{m.s}번 문장", sub=m.source,
                            en=mark_text(text, spans), ko=ko, cards=cards, beats=beats))
    bullets = [f"{m.right} | {' · '.join(m.tags)}" for m in picked]
    beats = [Beat(say="오늘 다시 본 포인트, 한 번 더 체크해요.", do=["show:title", "mascot:point"])]
    beats += [Beat(say=m.right, do=[f"bullet:{i}"], min_seconds=0.9) for i, m in enumerate(picked)]
    scenes.append(Scene(kind="recap", title="오늘의 체크리스트", sub=student, bullets=bullets, beats=beats))
    scenes.append(_end("이제 이 포인트들은 확실히 잡았어요! 다음 수업에서 한 번 더 확인해 볼게요."))
    return Script(title=f"{student} 보충 설명", mode="review", student=student,
                  sources=sorted(set(sources)), scenes=scenes)
