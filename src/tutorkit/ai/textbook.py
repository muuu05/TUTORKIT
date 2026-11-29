"""교과서 지문 → 단원 데이터 (Claude API) — 두 단계 (2.0.0.dev24, 선생님: 교과서 사진/PDF 올리기).

    read_text(client, model, files, label)   사진 · PDF → 섹션(문단)별 영어 문장 [· 인쇄된 해석]  — 글자 그대로 옮기기
    write_unit(client, model, draft, …)       본문이 든 초안 → 풀이까지 쓴 단원 JSON — 검사 오류가 나면 고쳐 쓰게 한다

원칙
  * 영어 본문 · 해석은 **글자 그대로** (CLAUDE.md 4번) — 고치거나 다듬거나 지어내지 않는다.
    해석은 교과서 · 자습서에 인쇄된 것만, 안 보이면 빈 글. PDF에 글자 층이 있으면 그 글자로 문장을 대조해
    다르면 '확인 필요'로 표시한다 (사진은 대조할 글자가 없으니 선생님이 읽어 본다).
  * 풀이(요지 · 흐름 · 구문 분석 · 의미 한 줄 · 어법 선택 · 어휘 …)는 Claude가 쓰고,
    본문(text) · 해석(trans)은 초안 것을 그대로 덮어써서 Claude가 바꿀 수 없게 한다.
    쓴 뒤에는 선생님 확인(★) — 확인 전에는 PDF · 숙제를 만들지 않는다.
  * 기본 모델은 가장 싼 Haiku (CLAUDE.md). 비용은 응답의 토큰 수 × 공식 요금.
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .. import workbook as WB
from . import claude as C

HERE = Path(__file__).parent
EXAMPLE = HERE / "examples" / "01_forgetting_unit.json"      # examples/units/와 같은 파일 (test_ai가 확인)
MARK_READ, MARK_WRITE = "TUTORKIT-TEXTBOOK-READ", "TUTORKIT-TEXTBOOK-WRITE"
FIX_ROUNDS = 2
MAX_FILES, MAX_BYTES = 12, 20 * 1024 * 1024
MEDIA = {"image/jpeg", "image/png", "image/webp", "image/gif", "application/pdf"}
EST_READ = C.extend_est({"claude-haiku-5-5": 0.02, "claude-sonnet-5-5": 0.25, "claude-opus-5-5": 0.5})
EST_WRITE = C.extend_est({"claude-haiku-5-5": 0.05, "claude-sonnet-5-5": 0.6, "claude-opus-5-5": 1.2})


class TextbookError(ValueError):
    """읽지 못함 — 화면에 보여 줄 한국어. usage · usd: 실패해도 이미 쓴 비용 (한 달 사용액에 넣는다)."""

    def __init__(self, msg: str, usage: dict | None = None, usd: float = 0.0):
        super().__init__(msg)
        self.usage, self.usd = usage or {}, usd


@dataclass
class Got:
    sections: list[dict] = field(default_factory=list)
    unit: dict | None = None
    problems: list[str] = field(default_factory=list)
    rounds: int = 1
    usage: dict = field(default_factory=dict)
    usd: float = 0.0


def _json(text: str) -> dict:
    t = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if m:
        t = m.group(1)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise TextbookError("Claude의 답에서 JSON을 찾지 못했어요")
    try:
        return _one(json.loads(t[a:b + 1]))
    except ValueError as e:
        objs = [o for o in C.json_objects(t) if isinstance(o, dict)]
        if not objs:
            raise TextbookError(f"Claude의 답을 읽지 못했어요 ({e})") from e
    if len(objs) == 1:
        return objs[0]
    merged = dict(objs[0])                       # 파일마다 객체를 따로 쓴 답 — 섹션 · 메모를 이어 붙인다
    merged["sections"] = [x for o in objs for x in (o.get("sections") or [])]
    merged["notes"] = [x for o in objs for x in (o.get("notes") or [])]
    return merged


def _one(obj) -> dict:
    if not isinstance(obj, dict):
        raise TextbookError("Claude의 답이 JSON 객체가 아니에요")
    return obj


# ---------------------------------------------------------------------------
# 1단계 — 본문 읽기
# ---------------------------------------------------------------------------
READ_SYSTEM = f"""{MARK_READ}
당신은 교과서 지면(사진 · PDF)에서 영어 본문을 글자 그대로 옮겨 적는 도우미입니다.

규칙
- 영어 본문은 한 글자도 고치지 않고 옮깁니다 (철자 · 구두점 · 대소문자 그대로, 줄바꿈으로 갈라진 단어만 이어 붙임).
  이상해 보여도 고치지 않습니다. 읽을 수 없는 부분은 지어내지 말고 그 문장을 건너뛰고 notes에 적습니다.
- 지면의 소제목(문단 제목)마다 섹션 하나. 제목이 없는 첫 부분은 key를 '도입'으로.
  key는 '§1', '§2' …(소제목 순서) 또는 '도입'. 과 전체를 한 섹션으로 뭉치지 않습니다 — 소제목이 없으면
  들여쓰기 · 빈 줄로 나뉜 문단마다 섹션 하나('§1', '§2' …, title은 빈 글).
- 한 섹션 안에서도 지면의 문단(들여쓰기 · 빈 줄)이 바뀌면 paragraphs를 나눕니다.
- 문장은 마침표 · 물음표 · 느낌표 기준으로 나눕니다 (약어 Mr. · Dr. · e.g. 의 점에서는 나누지 않음).
- 문장 옆에 한국어 해석이 인쇄돼 있으면 같은 순서로 trans에 그대로 옮깁니다. 인쇄돼 있지 않으면 trans는 빈 목록 —
  해석을 새로 쓰지 않습니다.
- 어휘 풀이 · 문제 · 삽화 설명 같은 본문이 아닌 글은 옮기지 않습니다.
- 답은 JSON 하나만:
  {{"title": "과 제목(영어)",
    "sections": [{{"key": "§1", "title": "소제목",
                  "paragraphs": [{{"sents": ["문장", …], "trans": ["해석", …]}}, …]}}, …],
    "notes": ["읽지 못한 곳 …"]}}
"""


def sniff(raw: bytes) -> str:
    """파일 머리말로 종류 확인 (보낸 쪽이 말한 종류는 믿지 않는다) → 미디어 종류 또는 ''."""
    if raw[:1024].lstrip().startswith(b"%PDF"):
        return "application/pdf"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return ""


def _file_block(media: str, raw: bytes) -> dict:
    kind = "document" if media == "application/pdf" else "image"
    return {"type": kind, "source": {"type": "base64", "media_type": media,
                                     "data": base64.standard_b64encode(raw).decode("ascii")}}


def pdf_text(raw: bytes) -> str:
    """PDF의 글자 층 (대조용) — 없으면 빈 글."""
    import io

    try:
        import pdfplumber

        with pdfplumber.open(io.BytesIO(raw)) as f:
            return "\n".join((p.extract_text() or "") for p in f.pages)
    except Exception:  # noqa: BLE001
        return ""


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", WB.plain(t)).strip()


def verify(sections: list[dict], texts: list[str]) -> list[str]:
    """PDF 글자 층과 대조 — 층에 없는 문장의 위치 목록 ('§1-3'). 글자 층이 없으면(사진 · 스캔) 대조하지 않는다."""
    blob = _norm(" ".join(texts))
    if len(blob) < 40:
        return []
    bad = []
    for s in sections:
        for i, sent in enumerate(s["sents"], 1):
            if _norm(sent) and _norm(sent) not in blob:
                bad.append(f"{s['key']}-{i}")
    return bad


def _groups(files: list[tuple[str, bytes]]) -> list[list[tuple[str, bytes]]]:
    """PDF는 파일마다 따로 읽고, 사진은 한 번에 (사진 여러 장이 한 과의 쪽들). PDF 두 개를 한 번에 읽히면
    답이 출력 한도에서 잘렸다 (2026-11-12, 공통영어2 3·4과) — 2.0.0.dev37."""
    pdfs = [[f] for f in files if f[0] == "application/pdf"]
    pics = [f for f in files if f[0] != "application/pdf"]
    return pdfs + ([pics] if pics else [])


def read_text(client: C.ClaudeClient, model: str, files: list[tuple[str, bytes]], label: str) -> Got:
    if not files:
        raise TextbookError("사진이나 PDF를 골라 주세요")
    groups = _groups(files)
    got = Got()
    errors: list[str] = []
    title = ""
    for gi, group in enumerate(groups, 1):
        part = f" (파일 {gi}/{len(groups)})" if len(groups) > 1 else ""
        try:
            one = _read_once(client, model, group, label + part)
        except TextbookError as e:
            C.add_usage(got.usage, e.usage)
            got.usd = round(got.usd + e.usd, 4)
            if len(groups) == 1:
                raise TextbookError(str(e), got.usage, got.usd) from e
            errors.append(f"파일 {gi}: {e}")
            continue
        C.add_usage(got.usage, one.usage)
        got.usd = round(got.usd + one.usd, 4)
        keys = {s["key"] for s in got.sections}
        for sec in one.sections:                       # 파일끼리 섹션 이름이 겹치면 뒤에 (2)
            k, n = sec["key"], 2
            while sec["key"] in keys:
                sec["key"] = f"{k} ({n})"
                n += 1
            keys.add(sec["key"])
            got.sections.append(sec)
        got.problems += one.problems
        title = title or one.unit.get("title", "")
    if not got.sections:
        raise TextbookError("지면에서 본문을 하나도 읽지 못했어요 — " + "; ".join(errors), got.usage, got.usd)
    got.problems = (errors + got.problems)[:10]
    got.unit = {"title": title}
    return got


def _read_once(client: C.ClaudeClient, model: str, files: list[tuple[str, bytes]], label: str) -> Got:
    content = [_file_block(m, raw) for m, raw in files]
    content.append({"type": "text", "text": f"위 지면은 교과서 '{label}'입니다. 본문을 옮겨 주세요."})
    text, usage, stop = client.message(model=model, system=[{"type": "text", "text": READ_SYSTEM}],
                                       messages=[{"role": "user", "content": content}], max_tokens=24000)
    got = Got(usage=usage, usd=C.cost_usd(model, usage))
    try:
        obj = _json(text)
    except TextbookError as e:
        cut = " (답이 길어 잘렸어요 — 좋은 모델로 다시)" if stop == "max_tokens" else ""
        raise TextbookError(f"{e}{cut}", usage, got.usd) from e
    for i, raw_sec in enumerate(obj.get("sections") or [], 1):
        if not isinstance(raw_sec, dict):
            continue
        paras = raw_sec.get("paragraphs")
        if not isinstance(paras, list) or not paras:          # 옛 모양 {"sents", "trans"}도 받는다
            paras = [{"sents": raw_sec.get("sents") or [], "trans": raw_sec.get("trans") or []}]
        sents, trans, starts, ok_trans = [], [], [], True
        for p in paras:
            if not isinstance(p, dict):
                continue
            ps = [" ".join(str(x).split()) for x in p.get("sents") or [] if str(x).strip()]
            if not ps:
                continue
            pt = [" ".join(str(x).split()) for x in p.get("trans") or []]
            if len(pt) != len(ps):
                ok_trans = False                                # 개수가 안 맞으면 해석은 버린다 (지어내지 않게)
            if sents:
                starts.append(len(sents) + 1)
            sents += ps
            trans += pt
        if not sents:
            continue
        if not ok_trans or len(trans) != len(sents) or not any(trans):
            trans = []
        key = " ".join(str(raw_sec.get("key") or "").split()) or f"§{i}"
        got.sections.append({"key": key, "title": " ".join(str(raw_sec.get("title") or "").split()),
                             "sents": sents, "trans": trans, "para": starts})
    if not got.sections:
        why = " (답이 길어 잘렸어요 — 좋은 모델로 다시)" if stop == "max_tokens" else ""
        raise TextbookError("지면에서 본문을 하나도 읽지 못했어요" + why, usage, got.usd)
    got.problems = [str(n) for n in obj.get("notes") or []][:10]
    got.unit = {"title": " ".join(str(obj.get("title") or "").split())}
    return got


def draft_unit(title: str, sections: list[dict], book: str = "") -> dict:
    """읽은 본문 → 풀이가 비어 있는 단원 초안 (본문 · 해석만)."""
    return {"schema": WB.SCHEMA_ID, "title": title, "subtitle": "", "book": book, "license": "restricted",
            "intro": "", "confirmed": False,
            "sections": [{"key": s["key"], "title": s["title"], "sents": len(s["sents"]), "text": s["sents"],
                          "trans": s.get("trans") or [], "para": s.get("para") or []} for s in sections],
            "note": "교과서 본문 초안 — 풀이(요지 · 흐름 · 구문 분석 · 어법 · 어휘)는 아직"}


# ---------------------------------------------------------------------------
# 2단계 — 풀이 쓰기
# ---------------------------------------------------------------------------
GUIDE = """당신은 한국 고등학교 영어 내신 대비 워크북(단원 JSON, schema tutorkit.unit/1)을 쓰는 도우미입니다.
본문이 든 초안이 주어지면, 풀이를 채운 단원 JSON 전체를 씁니다. 형식은 아래 '다 쓴 예시'와 규칙 목록을 따릅니다.

쓰는 법
- sections[].text · trans는 초안 그대로 두세요 (서버가 초안 것으로 다시 덮어씁니다). 바꾸려 하지 마세요.
- 섹션마다: gist(요지 두 줄 안팎) · flow(문장 범위 겹침 없이 1~n 전부, 역할은 정해 둔 이름) · points(독해 포인트 2~3) ·
  analysis(모든 문장의 구문 분석 + '의미 한 줄' — 해석이 아니라 짧은 풀이, 지어낸 사실 금지) ·
  grammar(어법 선택 조각 6~8: 괄호 하나 · 보기 2~3 · 정답에만 { } · 본문에 글자 그대로 있는 표현,
  오답은 확실히 틀리는 것, why 한 줄) · refs(지시어 2) · writing(조건영작 1~2, 필수 표현 · 예시 답) ·
  chain(흐름 도식 5줄, 줄마다 {빈칸}) · ox(4개, why에 근거 문장 번호).
- words: 시험에 나올 만한 어휘(섹션 · 문장 위치 정확히, ko_test는 일부, note에 파생 · 유의/반의 · 용법).
- grammar_rules: 어법 포인트 총정리(이름 · 위치 '§2-1' · 시험 포인트). phrases: 핵심 구문 암기표.
- questions: 종합 문제 5개 (주제 · 제목 · 내용 불일치 · 내용 일치 · 빈칸), 선지 5개, 정답 1~5, why에 근거.
  선지는 본문 문장을 그대로 옮기지 않는다.
- 학생이 보는 글(조각 · O/X · 선지 · 흐름 · 포인트)에 본문 문장을
  통째로 옮기지 않는다. 한국어 속 영어 구절은 백틱. HTML 금지.
- 모르면 비워 둡니다 — 지어내지 않습니다. 답은 JSON 하나만.
"""


def _rules_text() -> str:
    from ..rules import REGISTRY, Scope

    return "\n".join(f"- {r.id} ({r.severity.value}) {r.title}" for r in sorted(REGISTRY.values(), key=lambda r: r.id)
                     if r.scope == Scope.UNIT)


def system_blocks() -> list[dict]:
    ex = EXAMPLE.read_text(encoding="utf-8")
    text = (f"{MARK_WRITE}\n{GUIDE}\n## 규칙 목록 (검사에서 돈다)\n\n{_rules_text()}\n\n"
            f"## 다 쓴 예시 (자작 단원)\n\n{ex}")
    return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]


def _lock_source(unit: dict, draft: dict) -> dict:
    """본문 · 해석 · 섹션 이름은 초안 것으로 (Claude가 못 바꾸게)."""
    old = {s["key"]: s for s in draft["sections"]}
    keys = list(old)
    secs = unit.get("sections") or []
    out = []
    for key in keys:
        s = next((x for x in secs if isinstance(x, dict) and x.get("key") == key), None) or {"key": key}
        d = old[key]
        s.update(key=key, title=d["title"], sents=d["sents"], text=d["text"], trans=d.get("trans") or [],
                 para=d.get("para") or [])
        out.append(s)
    unit = {**unit, "sections": out}
    for k in ("schema", "title", "book", "license"):
        unit[k] = draft.get(k, unit.get(k))
    unit["confirmed"] = False
    return unit


CHUNK_SENTS = 24   # 한 요청에 풀이를 쓰게 할 문장 수 — 넘으면 섹션을 나눠 여러 번 (dev44: 36 → dev47: 24)
CHUNK_SECS = 3     # 한 요청에 섹션은 3개까지 (dev47: 모의고사 지문 5개 · 36문장 묶음이 32k 토큰에서 잘림)


def _chunks(sections: list[dict]) -> list[list[dict]]:
    out: list[list[dict]] = [[]]
    n = 0
    for sec in sections:
        if out[-1] and (n + sec["sents"] > CHUNK_SENTS or len(out[-1]) >= CHUNK_SECS):
            out.append([])
            n = 0
        out[-1].append(sec)
        n += sec["sents"]
    return out


def write_unit(client: C.ClaudeClient, model: str, draft: dict, system: list[dict] | None = None,
               progress=lambda m: None) -> Got:
    """풀이 쓰기 — 문장이 많으면(모의고사 지문 여러 개 · 긴 과) 섹션 묶음마다 따로 쓰고 합친다.
    단어 · 종합 문제 · 어법 총정리 · 구문 암기표는 묶음마다 받은 것을 이어 붙인다 (같은 단어는 한 번)."""
    system = system or system_blocks()
    parts = _chunks(draft["sections"])
    if len(parts) == 1:
        return _write_once(client, model, draft, system, progress)
    got = Got()
    merged: dict = {}
    for i, part in enumerate(parts, 1):
        tag = f"풀이 {i}/{len(parts)}"
        progress(f"Claude가 {tag}를 쓰는 중")
        one = _write_once(client, model, {**draft, "sections": part}, system,
                          lambda m, tag=tag: progress(f"{tag}: {m}"))
        C.add_usage(got.usage, one.usage)
        got.usd = round(got.usd + one.usd, 4)
        got.rounds += one.rounds
        got.problems += [f"({tag}) {x}" for x in one.problems]
        u = one.unit or {**draft, "sections": part}
        if not merged:
            merged = {**u, "sections": [], "words": [], "questions": [], "grammar_rules": [], "phrases": []}
        merged["sections"] += u.get("sections") or []
        seen = {w.get("en") for w in merged["words"]}
        merged["words"] += [w for w in u.get("words") or [] if w.get("en") not in seen]
        merged["questions"] += u.get("questions") or []
        merged["grammar_rules"] += u.get("grammar_rules") or []
        have = {p.get("en") for p in merged["phrases"]}
        merged["phrases"] += [p for p in u.get("phrases") or [] if p.get("en") not in have]
    got.unit = _lock_source(merged, draft)
    return got


def _write_once(client: C.ClaudeClient, model: str, draft: dict, system: list[dict], progress) -> Got:
    task = ("아래 본문 초안의 풀이를 써서 단원 JSON 전체를 주세요.\n\n```json\n"
            + json.dumps(draft, ensure_ascii=False, indent=1) + "\n```")
    messages = [{"role": "user", "content": [{"type": "text", "text": task}]}]
    got = Got()
    for rnd in range(1, FIX_ROUNDS + 2):
        got.rounds = rnd
        text, usage, stop = client.message(model=model, system=system, messages=messages, max_tokens=32000)
        C.add_usage(got.usage, usage)
        got.usd = round(got.usd + C.cost_usd(model, usage), 4)
        try:
            unit = _lock_source(_json(text), draft)
            u = WB.Unit.model_validate(unit)
            from ..rules import Context, Scope, run

            errs = [v.line() for v in run(Scope.UNIT, u, Context(doc_kind="workbook"), where="", ignore=u.rules_ignore)
                    if v.severity.value == "error"]
            fix = errs
        except (TextbookError, ValueError) as e:
            unit, errs = None, []
            fix = [("답이 길어 잘렸어요 — " if stop == "max_tokens" else "") + str(e)[:600]]
        if unit is not None:
            got.unit = unit
        got.problems = fix
        if not fix:
            return got
        if rnd > FIX_ROUNDS:
            break
        progress(f"검사에서 {len(fix)}개가 걸려 고쳐 쓰는 중 ({rnd}/{FIX_ROUNDS})")
        if not (text or "").strip():                   # 빈 답이면 처음 질문으로 다시 (빈 글은 API 400, dev44)
            messages = messages[:1]
            continue
        ask = "검사에서 아래가 걸렸어요. 고쳐서 JSON 전체를 다시 주세요:\n- " + "\n- ".join(fix[:12])
        messages += [{"role": "assistant", "content": [{"type": "text", "text": text}]},
                     {"role": "user", "content": [{"type": "text", "text": ask}]}]
    return got
