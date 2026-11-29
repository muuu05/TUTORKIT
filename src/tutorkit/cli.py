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
    try:
        typer.echo(msg)
    except UnicodeEncodeError:                   # Windows 콘솔(cp949)이 '—' · '✓' 같은 글자를 못 찍을 때 (dev48)
        import sys

        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        typer.echo(msg.encode(enc, errors="replace").decode(enc, errors="replace"))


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
V_VOICE = typer.Option("auto", "--voice",
                       help="auto (설정한 엔진 → Supertonic → 자막) | silent | recorded:녹음폴더 | "
                            "supertonic[:해설목소리] | elevenlabs — 엔진 · 인물 목소리 · 빠르기 · 발음은 "
                            "`tutorkit voice`")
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
    voice: str = "auto"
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
    s = int(round(sec))
    return f"{s // 60}분 {s % 60:02d}초"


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
    spec = o.voice
    if spec == "auto" and (o.stills or o.script_only):
        spec = "silent"                       # 정지 화면 · 대본만은 빨리 (목소리는 페이지 · 영상 만들 때)
    try:
        v = make_voice(spec, folder=out / f"{name}_목소리", voices=_voice_settings(o.data))
        tl = build(script, v)
    except Exception as e:  # noqa: BLE001 — 모델 내려받기 · 인터넷 · 크레딧 등 실패 종류가 여러 가지
        if spec != "auto" or isinstance(e, ValueError) and "설정 파일" in str(e):
            _echo(f"✗ 목소리: {e}")
            return 2
        v, tl = _voice_fallback(script, out / f"{name}_목소리", o, e)
    if getattr(v, "note", ""):
        _echo(f"  ! {v.note}")
    ctx = _ctx("personal", None, o.ignore)
    rep = Report(run(Scope.VIDEO, VideoCheck(script, tl, None, v.name), ctx, where=name))
    kind = f"목소리 {tl.voiced}비트" if tl.voiced else "자막 + 효과음"
    _echo(f"{name}: 장면 {len(script.scenes)}개 · {_mmss(tl.total)} · {kind}")
    if o.voice == "auto" and v.name == "silent" and not (o.stills or o.script_only):
        _echo("  (목소리 없음 — Supertonic을 깔면 자동으로 목소리가 들어갑니다: pip install supertonic)")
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
    return _play_page(script, name, o, tl, qset, v)


def _voice_fallback(script, folder: Path, o: VOpts, err: Exception):
    """auto에서 목소리를 못 만들었을 때: ElevenLabs가 실패했으면 Supertonic으로, 그것도 안 되면 자막 + 효과음으로."""
    from .video.supertonic import supertonic_installed
    from .video.timeline import build
    from .video.voice import make_voice

    _echo(f"  ! 목소리를 만들지 못했어요 ({str(err)[:160]})")
    if "ElevenLabs" in str(err) and supertonic_installed():
        try:
            v = make_voice("supertonic", folder=folder, voices=_voice_settings(o.data))
            tl = build(script, v)
            _echo("    → Supertonic으로 만들었어요 (ElevenLabs 문제를 고친 뒤 다시 만들면 ElevenLabs 목소리로)")
            return v, tl
        except Exception as e2:  # noqa: BLE001
            _echo(f"  ! Supertonic도 실패 ({str(e2)[:120]})")
    _echo("    → 자막 + 효과음으로 만들어요 (모델을 처음 내려받을 때는 인터넷이 필요해요 · "
          "--voice silent로 이 안내 끄기)")
    v = make_voice("silent")
    return v, build(script, v)


def _voice_settings(data_dir: Path):
    """data/voices.json (없으면 기본값). 파일이 잘못됐으면 ValueError — 호출한 쪽에서 '✗ 목소리'로 알린다."""
    from .video.voices import load_settings

    return load_settings(data_dir)


def _voice_report(v) -> None:
    """합성 목소리: 쓴 목소리 · 새로 만든 수 · 들어 볼 비트 (너무 느리거나 빠름 · 뺀 글자) · ElevenLabs 비용."""
    if getattr(v, "name", "") == "elevenlabs":
        _echo(f"  목소리 ElevenLabs {v.describe()}: 새로 만듦 {v.made}개 · 전체 {len(v.clips)}개 → {v.folder}")
        _echo(f"    {v.cost_line()}")
        if any(p.get("fallback") for p in v.plan.values()):
            _echo("    ! look 목소리를 정하지 않은 인물은 해설 목소리로 읽었어요 — tutorkit voice set girl 이름 …")
        _license_report(v)
        return
    if getattr(v, "name", "") != "supertonic":
        return
    _echo(f"  목소리 {v.describe()}: 새로 만듦 {v.made}개 · 전체 {len(v.clips)}개 → {v.folder}")
    for stem, c in v.flagged():
        why = []
        if c.get("flag"):
            why.append(f"{c['flag']} {c['rate']}음절/초")
        if c.get("dropped"):
            why.append(f"뺀 글자 {' '.join(c['dropped'])}")
        _echo(f"    ! {stem} ({', '.join(why)}) {c['text'][:40]}")
    if v.flagged():
        _echo("    → 들어 보고 어색하면: 여러 대본에 나오는 말은 `tutorkit voice fix \"말\" \"읽을 말\"`, "
              "이 비트만이면 대본 JSON의 그 비트에 \"spoken\": \"읽을 글\"")


def _license_report(v) -> None:
    """ElevenLabs 요금제: 무료 요금제 소리는 상업적 이용 불가 (나중에 유료로 바꿔도 그때 만든 소리는 그대로)."""
    if v.renewed:
        _echo(f"    무료 요금제(또는 확인 못 한 요금제) 때 받은 소리 {v.renewed}개를 지금 요금제로 다시 받았어요")
    lic = v.license()
    if lic == "free":
        _echo("    ! 무료 요금제로 만든 소리예요 — 무료 요금제 소리는 상업적 이용(과외 수업)이 안 돼요 "
              "(ElevenLabs 이용 조건).")
        _echo("      혼자 들어 보는 시험용으로만. 유료 요금제로 바꾼 뒤 같은 명령을 다시 실행하면 "
              "그 소리만 다시 받아요.")
        _echo("      (web assign은 이 수업 페이지를 올리지 않아요)")
    elif lic == "unknown":
        why = f" ({v.account_error[:90]})" if v.account_error else ""
        _echo(f"    ! 요금제를 확인하지 못했어요{why} — 무료 요금제라면 수업에 쓰면 안 돼요.")
        _echo("      키의 권한 범위에서 요금제 정보(/v1/user/subscription)를 읽을 수 있게 하면 정확히 알 수 있어요.")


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


def _play_page(script, name: str, o: VOpts, tl, qset, v=None) -> int:
    """누르는 수업 페이지 (HTML 한 장) — 질문에서 학생의 답을 기다리고, 끝에 결과 줄을 보여 준다."""
    from .video.buildinfo import build_params
    from .video.render import build_html, voice_data_uri

    meta: dict = {"lesson": name}
    try:
        vs = _voice_settings(o.data)
    except ValueError:
        vs = None
    meta["build"] = build_params(script, tl, v, vs)     # 만든 설정 (숫자와 이름뿐 — 과제로 올리면 학습 분석 DB에 기록)
    if tl.voiced and getattr(v, "name", "") == "elevenlabs" and v.license() in ("free", "unknown"):
        meta[VOICE_LICENSE] = v.license()      # web assign이 보고 막는다 (무료 요금제 소리는 상업적 이용 불가)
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


VOICE_LICENSE = "voiceLicense"


def _page_voice_license(page: str) -> str:
    """수업 페이지에 든 ElevenLabs 소리의 요금제 표시 — 'free' · 'unknown' · ''(표시 없음 = 유료 · 다른 목소리)."""
    import re

    m = re.search(r'"' + VOICE_LICENSE + r'":\s*"(free|unknown)"', page)
    return m.group(1) if m else ""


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
                voice: str = typer.Option("auto", "--voice",
                                          help="auto(설정한 엔진) · supertonic[:해설목소리] · elevenlabs"),
                data_dir: Path = V_DATA):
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
        v = make_voice(voice, folder=out / f"{nm}_목소리", voices=_voice_settings(data_dir))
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
# 목소리 설정 — 엔진 · 해설 · 인물별 목소리 · 빠르기 · 발음 사전 (data/voices.json)
# ---------------------------------------------------------------------------
voice_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None,
                        help="목소리 설정 — 엔진(Supertonic · ElevenLabs) · 해설 · 인물별 목소리, 말 빠르기, 발음 사전 "
                             "(data/voices.json · docs/VIDEO.md)")
app.add_typer(voice_app, name="voice")
VOICE_ROLES = ("narrator(해설) · boy · girl · man · woman · grandpa · grandma · en-speed(영어 부분 빠르기) · "
               "pause(문장 사이 쉬는 시간)")
V_ENGINE = typer.Option("", "--engine", help="supertonic · elevenlabs (기본: 지금 쓰는 엔진)")


def _open_file(path: Path, want: bool) -> None:
    """윈도우 PC면 기본 프로그램으로 열기 (소리 · 페이지 바로 확인)."""
    import os

    if want and hasattr(os, "startfile"):
        try:
            os.startfile(str(path))  # noqa: S606 — 선생님이 방금 만든 파일
        except OSError:
            pass


def _load_vs(data_dir: Path):
    try:
        return _voice_settings(data_dir)
    except ValueError as e:
        _echo(f"✗ {e}")
        raise typer.Exit(2) from e


def _pick_engine(vs, engine: str) -> str:
    from .video.voices import ENGINES

    engine = (engine or vs.engine).strip().lower()
    if engine not in ENGINES:
        _echo(f"✗ 모르는 엔진 '{engine}' — {' · '.join(ENGINES)}")
        raise typer.Exit(2)
    return engine


def _el_account() -> tuple[str, dict, str]:
    """ElevenLabs 요금제 (구분 free · paid · unknown, 받은 값, 못 읽은 까닭) — 크레딧이 들지 않는 조회."""
    from .video.elevenlabs import ElevenLabsClient, ElevenLabsError, plan_class

    try:
        sub = ElevenLabsClient(retries=1).subscription()
    except ElevenLabsError as e:
        return "unknown", {}, str(e)
    return plan_class(sub.get("tier")), sub, ""


def _plan_line(cls: str, sub: dict, err: str) -> str:
    """'요금제: starter — 상업적 이용 가능 · 이번 기간 1,234 / 30,000 · 10월 21일에 다시 채워짐'."""
    import datetime as dt

    if cls == "unknown":
        return f"요금제: 확인하지 못함 ({err[:100]})"
    used, limit = sub.get("character_count"), sub.get("character_limit")
    amount = f" · 이번 기간 {used:,} / {limit:,}" if isinstance(used, int) and isinstance(limit, int) else ""
    reset = sub.get("next_character_count_reset_unix")
    when = ""
    if isinstance(reset, (int, float)) and reset > 0:
        d = dt.datetime.fromtimestamp(reset)
        when = f" · {d.month}월 {d.day}일에 다시 채워짐"
    if cls == "free":
        return (f"요금제: 무료(free) — 상업적 이용 불가: 혼자 들어 보는 시험용, 수업용 소리는 유료 요금제에서"
                f"{amount}{when}")
    return f"요금제: {sub.get('tier')} — 상업적 이용 가능{amount}{when}"


def _el_rows() -> list[dict]:
    """ElevenLabs 내 목소리 목록 (키 · 인터넷 필요)."""
    from .video.elevenlabs import ElevenLabsClient, ElevenLabsError, voice_row

    try:
        return [voice_row(v) for v in ElevenLabsClient().voices()]
    except ElevenLabsError as e:
        _echo(f"✗ {e}")
        raise typer.Exit(2) from e


@voice_app.command("key")
def voice_key(remove: bool = typer.Option(False, "--remove", help="저장한 키 지우기"),
              check: bool = typer.Option(True, "--check/--no-check",
                                         help="저장 전에 ElevenLabs에 확인 (요금제 조회 — 크레딧 안 듦)")):
    """ElevenLabs API 키 넣기 — 입력 칸에 붙여 넣으면(화면엔 *) ElevenLabs에 확인한 뒤 사용자 환경 변수
    ELEVENLABS_API_KEY에 저장한다 (setx와 같은 곳). 키를 명령어 · 채팅 · 저장소에 적지 않아도 된다.
    바꿀 때도 다시 실행, 지우기는 --remove."""
    from . import userenv
    from .video.elevenlabs import KEY_ENV, ElevenLabsClient, ElevenLabsError, plan_class

    if remove:
        try:
            userenv.save(KEY_ENV, None)
        except (RuntimeError, OSError) as e:
            _echo(f"✗ {e}")
            raise typer.Exit(2) from e
        _echo(f"지웠어요 — 사용자 환경 변수 {KEY_ENV}")
        return
    _echo("ElevenLabs 사이트 → 개발자 → API 키에서 새 키를 만들고 [클립보드에 복사]를 누른 뒤 여기에 붙여 넣으세요.")
    try:
        key = userenv.read_secret("API 키 붙여 넣기 (Ctrl+V 또는 마우스 오른쪽 클릭 · 화면엔 * 로 보임) → Enter: ")
    except (KeyboardInterrupt, EOFError):
        _echo("그만뒀어요 — 저장하지 않았어요")
        raise typer.Exit(1) from None
    if not key:
        _echo("✗ 아무것도 붙여 넣지 않았어요 — 다시 실행해 주세요 (저장하지 않았어요)")
        raise typer.Exit(2)
    if any(c.isspace() for c in key) or len(key) < 10:
        _echo("✗ 키 모양이 아니에요 (복사가 덜 된 것 같아요) — 저장하지 않았어요")
        raise typer.Exit(2)
    line = ""
    if check:
        try:
            sub = ElevenLabsClient(key=key, retries=1).subscription()
            line = _plan_line(plan_class(sub.get("tier")), sub, "")
        except ElevenLabsError as e:
            if e.code == 401 and "권한" not in str(e):
                _echo(f"✗ {e}")
                _echo("  저장하지 않았어요 — 키를 다시 복사해서 tutorkit voice key")
                raise typer.Exit(2) from e
            line = f"요금제는 확인하지 못했어요 ({str(e)[:100]}) — 키는 저장해요"
    try:
        userenv.save(KEY_ENV, key)
    except (RuntimeError, OSError) as e:
        _echo(f"✗ 저장하지 못했어요: {e}")
        raise typer.Exit(2) from e
    _echo(f"저장했어요 → 사용자 환경 변수 {KEY_ENV} (값은 화면에 보이지 않아요)")
    if line:
        _echo(f"  {line}")
    _echo("  이 창에서도 바로 쓰여요. 다음: tutorkit voice popular --apply → tutorkit voice audition")


@voice_app.command("show")
def voice_show(data_dir: Path = V_DATA):
    """지금 목소리 설정 — 엔진 · 해설 · 인물(look)별 목소리와 빠르기 · 영어 빠르기 · 발음 사전."""
    from .video.elevenlabs import KEY_ENV, api_key
    from .video.supertonic import supertonic_installed
    from .video.voices import describe, settings_path

    vs = _load_vs(data_dir)
    path = settings_path(data_dir)
    _echo(f"목소리 설정 ({path if path.exists() else '기본값 — 아직 파일 없음'})")
    for line in describe(vs):
        _echo(f"  {line}")
    if vs.engine == "elevenlabs":
        _echo(f"  API 키({KEY_ENV}): {'있음 ✓' if api_key() else '없음 — tutorkit voice key 로 넣기'}")
        if api_key():
            _echo(f"  {_plan_line(*_el_account())}")
    elif supertonic_installed():
        _echo("  Supertonic ✓ — 수업 페이지 · 영상에 자동으로 목소리가 들어갑니다")
    else:
        _echo("  Supertonic 없음 — pip install supertonic 하면 목소리가 들어갑니다 (지금은 자막 + 효과음)")
    _echo("  견본 듣기: tutorkit voice audition · 바꾸기: tutorkit voice set girl 이름 · 엔진: tutorkit voice engine")


@voice_app.command("engine")
def voice_engine(name: str = typer.Argument("", help="supertonic(무료 · PC 안) · elevenlabs(유료 · 인터넷)"),
                 model: str = typer.Option("", "--model",
                                           help="ElevenLabs 모델: eleven_v4(기본, 가장 좋음) · eleven_v4_turbo(반값)"),
                 data_dir: Path = V_DATA):
    """쓰는 목소리 엔진 — 인자 없이 실행하면 지금 엔진. 예: voice engine elevenlabs · voice engine supertonic"""
    from .video.elevenlabs import KEY_ENV, api_key
    from .video.voices import ELEVENLABS_MODELS, ENGINE_KO, save_settings

    vs = _load_vs(data_dir)
    if not name and not model:
        _echo(f"지금 엔진: {ENGINE_KO[vs.engine]}" + (f" · 모델 {vs.elevenlabs.model}" if vs.engine == "elevenlabs"
                                                   else ""))
        return
    engine = _pick_engine(vs, name)
    vs = vs.model_copy(update={"engine": engine})
    if model:
        if model not in ELEVENLABS_MODELS:
            _echo(f"✗ 모르는 모델 '{model}' — {' · '.join(ELEVENLABS_MODELS)}")
            raise typer.Exit(2)
        vs = vs.with_engine("elevenlabs", vs.elevenlabs.model_copy(update={"model": model}))
    _echo(f"저장 → {save_settings(data_dir, vs)}")
    _echo(f"  엔진: {ENGINE_KO[engine]}" + (f" · 모델 {vs.elevenlabs.model}" if engine == "elevenlabs" else ""))
    if engine == "elevenlabs":
        if not api_key():
            _echo(f"  다음: tutorkit voice key (입력 칸에 {KEY_ENV} 붙여 넣기 — 채팅 · 저장소 · 명령어에 적지 않기)")
        if not vs.elevenlabs.narrator:
            _echo("  다음: tutorkit voice list → tutorkit voice set narrator 이름 → tutorkit voice set girl 이름 …")
        _echo("  (이미 만든 수업 페이지는 그대로 — 다시 만들면 새 엔진의 목소리로)")


@voice_app.command("list")
def voice_list(lang: str = typer.Option("", "--lang", help="ElevenLabs: 확인된 언어로 거르기 (예: ko)"),
               engine: str = V_ENGINE, data_dir: Path = V_DATA):
    """쓸 수 있는 목소리 — Supertonic은 M1~M5 · F1~F5, ElevenLabs는 내 계정의 목소리 (이름 · ID · 성별 · 언어)."""
    from .video.voices import LOOK_KO, LOOKS, SUPERTONIC_VOICES

    vs = _load_vs(data_dir)
    engine = _pick_engine(vs, engine)
    ev = vs.of(engine)
    uses: dict[str, list[str]] = {}
    if ev.narrator:
        uses.setdefault(ev.narrator.voice, []).append("해설")
    for look in LOOKS:
        lv = vs.look(look, engine)
        for v in (lv.voices if lv else []):
            uses.setdefault(v, []).append(LOOK_KO[look])
    if engine == "supertonic":
        _echo("Supertonic 목소리 (M = 남성 · F = 여성으로 보임, 문서에 목소리 설명은 없음):")
        for v in SUPERTONIC_VOICES:
            _echo(f"  {v}  {' · '.join(uses.get(v, []))}")
        return
    rows = _el_rows()
    if _el_account()[0] == "free":
        _echo("(무료 요금제: Voice Library에서 추가한 목소리는 API로 쓸 수 없어요 — ElevenLabs 문서. 유료 요금제부터)")
    if lang:
        rows = [r for r in rows if lang.lower() in r["languages"]]
    _echo(f"ElevenLabs 내 목소리 {len(rows)}개" + (f" (확인된 언어: {lang})" if lang else "") + ":")
    for r in rows:
        tags = " · ".join(x for x in (r["gender"], r["age"], r["accent"]) if x)
        langs = ",".join(r["languages"][:6])
        use = f"  ← {' · '.join(uses[r['id']])}" if r["id"] in uses else ""
        _echo(f"  {r['name']}  [{r['id']}]  {tags}{'  언어 ' + langs if langs else ''}{use}")
    if not rows:
        _echo("  (없음) — ElevenLabs 사이트의 Voice Library에서 한국어 목소리를 찾아 [Add to my voices]")
    _echo("  고르기: tutorkit voice set narrator \"이름\" · tutorkit voice set girl \"이름1,이름2\"")


LIB_SORTS = {"users": "cloned_by_count", "chars": "usage_character_count_1y", "trending": "trending",
             "new": "created_date"}


def _lib_line(r: dict) -> str:
    """'Jiyoung · 여성 · 중년 · ko,en · 추가 12,345명 · 1년 3.2M자  [id]'."""
    from .video.elevenlabs import shared_tags

    tags = shared_tags(r)
    langs = ",".join(r["languages"][:5])
    used = f" · 1년 {r['chars_1y'] / 1e6:.1f}M자" if r["chars_1y"] >= 100_000 else ""
    head = f"{r['name']} · {' · '.join(tags)}{' · ' + langs if langs else ''}"
    return f"{head} · 추가 {r['users']:,}명{used}  [{r['id']}]"


def _el_client():
    from .video.elevenlabs import ElevenLabsClient, ElevenLabsError

    try:
        return ElevenLabsClient()
    except ElevenLabsError as e:
        _echo(f"✗ {e}")
        raise typer.Exit(2) from e


@voice_app.command("library")
def voice_library(lang: str = typer.Option("ko", "--lang", help="언어 (ko · en …, 비우면 전부)"),
                  gender: str = typer.Option("", "--gender", help="male · female"),
                  age: str = typer.Option("", "--age", help="young · middle_aged · old"),
                  sort: str = typer.Option("users", "--sort", help="users(많이 추가한 순) · chars(1년 사용량) · "
                                                                   "trending · new"),
                  limit: int = typer.Option(15, "--limit", min=1, max=100)):
    """ElevenLabs Voice Library 둘러보기 — 많이 추가한 순 (크레딧 할증 목소리 제외).
    추가는 voice popular --apply나 사이트의 [Add to my voices]로."""
    from .video.elevenlabs import ElevenLabsError, shared_row

    if sort not in LIB_SORTS:
        _echo(f"✗ --sort는 {' · '.join(LIB_SORTS)}")
        raise typer.Exit(2)
    try:
        rows = [shared_row(v) for v in _el_client().shared_voices(language=lang, gender=gender, age=age,
                                                                  sort=LIB_SORTS[sort], size=limit)]
    except ElevenLabsError as e:
        _echo(f"✗ {e}")
        raise typer.Exit(2) from e
    _echo(f"ElevenLabs Voice Library — {sort} 순" + (f" · 언어 {lang}" if lang else "") +
          (f" · {gender}" if gender else "") + (f" · {age}" if age else "") + f" ({len(rows)}개)")
    for i, r in enumerate(rows[:limit], 1):
        _echo(f"  {i:2d}. {_lib_line(r)}")
    if not rows:
        _echo("  (없음) — 거르기를 줄여 보세요 (예: --lang 없이)")


@voice_app.command("popular")
def voice_popular(apply: bool = typer.Option(False, "--apply", help="내 목소리에 추가하고 data/voices.json에 저장"),
                  narrator_lang: str = typer.Option("ko", "--narrator-lang", help="해설 목소리 언어 (기본 ko)"),
                  cast_lang: str = typer.Option("en", "--cast-lang",
                                                help="인물 목소리 언어 (기본 en — 대사는 지문 속 영어 그대로)"),
                  data_dir: Path = V_DATA):
    """역할마다 Voice Library에서 가장 많은 사람이 추가한 목소리로 정하기 — 해설(한국어) + 인물 look 6가지(영어).
    --apply 없이 실행하면 고른 목록만 보여 준다. 고른 뒤 voice audition으로 들어 보고 바꿀 것은 voice set으로."""
    from .video.elevenlabs import ElevenLabsError, popular_plan, voice_row
    from .video.voices import LOOK_KO, LookVoices, Role, describe, save_settings

    vs = _load_vs(data_dir)
    client = _el_client()
    try:
        plan = popular_plan(client, narrator_lang, cast_lang)
    except ElevenLabsError as e:
        _echo(f"✗ {e}")
        raise typer.Exit(2) from e
    _echo("ElevenLabs Voice Library — 역할마다 가장 많은 사람이 추가한 목소리 "
          "(cloned_by_count, 크레딧 할증 목소리 제외)")
    for row in plan:
        label = "해설" if row["role"] == "narrator" else LOOK_KO[row["role"]]
        cond = " · ".join(x for x in (row["language"], row["gender"], row["age"]) if x)
        pick = row["pick"]
        _echo(f"  {label} ({cond}): {_lib_line(pick) if pick else '맞는 목소리가 없어요 — 지금 설정 그대로'}")
        if row["others"]:
            _echo("      다음 후보: " + " · ".join(f"{o['name']} {o['users']:,}명" for o in row["others"]))
    picks = [r for r in plan if r["pick"]]
    if not apply:
        _echo("  → 적용: tutorkit voice popular --apply  (내 목소리에 추가 + data/voices.json 저장 · "
              "Voice Library 목소리는 목소리 칸을 쓰지 않음)")
        return
    try:
        mine = [voice_row(v) for v in client.voices()]
        by_id = {r["id"] for r in mine}
        by_name = {r["name"]: r["id"] for r in mine}
        ids: dict[str, str] = {}
        added, had, direct = [], [], []
        can_add = True
        for row in picks:
            pk = row["pick"]
            if pk["id"] in by_id or pk["name"] in by_name:               # 이미 추가한 목소리는 다시 추가하지 않음
                ids[row["role"]] = pk["id"] if pk["id"] in by_id else by_name[pk["name"]]
                had.append(pk["name"])
                continue
            if can_add:
                try:
                    ids[row["role"]] = client.add_shared(pk["owner"], pk["id"], pk["name"])
                    added.append(pk["name"])
                    continue
                except ElevenLabsError as e:
                    if not (e.code in (401, 403) and "권한" in str(e)):
                        raise
                    can_add = False                                          # 보이스 쓰기 권한이 없는 키
            ids[row["role"]] = pk["id"]          # Voice Library 목소리는 내 목소리에 저장 안 해도 씀 (도움말)
            direct.append(pk["name"])
    except ElevenLabsError as e:
        _echo(f"✗ {e}")
        raise typer.Exit(2) from e
    if added:
        _echo(f"  내 목소리에 추가: {', '.join(added)}")
    if had:
        _echo(f"  이미 내 목소리에 있음: {', '.join(had)}")
    if direct:
        _echo(f"  Voice Library ID 그대로 저장: {', '.join(direct)}")
        _echo("    (키에 '보이스(Voices) 쓰기' 권한이 없어 내 목소리에 추가하지 않았어요 — 추가는 선택 사항이에요.")
        _echo("     소리를 만들 때 '목소리를 찾지 못했어요'가 나오면 그 권한을 켜고 다시 --apply)")
    ev = vs.elevenlabs
    names = dict(ev.names)
    looks = dict(ev.looks)
    narrator = ev.narrator
    for row in picks:
        vid, pk = ids[row["role"]], row["pick"]
        names[vid] = pk["name"]
        if row["role"] == "narrator":
            narrator = Role(voice=vid, speed=ev.narrator.speed if ev.narrator else 1.0)
        else:
            old = ev.looks.get(row["role"])
            looks[row["role"]] = LookVoices(voices=[vid], speed=old.speed if old else 1.0)
    vs = vs.with_engine("elevenlabs", ev.model_copy(update={"narrator": narrator, "looks": looks, "names": names}))
    _echo(f"저장 → {save_settings(data_dir, vs)}")
    for line in describe(vs.model_copy(update={"engine": "elevenlabs"})):
        _echo(f"  {line}")
    if vs.engine != "elevenlabs":
        _echo("  엔진은 그대로예요 — ElevenLabs로: tutorkit voice engine elevenlabs")
    _echo("  다음: tutorkit voice audition (견본 듣기) → 바꿀 역할은 tutorkit voice set girl \"이름\"")


@voice_app.command("set")
def voice_set(role: str = typer.Argument(..., help=VOICE_ROLES),
              value: str = typer.Argument("", help="목소리 이름 (look은 여럿이면 쉼표: F2,F3) · en-speed는 숫자 · "
                                                   "pause는 짧게 · 보통 · 길게 (또는 0~1.5초)"),
              speed: float | None = typer.Option(None, "--speed", min=0.7, max=1.5,
                                                 help="말 빠르기 (1.0 보통 · 0.9 = 10% 느리게 · 1.1 = 10% 빠르게)"),
              engine: str = V_ENGINE, data_dir: Path = V_DATA):
    """목소리 바꾸기 — 예: voice set narrator M3 · voice set girl "Jiyoung,Seoyeon" · voice set en-speed 0.9
    · voice set pause 짧게 (문장 사이 쉬는 시간)"""
    from .video.voices import LOOKS, SUPERTONIC_VOICES, LookVoices, Role, describe, save_settings

    vs = _load_vs(data_dir)
    engine = _pick_engine(vs, engine)
    role = {"해설": "narrator", "en_speed": "en-speed", "영어": "en-speed",
            "쉬기": "pause", "쉬는시간": "pause"}.get(role, role)
    if role == "pause":
        from .video.voices import parse_pause

        try:
            vs = vs.model_copy(update={"pause": parse_pause(value)})
        except ValueError as e:
            _echo(f"✗ {e} (짧게 0.10 · 보통 0.25 · 길게 0.55 — 또는 0~1.5 사이 숫자)")
            raise typer.Exit(2) from e
    elif role == "en-speed":
        try:
            x = float(value)
        except ValueError:
            x = -1.0
        if not 0.7 <= x <= 1.3:
            _echo("✗ en-speed는 0.7~1.3 (예: 0.9 = 영어 부분을 10% 느리게)")
            raise typer.Exit(2)
        vs = vs.model_copy(update={"en_speed": x})
    elif role == "narrator" or role in LOOKS:
        ev = vs.of(engine)
        names = [x.strip() for x in value.split(",") if x.strip()]
        found: dict[str, str] = {}
        if engine == "supertonic":
            names = [n.upper() for n in names]
            bad = [n for n in names if n not in SUPERTONIC_VOICES]
            if bad:
                _echo(f"✗ 모르는 목소리: {', '.join(bad)} — {' · '.join(SUPERTONIC_VOICES)}")
                raise typer.Exit(2)
            ids = names
        else:
            ids = []
            if names:
                from .video.elevenlabs import resolve

                rows = _el_rows()
                for n in names:
                    try:
                        r = resolve(n, rows)
                    except ValueError as e:
                        _echo(f"✗ {e}")
                        raise typer.Exit(2) from e
                    ids.append(r["id"])
                    found[r["id"]] = r["name"]
        if not ids and speed is None:
            _echo("✗ 바꿀 목소리나 --speed를 적어 주세요")
            raise typer.Exit(2)
        if role == "narrator":
            if len(ids) > 1:
                _echo("✗ 해설 목소리는 하나만")
                raise typer.Exit(2)
            old = ev.narrator
            if not ids and old is None:
                _echo("✗ 해설 목소리를 먼저 정해 주세요 — tutorkit voice set narrator 이름")
                raise typer.Exit(2)
            ev = ev.model_copy(update={"narrator": Role(voice=ids[0] if ids else old.voice,
                                                        speed=(old.speed if old else 1.0) if speed is None else speed)})
        else:
            old = vs.look(role, engine)
            if not ids and old is None:
                _echo(f"✗ {role} 목소리를 먼저 정해 주세요 — tutorkit voice set {role} 이름")
                raise typer.Exit(2)
            ev = ev.model_copy(update={"looks": {**ev.looks, role: LookVoices(
                voices=ids or old.voices, speed=(old.speed if old else 1.0) if speed is None else speed)}})
        if found:
            ev = ev.model_copy(update={"names": {**ev.names, **found}})
        vs = vs.with_engine(engine, ev)
    else:
        _echo(f"✗ 모르는 대상 '{role}' — {VOICE_ROLES}")
        raise typer.Exit(2)
    path = save_settings(data_dir, vs)
    _echo(f"저장 → {path}")
    for line in describe(vs.model_copy(update={"engine": engine})):
        _echo(f"  {line}")
    _echo("  (이미 만든 수업 페이지는 그대로 — 다시 만들면 바뀐 목소리로, 바뀐 비트만 새로 합성)")


@voice_app.command("fix")
def voice_fix(word: str = typer.Argument("", help="어색하게 읽는 말 (예: Mr. Kim · 2nd)"),
              reading: str = typer.Argument("", help="이렇게 읽기 (예: Mister Kim · second)"),
              remove: bool = typer.Option(False, "--remove", help="이 말을 사전에서 빼기"),
              data_dir: Path = V_DATA):
    """발음 사전 — 한 번 고치면 모든 대본 · 모든 엔진에 적용. 인자 없이 실행하면 목록."""
    from .video.voices import LexEntry, save_settings

    vs = _load_vs(data_dir)
    if not word:
        if not vs.lexicon:
            _echo('발음 사전이 비어 있습니다 — 예: tutorkit voice fix "Mr. Kim" "Mister Kim"')
        for e in vs.lexicon:
            _echo(f"  {e.from_} → {e.to}")
        return
    rest = [e for e in vs.lexicon if e.from_ != word]
    if remove:
        if len(rest) == len(vs.lexicon):
            _echo(f"✗ 사전에 없는 말: {word}")
            raise typer.Exit(1)
        vs = vs.model_copy(update={"lexicon": rest})
        _echo(f"뺌: {word}")
    else:
        if not reading:
            _echo("✗ 읽을 말을 함께 적어 주세요 — 예: tutorkit voice fix \"Mr. Kim\" \"Mister Kim\"")
            raise typer.Exit(2)
        vs = vs.model_copy(update={"lexicon": [*rest, LexEntry(**{"from": word, "to": reading})]})
        _echo(f"추가: {word} → {reading}")
    _echo(f"저장 → {save_settings(data_dir, vs)}")
    _echo(f'  들어 보기: tutorkit voice say "{reading or word}"')


class _Sampler:
    """voice say · audition의 엔진 차이를 감싼다 — sample(글, 목소리, 빠르기, 말투) → (소리, SR, 읽은 글)."""

    def __init__(self, engine: str, vs, folder: Path):
        self.engine, self.vs = engine, vs
        if engine == "supertonic":
            from .video.supertonic import SupertonicVoice, supertonic_installed

            if not supertonic_installed():
                _echo("✗ Supertonic이 없습니다 — pip install supertonic (처음 실행 때 모델을 내려받습니다)")
                raise typer.Exit(2)
            self.v = SupertonicVoice(folder, voices=vs)
        else:
            from .video.elevenlabs import ElevenLabsVoice

            el = vs.elevenlabs
            self.v = ElevenLabsVoice(folder, voice=el.narrator.voice if el.narrator else "-", voices=vs)
        self.rows: list[dict] | None = None

    def voice_of(self, who: str) -> tuple[str, float, str]:
        """'narrator' · look 이름 · 목소리 이름 → (목소리, 빠르기, 설명)."""
        from .video.voices import LOOK_KO, LOOKS

        ev = self.vs.of(self.engine)
        if who in ("narrator", "해설", ""):
            if not ev.narrator:
                _echo("✗ 해설 목소리를 아직 정하지 않았어요 — tutorkit voice list → tutorkit voice set narrator 이름")
                raise typer.Exit(2)
            return ev.narrator.voice, ev.narrator.speed, "해설"
        if who in LOOKS:
            lv = self.vs.look(who, self.engine)
            if not lv:
                _echo(f"✗ {LOOK_KO[who]} 목소리를 아직 정하지 않았어요 — tutorkit voice set {who} 이름")
                raise typer.Exit(2)
            return lv.voices[0], lv.speed, LOOK_KO[who]
        if self.engine == "supertonic":
            return who.upper(), 1.0, who.upper()
        return self.resolve(who), 1.0, who

    def resolve(self, name: str) -> str:
        from .video.elevenlabs import resolve

        if self.rows is None:
            self.rows = _el_rows()
        try:
            r = resolve(name, self.rows)
        except ValueError as e:
            _echo(f"✗ {e}")
            raise typer.Exit(2) from e
        self.v.names[r["id"]] = r["name"]
        return r["id"]

    def label(self, voice: str) -> str:
        return getattr(self.v, "names", {}).get(voice) or self.vs.of(self.engine).label(voice)

    def sample(self, text: str, voice: str, speed: float, tone: str = ""):
        from .video.elevenlabs import ElevenLabsError
        from .video.speech import segments

        try:
            if self.engine == "supertonic":
                segs = segments(text, self.vs.lex())
                if not segs:
                    raise ValueError("읽을 글이 없어요")
                clip, sr, dropped = self.v.render(segs, int(self.v.settings["seed0"]), voice, speed)
                said = " · ".join(f"[{lang}] {t}" for lang, t in segs)
                if dropped:
                    said += f"  (뺀 글자 {' '.join(dropped)})"
                return clip, sr, said
            return self.v.render(text, voice, speed, tone)
        except (ValueError, ElevenLabsError, RuntimeError) as e:
            _echo(f"✗ {e}")
            raise typer.Exit(2) from e


@voice_app.command("say")
def voice_say(text: str = typer.Argument(..., help="읽을 글 (영어는 `백틱`으로 감싸도 되고, 그냥 써도 됨)"),
              who: str = typer.Option("narrator", "--as",
                                      help="narrator(해설) · boy · girl · … · 목소리 이름(M3 · 이름)"),
              speed: float | None = typer.Option(None, "--speed", min=0.7, max=1.5, help="말 빠르기 (기본: 설정대로)"),
              tone: str = typer.Option("", "--tone", help="ElevenLabs v3·v4 말투 태그 (예: whispers)"),
              out: Path = typer.Option(Path("out/목소리_시험.wav"), "-o", "--out", help="소리 파일"),
              open_: bool = typer.Option(True, "--open/--no-open", help="만든 뒤 바로 재생 (윈도우)"),
              engine: str = V_ENGINE, data_dir: Path = V_DATA):
    """한 줄만 바로 들어 보기 — 발음 · 빠르기 확인용 (어떻게 읽는지도 보여 줌)."""
    from .video.audio import write_wav

    vs = _load_vs(data_dir)
    engine = _pick_engine(vs, engine)
    s = _Sampler(engine, vs, out.parent / "_목소리_시험")
    voice, sp, label = s.voice_of(who)
    clip, sr, said = s.sample(text, voice, sp if speed is None else speed, tone)
    _echo(f"읽는 글: {said}")
    out.parent.mkdir(parents=True, exist_ok=True)
    write_wav(out, clip, sr)
    _echo(f"{label} {s.label(voice)} · 빠르기 {sp if speed is None else speed:g} → {out} ({len(clip) / sr:.1f}초)")
    if engine == "elevenlabs":
        _echo(f"  ElevenLabs: {s.v.cost_line()}")
    _open_file(out, open_)


AUDITION_LINES = ("미나는 떨리는 손으로 발표 카드를 쥔 채 무대 뒤에 서 있었다.",
                  "`What if I forget everything?`",
                  "정답은 ① `less`! 5번 문장에서 나와요.")


@voice_app.command("audition")
def voice_audition(out: Path = typer.Option(Path("out/목소리_듣기.html"), "-o", "--out",
                                            help="견본 페이지 (HTML 한 장)"),
                   voices: str = typer.Option("", "--voices",
                                              help="들어 볼 목소리, 쉼표로 "
                                                   "(기본: Supertonic 전부 · ElevenLabs는 설정한 목소리)"),
                   speeds: str = typer.Option("1.0", "--speeds", help="빠르기 여러 개, 쉼표로 (예: 0.9,1.0,1.1)"),
                   line: list[str] = typer.Option([], "--line", help="견본 문장 (여러 번 쓰면 여러 줄)"),
                   open_: bool = typer.Option(True, "--open/--no-open", help="만든 뒤 바로 열기 (윈도우)"),
                   engine: str = V_ENGINE, data_dir: Path = V_DATA):
    """목소리 견본 듣기 페이지 — 목소리마다 해설 문장 · 영어 대사 · 섞인 문장. 듣고 `voice set`으로 고른다."""
    from .render import env
    from .video.audio import data_uri
    from .video.voices import LOOK_KO, LOOKS, SUPERTONIC_VOICES

    vs = _load_vs(data_dir)
    engine = _pick_engine(vs, engine)
    ev = vs.of(engine)
    s = _Sampler(engine, vs, out.parent / "_목소리_듣기")
    try:
        sps = [float(x) for x in speeds.split(",") if x.strip()] or [1.0]
    except ValueError as e:
        _echo("✗ --speeds는 숫자, 쉼표로 (예: 0.9,1.0)")
        raise typer.Exit(2) from e
    asked = [x.strip() for x in voices.split(",") if x.strip()]
    if engine == "supertonic":
        names = [x.upper() for x in asked] or list(SUPERTONIC_VOICES)
    else:
        names = [s.resolve(x) for x in asked]
        if not names:                                   # 설정한 해설 · 인물 목소리
            pool = [ev.narrator.voice] if ev.narrator else []
            for look in LOOKS:
                lv = vs.look(look, engine)
                pool += lv.voices if lv else []
            names = list(dict.fromkeys(pool))
        if not names:
            _echo("✗ 들어 볼 목소리가 없어요 — tutorkit voice list로 이름을 보고 --voices \"이름1,이름2\"")
            raise typer.Exit(2)
    lines = list(line) or list(AUDITION_LINES)
    if engine == "elevenlabs":
        from .video.elevenlabs import price

        est = sum(len(t) + 8 for t in lines) * len(names) * len(sps)
        _echo(f"ElevenLabs 견본: 목소리 {len(names)}개 × 문장 {len(lines)}개 × 빠르기 {len(sps)}개 — "
              f"약 {est:,}자 (정가 약 ${price(ev.model, est):.2f}), 이미 받은 소리는 다시 사지 않음")
    uses: dict[str, list[str]] = {}
    if ev.narrator:
        uses.setdefault(ev.narrator.voice, []).append("해설")
    for look in LOOKS:
        lv = vs.look(look, engine)
        for n in (lv.voices[:1] if lv else []):
            uses.setdefault(n, []).append(LOOK_KO[look])
    cards = []
    for i, name in enumerate(names):
        rows = []
        for text in lines:
            clips = []
            for sp in sps:
                clip, sr, _ = s.sample(text, name, sp)
                clips.append({"speed": sp, "src": data_uri(clip, sr)})
            rows.append({"text": text.replace("`", ""), "clips": clips})
        cards.append({"name": s.label(name), "uses": uses.get(name, []), "rows": rows})
        _echo(f"  ▸ {i + 1}/{len(names)} {s.label(name)}")
    looks = []
    for k in LOOKS:
        lv = vs.look(k, engine)
        looks.append({"ko": LOOK_KO[k], "voices": ", ".join(s.label(v) for v in lv.voices) if lv else "",
                      "speed": lv.speed if lv else 1.0})
    narrator = {"voice": s.label(ev.narrator.voice) if ev.narrator else "",
                "speed": ev.narrator.speed if ev.narrator else 1.0}
    html = env().get_template("voice_audition.html.j2").render(
        cards=cards, speeds=sps, narrator=narrator, looks=looks, en_speed=vs.en_speed, engine=engine,
        model=ev.model)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    _echo(f"견본 페이지 → {out} ({out.stat().st_size / 1024:,.0f} KB) — 듣고 고르기: tutorkit voice set girl 이름")
    if engine == "elevenlabs":
        _echo(f"  ElevenLabs: {s.v.cost_line()}")
    _open_file(out, open_)


# ---------------------------------------------------------------------------
# 웹 서비스 — 학생별 코드 · 과제 링크 · 자동 기록
# ---------------------------------------------------------------------------
ai_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None,
                     help="Claude API — 서버가 모의고사 PDF로 지문 데이터를 쓸 때 쓰는 키 (docs/WEB.md 2-3)")
app.add_typer(ai_app, name="ai")


@ai_app.command("key")
def ai_key(remove: bool = typer.Option(False, "--remove", help="저장한 키 지우기"),
           check: bool = typer.Option(True, "--check/--no-check",
                                      help="저장 전에 API에 확인 (토큰이 들지 않음)"),
           openai: bool = typer.Option(False, "--openai", help="OpenAI(GPT) API 키 (기본은 Claude)")):
    """AI API 키 넣기 — 입력 칸에 붙여 넣으면(화면엔 *) API에 확인한 뒤 사용자 환경 변수(Claude: ANTHROPIC_API_KEY,
    --openai: OPENAI_API_KEY)에 저장한다. 키를 명령어 · 채팅 · 저장소에 적지 않아도 된다.
    서버로는 다음에 tutorkit web secret."""
    from . import userenv
    from .ai.claude import KEY_ENV, ClaudeError
    from .ai.claude import ClaudeClient as Client

    if openai:
        from .ai.openai_api import KEY_ENV
        from .ai.openai_api import OpenAIClient as Client

    if remove:
        try:
            userenv.save(KEY_ENV, None)
        except (RuntimeError, OSError) as e:
            _echo(f"✗ {e}")
            raise typer.Exit(2) from e
        _echo(f"지웠어요 — 사용자 환경 변수 {KEY_ENV}")
        return
    _echo("OpenAI(platform.openai.com) → API keys에서 키를 만들고 복사한 뒤 여기에 붙여 넣으세요." if openai else
          "Claude Console(platform.claude.com) → API Keys에서 키를 만들고 복사한 뒤 여기에 붙여 넣으세요.")
    try:
        key = userenv.read_secret("API 키 붙여 넣기 (Ctrl+V 또는 마우스 오른쪽 클릭 · 화면엔 * 로 보임) → Enter: ")
    except (KeyboardInterrupt, EOFError):
        _echo("그만뒀어요 — 저장하지 않았어요")
        raise typer.Exit(1) from None
    if not key:
        _echo("✗ 아무것도 붙여 넣지 않았어요 — 다시 실행해 주세요 (저장하지 않았어요)")
        raise typer.Exit(2)
    if any(c.isspace() for c in key) or len(key) < 20:
        _echo("✗ 키 모양이 아니에요 (복사가 덜 된 것 같아요) — 저장하지 않았어요")
        raise typer.Exit(2)
    line = ""
    if check:
        try:
            models = Client(key=key, retries=1).models()
        except ClaudeError as e:
            if e.code in (401, 403):
                _echo(f"✗ {e}")
                _echo("  저장하지 않았어요 — 키를 다시 복사해서 tutorkit ai key" + (" --openai" if openai else ""))
                raise typer.Exit(2) from e
            line = f"확인하지 못했어요 ({str(e)[:100]}) — 키는 저장해요"
        else:
            line = f"키 확인 ✓ — 쓸 수 있는 모델 {len(models)}개"
    try:
        userenv.save(KEY_ENV, key)
    except (RuntimeError, OSError) as e:
        _echo(f"✗ 저장하지 못했어요: {e}")
        raise typer.Exit(2) from e
    _echo(f"저장했어요 → 사용자 환경 변수 {KEY_ENV} (값은 화면에 보이지 않아요)")
    if line:
        _echo(f"  {line}")
    _echo("  다음: tutorkit web secret → fly deploy --ha=false (서버로 옮기기)")


web_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None,
                      help="웹 서비스 — 학생이 코드로 들어와 수업 페이지·숙제를 하고 기록이 쌓인다 (docs/WEB.md)")
app.add_typer(web_app, name="web")
W_DATA = typer.Option(None, "--data", help="서버 저장소 폴더 (기본: 환경 변수 TUTORKIT_WEB_DATA 또는 ./webdata)")
W_SERVER = typer.Option("", "--server", help="서버 주소 (기본: 환경 변수 TUTORKIT_SERVER)")
TEACHER_KEY_ENV, SERVER_ENV = "TUTORKIT_TEACHER_KEY", "TUTORKIT_SERVER"


def _web_target(server: str = "") -> tuple[str, str]:
    """(서버 주소, 선생님 키) — --server > 저장한 사용자 환경 변수(Windows) > 이 창의 환경 변수."""
    from . import userenv

    return (server or userenv.get(SERVER_ENV)).strip().rstrip("/"), userenv.get(TEACHER_KEY_ENV)


def _fly_app_url() -> str:
    """저장소 폴더의 fly.toml에서 앱 이름 → https://앱이름.fly.dev (없으면 '')."""
    import re

    toml = Path("fly.toml")
    m = re.search(r'(?m)^app\s*=\s*"([^"]+)"', toml.read_text(encoding="utf-8")) if toml.exists() else None
    return f"https://{m.group(1)}.fly.dev" if m else ""


def _teacher_key_works(base: str, key: str) -> tuple[bool, str]:
    """서버에 이 선생님 키로 학생 목록을 물어 확인 — (맞음?, 안내 한 줄). 키는 머리말로만 보낸다."""
    import urllib.error
    import urllib.request

    req = urllib.request.Request(base + "/api/t/students", method="GET",
                                 headers={"Authorization": f"Bearer {key}", "User-Agent": f"tutorkit/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            n = len(json.loads(r.read().decode("utf-8")).get("students", []))
        return True, f"서버가 이 키를 받았어요 (학생 {n}명)"
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return False, "서버가 이 키를 받지 않아요 — 틀렸거나 예전 키 (새로 만들었다면 그 새 키를)"
        if e.code == 429:
            return False, "여러 번 틀려서 잠시 막혔어요 — 10분 뒤에 다시"
        return False, f"서버 오류 {e.code}"
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        return False, f"서버에 닿지 않아요 ({base}): {getattr(e, 'reason', e)}"


def _print_key(key: str, data) -> None:
    _echo("선생님 키 (지금 한 번만 보입니다 — 비밀번호 관리자에 적어 두세요):")
    _echo("")
    _echo(f"    {key}")
    _echo("")
    _echo("  · 대시보드(/t) 로그인과 PC에 씁니다 — PC에는 tutorkit web connect(입력 칸에 붙여 넣기).")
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


@web_app.command("connect")
def web_connect(server: str = typer.Option("", "--server",
                                           help="서버 주소 (기본: 저장한 주소 → fly.toml의 앱 https://앱이름.fly.dev)"),
                remove: bool = typer.Option(False, "--remove", help="이 PC에 저장한 선생님 키 지우기"),
                check: bool = typer.Option(True, "--check/--no-check", help="저장 전에 서버에 키가 맞는지 확인")):
    """이 PC를 서버에 연결 — 선생님 키를 입력 칸으로 받아(화면엔 *) 서버에 맞는지 확인한 뒤 사용자 환경 변수
    TUTORKIT_TEACHER_KEY(+ 주소 TUTORKIT_SERVER)에 저장한다. 키를 명령어 · 채팅 · 저장소에 적지 않아도 된다.
    키를 새로 만든 뒤(fly ssh console -C "python -m tutorkit.web key --data /data")에도 다시 실행."""
    from . import userenv

    if remove:
        try:
            userenv.save(TEACHER_KEY_ENV, None)
        except (RuntimeError, OSError) as e:
            _echo(f"✗ {e}")
            raise typer.Exit(2) from e
        _echo(f"지웠어요 — 사용자 환경 변수 {TEACHER_KEY_ENV}")
        return
    base = (server or userenv.get(SERVER_ENV) or _fly_app_url()).strip().rstrip("/")
    if not base:
        _echo("✗ 서버 주소를 모르겠어요 — tutorkit 폴더에서 실행하거나 --server https://앱이름.fly.dev")
        raise typer.Exit(2)
    if not base.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        _echo(f"✗ 서버 주소는 https://로 시작해야 해요: {base}")
        raise typer.Exit(2)
    _echo(f"서버: {base}")
    _echo("선생님 키를 붙여 넣으세요. 잊었다면 먼저 새로 만들기: "
          'fly ssh console -C "python -m tutorkit.web key --data /data"')
    try:
        key = userenv.read_secret("선생님 키 붙여 넣기 (Ctrl+V 또는 마우스 오른쪽 클릭 · 화면엔 * 로 보임) → Enter: ")
    except (KeyboardInterrupt, EOFError):
        _echo("그만뒀어요 — 저장하지 않았어요")
        raise typer.Exit(1) from None
    if not key:
        _echo("✗ 아무것도 붙여 넣지 않았어요 — 저장하지 않았어요")
        raise typer.Exit(2)
    if any(c.isspace() for c in key) or len(key) < 16:
        _echo("✗ 선생님 키 모양이 아니에요 (복사가 덜 된 것 같아요) — 저장하지 않았어요")
        raise typer.Exit(2)
    if check:
        ok, line = _teacher_key_works(base, key)
        if not ok:
            _echo(f"✗ {line} — 저장하지 않았어요")
            fly_url = _fly_app_url()
            if fly_url and fly_url != base:
                _echo(f"  fly.toml의 앱 주소로 하려면: tutorkit web connect --server {fly_url}")
            raise typer.Exit(2)
        _echo(f"  {line}")
    try:
        if userenv.get(SERVER_ENV).rstrip("/") != base:
            userenv.save(SERVER_ENV, base)
        userenv.save(TEACHER_KEY_ENV, key)
    except (RuntimeError, OSError) as e:
        _echo(f"✗ 저장하지 못했어요: {e}")
        raise typer.Exit(2) from e
    _echo(f"저장했어요 → 사용자 환경 변수 {TEACHER_KEY_ENV} · {SERVER_ENV} (키는 화면에 보이지 않아요)")
    _echo("  이 창에서도 바로 쓰여요: tutorkit web push --voices · web status · web sync")
    _echo("  휴대폰 대시보드(/t) 로그인도 같은 키 — 비밀번호 관리자에 저장해 두세요")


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
    """서버 API 부르기 — 주소는 TUTORKIT_SERVER, 키는 환경 변수 TUTORKIT_TEACHER_KEY에서만 읽는다
    (Windows는 `tutorkit web connect`로 저장한 값을 먼저 — 이미 열린 창에서도 바로)."""
    import urllib.error
    import urllib.request

    base, key = _web_target(server)
    if not base:
        _echo("✗ 서버 주소가 없습니다 — tutorkit web connect (또는 --server https://앱이름.fly.dev)")
        raise typer.Exit(2)
    if not key:
        _echo("✗ 선생님 키가 없습니다 — tutorkit web connect (입력 칸에 붙여 넣기)")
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
            msg = "선생님 키가 맞지 않음 — 키를 새로 만들었다면 tutorkit web connect로 새 키를 넣어 주세요"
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


def _is_passage_file(path: Path) -> bool:
    """지문 JSON인지 (문항 세트 JSON과 구별) — 지문은 sents가 있다."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and "sents" in data and "questions" not in data


def _lesson_from_passage(file: Path, out: Path, voice: str, data_dir: Path, date: str) -> Path:
    """지문 JSON → 수업 페이지 (스토리보드가 있으면 내용 애니메이션, 없으면 지문 해설) + 목소리 + 문항 은행."""
    from .video.anim import anim_script
    from .video.script import passage_script

    L = _passages_for_video([str(file)], "")[0]
    p = L.passage
    script = anim_script(p) if p.anim and (p.anim.panels or p.anim.shots) else passage_script(p)
    o = _vopts(out, voice, 30.0, False, False, False, 1, "", play=True, bank=True, data=data_dir, date=date)
    code = _video_out(script, file.stem, o)
    if code:
        raise typer.Exit(code)
    return out / f"{file.stem}_수업.html"


@web_app.command("assign")
def web_assign(file: Path = typer.Argument(..., help="지문.json (수업 페이지를 만들어서) · 이름_수업.html (만든 수업 "
                                                      "페이지) · 이름_questions.json (변형 숙제)"),
               students: str = typer.Option("", "--students", help="받을 학생 별칭, 쉼표로 (예: 민지,현우)"),
               title: str = typer.Option("", "--title", help="과제 이름 (기본: 세트 이름)"),
               due: str = typer.Option("", "--due", help="마감 YYYY-MM-DD"),
               hide_answers: bool = typer.Option(False, "--hide-answers", help="숙제 제출 뒤에도 정답·해설을 숨김"),
               data_dir: Path = DATA_OPT,
               date: str = typer.Option("", "--date", help="수업 날짜 (세트 ID에 들어감, 기본: 오늘)"),
               no_notify: bool = typer.Option(False, "--no-notify", help="받는 학생에게 새 과제 알림을 보내지 않음"),
               voice: str = typer.Option("auto", "--voice", help="지문.json으로 만들 때 목소리 (auto · silent · …)"),
               out: Path = typer.Option(Path("out"), "-o", "--out", help="지문.json으로 만들 때 수업 페이지를 둘 폴더"),
               free_voice_ok: bool = typer.Option(False, "--free-voice-ok",
                                                  help="ElevenLabs 무료 요금제 소리가 든 페이지도 올림 "
                                                       "(내 기기에서 시험할 때만)"),
               server: str = W_SERVER):
    """과제 올리기 → 학생에게 보낼 링크 + 알림. 문항 세트는 내 문항 은행에도 저장한다 (sync 때 기록 파일과 맞추려고).

    지문.json을 주면 수업 페이지(목소리 포함)를 만들어서 바로 올린다 — 스토리보드 확인(--stills)을 마친 지문에.
    """
    from . import bank as B
    from .variants.model import QuestionSet
    from .web.service import objective_only

    if not file.exists():
        _echo(f"✗ 파일이 없습니다: {file}")
        raise typer.Exit(2)
    if file.suffix == ".json" and _is_passage_file(file):
        file = _lesson_from_passage(file, out, voice, data_dir, date)
    page = None
    if file.suffix == ".html":
        kind = "lesson"
        qfile = file.with_name(file.name.replace("_수업.html", "_questions.json"))
        if not qfile.exists():
            _echo(f"✗ 질문 파일이 없습니다: {qfile} — `tutorkit video anim … --play`가 함께 만든 파일")
            raise typer.Exit(2)
        page = file.read_text(encoding="utf-8")
        lic = _page_voice_license(page)
        if lic == "free" and not free_voice_ok:
            _echo("✗ 이 수업 페이지의 목소리는 ElevenLabs 무료 요금제로 만들었어요 — "
                  "무료 요금제 소리는 상업적 이용(과외 수업)이 안 됩니다.")
            _echo("  유료 요금제로 바꾼 뒤 페이지를 다시 만들면 무료 때 받은 소리만 다시 받아요 "
                  "(또는 --voice supertonic으로 만들기).")
            _echo("  내 기기에서 시험으로만 보려면 --free-voice-ok")
            raise typer.Exit(1)
        if lic == "free":
            _echo("  ! ElevenLabs 무료 요금제 소리가 든 페이지 — 시험용으로만 "
                  "(학생 수업에는 유료 요금제로 다시 만들어 주세요)")
        elif lic == "unknown":
            _echo("  ! 요금제를 확인하지 못한 ElevenLabs 소리가 들어 있어요 — "
                  "무료 요금제로 만들었다면 수업에 쓰면 안 돼요")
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


@web_app.command("push")
def web_push(data: list[str] = typer.Argument(None, help="서버에 올릴 지문 파일 · 폴더 · glob (폰 [만들기]에 나타남)"),
             voices: bool = typer.Option(False, "--voices", help="data/voices.json(목소리 설정)도 서버로"),
             data_dir: Path = DATA_OPT, server: str = W_SERVER):
    """PC의 지문 · 목소리 설정을 서버로 — 그다음부터 폰에서 수업 페이지 · 변형 숙제를 만든다."""
    from .io import expand

    if not data and not voices:
        _echo("✗ 올릴 지문(파일 · 폴더)이나 --voices를 주세요")
        raise typer.Exit(2)
    paths = expand(list(data or []))
    if data and not paths:
        _echo("✗ 지문 파일을 찾지 못했습니다")
        raise typer.Exit(2)
    bad = 0
    for i in range(0, len(paths), 20):                       # 20개씩 (요청 하나가 너무 커지지 않게)
        items = [{"name": f.stem, "text": f.read_text(encoding="utf-8")} for f in paths[i:i + 20]]
        r = _web_call_soft("POST", "/api/t/passages", server, {"items": items})
        for x in r.get("results", []):
            if x["ok"]:
                note = " · ".join(t for t in (f"오류 {x['errors']}" if x["errors"] else "",
                                              f"경고 {x['warnings']}" if x["warnings"] else "") if t) or "검사 통과"
                _echo(f"  {'새로' if x['created'] else '바꿈'} {x['title']}  ({note})")
            else:
                bad += 1
                _echo(f"  ✗ {x['name']}: {x['error'].splitlines()[0][:160]}")
    if paths:
        _echo(f"지문 {len(paths) - bad}개 올림" + (f" · 실패 {bad}개" if bad else "") + " — 폰의 [만들기]에서 보여요")
    if voices:
        from .video.voices import settings_path

        vs = _voice_settings(data_dir)
        if not settings_path(data_dir).exists():
            _echo(f"  (목소리 설정 파일이 없어 기본값을 올려요: {settings_path(data_dir)})")
        r = _web_call("PUT", "/api/t/voices", server, {"settings": vs.model_dump(mode="json", by_alias=True,
                                                                                  exclude_none=True)})
        _echo(f"목소리 설정 올림 — 엔진 {r['engine']}" + (f" · {', '.join(r['roles'])}" if r.get("roles") else ""))
    raise typer.Exit(1 if bad else 0)


MODEL_ALIAS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5",
               "luna": "gpt-6-luna", "sol": "gpt-6.2-sol", "astra": "gpt-6.2-astra"}
# exam4you에서 받은 교과서 본문 파일 이름: (2022개정)2025년_공통영어2_YBM(박준언)_3과_본문.pdf
E4Y_TEXTBOOK = r"^\((\d{4})개정\)(\d{4})년_(.+?)_(.+?)_(.+?)_본문\.pdf$"


def textbook_meta(filename: str) -> tuple[str, str] | None:
    """exam4you 교과서 본문 파일 이름 → (단원 이름, 교재). 규칙에 안 맞으면 None."""
    import re
    import unicodedata

    m = re.match(E4Y_TEXTBOOK, unicodedata.normalize("NFC", Path(filename).name))   # 한글이 풀어쓴(NFD) 이름도
    if not m:
        return None
    _, _, subject, publisher, lesson = m.groups()
    short = re.sub(r"\s*\((.+?)\)", r" \1", publisher)      # 단원 이름에는 괄호를 안 씀 (파일 이름용 정리)
    return f"{subject} {short} {lesson}"[:60], f"{publisher} {subject}"[:60]


def _upload_textbook(files: list[Path], name: str, book: str, model: str, write: bool, server: str) -> str:
    import base64

    total = sum(f.stat().st_size for f in files)
    if total > 20 * 1024 * 1024:
        _echo(f"✗ 파일이 너무 커요 ({total / 1048576:.1f}MB, 합쳐 20MB까지) — 필요한 쪽만 잘라서")
        raise typer.Exit(2)
    body = {"name": name, "book": book, "model": MODEL_ALIAS.get(model, model), "write": write,
            "files": [{"name": f.name, "b64": base64.b64encode(f.read_bytes()).decode("ascii")} for f in files]}
    r = _web_call("POST", "/api/t/textbook", server, body)
    _echo(f"  올림 — {name} · 작업 {r['job']}")
    return r["job"]


def _wait_job(jid: str, server: str, limit: float = 900) -> dict:
    import time

    start, last = time.monotonic(), ""
    while True:
        r = _web_call("GET", f"/api/t/jobs/{jid}", server)
        if r.get("progress") and r["progress"] != last:
            last = r["progress"]
            _echo(f"    … {last}")
        if r["status"] in ("done", "error"):
            return r
        if time.monotonic() - start > limit:
            _echo("    (아직 만드는 중 — 선생님 화면의 단원 워크북에서 이어서 볼 수 있어요)")
            return r
        time.sleep(8)


def _report_job(r: dict) -> bool:
    if r["status"] == "done":
        _echo(f"  ✓ 단원이 만들어졌어요 — 읽고 [확인했어요](★): {r.get('unit_url', '')}")
        return True
    if r["status"] == "error":
        _echo(f"  ✗ 실패: {r.get('error', '')[:300]}")
    return False


@web_app.command("textbook")
def web_textbook(files: list[Path] = typer.Argument(..., help="교과서 본문 PDF · 사진 (exam4you에서 받은 파일 등)"),
                 name: str = typer.Option("", "--name", help="단원 이름 (기본: exam4you 파일 이름에서)"),
                 book: str = typer.Option("", "--book", help="교재 (기본: exam4you 파일 이름에서)"),
                 model: str = typer.Option("haiku", "--model", help="haiku(가장 쌈) · sonnet · opus(가장 좋음)"),
                 no_write: bool = typer.Option(False, "--no-write", help="본문만 (풀이는 나중에)"),
                 wait: bool = typer.Option(True, "--wait/--no-wait", help="다 만들어질 때까지 기다리기"),
                 server: str = W_SERVER):
    """교과서 PDF를 서버로 올려 단원을 만든다 — 웹 화면의 [올리고 만들기]와 같다. 끝나면 확인(★)은 선생님이."""
    missing = [f for f in files if not f.is_file()]
    if missing:
        _echo(f"✗ 파일이 없어요: {missing[0]}")
        raise typer.Exit(2)
    meta = textbook_meta(files[0].name)
    name = name or (meta[0] if meta else "")
    book = book or (meta[1] if meta else "")
    if not name:
        _echo("✗ 단원 이름을 --name으로 적어 주세요 (exam4you 파일 이름이 아니라서 자동으로 못 정해요)")
        raise typer.Exit(2)
    jid = _upload_textbook(list(files), name, book, model, not no_write, server)
    if wait:
        raise typer.Exit(0 if _report_job(_wait_job(jid, server)) else 1)


def _tk_home() -> Path:
    return Path.home() / ".tutorkit"


def _wlog(msg: str) -> None:
    """화면 + 기록 파일(홈/.tutorkit/watch.log) — 창을 닫아도 무엇이 됐는지 볼 수 있게 (dev42)."""
    import datetime as dt

    _echo(msg)
    try:
        _tk_home().mkdir(parents=True, exist_ok=True)
        with (_tk_home() / "watch.log").open("a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except OSError:
        pass


def mock_role(first_page: str) -> tuple[str, str] | None:
    """모의고사 PDF 첫 쪽 글 → (역할 'mun'|'hsj', 시험 짧은 이름). 영어 시험지 · 해설지가 아니면 None."""
    import re

    from .ai.author import detect_exam

    t = " ".join((first_page or "").split())
    if "영어" not in t:
        return None
    _, short = detect_exam(t)
    if not short:
        return None
    if re.search(r"정답\s*(?:및|과)\s*해설|해\s*설\s*지", t):
        return "hsj", short
    if "문제지" in t or "영역" in t:
        return "mun", short
    return None


def _first_page(path: Path) -> str:
    try:
        from .ai.author import first_page_text

        return first_page_text(path)
    except Exception:  # noqa: BLE001 — 읽히지 않는 PDF는 모의고사가 아닌 것으로
        return ""


def _upload_mock(mun: Path, hsj: Path, numbers: str, model: str, server: str) -> str:
    import base64

    for f in (mun, hsj):
        if f.stat().st_size > 20 * 1024 * 1024:
            _echo(f"✗ PDF가 너무 커요 (20MB까지): {f.name}")
            raise typer.Exit(2)
    body = {"mun": base64.b64encode(mun.read_bytes()).decode("ascii"),
            "hsj": base64.b64encode(hsj.read_bytes()).decode("ascii"),
            "numbers": numbers, "model": MODEL_ALIAS.get(model, model), "variants": True, "anim": True}
    r = _web_call("POST", "/api/t/import", server, body)
    _wlog(f"  올림 — 모의고사 {numbers}번 · 작업 {r['job']}")
    return r["job"]


@web_app.command("mock")
def web_mock(mun: Path = typer.Argument(..., help="문제지 PDF"),
             hsj: Path = typer.Argument(..., help="해설지 PDF"),
             numbers: str = typer.Option(..., "--numbers", "-n", help="가져올 번호 (예: 21,29,31-34 · 41-45)"),
             model: str = typer.Option("haiku", "--model", help="haiku(가장 쌈) · sonnet · opus(가장 좋음)"),
             wait: bool = typer.Option(True, "--wait/--no-wait", help="다 될 때까지 기다리기"),
             server: str = W_SERVER):
    """모의고사 문제지 · 해설지 PDF를 서버로 보내 지문을 가져온다 — 웹 [모의고사 PDF에서 가져오기]와 같다."""
    for f in (mun, hsj):
        if not f.is_file():
            _echo(f"✗ 파일이 없어요: {f}")
            raise typer.Exit(2)
    jid = _upload_mock(mun, hsj, numbers, model, server)
    if wait:
        r = _wait_job(jid, server, limit=3600)
        _echo("  ✓ 가져오기가 끝났어요 — 결과 화면에서 번호마다 확인해 주세요" if r["status"] == "done"
              else f"  ✗ {r.get('error', '아직 끝나지 않았어요')[:300]}")


@web_app.command("units")
def web_units(server: str = W_SERVER):
    """서버의 단원 목록 (확인(★) 여부) — `tutorkit web make`에 이름을 그대로 쓴다."""
    r = _web_call("GET", "/api/t/units", server)
    for u in r["units"]:
        _echo(f"  {'✓' if u['confirmed'] else '★'} {u['name']} — {u['title']}")
    _echo("✓ 확인함 · ★ 확인 전 (확인 전 단원은 만들지 않아요)")


BATCH_ALIAS = {"워크북": "workbook", "분석지": "analysis", "숙제": "homework", "수업": "lesson", "영상": "lesson"}


@web_app.command("make")
def web_make(units: list[str] = typer.Argument(..., help="단원 이름 (tutorkit web units로 보기) · 여러 개"),
             kinds: str = typer.Option("workbook,analysis,homework,lesson", "--kinds",
                                       help="workbook · analysis · homework · lesson (워크북·분석지·숙제·수업)"),
             model: str = typer.Option("", "--model", help="수업 페이지용 지문 데이터를 쓸 모델 (기본: 서버 설정)"),
             wait: bool = typer.Option(True, "--wait/--no-wait", help="다 될 때까지 기다리기"),
             server: str = W_SERVER):
    """확인(★)한 단원으로 자료를 한꺼번에 — 서버가 차례로 만들고, 숙제 · 수업 페이지는 초안(미리보기 ★ 뒤 배정)."""
    import time

    ks = [BATCH_ALIAS.get(k.strip(), k.strip()) for k in kinds.split(",") if k.strip()]
    r = _web_call("POST", "/api/t/units/batch", server, {"units": units, "kinds": ks,
                                                        "model": MODEL_ALIAS.get(model, model)})
    _echo(f"시작 — 진행 화면: {r['url']}")
    if not wait:
        return
    seen: dict[str, str] = {}
    while True:
        st = _web_call("GET", f"/api/t/batch/{r['batch']}", server)
        for row in st["rows"]:
            key = f"{row['unit']}|{row['kind']}"
            state = row.get("status", "")
            if seen.get(key) != state:
                seen[key] = state
                mark = {"done": "✓", "error": "✗", "skip": "–", "running": "…"}.get(state, " ")
                note = f" — {row['note'][:160]}" if row.get("note") else ""
                _echo(f"  {mark} {row['unit']} · {row['label']}{note}")
        if not st["left"]:
            _echo(f"끝 — 끝남 {st['done']} · 실패 {st['failed']}  ({r['url']})")
            raise typer.Exit(1 if st["failed"] else 0)
        time.sleep(8)


def _startup_cmd() -> Path:
    import os

    base = Path(os.environ.get("APPDATA", str(Path.home())))
    return base / "Microsoft/Windows/Start Menu/Programs/Startup/tutorkit-watch.cmd"


@web_app.command("watch")
def web_watch(folder: Path = typer.Argument(None, help="지켜볼 폴더 (기본: 내 다운로드 폴더)"),
              model: str = typer.Option("haiku", "--model", help="haiku(가장 쌈) · sonnet · opus(가장 좋음)"),
              existing: bool = typer.Option(False, "--existing", help="지금 이미 있는 exam4you 본문 파일도 올리기"),
              once: bool = typer.Option(False, "--once", help="한 번만 보고 끝내기 (계속 지켜보지 않음)"),
              match: str = typer.Option("", "--match", help="이 글자가 이름에 든 파일만 (예: YBM · 3과)"),
              yes: bool = typer.Option(False, "--yes", "-y", help="--existing 목록을 묻지 않고 올리기"),
              verbose: bool = typer.Option(False, "--verbose", "-v", help="건너뛴 파일과 까닭도 보여 주기"),
              mock: bool = typer.Option(True, "--mock/--no-mock", help="모의고사 문제지 · 해설지 짝도 알아보기"),
              numbers: str = typer.Option("", "--numbers", help="모의고사 짝을 찾으면 가져올 번호 (비우면 물어봄)"),
              install: bool = typer.Option(False, "--install", help="Windows 로그인 때 저절로 켜지게"),
              uninstall: bool = typer.Option(False, "--uninstall", help="저절로 켜지기 끄기"),
              server: str = W_SERVER):
    """다운로드 폴더를 지켜보다가 자료 PDF가 생기면 서버로 올린다.

    교과서: 이름이 '(2022개정)2025년_과목_출판사_N과_본문.pdf' 모양인 PDF → 단원.
    모의고사: 첫 쪽이 영어 문제지 · 해설지인 PDF 두 개(같은 시험)가 모이면 → 번호를 물어 가져오기.
    같은 파일은 한 번만 (기록: 홈/.tutorkit/watch.json · 로그: watch.log). 멈추기: Ctrl+C."""
    import sys
    import time
    import unicodedata

    if install or uninstall:
        target = _startup_cmd()
        if uninstall:
            if target.exists():
                target.unlink()
            _echo("저절로 켜지기를 껐어요" + (f" ({target})" if target else ""))
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        args = f'web watch --model {model}' + (f' "{folder}"' if folder else "")
        target.write_text(f'@echo off\r\ntitle tutorkit 감시\r\n"{sys.executable}" -m tutorkit {args}\r\npause\r\n',
                          encoding="utf-8")
        _echo(f"다음 로그인부터 저절로 켜져요: {target}\n  지금 바로 켜려면: tutorkit web watch --model {model}"
              "\n  끄려면: tutorkit web watch --uninstall")
        return
    folder = folder or Path.home() / "Downloads"
    if not folder.is_dir():
        _echo(f"✗ 폴더가 없어요: {folder}")
        raise typer.Exit(2)
    state_path = _tk_home() / "watch.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    seen = set(state.get("done", []))
    roles: dict[str, tuple[str, str] | None] = {}               # 파일 키 → 모의고사 역할 (첫 쪽은 한 번만 읽음)
    started = time.time()

    def save():
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps({"done": sorted(seen)}, ensure_ascii=False, indent=1), encoding="utf-8")

    def keyof(f: Path) -> str:
        return f"{f.name}|{f.stat().st_size}"

    def why_skip(f: Path, meta) -> str:
        if not meta:
            return "exam4you 교과서 본문 파일 이름이 아님"
        if match and unicodedata.normalize("NFC", match) not in unicodedata.normalize("NFC", f.name):
            return f"이름에 '{match}'가 없음"
        if keyof(f) in seen:
            return "이미 올림"
        if not existing and f.stat().st_mtime < started:
            return "켜기 전부터 있던 파일 (--existing이면 올림)"
        if time.time() - f.stat().st_mtime < 3:
            return "아직 내려받는 중일 수 있음"
        return ""

    if existing:                     # 이미 있는 파일은 목록을 보여 주고 묻는다
        todo = [f for f in sorted(folder.glob("*.pdf")) if not why_skip(f, textbook_meta(f.name))]
        if not todo:
            _echo(f"올릴 교과서 파일이 없어요 ({folder}{' · ' + match if match else ''}) — -v로 까닭을 볼 수 있어요")
        else:
            _echo(f"이미 있는 파일 중 올릴 것 {len(todo)}개 (모델 {model}):")
            for f in todo:
                _echo(f"  · {f.name}")
            if not yes and not typer.confirm("이 파일들을 올려 단원을 만들까요?", default=False):
                _echo("올리지 않았어요 — --match로 좁혀 보세요 (예: --match YBM)")
                raise typer.Exit(0)
    _wlog(f"지켜보는 중: {folder} — 교과서 본문{' · 모의고사' if mock else ''} PDF가 생기면 올려요 "
          f"(모델 {model}, 멈추기 Ctrl+C)")

    def mock_pairs():
        """새로 생긴(또는 --existing) 영어 문제지 · 해설지를 시험별로 짝짓는다."""
        found: dict[str, dict[str, Path]] = {}
        for f in sorted(folder.glob("*.pdf"), key=lambda x: x.stat().st_mtime):
            if textbook_meta(f.name) or keyof(f) in seen:
                continue
            if not existing and f.stat().st_mtime < started:
                continue
            if time.time() - f.stat().st_mtime < 3:
                continue
            k = keyof(f)
            if k not in roles:
                roles[k] = mock_role(_first_page(f))
            if roles[k]:
                role, short = roles[k]
                found.setdefault(short, {})[role] = f
        return {s: v for s, v in found.items() if "mun" in v and "hsj" in v}

    while True:
        for f in sorted(folder.glob("*.pdf"), key=lambda x: x.stat().st_mtime):
            meta = textbook_meta(f.name)
            reason = why_skip(f, meta)
            if reason:
                if verbose and meta:
                    _echo(f"  건너뜀: {f.name} — {reason}")
                continue
            _wlog(f"새 교과서 파일: {f.name}")
            try:
                jid = _upload_textbook([f], meta[0], meta[1], model, True, server)
                seen.add(keyof(f))
                save()
                ok = _report_job(_wait_job(jid, server))
                _wlog(f"  {'✓ 단원 완성 — 확인(★)해 주세요' if ok else '✗ 단원을 만들지 못했어요'}: {meta[0]}")
            except typer.Exit:                       # 실패한 파일은 기록하지 않는다 (dev39)
                _wlog("  (올리지 못했어요 — 위 안내를 고친 뒤 다시 실행하면 이 파일부터 올려요)")
                if once:
                    raise
                time.sleep(60)
        if mock:
            for short, pair in mock_pairs().items():
                _wlog(f"모의고사 짝을 찾았어요: {short} — 문제지 {pair['mun'].name} · 해설지 {pair['hsj'].name}")
                nums = numbers
                if not nums:
                    nums = typer.prompt("  가져올 번호 (예: 21,29,31-34 · 비우면 건너뜀)", default="",
                                        show_default=False).strip()
                if not nums:
                    _wlog("  건너뛰었어요 (다음에 또 묻지 않음 — 다시 하려면 tutorkit web mock)")
                    seen.update({keyof(pair["mun"]), keyof(pair["hsj"])})
                    save()
                    continue
                try:
                    jid = _upload_mock(pair["mun"], pair["hsj"], nums, model, server)
                    seen.update({keyof(pair["mun"]), keyof(pair["hsj"])})
                    save()
                    r = _wait_job(jid, server, limit=3600)
                    done = r["status"] == "done"
                    _wlog("  ✓ 가져오기 끝 — 번호마다 확인해 주세요" if done else "  ✗ " + r.get("error", "")[:200])
                except typer.Exit:
                    _wlog("  (가져오지 못했어요 — 위 안내를 고친 뒤 다시 실행하면 이 짝부터)")
                    if once:
                        raise
                    time.sleep(60)
        if once:
            return
        time.sleep(5)


@web_app.command("secret")
def web_secret(app_name: str = typer.Option("", "--app", help="Fly.io 앱 이름 (기본: fly.toml의 app)"),
               deploy: bool = typer.Option(False, "--deploy", help="바로 서버에 반영 (기본: 다음 fly deploy 때)")):
    """API 키를 서버 비밀값으로 — PC에 저장한 키(tutorkit voice key · tutorkit ai key)를 화면에 내지 않고 Fly.io에
    넣는다. 있는 키만 (ElevenLabs 목소리 · Claude API 모의고사 가져오기)."""
    import re
    import shutil
    import subprocess

    from . import userenv
    from .ai.claude import KEY_ENV as AI_ENV
    from .ai.openai_api import KEY_ENV as OA_ENV
    from .video.elevenlabs import KEY_ENV as EL_ENV

    keys = {name: userenv.get(name) for name in (EL_ENV, AI_ENV, OA_ENV)}
    keys = {k: v for k, v in keys.items() if v}
    if not keys:
        _echo(f"✗ PC에 키가 없어요 — 목소리는 tutorkit voice key ({EL_ENV}), "
              f"Claude는 tutorkit ai key ({AI_ENV}), GPT는 tutorkit ai key --openai ({OA_ENV})")
        raise typer.Exit(2)
    if not app_name:
        toml = Path("fly.toml")
        m = re.search(r'(?m)^app\s*=\s*"([^"]+)"', toml.read_text(encoding="utf-8")) if toml.exists() else None
        if not m:
            _echo("✗ fly.toml에서 앱 이름을 찾지 못했어요 — tutorkit 폴더에서 실행하거나 --app 앱이름")
            raise typer.Exit(2)
        app_name = m.group(1)
    fly = shutil.which("fly") or shutil.which("flyctl")
    if not fly:
        _echo("✗ fly 명령을 찾지 못했어요 — Fly.io 도구(flyctl)를 설치하고 fly auth login")
        raise typer.Exit(2)
    cmd = [fly, "secrets", "import", "-a", app_name] + ([] if deploy else ["--stage"])
    # 키는 표준 입력으로만. fly 출력은 UTF-8 — 한국어 Windows(cp949)에서도 깨지거나 멈추지 않게 바꿔 읽는다
    res = subprocess.run(cmd, input="".join(f"{k}={v}\n" for k, v in keys.items()), text=True, capture_output=True,
                         encoding="utf-8", errors="replace")
    out = (res.stdout or "") + (res.stderr or "")
    for v in keys.values():
        out = out.replace(v, "***")
    if res.returncode != 0:
        _echo(f"✗ fly secrets import 실패 (앱 {app_name}): {out.strip()[:300]}")
        raise typer.Exit(1)
    _echo(f"서버 비밀값에 넣었어요 — {', '.join(keys)} (앱 {app_name}, 값은 보이지 않음)")
    missing = [k for k in (EL_ENV, AI_ENV, OA_ENV) if k not in keys]
    if missing:
        _echo(f"  PC에 없어서 뺀 키: {', '.join(missing)}")
    _echo("  다음: fly deploy --ha=false" if not deploy else "  서버에 반영하는 중이에요 (fly가 다시 켬)")


def _web_call_soft(method: str, path: str, server: str = "", body: dict | None = None) -> dict:
    """서버가 400으로 '일부 실패' 결과를 돌려줄 때도 그 결과를 읽는다 (지문 여러 개 올리기)."""
    import urllib.error
    import urllib.request

    base, key = _web_target(server)
    if not base or not key:
        return _web_call(method, path, server, body)          # 주소 · 키가 없으면 그쪽 안내
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json",
                                          "User-Agent": f"tutorkit/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 400:
            try:
                return json.loads(e.read().decode("utf-8"))
            except ValueError:
                pass
        return _web_call(method, path, server, body)          # 같은 요청으로 다시 — 그쪽이 오류를 알린다
    except (urllib.error.URLError, TimeoutError) as e:
        _echo(f"✗ 서버에 연결하지 못했습니다 ({base}): {getattr(e, 'reason', e)}")
        raise typer.Exit(1) from e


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
    for set_id, q in (r.get("sets") or {}).items():          # 기록을 읽기 전에 서버 세트부터 (폰에서 만든 세트)
        path = B.sets_dir(data_dir) / f"{set_id}.json"
        if set_id and not path.exists():
            from .variants.model import QuestionSet

            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(QuestionSet.model_validate(q).model_dump_json(by_alias=True, indent=1), encoding="utf-8")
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
def workbook(unit: Path = typer.Argument(..., help="단원 워크북 JSON (tutorkit.unit/1)"),
             out: Path = typer.Option(..., "-o", "--out", help="출력 폴더"),
             name: str = typer.Option("", help="파일 이름 앞부분 (비우면 단원 파일 이름)"),
             only: str = typer.Option("", help="student 또는 teacher만"),
             force: bool = typer.Option(False, help="데이터 오류가 있어도 진행")):
    """단원 워크북 — 교과서 본문 없이 문장 번호로 따라가는 내신 대비 활동지 (학생용 · 교사용 PDF)."""
    from . import workbook as WB
    from .render.workbook import render_unit

    try:
        u = WB.load(unit)
    except Exception as e:  # noqa: BLE001 — 형식 오류는 한국어로
        _echo(f"단원 JSON을 읽지 못했어요: {e}")
        raise typer.Exit(1) from None
    ctx = Context(doc_kind="workbook")
    rep = Report(run(Scope.UNIT, u, ctx, where=u.title, ignore=u.rules_ignore))
    _echo(rep.format(f"단원 검사 ({len(u.sections)}섹션)"))
    name = name or unit.stem
    if not rep.ok and not force:
        _save_report(rep, out, name)
        _echo("검사를 통과하지 못해 중단합니다 (--force로 강제 진행)")
        raise typer.Exit(1)
    layout = Report()
    for ed in [e for e in ("student", "teacher") if not only or only == e]:
        r = render_unit(u, teacher=(ed == "teacher"))
        r.pdf = r.document.write_pdf()
        vs = run(Scope.DOCUMENT, r, ctx, where=_label(ed))
        layout.extend(vs)
        _echo(f"  {_label(ed)} {r.pages}쪽 → {_write(r, out, name, Report(vs))}")
    _echo(layout.format("레이아웃 검사"))
    rep.extend(layout.violations)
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
def schema(out: Path = typer.Option(None, "-o", "--out"),
           unit: bool = typer.Option(False, "--unit", help="단원 워크북(tutorkit.unit/1) 스키마")):
    """지문 데이터 JSON Schema (Claude가 데이터를 작성할 때 참고). --unit이면 단원 워크북."""
    if unit:
        from .workbook import Unit

        text = json.dumps(Unit.model_json_schema(by_alias=True), ensure_ascii=False, indent=1)
    else:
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
                         ("목소리 Supertonic (있으면 수업 페이지·영상에 자동으로 목소리)", _has_supertonic),
                         ("목소리 ElevenLabs (선택: 유료 · tutorkit voice engine elevenlabs)", _has_elevenlabs),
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


def _has_elevenlabs() -> tuple[bool, str]:
    """키가 환경 변수에 있는지만 본다 (인터넷 · 요금 없이). 키 값은 보여 주지 않는다."""
    from .video.elevenlabs import KEY_ENV, api_key

    if not api_key():
        return False, f"쓰려면 tutorkit voice key ({KEY_ENV} · docs/VIDEO.md 7절)"
    try:
        engine = _voice_settings(Path("data")).engine
    except ValueError:
        engine = "?"
    return True, f"키 있음 · 지금 엔진 {engine}"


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
