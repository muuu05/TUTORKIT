"""오래 걸리는 만들기(목소리 넣기)를 뒤에서 — 폰 화면은 진행 상황을 물어보기만 한다.

서버는 일꾼 하나(gunicorn -w 1)라 같은 프로세스 안의 스레드로 돌린다. 한 번에 하나씩(잠금) —
메모리와 ElevenLabs 크레딧이 한꺼번에 몰리지 않게. 서버가 다시 켜지면 하던 작업은 '멈춤'으로 적는다 (prepare).
시험(testing)에서는 바로 그 자리에서 돈다.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from . import db

log = logging.getLogger("tutorkit.web.jobs")
_LOCK = threading.Lock()


def create(con, kind: str, passage_id: str | None = None) -> str:
    jid = db.new_id("j_", 10)
    con.execute("INSERT INTO jobs (id, kind, passage_id, status, created_at) VALUES (?, ?, ?, 'queued', ?)",
                (jid, kind, passage_id, db.now()))
    return jid


def get(con, jid: str):
    return con.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone()


def _set(con, jid: str, **fields) -> None:
    cols = ", ".join(f"{k} = ?" for k in fields)
    con.execute(f"UPDATE jobs SET {cols} WHERE id = ?", (*fields.values(), jid))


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


def _run(paths: dict, jid: str, work: Callable) -> None:
    con = db.connect(paths["db"], paths.get("analytics"))
    try:
        _set(con, jid, progress="차례를 기다리는 중")
        with _LOCK:
            _set(con, jid, status="running", progress="시작")

            def progress(msg: str) -> None:
                _set(con, jid, progress=msg[:200])

            try:
                draft_id = work(con, progress)
            except Exception as e:  # noqa: BLE001 — 폰 화면에 까닭을 보여 준다
                log.exception("만들기 실패 %s", jid)
                _set(con, jid, status="error", error=str(e)[:2000], finished_at=db.now())
                return
            if draft_id:
                _set(con, jid, status="done", draft_id=draft_id, progress="끝", finished_at=db.now())
            else:                     # 초안이 없는 작업(가져오기 · 기출 경향 분류)은 마지막 안내를 남긴다
                _set(con, jid, status="done", finished_at=db.now())
    finally:
        con.close()
