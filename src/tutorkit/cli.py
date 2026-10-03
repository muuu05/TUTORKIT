"""명령줄 — `tutorkit --help`

    tutorkit check   examples/naesin                       # 데이터 규칙 검사
    tutorkit naesin  examples/naesin -o out --name 2학기기말  # 내신 자료 PDF (학생용·교사용)
    tutorkit variant examples/original -o out --types grammar,order,insert --seed 1
    tutorkit vocab   examples/vocab/day29-39_t1.json -o out/vocab_t1.pdf
    tutorkit extract 문제지.pdf 해설지.pdf --q 21,29 --exam "2022.11 고1" -o raw/2211.json
    tutorkit rules   # 규칙 목록 = 디자인 원칙 문서
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import typer

from . import __version__
from .io import DataError, Loaded, dump_passage, load_passages, load_sources
from .rules import REGISTRY, Context, Report, Scope, catalog_markdown, run

app = typer.Typer(add_completion=False, no_args_is_help=True, rich_markup_mode=None,
                  help="tutorkit — 과외 자료 제작 툴킷 (데이터 → 규칙 검수 → 흑백 인쇄용 PDF)")


def _echo(msg: str = "") -> None:
    typer.echo(msg)


def _load(data: list[str]) -> list[Loaded]:
    try:
        return load_passages(data)
    except DataError as e:
        _echo("데이터를 읽지 못했습니다:")
        for p in e.problems:
            _echo(f"  ✗ {p}")
        raise typer.Exit(2) from e


def _ctx(profile: str, source: list[str] | None, ignore: str, kind: str = "") -> Context:
    if profile not in ("personal", "distribute"):
        raise typer.BadParameter("--profile은 personal 또는 distribute")
    return Context(profile=profile, sources=load_sources(source) if source else None,
                   ignore={x.strip() for x in ignore.split(",") if x.strip()}, doc_kind=kind)


def check_data(loaded: list[Loaded], ctx: Context) -> Report:
    rep = Report()
    for L in loaded:
        p = L.passage
        rep.extend(run(Scope.PASSAGE, L, ctx, where=p.ref, ignore=p.rules_ignore))
        if ctx.sources is not None:
            rep.extend(run(Scope.SOURCE, L, ctx, where=p.ref, ignore=p.rules_ignore))
    rep.extend(run(Scope.PASSAGES, loaded, ctx))
    return rep


def _save_report(rep: Report, out: Path, name: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}_report.json").write_text(rep.to_json(), encoding="utf-8")


def _write(rendered, out: Path, name: str, rep: Report) -> Path:
    """레이아웃 오류가 있으면 파일 이름에 '_검수실패'를 붙여 실수로 배포하지 않게 한다."""
    suffix = "_검수실패" if rep.errors else ""
    return rendered.write(out / f"{name}_{rendered.edition}{suffix}.pdf")


# ---------------------------------------------------------------------------
@app.command()
def check(data: list[str] = typer.Argument(..., help="지문 파일·폴더·glob"),
          source: list[str] = typer.Option(None, "--source", help="extract 결과 JSON (원문 대조 S201)"),
          profile: str = typer.Option("personal", help="personal | distribute (배포용이면 P302 적용)"),
          ignore: str = typer.Option("", help="끌 규칙 ID, 쉼표로 (예: D106,L405)")):
    """데이터 규칙 검사 — PDF는 만들지 않는다."""
    loaded = _load(data)
    rep = check_data(loaded, _ctx(profile, source, ignore))
    _echo(rep.format(f"데이터 검사 ({len(loaded)}지문)"))
    raise typer.Exit(0 if rep.ok else 1)


@app.command()
def naesin(data: list[str] = typer.Argument(..., help="지문 파일·폴더·glob"),
           out: Path = typer.Option(..., "-o", "--out", help="출력 폴더"),
           name: str = typer.Option("naesin", help="파일 이름 앞부분"),
           source: list[str] = typer.Option(None, "--source", help="extract 결과 JSON (원문 대조)"),
           profile: str = typer.Option("personal"),
           ignore: str = typer.Option(""),
           only: str = typer.Option("", help="student 또는 teacher만"),
           force: bool = typer.Option(False, help="데이터 오류가 있어도 진행")):
    """내신 대비 지문 분석 자료 — 학생용·교사용 PDF."""
    from .render import naesin as N

    loaded = _load(data)
    ctx = _ctx(profile, source, ignore, kind="naesin")
    rep = check_data(loaded, ctx)
    _echo(rep.format(f"데이터 검사 ({len(loaded)}지문)"))
    if not rep.ok and not force:
        _save_report(rep, out, name)
        _echo("검사를 통과하지 못해 중단합니다 (--force로 강제 진행)")
        raise typer.Exit(1)
    _echo("1쪽 자동 맞춤")
    items = N.autofit([L.passage for L in loaded], log=_echo)
    editions = [e for e in ("student", "teacher") if not only or only == e]
    layout = Report()
    for ed in editions:
        r = N.render_items(items, teacher=(ed == "teacher"), title=name)
        r.pdf = r.document.write_pdf()
        vs = run(Scope.DOCUMENT, r, ctx, where=_label(ed))
        layout.extend(vs)
        path = _write(r, out, name, Report(vs))
        starts = [r.anchors.get(f"p{i}-start", 0) for i in range(len(items))] + [r.pages]
        sizes = [b - a for a, b in zip(starts, starts[1:], strict=False)]
        _echo(f"  {_label(ed)} {r.pages}쪽 (지문별 {sizes}) → {path}")
    _echo(layout.format("레이아웃 검사"))
    rep.extend(layout.violations)
    _save_report(rep, out, name)
    raise typer.Exit(0 if rep.ok else 1)


def _label(edition: str) -> str:
    return "교사용" if edition == "teacher" else "학생용"


@app.command()
def variant(data: list[str] = typer.Argument(..., help="지문 파일·폴더·glob"),
            out: Path = typer.Option(..., "-o", "--out"),
            name: str = typer.Option("변형 문제", help="세트 이름 (파일 이름에도 씀)"),
            types: str = typer.Option("grammar,vocab,grammar-abc,order,insert,blank,grammar-fix",
                                      help="유형 목록 (tutorkit types 참고)"),
            seed: int = typer.Option(1, help="같은 시드면 같은 문항"),
            per_page: int = typer.Option(1, "--per-page", help="1 또는 2"),
            trial: bool = typer.Option(False, help="시범 수업형: 교사용에서 문제 바로 뒤에 풀이"),
            profile: str = typer.Option("personal"),
            ignore: str = typer.Option(""),
            force: bool = typer.Option(False)):
    """변형 문제 — 학생용(문제)·교사용(문제+정답·해설) PDF와 문항 JSON."""
    from .render.variants import render_set
    from .variants import build_set

    loaded = _load(data)
    ctx = _ctx(profile, None, ignore, kind="variants")
    rep = check_data(loaded, ctx)
    _echo(rep.format(f"데이터 검사 ({len(loaded)}지문)"))
    if not rep.ok and not force:
        _echo("검사를 통과하지 못해 중단합니다 (--force로 강제 진행)")
        raise typer.Exit(1)
    try:
        qset = build_set([L.passage for L in loaded], [t.strip() for t in types.split(",") if t.strip()], seed, name)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    _echo(f"문항 {len(qset.questions)}개 생성, 건너뜀 {len(qset.skipped)}개")
    for s in qset.skipped:
        _echo(f"  - {s.source} [{s.vtype}] {s.reason}" + (f"\n      → {s.hint}" if s.hint else ""))
    if not qset.questions:
        raise typer.Exit(1)
    qrep = Report()
    for q in qset.questions:
        qrep.extend(run(Scope.QUESTION, q, ctx, where=f"{q.no}번 ({q.source})"))
    qrep.extend(run(Scope.QUESTIONS, qset.questions, ctx))
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}_questions.json").write_text(
        qset.model_dump_json(by_alias=True, indent=1), encoding="utf-8")
    for ed in ("student", "teacher"):
        r = render_set(qset, teacher=(ed == "teacher"), per_page=per_page, trial=trial)
        r.pdf = r.document.write_pdf()
        vs = run(Scope.DOCUMENT, r, ctx, where=_label(ed))
        qrep.extend(vs)
        _echo(f"  {_label(ed)} {r.pages}쪽 → {_write(r, out, name, Report(vs))}")
    _echo(qrep.format("문항·레이아웃 검사"))
    rep.extend(qrep.violations)
    _save_report(rep, out, name)
    raise typer.Exit(0 if rep.ok else 1)


@app.command()
def vocab(test: Path = typer.Argument(..., help="어휘 시험지 JSON"),
          out: Path = typer.Option(..., "-o", "--out", help="출력 PDF 경로"),
          no_shuffle: bool = typer.Option(False, "--no-shuffle", help="선지 순서를 그대로")):
    """어휘 시험지 — 빈칸형·동의어형 + 교사용 정답 쪽."""
    from . import vocab as V
    from .render.vocab import render_test

    t = json.loads(test.read_text(encoding="utf-8"))
    ctx = Context(doc_kind="vocab")
    rep = Report().extend(run(Scope.VOCAB, t, ctx, where=test.name, ignore=["W606"]))
    if not rep.ok:
        _echo(rep.format("시험지 검사"))
        raise typer.Exit(1)
    t = V.prepared(t, shuffle=not no_shuffle)
    rep.extend(run(Scope.VOCAB, t, ctx, where=test.name + " (셔플 후)", ignore=[r for r in REGISTRY if r != "W606"]))
    r = render_test(t)
    r.pdf = r.document.write_pdf()
    rep.extend(run(Scope.DOCUMENT, r, ctx, where="시험지"))
    r.write(out)
    marks = V.answer_marks(t)
    _echo(rep.format("시험지 검사"))
    _echo(f"어휘 시험지 → {out}  정답 {' '.join(f'{i}{k}' for i, k in enumerate(marks, 1))}")
    raise typer.Exit(0 if rep.ok else 1)


@app.command()
def extract(mun: Path = typer.Argument(..., help="문제지 PDF (2단)"),
            hsj: Path = typer.Argument(..., help="해설지 PDF (3단)"),
            q: str = typer.Option(..., "--q", help="문항 번호, 쉼표로 (예: 21,29,32)"),
            exam: str = typer.Option(..., help='짧은 시험 이름 (예: "2022.11 고1")'),
            out: Path = typer.Option(..., "-o", "--out"),
            keyimg: Path = typer.Option(None, help="정답표 이미지 저장 경로 (정답은 이 이미지로 확정)")):
    """기출 PDF에서 문항 원문·[해석]·정답표 추출."""
    from . import extract as X

    nums = [int(x) for x in q.split(",") if x.strip()]
    result = X.extract(str(mun), str(hsj), nums)
    result["exam_short"] = exam
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    _echo(f"추출 완료 → {out}  (문항 {sorted(result['questions'])}, 해석 {sorted(result['translations'])})")
    if keyimg:
        X.answer_key_image(str(hsj), str(keyimg))
        _echo(f"정답표 이미지 → {keyimg}  ※ 정답은 이 이미지로 확정")


@app.command()
def migrate(data: list[str] = typer.Argument(...),
            write: bool = typer.Option(False, help="파일을 v2 형식으로 덮어쓰기 (없으면 미리보기만)")):
    """v1 지문 JSON → v2 형식 (HTML 표기 제거, 정돈된 저장)."""
    loaded = _load(data)
    for L in loaded:
        text = dump_passage(L.passage)
        changed = text != L.path.read_text(encoding="utf-8")
        _echo(f"  {'바꿈' if changed else '같음'}  {L.path}  (v1 HTML {L.legacy_html}개)")
        if write and changed:
            L.path.write_text(text, encoding="utf-8")
    if not write:
        _echo("미리보기입니다. --write로 저장하세요.")


@app.command()
def rules(md: bool = typer.Option(False, help="Markdown 문서로 출력")):
    """규칙 목록 — 자료 제작 원칙을 코드로 고정한 것."""
    if md:
        _echo(catalog_markdown())
        return
    for r in sorted(REGISTRY.values(), key=lambda r: r.id):
        _echo(f"{r.id}  [{r.severity.value:5}]  {r.title}")
        if r.principle:
            _echo(f"        └ {r.principle}")


@app.command()
def types():
    """변형 문제 유형과 필요한 데이터."""
    from .variants import GENERATORS

    for g in GENERATORS.values():
        _echo(f"{g.id:12} {g.label:14} 필요: {g.needs}")


@app.command()
def schema(out: Path = typer.Option(None, "-o", "--out")):
    """지문 데이터 JSON Schema (Claude가 데이터를 작성할 때 참고)."""
    from .model import json_schema

    text = json.dumps(json_schema(), ensure_ascii=False, indent=1)
    if out:
        out.write_text(text, encoding="utf-8")
        _echo(f"→ {out}")
    else:
        _echo(text)


@app.command()
def doctor():
    """환경 점검 — Python, WeasyPrint, 글꼴."""
    import shutil
    import subprocess

    ok = True
    _echo(f"tutorkit {__version__} · Python {sys.version.split()[0]}")
    try:
        import weasyprint

        _echo(f"  ✓ WeasyPrint {weasyprint.__version__}")
    except Exception as e:  # noqa: BLE001
        ok = False
        _echo(f"  ✗ WeasyPrint를 불러오지 못함: {e}")
    fonts = ""
    if shutil.which("fc-list"):
        fonts = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True).stdout
    for fam in ("Noto Sans CJK KR", "DejaVu Serif"):
        has = fam in fonts
        ok &= has
        _echo(f"  {'✓' if has else '✗'} 글꼴 {fam}" + ("" if has else " — README의 설치 안내 참고"))
    raise typer.Exit(0 if ok else 1)


@app.command()
def version():
    """버전."""
    _echo(__version__)


def main() -> None:  # pragma: no cover
    app()
