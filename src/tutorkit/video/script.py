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

from .. import markup
from ..model import Passage, Point, source_label
from ..tags import point_tags
from ..variants.locate import locate
from .model import Beat, Card, Quiz, Scene, Script
from .variety import (
    ANSWER_HEAD,
    FLOW_HEAD,
    POINT_HEAD,
    QUIZ_LEAD,
    QUIZ_REDO,
    REMEMBER,
    SENTENCE_OPEN,
    WHOLE_SENTENCE,
    glance,
    is_long,
    key,
    pick,
    runs,
    sentences,
)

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
    out, cur = [], ""
    for part in sentences(text):
        if cur and _plain_len(f"{cur} {part}") > limit:
            out.append(cur)
            cur = part
        else:
            cur = f"{cur} {part}".strip()
    if cur:
        out.append(cur)
    return out


def _said(first: str, rest: str, do: list[str], heard: set[str] | None = None, silent_head: bool = False,
          **kw) -> list[Beat]:
    """first + rest를 말하는 비트들 — 동작(do)은 첫 비트에, 길면 문장 단위로 이어지는 비트.

    heard(앞에서 소리로 읽은 문장의 집합)를 주면, rest 중 이미 읽은 문장은 소리를 빼고 자막으로만 보여 준다 (mute 비트).
    first(말머리)는 늘 소리로 읽는다 — 다만 silent_head이고 rest를 통째로 읽은 적이 있으면 말머리도 소리 없이
    (화면에 줄로 뜨는 정리 · 요지: 이미 설명한 것을 한 번 더 읽어 주지 않고 '톡' 소리와 함께 줄만 띄운다)."""
    pieces = [(False, first)] + (runs(rest, heard) if heard is not None else [(False, rest)])
    pieces = [(q, t) for q, t in pieces if t.strip()]
    if silent_head and len(pieces) > 1 and all(q for q, _ in pieces[1:]):
        pieces = [(True, " ".join(t for _, t in pieces))]
        do = [*do, "sfx:pop"]
    elif heard is not None:                               # 말머리도 읽은 말로 적어 둔다 (같은 말머리를 또 쓰지 않게)
        heard.update(key(u) for u in sentences(first) if is_long(u))
    merged: list[tuple[bool, str]] = []
    for q, t in pieces:                                   # 이어지는 같은 쪽끼리 한 덩어리로 (말머리 + 새 문장들)
        if merged and merged[-1][0] == q:
            merged[-1] = (q, f"{merged[-1][1]} {t}")
        else:
            merged.append((q, t))
    beats: list[Beat] = []
    for q, t in merged:
        for part in chunks(t):
            if q:
                bare = not beats                          # 맨 앞 비트가 소리 없음 = 줄만 띄우는 정리 줄
                lines = bare and any(d.startswith("bullet:") for d in do)      # 화면에 줄로 뜨는 글은 말풍선이 없다
                beats.append(Beat(say=part, do=do if bare else [], mute=True,
                                  min_seconds=0.9 if lines else glance(part)))
            else:
                beats.append(Beat(say=part, do=do, **kw) if not beats else Beat(say=part))
    return beats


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


# 목소리가 있는 수업에서 "N번 문장." 뒤에 머무는 최소 시간. 예전에는 영어를 훑어볼 시간(_reading, 2~4초)을
# 소리 없이 기다려서 문장마다 끊겨 들렸다 (2.0.0.dev20) — 영어 문장은 해석 · 포인트 설명 동안에도 화면에 그대로 있고,
# 타이핑도 이어진다.
OPEN_HOLD = 0.9


def _reading(en: str) -> float:
    """영어 문장이 타이핑되고 한 번 훑어볼 시간 (단어 수 기준)."""
    return round(max(2.0, 0.8 + 0.13 * len(en.split())), 2)


def _quiz_beats(quiz: Quiz, right: str, why: str, lead: str | None = None, no: int = 1,
                heard: set[str] | None = None) -> list[Beat]:
    """퀴즈 → (기다림 · 3·2·1) → 정답과 근거. no = 이 대본의 몇 번째 퀴즈인지 (말머리 돌려 쓰기).
    근거(why)를 앞에서 이미 읽었으면(heard) 정답만 소리로 말하고 근거는 자막으로만 보여 준다."""
    lead = lead or pick(QUIZ_LEAD, no)
    return [
        Beat(say=f"{lead} {quiz.ask}", do=["show:quiz", "mascot:think", "sfx:pop"]),
        Beat(say="", do=["count", "sfx:tick"], min_seconds=3.2),
        *_said(pick(ANSWER_HEAD, no, a=f"`{right}`"), why, ["answer", "mascot:happy", "sfx:ding"], heard),
    ]


def _recap_beats(lead: str, items: list[str]) -> list[Beat]:
    """정리 장면 — 첫 말만 소리로 읽고, 줄은 하나씩 '톡' 소리와 함께 떠오른다 (앞에서 다 설명한 것은 다시 읽지 않는다).
    마지막 줄은 조금 더 오래 머문다 (목록을 훑어볼 시간)."""
    beats = [Beat(say=lead, do=["show:title", "mascot:point"])]
    last = len(items) - 1
    beats += [Beat(say=t, do=[f"bullet:{i}", "sfx:pop"], min_seconds=1.8 if i == last else 0.9, mute=True)
              for i, t in enumerate(items)]
    return beats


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
    heard: set[str] = set()           # 앞에서 소리로 읽은 설명 — 같은 설명을 두 번 읽지 않는다 (variety.py)
    scenes = [_title(p.title, source_label(p.ref), f"오늘은 「{p.title}」 지문을 같이 정리해 볼게요.")]
    if p.summary:
        beats = _said("먼저 큰 그림부터 볼게요. 이 글의 요지는,", p.summary.gist, ["show:gist", "mascot:point"], heard)
        for i, (rng_label, desc) in enumerate(p.summary.flow):
            beats += _said(pick(FLOW_HEAD, i + 1, r=rng_label), desc, [f"bullet:{i}"], heard, silent_head=True)
        scenes.append(Scene(kind="summary", title="한눈에 보는 흐름", sub=p.ref, gist=p.summary.gist,
                            bullets=[f"{r} | {d}" for r, d in p.summary.flow], beats=beats))
    for s, (en, ko) in enumerate(p.sents, 1):
        sp = markup.spans(en)
        nums = [n for n in sorted(sp.tags, key=lambda n: sp.tags[n][0]) if 1 <= n <= len(p.points)]
        cards, beats = [], [Beat(say=pick(SENTENCE_OPEN, s, n=str(s)), do=["type:en"], min_seconds=_reading(sp.text),
                                 hold=OPEN_HOLD),
                            Beat(say=ko, do=["ko"])]
        for k, n in enumerate(nums, 1):
            pt = p.points[n - 1]
            tags, _ = point_tags(pt)
            cards.append(Card(label=" · ".join(tags), form=pt.form))
            head = pick(POINT_HEAD, n, heard, t=pt.target)
            beats += _said(head, pt.why, [f"mark:{k}", "mascot:point", "sfx:swish"], heard)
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
            made += 1
            scenes.append(Scene(kind="quiz", title="확인 퀴즈", sub=f"{p.ref} · {pt.s}번 문장", quiz=quiz,
                                beats=_quiz_beats(quiz, right, pt.why, no=made, heard=heard)))
    if p.points:
        bullets = [f"{pt.target} | {' · '.join(point_tags(pt)[0])}" for pt in p.points]
        beats = _recap_beats("오늘 본 출제 포인트를 정리해 볼게요.", [pt.target for pt in p.points])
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
    from ..ordering import order_key  # 고른 뒤에는 낮은 번호 지문부터, 지문 안에서는 문장 순서로
    picked.sort(key=lambda m: (order_key(pool[m.source]) if m.source in pool else (2,), m.s))
    scenes = [_title(f"{student} 보충 설명", f"놓친 포인트 {len(picked)}개",
                     f"{student}, 지난 수업에서 헷갈렸던 부분만 골라서 다시 볼게요.")]
    sources = []
    heard: set[str] = set()           # 앞에서 소리로 읽은 설명 (variety.py)
    announced: set[str] = set()       # 이미 안내한 놓친 유형 — 같은 안내를 퀴즈마다 되풀이하지 않는다
    for no, m in enumerate(picked, 1):
        p = pool.get(m.source)
        intro = INTRO.get(m.outcome, INTRO["missed"])
        if not (p and 1 <= m.s <= len(p.sents)):
            scenes.append(Scene(kind="summary", title=f"'{m.right}' 다시 보기", sub=m.source, gist=m.why,
                                beats=_said(f"`{m.right}`.", m.why, ["show:gist", "mascot:point"], heard)))
            continue
        sources.append(p.ref)
        rng = random.Random(f"{seed}:{student}:{m.source}:{m.s}:{m.right}")
        point, n = _find_point(p, m.s, m.right)
        got = _quiz_for(p, point, rng, tag_no=n) if point else None
        fresh = m.outcome not in announced              # 이 유형의 안내(intro)를 아직 안 했나
        announced.add(m.outcome)
        if got:
            quiz, right = got
            redo = pick(QUIZ_REDO, no)
            scenes.append(Scene(kind="quiz", title="다시 풀기", sub=f"{m.source} · {m.s}번 문장", quiz=quiz,
                                beats=_quiz_beats(quiz, right, m.why, lead=f"{intro} {redo}" if fresh else redo,
                                                  no=no, heard=heard)))
        text, ko = p.en_plain(m.s), p.sents[m.s - 1][1]
        loc = locate(p, point, n) if point else None
        a, b = (loc.start, loc.end) if loc else (text.find(m.right), text.find(m.right) + len(m.right))
        spans = [(a, b)] if a >= 0 else []
        cards = [Card(label=" · ".join(m.tags), form=point.form)] if point else []
        opener = intro if fresh and not got else pick(WHOLE_SENTENCE, no)
        beats = [Beat(say=opener, do=["type:en", "mascot:point"], min_seconds=max(2.2, _reading(text)), hold=OPEN_HOLD),
                 Beat(say=ko, do=["ko"])]
        if spans and got:
            beats.append(Beat(say=pick(REMEMBER, no, t=m.right), do=["mark:1", "sfx:swish"]))
        elif spans:
            beats += _said(pick(POINT_HEAD, no, heard, t=m.right), m.why, ["mark:1", "sfx:swish"], heard)
        scenes.append(Scene(kind="sentence", title=f"{m.s}번 문장", sub=m.source,
                            en=mark_text(text, spans), ko=ko, cards=cards, beats=beats))
    bullets = [f"{m.right} | {' · '.join(m.tags)}" for m in picked]
    beats = _recap_beats("오늘 다시 본 포인트, 한 번 더 체크해요.", [m.right for m in picked])
    scenes.append(Scene(kind="recap", title="오늘의 체크리스트", sub=student, bullets=bullets, beats=beats))
    scenes.append(_end("이제 이 포인트들은 확실히 잡았어요! 다음 수업에서 한 번 더 확인해 볼게요."))
    return Script(title=f"{student} 보충 설명", mode="review", student=student,
                  sources=sorted(set(sources)), scenes=scenes)
