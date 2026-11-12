"""지문 내용 애니메이션 대본 — 스토리보드(지문 JSON의 anim) → 장면·비트.

    anim_script(지문)
        제목 → (개념 그림 또는 이야기 장면 + 질문 카드) … → 한눈에 다시 보기 → 마지막 질문 → 마무리

내레이션은 해설지 해석(문장마다)과 흐름 설명(summary.flow) 그대로다.
그림 속 글(카드·꼬리표·말풍선)과 질문은 스토리보드에서 온다 — 스토리보드는 지문 내용만으로 쓰고 선생님이 확인한다 (★).
"""

from __future__ import annotations

import re

from .. import markup
from ..model import AnimAsk, Passage, sentence_range, source_label
from ..variants.generators import MC_STEMS
from ..variants.model import CIRCLED
from .model import Ask, Beat, Scene, Script
from .script import _end, _reading, _said, _title
from .variety import ANSWER_HEAD, FLOW_HEAD, FLOW_LEAD, pick

STEPS = {"contrast": 3, "process": 3, "compare": 3, "claim": 3, "example": 2}
ASK_LABEL = {"예측": "예측 질문", "확인": "확인 질문", "추론": "생각해 볼 질문"}
_ASCII = re.compile(r"^[\x20-\x7E→]+$")


def panel_steps(panel: dict) -> int:
    """그림 종류별 단계 수 (chain은 칸 수)."""
    return len(panel.get("nodes", [])) if panel["type"] == "chain" else STEPS[panel["type"]]


def distribute(total: int, n: int, given: list[int] | None = None) -> list[int]:
    """그림 단계 total개를 문장 n개에 나눈다 (given이 맞으면 그대로)."""
    if given and len(given) == n and sum(given) == total:
        return list(given)
    return [((i + 1) * total) // n - (i * total) // n for i in range(n)]


def _opt(text: str) -> str:
    return f"`{text}`" if _ASCII.match(text) else text


def ask_beats(ask: AnimAsk | Ask, no: int = 1, heard: set[str] | None = None) -> list[Beat]:
    """질문 → (기다림 · 3·2·1) → 정답과 근거. no = 대본의 몇 번째 질문인지 (말머리 돌려 쓰기),
    heard = 앞에서 이미 소리로 읽은 문장 (근거를 이미 읽었으면 자막으로만)."""
    label = ASK_LABEL.get(ask.kind, "질문")
    right = f"{CIRCLED[ask.answer]} {_opt(ask.options[ask.answer])}"
    return [
        Beat(say=f"{label}! {ask.q}", do=["ask", "mascot:think", "sfx:pop"], min_seconds=2.4),
        Beat(say="", do=["count", "sfx:tick"], min_seconds=3.2),
        *_said(pick(ANSWER_HEAD, no, a=right), ask.why, ["answer", "mascot:answer", "sfx:ding"], heard),
    ]


def _to_ask(a: AnimAsk) -> Ask:
    return Ask(q=a.q, options=list(a.options), answer=a.answer, why=a.why, kind=a.kind)


def _flow_for(p: Passage, ranges: list[str]) -> dict[int, str]:
    """흐름 설명을 붙일 장면: 흐름 범위의 끝 문장에서 끝나는 장면 (장면 번호 → 설명)."""
    out: dict[int, str] = {}
    if not p.summary:
        return out
    spans = [sentence_range(r) for r in ranges]
    for rng, desc in p.summary.flow:
        try:
            lo, hi = sentence_range(rng)[0], sentence_range(rng)[-1]
        except ValueError:
            continue
        for i, sp in enumerate(spans):
            if sp[-1] == hi and sp[0] >= lo:
                out[i] = desc
                break
    return out


def _plain(en: str) -> str:
    return markup.plain(en)


def say_in(say: str, text: str) -> bool:
    """대사가 원문에 그대로 있는지 — 끝의 문장 부호만 달라도 된다 ("perfect," he said → 말풍선 "perfect.")."""
    core = say.strip().rstrip(".,!?;:")
    return bool(core) and core in text


def _scene_beats(p: Passage, rng: list[int], ask: AnimAsk | None, per_sentence, ask_no: int = 1,
                 heard: set[str] | None = None) -> list[Beat]:
    """문장마다 비트(해석 내레이션 + 영어 띠 + 그림 동작), 질문은 ask.after 자리에.

    per_sentence(i, s) → (동작, 최소 초, 앞 비트들) — 앞 비트 = 그 문장의 인물 대사 (내레이션 전에 인물 목소리로).
    """
    at = len(rng) if ask is None or ask.after is None else min(ask.after, len(rng))
    beats: list[Beat] = []
    for i, s in enumerate(rng):
        if ask is not None and at == i:
            beats += ask_beats(ask, ask_no, heard)
        en, ko = p.sents[s - 1]
        do, extra, pre = per_sentence(i, s)
        beats += pre
        beats.append(Beat(say=ko, do=[f"en:{i + 1}", *do], min_seconds=max(_reading(_plain(en)), extra)))
    if ask is not None and at == len(rng):
        beats += ask_beats(ask, ask_no, heard)
    return beats


def concept_scene(p: Passage, panel, flow: str = "", ask_no: int = 1, flow_no: int = 1,
                  heard: set[str] | None = None) -> Scene:
    data = panel.model_dump(by_alias=True, mode="json")
    rng = sentence_range(panel.s)
    per = distribute(panel_steps(data), len(rng), panel.steps)
    starts = [sum(per[:i]) for i in range(len(rng))]

    def actions(i: int, s: int):
        do = [f"step:{starts[i] + k}" for k in range(per[i])]
        if i == 0:
            do.append("mascot:point")
        return do, 1.2 + 0.8 * per[i], []

    beats = _scene_beats(p, rng, panel.ask, actions, ask_no, heard)
    if flow:
        beats += _said(pick(FLOW_LEAD, flow_no), flow, ["mascot:point"], heard)
    return Scene(kind="concept", title=panel.title or f"{panel.s}번 문장", sub=f"{p.ref} · {panel.s}번 문장",
                 sents=[(_plain(p.sents[s - 1][0]), p.sents[s - 1][1]) for s in rng], panel=data,
                 ask=_to_ask(panel.ask) if panel.ask else None, beats=beats)


def shot_scene(p: Passage, cast: dict, shot, flow: str = "", ask_no: int = 1, flow_no: int = 1,
               heard: set[str] | None = None) -> Scene:
    data = shot.model_dump(by_alias=True, mode="json")
    data["cast"] = {a.id: cast[a.id].model_dump(mode="json") for a in shot.actors if a.id in cast}
    rng = sentence_range(shot.s)
    said = {a.id: next((s for s in rng if say_in(a.say, _plain(p.sents[s - 1][0]))), rng[0])
            for a in shot.actors if a.say}

    lines = {a.id: a.say.replace("`", "").strip() for a in shot.actors if a.say}
    tones = {a.id: a.tone for a in shot.actors}

    def actions(i: int, s: int):
        # 대사가 있는 문장: 먼저 인물이 자기 목소리로 영어 대사를 말하고(말풍선), 이어서 해설이 해석을 읽는다
        pre = [Beat(say=f"`{lines[aid]}`", do=[f"en:{i + 1}", f"say:{aid}"], speaker=aid, tone=tones.get(aid, ""),
                    min_seconds=_reading(lines[aid]))
               for aid, at in said.items() if at == s and lines.get(aid)]
        do = [f"face:{a.id}" for a in shot.actors if a.to and (a.change or rng[-1]) == s]
        if i == 0:
            do.append("mascot:point")
        return do, 1.6, pre

    beats = _scene_beats(p, rng, shot.ask, actions, ask_no, heard)
    if flow:
        beats += _said(pick(FLOW_LEAD, flow_no), flow, ["mascot:point"], heard)
    return Scene(kind="shot", title=shot.title or f"{shot.s}번 문장", sub=f"{p.ref} · {shot.s}번 문장",
                 sents=[(_plain(p.sents[s - 1][0]), p.sents[s - 1][1]) for s in rng], shot=data,
                 ask=_to_ask(shot.ask) if shot.ask else None, beats=beats)


def _final_ask(p: Passage) -> Ask | None:
    a = p.anim.final if p.anim else None
    if a:
        return _to_ask(a)
    if p.variants.mc:
        mc = p.variants.mc[0]
        return Ask(q=MC_STEMS[mc.kind].replace("다음 ", ""), options=list(mc.choices), answer=mc.answer, why=mc.why,
                   kind="확인")
    return None


def anim_script(p: Passage) -> Script:
    """지문 내용 애니메이션 대본. 지문에 anim(스토리보드)이 없으면 ValueError."""
    if p.anim is None or not (p.anim.panels or p.anim.shots):
        raise ValueError(f"{p.ref}: 스토리보드(anim)가 없음 — docs/VIDEO.md의 '지문 내용 애니메이션' 참고")
    a = p.anim
    scenes = [_title(p.title, source_label(p.ref), f"오늘은 「{p.title}」 지문의 내용을 그림으로 따라가 볼게요.")]
    items = a.panels if a.kind == "concept" else a.shots
    flows = _flow_for(p, [x.s for x in items])
    cast = {c.id: c for c in a.cast}
    heard: set[str] = set()           # 앞에서 소리로 읽은 설명 — 같은 설명을 두 번 읽지 않는다 (variety.py)
    asks = flows_n = 0                # 지금까지 나온 질문 · 흐름 설명 수 (말머리 돌려 쓰기)
    for i, item in enumerate(items):
        flow = flows.get(i, "")
        asks += item.ask is not None
        flows_n += bool(flow)
        if a.kind == "concept":
            scenes.append(concept_scene(p, item, flow, asks, flows_n, heard))
        else:
            scenes.append(shot_scene(p, cast, item, flow, asks, flows_n, heard))
    if p.summary:
        beats = _said("한눈에 다시 볼게요. 이 글의 요지는,", p.summary.gist, ["show:gist", "mascot:point"], heard)
        for i, (r, desc) in enumerate(p.summary.flow):
            beats += _said(pick(FLOW_HEAD, i + 1, r=r), desc, [f"bullet:{i}"], heard, silent_head=True)
        scenes.append(Scene(kind="summary", title="한눈에 다시 보기", sub=p.ref, gist=p.summary.gist,
                            bullets=[f"{r} | {d}" for r, d in p.summary.flow], beats=beats))
    final = _final_ask(p)
    if final:
        scenes.append(Scene(kind="ask", title="마지막 질문", sub=p.ref, ask=final,
                            beats=ask_beats(final, asks + 1, heard)))
    scenes.append(_end("끝까지 함께 했어요! 그림으로 본 흐름을 떠올리며 지문을 한 번 더 읽어 보세요."))
    return Script(title=f"{p.title} — 내용 애니메이션", mode="anim", sources=[p.ref], scenes=scenes)
