"""서버에서 학생 리포트 — PC의 `tutorkit report` · `recommend`와 같은 계산을 서버 기록으로.

과제(문항 세트)와 끝낸 시도를 임시 문항 은행 폴더로 옮겨 적고, 같은 색인(bank.rebuild)과 리포트 함수를 쓴다.
리포트는 판단 근거일 뿐 — 다음 수업은 선생님이 정한다 (★).
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path

from .. import bank as B
from .. import report as R
from . import library, service


def student_report(con: sqlite3.Connection, sid: str, with_suggestion: bool = True):
    """→ (StudentReport, Suggestion | None). 기록이 없으면 sessions가 빈 리포트."""
    s = service.student(con, sid)
    if s is None:
        raise KeyError(sid)
    key = B.safe_student(s["alias"])
    with tempfile.TemporaryDirectory(prefix="tk-report-") as tmp:
        root = Path(tmp)
        sets = B.sets_dir(root)
        sets.mkdir(parents=True)
        for row in con.execute("SELECT DISTINCT set_id, qset FROM assignments WHERE set_id != ''"):
            path = sets / f"{row['set_id']}.json"
            if not path.exists():
                path.write_text(row["qset"], encoding="utf-8")
        recs = [r for r in service.finished_records(con) if r["student_id"] == sid and r["set"]]
        rdir = B.records_dir(root)
        rdir.mkdir(parents=True)
        with (rdir / f"{key}.jsonl").open("w", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps({"date": r["date"], "set": r["set"], "responses": r["responses"]},
                                   ensure_ascii=False) + "\n")
        idx = B.rebuild(root)
        try:
            rep = R.build_report(idx, key)
            sug = R.recommend(idx, key, library.pool(con)) if with_suggestion and rep.sessions else None
        finally:
            idx.close()
    rep.student = s["alias"]
    return rep, sug
