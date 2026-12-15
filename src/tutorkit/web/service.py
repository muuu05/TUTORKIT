"""웹 서비스의 일 — 학생 · 과제 · 시도, 그리고 학습 분석 DB에 남기는 행동. 화면(views)과 API가 같은 함수를 쓴다.

과제 두 종류
    lesson     누르는 수업 페이지 (video anim · passage --play) — 페이지가 행동을 보내고, 서버가 다시 채점
    homework   변형 문제 숙제 — 답을 고를 때마다 저장, 제출하면 서버가 채점 (정답은 제출 뒤에만)

운영 DB(시도 · 점수)와 학습 분석 DB(행동)는 같은 트랜잭션으로 함께 바뀐다 (analytics.py).
'다시 본 기록'(replays) = 수업 페이지의 처음부터 다시 · 뒤로 돌아가기, 끝낸 뒤 다시 열기.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

from ..variants.model import CIRCLED, QuestionSet
from . import analytics, db
from .security import code_hash, new_code

LESSON_EVENTS = {"start", "scene", "hold", "answer", "seek", "pause", "play", "again", "finish"}
MAX_EVENTS = 300


class ServiceError(ValueError):
    pass


# ---------------------------------------------------------------------------
# 학생
# ---------------------------------------------------------------------------
def pepper(con: sqlite3.Connection) -> str:
    p = db.get_meta(con, "code_pepper")
    if not p:
        raise ServiceError("서버가 초기화되지 않음 — tutorkit web init")
    return p


def clean_alias(alias: str) -> str:
    a = " ".join((alias or "").split())
    if not a or len(a) > 20:
        raise ServiceError("별칭은 1~20자 (실명 대신 별칭)")
    if any(ch in a for ch in "/\\<>\"'`"):
        raise ServiceError("별칭에 쓸 수 없는 글자가 있음")
    return a


def add_student(con: sqlite3.Connection, alias: str) -> tuple[sqlite3.Row, str]:
    """학생 추가 → (학생, 코드). 코드는 이때 한 번만 알 수 있다."""
    alias = clean_alias(alias)
    if con.execute("SELECT 1 FROM students WHERE alias = ?", (alias,)).fetchone():
        raise ServiceError(f"이미 있는 별칭: {alias}")
    pp = pepper(con)
    for _ in range(20):
        code = new_code()
        h = code_hash(pp, code)
        if not con.execute("SELECT 1 FROM students WHERE code_hash = ?", (h,)).fetchone():
            break
    sid = db.new_id("s_")
    t = db.now()
    with db.Tx(con):
        con.execute("INSERT INTO students (id, alias, code_hash, created_at) VALUES (?, ?, ?, ?)", (sid, alias, h, t))
        analytics.add_learner(con, sid, t)
    return student(con, sid), code


def reissue_code(con: sqlite3.Connection, sid: str) -> str:
    pp = pepper(con)
    for _ in range(20):
        code = new_code()
        h = code_hash(pp, code)
        if not con.execute("SELECT 1 FROM students WHERE code_hash = ?", (h,)).fetchone():
            with db.Tx(con):
                # ver를 올리면 이전 코드로 들어와 있던 기기도 나가진다 — 그 기기들의 알림도 끊는다
                con.execute("UPDATE students SET code_hash = ?, ver = ver + 1 WHERE id = ?", (h, sid))
                con.execute("DELETE FROM push_subs WHERE student_id = ?", (sid,))
            return code
    raise ServiceError("코드를 만들지 못함")


def delete_student(con: sqlite3.Connection, sid: str) -> None:
    """학생 삭제 — 배정 · 시도 · 알림 주소 · 학습 분석 DB의 행동 기록까지 모두 (되돌릴 수 없음)."""
    with db.Tx(con):
        for table in ("attempts", "targets", "push_subs", "notices", "vocab_plans", "vocab_cards", "vocab_days"):
            con.execute(f"DELETE FROM {table} WHERE student_id = ?", (sid,))
        con.execute("DELETE FROM students WHERE id = ?", (sid,))
        analytics.forget(con, sid)


def student(con: sqlite3.Connection, sid: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM students WHERE id = ?", (sid,)).fetchone()


def student_by_alias(con: sqlite3.Connection, alias: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM students WHERE alias = ?", (" ".join(alias.split()),)).fetchone()


def set_active(con: sqlite3.Connection, sid: str, active: bool) -> None:
    con.execute("UPDATE students SET active = ?, ver = ver + 1 WHERE id = ?", (int(active), sid))


def student_by_code(con: sqlite3.Connection, code: str) -> sqlite3.Row | None:
    row = con.execute("SELECT * FROM students WHERE code_hash = ?", (code_hash(pepper(con), code),)).fetchone()
    return row if row and row["active"] else None


def students(con: sqlite3.Connection, active_only: bool = False) -> list[sqlite3.Row]:
    q = "SELECT * FROM students" + (" WHERE active = 1" if active_only else "") + " ORDER BY alias"
    return con.execute(q).fetchall()


# ---------------------------------------------------------------------------
# 과제
# ---------------------------------------------------------------------------
def objective_only(qset: QuestionSet) -> tuple[QuestionSet, int]:
    """숙제에서 서술형은 뺀다 (손으로 쓰는 문항은 PDF로). → (세트, 뺀 수)."""
    keep = [q for q in qset.questions if q.choice_style != "write" and q.answer is not None]
    dropped = len(qset.questions) - len(keep)
    if not dropped:
        return qset, 0
    qs = []
    for i, q in enumerate(keep, 1):
        qs.append(q.model_copy(update={"no": i}))
    return qset.model_copy(update={"questions": qs, "name": f"{qset.name}_온라인", "set_id": ""}), dropped


def create_assignment(con: sqlite3.Connection, kind: str, title: str, qset: QuestionSet, page: str | None = None,
                      aliases: list[str] | None = None, due: str | None = None,
                      show_answers: bool = True) -> tuple[str, list[str]]:
    """과제 만들기 → (과제 ID, 없는 별칭 목록)."""
    if kind not in ("lesson", "homework"):
        raise ServiceError("kind는 lesson 또는 homework")
    if kind == "lesson" and not page:
        raise ServiceError("수업 페이지(HTML)가 없음")
    if kind == "homework":
        if not qset.questions:
            raise ServiceError("숙제에 문항이 없음")
        if any(q.choice_style == "write" or q.answer is None for q in qset.questions):
            raise ServiceError("숙제에는 선택형 문항만 (서술형은 objective_only로 빼고 올림)")
    title = " ".join((title or qset.name).split())[:80]
    if due and not _is_date(due):
        raise ServiceError("마감은 YYYY-MM-DD")
    aid = db.new_id("", 8)
    missing: list[str] = []
    with db.Tx(con):
        con.execute("INSERT INTO assignments (id, kind, title, set_id, qset, page, show_answers, due, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (aid, kind, title, qset.set_id, qset.model_dump_json(by_alias=True), page,
                     int(show_answers), due or None, db.now()))
        analytics.register_content(con, assignment(con, aid))
        for a in aliases or []:
            s = student_by_alias(con, a)
            if s is None:
                missing.append(a)
                continue
            con.execute("INSERT OR IGNORE INTO targets VALUES (?, ?)", (aid, s["id"]))
            analytics.assign(con, aid, s["id"])
    return aid, missing


def _is_date(s: str) -> bool:
    import datetime as dt

    try:
        dt.date.fromisoformat(s)
        return True
    except ValueError:
        return False


def assignment(con: sqlite3.Connection, aid: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM assignments WHERE id = ?", (aid,)).fetchone()


def assignments(con: sqlite3.Connection, active_only: bool = True) -> list[sqlite3.Row]:
    q = ("SELECT id, kind, title, set_id, show_answers, due, created_at, active FROM assignments"
         + (" WHERE active = 1" if active_only else "") + " ORDER BY created_at DESC")
    return con.execute(q).fetchall()


def qset_of(row: sqlite3.Row) -> QuestionSet:
    return QuestionSet.model_validate_json(row["qset"])


def targets(con: sqlite3.Connection, aid: str) -> list[sqlite3.Row]:
    return con.execute("SELECT s.* FROM targets t JOIN students s ON s.id = t.student_id "
                       "WHERE t.assignment_id = ? ORDER BY s.alias", (aid,)).fetchall()


def add_targets(con: sqlite3.Connection, aid: str, sids: list[str]) -> list[str]:
    """학생 더하기 → 새로 받은 학생 ID (이미 받은 학생은 빼고)."""
    added = []
    with db.Tx(con):
        for sid in sids:
            if con.execute("INSERT OR IGNORE INTO targets VALUES (?, ?)", (aid, sid)).rowcount:
                added.append(sid)
            analytics.assign(con, aid, sid)
    return added


def update_assignment(con: sqlite3.Connection, aid: str, **fields) -> None:
    allowed = {"title", "due", "active", "show_answers"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if "due" in sets and sets["due"] and not _is_date(sets["due"]):
        raise ServiceError("마감은 YYYY-MM-DD")
    with db.Tx(con):
        for k, v in sets.items():
            con.execute(f"UPDATE assignments SET {k} = ? WHERE id = ?", (v if v != "" else None, aid))
        if "due" in sets:
            analytics.set_due(con, aid, sets["due"] or None)


def student_assignments(con: sqlite3.Connection, sid: str) -> list[dict]:
    """학생의 과제 목록 — 받은 과제 + 스스로 연 과제, 상태와 함께."""
    rows = con.execute(
        "SELECT a.id, a.kind, a.title, a.due, a.created_at, a.active, "
        "       t.student_id IS NOT NULL AS assigned, "
        "       at.finished_at, at.score, at.total, at.started_at "
        "FROM assignments a "
        "LEFT JOIN targets t ON t.assignment_id = a.id AND t.student_id = :sid "
        "LEFT JOIN attempts at ON at.assignment_id = a.id AND at.student_id = :sid "
        "WHERE a.active = 1 AND (t.student_id IS NOT NULL OR at.id IS NOT NULL) "
        "ORDER BY a.created_at DESC", {"sid": sid}).fetchall()
    return [dict(r) | {"status": _status(r["started_at"], r["finished_at"])} for r in rows]


def _status(started: str | None, finished: str | None) -> str:
    return "done" if finished else ("doing" if started else "todo")


# ---------------------------------------------------------------------------
# 시도 (운영 DB) + 행동 (학습 분석 DB)
# ---------------------------------------------------------------------------
def attempt(con: sqlite3.Connection, aid: str, sid: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM attempts WHERE assignment_id = ? AND student_id = ?", (aid, sid)).fetchone()


REVIEW_AFTER = 60          # 끝낸 지 이만큼(초) 지나서 다시 열어야 '다시 봄' (제출 직후 결과 화면은 세지 않음)


def open_attempt(con: sqlite3.Connection, a: sqlite3.Row, sid: str) -> sqlite3.Row:
    """과제를 열 때 — 시도가 없으면 만들고, 끝낸 뒤 다시 열면 '다시 봄'으로 센다. 여는 행동을 학습 분석 DB에 남긴다."""
    t = db.now()
    with db.Tx(con):
        row = attempt(con, a["id"], sid)
        if row is None:
            con.execute("INSERT INTO attempts (id, assignment_id, student_id, started_at, updated_at, total) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (db.new_id("t_"), a["id"], sid, t, t, len(qset_of(a).questions)))
            kind = "open"
        else:
            if not row["finished_at"]:
                kind = "open"
            elif (db.parse(t) - db.parse(row["finished_at"])).total_seconds() < REVIEW_AFTER:
                kind = "result"                              # 제출·끝 직후 결과 보기
            else:
                kind = "review"
            con.execute("UPDATE attempts SET updated_at = ?, replays = replays + ? WHERE id = ?",
                        (t, 1 if kind == "review" else 0, row["id"]))
        row = attempt(con, a["id"], sid)
        _event(con, row, kind, t=None, q=None, data={})
    return row


def _event(con, att: sqlite3.Row, kind: str, t: float | None, q: int | None, data: dict) -> None:
    analytics.log(con, att["student_id"], att["assignment_id"], att["id"], kind, q=q, t=t, data=data)


def _result(first: dict, qs) -> dict:
    """첫 시도 결과 — 끝 · 제출 이벤트에 함께 적는다 (학습 분석 DB만으로 콘텐츠별 결과를 보려고)."""
    score = sum(1 for k, v in first.items() if int(k) < len(qs) and v == qs[int(k)].answer)
    return {"score": score, "total": len(qs), "first": {k: first[k] for k in sorted(first, key=int)}}


def _num(x, cast=float):
    try:
        return cast(x)
    except (TypeError, ValueError):
        return None


def lesson_events(con: sqlite3.Connection, a: sqlite3.Row, sid: str, events: list[dict]) -> dict:
    """수업 페이지가 보낸 행동들 → 학습 분석 DB에 쌓고, 시도(첫 시도의 답 · 다시 본 횟수 · 끝)를 고친다."""
    if a["kind"] != "lesson":
        raise ServiceError("수업 페이지 과제가 아님")
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        raise ServiceError("events 목록이 올바르지 않음")
    qs = qset_of(a).questions
    with db.Tx(con):
        att = attempt(con, a["id"], sid)
        if att is None:
            raise ServiceError("과제를 먼저 열어야 함")
        first = json.loads(att["first"])
        answers = json.loads(att["answers"])
        was_finished = att["finished_at"] is not None
        replays, finished, stored = 0, att["finished_at"], 0
        for ev in events:
            if not isinstance(ev, dict) or ev.get("type") not in LESSON_EVENTS:
                continue
            kind = ev["type"]
            t = _num(ev.get("t"))
            q = _num(ev.get("q"), int)
            data: dict = {}
            if kind in ("answer", "hold") and (q is None or not 0 <= q < len(qs)):
                continue
            if kind == "answer":
                choice = _num(ev.get("choice"), int)
                n = len(qs[q].choices) or len(qs[q].combos) or 5
                if choice is None or not 0 <= choice < n:
                    continue
                ok = choice == qs[q].answer                       # 서버가 다시 채점 (페이지의 판정은 믿지 않음)
                is_first = not finished and str(q) not in first       # 끝낸 뒤 다시 본 답은 첫 시도가 아님
                if is_first:
                    first[str(q)] = choice
                answers[str(q)] = choice
                data = {"choice": choice, "correct": ok, "first": is_first}
            elif kind == "seek":
                frm, to = _num(ev.get("from")), _num(ev.get("to"))
                if frm is None or to is None:
                    continue
                back = to < frm - 1.0
                replays += int(back)
                data = {"from": round(frm, 2), "to": round(to, 2), "back": back}
            elif kind == "again":
                replays += 1
            elif kind == "scene":
                k = _num(ev.get("k"), int)
                if k is None:
                    continue
                data = {"k": k}
            elif kind == "finish" and not finished:
                finished = db.now()
                data = _result(first, qs)                         # 처음 끝낸 순간의 첫 시도 결과
            _event(con, att, kind, t=None if t is None else round(t, 2), q=q if kind in ("answer", "hold") else None,
                   data=data)
            stored += 1
        newly = bool(finished) and not was_finished
        score = sum(1 for k, v in first.items() if v == qs[int(k)].answer) if newly else att["score"]
        con.execute("UPDATE attempts SET first = ?, answers = ?, replays = replays + ?, finished_at = ?, score = ?, "
                    "updated_at = ? WHERE id = ?",
                    (json.dumps(first), json.dumps(answers), replays, finished, score, db.now(), att["id"]))
    return {"stored": stored, "finished": bool(finished)}


def save_answer(con: sqlite3.Connection, a: sqlite3.Row, sid: str, q: int, choice: int | None) -> None:
    """숙제: 고를 때마다 저장 (제출 전까지 바꿀 수 있음)."""
    if a["kind"] != "homework":
        raise ServiceError("숙제가 아님")
    qs = qset_of(a).questions
    if not isinstance(q, int) or not 0 <= q < len(qs):
        raise ServiceError("문항 번호가 올바르지 않음")
    n = len(qs[q].choices) or len(qs[q].combos)
    if choice is not None and (not isinstance(choice, int) or not 0 <= choice < n):
        raise ServiceError("선택지 번호가 올바르지 않음")
    with db.Tx(con):
        att = attempt(con, a["id"], sid)
        if att is None:
            raise ServiceError("과제를 먼저 열어야 함")
        if att["finished_at"]:
            raise ServiceError("이미 제출한 숙제")
        answers = json.loads(att["answers"])
        prev = answers.get(str(q))
        if choice is None:
            answers.pop(str(q), None)
        else:
            answers[str(q)] = choice
        con.execute("UPDATE attempts SET answers = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(answers), db.now(), att["id"]))
        _event(con, att, "answer", t=None, q=q, data={"choice": choice, "prev": prev})


def submit(con: sqlite3.Connection, a: sqlite3.Row, sid: str) -> dict:
    """숙제 제출 → 서버 채점. 한 번만 (다시 풀게 하려면 선생님이 초기화)."""
    if a["kind"] != "homework":
        raise ServiceError("숙제가 아님")
    qs = qset_of(a).questions
    with db.Tx(con):
        att = attempt(con, a["id"], sid)
        if att is None:
            raise ServiceError("과제를 먼저 열어야 함")
        if att["finished_at"]:
            return {"score": att["score"], "total": att["total"], "already": True}
        answers = json.loads(att["answers"])
        score = sum(1 for i, q in enumerate(qs) if answers.get(str(i)) == q.answer)
        t = db.now()
        con.execute("UPDATE attempts SET finished_at = ?, score = ?, total = ?, first = answers, updated_at = ? "
                    "WHERE id = ?", (t, score, len(qs), t, att["id"]))
        _event(con, att, "submit", t=None, q=None, data=_result(answers, qs))
    return {"score": score, "total": len(qs), "already": False}


def reset_attempt(con: sqlite3.Connection, aid: str, sid: str) -> None:
    """선생님: 다시 풀게 하기 — 시도만 지우고, 학습 분석 DB의 행동 기록은 남긴다."""
    with db.Tx(con):
        att = attempt(con, aid, sid)
        if att is None:
            return
        _event(con, att, "reset", t=None, q=None, data={"score": att["score"], "finished_at": att["finished_at"]})
        con.execute("DELETE FROM attempts WHERE id = ?", (att["id"],))


# ---------------------------------------------------------------------------
# 선생님 화면용 요약
# ---------------------------------------------------------------------------
@dataclass
class Row:
    sid: str
    alias: str
    assigned: bool
    status: str                 # todo · doing · done
    score: float | None = None
    total: int | None = None
    finished_at: str | None = None
    updated_at: str | None = None
    replays: int = 0
    first: dict = field(default_factory=dict)


def status_rows(con: sqlite3.Connection, aid: str) -> list[Row]:
    """과제의 학생별 상태 — 받은 학생 전부 + 받지 않았는데 푼 학생."""
    rows = con.execute(
        "SELECT s.id, s.alias, t.student_id IS NOT NULL AS assigned, at.started_at, at.finished_at, at.score, "
        "       at.total, at.updated_at, at.replays, at.first "
        "FROM students s "
        "LEFT JOIN targets t ON t.student_id = s.id AND t.assignment_id = :a "
        "LEFT JOIN attempts at ON at.student_id = s.id AND at.assignment_id = :a "
        "WHERE t.student_id IS NOT NULL OR at.id IS NOT NULL ORDER BY s.alias", {"a": aid}).fetchall()
    return [Row(r["id"], r["alias"], bool(r["assigned"]), _status(r["started_at"], r["finished_at"]), r["score"],
                r["total"], r["finished_at"], r["updated_at"], r["replays"] or 0,
                json.loads(r["first"]) if r["first"] else {}) for r in rows]


def summary(rows: list[Row]) -> dict:
    assigned = [r for r in rows if r.assigned]
    return {"assigned": len(assigned), "done": sum(r.status == "done" for r in assigned),
            "doing": sum(r.status == "doing" for r in assigned), "todo": sum(r.status == "todo" for r in assigned),
            "extra": sum(not r.assigned for r in rows)}


def passed(score: float | None, total: int | None, pass_wrong: int | None) -> bool | None:
    """통과 기준(틀린 개수 pass_wrong개까지 통과 — 단어 시험, dev59)이 있는 세트의 결과 → 통과했는지.
    기준이 없거나 아직 점수가 없으면 None. 안 푼 문항도 틀린 것으로 센다(점수 = 첫 답이 맞은 수)."""
    if pass_wrong is None or score is None or not total:
        return None
    return total - score <= pass_wrong


def item_stats(con: sqlite3.Connection, a: sqlite3.Row) -> list[dict]:
    """문항별 정답률 · 선택 분포 (끝낸 시도의 첫 답 기준)."""
    qs = qset_of(a).questions
    done = [json.loads(r["first"]) for r in con.execute(
        "SELECT first FROM attempts WHERE assignment_id = ? AND finished_at IS NOT NULL", (a["id"],))]
    out = []
    for i, q in enumerate(qs):
        n = len(q.choices) or len(q.combos) or 5
        dist = [0] * n
        answered = 0
        for f in done:
            c = f.get(str(i))
            if c is not None and 0 <= c < n:
                dist[c] += 1
                answered += 1
        right = dist[q.answer] if q.answer is not None and q.answer < n else 0
        out.append({"no": i + 1, "qid": q.qid, "type_label": q.type_label, "source": q.source, "stem": q.stem,
                    "answer": q.answer, "n": len(done), "answered": answered, "right": right,
                    "rate": (right / len(done)) if done else None, "dist": dist})
    return out


def student_history(con: sqlite3.Connection, sid: str) -> list[dict]:
    rows = con.execute(
        "SELECT a.id, a.kind, a.title, a.due, a.qset, t.student_id IS NOT NULL AS assigned, at.started_at, "
        "       at.finished_at, at.score, at.total, at.replays, at.first "
        "FROM assignments a "
        "LEFT JOIN targets t ON t.assignment_id = a.id AND t.student_id = :s "
        "LEFT JOIN attempts at ON at.assignment_id = a.id AND at.student_id = :s "
        "WHERE t.student_id IS NOT NULL OR at.id IS NOT NULL ORDER BY a.created_at DESC", {"s": sid}).fetchall()
    out = []
    for r in rows:
        qs = QuestionSet.model_validate_json(r["qset"]).questions
        first = json.loads(r["first"]) if r["first"] else {}
        wrong = []
        if r["finished_at"]:
            for i, q in enumerate(qs):
                c = first.get(str(i))
                if q.answer is None or isinstance(c, list):          # 서술형(종이 점수)은 '틀린 문항' 목록에서 뺀다
                    continue
                if c != q.answer:
                    wrong.append({"no": i + 1, "type_label": q.type_label, "stem": q.stem,
                                  "chosen": CIRCLED[c] if c is not None and c < 5 else "–",
                                  "answer": CIRCLED[q.answer] if q.answer is not None else "–"})
        scenes = analytics.rewatched_scenes(con, sid, r["id"]) if r["kind"] == "lesson" else []
        out.append(dict(r) | {"status": _status(r["started_at"], r["finished_at"]), "wrong": wrong,
                              "scenes": scenes})
    return out


def recent_events(con: sqlite3.Connection, sid: str, limit: int = 30) -> list[sqlite3.Row]:
    return analytics.recent(con, sid, limit)


# ---------------------------------------------------------------------------
# 동기화 (PC의 tutorkit web sync)
# ---------------------------------------------------------------------------
def _response(v):
    """시도에 적힌 답 → 기록 파일 모양: 선택형 0~4 → 1~5, 서술형 [점수, 만점] 그대로 (종이 답), 없으면 None."""
    if isinstance(v, list):
        return v
    return v + 1 if isinstance(v, int) else None


def finished_records(con: sqlite3.Connection) -> list[dict]:
    """끝낸 시도 → tutorkit 기록 파일 한 줄 모양 (date · set · responses 1~5/None) + 시도 ID."""
    out = []
    for r in con.execute("SELECT at.*, s.alias, a.set_id, a.kind FROM attempts at "
                         "JOIN students s ON s.id = at.student_id JOIN assignments a ON a.id = at.assignment_id "
                         "WHERE at.finished_at IS NOT NULL ORDER BY at.finished_at"):
        first = json.loads(r["first"])
        responses = [_response(first.get(str(i))) for i in range(r["total"] or 0)]
        out.append({"attempt": r["id"], "student": r["alias"], "student_id": r["student_id"], "kind": r["kind"],
                    "set": r["set_id"], "date": db.kst_date(r["finished_at"]), "responses": responses,
                    "replays": r["replays"]})
    return out


# ---------------------------------------------------------------------------
# 종이 답 입력 (2.0.0.dev23) — 종이로 푼 시험 · 워크북 · 보충 자료지의 답을 선생님이 넣으면 서버가 채점
# ---------------------------------------------------------------------------
def record_paper(con: sqlite3.Connection, qset: QuestionSet, sid: str, answers: dict[int, object], title: str,
                 date: str) -> str:
    """→ 과제 ID. qset은 문항 은행에 저장된 세트(set_id 있음).
    answers: 문항 순서(0부터) → 선택 0~n-1 · 서술형 [점수, 만점] · None.

    학생 화면에는 보이지 않는 과제(active=0, paper=1)로 넣고 끝낸 시도 하나를 적는다 — 리포트 · 학부모 분석지 ·
    PC 동기화(web sync)가 온라인 숙제와 똑같이 센다. 채점은 서버가 세트의 정답으로 (입력한 판정을 믿지 않음)."""
    if not qset.set_id:
        raise ServiceError("문항 은행에 저장된 세트만 (set_id 없음)")
    if student(con, sid) is None:
        raise ServiceError("학생이 없음")
    if not _is_date(date):
        raise ServiceError("날짜는 YYYY-MM-DD")
    qs = qset.questions
    first: dict[str, object] = {}
    score = 0.0
    for i, q in enumerate(qs):
        v = answers.get(i)
        if v is None:
            continue
        if q.choice_style == "write" or q.answer is None:
            if not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v)
                    and v[1] > 0 and 0 <= v[0] <= v[1]):
                raise ServiceError(f"{i + 1}번은 서술형 — 점수/만점")
            first[str(i)] = [v[0], v[1]]
            score += v[0] / v[1]
        else:
            n = len(q.choices) or len(q.combos)
            if not isinstance(v, int) or not 0 <= v < n:
                raise ServiceError(f"{i + 1}번 답이 올바르지 않음")
            first[str(i)] = v
            score += 1 if v == q.answer else 0
    if not first:
        raise ServiceError("입력한 답이 없음")
    import datetime as dt

    t = db.stamp(dt.datetime.fromisoformat(f"{date}T12:00:00+09:00"))
    aid = db.new_id("", 8)
    title = " ".join(("종이 · " + (title or qset.name)).split())[:80]
    with db.Tx(con):
        con.execute("INSERT INTO assignments (id, kind, title, set_id, qset, page, show_answers, due, created_at, "
                    "active, paper) VALUES (?, 'homework', ?, ?, ?, NULL, 1, NULL, ?, 0, 1)",
                    (aid, title, qset.set_id, qset.model_dump_json(by_alias=True), db.now()))
        analytics.register_content(con, assignment(con, aid))
        con.execute("INSERT OR IGNORE INTO targets VALUES (?, ?)", (aid, sid))
        analytics.assign(con, aid, sid)
        tid = db.new_id("t_")
        con.execute("INSERT INTO attempts (id, assignment_id, student_id, started_at, updated_at, finished_at, "
                    "answers, first, score, total) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (tid, aid, sid, t, db.now(), t, json.dumps(first), json.dumps(first), round(score, 3), len(qs)))
        analytics.log(con, sid, aid, tid, "paper", data={"score": round(score, 3), "total": len(qs),
                                                         "first": first})
    return aid


def paper_records(con: sqlite3.Connection, sid: str) -> list[sqlite3.Row]:
    return con.execute("SELECT a.id, a.title, a.set_id, at.finished_at, at.score, at.total FROM assignments a "
                       "JOIN attempts at ON at.assignment_id = a.id WHERE a.paper = 1 AND at.student_id = ? "
                       "ORDER BY at.finished_at DESC", (sid,)).fetchall()


def delete_paper(con: sqlite3.Connection, aid: str) -> None:
    """잘못 넣은 종이 답 — 그 기록만 지운다 (학습 분석 DB의 행동 기록은 남기고 '지움'을 적는다)."""
    a = assignment(con, aid)
    if a is None or not a["paper"]:
        raise ServiceError("종이 답 기록이 아님")
    with db.Tx(con):
        for att in con.execute("SELECT * FROM attempts WHERE assignment_id = ?", (aid,)).fetchall():
            _event(con, att, "reset", t=None, q=None, data={"score": att["score"], "paper": 1})
        con.execute("DELETE FROM attempts WHERE assignment_id = ?", (aid,))
        con.execute("DELETE FROM targets WHERE assignment_id = ?", (aid,))


def delete_assignment(con: sqlite3.Connection, aid: str) -> str:
    """만든 과제 지우기 (선생님이 잘못 만들었거나 더 안 쓸 때) → 지운 과제 제목.

    과제 · 배정 · 학생 시도 · 알림 기록을 지운다. 학습 분석 DB의 행동 기록은 지우지 않고(CLAUDE.md) 시도마다 '지움'을
    남긴다 — 학생이 이미 푼 기록이 리포트에서 갑자기 사라지는 것은 선생님이 확인하고 지운다 (화면의 확인 칸).
    초안(drafts)이 이 과제를 가리키고 있었으면 '배정 안 함'으로 되돌린다.
    """
    a = assignment(con, aid)
    if a is None:
        raise ServiceError("과제를 찾을 수 없음")
    with db.Tx(con):
        for att in con.execute("SELECT * FROM attempts WHERE assignment_id = ?", (aid,)).fetchall():
            _event(con, att, "reset", t=None, q=None, data={"score": att["score"], "deleted": 1})
        for table in ("attempts", "targets", "notices"):
            con.execute(f"DELETE FROM {table} WHERE assignment_id = ?", (aid,))
        con.execute("UPDATE drafts SET assignment_id = NULL WHERE assignment_id = ?", (aid,))
        con.execute("DELETE FROM assignments WHERE id = ?", (aid,))
    return a["title"]


def student_overview(con: sqlite3.Connection) -> list[dict]:
    """홈 화면용 — 학생마다 진행 중인 과제 수 · 안 한 수 · 하는 중 · 가장 가까운 마감 · 최근 활동."""
    today = db.today_kst()
    out = []
    for s in students(con):
        rows = con.execute(
            "SELECT a.id, a.due, at.started_at, at.finished_at, at.updated_at FROM targets t "
            "JOIN assignments a ON a.id = t.assignment_id AND a.active = 1 AND a.paper = 0 "
            "LEFT JOIN attempts at ON at.assignment_id = a.id AND at.student_id = t.student_id "
            "WHERE t.student_id = ?", (s["id"],)).fetchall()
        todo = [r for r in rows if not r["finished_at"] and not r["started_at"]]
        doing = [r for r in rows if r["started_at"] and not r["finished_at"]]
        pending = todo + doing
        dues = sorted(r["due"] for r in pending if r["due"])
        last = max([r["updated_at"] for r in rows if r["updated_at"]] or [""], default="")
        out.append({"s": s, "open": len(rows), "todo": len(todo), "doing": len(doing),
                    "done": len(rows) - len(pending), "due": dues[0] if dues else "",
                    "late": bool(dues and dues[0] < today), "last": last})
    return out
