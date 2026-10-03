"""변형 문제 생성기.

생성기는 지문 데이터만으로 문항을 만든다. 필요한 데이터가 모자라면 NotApplicable로
'무엇을 얼마나 더 작성하면 되는지'를 알려 준다 (Claude가 그 안내대로 데이터를 채운다).

    결정형(데이터만 있으면 자동)   grammar · vocab · grammar-abc · vocab-abc · order · insert · grammar-fix · arrange
    작성형(선지를 직접 작성)        blank · mc(주제·제목·요지·주장·일치·불일치) · summary · irrelevant

모든 선택은 시드 고정 난수로 한다 — 같은 시드면 같은 문항이 나온다 (배포본 재현).
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable
from dataclasses import dataclass

from .. import markup
from ..model import Passage
from ..tags import point_tags
from .locate import Located, candidates, passage_runs
from .model import CIRCLED, Paragraph, Question, Run, Solution

NextTarget = Callable[[], int]


class NotApplicable(Exception):
    def __init__(self, reason: str, hint: str = ""):
        super().__init__(reason)
        self.reason, self.hint = reason, hint


@dataclass(frozen=True)
class Generator:
    id: str
    label: str
    needs: str
    fn: Callable[[Passage, random.Random, NextTarget], list[Question]]


GENERATORS: dict[str, Generator] = {}


def generator(gid: str, label: str, needs: str):
    def deco(fn):
        GENERATORS[gid] = Generator(gid, label, needs, fn)
        return fn

    return deco


def _base(p: Passage, vtype: str, **kw) -> Question:
    return Question(vtype=vtype, type_label=GENERATORS[vtype].label, source=p.ref, source_title=p.title,
                    license=p.effective_license, foot=list(p.foot), **kw)


def _pick_spread(cands: list[Located], k: int, rng: random.Random) -> list[Located]:
    """k개 고르기 — 되도록 서로 다른 문장에서, 위치 순으로 정렬."""
    pool = cands[:]
    rng.shuffle(pool)
    chosen, used = [], set()
    for c in pool:
        if c.s not in used:
            chosen.append(c)
            used.add(c.s)
        if len(chosen) == k:
            break
    for c in pool:
        if len(chosen) == k:
            break
        if c not in chosen:
            chosen.append(c)
    return sorted(chosen, key=lambda x: x.key)


def _need(kind: str, have: int, need: int) -> NotApplicable:
    return NotApplicable(
        f"{kind} 포인트 {have}개 — {need}개 필요",
        f"variants.extra_points에 {kind} 포인트 {need - have}개 추가 "
        "(form 예: '… [ {정답} / 오답 ] …', 정답은 원문 그대로)")


def _all_sentences(p: Passage) -> list[int]:
    return list(range(1, len(p.sents) + 1))


def _pmeta(loc: Located) -> dict:
    """문항에 기록해 두는 포인트 정보 — 학생 기록을 포인트·어법 영역별로 모으는 데 쓴다."""
    tags, auto = point_tags(loc.point)
    return {"s": loc.s, "kind": loc.point.kind, "target": loc.point.target, "right": loc.right,
            "tags": tags, "auto_tags": auto, "why": loc.point.why}


# ---------------------------------------------------------------------------
# 밑줄 5지선다 — 어법상 틀린 것 / 문맥상 낱말의 쓰임이 적절하지 않은 것
# ---------------------------------------------------------------------------
def _underline(p: Passage, rng: random.Random, nxt: NextTarget, kind: str, vtype: str, stem: str) -> list[Question]:
    cands = candidates(p, {kind})
    if len(cands) < 5:
        raise _need(kind, len(cands), 5)
    chosen = _pick_spread(cands, 5, rng)
    k = nxt()
    wrong = rng.choice(chosen[k].wrongs)
    edits: dict[int, list] = {}
    for i, loc in enumerate(chosen):
        shown = wrong if i == k else loc.right
        edits.setdefault(loc.s, []).append((loc.start, loc.end, Run(kind="ul", text=shown, label=CIRCLED[i])))
    lines = []
    for i, loc in enumerate(chosen):
        if i == k:
            lines.append(f"{CIRCLED[i]} `{wrong}` → `{loc.right}` (틀림) — {loc.point.why}")
        else:
            lines.append(f"{CIRCLED[i]} `{loc.right}` (맞음) — {loc.point.why}")
    return [_base(p, vtype, stem=stem, body=passage_runs(p, _all_sentences(p), edits),
                  choice_style="inline", choices=list(CIRCLED), answer=k,
                  solution=Solution(answer_text=f"{CIRCLED[k]} `{wrong}` → `{chosen[k].right}`", lines=lines),
                  meta={"points": [_pmeta(c) for c in chosen]})]


@generator("grammar", "어법 · 밑줄", "어법 포인트 5개")
def grammar(p, rng, nxt):
    return _underline(p, rng, nxt, "어법", "grammar", "다음 글의 밑줄 친 부분 중, 어법상 <<틀린>> 것은?")


@generator("vocab", "어휘 · 밑줄", "어휘 포인트 5개")
def vocab(p, rng, nxt):
    return _underline(p, rng, nxt, "어휘", "vocab",
                      "다음 글의 밑줄 친 부분 중, 문맥상 낱말의 쓰임이 적절하지 <<않은>> 것은?")


# ---------------------------------------------------------------------------
# 네모 (A)(B)(C)
# ---------------------------------------------------------------------------
ABC = ("(A)", "(B)", "(C)")


def _abc(p: Passage, rng: random.Random, nxt: NextTarget, kind: str, vtype: str, stem: str) -> list[Question]:
    cands = candidates(p, {kind})
    if len(cands) < 3:
        raise _need(kind, len(cands), 3)
    chosen = _pick_spread(cands, 3, rng)
    k = nxt()
    # 정답 조합의 사전순 위치 r: 네모마다 정답이 왼쪽(0)/오른쪽(1). k번째 선지가 되려면 k ≤ r ≤ k+3
    r = rng.choice([x for x in range(8) if k <= x <= k + 3])
    boxes = []
    for i, loc in enumerate(chosen):
        w = rng.choice(loc.wrongs)
        boxes.append([loc.right, w] if not (r >> (2 - i)) & 1 else [w, loc.right])
    combos = [[boxes[i][(c >> (2 - i)) & 1] for i in range(3)] for c in range(8)]
    smaller = [c for c in range(8) if c < r]
    larger = [c for c in range(8) if c > r]
    pick = sorted(rng.sample(smaller, k) + rng.sample(larger, 4 - k) + [r])
    edits: dict[int, list] = {}
    for i, loc in enumerate(chosen):
        edits.setdefault(loc.s, []).append((loc.start, loc.end, Run(kind="box", label=ABC[i], options=boxes[i])))
    lines = [f"{ABC[i]} `{loc.right}` — {loc.point.why}" for i, loc in enumerate(chosen)]
    right = " – ".join(f"`{c.right}`" for c in chosen)
    return [_base(p, vtype, stem=stem, body=passage_runs(p, _all_sentences(p), edits),
                  choice_style="combo", combo_header=list(ABC), combos=[combos[c] for c in pick],
                  answer=pick.index(r), solution=Solution(answer_text=f"{CIRCLED[pick.index(r)]} {right}", lines=lines),
                  meta={"points": [_pmeta(c) for c in chosen]})]


@generator("grammar-abc", "어법 · 네모", "어법 포인트 3개")
def grammar_abc(p, rng, nxt):
    return _abc(p, rng, nxt, "어법", "grammar-abc",
                "(A), (B), (C)의 각 네모 안에서 어법에 맞는 표현으로 가장 적절한 것은?")


@generator("vocab-abc", "어휘 · 네모", "어휘 포인트 3개")
def vocab_abc(p, rng, nxt):
    return _abc(p, rng, nxt, "어휘", "vocab-abc",
                "(A), (B), (C)의 각 네모 안에서 문맥에 맞는 낱말로 가장 적절한 것은?")


# ---------------------------------------------------------------------------
# 글의 순서
# ---------------------------------------------------------------------------
ORDER_CHOICES = (("A", "C", "B"), ("B", "A", "C"), ("B", "C", "A"), ("C", "A", "B"), ("C", "B", "A"))
_CUE = re.compile(
    r"^(However|But|Yet|Still|Thus|Therefore|Hence|Instead|Also|Moreover|Furthermore|In addition|"
    r"For example|For instance|In contrast|On the other hand|As a result|In other words|In fact|"
    r"This|These|That|Those|Such|It|They|He|She|Then)\b")


def _order_split(p: Passage) -> tuple[tuple[int, int, int], bool, str]:
    n = len(p.sents)
    if p.variants.order:
        return p.variants.order.split, False, ""
    starts = sorted(p.para)
    if "순서" in p.type and len(starts) >= 3 and p.plabel:
        a, b, c = starts[:3]
        if 2 <= a < b < c <= n:
            return (a, b, c), False, "원래 문항의 (A)(B)(C) 구분 사용"
    if n < 4:
        raise NotApplicable(f"문장 {n}개 — 순서 문제는 4문장 이상 필요")
    intro = 1 if n < 7 else 2
    rest = n - intro
    sizes = [rest // 3 + (1 if i < rest % 3 else 0) for i in range(3)]
    cuts = [intro + 1, intro + 1 + sizes[0], intro + 1 + sizes[0] + sizes[1]]
    # 경계를 연결어로 시작하는 문장 쪽으로 한 칸까지 옮겨 본다
    for j in range(3):
        lo = (cuts[j - 1] + 1) if j else 2
        hi = (cuts[j + 1] - 1) if j < 2 else n
        for cand in (cuts[j], cuts[j] - 1, cuts[j] + 1):
            if lo <= cand <= hi and _CUE.match(p.en_plain(cand)):
                cuts[j] = cand
                break
    return (cuts[0], cuts[1], cuts[2]), True, "덩어리 경계를 자동으로 나눔 — 흐름이 자연스러운지 확인"


@generator("order", "글의 순서", "문장 4개 이상 (경계는 variants.order로 지정 권장)")
def order(p, rng, nxt):
    n = len(p.sents)
    (a, b, c), review, note = _order_split(p)
    chunks = [list(range(a, b)), list(range(b, c)), list(range(c, n + 1))]
    k = nxt()
    seq = ORDER_CHOICES[k]                       # 정답 순서로 읽은 표지 (예: C, A, B)
    by_label = {seq[i]: chunks[i] for i in range(3)}
    given = passage_runs(p, list(range(1, a)), use_para=False)
    body = []
    for lab in "ABC":
        para = passage_runs(p, by_label[lab], use_para=False, label=f"({lab})")
        body.append(Paragraph(label=f"({lab})", runs=[r for pp in para for r in pp.runs]))
    choices = [f"({x}) – ({y}) – ({z})" for x, y, z in ORDER_CHOICES]
    span = [f"({seq[i]}) {chunks[i][0]}~{chunks[i][-1]}번" for i in range(3)]
    lines = [f"정답 순서: {span[0]} 문장 → {span[1]} → {span[2]}"]
    for pt in p.points:
        if pt.kind == "흐름":
            lines.append(f"단서 — {pt.target}: {pt.why}")
    if p.summary:
        lines += [f"흐름 {r}: {d}" for r, d in p.summary.flow]
    meta = {"split": [a, b, c], "needs_review": review, "notes": [note] if note else []}
    return [_base(p, "order", stem="주어진 글 다음에 이어질 글의 순서로 가장 적절한 것은?",
                  given=given, body=body, choice_style="text", choices=choices, answer=k,
                  solution=Solution(answer_text=f"{CIRCLED[k]} {choices[k]}", lines=lines), meta=meta)]


# ---------------------------------------------------------------------------
# 문장 삽입
# ---------------------------------------------------------------------------
def _insert_choice(p: Passage, rng: random.Random) -> tuple[int, bool, str]:
    n = len(p.sents)
    if p.variants.insert:
        return p.variants.insert.s, False, ""
    if "삽입" in p.type:
        for s in range(2, n + 1):
            sp = markup.spans(p.en(s))
            if any(b - a >= len(sp.text.strip()) - 1 for a, b in sp.fixes):
                return s, False, "원래 문항의 주어진 문장 사용"
    cues = [s for s in range(3, n) if _CUE.match(p.en_plain(s))]
    if cues:
        return rng.choice(cues), True, "연결어로 시작하는 문장을 자동 선택 — 단서가 충분한지 확인"
    return (n + 1) // 2, True, "가운데 문장을 자동 선택 — 단서가 충분한지 확인"


@generator("insert", "문장 삽입", "문장 6개 이상 (뺄 문장은 variants.insert로 지정 권장)")
def insert(p, rng, nxt):
    n = len(p.sents)
    if n < 6:
        raise NotApplicable(f"문장 {n}개 — 삽입 문제는 6문장 이상 필요 (빼낸 뒤 위치 5곳)")
    s0, review, note = _insert_choice(p, rng)
    rest = [s for s in range(1, n + 1) if s != s0]
    gap0 = s0 - 2                                # 원래 자리: rest[gap0] 뒤
    k_target = nxt()
    w = min(max(gap0 - k_target, 0), len(rest) - 5)
    k = gap0 - w
    after = {rest[w + i]: [Run(kind="slot", label=CIRCLED[i])] for i in range(5)}
    given = passage_runs(p, [s0], use_para=False)
    body = passage_runs(p, rest, after=after)
    lines = [f"주어진 문장은 원문의 {s0}번째 문장 — {p.sents[s0 - 1][1]}"]
    if s0 - 1 >= 1:
        lines.append(f"앞 문장({s0 - 1}): {p.sents[s0 - 2][1]}")
    if s0 + 1 <= n:
        lines.append(f"뒤 문장({s0 + 1}): {p.sents[s0][1]}")
    for pt in p.points:
        if pt.kind == "흐름" and pt.s in (s0, s0 + 1):
            lines.append(f"단서 — {pt.target}: {pt.why}")
    meta = {"removed": s0, "needs_review": review, "notes": [note] if note else []}
    return [_base(p, "insert", stem="글의 흐름으로 보아, 주어진 문장이 들어가기에 가장 적절한 곳은?",
                  given=given, body=body, choice_style="inline", choices=list(CIRCLED), answer=k,
                  solution=Solution(answer_text=f"{CIRCLED[k]} ({s0 - 1}번 문장과 {s0 + 1}번 문장 사이)"
                                    if s0 < n else f"{CIRCLED[k]} (마지막 문장 뒤)", lines=lines), meta=meta)]


# ---------------------------------------------------------------------------
# 빈칸 추론 (작성형)
# ---------------------------------------------------------------------------
@generator("blank", "빈칸 추론", "variants.blank 작성 (정답 표현 + 오답 4개)")
def blank(p, rng, nxt):
    if not p.variants.blank:
        hint = 'variants.blank에 {"s": 문장 번호, "answer": "원문 표현", "distractors": [오답 4개], "why": "근거"} 추가'
        for s in range(1, len(p.sents) + 1):
            sp = markup.spans(p.en(s))
            if sp.fixes:
                a, b = sp.fixes[0]
                hint += f" — 후보: {s}번 문장 '{sp.text[a:b]}'"
                break
        raise NotApplicable("빈칸 작성 데이터 없음", hint)
    out = []
    for spec in p.variants.blank:
        text = p.en_plain(spec.s)
        i = text.find(spec.answer)
        if i < 0:
            raise NotApplicable(f"빈칸 정답 '{spec.answer}'이(가) {spec.s}번 문장에 없음")
        k = nxt()
        others = spec.distractors[:]
        rng.shuffle(others)
        choices = others[:k] + [spec.answer] + others[k:]
        edits = {spec.s: [(i, i + len(spec.answer), Run(kind="blank", text=spec.answer))]}
        lines = [x for x in (spec.why, f"빈칸 문장 해석: {p.sents[spec.s - 1][1]}") if x]
        out.append(_base(p, "blank", stem="다음 빈칸에 들어갈 말로 가장 적절한 것은?",
                         body=passage_runs(p, _all_sentences(p), edits), choice_style="text",
                         choices=choices, answer=k,
                         solution=Solution(answer_text=f"{CIRCLED[k]} `{spec.answer}`", lines=lines)))
    return out


# ---------------------------------------------------------------------------
# 서술형 — 어법상 틀린 부분 찾아 고치기
# ---------------------------------------------------------------------------
@generator("grammar-fix", "서술형 · 어법 고치기", "어법 포인트 2개 이상")
def grammar_fix(p, rng, nxt):
    cands = candidates(p, {"어법"})
    if len(cands) < 2:
        raise _need("어법", len(cands), 2)
    n = min(3, len(cands))
    chosen = _pick_spread(cands, n, rng)
    edits: dict[int, list] = {}
    pairs = []
    for loc in chosen:
        w = rng.choice(loc.wrongs)
        pairs.append((loc, w))
        edits.setdefault(loc.s, []).append((loc.start, loc.end, Run(kind="text", text=w)))
    lines = [f"({loc.s}번 문장) `{w}` → `{loc.right}` — {loc.point.why}" for loc, w in pairs]
    return [_base(p, "grammar-fix", stem=f"다음 글에서 어법상 <<틀린>> 부분을 {n}개 찾아 바르게 고쳐 쓰시오.",
                  body=passage_runs(p, _all_sentences(p), edits), choice_style="write", write_rows=n,
                  answer=None, solution=Solution(answer_text=" · ".join(f"`{w}` → `{loc.right}`" for loc, w in pairs),
                                                 lines=lines),
                  meta={"points": [_pmeta(c) for c in chosen]})]


# ---------------------------------------------------------------------------
# 작성형 객관식 — 주제·제목·요지·주장·내용 일치/불일치
# ---------------------------------------------------------------------------
MC_STEMS = {
    "주제": "다음 글의 주제로 가장 적절한 것은?",
    "제목": "다음 글의 제목으로 가장 적절한 것은?",
    "요지": "다음 글의 요지로 가장 적절한 것은?",
    "주장": "다음 글에서 필자가 주장하는 바로 가장 적절한 것은?",
    "일치": "다음 글의 내용과 일치하는 것은?",
    "불일치": "다음 글의 내용과 일치하지 <<않는>> 것은?",
}
MC_LABELS = {"주제": "주제", "제목": "제목", "요지": "요지", "주장": "주장",
             "일치": "내용 일치", "불일치": "내용 불일치"}
_HANGUL = re.compile(r"[가-힣]")


def _en(s: str) -> str:
    """해설 줄에서 영어 선지는 `백틱`으로 감싸 영문 글꼴로."""
    return s if _HANGUL.search(s) else f"`{s}`"


@generator("mc", "작성형 객관식", "variants.mc 작성 (주제·제목·요지·주장·일치·불일치, 선지 5개)")
def mc(p, rng, nxt):
    if not p.variants.mc:
        raise NotApplicable("작성형 객관식 데이터 없음",
                            'variants.mc에 {"kind": "주제", "choices": [선지 5개], "answer": 정답 위치(0부터), '
                            '"why": "근거"} 추가 — kind: 주제·제목·요지·주장·일치·불일치')
    out = []
    for spec in p.variants.mc:
        right = spec.choices[spec.answer]
        others = [c for i, c in enumerate(spec.choices) if i != spec.answer]
        rng.shuffle(others)
        k = nxt()
        choices = others[:k] + [right] + others[k:]
        lines = [x for x in (spec.why,) if x]
        if p.summary and spec.kind in ("주제", "제목", "요지", "주장"):
            lines.append(f"요지: {p.summary.gist}")
        q = _base(p, "mc", stem=MC_STEMS[spec.kind], body=passage_runs(p, _all_sentences(p)),
                  choice_style="text", choices=choices, answer=k,
                  solution=Solution(answer_text=f"{CIRCLED[k]} {_en(right)}", lines=lines),
                  meta={"kind": spec.kind})
        q.type_label = MC_LABELS[spec.kind]
        out.append(q)
    return out


# ---------------------------------------------------------------------------
# 요약문 완성 (A)(B)
# ---------------------------------------------------------------------------
@generator("summary", "요약문 완성", "variants.summary 작성 (요약문 + 정답 쌍 + 오답 쌍 4개)")
def summary(p, rng, nxt):
    spec = p.variants.summary
    if spec is None:
        raise NotApplicable("요약문 데이터 없음",
                            'variants.summary에 {"sentence": "… (A) … (B) …", "answer": ["A 정답", "B 정답"], '
                            '"distractors": [[A, B] 4쌍], "why": "근거"} 추가')
    if spec.sentence.count("(A)") != 1 or spec.sentence.count("(B)") != 1:
        raise NotApplicable("요약문에 (A)와 (B)가 한 번씩 있어야 함")
    k = nxt()
    others = [list(d) for d in spec.distractors]
    rng.shuffle(others)
    rows = others[:k] + [list(spec.answer)] + others[k:]
    runs = [Run(kind="blank", label=part) if part in ("(A)", "(B)") else Run(kind="text", text=part)
            for part in re.split(r"(\(A\)|\(B\))", spec.sentence) if part]
    a, b = spec.answer
    filled = spec.sentence.replace("(A)", f"[{a}]").replace("(B)", f"[{b}]")
    lines = [x for x in (spec.why, f"완성된 요약문: `{filled}`") if x]
    return [_base(p, "summary",
                  stem="다음 글의 내용을 한 문장으로 요약하고자 한다. 빈칸 (A), (B)에 들어갈 말로 가장 적절한 것은?",
                  body=passage_runs(p, _all_sentences(p)), after=[Paragraph(runs=runs)],
                  choice_style="combo", combo_header=["(A)", "(B)"], combos=rows, answer=k,
                  solution=Solution(answer_text=f"{CIRCLED[k]} `{a}` – `{b}`", lines=lines))]


# ---------------------------------------------------------------------------
# 무관한 문장
# ---------------------------------------------------------------------------
@generator("irrelevant", "무관한 문장", "variants.irrelevant 작성 (끼울 위치 + 흐름과 무관한 문장)")
def irrelevant(p, rng, nxt):
    spec = p.variants.irrelevant
    if spec is None:
        raise NotApplicable("무관한 문장 데이터 없음",
                            'variants.irrelevant에 {"after": 문장 번호, "sentence": "흐름과 무관한 문장", '
                            '"why": "근거"} 추가')
    n = len(p.sents)
    if n < 5:
        raise NotApplicable(f"문장 {n}개 — 무관한 문장 문제는 5문장 이상 필요")
    if not 1 <= spec.after <= n:
        raise NotApplicable(f"after {spec.after}가 문장 범위(1~{n}) 밖")
    texts = [p.en_plain(s) for s in range(1, n + 1)]
    texts.insert(spec.after, spec.sentence)
    ins, total = spec.after, n + 1               # 끼운 문장의 위치(0부터), 전체 문장 수
    k_target = nxt()
    w = min(max(ins - k_target, 1), total - 5)   # 첫 문장에는 번호를 붙이지 않는다
    k = ins - w
    runs: list[Run] = []
    for i, t in enumerate(texts):
        if runs:
            runs.append(Run(kind="text", text=" "))
        runs.append(Run(kind="num", label=CIRCLED[i - w], text=t) if w <= i < w + 5 else Run(kind="text", text=t))
    lines = [x for x in (spec.why, f"끼운 문장: `{spec.sentence}`") if x]
    if p.summary:
        lines.append(f"글의 요지: {p.summary.gist}")
    return [_base(p, "irrelevant", stem="다음 글에서 전체 흐름과 관계 <<없는>> 문장은?",
                  body=[Paragraph(runs=runs)], choice_style="inline", choices=list(CIRCLED), answer=k,
                  solution=Solution(answer_text=CIRCLED[k], lines=lines), meta={"after": spec.after})]


# ---------------------------------------------------------------------------
# 서술형 — 배열 영작
# ---------------------------------------------------------------------------
def _arrange_words(sentence: str) -> tuple[list[str], str]:
    """문장을 배열할 단어들과 끝 문장부호로 나눈다. 첫 단어는 소문자로 (I 제외)."""
    words = sentence.split()
    end = ""
    if words and words[-1][-1:] in ".?!":
        end = words[-1][-1]
        words[-1] = words[-1][:-1]
    if words and words[0] != "I" and words[0][1:].islower():
        words[0] = words[0][0].lower() + words[0][1:]
    return words, end


@generator("arrange", "서술형 · 배열 영작", "6~20단어 문장 (variants.arrange로 지정 권장)")
def arrange(p, rng, nxt):
    n = len(p.sents)
    if p.variants.arrange:
        targets = [(a.s, a.ko, False) for a in p.variants.arrange]
    else:
        cands = [s for s in range(2, n + 1) if 8 <= len(p.en_plain(s).split()) <= 16]
        if not cands:
            raise NotApplicable("8~16단어 문장이 없음", 'variants.arrange에 {"s": 문장 번호} 추가')
        targets = [(rng.choice(cands), "", True)]
    out = []
    for s, ko, review in targets:
        if not 1 <= s <= n:
            raise NotApplicable(f"arrange 문장 번호 {s}가 범위 밖")
        sentence = p.en_plain(s)
        words, _end = _arrange_words(sentence)
        if not 6 <= len(words) <= 20:
            raise NotApplicable(f"{s}번 문장 {len(words)}단어 — 배열 영작은 6~20단어")
        shuffled = words[:]
        for _ in range(20):
            rng.shuffle(shuffled)
            if shuffled != words:
                break
        ko = ko or p.sents[s - 1][1]
        gap = Run(kind="blank", label="(가)", width=70)
        body = passage_runs(p, _all_sentences(p), edits={s: [(0, len(sentence), gap)]})
        after = [Paragraph(label="우리말", runs=[Run(kind="text", text=ko)]),
                 Paragraph(label="단어", runs=[Run(kind="text", text=" / ".join(shuffled))])]
        lines = [f"해석: {ko}"]
        for pt in p.all_points():
            if pt.s == s:
                lines.append(f"함께 볼 포인트 — {pt.target}: {pt.why}")
        notes = ["배열할 문장을 자동 선택 — 핵심 구문이 들어 있는지 확인"] if review else []
        meta = {"s": s, "needs_review": review, "notes": notes}
        out.append(_base(p, "arrange",
                         stem="(가)에 들어갈 문장을 우리말 뜻에 맞게, 주어진 단어를 모두 한 번씩 써서 배열하시오.",
                         body=body, after=after, choice_style="write", write_rows=2, answer=None,
                         solution=Solution(answer_text=f"`{sentence}`", lines=lines), meta=meta))
    return out
