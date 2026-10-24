"""학습 분석 DB (analytics.db) — 모든 학생의 행동을 이름 없이 모아, 어떤 콘텐츠가 도움이 되는지 판단하는 데 쓴다.

운영 DB(tutorkit.db)와 파일이 다르다. 학생은 ID('s_…')로만 나오고 ID ↔ 별칭 표는 운영 DB에만 있다.
과제 제목과 세트 이름에는 학생 별칭이 들어갈 수 있어서(예: '민지_보충') 넣지 않고, 세트는 해시(set_key)로만 둔다.
문항 글과 지문 문장도 넣지 않는다 (기출 원문 — 문항 내용은 PC의 문항 은행에서 qid로 찾는다).

    learners   학습자 ID · 처음 등록한 때
    contents   콘텐츠(과제) — 종류(lesson · homework) · 문항 수 · 원 지문 목록 · 세트 열쇠 · 마감 · 만든 때 ·
               만든 설정(params: 버전 · 대본 종류 · 목소리 · 쉬는 시간 · 길이 — 숫자와 이름뿐. video/buildinfo.py)
    assigned   누가 어떤 콘텐츠를 받았는지 — 완료율의 분모
    items      문항 — 내용 해시(qid) · 유형 · 원 지문 · 정답 번호 · 선지 수 · 출제 포인트(문장 번호 · 종류 · 어법 영역)
    events     행동 — 열기 · 결과 보기 · 다시 열기 · 시작 · 장면 · 질문 · 답 · 장면 이동 · 멈춤 · 재생 · 처음부터 다시 ·
               끝 · 제출 · 초기화 · 알림. 지우지 않고 쌓기만 한다 (학생 삭제 요청 때만 그 학생 것을 지움)

끝(finish) · 제출(submit) 이벤트에는 첫 시도 결과(답 · 점수)를 함께 적어 이 DB만으로 콘텐츠별 결과를 볼 수 있게 한다.
함수들은 학습 분석 DB를 'an'으로 붙인 연결(db.connect(운영, 분석))을 받는다.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator

from ..variants.model import QuestionSet
from ..video.buildinfo import from_page
from . import db

EVENT_TYPES = ("open", "result", "review", "start", "scene", "hold", "answer", "seek", "pause", "play", "again",
               "finish", "submit", "reset", "notice")


def set_key(set_id: str) -> str:
    """세트 ID → 짧은 해시. PC에서 같은 계산으로 문항 은행의 세트와 맞춰 볼 수 있다."""
    return hashlib.sha256(set_id.encode("utf-8")).hexdigest()[:16] if set_id else ""


def _points(q) -> list[dict]:
    """출제 포인트에서 위치(문장 번호) · 종류 · 영역만 — 지문 글(target · right · why)은 넣지 않는다."""
    out = []
    for p in q.meta.get("points") or []:
        if isinstance(p, dict):
            out.append({"s": p.get("s"), "kind": p.get("kind"), "tags": list(p.get("tags") or [])})
    return out


# ---------------------------------------------------------------------------
# 쓰기 — 운영 DB가 바뀔 때 함께 (같은 트랜잭션 안에서 부른다)
# ---------------------------------------------------------------------------
def add_learner(con: sqlite3.Connection, sid: str, since: str) -> None:
    con.execute("INSERT OR IGNORE INTO an.learners (id, since) VALUES (?, ?)", (sid, since))


def register_content(con: sqlite3.Connection, a: sqlite3.Row) -> None:
    """과제 한 개를 콘텐츠로 (문항 메타데이터 포함). 다시 불러도 같은 결과."""
    qs = QuestionSet.model_validate_json(a["qset"]).questions
    sources = list(dict.fromkeys(q.source for q in qs if q.source))
    params = json.dumps(from_page(a["page"]), sort_keys=True)     # 만든 설정 (수업 페이지에서 · 숙제와 옛 페이지는 {})
    con.execute("INSERT INTO an.contents (id, kind, items, sources, set_key, due, created_at, params) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET kind = excluded.kind, "
                "items = excluded.items, sources = excluded.sources, set_key = excluded.set_key, due = excluded.due, "
                "params = excluded.params",
                (a["id"], a["kind"], len(qs), json.dumps(sources, ensure_ascii=False), set_key(a["set_id"]),
                 a["due"], a["created_at"], params))
    con.execute("DELETE FROM an.items WHERE content = ?", (a["id"],))
    for n, q in enumerate(qs):
        con.execute("INSERT INTO an.items (content, n, qid, vtype, type_label, source, answer, options, points) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (a["id"], n, q.qid, q.vtype, q.type_label, q.source, q.answer, len(q.choices) or len(q.combos),
                     json.dumps(_points(q), ensure_ascii=False)))


def set_due(con: sqlite3.Connection, aid: str, due: str | None) -> None:
    con.execute("UPDATE an.contents SET due = ? WHERE id = ?", (due, aid))


def assign(con: sqlite3.Connection, aid: str, sid: str) -> None:
    con.execute("INSERT OR IGNORE INTO an.assigned (content, learner, at) VALUES (?, ?, ?)", (aid, sid, db.now()))


def log(con: sqlite3.Connection, learner: str, content: str, attempt: str | None, kind: str,
        q: int | None = None, t: float | None = None, data: dict | None = None) -> None:
    con.execute("INSERT INTO an.events (at, learner, content, attempt, type, q, t, data) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (db.now(), learner, content, attempt, kind, q, t, json.dumps(data or {}, ensure_ascii=False)))


def forget(con: sqlite3.Connection, sid: str) -> None:
    """학생 삭제 요청 — 그 학생의 행동 · 배정 · 학습자 줄을 지운다 (학습 분석 DB에서 지우는 유일한 경우)."""
    for table in ("events", "assigned"):
        con.execute(f"DELETE FROM an.{table} WHERE learner = ?", (sid,))
    con.execute("DELETE FROM an.learners WHERE id = ?", (sid,))


# ---------------------------------------------------------------------------
# 맞추기 · 옮기기 (서버를 켤 때 prepare가 부른다 — 여러 번 불러도 안전)
# ---------------------------------------------------------------------------
def backfill(con: sqlite3.Connection) -> None:
    """운영 DB에는 있는데 학습 분석 DB에 빠진 학습자 · 콘텐츠 · 배정을 채운다."""
    with db.Tx(con):
        con.execute("INSERT OR IGNORE INTO an.learners (id, since) SELECT id, created_at FROM main.students")
        have = {r[0] for r in con.execute("SELECT id FROM an.contents")}
        for a in con.execute("SELECT * FROM main.assignments").fetchall():
            if a["id"] not in have:
                register_content(con, a)
        con.execute("INSERT OR IGNORE INTO an.assigned (content, learner, at) "
                    "SELECT t.assignment_id, t.student_id, a.created_at FROM main.targets t "
                    "JOIN main.assignments a ON a.id = t.assignment_id")


def migrate_old_events(con: sqlite3.Connection) -> int:
    """2.0.0.dev4 저장소: 운영 DB 안의 events를 학습 분석 DB로 옮기고 운영 DB에서는 없앤다 → 옮긴 수."""
    if not db.has_table(con, "events"):
        return 0
    with db.Tx(con):
        n = con.execute("SELECT COUNT(*) FROM main.events").fetchone()[0]
        con.execute("INSERT INTO an.events (at, learner, content, attempt, type, q, t, data) "
                    "SELECT at, student_id, assignment_id, attempt_id, type, q, t, data FROM main.events ORDER BY id")
        con.execute("DROP TABLE main.events")
        db.set_meta(con, "schema", db.SCHEMA_VERSION)
    return n


# ---------------------------------------------------------------------------
# 읽기
# ---------------------------------------------------------------------------
def export(con: sqlite3.Connection, after: int = 0) -> Iterator[dict]:
    """행동 기록 내보내기 (JSONL 한 줄 = 한 행동) — 학생 ID · 콘텐츠 ID · 문항은 qid로."""
    qids: dict[str, dict[int, str]] = {}
    for r in con.execute("SELECT content, n, qid FROM an.items"):
        qids.setdefault(r["content"], {})[r["n"]] = r["qid"]
    for e in con.execute("SELECT * FROM an.events WHERE id > ? ORDER BY id", (after,)):
        q = e["q"]
        yield {"id": e["id"], "at": e["at"], "learner": e["learner"], "content": e["content"], "type": e["type"],
               "q": q, "qid": qids.get(e["content"], {}).get(q) if q is not None else None, "t": e["t"],
               "data": json.loads(e["data"])}


def snapshot(con: sqlite3.Connection) -> dict:
    """콘텐츠 · 문항 · 배정 · 학습자 전체 (작다) — PC의 data/analytics/contents.json."""
    items: dict[str, list[dict]] = {}
    for r in con.execute("SELECT * FROM an.items ORDER BY content, n"):
        items.setdefault(r["content"], []).append(
            {"n": r["n"], "qid": r["qid"], "vtype": r["vtype"], "type_label": r["type_label"], "source": r["source"],
             "answer": r["answer"], "options": r["options"], "points": json.loads(r["points"])})
    assigned: dict[str, list[str]] = {}
    for r in con.execute("SELECT content, learner FROM an.assigned ORDER BY content, learner"):
        assigned.setdefault(r["content"], []).append(r["learner"])
    contents = [{"id": r["id"], "kind": r["kind"], "items": items.get(r["id"], []), "sources": json.loads(r["sources"]),
                 "set_key": r["set_key"], "due": r["due"], "created_at": r["created_at"],
                 "params": json.loads(r["params"]), "assigned": assigned.get(r["id"], [])}
                for r in con.execute("SELECT * FROM an.contents ORDER BY created_at")]
    learners = [{"id": r["id"], "since": r["since"]} for r in con.execute("SELECT * FROM an.learners ORDER BY since")]
    return {"contents": contents, "learners": learners}


def stats(con: sqlite3.Connection) -> dict:
    one = lambda q: con.execute(q).fetchone()[0]  # noqa: E731
    types = {r["type"]: r["n"] for r in con.execute("SELECT type, COUNT(*) AS n FROM an.events GROUP BY type")}
    return {"learners": one("SELECT COUNT(*) FROM an.learners"), "contents": one("SELECT COUNT(*) FROM an.contents"),
            "questions": one("SELECT COUNT(*) FROM an.items"), "events": sum(types.values()), "types": types,
            "first": one("SELECT MIN(at) FROM an.events"), "last": one("SELECT MAX(at) FROM an.events")}


def rewatched_scenes(con: sqlite3.Connection, sid: str, aid: str) -> list[tuple[int, int]]:
    """수업 페이지에서 두 번 이상 본 장면 [(장면 번호 1부터, 본 횟수)]."""
    seen: dict[int, int] = {}
    for r in con.execute("SELECT data FROM an.events WHERE learner = ? AND content = ? AND type = 'scene'", (sid, aid)):
        k = json.loads(r["data"]).get("k")
        if isinstance(k, int):
            seen[k] = seen.get(k, 0) + 1
    return sorted((k + 1, n) for k, n in seen.items() if n > 1)


def recent(con: sqlite3.Connection, sid: str, limit: int = 30) -> list[sqlite3.Row]:
    """화면용 최근 활동 — 장면 · 질문 표시 같은 세부 행동은 빼고 (학습 분석 DB에는 남아 있음)."""
    return con.execute("SELECT e.*, a.title FROM an.events e JOIN main.assignments a ON a.id = e.content "
                       "WHERE e.learner = ? AND e.type NOT IN ('scene', 'hold', 'play', 'pause') "
                       "ORDER BY e.id DESC LIMIT ?", (sid, limit)).fetchall()
