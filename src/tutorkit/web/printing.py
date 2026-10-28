"""인쇄용 PDF (서버) — 노트북 · 폰 브라우저에서 눌러 만들고 내려받는다 (2.0.0.dev22, 선생님: 노트북에서 수업 자료 제작).

    내신 자료        지문 여러 편 → 학생용 · 교사용 (PC의 tutorkit naesin과 같은 템플릿 · 1쪽 자동 맞춤 · 레이아웃 검사)
    시험지           숙제 초안(변형 · 기출 경향 연습 · 보강)의 문항 → 학생용 · 교사용 (tutorkit variant와 같음)
    학생별 보충       기출 경향 × 이 학생의 정답률 → 종이 시험지 (서술형 포함) — web/trends.supplement
    교사용 리포트    tutorkit report --pdf와 같음
    학부모용 분석지   정답률 · 유형 · 영역 · 과제별 점수 + 선생님이 적은 의견 (지문 글 없음)

만들기는 작업 큐(jobs)에서 따로 띄운 프로세스로 (printjob.py — 메모리 300MB를 쓰고 돌려주려고).
파일은 /data/prints/<ID>/. 학부모용(이름 · 의견이 들어감)은 하루 뒤, 나머지는 30일 뒤 지운다 — 목록을 열 때 정리.
기출 원문이 든 PDF는 수업용으로만 (CLAUDE.md 8번) — 학부모용에는 지문 글을 넣지 않는다.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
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


def save(con, jid: str, kind: str, title: str, out: Path, files: list[dict], set_id: str = "") -> list[str]:
    now = dt.datetime.now(dt.timezone.utc)
    exp = now + (dt.timedelta(hours=PARENT_HOURS) if kind == "parent" else dt.timedelta(days=KEEP_DAYS))
    ids = []
    with db.Tx(con):
        for i, f in enumerate(files):
            rid = out.name if i == 0 else f"{out.name}_{i}"
            con.execute("INSERT INTO prints (id, job_id, kind, edition, title, file, pages, problems, created_at, "
                        "expires_at, set_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (rid, jid, kind, f["edition"], title, f"{out.name}/{f['file']}", int(f.get("pages") or 0),
                         json.dumps({"errors": f.get("errors", []), "warnings": f.get("warnings", [])},
                                    ensure_ascii=False), db.now(), _iso(exp), set_id))
            ids.append(rid)
    return ids


def make(con, jid: str, data: str | Path, kind: str, title: str, spec: dict, progress, set_id: str = "") -> None:
    progress(f"{KIND_KO.get(kind, kind)} PDF를 만드는 중 (지문이 많으면 1~2분)")
    out, files = run_job(spec, data)
    save(con, jid, kind, title, out, files, set_id)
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
    rows = con.execute("SELECT id, file FROM prints WHERE expires_at IS NOT NULL AND expires_at < ?", (now,)).fetchall()
    for r in rows:
        _remove_file(data, r["file"])
    if rows:
        con.execute("DELETE FROM prints WHERE expires_at IS NOT NULL AND expires_at < ?", (now,))
    return len(rows)


def _remove_file(data, rel: str) -> None:
    path = (root(data) / rel).resolve()
    if root(data).resolve() in path.parents:
        path.unlink(missing_ok=True)
        try:
            path.parent.rmdir()                     # 폴더가 비었으면
        except OSError:
            pass


def items(con, jid: str | None = None, n: int = 60) -> list:
    if jid:
        return con.execute("SELECT * FROM prints WHERE job_id = ? ORDER BY id", (jid,)).fetchall()
    return con.execute("SELECT * FROM prints ORDER BY created_at DESC, id LIMIT ?", (n,)).fetchall()


def get(con, rid: str):
    return con.execute("SELECT * FROM prints WHERE id = ?", (rid,)).fetchone()


def path_of(data: str | Path, row) -> Path | None:
    path = (root(data) / row["file"]).resolve()
    if root(data).resolve() not in path.parents or not path.is_file():
        return None
    return path


def download_name(row) -> str:
    name = " ".join((row["title"] or "자료").split())[:60].replace("/", "_").replace("\\", "_")
    ed = "수업용" if row["kind"] == "analysis" else EDITION_KO.get(row["edition"], row["edition"])
    return f"{name}_{ed}.pdf"


def delete(con, data: str | Path, rid: str) -> None:
    row = get(con, rid)
    if row is not None:
        _remove_file(data, row["file"])
        con.execute("DELETE FROM prints WHERE id = ?", (rid,))
