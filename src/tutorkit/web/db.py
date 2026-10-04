"""웹 서비스 저장소 — SQLite 파일 하나 (tutorkit.db).

    students     학생 — 별칭과 코드 해시. id는 무작위 's_…' (큰 통에서 이름 대신 쓰는 가명)
    assignments  과제 — 수업 페이지(lesson) · 변형 숙제(homework). 문항 세트(정답 포함)는 서버에만 둔다
    targets      과제를 받은 학생 — '했는지 안 했는지'의 기준
    attempts     학생 × 과제 한 줄 — 첫 시도의 답 · 지금 답 · 점수 · 다시 본 횟수 · 시각
    events       큰 통 — 모든 학생의 모든 행동(열기 · 답 · 다시 보기 · 끝)을 시간 순서대로. 지우지 않는다
    meta         선생님 키 해시 · 코드 소금 · 스키마 판

시각은 UTC ISO 문자열('…Z'), 날짜(기록 파일의 date)는 한국 시간으로 계산한다.
"""

from __future__ import annotations

import datetime as dt
import secrets
import sqlite3
from pathlib import Path

SCHEMA_VERSION = "1"
KST = dt.timezone(dt.timedelta(hours=9))
DB_NAME = "tutorkit.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS students (
  id TEXT PRIMARY KEY,
  alias TEXT NOT NULL UNIQUE,
  code_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  ver INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS assignments (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('lesson', 'homework')),
  title TEXT NOT NULL,
  set_id TEXT NOT NULL DEFAULT '',
  qset TEXT NOT NULL,
  page TEXT,
  show_answers INTEGER NOT NULL DEFAULT 1,
  due TEXT,
  created_at TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS targets (
  assignment_id TEXT NOT NULL REFERENCES assignments(id),
  student_id TEXT NOT NULL REFERENCES students(id),
  PRIMARY KEY (assignment_id, student_id)
);
CREATE TABLE IF NOT EXISTS attempts (
  id TEXT PRIMARY KEY,
  assignment_id TEXT NOT NULL REFERENCES assignments(id),
  student_id TEXT NOT NULL REFERENCES students(id),
  started_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  finished_at TEXT,
  answers TEXT NOT NULL DEFAULT '{}',
  first TEXT NOT NULL DEFAULT '{}',
  score REAL,
  total INTEGER,
  replays INTEGER NOT NULL DEFAULT 0,
  UNIQUE (assignment_id, student_id)
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  student_id TEXT NOT NULL,
  assignment_id TEXT NOT NULL,
  attempt_id TEXT,
  type TEXT NOT NULL,
  q INTEGER,
  t REAL,
  data TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS events_by_student ON events (student_id, id);
CREATE INDEX IF NOT EXISTS events_by_assignment ON events (assignment_id, id);
"""


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse(ts: str) -> dt.datetime:
    return dt.datetime.strptime(ts.rstrip("Z"), "%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=dt.timezone.utc)


def kst_date(ts: str) -> str:
    return parse(ts).astimezone(KST).date().isoformat()


def kst_short(ts: str | None) -> str:
    """'10/06 21:14' — 화면용."""
    if not ts:
        return ""
    return parse(ts).astimezone(KST).strftime("%m/%d %H:%M")


def today_kst() -> str:
    return dt.datetime.now(KST).date().isoformat()


def new_id(prefix: str = "", n: int = 10) -> str:
    alphabet = "abcdefghijkmnpqrstuvwxyz23456789"
    return prefix + "".join(secrets.choice(alphabet) for _ in range(n))


def connect(path: str | Path) -> sqlite3.Connection:
    """연결 하나. 네트워크 파일 시스템(PythonAnywhere 등)에서도 안전하도록 WAL은 쓰지 않는다."""
    con = sqlite3.connect(str(path), timeout=15, isolation_level=None)   # 자동 커밋 + 필요한 곳만 트랜잭션
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 15000")
    return con


def init(con: sqlite3.Connection) -> None:
    con.executescript(SCHEMA)
    con.execute("INSERT OR IGNORE INTO meta (k, v) VALUES ('schema', ?)", (SCHEMA_VERSION,))


def get_meta(con: sqlite3.Connection, k: str) -> str | None:
    row = con.execute("SELECT v FROM meta WHERE k = ?", (k,)).fetchone()
    return row["v"] if row else None


def set_meta(con: sqlite3.Connection, k: str, v: str) -> None:
    con.execute("INSERT INTO meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", (k, v))


class Tx:
    """with Tx(con): … — 한 번에 저장(중간에 실패하면 되돌림)."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def __enter__(self) -> sqlite3.Connection:
        self.con.execute("BEGIN IMMEDIATE")
        return self.con

    def __exit__(self, exc_type, *_):
        self.con.execute("ROLLBACK" if exc_type else "COMMIT")
        return False
