"""인쇄용 PDF 만들기 (서버) — 따로 띄운 파이썬 프로세스에서 돈다.

    python -m tutorkit.web.printjob 작업.json 출력폴더

WeasyPrint는 한글 글꼴을 읽고 쪽을 짜느라 한 번에 300MB 넘게 쓴다 (2026-10-27 잰 값: 지문 1~6편 모두 약 350MB).
서버(Fly.io 512MB)의 웹 프로세스 안에서 만들면 그 메모리가 돌아오지 않으니, 만들 때만 프로세스를 띄우고 끝나면 닫는다.

작업.json
    {"kind": "naesin", "title": …, "editions": ["student", "teacher"], "passages": [{"name", "body"}, …]}
    {"kind": "set", "title": …, "editions": […], "qset": {…}, "per_page": 1}
    {"kind": "report", "title": …, "report": {…}}                     교사용 리포트 (PC의 tutorkit report --pdf와 같음)
    {"kind": "parent", "title": …, "report": {…}, "name": "", "note": "", "plan": ""}
    {"kind": "workbook", "title": …, "editions": […], "unit": {…}}  단원 워크북 (workbook.Unit)
    {"kind": "analysis", "title": …, "unit": {…}}                    지문 분석 수업용 판 (교과서 본문 · 해석 포함)
→ 표준 출력에 JSON 한 줄: {"files": [{"edition", "file", "pages", "errors": [...], "warnings": [...]}]}

검사는 PC 명령과 같다: 지문 데이터 규칙(오류면 만들지 않음) → 레이아웃 규칙(Scope.DOCUMENT). 레이아웃 오류가 난 PDF는
'_검수실패'를 이름에 붙여 실수로 쓰지 않게 한다 (cli._write와 같은 규칙).
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

LABEL = {"student": "학생용", "teacher": "교사용", "report": "교사용 리포트", "parent": "학부모용"}


def _lines(vs) -> tuple[list[str], list[str]]:
    from ..rules import Severity

    errors = [v.line() for v in vs if v.severity == Severity.ERROR]
    warns = [v.line() for v in vs if v.severity == Severity.WARN]
    return errors, warns


def _out(r, out: Path, stem: str, vs) -> dict:
    errors, warns = _lines(vs)
    path = out / f"{stem}_{r.edition}{'_검수실패' if errors else ''}.pdf"
    r.write(path)
    return {"edition": r.edition, "file": path.name, "pages": r.pages, "errors": errors, "warnings": warns}


def naesin(job: dict, out: Path) -> list[dict]:
    from ..ordering import sort_passages
    from ..render import naesin as N
    from ..rules import Context, Scope, run
    from . import builder

    loaded = [builder.read_passage(p["body"], p["name"]) for p in job["passages"]]
    if not job.get("keep_order"):                                # 선생님이 순서를 정하지 않았으면 낮은 번호부터
        loaded = sort_passages(loaded, key=lambda L: L.passage)
    ctx = Context(profile="personal", doc_kind="naesin")
    data = []
    for L in loaded:
        data += run(Scope.PASSAGE, L, ctx, where=L.passage.ref, ignore=L.passage.rules_ignore)
    data += run(Scope.PASSAGES, loaded, ctx)
    errors, _ = _lines(data)
    if errors:
        raise SystemExit("지문 검사에서 오류가 나서 만들지 않았어요:\n" + "\n".join(errors[:8]))
    items = N.autofit([L.passage for L in loaded], log=lambda _m: None)
    files = []
    for ed in job.get("editions") or ["student", "teacher"]:
        r = N.render_items(items, teacher=(ed == "teacher"), title=job["title"])
        r.pdf = r.document.write_pdf()
        files.append(_out(r, out, "naesin", run(Scope.DOCUMENT, r, ctx, where=LABEL[ed])))
    return files


def qset_pdf(job: dict, out: Path) -> list[dict]:
    from ..render.variants import render_set
    from ..rules import Context, Scope, run
    from ..variants.model import QuestionSet

    qset = QuestionSet.model_validate(job["qset"])
    ctx = Context(profile="personal", doc_kind="variants")
    vs = []
    for q in qset.questions:
        vs += run(Scope.QUESTION, q, ctx, where=f"{q.no}번 ({q.source})")
    vs += run(Scope.QUESTIONS, qset.questions, ctx)
    errors, _ = _lines(vs)
    if errors:
        raise SystemExit("문항 검사에서 오류가 나서 만들지 않았어요:\n" + "\n".join(errors[:8]))
    per_page = 2 if int(job.get("per_page") or 1) == 2 else 1
    files = []
    for ed in job.get("editions") or ["student", "teacher"]:
        r = render_set(qset, teacher=(ed == "teacher"), per_page=per_page)
        r.pdf = r.document.write_pdf()
        files.append(_out(r, out, "set", run(Scope.DOCUMENT, r, ctx, where=LABEL[ed])))
    return files


def _report(d: dict):
    from .. import report as R

    rows = lambda xs: [R.Row(x["label"], x["correct"], x["total"], x.get("key", "")) for x in xs]  # noqa: E731
    return R.StudentReport(
        student=d["student"], since=None,
        sessions=[R.Session(s["date"], s["set_id"], s["name"], s["correct"], s["total"]) for s in d["sessions"]],
        by_type=rows(d["by_type"]), by_tag=rows(d["by_tag"]), by_source=rows(d.get("by_source", [])),
        misses=[R.Miss(**m) for m in d.get("misses", [])], auto_tags=bool(d.get("auto_tags")))


def report_pdf(job: dict, out: Path) -> list[dict]:
    from .. import report as R

    r = R.render_pdf(_report(job["report"]))
    r.pdf = r.document.write_pdf()
    return [_out(r, out, "report", [])]


def parent(job: dict, out: Path) -> list[dict]:
    """학부모용 결과 분석지 — 정답률 · 유형 · 영역 · 과제별 점수만. 지문 글 · 놓친 표현은 넣지 않는다 (기출 원문이
    밖으로 나가지 않게). 이름 · 선생님 의견은 이 PDF에만 들어가고 서버 DB에는 남지 않는다."""
    from .. import report as R
    from ..render import css, env, render

    rep = _report(job["report"])
    name = " ".join(str(job.get("name") or "").split())[:20] or rep.student
    strong = [r for r in rep.by_type if r.total >= R.MIN_COUNT and r.rate >= R.WEAK_TYPE_RATE]
    strong.sort(key=lambda r: (-r.rate, -r.total))
    weak = [r for r in rep.by_type if r.total >= R.MIN_COUNT and r.rate < R.WEAK_TYPE_RATE]
    weak_tags = [r for r in rep.by_tag if r.total >= R.MIN_COUNT and r.rate < R.WEAK_TAG_RATE]
    html = env().get_template("parent.html.j2").render(
        r=rep, name=name, strong=strong[:3], weak=weak[:3], weak_tags=weak_tags[:3],
        note=str(job.get("note") or "").strip()[:1200], plan=str(job.get("plan") or "").strip()[:800],
        weak_type=R.WEAK_TYPE_RATE, weak_tag=R.WEAK_TAG_RATE, min_count=R.MIN_COUNT,
        made=job.get("date") or dt.date.today().isoformat())
    r = render("parent", "parent", html, css("report.css", "parent.css"), units=[name])
    r.pdf = r.document.write_pdf()
    return [_out(r, out, "parent", [])]


def workbook(job: dict, out: Path) -> list[dict]:
    """단원 워크북 — 단원 검사(U1xx) 오류면 만들지 않는다. 확인(★)은 서버 화면이 먼저 막는다."""
    from .. import workbook as WB
    from ..render.workbook import render_unit
    from ..rules import Context, Scope, run

    u = WB.Unit.model_validate(job["unit"])
    ctx = Context(profile="personal", doc_kind="workbook")
    errors, _ = _lines(run(Scope.UNIT, u, ctx, where=u.title, ignore=u.rules_ignore))
    if errors:
        raise SystemExit("단원 검사에서 오류가 나서 만들지 않았어요:\n" + "\n".join(errors[:8]))
    files = []
    for ed in job.get("editions") or ["student", "teacher"]:
        r = render_unit(u, teacher=(ed == "teacher"))
        r.pdf = r.document.write_pdf()
        files.append(_out(r, out, "workbook", run(Scope.DOCUMENT, r, ctx, where=LABEL[ed])))
    return files


def analysis(job: dict, out: Path) -> list[dict]:
    """지문 분석 수업용 판 — 교과서 본문 · 해석이 들어가므로 수업용으로만 (파일 이름에 '수업용')."""
    from .. import workbook as WB
    from ..render.workbook import AnalysisProblem, render_analysis
    from ..rules import Context, Scope, run

    u = WB.Unit.model_validate(job["unit"])
    ctx = Context(profile="personal", doc_kind="workbook")
    errors, _ = _lines(run(Scope.UNIT, u, ctx, where=u.title, ignore=u.rules_ignore))
    if errors:
        raise SystemExit("단원 검사에서 오류가 나서 만들지 않았어요:\n" + "\n".join(errors[:8]))
    try:
        r = render_analysis(u)
    except AnalysisProblem as e:
        raise SystemExit(str(e)) from None
    r.pdf = r.document.write_pdf()
    return [_out(r, out, "analysis", run(Scope.DOCUMENT, r, ctx, where="수업용"))]


KINDS = {"naesin": naesin, "set": qset_pdf, "report": report_pdf, "parent": parent, "workbook": workbook,
         "analysis": analysis}


def main(argv: list[str]) -> int:
    job = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    out = Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    try:
        files = KINDS[job["kind"]](job, out)
    except SystemExit as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 2
    print(json.dumps({"files": files}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
