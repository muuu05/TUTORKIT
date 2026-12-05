"""인쇄용 PDF (서버) — 노트북 · 폰 브라우저에서 눌러 만들고 내려받는다 (2.0.0.dev22, 선생님: 노트북에서 수업 자료 제작).

    내신 자료        지문 여러 편 → 학생용 · 교사용 (PC의 tutorkit naesin과 같은 템플릿 · 1쪽 자동 맞춤 · 레이아웃 검사)
    시험지           숙제 초안(변형 · 기출 경향 연습 · 보강)의 문항 → 학생용 · 교사용 (tutorkit variant와 같음)
    학생별 보충       기출 경향 × 이 학생의 정답률 → 종이 시험지 (서술형 포함) — web/trends.supplement
    교사용 리포트    tutorkit report --pdf와 같음
    학부모용 분석지   정답률 · 유형 · 영역 · 과제별 점수 + 선생님이 적은 의견 (지문 글 없음)

만들기는 작업 큐(jobs)에서 따로 띄운 프로세스로 (printjob.py — 메모리 300MB를 쓰고 돌려주려고).
파일은 /data/prints/<ID>/. 학부모용(이름 · 의견이 들어감)은 하루 뒤, 나머지는 30일 뒤 지운다 — 목록을 열 때 정리.
교사용 · 교사용 리포트 행은 교사용 자료 DB(tp.prints, dev56)에, 나머지는 운영 DB에 — 읽을 때는 all_prints로 함께.
기출 원문이 든 PDF는 수업용으로만 (CLAUDE.md 8번) — 학부모용에는 지문 글을 넣지 않는다.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import db

DIR = "prints"
KEEP_DAYS = 30
PARENT_HOURS = 24
TIMEOUT = 600
MAX_PASSAGES = 12
KIND_KO = {"naesin": "내신 자료", "set": "시험지", "supplement": "보충 자료지", "report": "교사용 리포트",
           "parent": "학부모용 분석지", "workbook": "단원 워크북", "analysis": "지문 분석(수업용)"}
EDITION_KO = {"student": "학생용", "teacher": "교사용", "report": "교사용", "parent": "학부모용"}
# 자료 이름에 쓰는 짧은 종류 (선생님: 내가 구분하기 쉽게 — 2.0.0.dev49)
KIND_SHORT = {"naesin": "내신 자료", "set": "변형 문제", "supplement": "보충 자료지", "report": "리포트",
              "parent": "학부모 분석지", "workbook": "워크북", "analysis": "지문 분석", "upload": "올린 자료"}
# 학생 자료함 칸 (선생님: 부교재 · 교과서 · 모의고사 · 일반 수업자료)
CATEGORIES = {"textbook": "교과서", "mock": "모의고사", "sub": "부교재", "class": "수업 자료"}
UPLOAD_EXT = {".pdf": "application/pdf", ".hwp": "application/x-hwp", ".hwpx": "application/haansofthwpx",
              ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
              ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
              ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
              ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
UPLOAD_MAX = 30 * 1024 * 1024


VIEW = "all_prints"                     # 운영 DB + 교사용 자료 DB (db._teacher_prints)
EDITIONS = {"student": "학생용 · 수업용", "teacher": "교사용"}     # 목록 거르기 (?e=) — 운영 DB · 교사용 자료 DB


def table_for(edition: str) -> str:
    """새 행을 넣을 표 — 교사용은 교사용 자료 DB, 나머지는 운영 DB."""
    return "tp.prints" if edition in db.TEACHER_EDITIONS else "main.prints"


def _both(con, sql: str, args: tuple = ()) -> int:
    """UPDATE · DELETE를 두 DB의 prints에 — sql 안의 {t}를 표 이름으로 바꿔서."""
    return sum(con.execute(sql.format(t=t), args).rowcount for t in ("main.prints", "tp.prints"))


def fingerprint(kind: str, spec: dict) -> str:
    """같은 내용인지 — 종류 · 판 · 데이터로 계산하고 제목은 뺀다 (이름만 바꿔 다시 만들어도 같은 자료로 본다)."""
    body = {k: v for k, v in spec.items() if k != "title"}
    if isinstance(body.get("qset"), dict):
        body["qset"] = {k: v for k, v in body["qset"].items() if k not in ("name", "created", "set_id")}
    raw = json.dumps({"kind": kind, **body}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def source_of(title: str, kind: str) -> str:
    """제목에서 종류 꼬리를 뗀 출처 이름 — 'X 워크북' → 'X', 'X 지문 분석 (수업용)' → 'X'."""
    t = " ".join((title or "").split())
    for tail in (" 지문 분석 (수업용)", " 지문 분석", " 워크북", " 확인 숙제"):
        if t.endswith(tail):
            return t[: -len(tail)].strip()
    return t


def nice_name(row, alias: str = "") -> str:
    """자료 이름 규칙 — '학생 · 출처 · 종류 · 판' (예: 건희 · 2025.10 고1 (33~40) · 워크북 · 교사용)."""
    keys = row.keys()
    kind = row["kind"]
    src = (row["source"] if "source" in keys and row["source"] else "") or source_of(row["title"], kind)
    parts = [alias] if alias else []
    parts.append(src or "자료")
    if kind != "upload":
        parts.append(KIND_SHORT.get(kind, KIND_KO.get(kind, kind)))
        ed = "수업용" if kind == "analysis" else EDITION_KO.get(row["edition"], "")
        if ed:
            parts.append(ed)
    return " · ".join(p for p in parts if p)


def guess_category(kind: str, title: str, unit_note: str = "") -> str:
    if unit_note.startswith("모의고사 지문에서") or "모의고사" in (title or "") or "학력평가" in (title or ""):
        return "mock"
    if kind in ("workbook", "analysis"):
        return "textbook"
    return "class" if kind in ("set", "supplement", "naesin") else ""


def ready() -> bool:
    """서버에 PDF 부품(WeasyPrint)이 있나 — 없으면 화면에 '다시 배포' 안내 (Dockerfile에 들어 있다)."""
    import importlib.util

    return importlib.util.find_spec("weasyprint") is not None


class PrintProblem(ValueError):
    """만들 수 없음 — 화면에 그대로 보여 줄 한국어."""


def root(data: str | Path) -> Path:
    return Path(data) / DIR


def _iso(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def report_dict(rep) -> dict:
    """StudentReport → JSON으로 넘길 수 있는 dict (printjob._report가 되살린다)."""
    return dataclasses.asdict(rep)


# ---------------------------------------------------------------------------
# 만들기 (작업 큐에서)
# ---------------------------------------------------------------------------
def run_job(spec: dict, data: str | Path, timeout: int = TIMEOUT) -> tuple[Path, list[dict]]:
    """printjob을 따로 띄운 프로세스로 → (폴더, 만든 파일 목록). 실패하면 RuntimeError(한국어)."""
    pid = db.new_id("r_", 8)
    out = root(data) / pid
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False)
        spec_path = f.name
    try:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        p = subprocess.run([sys.executable, "-m", "tutorkit.web.printjob", spec_path, str(out)],
                           capture_output=True, text=True, encoding="utf-8", timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        shutil.rmtree(out, ignore_errors=True)
        raise RuntimeError(f"PDF 만들기가 {timeout // 60}분 안에 끝나지 않았어요 — "
                           "지문 수를 줄여 다시 해 주세요") from None
    finally:
        Path(spec_path).unlink(missing_ok=True)       # 학부모용 이름 · 의견이 든 파일 — 남기지 않는다
    last = (p.stdout or "").strip().splitlines()[-1:] or [""]
    try:
        res = json.loads(last[0])
    except ValueError:
        res = {}
    if p.returncode != 0 or "files" not in res:
        shutil.rmtree(out, ignore_errors=True)
        why = res.get("error")
        if not why:
            tail = ((p.stderr or "").strip().splitlines() or ["알 수 없는 오류"])[-1]
            why = f"PDF를 만들지 못했어요 — {tail[:300]}"
        raise RuntimeError(why)
    return out, res["files"]


def _expiry(kind: str, student_id: str) -> str | None:
    """학생 자료함에 든 자료는 지우지 않는다 (선생님이 지울 때까지). 학부모용은 하루, 나머지는 30일."""
    now = dt.datetime.now(dt.timezone.utc)
    if kind == "parent":
        return _iso(now + dt.timedelta(hours=PARENT_HOURS))
    if student_id:
        return None
    return _iso(now + dt.timedelta(days=KEEP_DAYS))


def save(con, jid: str, kind: str, title: str, out: Path, files: list[dict], set_id: str = "",
         meta: dict | None = None) -> list[str]:
    meta = meta or {}
    student, cat = meta.get("student_id", ""), meta.get("category", "")
    fp, src = meta.get("fingerprint", ""), meta.get("source", "") or source_of(title, kind)
    ids = []
    with db.Tx(con):
        for i, f in enumerate(files):
            rid = out.name if i == 0 else f"{out.name}_{i}"
            ffp = f"{fp}:{f['edition']}" if fp else ""
            if ffp:                                   # 같은 내용을 새로 만들었으면 예전 것은 목록에서 숨긴다
                _both(con, "UPDATE {t} SET hidden = 1 WHERE fingerprint = ? AND hidden = 0", (ffp,))
            con.execute(f"INSERT INTO {table_for(f['edition'])} (id, job_id, kind, edition, title, file, pages, "
                        "problems, created_at, "
                        "expires_at, set_id, student_id, category, source, fingerprint) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (rid, jid, kind, f["edition"], title, f"{out.name}/{f['file']}", int(f.get("pages") or 0),
                         json.dumps({"errors": f.get("errors", []), "warnings": f.get("warnings", [])},
                                    ensure_ascii=False), db.now(), _expiry(kind, student), set_id,
                         student, cat, src, ffp))
            ids.append(rid)
    return ids


def make(con, jid: str, data: str | Path, kind: str, title: str, spec: dict, progress, set_id: str = "",
         meta: dict | None = None) -> None:
    eds = spec.get("editions") or ["student"]
    names = " · ".join(EDITION_KO.get(e, e) for e in eds) if kind not in ("analysis", "report", "parent") else ""
    progress(f"{KIND_KO.get(kind, kind)} PDF를 만드는 중{' (' + names + ')' if names else ''} — 지문이 많으면 1~2분")
    out, files = run_job(spec, data)
    progress(f"{KIND_KO.get(kind, kind)} PDF 저장하는 중 ({len(files)}/{len(files)})")
    save(con, jid, kind, title, out, files, set_id, meta)
    bad = sum(bool(f.get("errors")) for f in files)
    extra = f" (레이아웃 검사 오류 {bad}개 — 확인해 주세요)" if bad else ""
    progress(f"{KIND_KO.get(kind, kind)} PDF {len(files)}개를 만들었어요{extra}")


# ---------------------------------------------------------------------------
# 작업 내용 (spec)
# ---------------------------------------------------------------------------
def naesin_spec(rows: list, title: str, editions: list[str]) -> dict:
    """rows = 지문 행 (검사 오류가 있는 지문은 받지 않는다 — PDF는 검사를 통과한 데이터로만)."""
    if not rows:
        raise PrintProblem("지문을 하나 이상 골라 주세요")
    if len(rows) > MAX_PASSAGES:
        raise PrintProblem(f"한 번에 {MAX_PASSAGES}편까지예요 — 나눠서 만들어 주세요")
    bad = [r["name"] for r in rows if any(x.get("severity") == "error" for x in json.loads(r["problems"] or "[]"))]
    if bad:
        raise PrintProblem("검사 오류가 있는 지문은 PDF로 만들지 않아요: " + ", ".join(bad[:5]))
    return {"kind": "naesin", "title": title, "editions": _eds(editions),
            "passages": [{"name": r["name"], "body": r["body"]} for r in rows]}


def set_spec(qset, title: str, editions: list[str], per_page: int = 1) -> dict:
    if not qset.questions:
        raise PrintProblem("문항이 없어요")
    q = qset.model_copy(update={"name": title or qset.name})
    return {"kind": "set", "title": q.name, "editions": _eds(editions), "per_page": 2 if per_page == 2 else 1,
            "qset": json.loads(q.model_dump_json())}


def workbook_spec(u, title: str, editions: list[str]) -> dict:
    return {"kind": "workbook", "title": title, "editions": _eds(editions),
            "unit": json.loads(u.model_dump_json(by_alias=True))}


def analysis_spec(u, title: str) -> dict:
    """교과서 본문이 든 수업용 판 — 학생용 한 가지뿐 (정답이 따로 없음)."""
    return {"kind": "analysis", "title": title, "editions": ["student"],
            "unit": json.loads(u.model_dump_json(by_alias=True))}


def _eds(editions: list[str]) -> list[str]:
    eds = [e for e in ("student", "teacher") if e in (editions or [])]
    if not eds:
        raise PrintProblem("학생용 · 교사용 중 하나 이상 골라 주세요")
    return eds


def clean_text(text: str, n: int) -> str:
    return "\n".join(" ".join(line.split()) for line in (text or "").replace("\r", "").split("\n")).strip()[:n]


# ---------------------------------------------------------------------------
# 목록 · 내려받기 · 지우기
# ---------------------------------------------------------------------------
def sweep(con, data: str | Path) -> int:
    """기한이 지난 PDF를 지운다 (학부모용 하루 · 나머지 30일)."""
    now = db.now()
    rows = con.execute(f"SELECT id, file FROM {VIEW} WHERE expires_at IS NOT NULL AND expires_at < ?",
                       (now,)).fetchall()
    for r in rows:
        _remove_file(data, r["file"])
    if rows:
        _both(con, "DELETE FROM {t} WHERE expires_at IS NOT NULL AND expires_at < ?", (now,))
    return len(rows)


def _remove_file(data, rel: str) -> None:
    path = (root(data) / rel).resolve()
    if root(data).resolve() in path.parents:
        path.unlink(missing_ok=True)
        try:
            path.parent.rmdir()                     # 폴더가 비었으면
        except OSError:
            pass


def items(con, jid: str | None = None, n: int = 60, student: str | None = None, category: str | None = None,
          hidden: bool = False, edition: str | None = None) -> list:
    """edition: 'teacher'(교사용 자료 DB) · 'student'(운영 DB — 학생용 · 수업용 · 올린 자료 등) · None(둘 다)."""
    if jid:
        return con.execute(f"SELECT * FROM {VIEW} WHERE job_id = ? ORDER BY id", (jid,)).fetchall()
    where, args = ([] if hidden else ["hidden = 0"]), []
    src = {"teacher": "tp.prints", "student": "main.prints"}.get(edition or "", VIEW)
    if student is not None:
        where.append("student_id = ?")
        args.append(student)
    if category:
        where.append("category = ?")
        args.append(category)
    sql = f"SELECT * FROM {src}" + (" WHERE " + " AND ".join(where) if where else "")
    return con.execute(sql + " ORDER BY created_at DESC, id LIMIT ?", (*args, n)).fetchall()


def duplicates(con, fp: str) -> list:
    """같은 내용으로 이미 만든 PDF (숨긴 것 빼고)."""
    if not fp:
        return []
    return con.execute(f"SELECT * FROM {VIEW} WHERE fingerprint LIKE ? AND hidden = 0 ORDER BY created_at DESC",
                       (fp + ":%",)).fetchall()


def counts(con) -> dict:
    """학생별 · 칸별 자료 수 — {(학생, 칸): n} (숨긴 것 빼고)."""
    out: dict = {}
    for r in con.execute(f"SELECT student_id, category, COUNT(*) AS n FROM {VIEW} WHERE hidden = 0 "
                         "GROUP BY student_id, category"):
        out[(r["student_id"], r["category"])] = r["n"]
    return out


def file_to(con, rid: str, student_id: str, category: str) -> None:
    """자료함 옮기기 — 학생을 정하면 기한 없이 두고, 학생을 빼면 30일 뒤 지운다 (학부모용은 그대로 하루)."""
    row = get(con, rid)
    if row is None:
        return
    cat = category if category in CATEGORIES else ""
    exp = row["expires_at"] if row["kind"] == "parent" else _expiry(row["kind"], student_id)
    _both(con, "UPDATE {t} SET student_id = ?, category = ?, expires_at = ? WHERE id = ?",
          (student_id, cat, exp, rid))


def hide_old_copies(con) -> int:
    """같은 내용(또는 예전 자료는 같은 이름 · 종류 · 판)으로 여러 번 만든 것 — 가장 새것만 두고 숨긴다."""
    n = 0
    rows = con.execute(f"SELECT id, kind, edition, title, fingerprint, created_at FROM {VIEW} WHERE hidden = 0 "
                       "AND kind != 'upload' ORDER BY created_at DESC").fetchall()
    seen = set()
    for r in rows:
        key = r["fingerprint"] or f"old:{r['kind']}:{r['edition']}:{' '.join((r['title'] or '').split())}"
        if key in seen:
            _both(con, "UPDATE {t} SET hidden = 1 WHERE id = ?", (r["id"],))
            n += 1
        seen.add(key)
    return n


def copy_groups(con) -> int:
    """hide_old_copies가 숨길 개수 (화면 안내용)."""
    rows = con.execute(f"SELECT kind, edition, title, fingerprint FROM {VIEW} WHERE hidden = 0 AND kind != 'upload'"
                       ).fetchall()
    keys = [r["fingerprint"] or f"old:{r['kind']}:{r['edition']}:{' '.join((r['title'] or '').split())}"
            for r in rows]
    return len(keys) - len(set(keys))


def save_upload(con, data: str | Path, student_id: str, category: str, name: str, filename: str,
                blob: bytes) -> str:
    """선생님이 올린 수업 자료 (PDF · 한글 · 워드 · 그림) — 학생 자료함에 기한 없이."""
    ext = Path(filename or "").suffix.lower()
    if ext not in UPLOAD_EXT:
        raise PrintProblem("PDF · 한글(hwp, hwpx) · 워드 · 파워포인트 · 엑셀 · 그림(png, jpg) 파일만 올릴 수 있어요")
    if not blob:
        raise PrintProblem("빈 파일이에요")
    if len(blob) > UPLOAD_MAX:
        raise PrintProblem("30MB까지 올릴 수 있어요")
    rid = db.new_id("r_", 8)
    folder = root(data) / rid
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"file{ext}").write_bytes(blob)
    title = " ".join((name or Path(filename).stem).split())[:80] or "올린 자료"
    pages = 0
    if ext == ".pdf":
        try:
            import pypdfium2 as pdfium

            pages = len(pdfium.PdfDocument(blob))
        except Exception:  # noqa: BLE001 — 쪽수는 몰라도 저장은 한다
            pages = 0
    con.execute("INSERT INTO main.prints (id, job_id, kind, edition, title, file, pages, problems, created_at, "
                "expires_at, student_id, category, source, orig_name) "
                "VALUES (?, '', 'upload', '', ?, ?, ?, '{}', ?, NULL, ?, ?, ?, ?)",
                (rid, title, f"{rid}/file{ext}", pages, db.now(), student_id,
                 category if category in CATEGORIES else "class", title, Path(filename).name[:120]))
    return rid


def mimetype_of(row) -> str:
    return UPLOAD_EXT.get(Path(row["file"]).suffix.lower(), "application/octet-stream")


def get(con, rid: str):
    return con.execute(f"SELECT * FROM {VIEW} WHERE id = ?", (rid,)).fetchone()


def path_of(data: str | Path, row) -> Path | None:
    path = (root(data) / row["file"]).resolve()
    if root(data).resolve() not in path.parents or not path.is_file():
        return None
    return path


def download_name(row, alias: str = "") -> str:
    """내려받는 파일 이름도 같은 규칙 — 학생_출처_종류_판.확장자 (파일 이름에 못 쓰는 글자는 바꾼다)."""
    name = nice_name(row, alias).replace(" · ", "_")
    for ch in '/\\:*?"<>|':
        name = name.replace(ch, "_")
    ext = Path(row["file"]).suffix.lower() or ".pdf"
    return " ".join(name.split())[:90] + ext


def delete(con, data: str | Path, rid: str) -> None:
    row = get(con, rid)
    if row is not None:
        _remove_file(data, row["file"])
        _both(con, "DELETE FROM {t} WHERE id = ?", (rid,))
