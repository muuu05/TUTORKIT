"""웹 서비스 저장소 — SQLite 파일 세 개.

운영 DB (tutorkit.db) — 수업을 굴리는 데 필요한 것
    students     학생 — 별칭과 코드 해시. id는 무작위 's_…' (학습 분석 DB에서 이름 대신 쓰는 ID)
    assignments  과제 — 수업 페이지(lesson) · 변형 숙제(homework). 문항 세트(정답 포함)는 서버에만 둔다
    targets      과제를 받은 학생 — '했는지 안 했는지'의 기준
    attempts     학생 × 과제 한 줄 — 첫 시도의 답 · 지금 답 · 점수 · 다시 본 횟수 · 시각
    push_subs    알림을 허용한 기기의 알림 주소 — 학생이 [알림 켜기]를 누른 기기만. 끄기 · 코드 재발급 · 삭제 때 지운다
    notices      보낸 알림 (새 과제 · 마감 전날 · 선생님이 보냄) — 같은 마감 알림을 두 번 보내지 않으려고
    passages     폰에서 올린 지문 JSON (기출 원문이 들어 있으니 선생님 화면에서만) + 검사 결과
    drafts       서버에서 만든 수업 페이지 · 변형 숙제 — 미리보기(★) 뒤 학생에게 배정하면 assignments로
    jobs         오래 걸리는 만들기(목소리 넣기) 진행 상황 — 폰 화면이 물어본다
    papers       기출 경향용 내신 시험지 PDF (파일은 /data/papers) — 선생님 화면에서만
    schools      학교 — 이름(=기출 묶음 이름) · 출제 스타일 메모. 학생은 students.school_id로 이어짐 (web/schools.py)
    units        단원 워크북 JSON (교과서 · 부교재 한 과 — 본문은 검사용) + 검사 결과 · 선생님 확인 (web/units.py)
    prints       노트북에서 내려받는 인쇄용 PDF (파일은 /data/prints, 학부모용은 하루 뒤 지움) — 선생님 화면에서만
    trend_items  기출 경향 분류 — 문항마다 독해 유형 · 어법 영역 · 묶음(학교 · 학년). 문항 글은 없다 (web/trends.py)
    meta         선생님 키 해시 · 코드 소금 · 스키마 판

학습 분석 DB (analytics.db) — 어떤 콘텐츠가 학생에게 도움이 되는지 판단하려고 따로 쌓는 것.
    별칭 · 코드 · 과제 제목 · 문항 글이 없다. 표는 analytics.py 참고.

교사용 자료 DB (teacher_prints.db, dev56 — 선생님 2026-12-05: 교사용 · 학생용 파일을 다른 DB에 구분해 저장)
    prints       교사용 · 교사용 리포트 PDF. 운영 DB의 prints와 칸이 같다. 화면은 임시 뷰 all_prints로 둘을 함께 본다.

세 파일은 한 연결에 붙여(ATTACH, 이름 an · tp) 한 트랜잭션으로 쓴다 — 시도와 행동 기록이 어긋나지 않게.
시각은 UTC ISO 문자열('…Z'), 날짜(기록 파일의 date)는 한국 시간으로 계산한다.
"""

from __future__ import annotations

import datetime as dt
import secrets
import sqlite3
from pathlib import Path

SCHEMA_VERSION = "10"          # 1: events가 운영 DB 안에 있던 판 (2.0.0.dev4) · 3: 지문 · 초안 · 작업 (2.0.0.dev12)
#                                4: 모의고사 가져오기 · AI 사용량, 지문의 출처(origin) · 대조 원본(source) (2.0.0.dev13)
#                                5: 기출 경향 — 내신 시험지(papers) · 분류(trend_items) (2.0.0.dev21)
#                                6: 인쇄용 PDF(prints) (2.0.0.dev22)
#                                7: 단원 워크북(units) · 종이 답(assignments.paper) · 인쇄한 세트(prints.set_id)
#                                   (2.0.0.dev23)
#                                8: 학교(schools) · 학생의 학교(students.school_id) — 학교별 출제 스타일 (2.0.0.dev24)
#                                9: 단어(word_lists · words · vocab_plans · vocab_cards · vocab_days) (2.0.0.dev25)
ANALYTICS_VERSION = "2"           # 2: contents.params — 만든 설정 기록 (2.0.0.dev19)
KST = dt.timezone(dt.timedelta(hours=9))
DB_NAME = "tutorkit.db"
ANALYTICS_NAME = "analytics.db"
TEACHER_NAME = "teacher_prints.db"
TEACHER_EDITIONS = ("teacher", "report")      # 교사용 자료 DB에 두는 판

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
CREATE TABLE IF NOT EXISTS push_subs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  student_id TEXT NOT NULL REFERENCES students(id),
  endpoint TEXT NOT NULL UNIQUE,
  p256dh TEXT NOT NULL,
  auth TEXT NOT NULL,
  created_at TEXT NOT NULL,
  last_ok TEXT,
  fails INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS push_by_student ON push_subs (student_id);
CREATE TABLE IF NOT EXISTS notices (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  assignment_id TEXT NOT NULL,
  student_id TEXT,
  kind TEXT NOT NULL CHECK (kind IN ('new', 'due', 'manual')),
  sent_at TEXT NOT NULL,
  devices INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS notices_due_once ON notices (assignment_id, student_id) WHERE kind = 'due';
CREATE INDEX IF NOT EXISTS notices_by_assignment ON notices (assignment_id, id);
CREATE TABLE IF NOT EXISTS passages (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  license TEXT NOT NULL DEFAULT '',
  has_anim INTEGER NOT NULL DEFAULT 0,
  problems TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS drafts (
  id TEXT PRIMARY KEY,
  passage_id TEXT,
  kind TEXT NOT NULL CHECK (kind IN ('lesson', 'homework')),
  title TEXT NOT NULL,
  set_id TEXT NOT NULL DEFAULT '',
  qset TEXT NOT NULL,
  page TEXT,
  info TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  assignment_id TEXT
);
CREATE TABLE IF NOT EXISTS imports (
  id TEXT PRIMARY KEY,
  exam TEXT NOT NULL DEFAULT '',
  exam_short TEXT NOT NULL DEFAULT '',
  numbers TEXT NOT NULL DEFAULT '[]',
  model TEXT NOT NULL DEFAULT '',
  opts TEXT NOT NULL DEFAULT '{}',
  job_id TEXT,
  status TEXT NOT NULL DEFAULT 'queued',
  result TEXT NOT NULL DEFAULT '{}',
  usd REAL NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  finished_at TEXT
);
CREATE TABLE IF NOT EXISTS ai_usage (
  month TEXT PRIMARY KEY,
  calls INTEGER NOT NULL DEFAULT 0,
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  cache_write INTEGER NOT NULL DEFAULT 0,
  cache_read INTEGER NOT NULL DEFAULT 0,
  usd REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS papers (
  id TEXT PRIMARY KEY,
  grp TEXT NOT NULL DEFAULT '',
  exam TEXT NOT NULL DEFAULT '',
  ym TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT '',
  job_id TEXT,
  status TEXT NOT NULL DEFAULT 'queued',
  message TEXT NOT NULL DEFAULT '',
  pages INTEGER NOT NULL DEFAULT 0,
  usd REAL NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  finished_at TEXT
);
CREATE TABLE IF NOT EXISTS trend_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  src TEXT NOT NULL CHECK (src IN ('passage', 'paper')),
  ref TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('mock', 'school')),
  grp TEXT NOT NULL DEFAULT '',
  exam TEXT NOT NULL DEFAULT '',
  ym TEXT NOT NULL DEFAULT '',
  no INTEGER NOT NULL DEFAULT 0,
  qtype TEXT NOT NULL,
  form TEXT NOT NULL DEFAULT '객관식',
  grammar TEXT NOT NULL DEFAULT '[]',
  model TEXT NOT NULL DEFAULT '',
  edited INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS trend_by_ref ON trend_items (src, ref);
CREATE TABLE IF NOT EXISTS prints (
  id TEXT PRIMARY KEY,
  job_id TEXT,
  kind TEXT NOT NULL,
  edition TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  file TEXT NOT NULL,
  pages INTEGER NOT NULL DEFAULT 0,
  problems TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  expires_at TEXT
);
CREATE TABLE IF NOT EXISTS word_lists (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS words (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  list_id TEXT NOT NULL,
  day INTEGER NOT NULL DEFAULT 0,
  ord INTEGER NOT NULL DEFAULT 0,
  word TEXT NOT NULL,
  pos TEXT NOT NULL DEFAULT '',
  meaning TEXT NOT NULL DEFAULT '',
  ctx_en TEXT NOT NULL DEFAULT '',
  ctx_ko TEXT NOT NULL DEFAULT '',
  ctx_src TEXT NOT NULL DEFAULT '',
  ex_en TEXT NOT NULL DEFAULT '',
  ex_ko TEXT NOT NULL DEFAULT '',
  UNIQUE (list_id, word)
);
CREATE INDEX IF NOT EXISTS words_list ON words (list_id, day, ord);
CREATE TABLE IF NOT EXISTS vocab_plans (
  student_id TEXT PRIMARY KEY,
  list_id TEXT NOT NULL,
  daily_new INTEGER NOT NULL DEFAULT 20,
  start_day INTEGER NOT NULL DEFAULT 1,
  active INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vocab_cards (
  student_id TEXT NOT NULL,
  word_id INTEGER NOT NULL,
  box INTEGER NOT NULL DEFAULT 0,
  due TEXT NOT NULL,
  right INTEGER NOT NULL DEFAULT 0,
  wrong INTEGER NOT NULL DEFAULT 0,
  first_at TEXT NOT NULL,
  last_at TEXT NOT NULL,
  PRIMARY KEY (student_id, word_id)
);
CREATE INDEX IF NOT EXISTS vocab_due ON vocab_cards (student_id, due);
CREATE TABLE IF NOT EXISTS vocab_days (
  student_id TEXT NOT NULL,
  day TEXT NOT NULL,
  new INTEGER NOT NULL DEFAULT 0,
  answered INTEGER NOT NULL DEFAULT 0,
  correct INTEGER NOT NULL DEFAULT 0,
  done INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (student_id, day)
);
CREATE TABLE IF NOT EXISTS schools (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS units (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  license TEXT NOT NULL DEFAULT '',
  problems TEXT NOT NULL DEFAULT '[]',
  confirmed_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  passage_id TEXT,
  status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'done', 'error')),
  progress TEXT NOT NULL DEFAULT '',
  draft_id TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT
);
"""

ANALYTICS_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS learners (
  id TEXT PRIMARY KEY,
  since TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contents (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  items INTEGER NOT NULL DEFAULT 0,
  sources TEXT NOT NULL DEFAULT '[]',
  set_key TEXT NOT NULL DEFAULT '',
  due TEXT,
  created_at TEXT NOT NULL,
  params TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS assigned (
  content TEXT NOT NULL,
  learner TEXT NOT NULL,
  at TEXT NOT NULL,
  PRIMARY KEY (content, learner)
);
CREATE TABLE IF NOT EXISTS items (
  content TEXT NOT NULL,
  n INTEGER NOT NULL,
  qid TEXT NOT NULL,
  vtype TEXT NOT NULL,
  type_label TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT '',
  answer INTEGER,
  options INTEGER NOT NULL DEFAULT 0,
  points TEXT NOT NULL DEFAULT '[]',
  PRIMARY KEY (content, n)
);
CREATE INDEX IF NOT EXISTS items_by_qid ON items (qid);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  learner TEXT NOT NULL,
  content TEXT NOT NULL,
  attempt TEXT,
  type TEXT NOT NULL,
  q INTEGER,
  t REAL,
  data TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS events_by_learner ON events (learner, id);
CREATE INDEX IF NOT EXISTS events_by_content ON events (content, id);
"""


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse(ts: str) -> dt.datetime:
    return dt.datetime.strptime(ts.rstrip("Z"), "%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=dt.timezone.utc)


def stamp(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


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


def connect(path: str | Path, analytics: str | Path | None = None) -> sqlite3.Connection:
    """연결 하나. analytics를 주면 학습 분석 DB를 'an'으로 붙인다.

    네트워크 파일 시스템(PythonAnywhere 등)에서도 안전하도록 WAL은 쓰지 않는다 — 기본(롤백 저널)이어야
    두 파일에 걸친 트랜잭션도 한꺼번에 저장되거나 한꺼번에 되돌려진다.
    """
    con = sqlite3.connect(str(path), timeout=15, isolation_level=None)   # 자동 커밋 + 필요한 곳만 트랜잭션
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 15000")
    if analytics is not None:
        con.execute("ATTACH DATABASE ? AS an", (str(analytics),))
    if Path(str(path)).name == DB_NAME:                # 운영 DB면 교사용 자료 DB를 'tp'로 붙인다
        con.execute("ATTACH DATABASE ? AS tp", (str(Path(str(path)).with_name(TEACHER_NAME)),))
        _teacher_prints(con)
    return con


def _prints_cols(con: sqlite3.Connection, schema: str = "main") -> list:
    return con.execute(f"PRAGMA {schema}.table_info(prints)").fetchall()


def _teacher_prints(con: sqlite3.Connection) -> None:
    """tp.prints를 운영 DB의 prints와 같은 칸으로 맞추고 임시 뷰 all_prints(둘을 합친 것)를 만든다."""
    main = _prints_cols(con)
    if not main:                                       # 아직 init 전
        return
    have = {r[1] for r in _prints_cols(con, "tp")}
    if not have:
        decls = []
        for r in main:
            d = f"{r[1]} {r[2]}"
            if r[5]:
                d += " PRIMARY KEY"
            elif r[3]:
                d += " NOT NULL"
            if r[4] is not None:
                d += f" DEFAULT {r[4]}"
            decls.append(d)
        con.execute(f"CREATE TABLE IF NOT EXISTS tp.prints ({', '.join(decls)})")
    else:
        for r in main:
            if r[1] not in have:
                d = f"{r[2]}" + (" NOT NULL" if r[3] else "") + (f" DEFAULT {r[4]}" if r[4] is not None else "")
                con.execute(f"ALTER TABLE tp.prints ADD COLUMN {r[1]} {d}")
    cols = ", ".join(r[1] for r in main)
    con.execute("DROP VIEW IF EXISTS temp.all_prints")
    con.execute(f"CREATE TEMP VIEW all_prints AS SELECT {cols} FROM main.prints "
                f"UNION ALL SELECT {cols} FROM tp.prints")


def move_teacher_prints(con: sqlite3.Connection) -> int:
    """예전 판(한 DB)에 쌓인 교사용 행을 교사용 자료 DB로 — 서버를 켤 때 init이 부른다. 파일은 그대로."""
    if not has_table(con, "prints", "tp"):
        return 0
    cols = ", ".join(r[1] for r in _prints_cols(con))
    marks = ", ".join("?" for _ in TEACHER_EDITIONS)
    with Tx(con):
        n = con.execute(f"INSERT OR IGNORE INTO tp.prints ({cols}) SELECT {cols} FROM main.prints "
                        f"WHERE edition IN ({marks})", TEACHER_EDITIONS).rowcount
        con.execute(f"DELETE FROM main.prints WHERE edition IN ({marks})", TEACHER_EDITIONS)
    return n


# 이미 있는 표에 더하는 칸 (새 판을 올리면 prepare가 한 번 더한다)
COLUMNS = (("passages", "origin", "TEXT NOT NULL DEFAULT ''"),     # '' = 선생님이 올림 · 'ai:모델:가져오기ID'
           ("passages", "source", "TEXT NOT NULL DEFAULT ''"),     # PDF에서 뽑은 원문 · [해석] (S201 · S202 대조)
           ("assignments", "paper", "INTEGER NOT NULL DEFAULT 0"),  # 1 = 종이 답을 선생님이 입력 (학생 화면에 안 보임)
           ("prints", "set_id", "TEXT NOT NULL DEFAULT ''"),        # 인쇄한 문항 세트 (문항 은행) — 종이 답 입력에
           ("students", "school_id", "TEXT NOT NULL DEFAULT ''"),  # 다니는 학교 (schools.id) — 학교별 기출 · 스타일
           # 학생 자료함 (2.0.0.dev49, 선생님: 만든 PDF를 학생별로 · 교과서 / 모의고사 / 부교재 / 수업 자료)
           ("prints", "student_id", "TEXT NOT NULL DEFAULT ''"),     # 이 자료의 학생 ('' = 아직 정하지 않음)
           ("prints", "category", "TEXT NOT NULL DEFAULT ''"),       # textbook · mock · sub · class ('' = 정하지 않음)
           ("prints", "source", "TEXT NOT NULL DEFAULT ''"),         # 출처 이름 (단원 · 세트 이름) — 자료 이름 규칙에
           ("prints", "fingerprint", "TEXT NOT NULL DEFAULT ''"),    # 같은 내용인지 (중복 알림) — 제목은 빼고 계산
           ("prints", "hidden", "INTEGER NOT NULL DEFAULT 0"),       # 1 = 같은 내용을 새로 만들어 목록에서 숨김
           ("prints", "orig_name", "TEXT NOT NULL DEFAULT ''"),      # 선생님이 올린 파일의 원래 이름 (kind='upload')
           ("units", "student_id", "TEXT NOT NULL DEFAULT ''"),      # 이 단원으로 만든 PDF가 들어갈 학생 자료함
           ("units", "category", "TEXT NOT NULL DEFAULT ''"),
           # 작업 진행 (2.0.0.dev49, 선생님: 만드는 중인지 실시간으로 보고 싶다)
           ("jobs", "started_at", "TEXT"),
           ("jobs", "updated_at", "TEXT"),
           ("jobs", "log", "TEXT NOT NULL DEFAULT '[]'"),            # 진행 소식 [[시각, 글], …] — 마지막 40줄
           ("jobs", "fingerprint", "TEXT NOT NULL DEFAULT ''"),      # 같은 PDF를 두 번 누르면 하던 작업으로
           # 작업 목록 정리 (2.0.0.dev52, 선생님 2026-12-04: 목록에서 지우기 · 취소 · 뭘 만드는지)
           ("jobs", "title", "TEXT NOT NULL DEFAULT ''"),            # 무엇을 만드는지 (지문 · 단원 · 자료 이름)
           ("jobs", "cancel", "INTEGER NOT NULL DEFAULT 0"),         # 1 = 선생님이 취소함
           ("jobs", "hidden", "INTEGER NOT NULL DEFAULT 0"))         # 1 = 목록에서 지움 (기록 · 결과물은 그대로)


def init(con: sqlite3.Connection) -> None:
    con.executescript(SCHEMA)
    for table, col, decl in COLUMNS:
        have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        if col not in have:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    con.execute("INSERT OR IGNORE INTO meta (k, v) VALUES ('schema', ?)", (SCHEMA_VERSION,))
    if int(get_meta(con, "schema") or 0) < int(SCHEMA_VERSION):
        set_meta(con, "schema", SCHEMA_VERSION)
    if any(r[1] == "tp" for r in con.execute("PRAGMA database_list")):
        _teacher_prints(con)
        move_teacher_prints(con)


# 학습 분석 DB의 이미 있는 표에 더하는 칸 (서버를 켤 때 init_analytics가 한 번 더한다)
ANALYTICS_COLUMNS = (("contents", "params", "TEXT NOT NULL DEFAULT '{}'"),)     # 만든 설정 (video/buildinfo.py)


def init_analytics(path: str | Path) -> None:
    con = connect(path)
    try:
        con.executescript(ANALYTICS_SCHEMA)
        for table, col, decl in ANALYTICS_COLUMNS:
            have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
            if col not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        con.execute("INSERT OR IGNORE INTO meta (k, v) VALUES ('schema', ?)", (ANALYTICS_VERSION,))
        if int(get_meta(con, "schema") or 0) < int(ANALYTICS_VERSION):
            set_meta(con, "schema", ANALYTICS_VERSION)
        con.execute("INSERT OR IGNORE INTO meta (k, v) VALUES ('about', ?)",
                    ("tutorkit 학습 분석 DB — 별칭 없이 학생 ID로 모은 행동 기록 (docs/WEB.md)",))
    finally:
        con.close()


def has_table(con: sqlite3.Connection, name: str, schema: str = "main") -> bool:
    return con.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE type = 'table' AND name = ?",
                       (name,)).fetchone() is not None


def get_meta(con: sqlite3.Connection, k: str) -> str | None:
    row = con.execute("SELECT v FROM meta WHERE k = ?", (k,)).fetchone()
    return row["v"] if row else None


def set_meta(con: sqlite3.Connection, k: str, v: str) -> None:
    con.execute("INSERT INTO meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", (k, v))


class Tx:
    """with Tx(con): … — 한 번에 저장(중간에 실패하면 되돌림). 붙인 학습 분석 DB까지 같은 트랜잭션."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def __enter__(self) -> sqlite3.Connection:
        self.con.execute("BEGIN IMMEDIATE")
        return self.con

    def __exit__(self, exc_type, *_):
        self.con.execute("ROLLBACK" if exc_type else "COMMIT")
        return False
