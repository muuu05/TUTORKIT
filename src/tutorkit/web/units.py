"""단원 워크북 (서버) — 폰 · 노트북에서 단원 JSON을 올리고, 선생님이 확인(★)한 뒤 PDF · 온라인 숙제로.

    units   name · title · body(JSON) · problems(검사 결과) · confirmed_at
    교과서 본문(`text`)이 들어 있을 수 있으니 선생님 화면에서만 다룬다 (학생 화면 · 학습 분석 DB에는 넣지 않음).

확인(★): '의미 한 줄' · 구문 분석 · 흐름은 Claude가 쓴 풀이라 선생님이 읽고 [확인했어요]를 눌러야 PDF · 숙제를 만든다.
같은 이름으로 다시 올리면 확인이 풀린다 (JSON에 "confirmed": true가 있으면 그대로 — PC에서 확인하고 올린 경우).
"""

from __future__ import annotations

import json
import re
import sqlite3

from .. import workbook as WB
from ..ai import claude as C
from ..ai import textbook as TB
from ..model import source_label
from ..rules import Context, Scope, run
from . import builder, db, imports
from .library import clean_name


class UnitProblem(ValueError):
    """올리거나 만들 수 없음 — 화면에 그대로 보여 줄 한국어."""


def read(text: str) -> WB.Unit:
    try:
        return WB.loads(text)
    except ValueError as e:
        msg = str(e)
        raise UnitProblem("단원 JSON을 읽지 못했어요 — " + (msg[:600] if msg else "형식 오류")) from None


def check(u: WB.Unit) -> list[dict]:
    vs = run(Scope.UNIT, u, Context(doc_kind="workbook"), where="", ignore=u.rules_ignore)
    return [{"rule": v.rule, "severity": v.severity.value, "title": v.title, "where": v.where, "message": v.message,
             "hint": v.hint} for v in vs]


def save(con: sqlite3.Connection, name: str, text: str) -> tuple[sqlite3.Row, bool]:
    u = read(text)
    name = clean_name(name or u.title)
    problems = check(u)
    body = json.dumps(json.loads(text.lstrip("﻿")), ensure_ascii=False)
    now = db.now()
    old = con.execute("SELECT id FROM units WHERE name = ?", (name,)).fetchone()
    confirmed = now if u.confirmed else None
    with db.Tx(con):
        if old:
            con.execute("UPDATE units SET title = ?, body = ?, license = ?, problems = ?, confirmed_at = ?, "
                        "updated_at = ? WHERE id = ?",
                        (u.title, body, u.license, json.dumps(problems, ensure_ascii=False), confirmed, now, old["id"]))
            uid = old["id"]
        else:
            uid = db.new_id("u_", 8)
            con.execute("INSERT INTO units (id, name, title, body, license, problems, confirmed_at, created_at, "
                        "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (uid, name, u.title, body, u.license, json.dumps(problems, ensure_ascii=False), confirmed,
                         now, now))
    return get(con, uid), old is None


def items(con: sqlite3.Connection) -> list[sqlite3.Row]:
    return con.execute("SELECT id, name, title, license, problems, confirmed_at, updated_at FROM units "
                       "ORDER BY updated_at DESC").fetchall()


def get(con: sqlite3.Connection, uid: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM units WHERE id = ?", (uid,)).fetchone()


def unit(row: sqlite3.Row) -> WB.Unit:
    return WB.loads(row["body"])


def problems(row: sqlite3.Row) -> list[dict]:
    return json.loads(row["problems"] or "[]")


def errors(row: sqlite3.Row) -> list[dict]:
    return [p for p in problems(row) if p["severity"] == "error"]


def confirm(con: sqlite3.Connection, uid: str) -> None:
    """선생님 확인(★) — 본문에도 "confirmed": true를 적어 PDF 검사(U111)가 알게 한다."""
    row = get(con, uid)
    if row is None:
        raise UnitProblem("단원이 없어요")
    body = json.loads(row["body"])
    body["confirmed"] = True
    u = WB.Unit.model_validate(body)
    with db.Tx(con):
        con.execute("UPDATE units SET body = ?, problems = ?, confirmed_at = ? WHERE id = ?",
                    (json.dumps(body, ensure_ascii=False), json.dumps(check(u), ensure_ascii=False), db.now(), uid))


def delete(con: sqlite3.Connection, uid: str) -> None:
    con.execute("DELETE FROM units WHERE id = ?", (uid,))


def ready(row: sqlite3.Row) -> str:
    """PDF · 숙제를 만들 수 있나 → '' 또는 안 되는 까닭."""
    if errors(row):
        return "검사 오류를 먼저 고쳐 주세요"
    if not row["confirmed_at"]:
        return "의미 한 줄 · 구문 분석을 읽고 [확인했어요](★)를 먼저 눌러 주세요"
    return ""


def homework(row: sqlite3.Row, data, name: str, *, seed: int = 1, date: str | None = None) -> dict:
    """어법 선택 · O/X · 종합 문제 → 온라인 숙제 초안 (변형 숙제와 같은 저장 · 검사, 단 '선지 5개' 규칙은 빼고)."""
    why = ready(row)
    if why:
        raise builder.BuildError(why)
    qset = WB.to_qset(unit(row), online=True, seed=seed, name=name)
    if not qset.questions:
        raise builder.BuildError("온라인으로 낼 문항(어법 선택 · O/X · 종합 문제)이 없어요")
    return builder.finish_set(qset, data, name, date, ignore={"V501", "V510", "V511"})


def paper_set(row: sqlite3.Row, data, date: str | None = None):
    """종이 워크북의 문항 세트 (조건영작 포함) — 인쇄할 때 문항 은행에 저장해 두고, 나중에 종이 답을 입력한다."""
    from .. import bank as B

    u = unit(row)
    qset = WB.to_qset(u, online=False, name=f"{u.title} 워크북 (종이)")
    if not qset.questions:
        return None
    set_id, _, _ = B.save_set(qset, builder.bank_dir(data), date)
    return B.load_set(builder.bank_dir(data), set_id)


# ---------------------------------------------------------------------------
# 교과서 사진 · PDF → 단원 (ai/textbook.py) — 본문 읽기 → (선택) 풀이 쓰기 → 선생님 확인(★)
# ---------------------------------------------------------------------------
def check_files(files: list[bytes]) -> list[tuple[str, bytes]]:
    """올린 파일 → [(종류, 바이트)] — 종류는 머리말로 확인."""
    files = [f for f in files if f]
    if not files:
        raise UnitProblem("교과서 사진이나 PDF를 골라 주세요")
    if len(files) > TB.MAX_FILES:
        raise UnitProblem(f"파일이 너무 많아요 ({TB.MAX_FILES}개까지)")
    if sum(len(f) for f in files) > TB.MAX_BYTES:
        raise UnitProblem("파일이 너무 커요 (모두 합쳐 20MB까지)")
    out = []
    for raw in files:
        kind = TB.sniff(raw)
        if not kind:
            raise UnitProblem("사진(JPG · PNG · WEBP) 또는 PDF만 올릴 수 있어요")
        out.append((kind, raw))
    return out


def estimate(model: str, write: bool) -> float:
    return round(TB.EST_READ.get(model, max(TB.EST_READ.values()))
                 + (TB.EST_WRITE.get(model, max(TB.EST_WRITE.values())) if write else 0), 3)


def _note(con, got_usage: dict, usd: float) -> None:
    imports.add_month(con, got_usage, usd)


def from_textbook(con: sqlite3.Connection, files: list[tuple[str, bytes]], *, name: str, book: str, model: str,
                  write: bool, progress, client: C.ClaudeClient | None = None) -> str:
    """읽기(+풀이 쓰기) → 단원 저장 → 단원 ID. 읽은 본문 중 PDF 글자 층과 다른 문장은 note에 '확인 필요'로 적는다."""
    name = clean_name(name)
    if not name:
        raise UnitProblem("단원 이름을 적어 주세요")
    client = client or C.ClaudeClient()
    progress("Claude가 교과서 본문을 옮겨 적는 중")
    try:
        got = TB.read_text(client, model, files, name)
    except TB.TextbookError as e:
        if e.usage:                                   # 실패해도 쓴 비용은 한 달 사용액에
            _note(con, e.usage, e.usd)
        raise RuntimeError(str(e)) from e
    except C.ClaudeError as e:
        raise RuntimeError(str(e)) from e
    _note(con, got.usage, got.usd)
    layer = [TB.pdf_text(raw) for kind, raw in files if kind == "application/pdf"]
    bad = TB.verify(got.sections, layer)
    notes = list(got.problems)
    if bad:
        notes.append("PDF 글자와 달라 확인이 필요한 문장: " + ", ".join(bad[:20]))
    elif not layer:
        notes.append("사진에서 읽은 글이에요 — 원문과 한 번 대조해 주세요")
    lumps = [s["key"] for s in got.sections if len(s["sents"]) >= 12 and not s.get("para")]
    if lumps:
        notes.append("문단이 나뉘지 않은 긴 섹션: " + ", ".join(lumps)
                     + " — 단원 화면에서 [문단 나누기] · [섹션 나누기]로 확인해 주세요")
    draft = TB.draft_unit(got.unit["title"] or name, got.sections, book)
    draft["note"] = " / ".join(notes) or draft["note"]
    if write:
        return _write(con, name, draft, model, progress, client)
    row, _ = save(con, name, json.dumps(draft, ensure_ascii=False))
    return row["id"]


def _write(con, name: str, draft: dict, model: str, progress, client) -> str:
    progress("Claude가 풀이(구문 분석 · 어법 · 어휘 …)를 쓰는 중")
    try:
        res = TB.write_unit(client, model, draft, progress=progress)
    except C.ClaudeError as e:
        row, _ = save(con, name, json.dumps(draft, ensure_ascii=False))       # 본문은 살려 둔다
        raise RuntimeError(f"본문은 저장했지만 풀이를 쓰다 멈췄어요 — {e}") from e
    _note(con, res.usage, res.usd)
    unit = res.unit or draft
    left = ("검사에서 아직 걸리는 것: " + "; ".join(res.problems[:3])) if res.problems else ""
    unit["note"] = " / ".join(x for x in [draft.get("note", ""), left] if x)
    row, _ = save(con, name, json.dumps(unit, ensure_ascii=False))
    return row["id"]


def write_solutions(con: sqlite3.Connection, uid: str, model: str, progress,
                    client: C.ClaudeClient | None = None) -> str:
    """이미 저장된 단원(본문만 있는)의 풀이를 쓴다 — 본문 · 해석은 그대로."""
    row = get(con, uid)
    if row is None:
        raise RuntimeError("단원이 없어요")
    draft = json.loads(row["body"])
    draft["confirmed"] = False
    return _write(con, row["name"], draft, model, progress, client or C.ClaudeClient())


def to_passages(row: sqlite3.Row) -> list[tuple[str, str]]:
    """단원의 섹션마다 지문 JSON 하나 → [(이름, JSON 글)] — 변형 문제 · 설명 영상(수업 페이지)에 쓰는 지문 라이브러리로.

    영어 본문 · 해석은 단원에 든 그대로(restricted — 수업용).
    해석이 없는 문장이 있으면 만들지 않는다 (해석을 지어내지 않음).
    출제 포인트(points)는 비워 둔다 — 어법 변형 문제는 포인트가 있어야 만들 수 있어요."""
    from ..model import SCHEMA_ID

    u = unit(row)
    out = []
    for i, s in enumerate(u.sections, 1):
        if len(s.text) != s.sents:
            raise UnitProblem(f"{s.key}에 교과서 본문이 없어요 — 본문을 먼저 넣어 주세요")
        if len(s.trans) != s.sents or not all(t.strip() for t in s.trans):
            raise UnitProblem(f"{s.key}에 해석이 없는 문장이 있어요 — 교과서 · 자습서의 해석을 단원에 넣어야 해요 "
                              "(해석은 지어내지 않아요)")
        d = {"schema": SCHEMA_ID, "exam": f"교과서 {u.title}", "exam_short": "교과서", "no": i, "type": "교과서",
             "title": s.title or s.key, "license": "restricted", "para": [x for x in s.para if 1 < x <= s.sents],
             "sents": [[a, b] for a, b in zip(s.text, s.trans, strict=True)]}
        out.append((clean_name(f"교과서_{row['name']}_{i}"), json.dumps(d, ensure_ascii=False)))
    return out


def author_passages(con: sqlite3.Connection, pids: list[str], model: str, progress,
                    client: C.ClaudeClient | None = None) -> tuple[str, list[str]]:
    """교과서 지문 → Claude가 출제 포인트 · 요지 · 변형 데이터 · 스토리보드를 채운다 (모의고사 가져오기와 같은 검사 —
    영어 · 해석은 S201 · S202로 글자 그대로 대조). → (마지막 지문 ID, 남은 문제 안내)."""
    from ..ai import author as A
    from . import library

    client = client or C.ClaudeClient()
    system = A.system_blocks()
    notes: list[str] = []
    last = ""
    for i, pid in enumerate(pids, 1):
        row = library.passage(con, pid)
        if row is None:
            continue
        p_json = json.loads(row["body"])
        if p_json.get("type") != "교과서":
            raise RuntimeError(f"{row['name']}: 교과서 지문만 이 방법으로 써요 "
                               "(모의고사는 [모의고사 PDF에서 가져오기])")
        if imports.month_usd(con) >= imports.monthly_cap():
            notes.append(f"이번 달 상한(${imports.monthly_cap():.0f})에 닿아 {row['name']}부터 멈췄어요")
            break
        sents = [(en, ko) for en, ko in p_json["sents"]]
        u = A.textbook_unit(int(p_json["no"]), sents)
        step = f"{row['name']} ({i}/{len(pids)})"
        progress(f"{step}: Claude가 출제 포인트 · 요지 · 장면을 쓰는 중")
        try:
            got = A.author(client, model, u, exam=p_json["exam"], exam_short=p_json["exam_short"],
                           name=row["name"], system=system, task=A.textbook_task(p_json), lock=A.textbook_lock(p_json),
                           progress=lambda m, step=step: progress(f"{step}: {m}"))
        except C.ClaudeError as e:
            raise RuntimeError(f"{row['name']}에서 멈췄어요 — {e}") from e
        imports.add_month(con, got.usage, got.usd, calls=got.rounds)
        if not got.text:
            notes.append(f"{row['name']}: Claude가 쓴 글을 지문으로 읽지 못했어요")
            continue
        saved, _ = library.save_passage(con, row["name"], got.text, sources=u.sources(p_json["exam_short"]),
                                        origin=f"ai:{model}:")
        last = saved["id"]
        if not got.ok:
            notes.append(f"{row['name']}: 고쳐 쓰고도 남은 문제 — " + " / ".join(got.fix[:2]))
    if not last:
        raise RuntimeError(" / ".join(notes) or "쓴 지문이 없어요")
    return last, notes


# ---------------------------------------------------------------------------
# 모의고사(기출) 지문 → 단원 워크북 (2.0.0.dev27, 선생님: 모의고사도 교과서처럼 워크북을)
# ---------------------------------------------------------------------------
MAX_MOCK = 8


def mock_draft(con: sqlite3.Connection, pids: list[str], name: str, purpose: str = "workbook") -> dict:
    """올린 지문(모의고사 가져오기 · 직접 올린 JSON)들 → 단원 초안. 지문 하나 = 섹션 하나 (key '21번').
    영어 · 해석은 지문 데이터 그대로(해설지 [해석] — 이미 S201 · S202로 대조한 것), 요지는 지문 데이터의 요지로 시작."""
    from .. import markup
    from . import library

    if not pids:
        raise UnitProblem("지문을 하나 이상 골라 주세요")
    if len(pids) > MAX_MOCK:
        raise UnitProblem(f"단원 하나에 지문 {MAX_MOCK}개까지예요 — 나눠서 만들어 주세요")
    secs, shorts, keys = [], [], set()
    for pid in pids:
        row = library.passage(con, pid)
        if row is None:
            continue
        p = library.loaded(row).passage
        en = [markup.plain(a) for a, _ in p.sents]
        ko = [markup.plain(b) for _, b in p.sents]
        if any(not k.strip() for k in ko):
            raise UnitProblem(f"{p.ref}: 해석이 없는 문장이 있어요 (해석은 지어내지 않아요)")
        label = source_label(p.ref)                 # 장문은 '41~42번'처럼 묶음 번호
        key = label[len(p.exam_short):].strip() if label.startswith(p.exam_short) else f"{p.no}번"
        if key in keys:
            key = label
        keys.add(key)
        sec = {"key": key, "title": p.title or p.ref, "ko": p.type, "sents": len(en), "text": en, "trans": ko,
               "para": sorted({x for x in p.para if 1 < x <= len(en)})}
        if p.summary and p.summary.gist:
            sec["gist"] = markup.plain(p.summary.gist)
        secs.append(sec)
        if p.exam_short not in shorts:
            shorts.append(p.exam_short)
    if not secs:
        raise UnitProblem("지문을 찾지 못했어요")
    suffix = "지문 분석" if purpose == "analysis" else "워크북"
    title = " ".join((name or "").split())[:60] or f"{' · '.join(shorts)} {suffix}"
    lic = "original" if all(library.passage(con, x)["license"] == "original" for x in pids
                            if library.passage(con, x)) else "restricted"
    return {"schema": WB.SCHEMA_ID, "title": title, "subtitle": "", "book": " · ".join(shorts)[:60], "license": lic,
            "intro": "모의고사 지문 워크북 — 지문은 시험지(또는 내신 자료)를 펴고 번호 · 문장 번호로 따라가요.",
            "confirmed": False, "sections": secs,
            "note": "모의고사 지문에서 만든 단원 — 영어 · 해석은 지문 데이터 그대로(해설지), 풀이는 Claude가 쓴 것"}


def from_mock(con: sqlite3.Connection, pids: list[str], *, name: str, model: str, write: bool, progress,
              client: C.ClaudeClient | None = None, purpose: str = "workbook") -> str:
    draft = mock_draft(con, pids, name, purpose)
    uname = clean_name(draft["title"])
    if write:
        return _write(con, uname, draft, model, progress, client or C.ClaudeClient())
    row, _ = save(con, uname, json.dumps(draft, ensure_ascii=False))
    return row["id"]


# ---------------------------------------------------------------------------
# 문단 · 섹션 나누기 (2.0.0.dev32, 선생님: 교과서 지문 자료의 문단 · 소제목이 한 덩어리라 읽기 어려움)
# ---------------------------------------------------------------------------
def _store(con: sqlite3.Connection, uid: str, body: dict, *, keep_confirm: bool) -> None:
    if not keep_confirm:
        body["confirmed"] = False
    u = WB.Unit.model_validate(body)
    row = get(con, uid)
    confirmed = row["confirmed_at"] if keep_confirm else None
    con.execute("UPDATE units SET body = ?, problems = ?, confirmed_at = ?, updated_at = ? WHERE id = ?",
                (json.dumps(body, ensure_ascii=False), json.dumps(check(u), ensure_ascii=False), confirmed,
                 db.now(), uid))


def set_para(con: sqlite3.Connection, uid: str, key: str, starts: list[int]) -> None:
    """섹션의 문단 시작 문장 번호 — 보여 주는 모양만 바뀌므로 확인(★)은 그대로."""
    row = get(con, uid)
    if row is None:
        raise UnitProblem("단원이 없어요")
    body = json.loads(row["body"])
    sec = next((s for s in body["sections"] if s["key"] == key), None)
    if sec is None:
        raise UnitProblem("섹션을 찾지 못했어요")
    bad = [n for n in starts if not 1 < n <= sec["sents"]]
    if bad:
        raise UnitProblem(f"{key}는 {sec['sents']}문장이에요 — 문단 시작은 2~{sec['sents']} 사이로 ({bad})")
    sec["para"] = sorted(set(starts))
    _store(con, uid, body, keep_confirm=True)


_SECT = re.compile(r"§(\d+)")


def split_section(con: sqlite3.Connection, uid: str, key: str, at: int, title: str = "") -> str:
    """섹션을 at번 문장 앞에서 둘로 — 본문 · 해석 · 문단 · 구문 분석 · 어법 선택 · 지시어 · 단어는
    나눈 쪽으로 옮기고,
    섹션 전체를 설명하던 요지 · 흐름 · 독해 포인트 · 흐름 도식 · O/X는 비운다 (다시 [풀이 쓰기]).
    확인(★)이 풀린다. → 새 섹션 key."""
    row = get(con, uid)
    if row is None:
        raise UnitProblem("단원이 없어요")
    body = json.loads(row["body"])
    secs = body["sections"]
    idx = next((i for i, s in enumerate(secs) if s["key"] == key), None)
    if idx is None:
        raise UnitProblem("섹션을 찾지 못했어요")
    a = secs[idx]
    n = a["sents"]
    if not 2 <= at <= n:
        raise UnitProblem(f"{key}는 {n}문장이에요 — 2~{n}번 문장 앞에서 나눌 수 있어요")
    k = at - 1                                                     # 앞쪽 문장 수
    b = {"key": "", "title": " ".join((title or "").split())[:80], "sents": n - k,
         "text": a.get("text", [])[k:], "trans": a.get("trans", [])[k:] if a.get("trans") else [],
         "para": [p - k for p in a.get("para", []) if p > at]}
    for field in ("analysis", "grammar", "refs"):
        items = a.get(field) or []
        a[field] = [x for x in items if x["s"] < at]
        b[field] = [{**x, "s": x["s"] - k} for x in items if x["s"] >= at]
    a.update(sents=k, text=a.get("text", [])[:k], trans=a.get("trans", [])[:k] if a.get("trans") else [],
             para=[p for p in a.get("para", []) if p < at])
    for s in (a, b):
        for field in ("gist",):
            s[field] = ""
        for field in ("flow", "points", "chain", "ox"):
            s[field] = []
    secs.insert(idx + 1, b)
    # key: §n 꼴이면 차례대로 다시 매기고(단어 · 어법 총정리의 위치도 함께), 아니면 '<key>(2)'
    renum = all(s["key"] == "도입" or _SECT.fullmatch(s["key"]) for s in secs if s is not b)
    rename: dict[str, str] = {}
    if renum:
        i = 0
        for s in secs:
            if s is b or s["key"] != "도입":
                i += 1
                new = f"§{i}"
                if s is not b:
                    rename[s["key"]] = new
                s["key"] = new
    else:
        base, j = f"{key}(2)", 2
        while any(s["key"] == base for s in secs):
            j += 1
            base = f"{key}({j})"
        b["key"] = base
    for w in body.get("words") or []:
        old = w["sec"]
        if old == key and w["s"] >= at:
            w["sec"], w["s"] = b["key"], w["s"] - k
        else:
            w["sec"] = rename.get(old, old)
    for r in body.get("grammar_rules") or []:
        places = []
        for place in r["places"]:
            m = re.fullmatch(r"\s*(.+?)\s*[-·](\d+)\s*", place)
            if not m:
                places.append(place)
                continue
            sk, sn = m.group(1), int(m.group(2))
            if sk == key and sn >= at:
                places.append(f"{b['key']}-{sn - k}")
            else:
                places.append(f"{rename.get(sk, sk)}-{sn}")
        r["places"] = places
    _store(con, uid, body, keep_confirm=False)
    return b["key"]
