"""문항 은행과 학생 기록 — '데이터 확보'.

원본은 사람이 읽을 수 있는 텍스트 파일이고 git으로 관리한다 (단일 원천):

    data/sets/<세트ID>.json        수업에 쓴 문항 세트 (variant --bank 또는 bank add로 저장)
    data/records/<학생>.jsonl       풀이 기록 — 한 줄 = 한 번의 응시, 학생이 고른 답만 저장

채점 결과는 저장하지 않는다. 정답은 세트 파일에 있으므로, 정답을 고치면 채점도 저절로 바뀐다.
조회용 색인은 원본에서 다시 만드는 SQLite(data/.index.sqlite, git 제외)라 언제 지워도 된다.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .variants.model import QuestionSet

INDEX_NAME = ".index.sqlite"
_SAFE = re.compile(r"[^0-9A-Za-z가-힣._-]+")


class BankError(ValueError):
    pass


def slug(name: str) -> str:
    s = _SAFE.sub("-", name.strip()).strip("-")
    return s or "set"


def today() -> str:
    return dt.date.today().isoformat()


# ---------------------------------------------------------------------------
# 세트
# ---------------------------------------------------------------------------
def sets_dir(data: Path) -> Path:
    return Path(data) / "sets"


def records_dir(data: Path) -> Path:
    return Path(data) / "records"


def save_set(qset: QuestionSet, data: Path, date: str | None = None) -> tuple[str, Path, bool]:
    """세트를 은행에 저장한다. (세트ID, 경로, 새로 저장했는지). 같은 내용이면 다시 저장하지 않는다."""
    date = date or qset.date or today()
    base = f"{date}_{slug(qset.name)}_s{qset.seed}"
    d = sets_dir(data)
    d.mkdir(parents=True, exist_ok=True)
    qids = [q.qid for q in qset.questions]
    for k in range(1, 100):
        set_id = base if k == 1 else f"{base}-{k}"
        path = d / f"{set_id}.json"
        if path.exists():
            old = QuestionSet.model_validate_json(path.read_text(encoding="utf-8"))
            if [q.qid for q in old.questions] == qids:
                return set_id, path, False
            continue
        saved = qset.model_copy(update={"set_id": set_id, "date": date})
        path.write_text(saved.model_dump_json(by_alias=True, indent=1), encoding="utf-8")
        return set_id, path, True
    raise BankError(f"같은 이름의 세트가 너무 많음: {base}")


def load_set(data: Path, set_id: str) -> QuestionSet:
    path = sets_dir(data) / f"{set_id}.json"
    if not path.exists():
        raise BankError(f"세트 '{set_id}'가 은행에 없음 — `tutorkit bank list`로 확인")
    return QuestionSet.model_validate_json(path.read_text(encoding="utf-8"))


def _set_order(path: Path) -> tuple[str, int]:
    """'…_s1', '…_s1-2', '…_s1-10' 순서가 되도록 (이름, 번호)로 정렬."""
    m = re.fullmatch(r"(.*?)(?:-(\d+))?", path.stem)
    return (m.group(1), int(m.group(2) or 1))


def list_sets(data: Path) -> list[QuestionSet]:
    d = sets_dir(data)
    if not d.exists():
        return []
    paths = sorted(d.glob("*.json"), key=_set_order)
    return [QuestionSet.model_validate_json(p.read_text(encoding="utf-8")) for p in paths]


# ---------------------------------------------------------------------------
# 응답 기록
# ---------------------------------------------------------------------------
_CIRC = {"①": 1, "②": 2, "③": 3, "④": 4, "⑤": 5}
_BLANK = {"-", "x", "X", "0", "?"}
_SCORE = re.compile(r"^(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)$")

Response = int | None | list   # 선택형 1~5, 무응답 None, 서술형 [점수, 만점]


def parse_responses(text: str, qset: QuestionSet) -> list[Response]:
    """'③①④ 2/3' 또는 '3 1 4 2/3' 같은 입력을 문항별 응답으로.

    선택형: 1~5 또는 ①~⑤ (붙여 써도 됨) · 무응답: - · 서술형: 점수/만점 (예: 2/3, 앞뒤를 띄어 쓴다).
    예: "③①④ 2/3 ⑤②①"
    """
    tokens: list[str] = []
    for chunk in (c for c in re.split(r"[\s,]+", text.strip()) if c):
        if _SCORE.match(chunk):
            tokens.append(chunk)                 # 서술형 점수는 한 덩어리
        elif all(ch in _CIRC or ch in "12345" or ch in _BLANK for ch in chunk):
            tokens += list(chunk)                # '③①④', '314'처럼 붙여 쓴 선택형
        else:
            raise BankError(f"'{chunk}'를 읽을 수 없음 — 선택형 1~5·①~⑤, 무응답 -, 서술형 점수/만점")
    qs = qset.questions
    if len(tokens) != len(qs):
        kinds = " ".join("서" if q.choice_style == "write" else "객" for q in qs)
        raise BankError(f"응답 {len(tokens)}개 ≠ 문항 {len(qs)}개 (문항 종류: {kinds} — 서술형은 '점수/만점')")
    out: list[Response] = []
    for i, (tok, q) in enumerate(zip(tokens, qs, strict=True), 1):
        if tok in _BLANK:
            out.append(None)
        elif q.choice_style == "write":
            m = _SCORE.match(tok)
            if not m:
                raise BankError(f"{i}번은 서술형 — '점수/만점'으로 (예: 2/{q.write_rows or 1})")
            score, full = float(m.group(1)), float(m.group(2))
            if not 0 <= score <= full or full == 0:
                raise BankError(f"{i}번 점수 {tok}가 올바르지 않음")
            out.append([score, full])
        else:
            v = _CIRC.get(tok) or (int(tok) if tok.isdigit() else None)
            if v is None or not 1 <= v <= 5:
                raise BankError(f"{i}번 응답 '{tok}' — 1~5 또는 ①~⑤")
            out.append(v)
    return out


def safe_student(name: str) -> str:
    s = slug(name)
    if not s or s == "set":
        raise BankError("학생 이름(별칭)이 비어 있음")
    return s


def record(data: Path, student: str, qset: QuestionSet, responses: list[Response], date: str | None = None) -> Path:
    if not qset.set_id:
        raise BankError("은행에 저장된 세트만 기록할 수 있음 (먼저 `tutorkit bank add`)")
    d = records_dir(data)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{safe_student(student)}.jsonl"
    line = {"date": date or today(), "set": qset.set_id, "responses": responses}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return path


@dataclass
class Graded:
    no: int
    correct: float | None    # 1.0 / 0.0 / 부분 점수 비율, 무응답은 0.0, 채점 불가 None


def grade(qset: QuestionSet, responses: list[Response]) -> list[Graded]:
    out = []
    for q, r in zip(qset.questions, responses, strict=True):
        if q.choice_style == "write":
            out.append(Graded(q.no, (r[0] / r[1]) if isinstance(r, list) else 0.0))
        else:
            out.append(Graded(q.no, 1.0 if (r is not None and r - 1 == q.answer) else 0.0))
    return out


# ---------------------------------------------------------------------------
# 색인 (SQLite) — 원본 파일에서 다시 만든다
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE sets(set_id TEXT PRIMARY KEY, name TEXT, seed INT, date TEXT, n INT);
CREATE TABLE questions(qid TEXT, set_id TEXT, no INT, vtype TEXT, type_label TEXT, source TEXT,
                       source_title TEXT, answer INT, choice_style TEXT, PRIMARY KEY(set_id, no));
CREATE TABLE points(set_id TEXT, no INT, idx INT, s INT, kind TEXT, target TEXT, right TEXT,
                    tags TEXT, auto_tags INT, why TEXT);
CREATE TABLE attempts(id INTEGER PRIMARY KEY, student TEXT, date TEXT, set_id TEXT);
CREATE TABLE responses(attempt INT, set_id TEXT, no INT, response TEXT, correct REAL);
CREATE TABLE units(attempt INT, set_id TEXT, no INT, idx INT, outcome TEXT);
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
"""


def _units(q, r) -> list[tuple[int, str]]:
    """포인트 단위 결과 — correct · missed(틀린 곳을 못 찾음) · misjudged(맞는 곳을 틀렸다고 봄)."""
    pts = q.meta.get("points") or []
    if not pts or r is None or isinstance(r, list) or q.answer is None:
        return []
    chosen = r - 1
    if q.vtype == "quiz":                         # 영상·수업 페이지의 두 갈래 퀴즈 — 포인트 하나
        return [(0, "correct" if chosen == q.answer else "missed")]
    if q.vtype in ("grammar", "vocab"):
        if chosen == q.answer:
            return [(q.answer, "correct")]
        return [(q.answer, "missed")] + ([(chosen, "misjudged")] if 0 <= chosen < len(pts) else [])
    if q.vtype in ("grammar-abc", "vocab-abc") and 0 <= chosen < len(q.combos):
        row = q.combos[chosen]
        return [(i, "correct" if row[i] == p["right"] else "missed") for i, p in enumerate(pts) if i < len(row)]
    return []


def _signature(data: Path) -> str:
    """원본 파일 목록과 수정 시각 — 하나라도 바뀌거나 지워지면 색인을 다시 만든다."""
    files = sorted(list(sets_dir(data).glob("*.json")) + list(records_dir(data).glob("*.jsonl")))
    return json.dumps([(f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in files])


def rebuild(data: Path) -> sqlite3.Connection:
    data = Path(data)
    data.mkdir(parents=True, exist_ok=True)
    path = data / INDEX_NAME
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    sets = {s.set_id: s for s in list_sets(data)}
    for s in sets.values():
        con.execute("INSERT INTO sets VALUES (?,?,?,?,?)", (s.set_id, s.name, s.seed, s.date, len(s.questions)))
        for q in s.questions:
            con.execute("INSERT INTO questions VALUES (?,?,?,?,?,?,?,?,?)",
                        (q.qid, s.set_id, q.no, q.vtype, q.type_label, q.source, q.source_title, q.answer,
                         q.choice_style))
            for i, p in enumerate(q.meta.get("points") or []):
                con.execute("INSERT INTO points VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (s.set_id, q.no, i, p.get("s"), p.get("kind"), p.get("target"), p.get("right"),
                             json.dumps(p.get("tags", []), ensure_ascii=False), int(p.get("auto_tags", False)),
                             p.get("why", "")))
    rdir = records_dir(data)
    for f in sorted(rdir.glob("*.jsonl")) if rdir.exists() else []:
        student = f.stem
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            s = sets.get(rec["set"])
            if s is None or len(rec["responses"]) != len(s.questions):
                continue                                   # 세트가 없거나 형식이 다르면 건너뜀
            cur = con.execute("INSERT INTO attempts(student, date, set_id) VALUES (?,?,?)",
                              (student, rec["date"], s.set_id))
            aid = cur.lastrowid
            for q, r, g in zip(s.questions, rec["responses"], grade(s, rec["responses"]), strict=True):
                con.execute("INSERT INTO responses VALUES (?,?,?,?,?)",
                            (aid, s.set_id, q.no, json.dumps(r), g.correct))
                for idx, outcome in _units(q, r):
                    con.execute("INSERT INTO units VALUES (?,?,?,?,?)", (aid, s.set_id, q.no, idx, outcome))
    con.execute("INSERT INTO meta VALUES ('signature', ?)", (_signature(data),))
    con.commit()
    return con


def open_index(data: Path) -> sqlite3.Connection:
    """색인이 없거나 원본 파일이 바뀌었으면 다시 만든다."""
    path = Path(data) / INDEX_NAME
    if path.exists():
        con = sqlite3.connect(path)
        try:
            row = con.execute("SELECT value FROM meta WHERE key='signature'").fetchone()
        except sqlite3.DatabaseError:
            row = None
        if row and row[0] == _signature(Path(data)):
            return con
        con.close()
    return rebuild(data)


def students(con: sqlite3.Connection) -> list[str]:
    return [r[0] for r in con.execute("SELECT DISTINCT student FROM attempts ORDER BY student")]
