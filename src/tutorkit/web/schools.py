"""학교별 내신 기출 저장소 (서버) — 학교마다 출제 스타일이 달라서
시험지 · 경향 · 선생님 메모를 학교 단위로 따로 둔다 (2.0.0.dev24).

    schools        id · name · note (선생님이 적는 출제 스타일 메모)
    students.school_id  이 학생이 다니는 학교 → 보충 자료지 · 경향 연습의 기본 묶음이 그 학교
    papers / trend_items 의 grp = 학교 이름 (기존 '학교 · 학년' 묶음과 같은 자리 —
                       학교 이름으로 시험지를 올리면 이 학교의 것)

학교 이름이 학생과 이어져 있으므로 운영 DB에만 둔다 (학습 분석 DB · PC 내보내기에 넣지 않는다).
스타일 요약은 세어서 보여 줄 뿐 — 평가 문장을 지어내지 않는다.
"""

from __future__ import annotations

import json
import sqlite3

from .. import trends as T
from . import db


class SchoolProblem(ValueError):
    """만들거나 고칠 수 없음 — 화면에 그대로 보여 줄 한국어."""


def clean_name(name: str) -> str:
    return " ".join((name or "").split())[:30]


def items(con: sqlite3.Connection) -> list[sqlite3.Row]:
    return con.execute("SELECT s.*, (SELECT COUNT(*) FROM students st WHERE st.school_id = s.id) AS students, "
                       "(SELECT COUNT(*) FROM papers p WHERE p.grp = s.name) AS papers, "
                       "(SELECT COUNT(*) FROM trend_items t WHERE t.grp = s.name) AS questions "
                       "FROM schools s ORDER BY s.name").fetchall()


def get(con: sqlite3.Connection, sid: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM schools WHERE id = ?", (sid,)).fetchone()


def by_name(con: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM schools WHERE name = ?", (clean_name(name),)).fetchone()


def create(con: sqlite3.Connection, name: str, note: str = "") -> sqlite3.Row:
    name = clean_name(name)
    if not name:
        raise SchoolProblem("학교 이름을 적어 주세요")
    if by_name(con, name):
        raise SchoolProblem(f"'{name}'은 이미 있어요")
    sid = db.new_id("sc_", 6)
    con.execute("INSERT INTO schools (id, name, note, created_at) VALUES (?, ?, ?, ?)",
                (sid, name, note.strip()[:2000], db.now()))
    return get(con, sid)


def update(con: sqlite3.Connection, sid: str, *, name: str | None = None, note: str | None = None) -> None:
    """이름을 바꾸면 이 학교의 시험지 · 분류 줄의 묶음 이름도 같이 (한 트랜잭션)."""
    cur = get(con, sid)
    if cur is None:
        raise SchoolProblem("학교를 찾을 수 없어요")
    with db.Tx(con):
        if note is not None:
            con.execute("UPDATE schools SET note = ? WHERE id = ?", (note.strip()[:2000], sid))
        if name is not None:
            new = clean_name(name)
            if not new:
                raise SchoolProblem("학교 이름을 적어 주세요")
            if new != cur["name"]:
                if by_name(con, new):
                    raise SchoolProblem(f"'{new}'은 이미 있어요")
                con.execute("UPDATE schools SET name = ? WHERE id = ?", (new, sid))
                con.execute("UPDATE papers SET grp = ? WHERE grp = ?", (new, cur["name"]))
                con.execute("UPDATE trend_items SET grp = ? WHERE grp = ?", (new, cur["name"]))


def delete(con: sqlite3.Connection, sid: str) -> None:
    """학교만 지운다 — 시험지 · 분류는 그대로 두고(묶음 이름으로 남음), 학생의 학교만 비운다."""
    with db.Tx(con):
        con.execute("UPDATE students SET school_id = '' WHERE school_id = ?", (sid,))
        con.execute("DELETE FROM schools WHERE id = ?", (sid,))


def set_student_school(con: sqlite3.Connection, student_id: str, school_id: str) -> None:
    if school_id and get(con, school_id) is None:
        raise SchoolProblem("학교를 찾을 수 없어요")
    con.execute("UPDATE students SET school_id = ? WHERE id = ?", (school_id or "", student_id))


def students_of(con: sqlite3.Connection, sid: str) -> list[sqlite3.Row]:
    return con.execute("SELECT id, alias, active FROM students WHERE school_id = ? ORDER BY alias", (sid,)).fetchall()


def scope(school: sqlite3.Row) -> str:
    return "grp:" + school["name"]


def papers_of(con: sqlite3.Connection, school: sqlite3.Row) -> list[sqlite3.Row]:
    return con.execute("SELECT * FROM papers WHERE grp = ? ORDER BY ym DESC, created_at DESC",
                       (school["name"],)).fetchall()


def style(con: sqlite3.Connection, school: sqlite3.Row) -> dict:
    """이 학교의 출제 스타일 — 세어서 보여 줄 숫자만 (시험당 문항 수 · 서술형 비율 · 어법 비중 · 유형 · 어법 영역)."""
    rows = con.execute("SELECT * FROM trend_items WHERE grp = ?", (school["name"],)).fetchall()
    its = [T.Item(qtype=r["qtype"], grammar=json.loads(r["grammar"] or "[]"), kind=r["kind"],
                  group=r["grp"], ym=r["ym"], form=r["form"]) for r in rows]
    st = T.stats(its)
    exams = {(r["src"], r["ref"]) for r in rows}
    n = len(rows)
    written = sum(1 for r in rows if r["form"] == "서술형" or r["qtype"] == "서술형")
    grammar = sum(1 for r in rows if r["qtype"] == "어법")
    return {"st": st, "exams": len(exams), "questions": n, "per_exam": round(n / len(exams), 1) if exams else 0,
            "written_pct": round(100 * written / n) if n else 0, "grammar_pct": round(100 * grammar / n) if n else 0}


def scopes_for(con: sqlite3.Connection) -> list[tuple[str, str]]:
    return [(scope(s), s["name"]) for s in con.execute("SELECT * FROM schools ORDER BY name").fetchall()]


__all__ = ["SchoolProblem", "items", "get", "create", "update", "delete", "style"]
