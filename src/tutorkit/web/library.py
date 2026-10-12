"""서버의 지문 · 초안 — 폰에서 올린 지문 JSON과, 그것으로 만든 수업 페이지 · 변형 숙제(배정 전 초안).

지문에는 기출 원문 · 해석이 들어 있어 선생님 화면에서만 다룬다 (학생 화면 · 학습 분석 DB에는 넣지 않음).
"""

from __future__ import annotations

import json
import re
import sqlite3

from ..io import Loaded
from ..variants.model import QuestionSet
from . import builder, db

NAME_RE = re.compile(r"[^0-9A-Za-z가-힣_.\- ]+")


def clean_name(name: str) -> str:
    """'02_first_speech.json' → '02_first_speech' (파일 이름으로 쓸 수 있는 글자만, 40자)."""
    name = name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if name.lower().endswith((".json", ".txt")):
        name = name.rsplit(".", 1)[0]
    name = NAME_RE.sub("_", name).strip(" ._-")
    return name[:40] or f"지문_{db.today_kst()}"


def save_passage(con: sqlite3.Connection, name: str, text: str) -> tuple[sqlite3.Row, bool]:
    """지문 저장 — 같은 이름이면 바꾼다. 형식이 틀리면 builder.BuildError. → (행, 새로 만들었는지)."""
    name = clean_name(name)
    L = builder.read_passage(text, name)
    p = L.passage
    problems = builder.check(L)
    body = json.dumps(json.loads(text.lstrip("﻿")), ensure_ascii=False)
    title = f"{p.ref} · {p.title}" if p.title else p.ref
    lic = p.effective_license or ""
    now = db.now()
    old = con.execute("SELECT id FROM passages WHERE name = ?", (name,)).fetchone()
    with db.Tx(con):
        if old:
            con.execute("UPDATE passages SET title = ?, body = ?, license = ?, has_anim = ?, problems = ?, "
                        "updated_at = ? WHERE id = ?",
                        (title, body, lic, int(builder.has_anim(L)), json.dumps(problems, ensure_ascii=False), now,
                         old["id"]))
            pid = old["id"]
        else:
            pid = db.new_id("p_", 8)
            con.execute("INSERT INTO passages (id, name, title, body, license, has_anim, problems, created_at, "
                        "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (pid, name, title, body, lic, int(builder.has_anim(L)),
                         json.dumps(problems, ensure_ascii=False), now, now))
    return passage(con, pid), old is None


def passages(con: sqlite3.Connection) -> list[sqlite3.Row]:
    return con.execute("SELECT id, name, title, license, has_anim, problems, created_at, updated_at FROM passages "
                       "ORDER BY updated_at DESC").fetchall()


def passage(con: sqlite3.Connection, pid: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM passages WHERE id = ?", (pid,)).fetchone()


def loaded(row: sqlite3.Row) -> Loaded:
    return builder.read_passage(row["body"], row["name"])


def problems(row: sqlite3.Row) -> list[dict]:
    return json.loads(row["problems"] or "[]")


def delete_passage(con: sqlite3.Connection, pid: str) -> None:
    con.execute("DELETE FROM passages WHERE id = ?", (pid,))


def pool(con: sqlite3.Connection) -> list[Loaded]:
    """리포트의 '다음 지문 제안'에 쓰는 후보 — 올려 둔 지문 전부 (읽을 수 없는 것은 뺌)."""
    out = []
    for r in con.execute("SELECT * FROM passages ORDER BY updated_at DESC"):
        try:
            out.append(loaded(r))
        except builder.BuildError:
            continue
    return out


def by_ref(con: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    """지문 ref('2022.11 고1 21번') → 행 — 리포트의 제안에서 지문으로 바로 가려고."""
    out = {}
    for r in con.execute("SELECT * FROM passages"):
        try:
            out[loaded(r).passage.ref] = r
        except builder.BuildError:
            continue
    return out


# ---------------------------------------------------------------------------
# 초안 — 만든 뒤 미리보기(★)하고 배정하면 과제가 된다
# ---------------------------------------------------------------------------
def save_draft(con: sqlite3.Connection, kind: str, passage_id: str | None, title: str, qset: QuestionSet,
               page: str | None, info: dict) -> str:
    did = db.new_id("d_", 8)
    con.execute("INSERT INTO drafts (id, passage_id, kind, title, set_id, qset, page, info, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (did, passage_id, kind, " ".join(title.split())[:80], qset.set_id or "",
                 qset.model_dump_json(by_alias=True), page, json.dumps(info, ensure_ascii=False), db.now()))
    return did


def draft(con: sqlite3.Connection, did: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM drafts WHERE id = ?", (did,)).fetchone()


def drafts(con: sqlite3.Connection, limit: int = 20) -> list[sqlite3.Row]:
    """배정하지 않은 최근 초안."""
    return con.execute("SELECT id, passage_id, kind, title, set_id, info, created_at FROM drafts "
                       "WHERE assignment_id IS NULL ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()


def draft_info(row: sqlite3.Row) -> dict:
    return json.loads(row["info"] or "{}")


def mark_assigned(con: sqlite3.Connection, did: str, aid: str) -> None:
    con.execute("UPDATE drafts SET assignment_id = ? WHERE id = ?", (aid, did))


def delete_draft(con: sqlite3.Connection, did: str) -> None:
    con.execute("DELETE FROM drafts WHERE id = ? AND assignment_id IS NULL", (did,))


def as_assignment(row: sqlite3.Row) -> dict:
    """초안을 과제 화면 함수(lesson_page · homework_page)에 넘기는 모양으로 — 미리보기용."""
    return {"id": row["id"], "kind": row["kind"], "title": row["title"], "set_id": row["set_id"],
            "qset": row["qset"], "page": row["page"], "show_answers": 1, "due": None, "active": 1}
