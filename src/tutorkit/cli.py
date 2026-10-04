"""명령줄 — `tutorkit --help`

    tutorkit check   examples/naesin                       # 데이터 규칙 검사
    tutorkit naesin  examples/naesin -o out --name 2학기기말  # 내신 자료 PDF (학생용·교사용)
    tutorkit variant examples/original -o out --types grammar,order,insert --seed 1
    tutorkit vocab   examples/vocab/day29-39_t1.json -o out/vocab_t1.pdf
    tutorkit extract 문제지.pdf 해설지.pdf --q 21,29 --exam "2022.11 고1" -o raw/2211.json
    tutorkit video   passage examples/original/01_forgetting.json -o out   # 설명 영상 (mp4)
    tutorkit rules   # 규칙 목록 = 디자인 원칙 문서
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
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
            force: bool = typer.Option(False),
            bank: bool = typer.Option(False, "--bank", help="수업에 쓸 세트면 문항 은행(data/sets)에 저장"),
            data_dir: Path = typer.Option(Path("data"), "--data", help="문항 은행·학생 기록 폴더"),
            date: str = typer.Option("", help="수업 날짜 YYYY-MM-DD (기본: 오늘)")):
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
    if bank and rep.ok:
        from . import bank as B

        set_id, path, created = B.save_set(qset, data_dir, date or None)
        state = "저장" if created else "이미 있음"
        _echo(f"문항 은행 {state}: {set_id}  → 기록: tutorkit record 학생 {set_id} \"응답\"")
    elif bank:
        _echo("검사 오류가 있어 문항 은행에 저장하지 않았습니다.")
    raise typer.Exit(0 if rep.ok else 1)


# ---------------------------------------------------------------------------
# 문항 은행 · 학생 기록 · 리포트
# ---------------------------------------------------------------------------
bank_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None,
                       help="문항 은행 — 수업에 쓴 세트를 data/sets에 쌓는다")
app.add_typer(bank_app, name="bank")
DATA_OPT = typer.Option(Path("data"), "--data", help="문항 은행·학생 기록 폴더")


def _bank_error(e: Exception) -> typer.Exit:
    _echo(f"✗ {e}")
    return typer.Exit(1)


@bank_app.command("add")
def bank_add(questions: Path = typer.Argument(..., help="variant가 만든 이름_questions.json"),
             data: Path = DATA_OPT,
             date: str = typer.Option("", help="수업 날짜 YYYY-MM-DD (기본: 오늘)")):
    """문항 세트를 은행에 저장 (같은 내용이면 다시 저장하지 않음)."""
    from . import bank as B
    from .variants.model import QuestionSet

    qset = QuestionSet.model_validate_json(questions.read_text(encoding="utf-8"))
    set_id, path, created = B.save_set(qset, data, date or None)
    _echo(f"{'저장' if created else '이미 있음'}: {set_id} ({len(qset.questions)}문항) → {path}")


@bank_app.command("list")
def bank_list(data: Path = DATA_OPT):
    """은행에 있는 세트."""
    from . import bank as B

    sets = B.list_sets(data)
    if not sets:
        _echo("은행이 비어 있습니다. variant --bank 또는 bank add로 저장하세요.")
    for qs in sets:
        kinds = sorted({q.type_label for q in qs.questions})
        _echo(f"{qs.set_id}  {len(qs.questions)}문항  {', '.join(kinds)}")


@bank_app.command("stats")
def bank_stats(data: Path = DATA_OPT):
    """세트·문항·학생·응시 수와 유형별 문항 수."""
    from . import bank as B

    con = B.open_index(data)
    n = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("sets", "questions", "attempts")}
    _echo(f"세트 {n['sets']} · 문항 {n['questions']} · 학생 {len(B.students(con))} · 응시 {n['attempts']}")
    for label, c in con.execute("SELECT type_label, COUNT(*) FROM questions GROUP BY type_label ORDER BY 2 DESC"):
        _echo(f"  {label:<14} {c}")


@bank_app.command("rebuild")
def bank_rebuild(data: Path = DATA_OPT):
    """색인(data/.index.sqlite)을 원본 파일에서 다시 만든다."""
    from . import bank as B

    B.rebuild(data)
    _echo(f"색인을 다시 만들었습니다 → {data / B.INDEX_NAME}")


@app.command()
def record(student: str = typer.Argument(..., help="학생 별칭 (실명 대신 별칭 권장)"),
           set_ref: str = typer.Argument(..., help="세트 ID (bank list) 또는 이름_questions.json 경로 "
                                                   "— 수업 페이지의 결과 줄을 통째로 넣어도 됨"),
           responses: str = typer.Argument("", help='학생 답: "③①④ 2/3 ⑤" (서술형은 점수/만점을 띄어서, 무응답 -)'),
           data: Path = DATA_OPT,
           date: str = typer.Option("", help="푼 날짜 YYYY-MM-DD (기본: 오늘)")):
    """학생 답을 기록하고 바로 채점한다.

    수업 페이지의 결과 줄은 그대로 붙여 넣으면 된다: tutorkit record 민지 "2026-10-06_01_forgetting_s1 ②①③①"
    """
    from . import bank as B
    from .variants.model import CIRCLED, QuestionSet

    if not responses.strip():
        set_ref, _, responses = set_ref.strip().partition(" ")
        if not responses.strip():
            raise _bank_error(B.BankError("학생 답이 없음 — 세트 ID 뒤에 답을 쓰거나, "
                                          "결과 줄을 통째로 따옴표로 감싸 주세요"))
    try:
        if set_ref.endswith(".json") and Path(set_ref).exists():
            qset = QuestionSet.model_validate_json(Path(set_ref).read_text(encoding="utf-8"))
            set_id, _, _ = B.save_set(qset, data, date or None)
            qset = B.load_set(data, set_id)
        else:
            qset = B.load_set(data, set_ref)
        resp = B.parse_responses(responses, qset)
        path = B.record(data, student, qset, resp, date or None)
    except B.BankError as e:
        raise _bank_error(e) from e
    graded = B.grade(qset, resp)
    total = sum(g.correct or 0 for g in graded)
    wrong = []
    for q, r, g in zip(qset.questions, resp, graded, strict=True):
        if g.correct is not None and g.correct < 1:
            if q.choice_style == "write":
                wrong.append(f"{q.no}번 {r[0]:g}/{r[1]:g}" if isinstance(r, list) else f"{q.no}번 무응답")
            else:
                mine = CIRCLED[r - 1] if r else "무응답"
                wrong.append(f"{q.no}번({mine}→{CIRCLED[q.answer]})")
    from .report import num

    _echo(f"{student} · {qset.set_id}: {num(total)}/{len(graded)} ({round(total / len(graded) * 100)}%)")
    if wrong:
        _echo("  틀린 문항: " + ", ".join(wrong))
    _echo(f"  기록 → {path}")


@app.command()
def report(student: str = typer.Argument(...),
           data: Path = DATA_OPT,
           since: str = typer.Option("", help="이 날짜 이후만 (YYYY-MM-DD)"),
           pdf: Path = typer.Option(None, "--pdf", help="교사용 PDF 리포트 저장 경로"),
           pool: list[str] = typer.Option(None, "--pool", help="다음 수업 제안에 쓸 지문 폴더·파일 (PDF에 포함)")):
    """학생 리포트 — 유형·어법 영역별 정답률, 놓친 포인트, 응시 기록."""
    from . import bank as B
    from . import report as R

    con = B.open_index(data)
    rep = R.build_report(con, B.safe_student(student), since or None)
    _echo(R.format_text(rep))
    if pdf:
        sug = R.recommend(con, B.safe_student(student), _load(pool), since=since or None) if pool else None
        r = R.render_pdf(rep, sug)
        r.pdf = r.document.write_pdf()
        vs = run(Scope.DOCUMENT, r, Context(doc_kind="report"), where="리포트")
        if vs:
            _echo(Report(vs).format("리포트 검사"))
        _echo(f"PDF → {r.write(pdf)}")


@app.command()
def recommend(student: str = typer.Argument(...),
              pool: list[str] = typer.Option(..., "--pool", help="후보 지문 폴더·파일"),
              data: Path = DATA_OPT,
              n: int = typer.Option(3, help="지문 수"),
              since: str = typer.Option("", help="이 날짜 이후 기록만 반영")):
    """다음 수업 제안 — 약한 유형·영역 + 아직 안 푼 지문, 실행할 명령까지 (결정은 선생님이)."""
    from . import bank as B
    from . import report as R

    con = B.open_index(data)
    sug = R.recommend(con, B.safe_student(student), _load(pool), n, since or None)
    _echo(R.format_suggestion(sug, student))


# ---------------------------------------------------------------------------
# 설명 영상 · 수업 페이지
# ---------------------------------------------------------------------------
video_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None,
                        help="설명 영상 · 수업 페이지 — 지문 해설 · 학생 보충 · 지문 내용 애니메이션 "
                             "(16:9 mp4 또는 누르는 수업 페이지)")
app.add_typer(video_app, name="video")

V_OUT = typer.Option(Path("out"), "-o", "--out", help="출력 폴더")
V_NAME = typer.Option("", "--name", help="파일 이름 (기본: 지문 파일 이름 / 별칭_보충_날짜)")
V_VOICE = typer.Option("silent", "--voice", help="silent (자막+효과음) | recorded:녹음폴더 | supertonic:M4")
V_FPS = typer.Option(30.0, "--fps", help="초당 프레임")
V_PREVIEW = typer.Option(False, "--preview", help="빠른 미리보기 영상 (960×540, 15fps)")
V_STILLS = typer.Option(False, "--stills", help="영상 대신 비트마다 정지 화면 + 미리보기 시트 (몇 초면 끝)")
V_SCRIPT = typer.Option(False, "--script-only", help="대본 JSON과 녹음 대본만 (브라우저 없이)")
V_WORKERS = typer.Option(1, "--workers", help="동시에 찍을 브라우저 탭 수 (코어가 많으면 2~4)")
V_IGNORE = typer.Option("", "--ignore", help="끌 규칙 ID, 쉼표로 (예: M702)")
V_PLAY = typer.Option(False, "--play/--video", help="누르는 수업 페이지(HTML) / mp4 영상 (기본)")
V_BANK = typer.Option(False, "--bank", help="수업 페이지의 질문을 문항 은행에 저장 (결과 줄에 세트 ID가 들어감)")
V_DATA = typer.Option(Path("data"), "--data", help="문항 은행·학생 기록 폴더")
V_DATE = typer.Option("", "--date", help="수업 날짜 YYYY-MM-DD (기본: 오늘) — 세트 ID에 들어감")


@dataclass
class VOpts:
    """영상 명령의 공통 옵션."""

    out: Path
    voice: str = "silent"
    fps: float = 30.0
    preview: bool = False
    stills: bool = False
    script_only: bool = False
    workers: int = 1
    ignore: str = ""
    play: bool = False
    bank: bool = False
    data: Path = Path("data")
    date: str = ""
    seed: int = 1


def _mmss(sec: float) -> str:
    return f"{int(sec // 60)}분 {int(round(sec % 60)):02d}초"


def _browser_problem(e: Exception) -> str | None:
    """Playwright·Chromium이 없어서 난 오류면 안내 문구, 아니면 None."""
    if isinstance(e, ImportError):
        return f"영상 부품이 없습니다 ({e}) — pip install -e \".[video]\" 후 python -m playwright install chromium"
    if "Executable doesn't exist" in str(e) or "playwright install" in str(e):
        return "Chromium이 없습니다 — python -m playwright install chromium"
    return None


def _video_out(script, name: str, o: VOpts) -> int:
    """대본 → (규칙) → 정지 화면 · mp4 + 자막 · 누르는 수업 페이지. 종료 코드를 돌려준다."""
    from .rules.video import VideoCheck
    from .video.timeline import build
    from .video.voice import make_voice, recording_guide

    out = o.out
    out.mkdir(parents=True, exist_ok=True)
    script_path = out / f"{name}_script.json"
    script_path.write_text(script.model_dump_json(by_alias=True, indent=1), encoding="utf-8")
    guide_path = out / f"{name}_녹음대본.txt"
    guide_path.write_text(recording_guide(script), encoding="utf-8")
    try:
        v = make_voice(o.voice, folder=out / f"{name}_목소리")
        tl = build(script, v)
    except (ValueError, RuntimeError, OSError) as e:
        _echo(f"✗ 목소리: {e}")
        return 2
    ctx = _ctx("personal", None, o.ignore)
    rep = Report(run(Scope.VIDEO, VideoCheck(script, tl, None, v.name), ctx, where=name))
    kind = f"목소리 {tl.voiced}비트" if tl.voiced else "자막 + 효과음"
    _echo(f"{name}: 장면 {len(script.scenes)}개 · {_mmss(tl.total)} · {kind}")
    _echo(f"  대본 → {script_path}  (★ 내레이션 확인 · 고친 뒤 `tutorkit video render`)")
    _echo(f"  녹음 대본 → {guide_path}")
    _voice_report(v)
    if rep.violations:
        _echo(rep.format("  대본 검사"))
    if not rep.ok:
        _echo("  오류가 있어 영상을 만들지 않았습니다.")
        return 1
    qset = None
    if o.play:
        from .video.lesson import script_questions

        qset = script_questions(script, name, o.seed)
        if qset.questions:
            qpath = out / f"{name}_questions.json"
            qpath.write_text(qset.model_dump_json(by_alias=True, indent=1), encoding="utf-8")
            _echo(f"  질문 {len(qset.questions)}개 → {qpath}")
    if o.script_only:
        return 0
    try:
        code = _render(script, name, o, v, ctx)
    except Exception as e:  # noqa: BLE001 — 브라우저가 없으면 안내만
        msg = _browser_problem(e)
        if msg is None:
            raise
        if not o.play or o.stills:
            _echo(f"✗ {msg}")
            return 2
        _echo(f"  (화면 넘침 검사 건너뜀: {msg})")
        code = 0
    if code or not o.play or o.stills:
        return code
    return _play_page(script, name, o, tl, qset)


def _voice_report(v) -> None:
    """합성 목소리: 새로 만든 수 · 들어 볼 비트 (너무 느리거나 빠름 · 뺀 글자)."""
    if getattr(v, "name", "") != "supertonic":
        return
    _echo(f"  목소리 {v.settings['style']}: 새로 만듦 {v.made}개 · 전체 {len(v.clips)}개 → {v.folder}")
    for stem, c in v.flagged():
        why = []
        if c.get("flag"):
            why.append(f"{c['flag']} {c['rate']}음절/초")
        if c.get("dropped"):
            why.append(f"뺀 글자 {' '.join(c['dropped'])}")
        _echo(f"    ! {stem} ({', '.join(why)}) {c['text'][:40]}")
    if v.flagged():
        _echo("    → 들어 보고 어색하면 대본 JSON의 그 비트에 \"spoken\": \"읽을 글\"을 적고 다시 만드세요")


def _render(script, name: str, o: VOpts, v, ctx) -> int:
    """브라우저로 화면 검사 → 정지 화면 또는 mp4 (수업 페이지는 검사만)."""
    from .rules.video import VideoCheck
    from .video.render import Renderer
    from .video.timeline import srt

    fps = 15 if o.preview and o.fps == 30 else o.fps
    with Renderer(script, v, fps=fps, preview=o.preview) as r:
        probe = r.probe()
        vs = run(Scope.VIDEO_RENDER, VideoCheck(script, r.timeline, probe, v.name), ctx, where=name)
        shrunk = [f"{s['scene'] + 1}({round(s['k'] * 100)}%)" for s in probe.scenes if s["k"] < 1]
        if shrunk:
            _echo(f"  자동 맞춤: 장면 {', '.join(shrunk)}")
        if vs:
            _echo(Report(vs).format("  화면 검사"))
        if any(x.severity.value == "error" for x in vs):
            _echo("  화면이 넘쳐 만들지 않았습니다 — --stills로 확인하세요.")
            return 1
        if o.stills:
            paths = r.stills(o.out / f"{name}_장면")
            _echo(f"  정지 화면 {len(paths) - 1}장 + 미리보기 시트 → {paths[-1]}")
            return 0
        if o.play:
            return 0

        def progress(done: int, total: int, captured: int) -> None:
            _echo(f"  ▸ {round(done / total * 100):3d}%  프레임 {done}/{total} (새로 찍음 {captured})")

        res = r.video(o.out / f"{name}{'_미리보기' if o.preview else ''}.mp4", workers=o.workers, progress=progress)
        srt_path = o.out / f"{name}.srt"
        srt_path.write_text(srt(r.timeline), encoding="utf-8")
    _echo(f"  영상 → {res.path} ({_mmss(res.seconds)}, {res.size[0]}×{res.size[1]})")
    _echo(f"  자막 → {srt_path}")
    return 0


def _play_page(script, name: str, o: VOpts, tl, qset) -> int:
    """누르는 수업 페이지 (HTML 한 장) — 질문에서 학생의 답을 기다리고, 끝에 결과 줄을 보여 준다."""
    from .video.render import build_html, voice_data_uri

    meta: dict = {"lesson": name}
    set_id = ""
    if o.bank and qset is not None and qset.questions:
        from . import bank as B

        set_id, path, created = B.save_set(qset, o.data, o.date or None)
        meta["set_id"] = set_id
        _echo(f"  문항 은행 {'저장' if created else '이미 있음'}: {set_id} → {path}")
    if tl.voiced:
        try:
            meta["voice"] = voice_data_uri(tl)
        except RuntimeError as e:
            _echo(f"  ! 목소리를 페이지에 넣지 못했습니다 ({e}) — 자막 + 효과음으로 만듭니다")
    page = o.out / f"{name}_수업.html"
    page.write_text(build_html(script, tl, o.fps, interactive=True, meta=meta), encoding="utf-8")
    kb = page.stat().st_size / 1024
    _echo(f"  수업 페이지 → {page} ({kb:,.0f} KB) — 학생 휴대폰·PC 브라우저에서 열기")
    if qset is not None and qset.questions:
        if set_id:
            _echo(f'  기록: 학생이 보낸 결과 줄 그대로 → tutorkit record 별칭 "{set_id} ②①…"')
        else:
            _echo(f'  기록: tutorkit record 별칭 {o.out / (name + "_questions.json")} "②①…"  '
                  "(--bank로 만들면 결과 줄에 세트 ID가 들어감)")
    return 0


def _vopts(out: Path, voice: str, fps: float, preview: bool, stills: bool, script_only: bool, workers: int,
           ignore: str, play: bool = False, bank: bool = False, data: Path = Path("data"), date: str = "",
           seed: int = 1) -> VOpts:
    if bank and not play:
        raise typer.BadParameter("--bank는 수업 페이지(--play)에서만 씁니다 — 영상의 퀴즈는 학생이 답을 보낼 수 없어요")
    return VOpts(out, voice, fps, preview, stills, script_only, workers, ignore, play, bank, data, date, seed)


def _passages_for_video(data: list[str], ignore: str) -> list[Loaded]:
    loaded = _load(data)
    rep = check_data(loaded, _ctx("personal", None, ignore))
    if not rep.ok:
        _echo(rep.format(f"데이터 검사 ({len(loaded)}지문)"))
        raise typer.Exit(1)
    return loaded


def _each_name(name: str, loaded: list[Loaded], i: int) -> str:
    return (name if len(loaded) == 1 else f"{name}_{i + 1:02d}") if name else loaded[i].path.stem


@video_app.command("passage")
def video_passage(data: list[str] = typer.Argument(..., help="지문 파일·폴더·glob (지문마다 영상 하나)"),
                  out: Path = V_OUT, name: str = V_NAME,
                  quizzes: int = typer.Option(2, help="확인 퀴즈 수"),
                  seed: int = typer.Option(1, help="퀴즈 고르기·선택지 순서"),
                  play: bool = V_PLAY, bank: bool = V_BANK, data_dir: Path = V_DATA, date: str = V_DATE,
                  voice: str = V_VOICE, fps: float = V_FPS, preview: bool = V_PREVIEW, stills: bool = V_STILLS,
                  script_only: bool = V_SCRIPT, workers: int = V_WORKERS, ignore: str = V_IGNORE):
    """지문 전체 해설 — 흐름 → 문장별 해석·형광펜·포인트 카드 → 확인 퀴즈 → 정리."""
    from .video.script import passage_script

    o = _vopts(out, voice, fps, preview, stills, script_only, workers, ignore, play, bank, data_dir, date, seed)
    loaded = _passages_for_video(data, ignore)
    codes = [_video_out(passage_script(L.passage, quizzes, seed), _each_name(name, loaded, i), o)
             for i, L in enumerate(loaded)]
    raise typer.Exit(max(codes))


@video_app.command("anim")
def video_anim(data: list[str] = typer.Argument(..., help="스토리보드(anim)가 있는 지문 파일·폴더·glob"),
               out: Path = V_OUT, name: str = V_NAME,
               play: bool = typer.Option(True, "--play/--video", help="누르는 수업 페이지(기본) / mp4 영상"),
               bank: bool = V_BANK, data_dir: Path = V_DATA, date: str = V_DATE,
               voice: str = V_VOICE, fps: float = V_FPS, preview: bool = V_PREVIEW, stills: bool = V_STILLS,
               script_only: bool = V_SCRIPT, workers: int = V_WORKERS, ignore: str = V_IGNORE):
    """지문 내용 애니메이션 — 개념 그림(설명문) · 이야기 연기(일화) + 예측·확인 질문. 기본은 누르는 수업 페이지."""
    from .video.anim import anim_script

    o = _vopts(out, voice, fps, preview, stills, script_only, workers, ignore, play, bank, data_dir, date)
    loaded = _passages_for_video(data, ignore)
    codes = []
    for i, L in enumerate(loaded):
        try:
            script = anim_script(L.passage)
        except ValueError as e:
            _echo(f"✗ {e}")
            codes.append(1)
            continue
        codes.append(_video_out(script, _each_name(name, loaded, i), o))
    raise typer.Exit(max(codes))


@video_app.command("review")
def video_review(student: str = typer.Argument(..., help="학생 별칭"),
                 pool: list[str] = typer.Option(..., "--pool", help="지문 폴더·파일 (놓친 포인트의 원래 지문)"),
                 data: Path = DATA_OPT,
                 since: str = typer.Option("", help="이 날짜 이후 기록만 (YYYY-MM-DD)"),
                 max_points: int = typer.Option(5, "--max", help="다룰 포인트 수 (최근 것부터)"),
                 seed: int = typer.Option(1, help="선택지 순서"),
                 out: Path = V_OUT, name: str = V_NAME,
                 play: bool = V_PLAY, bank: bool = V_BANK, date: str = V_DATE,
                 voice: str = V_VOICE, fps: float = V_FPS, preview: bool = V_PREVIEW, stills: bool = V_STILLS,
                 script_only: bool = V_SCRIPT, workers: int = V_WORKERS, ignore: str = V_IGNORE):
    """학생 보충 설명 — 기록에서 놓친 포인트만: 문장 → 형광펜 → 퀴즈 → 정답과 근거 → 체크리스트."""
    from . import bank as B
    from . import report as R
    from .video.script import review_script

    o = _vopts(out, voice, fps, preview, stills, script_only, workers, ignore, play, bank, data, date, seed)
    con = B.open_index(data)
    rep = R.build_report(con, B.safe_student(student), since or None)
    if not rep.misses:
        _echo(f"{student}: 놓친 포인트가 없어요 — 보충 영상이 필요 없습니다.")
        raise typer.Exit(0)
    pool_map = {L.passage.ref: L.passage for L in _load(pool)}
    missing = sorted({m.source for m in rep.misses[:max_points * 3]} - set(pool_map))
    if missing:
        _echo(f"  ! 지문 데이터가 없는 출처: {', '.join(missing)} — 그 포인트는 근거만 보여 줍니다 (--pool 확인)")
    script = review_script(student, rep.misses, pool_map, max_points, seed)
    nm = name or f"{student}_보충_{rep.misses[0].date}"
    raise typer.Exit(_video_out(script, nm, o))


@video_app.command("voice")
def video_voice(script_file: Path = typer.Argument(..., help="video passage/review/anim이 만든 이름_script.json"),
                out: Path = V_OUT, name: str = V_NAME,
                voice: str = typer.Option("supertonic:M4", "--voice", help="supertonic:목소리 (M1~M5 · F1~F5)")):
    """합성 목소리만 미리 만들기 — 비트마다 음성 파일(이름_목소리/03-02.wav)과 목록(manifest.json)."""
    from pydantic import ValidationError

    from .video.model import Script
    from .video.timeline import build
    from .video.voice import make_voice

    try:
        script = Script.model_validate_json(script_file.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as e:
        _echo(f"✗ 대본을 읽지 못했습니다: {e}")
        raise typer.Exit(2) from e
    nm = name or script_file.stem.removesuffix("_script")
    try:
        v = make_voice(voice, folder=out / f"{nm}_목소리")
        tl = build(script, v)
    except (ValueError, RuntimeError, OSError) as e:
        _echo(f"✗ 목소리: {e}")
        raise typer.Exit(2) from e
    _echo(f"{nm}: 목소리 {tl.voiced}비트 · {_mmss(tl.total)}")
    _voice_report(v)
    _echo(f"  다음: tutorkit video render {script_file} --voice {voice} [--play]")


@video_app.command("render")
def video_render(script_file: Path = typer.Argument(..., help="video passage/review/anim이 만든 이름_script.json"),
                 out: Path = V_OUT, name: str = V_NAME,
                 play: bool = V_PLAY, bank: bool = V_BANK, data_dir: Path = V_DATA, date: str = V_DATE,
                 voice: str = V_VOICE, fps: float = V_FPS, preview: bool = V_PREVIEW, stills: bool = V_STILLS,
                 workers: int = V_WORKERS, ignore: str = V_IGNORE):
    """(고친) 대본 JSON으로 영상·수업 페이지 만들기 — 내레이션을 다듬었거나 녹음을 붙일 때."""
    from pydantic import ValidationError

    from .video.model import Script

    o = _vopts(out, voice, fps, preview, stills, False, workers, ignore, play, bank, data_dir, date)
    try:
        script = Script.model_validate_json(script_file.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as e:
        _echo(f"✗ 대본을 읽지 못했습니다: {e}")
        raise typer.Exit(2) from e
    nm = name or script_file.stem.removesuffix("_script")
    raise typer.Exit(_video_out(script, nm, o))


# ---------------------------------------------------------------------------
# 웹 서비스 — 학생별 코드 · 과제 링크 · 자동 기록
# ---------------------------------------------------------------------------
web_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None,
                      help="웹 서비스 — 학생이 코드로 들어와 수업 페이지·숙제를 하고 기록이 쌓인다 (docs/WEB.md)")
app.add_typer(web_app, name="web")
W_DATA = typer.Option(None, "--data", help="서버 저장소 폴더 (기본: 환경 변수 TUTORKIT_WEB_DATA 또는 ./webdata)")
W_SERVER = typer.Option("", "--server", help="서버 주소 (기본: 환경 변수 TUTORKIT_SERVER)")


def _print_key(key: str, data) -> None:
    _echo("선생님 키 (지금 한 번만 보입니다 — 비밀번호 관리자에 적어 두세요):")
    _echo("")
    _echo(f"    {key}")
    _echo("")
    _echo("  · 대시보드(/t) 로그인과, PC의 환경 변수 TUTORKIT_TEACHER_KEY에 씁니다.")
    _echo("  · 채팅·저장소·대본에 붙이지 마세요. 잃어버리면 서버 콘솔에서 새로 만듭니다 (docs/WEB.md 4절).")


@web_app.command("init")
def web_init(data: Path = W_DATA):
    """서버 저장소 만들기 (처음 한 번) — 데이터베이스 · 비밀 · 선생님 키."""
    from .web import data_dir, init_data

    key = init_data(data)
    _echo(f"저장소: {data_dir(data)}")
    if key:
        _print_key(key, data)
    else:
        _echo(f"이미 준비돼 있습니다. 선생님 키를 바꾸려면 `tutorkit web key --data {data_dir(data)}`.")


@web_app.command("key")
def web_key(data: Path = W_DATA):
    """선생님 키 새로 만들기 (이전 키는 바로 못 쓰게 됨)."""
    from .web import data_dir, init_data, store_exists

    if not store_exists(data):
        _echo(f"✗ 서버 저장소가 없습니다: {data_dir(data)} — --data로 저장소 폴더를 지정하세요 (처음이라면 init).")
        raise typer.Exit(2)
    _print_key(init_data(data, rotate_key=True), data)


@web_app.command("serve")
def web_serve(data: Path = W_DATA,
              host: str = typer.Option("127.0.0.1", help="0.0.0.0이면 같은 와이파이의 휴대폰에서도"),
              port: int = typer.Option(8000)):
    """내 컴퓨터에서 서버 띄우기 (시험용 — 실제 학생용은 docs/WEB.md의 배포)."""
    from .web import create_app

    try:
        web = create_app(data, dev=True)
    except RuntimeError as e:
        _echo(f"✗ {e}")
        raise typer.Exit(2) from e
    _echo(f"학생: http://{host}:{port}/   선생님: http://{host}:{port}/t   (멈추려면 Ctrl+C)")
    web.run(host=host, port=port, debug=False)


def _web_call(method: str, path: str, server: str = "", body: dict | None = None) -> dict:
    """서버 API 부르기 — 주소는 TUTORKIT_SERVER, 키는 환경 변수 TUTORKIT_TEACHER_KEY에서만 읽는다."""
    import os
    import urllib.error
    import urllib.request

    base = (server or os.environ.get("TUTORKIT_SERVER", "")).rstrip("/")
    key = os.environ.get("TUTORKIT_TEACHER_KEY", "")
    if not base:
        _echo("✗ 서버 주소가 없습니다 — 환경 변수 TUTORKIT_SERVER "
              "(예: https://앱이름.fly.dev) 또는 --server")
        raise typer.Exit(2)
    if not key:
        _echo("✗ 선생님 키가 없습니다 — 환경 변수 TUTORKIT_TEACHER_KEY에 넣어 주세요 (docs/WEB.md)")
        raise typer.Exit(2)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "User-Agent": f"tutorkit/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error", "")
        except ValueError:
            msg = ""
        if e.code == 401:
            msg = "선생님 키가 맞지 않음 — 환경 변수 TUTORKIT_TEACHER_KEY 확인"
        _echo(f"✗ 서버 오류 {e.code}: {msg or e.reason}")
        raise typer.Exit(1) from e
    except (urllib.error.URLError, TimeoutError) as e:
        _echo(f"✗ 서버에 연결하지 못했습니다 ({base}): {getattr(e, 'reason', e)}")
        raise typer.Exit(1) from e


@web_app.command("add-student")
def web_add_student(aliases: list[str] = typer.Argument(..., help="별칭 (실명 대신) — 여러 명 가능"),
                    server: str = W_SERVER):
    """학생 등록 → 학생별 코드 (지금 한 번만 보임 — 학생에게 전해 주세요)."""
    for a in aliases:
        r = _web_call("POST", "/api/t/students", server, {"alias": a})
        _echo(f"{r['alias']}  코드 {r['code']}")
    _echo("코드는 다시 볼 수 없습니다. 잃어버리면 대시보드의 학생 화면에서 [코드 재발급].")


@web_app.command("assign")
def web_assign(file: Path = typer.Argument(..., help="이름_수업.html (수업 페이지) 또는 "
                                                      "이름_questions.json (변형 숙제)"),
               students: str = typer.Option("", "--students", help="받을 학생 별칭, 쉼표로 (예: 민지,현우)"),
               title: str = typer.Option("", "--title", help="과제 이름 (기본: 세트 이름)"),
               due: str = typer.Option("", "--due", help="마감 YYYY-MM-DD"),
               hide_answers: bool = typer.Option(False, "--hide-answers", help="숙제 제출 뒤에도 정답·해설을 숨김"),
               data_dir: Path = DATA_OPT,
               date: str = typer.Option("", "--date", help="수업 날짜 (세트 ID에 들어감, 기본: 오늘)"),
               no_notify: bool = typer.Option(False, "--no-notify", help="받는 학생에게 새 과제 알림을 보내지 않음"),
               server: str = W_SERVER):
    """과제 올리기 → 학생에게 보낼 링크 + 알림. 문항 세트는 내 문항 은행에도 저장한다 (sync 때 기록 파일과 맞추려고)."""
    from . import bank as B
    from .variants.model import QuestionSet
    from .web.service import objective_only

    if not file.exists():
        _echo(f"✗ 파일이 없습니다: {file}")
        raise typer.Exit(2)
    page = None
    if file.suffix == ".html":
        kind = "lesson"
        qfile = file.with_name(file.name.replace("_수업.html", "_questions.json"))
        if not qfile.exists():
            _echo(f"✗ 질문 파일이 없습니다: {qfile} — `tutorkit video anim … --play`가 함께 만든 파일")
            raise typer.Exit(2)
        page = file.read_text(encoding="utf-8")
    else:
        kind, qfile = "homework", file
    qset = QuestionSet.model_validate_json(qfile.read_text(encoding="utf-8"))
    if kind == "homework":
        qset, dropped = objective_only(qset)
        if dropped:
            _echo(f"  서술형 {dropped}문항은 온라인 숙제에서 뺐습니다 (PDF로 따로).")
        if not qset.questions:
            _echo("✗ 선택형 문항이 없습니다.")
            raise typer.Exit(1)
    if not qset.set_id:
        set_id, path, created = B.save_set(qset, data_dir, date or None)
        qset = B.load_set(data_dir, set_id)
        _echo(f"  문항 은행 {'저장' if created else '이미 있음'}: {set_id}")
    names = [x.strip() for x in students.split(",") if x.strip()]
    r = _web_call("POST", "/api/t/assignments", server,
                  {"kind": kind, "title": title or qset.name, "qset": json.loads(qset.model_dump_json(by_alias=True)),
                   "page": page, "students": names, "due": due or None, "show_answers": not hide_answers,
                   "notify": not no_notify})
    _echo(f"{'수업 페이지' if kind == 'lesson' else '숙제'} 올림: {title or qset.name} ({len(qset.questions)}문항)")
    _echo(f"  학생에게 보낼 링크 → {r['url']}")
    if names:
        _echo(f"  받는 학생: {', '.join(n for n in names if n not in r.get('missing', []))}")
    if r.get("missing"):
        _echo(f"  ! 서버에 없는 별칭: {', '.join(r['missing'])} — `tutorkit web add-student`로 먼저 등록")
    if names and not no_notify and r.get("push"):
        if r.get("notified"):
            _echo(f"  알림 보냄: {', '.join(r['notified'])} (알림을 켠 학생)")
        else:
            _echo("  알림을 켠 학생이 없어 링크만 만들었어요 — "
                  "학생이 '내 과제' 화면에서 [알림 켜기]를 누르면 다음부터 알림이 가요")


@web_app.command("status")
def web_status(all_: bool = typer.Option(False, "--all", help="닫은 과제까지"), server: str = W_SERVER):
    """과제마다 누가 했는지 · 안 했는지."""
    r = _web_call("GET", "/api/t/assignments" + ("?all=1" if all_ else ""), server)
    if not r["assignments"]:
        _echo("과제가 없습니다.")
    label = {"done": "완료", "doing": "하는 중", "todo": "안 함"}
    for a in r["assignments"]:
        s = a["summary"]
        due = f" · 마감 {a['due']}" if a["due"] else ""
        _echo(f"{a['title']} [{'수업' if a['kind'] == 'lesson' else '숙제'}{due}] 완료 {s['done']}/{s['assigned']}")
        for st in a["students"]:
            score = f" {int(st['score'])}/{st['total']}" if st["status"] == "done" and st["total"] else ""
            more = f" · 다시 봄 {st['replays']}" if st["replays"] else ""
            extra = "" if st["assigned"] else " (배정 외)"
            _echo(f"   {label[st['status']]:<4} {st['alias']}{score}{more}{extra}")


def _move_old_events(web: Path, an: Path) -> None:
    """2.0.0.dev4의 data/web/events.jsonl → data/analytics/events.jsonl (열 이름을 새 판으로)."""
    old = web / "events.jsonl"
    if not old.exists():
        return
    with (an / "events.jsonl").open("a", encoding="utf-8") as f:
        for line in old.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            e = json.loads(line)
            e = {"id": e.get("id"), "at": e.get("at"), "learner": e.get("learner", e.get("student")),
                 "content": e.get("content", e.get("assignment")), "type": e.get("type"), "q": e.get("q"),
                 "qid": e.get("qid"), "t": e.get("t"), "data": e.get("data", {})}
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    old.unlink()


@web_app.command("sync")
def web_sync(data_dir: Path = DATA_OPT, server: str = W_SERVER):
    """서버 기록 가져오기 → data/records(학생별 기록 · 리포트용) + data/analytics(학습 분석 DB 사본)."""
    from . import bank as B

    web, an = data_dir / "web", data_dir / "analytics"
    web.mkdir(parents=True, exist_ok=True)
    an.mkdir(parents=True, exist_ok=True)
    _move_old_events(web, an)
    state_path = web / "sync.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {"last": 0, "attempts": []}
    r = _web_call("GET", f"/api/t/sync?after={int(state.get('last', 0))}", server)
    synced = set(state.get("attempts", []))
    new_records, skipped = 0, []
    for rec in r["records"]:
        if rec["attempt"] in synced:
            continue
        try:
            qset = B.load_set(data_dir, rec["set"])
        except B.BankError:
            skipped.append(f"{rec['student']} · {rec['set'] or '세트 없음'}")
            continue
        if len(rec["responses"]) != len(qset.questions):
            skipped.append(f"{rec['student']} · {rec['set']} (문항 수 다름)")
            continue
        path = B.records_dir(data_dir) / f"{B.safe_student(rec['student'])}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        line = {"date": rec["date"], "set": rec["set"], "responses": rec["responses"], "via": "web",
                "attempt": rec["attempt"], "replays": rec["replays"]}
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
        synced.add(rec["attempt"])
        new_records += 1
    if r["events"]:
        with (an / "events.jsonl").open("a", encoding="utf-8") as f:
            for e in r["events"]:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
    if r.get("analytics"):
        (an / "contents.json").write_text(json.dumps(r["analytics"], ensure_ascii=False, indent=1), encoding="utf-8")
    # 학생 ID ↔ 별칭 표는 학습 분석 사본(data/analytics)과 떨어진 data/web에만
    (web / "students.json").write_text(json.dumps({s["id"]: s["alias"] for s in r["students"]}, ensure_ascii=False,
                                                  indent=1), encoding="utf-8")
    state_path.write_text(json.dumps({"last": r["last"], "attempts": sorted(synced), "at": r["server_time"]},
                                     indent=1), encoding="utf-8")
    _echo(f"기록 {new_records}줄 추가 → {B.records_dir(data_dir)}   "
          f"학습 분석 DB 행동 {len(r['events'])}개 → {an / 'events.jsonl'}")
    if skipped:
        _echo(f"  ! 내 문항 은행에 세트가 없어 건너뜀: {', '.join(skipped)} — 그 세트를 올린 PC에서 sync")
    if new_records:
        _echo("  다음: tutorkit report 별칭  ·  tutorkit recommend 별칭 --pool 지문폴더")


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
    """환경 점검 — Python, PDF 엔진(WeasyPrint)·글꼴, 영상 부품."""
    _echo(f"tutorkit {__version__} · Python {sys.version.split()[0]}")
    _echo("PDF (naesin · variant · vocab · report --pdf):")
    ok = True
    try:
        import weasyprint

        _echo(f"  ✓ WeasyPrint {weasyprint.__version__}")
    except Exception as e:  # noqa: BLE001
        ok = False
        _echo(f"  ✗ WeasyPrint를 불러오지 못함: {str(e).splitlines()[0][:160]}")
        if sys.platform == "win32":
            _echo("      → MSYS2(기본 경로 C:\\msys64) 설치 후 'MSYS2 UCRT64' 창에서 "
                  "pacman -S mingw-w64-ucrt-x86_64-pango")
            _echo("        다른 경로라면 환경 변수 WEASYPRINT_DLL_DIRECTORIES에 그 bin 폴더 (README 설치 안내)")
    for fam, where in _fonts().items():
        good = bool(where)
        ok &= good
        note = "" if good else " — README의 글꼴 설치 안내 참고"
        if where == "user":
            note = " (내 계정에만 설치됨 — PDF에서 안 보이면 '모든 사용자용으로 설치')"
        _echo(f"  {'✓' if good else '✗'} 글꼴 {fam}{note}")
    _echo("영상 (video) — PDF 엔진이 없어도 됨:")
    for label, check in (("numpy", _has_numpy), ("ffmpeg", _has_ffmpeg), ("Playwright + Chromium", _has_chromium),
                         ("목소리 Supertonic (선택: --voice supertonic:M4)", _has_supertonic),
                         ("웹 서비스 Flask (선택: tutorkit web)", _has_flask)):
        good, note = check()
        _echo(f"  {'✓' if good else '·'} {label}{' — ' + note if note else ''}")
    _echo("check · record · report(글) · recommend · bank는 위 부품 없이도 됩니다.")
    raise typer.Exit(0 if ok else 1)


FONT_FILES = {"Noto Sans CJK KR": "notosanscjk", "DejaVu Serif": "dejavuserif"}


def _fonts() -> dict[str, str]:
    """글꼴마다 설치 위치: 'system' · 'user' · '' (없음). fc-list가 있으면 그것으로, 없으면 글꼴 폴더를 본다."""
    import shutil
    import subprocess

    if shutil.which("fc-list"):
        listed = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True).stdout
        return {fam: ("system" if fam in listed else "") for fam in FONT_FILES}
    found: dict[str, str] = {fam: "" for fam in FONT_FILES}
    for scope, folder in _font_dirs():
        if not folder.is_dir():
            continue
        names = [f.name.lower() for f in folder.rglob("*") if f.suffix.lower() in (".ttf", ".otf", ".ttc")]
        for fam, key in FONT_FILES.items():
            if not found[fam] and any(key in n for n in names):
                found[fam] = scope
    return found


def _font_dirs() -> list[tuple[str, Path]]:
    import os

    if sys.platform == "win32":
        dirs = [("system", Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")]
        if os.environ.get("LOCALAPPDATA"):
            dirs.append(("user", Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts"))
        return dirs
    if sys.platform == "darwin":
        return [("system", Path("/Library/Fonts")), ("system", Path("/System/Library/Fonts")),
                ("user", Path.home() / "Library" / "Fonts")]
    return [("system", Path("/usr/share/fonts")), ("system", Path("/usr/local/share/fonts")),
            ("user", Path.home() / ".local" / "share" / "fonts")]


def _has_flask() -> tuple[bool, str]:
    import importlib.util

    if importlib.util.find_spec("flask") is None:
        return False, 'pip install -e ".[web]" (서버를 내 PC에서 시험할 때만 — PC의 assign · sync는 없어도 됨)'
    from importlib.metadata import version

    return True, version("flask")


def _has_supertonic() -> tuple[bool, str]:
    import importlib.util

    if importlib.util.find_spec("supertonic") is None:
        return False, "pip install supertonic (처음 목소리를 만들 때 모델을 내려받음)"
    from importlib.metadata import version

    note = version("supertonic")
    try:
        import brotli

        bv = getattr(brotli, "__version__", "")
        if bv:
            from .video.supertonic import _version

            if _version(bv) < (1, 2, 0):
                note += f" · brotli {bv}는 자동으로 피해 감"
    except ImportError:
        pass
    return True, note


def _has_numpy() -> tuple[bool, str]:
    try:
        import numpy

        return True, numpy.__version__
    except ImportError:
        return False, 'pip install -e ".[video]"'


def _has_ffmpeg() -> tuple[bool, str]:
    try:
        from .video.audio import ffmpeg_exe

        return True, ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return False, 'pip install -e ".[video]" (imageio-ffmpeg)'


def _has_chromium() -> tuple[bool, str]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False, 'pip install -e ".[video]"'
    try:
        with sync_playwright() as pw:
            pw.chromium.launch().close()
        return True, ""
    except Exception:  # noqa: BLE001
        return False, "python -m playwright install chromium"


@app.command()
def version():
    """버전."""
    _echo(__version__)


def main() -> None:  # pragma: no cover
    app()
