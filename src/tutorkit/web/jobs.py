"""오래 걸리는 만들기(목소리 넣기)를 뒤에서 — 폰 화면은 진행 상황을 물어보기만 한다.

서버는 일꾼 하나(gunicorn -w 1)라 같은 프로세스 안의 스레드로 돌린다. 한 번에 하나씩(잠금) —
메모리와 ElevenLabs 크레딧이 한꺼번에 몰리지 않게. 서버가 다시 켜지면 하던 작업은 '멈춤'으로 적는다 (prepare).
시험(testing)에서는 바로 그 자리에서 돈다.

취소 · 목록에서 지우기 (2.0.0.dev52, 선생님 2026-12-04: 작업 목록에서 제거할 수 있게 · 뭘 만드는지 보이게):
- 차례를 기다리는 작업은 바로 취소(시작하지 않음). 만드는 중인 작업은 다음 진행 소식 때 멈춘다 — 이미 보낸 AI 요청의
  답은 기다리므로 그 몫의 비용은 나간다. 취소는 status='error' + cancel=1 (표의 상태 칸 제약을 바꾸지 않으려고).
- 끝난 · 실패한 · 취소한 작업은 목록에서 숨길 수 있다(hidden=1) — 기록과 만든 결과물(초안 · PDF)은 그대로.
- title: 무엇을 만드는지 (지문 · 단원 · 자료 이름). 예전 작업은 describe()가 초안 · PDF · 지문 이름에서 찾는다.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import threading
from collections.abc import Callable

from . import db

log = logging.getLogger("tutorkit.web.jobs")
_LOCK = threading.Lock()


# 이만큼 새 소식이 없으면 화면에 '멈춘 것 같아요' (Claude가 긴 답을 쓰는 중에도 보통 5분 안에 소식이 온다)
STALL_SECONDS = 600
LOG_KEEP = 40


class Cancelled(BaseException):
    """선생님이 취소한 작업 — 작업 안의 `except Exception`(지문 하나 실패해도 계속 …)에 잡히지 않게 BaseException."""


CANCELLED = "취소했어요"


def create(con, kind: str, passage_id: str | None = None, fingerprint: str = "", title: str = "") -> str:
    jid = db.new_id("j_", 10)
    now = db.now()
    con.execute("INSERT INTO jobs (id, kind, passage_id, status, created_at, updated_at, fingerprint, title) "
                "VALUES (?, ?, ?, 'queued', ?, ?, ?, ?)",
                (jid, kind, passage_id, now, now, fingerprint, " ".join((title or "").split())[:160]))
    return jid


def cancel(con, jid: str) -> str:
    """취소 — 'queued'(바로 취소) · 'running'(멈추는 중) · 'over'(이미 끝남) · 'missing'."""
    row = get(con, jid)
    if row is None:
        return "missing"
    if row["status"] == "queued":
        _set(con, jid, status="error", cancel=1, error=CANCELLED + " (시작하기 전)", finished_at=db.now())
        return "queued"
    if row["status"] == "running":
        _set(con, jid, cancel=1)
        _say(con, jid, "멈추는 중 — 지금 단계가 끝나면 멈춰요")
        return "running"
    return "over"


def hide(con, jid: str) -> bool:
    """목록에서 지우기 — 끝난 · 실패한 작업만 (만드는 중이면 먼저 취소)."""
    cur = con.execute("UPDATE jobs SET hidden = 1 WHERE id = ? AND status IN ('done', 'error')", (jid,))
    return bool(cur.rowcount)


# 자동 정리 (선생님 2026-12-04): 끝낸 지 오래된 작업은 저절로 목록에서 뺀다 — 실패는 까닭을 볼 시간을 더 준다
AUTO_HIDE_DAYS = (7, 14)          # (끝남 · 취소, 실패)


def auto_tidy(con, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    done_cut = (now - dt.timedelta(days=AUTO_HIDE_DAYS[0])).strftime("%Y-%m-%dT%H:%M:%S")
    err_cut = (now - dt.timedelta(days=AUTO_HIDE_DAYS[1])).strftime("%Y-%m-%dT%H:%M:%S")
    cur = con.execute("UPDATE jobs SET hidden = 1 WHERE hidden = 0 AND COALESCE(finished_at, created_at) < "
                      "CASE WHEN status = 'done' OR cancel = 1 THEN ? ELSE ? END AND status IN ('done', 'error')",
                      (done_cut, err_cut))
    return cur.rowcount or 0


def hide_finished(con) -> int:
    return con.execute("UPDATE jobs SET hidden = 1 WHERE hidden = 0 AND status IN ('done', 'error')").rowcount or 0


def describe(con, row) -> str:
    """무엇을 만드는(만든) 작업인지 — 적어 둔 이름, 없으면(예전 작업) 초안 · PDF · 지문 · 가져오기 이름에서."""
    keys = row.keys()
    if "title" in keys and row["title"]:
        return row["title"]
    try:
        if row["draft_id"]:
            r = con.execute("SELECT title FROM drafts WHERE id = ?", (row["draft_id"],)).fetchone()
            if r:
                return r["title"]
        if row["kind"] == "print":
            r = con.execute("SELECT title FROM all_prints WHERE job_id = ? ORDER BY id LIMIT 1",
                            (row["id"],)).fetchone()
            if r:
                return r["title"]
        if row["passage_id"]:
            r = con.execute("SELECT name, title FROM passages WHERE id = ?", (row["passage_id"],)).fetchone()
            if r:
                return f"{r['name']} · {r['title']}"
        if row["kind"] == "import" and db.has_table(con, "imports"):
            r = con.execute("SELECT exam_short, numbers FROM imports WHERE job_id = ?", (row["id"],)).fetchone()
            if r:
                return f"{r['exam_short']} {', '.join(str(n) for n in json.loads(r['numbers'] or '[]'))}번"
    except Exception:  # noqa: BLE001 — 이름을 못 찾아도 목록은 보여 준다
        log.debug("작업 이름 찾기 실패 %s", row["id"], exc_info=True)
    return ""


def same_running(con, fingerprint: str):
    """같은 내용의 작업이 차례를 기다리거나 만드는 중이면 그 작업 — 두 번 눌러도 한 번만 만든다."""
    if not fingerprint:
        return None
    return con.execute("SELECT * FROM jobs WHERE fingerprint = ? AND status IN ('queued', 'running') "
                       "ORDER BY created_at LIMIT 1", (fingerprint,)).fetchone()


def get(con, jid: str):
    return con.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone()


def _set(con, jid: str, **fields) -> None:
    fields.setdefault("updated_at", db.now())
    cols = ", ".join(f"{k} = ?" for k in fields)
    con.execute(f"UPDATE jobs SET {cols} WHERE id = ?", (*fields.values(), jid))


def _say(con, jid: str, msg: str, **fields) -> None:
    """진행 소식 — 지금 글(progress)과 지나온 소식(log)을 함께 적는다. 같은 글이 이어지면 한 줄로."""
    msg = msg[:200]
    row = con.execute("SELECT log FROM jobs WHERE id = ?", (jid,)).fetchone()
    try:
        log_ = json.loads(row["log"] or "[]") if row else []
    except ValueError:
        log_ = []
    shown = msg.split("|")[0]                           # 'n개 만들었어요|단원ID' 같은 꼬리표는 빼고
    if not log_ or log_[-1][1] != shown:
        log_.append([db.now(), shown])
    _set(con, jid, progress=msg, log=json.dumps(log_[-LOG_KEEP:], ensure_ascii=False), **fields)


FRACTION = re.compile(r"(\d+)\s*/\s*(\d+)")


def _secs(since: str | None, now: dt.datetime) -> int | None:
    if not since:
        return None
    try:
        t = dt.datetime.fromisoformat(since.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    return max(0, int((now - t).total_seconds()))


def info(con, row) -> dict:
    """화면에 보여 줄 진행 상황 — 단계 · 몇 분의 몇(소식 글의 'n/m') · 걸린 시간 · 마지막 소식 · 멈춤 의심 · 차례."""
    now = dt.datetime.now(dt.timezone.utc)
    msg = (row["progress"] or "").split("|")[0]
    frac = None
    m = FRACTION.search(msg)
    if m and 0 < int(m.group(2)) <= 500 and int(m.group(1)) <= int(m.group(2)):
        frac = [int(m.group(1)), int(m.group(2))]
    ahead = 0
    if row["status"] == "queued":
        ahead = con.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'running') AND created_at < ?",
                            (row["created_at"],)).fetchone()[0]
    keys = row.keys()
    started = row["started_at"] if "started_at" in keys else None
    updated = row["updated_at"] if "updated_at" in keys else None
    quiet = _secs(updated, now)
    try:
        log_ = json.loads(row["log"] or "[]") if "log" in keys else []
    except ValueError:
        log_ = []
    end = row["finished_at"]
    elapsed = (_secs(started, now) - (_secs(end, now) or 0)) if started else None
    return {"id": row["id"], "kind": row["kind"], "status": row["status"], "progress": msg, "fraction": frac,
            "title": describe(con, row), "cancelling": bool("cancel" in keys and row["cancel"]),
            "error": row["error"], "ahead": ahead, "elapsed": elapsed, "quiet": quiet,
            "stalled": row["status"] == "running" and quiet is not None and quiet >= STALL_SECONDS,
            "log": log_[-12:], "created_at": row["created_at"]}


def active(con) -> list:
    return con.execute("SELECT * FROM jobs WHERE status IN ('queued', 'running') ORDER BY created_at").fetchall()


def stop_stale(con) -> int:
    """서버가 다시 켜질 때 — 하다 만 작업은 오류로 (다시 누르면 됨, 받은 목소리는 캐시에 남아 다시 사지 않음)."""
    cur = con.execute("UPDATE jobs SET status = 'error', error = ?, finished_at = ? "
                      "WHERE status IN ('queued', 'running')",
                      ("서버가 다시 켜져서 멈췄어요 — 다시 해 주세요 "
                       "(이미 받은 목소리 · 이미 만든 지문은 다시 사지 않아요)", db.now()))
    if db.has_table(con, "imports"):
        con.execute("UPDATE imports SET status = 'error' WHERE status IN ('queued', 'running')")
    if db.has_table(con, "papers"):
        con.execute("UPDATE papers SET status = 'error', message = '서버가 다시 켜져서 멈췄어요 — 다시 해 주세요' "
                    "WHERE status IN ('queued', 'running')")
    return cur.rowcount or 0


def start(paths: dict, jid: str, work: Callable, inline: bool = False) -> None:
    """work(con, progress) → 초안 ID. paths = {"db": …, "analytics": …}. inline이면 바로 (시험용)."""
    if inline:
        _run(paths, jid, work)
        return
    threading.Thread(target=_run, args=(paths, jid, work), name=f"tutorkit-job-{jid}", daemon=True).start()


def _cancelled(con, jid: str) -> bool:
    row = con.execute("SELECT cancel FROM jobs WHERE id = ?", (jid,)).fetchone()
    return bool(row and row["cancel"])


def _run(paths: dict, jid: str, work: Callable) -> None:
    con = db.connect(paths["db"], paths.get("analytics"))
    try:
        if not _cancelled(con, jid):
            _say(con, jid, "차례를 기다리는 중")
        with _LOCK:
            if _cancelled(con, jid):                     # 기다리는 동안 취소됨 — 시작하지 않는다
                return
            _say(con, jid, "시작", status="running", started_at=db.now())

            def progress(msg: str) -> None:
                if _cancelled(con, jid):
                    raise Cancelled()
                _say(con, jid, msg)

            try:
                draft_id = work(con, progress)
            except Cancelled:
                if con.in_transaction:
                    con.execute("ROLLBACK")
                _set(con, jid, status="error", finished_at=db.now(),
                     error=CANCELLED + " (만드는 중에 멈춤 — 그때까지 쓴 AI 비용은 이미 나갔어요)")
                return
            except Exception as e:  # noqa: BLE001 — 폰 화면에 까닭을 보여 준다
                log.exception("만들기 실패 %s", jid)
                _set(con, jid, status="error", error=str(e)[:2000], finished_at=db.now())
                return
            if draft_id:
                _say(con, jid, "끝", status="done", draft_id=draft_id, finished_at=db.now())
            else:                     # 초안이 없는 작업(가져오기 · 기출 경향 분류)은 마지막 안내를 남긴다
                _set(con, jid, status="done", finished_at=db.now())
    finally:
        con.close()
