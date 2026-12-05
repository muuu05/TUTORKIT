"""서버에서 만들기 — 폰에서 올린 지문으로 수업 페이지(목소리 포함) · 변형 숙제를 만든다 (Flask 없이도 부를 수 있게).

PC의 `tutorkit video anim … --play --bank` · `tutorkit variant … --bank`와 같은 일을 하되,
- 브라우저(Playwright) 화면 넘침 검사는 하지 않는다 — 서버에 Chromium을 두지 않으려고. 대신 폰 미리보기(★)로
  확인하고, 수업 페이지는 선택지가 작거나 카드가 넘치면 스스로 큰 버튼 덮개를 띄운다 (player.js markTiny).
- 목소리는 서버 저장소의 설정(voices.json)과 ElevenLabs 키(서버 비밀값 ELEVENLABS_API_KEY)로. 받은 소리는
  저장소/voice_cache/지문이름에 두어 다시 만들 때 다시 사지 않는다. 키가 없거나 실패하면 자막 + 효과음으로
  만들고 알린다.
- 문항 세트는 저장소/bank/sets에 (세트 ID) — 리포트와 PC의 `tutorkit web sync`가 쓴다.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from .. import bank as B
from ..io import DataError, Loaded, parse_passage_text
from ..rules import Context, Report, Scope, Severity, run

Progress = Callable[[str], None]

# 서술형(쓰는 답) 유형 — 온라인 숙제에는 못 넣어서 폰 화면에서 빼고 보여 준다 (PDF로).
# test_studio가 생성기 결과(choice_style == "write")와 맞는지 확인한다.
WRITE_TYPES = ("grammar-fix", "arrange")


class BuildError(ValueError):
    """만들 수 없음 — 폰 화면에 그대로 보여 줄 한국어 안내."""


def bank_dir(data: str | Path) -> Path:
    return Path(data) / "bank"


def cache_dir(data: str | Path, name: str) -> Path:
    return Path(data) / "voice_cache" / B.slug(name)


def _v(v) -> dict:
    return {"rule": v.rule, "severity": v.severity.value, "title": v.title, "where": v.where,
            "message": v.message, "hint": v.hint}


# ---------------------------------------------------------------------------
# 지문
# ---------------------------------------------------------------------------
def read_passage(text: str, name: str) -> Loaded:
    """올린 JSON 글 → Loaded. 형식이 틀리면 BuildError (어디가 틀렸는지)."""
    try:
        return parse_passage_text(text, name)
    except DataError as e:
        raise BuildError("\n".join(e.problems)) from e


def check(L: Loaded, sources: dict[str, str] | None = None) -> list[dict]:
    """지문 검사 — PC의 `tutorkit check`와 같은 규칙. sources(PDF에서 뽑은 원문 · 해석)가 있으면 원문 대조
    (S201 영어 · S202 해석)까지 — 모의고사에서 가져온 지문은 서버가 원본을 지문과 함께 둔다."""
    p = L.passage
    ctx = Context(profile="personal", sources=sources or None)
    vs = run(Scope.PASSAGE, L, ctx, where=p.ref, ignore=p.rules_ignore) + run(Scope.PASSAGES, [L], ctx)
    if sources:
        vs += run(Scope.SOURCE, L, ctx, where=p.ref, ignore=p.rules_ignore)
    return [_v(v) for v in vs]


def has_anim(L: Loaded) -> bool:
    a = L.passage.anim
    return bool(a and (a.panels or a.shots))


def script_of(L: Loaded):
    """스토리보드가 있으면 내용 애니메이션, 없으면 지문 해설 (PC의 web assign 지문.json과 같은 선택)."""
    from ..video.anim import anim_script
    from ..video.script import passage_script

    return anim_script(L.passage) if has_anim(L) else passage_script(L.passage)


def estimate_chars(script, voices) -> int:
    """목소리로 보낼 글자 수 (대략) — 만들기 전에 비용을 보여 주려고.
    이미 받은 소리는 다시 사지 않으니 실제로는 더 적을 수 있다."""
    from ..video.speech import segments

    lex = voices.lex() if voices is not None else None
    n = 0
    for sc in script.scenes:
        for b in sc.beats:
            if b.say and not b.mute:                  # 소리 없는 줄은 사지 않는다
                n += len(" ".join(t for _, t in segments(b.spoken or b.say, lex)))
                n += len(b.tone) + 3 if b.tone else 0
    return n


# ---------------------------------------------------------------------------
# 수업 페이지
# ---------------------------------------------------------------------------
def build_lesson(L: Loaded, data: str | Path, name: str, *, voice: str = "auto", seed: int = 1,
                 date: str | None = None, progress: Progress | None = None) -> dict:
    """지문 → 누르는 수업 페이지 HTML + 문항 세트(은행에 저장) + 만든 정보.

    → {"title", "qset": QuestionSet(set_id 포함), "page": HTML, "info": {...}}
    """
    from ..rules.video import VideoCheck
    from ..video.buildinfo import build_params
    from ..video.lesson import script_questions
    from ..video.render import build_html, voice_data_uri
    from ..video.timeline import build
    from ..video.voice import make_voice
    from ..video.voices import load_settings

    data = Path(data)
    say = progress or (lambda _msg: None)
    try:
        vs = load_settings(data)
    except ValueError as e:
        raise BuildError(f"서버의 목소리 설정을 읽지 못했어요: {e}") from e
    say("대본 만드는 중")
    script = script_of(L)
    notes: list[str] = []
    v = make_voice(voice, folder=cache_dir(data, name), voices=vs)
    if getattr(v, "note", ""):
        notes.append(v.note)
    total = sum(1 for sc in script.scenes for b in sc.beats if b.say and not b.mute)
    if v.name != "silent":
        orig, done = v.audio_for, [0]

        def counted(*a, **kw):
            path = orig(*a, **kw)
            done[0] += 1
            say(f"목소리 {done[0]}/{total}")
            return path

        v.audio_for = counted
    try:
        tl = build(script, v)
    except Exception as e:  # noqa: BLE001 — 인터넷 · 크레딧 · 키 등 실패 종류가 여러 가지
        if voice != "auto":
            raise BuildError(f"목소리를 만들지 못했어요: {e}") from e
        notes.append(f"목소리를 만들지 못해 자막 + 효과음으로 만들었어요 ({str(e)[:160]})")
        v = make_voice("silent")
        tl = build(script, v)
    say("검사하는 중")
    rep = Report(run(Scope.VIDEO, VideoCheck(script, tl, None, v.name), Context(profile="personal"), where=name))
    if not rep.ok:
        raise BuildError("대본 검사에서 오류가 났어요:\n" + "\n".join(x.line() for x in rep.errors))
    qset = script_questions(script, name, seed)
    set_id = ""
    if qset.questions:
        set_id, _, _ = B.save_set(qset, bank_dir(data), date)
        qset = B.load_set(bank_dir(data), set_id)
    meta: dict = {"lesson": name, "build": build_params(script, tl, v, vs)}   # 만든 설정 (학습 분석 DB에 기록)
    if set_id:
        meta["set_id"] = set_id
    lic = ""
    if tl.voiced:
        say("소리 넣는 중")
        try:
            meta["voice"] = voice_data_uri(tl)
        except RuntimeError as e:
            notes.append(f"목소리를 페이지에 넣지 못했어요 ({e}) — 자막 + 효과음으로")
        if v.name == "elevenlabs":
            lic = v.license()
            if lic in ("free", "unknown") and "voice" in meta:
                meta["voiceLicense"] = lic
    say("페이지 만드는 중")
    html = build_html(script, tl, 30, interactive=True, meta=meta)
    info = {"voice": v.name, "voiced": tl.voiced, "seconds": round(tl.total, 1), "scenes": len(script.scenes),
            "questions": len(qset.questions), "notes": notes, "warnings": [_v(x) for x in rep.warnings],
            "license": lic, "kb": round(len(html.encode("utf-8")) / 1024)}
    if v.name == "elevenlabs":
        info.update(cast=v.describe(), cost=v.cost_line(), sent=v.sent, renewed=v.renewed)
    return {"title": script.title or name, "qset": qset, "page": html, "info": info}


# ---------------------------------------------------------------------------
# 변형 숙제
# ---------------------------------------------------------------------------
def homework_types(L: Loaded) -> list[dict]:
    """이 지문으로 만들 수 있는 변형 유형 — 폰의 고르기 칸 (못 만드는 유형은 까닭과 함께)."""
    import random

    from ..variants import GENERATORS, NotApplicable

    out = []
    for gid, g in GENERATORS.items():
        try:
            made = g.fn(L.passage, random.Random(0), lambda: 0)
            write = all(q.choice_style == "write" or q.answer is None for q in made) if made else False
            out.append({"id": gid, "label": g.label, "ok": bool(made) and not write,
                        "why": "서술형 — 온라인 숙제에서는 빠져요 (PDF로)" if write else ""})
        except NotApplicable as e:
            out.append({"id": gid, "label": g.label, "ok": False, "why": e.reason})
        except Exception as e:  # noqa: BLE001 — 생성기 하나가 실패해도 목록은 보여 준다
            out.append({"id": gid, "label": g.label, "ok": False, "why": str(e)[:80]})
    return out


def build_homework(loaded: list[Loaded], types: list[str], data: str | Path, name: str, *, seed: int = 1,
                   date: str | None = None) -> dict:
    """지문(들) → 선택형 변형 숙제 (서술형은 뺌) + 문항 세트(은행에 저장).

    → {"title", "qset", "info": {"skipped": [...], "dropped": n, "warnings": [...]}}
    """
    from ..variants import build_set

    if not types:
        raise BuildError("유형을 하나 이상 골라 주세요")
    try:
        qset = build_set([L.passage for L in loaded], types, seed, name)
    except ValueError as e:
        raise BuildError(str(e)) from e
    return _finish(qset, data, name, date)


def build_practice(picks: list, data: str | Path, name: str, *, seed: int = 1, date: str | None = None) -> dict:
    """(지문, 생성기) 짝 → 기출 경향 연습 숙제 (web/trends.practice). 검사 · 저장은 변형 숙제와 같다."""
    from ..variants import build_picks

    try:
        qset = build_picks([(p, g) for p, g in picks], seed, name)
    except ValueError as e:
        raise BuildError(str(e)) from e
    return _finish(qset, data, name, date)


def drop_bad_questions(questions: list, ignore: set[str] | frozenset = frozenset()) -> tuple[list, list[tuple]]:
    """문항 하나씩 검사해 오류 난 문항만 뺀다 — (남은 문항, [(문항, 까닭)]). AI가 만든 묶음에서 한 문항 때문에
    전체 초안이 사라지지 않게 (dev53, 2026-12-05: 요약문 (B)(A) 한 문항 때문에 80문항 묶음이 실패)."""
    ctx = Context(profile="personal", doc_kind="variants", ignore=set(ignore))
    keep, bad = [], []
    for q in questions:
        rep = Report()
        rep.extend(run(Scope.QUESTION, q, ctx, where=f"{q.no}번 ({q.source})"))
        if rep.ok:
            keep.append(q)
        else:
            bad.append((q, " / ".join(x.line() for x in rep.errors)[:300]))
    return keep, bad


def _finish(qset, data: str | Path, name: str, date: str | None, ignore: set[str] | frozenset = frozenset()) -> dict:
    from .service import objective_only

    skipped = [{"source": s.source, "vtype": s.vtype, "reason": s.reason, "hint": s.hint} for s in qset.skipped]
    qset, dropped = objective_only(qset)
    if not qset.questions:
        why = " · ".join(f"[{s['vtype']}] {s['reason']}" for s in skipped[:4])
        raise BuildError("선택형 문항을 하나도 만들지 못했어요" + (f" — {why}" if why else ""))
    ctx = Context(profile="personal", doc_kind="variants", ignore=set(ignore))
    rep = Report()
    for q in qset.questions:
        rep.extend(run(Scope.QUESTION, q, ctx, where=f"{q.no}번 ({q.source})"))
    rep.extend(run(Scope.QUESTIONS, qset.questions, ctx))
    if not rep.ok:
        raise BuildError("문항 검사에서 오류가 났어요:\n" + "\n".join(x.line() for x in rep.errors))
    set_id, _, _ = B.save_set(qset, bank_dir(data), date)
    qset = B.load_set(bank_dir(data), set_id)
    info = {"skipped": skipped, "dropped": dropped, "questions": len(qset.questions),
            "warnings": [_v(x) for x in rep.violations if x.severity != Severity.INFO]}
    return {"title": name, "qset": qset, "info": info}


def finish_set(qset, data: str | Path, name: str, date: str | None = None, *,
               ignore: set[str] | frozenset = frozenset()) -> dict:
    """다른 곳(단원 워크북 등)에서 만든 세트 → 숙제 초안 결과 (검사 · 문항 은행 저장은 변형 숙제와 같음)."""
    return _finish(qset, data, name, date, ignore)


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
