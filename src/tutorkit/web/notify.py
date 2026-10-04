"""알림 — 새 과제 · 마감 전날 · 선생님이 보내는 알림. 학생이 [알림 켜기]를 누른 기기(push_subs)에만 간다.

    new      과제를 받으면 바로 (web assign · 대시보드에서 학생 더하기)
    due      마감 전날 저녁(한국 시간 19시 뒤)에 아직 끝내지 않은 학생에게 한 번 — 과제를 만든 지 12시간 안이면 건너뜀
    manual   대시보드의 [안 한 학생에게 알림] — 같은 과제는 30분에 한 번까지

보낸 알림은 운영 DB(notices)에 남기고, 학습 분석 DB에도 '알림' 행동으로 남긴다 (알림을 받은 뒤 과제를 했는지 보려고).
알림 내용(과제 제목 · 마감)은 잠금 화면에 보일 수 있으니 제목에 민감한 말을 쓰지 않는다.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
import threading
import time

from . import analytics, db
from .service import ServiceError

try:
    from . import webpush
except ImportError:                 # cryptography가 없는 서버 — 알림 기능만 꺼진다
    webpush = None

log = logging.getLogger("tutorkit.web")
DUE_HOUR = 19                       # 마감 전날 이 시각(한국 시간) 뒤에
FRESH_HOURS = 12                    # 과제를 만든 지 이만큼 안 됐으면 마감 알림은 건너뜀 (새 과제 알림을 막 받았으니)
MANUAL_GAP = 30 * 60                # 같은 과제의 수동 알림 간격 (초)
MAX_FAILS = 5                       # 연속으로 이만큼 실패한 기기는 지운다
TTL = {"new": 3 * 86400, "due": 12 * 3600, "manual": 86400}


# ---------------------------------------------------------------------------
# 구독 (학생 기기)
# ---------------------------------------------------------------------------
def subscribe(con: sqlite3.Connection, sid: str, endpoint, p256dh, auth, allow_any: bool = False) -> None:
    if webpush is None:
        raise ServiceError("이 서버는 알림을 보낼 수 없음 (cryptography 없음)")
    if not webpush.endpoint_ok(endpoint, allow_any):
        raise ServiceError("알림 주소가 올바르지 않음")
    if not (isinstance(p256dh, str) and isinstance(auth, str) and webpush.keys_ok(p256dh, auth)):
        raise ServiceError("알림 키가 올바르지 않음")
    # 같은 기기(주소)에서 다른 학생이 켜면 그 학생 것으로 옮긴다
    con.execute("INSERT INTO push_subs (student_id, endpoint, p256dh, auth, created_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(endpoint) DO UPDATE SET student_id = excluded.student_id, p256dh = excluded.p256dh, "
                "auth = excluded.auth, fails = 0", (sid, endpoint, p256dh, auth, db.now()))


def unsubscribe(con: sqlite3.Connection, sid: str, endpoint: str) -> None:
    con.execute("DELETE FROM push_subs WHERE student_id = ? AND endpoint = ?", (sid, endpoint))


def device_counts(con: sqlite3.Connection) -> dict[str, int]:
    return {r[0]: r[1] for r in con.execute("SELECT student_id, COUNT(*) FROM push_subs GROUP BY student_id")}


def recent_notices(con: sqlite3.Connection, aid: str, limit: int = 8) -> list[dict]:
    """과제 화면용 — 보낸 알림을 (종류, 시각)별로 묶어 몇 명에게 갔는지."""
    rows = con.execute("SELECT kind, sent_at, student_id, devices FROM notices WHERE assignment_id = ? "
                       "ORDER BY id DESC LIMIT 200", (aid,)).fetchall()
    out: list[dict] = []
    for r in rows:
        key = (r["kind"], r["sent_at"][:16])
        if out and (out[-1]["kind"], out[-1]["sent_at"][:16]) == key:
            out[-1]["students"] += int(r["student_id"] is not None and r["devices"] > 0)
            continue
        out.append({"kind": r["kind"], "sent_at": r["sent_at"],
                    "students": int(r["student_id"] is not None and r["devices"] > 0)})
    return out[:limit]


# ---------------------------------------------------------------------------
# 보낼 대상 고르기 → (학생 ID, 내용) 목록
# ---------------------------------------------------------------------------
def _short(due: str | None) -> str:
    return f"{int(due[5:7])}/{int(due[8:10])}" if due else ""


def _with_devices(con: sqlite3.Connection, sids: list[str]) -> list[str]:
    have = set(device_counts(con))
    active = {r[0] for r in con.execute("SELECT id FROM students WHERE active = 1")}
    return [s for s in sids if s in have and s in active]


def _not_done(con: sqlite3.Connection, aid: str) -> list[str]:
    return [r[0] for r in con.execute(
        "SELECT t.student_id FROM targets t LEFT JOIN attempts at "
        "ON at.assignment_id = t.assignment_id AND at.student_id = t.student_id "
        "WHERE t.assignment_id = ? AND at.finished_at IS NULL", (aid,))]


def plan_new(con: sqlite3.Connection, aid: str, sids: list[str]) -> list[tuple[str, dict]]:
    a = con.execute("SELECT * FROM assignments WHERE id = ?", (aid,)).fetchone()
    if a is None or not a["active"]:
        return []
    body = a["title"] + (f" · 마감 {_short(a['due'])}" if a["due"] else "")
    msg = {"title": "새 과제가 왔어요", "body": body, "url": f"/a/{aid}", "tag": f"a-{aid}", "kind": "new"}
    return [(s, msg) for s in _with_devices(con, sids)]


def plan_manual(con: sqlite3.Connection, aid: str) -> list[tuple[str, dict]]:
    a = con.execute("SELECT * FROM assignments WHERE id = ?", (aid,)).fetchone()
    if a is None or not a["active"]:
        raise ServiceError("닫은 과제에는 알림을 보낼 수 없음")
    with db.Tx(con):                              # 두 번 눌러도 한 번만 — 확인과 자리 잡기를 한꺼번에
        last = con.execute("SELECT MAX(sent_at) FROM notices WHERE assignment_id = ? AND kind = 'manual'",
                           (aid,)).fetchone()[0]
        if last and (dt.datetime.now(dt.timezone.utc) - db.parse(last)).total_seconds() < MANUAL_GAP:
            raise ServiceError("방금 알림을 보냈어요 — 30분 뒤에 다시 보낼 수 있어요")
        sids = _with_devices(con, _not_done(con, aid))
        if sids:
            con.execute("INSERT INTO notices (assignment_id, student_id, kind, sent_at) VALUES (?, NULL, 'manual', ?)",
                        (aid, db.now()))
    body = a["title"] + (f" · 마감 {_short(a['due'])}" if a["due"] else "")
    msg = {"title": "아직 끝내지 않은 과제가 있어요", "body": body, "url": f"/a/{aid}", "tag": f"a-{aid}",
           "kind": "manual"}
    return [(s, msg) for s in sids]


def plan_due(con: sqlite3.Connection, now: dt.datetime | None = None) -> list[tuple[str, dict, str]]:
    """마감 전날 알림을 보낼 (학생, 내용, 과제) — 이미 보낸 학생은 빼고. 보내기 전에 notices에 자리를 잡는다."""
    now = now or dt.datetime.now(dt.timezone.utc)
    local = now.astimezone(db.KST)
    if local.hour < DUE_HOUR:
        return []
    tomorrow = (local.date() + dt.timedelta(days=1)).isoformat()
    out = []
    for a in con.execute("SELECT * FROM assignments WHERE active = 1 AND due = ?", (tomorrow,)).fetchall():
        if (now - db.parse(a["created_at"])).total_seconds() < FRESH_HOURS * 3600:
            continue
        msg = {"title": "내일 마감이에요", "body": a["title"], "url": f"/a/{a['id']}", "tag": f"a-{a['id']}",
               "kind": "due"}
        for sid in _with_devices(con, _not_done(con, a["id"])):
            try:                                  # 같은 학생 · 과제의 마감 알림은 한 번만 (고유 색인)
                con.execute("INSERT INTO notices (assignment_id, student_id, kind, sent_at) VALUES (?, ?, 'due', ?)",
                            (a["id"], sid, db.stamp(now)))
            except sqlite3.IntegrityError:
                continue
            out.append((sid, msg, a["id"]))
    return out


# ---------------------------------------------------------------------------
# 보내기
# ---------------------------------------------------------------------------
def deliver(cfg: dict, jobs: list[tuple[str, dict]], aid: str) -> dict:
    """jobs의 학생마다 그 학생의 모든 기기로 보낸다 → {'students': 받은 학생, 'devices': 기기, 'removed': 지운 기기}.

    cfg: DB · ANALYTICS · VAPID_KEY(경로) · PUSH_SUBJECT. 요청과 다른 스레드에서도 돌 수 있게 연결을 따로 연다.
    """
    con = db.connect(cfg["DB"], cfg["ANALYTICS"])
    key = webpush.load_key(cfg["VAPID_KEY"])
    # VAPID의 sub — 우리 사이트 주소 (TUTORKIT_WEB_URL, 없으면 학생이 알림을 켤 때 본 주소)
    subject = cfg.get("PUSH_SUBJECT") or db.get_meta(con, "site_url") or "mailto:tutorkit@example.com"
    got = {"students": 0, "devices": 0, "removed": 0}
    try:
        for sid, msg in jobs:
            kind = msg.get("kind", "manual")
            payload = {k: msg[k] for k in ("title", "body", "url", "tag") if k in msg}
            ok = 0
            for sub in con.execute("SELECT * FROM push_subs WHERE student_id = ?", (sid,)).fetchall():
                status = webpush.send(sub["endpoint"], sub["p256dh"], sub["auth"], payload, key, subject,
                                      ttl=TTL.get(kind, 86400))
                if 200 <= status < 300:
                    ok += 1
                    con.execute("UPDATE push_subs SET last_ok = ?, fails = 0 WHERE id = ?", (db.now(), sub["id"]))
                elif status in (404, 410) or sub["fails"] + 1 >= MAX_FAILS:     # 구독이 사라졌거나 계속 실패
                    con.execute("DELETE FROM push_subs WHERE id = ?", (sub["id"],))
                    got["removed"] += 1
                else:
                    con.execute("UPDATE push_subs SET fails = fails + 1 WHERE id = ?", (sub["id"],))
                    log.warning("알림 실패 %s (%s)", status, sub["endpoint"].split("/")[2])
            with db.Tx(con):
                if kind == "due":
                    con.execute("UPDATE notices SET devices = ? WHERE assignment_id = ? AND student_id = ? "
                                "AND kind = 'due'", (ok, aid, sid))
                else:
                    con.execute("INSERT INTO notices (assignment_id, student_id, kind, sent_at, devices) "
                                "VALUES (?, ?, ?, ?, ?)", (aid, sid, kind, db.now(), ok))
                analytics.log(con, sid, aid, None, "notice", data={"kind": kind, "devices": ok})
            got["students"] += int(ok > 0)
            got["devices"] += ok
    finally:
        con.close()
    return got


def dispatch(app, jobs: list[tuple[str, dict]], aid: str) -> None:
    """보내기는 요청을 붙잡지 않게 뒤에서 (시험에서는 바로)."""
    if not jobs or not app.config.get("PUSH_READY"):
        return
    cfg = {k: app.config[k] for k in ("DB", "ANALYTICS", "VAPID_KEY", "PUSH_SUBJECT")}
    if app.config.get("PUSH_INLINE"):
        deliver(cfg, jobs, aid)
        return
    threading.Thread(target=_safe, args=(cfg, jobs, aid), daemon=True, name="tutorkit-push").start()


def _safe(cfg, jobs, aid):
    try:
        deliver(cfg, jobs, aid)
    except Exception:  # noqa: BLE001 — 알림이 실패해도 서버는 계속
        log.exception("알림 보내기 실패")


def run_due(cfg: dict, now: dt.datetime | None = None) -> int:
    """마감 전날 알림 한 번 확인 → 보낸 학생 수 (서버 안 타이머 · `python -m tutorkit.web remind`)."""
    con = db.connect(cfg["DB"], cfg["ANALYTICS"])
    try:
        with db.Tx(con):
            planned = plan_due(con, now)
    finally:
        con.close()
    sent = 0
    by_aid: dict[str, list[tuple[str, dict]]] = {}
    for sid, msg, aid in planned:
        by_aid.setdefault(aid, []).append((sid, msg))
    for aid, jobs in by_aid.items():
        sent += deliver(cfg, jobs, aid)["students"]
    return sent


def start_timer(app, every: int = 600) -> None:
    """서버 안 타이머 — 10분마다 마감 전날 알림을 확인 (Fly.io처럼 늘 켜진 서버 한 대 기준)."""
    cfg = {k: app.config[k] for k in ("DB", "ANALYTICS", "VAPID_KEY", "PUSH_SUBJECT")}

    def loop():
        while True:
            time.sleep(every)
            try:
                run_due(cfg)
            except Exception:  # noqa: BLE001
                log.exception("마감 알림 확인 실패")

    threading.Thread(target=loop, daemon=True, name="tutorkit-reminders").start()
