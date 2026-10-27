"""단원 워크북 (서버) — 폰 · 노트북에서 단원 JSON을 올리고, 선생님이 확인(★)한 뒤 PDF · 온라인 숙제로.

    units   name · title · body(JSON) · problems(검사 결과) · confirmed_at
    교과서 본문(`text`)이 들어 있을 수 있으니 선생님 화면에서만 다룬다 (학생 화면 · 학습 분석 DB에는 넣지 않음).

확인(★): '의미 한 줄' · 구문 분석 · 흐름은 Claude가 쓴 풀이라 선생님이 읽고 [확인했어요]를 눌러야 PDF · 숙제를 만든다.
같은 이름으로 다시 올리면 확인이 풀린다 (JSON에 "confirmed": true가 있으면 그대로 — PC에서 확인하고 올린 경우).
"""

from __future__ import annotations

import json
import sqlite3

from .. import workbook as WB
from ..rules import Context, Scope, run
from . import builder, db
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
