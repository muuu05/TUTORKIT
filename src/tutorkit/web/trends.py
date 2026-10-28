"""기출 경향 (서버) — 지문 · 내신 시험지를 Claude로 분류해 두고, 묶음(모의고사 · 학교 · 학년)별로 세어
연습 숙제를 만든다.

    papers        올린 내신 시험지 PDF (/data/papers/<ID>.pdf — 기출이라 선생님 화면에서만)
    trend_items   분류 한 줄 = 문항 하나: 출처(지문 · 시험지) · 구분(모의고사 · 내신) · 묶음 이름 · 시험 · 연월 · 번호 ·
                  독해 유형 · 형식 · 어법 영역. 문항 글은 넣지 않는다.
                  선생님이 고친 줄은 edited=1 (다시 분류해도 그대로)

    classify_passages()   분류 안 된 지문만 (이미 된 지문은 다시 사지 않음) — 작업 큐에서
    add_paper() → classify_paper()
    scope_items(scope)    'all' · 'mock' · 'school' · 'grp:이름'
    practice()            경향대로 연습 숙제 → 초안 (미리보기 ★ 뒤 배정)

비용은 모의고사 가져오기와 같은 한 달 상한(imports.monthly_cap)을 함께 쓴다.
학습 분석 DB에는 아무것도 넣지 않는다 (묶음 이름은 학교 이름일 수 있어서 운영 DB에만).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .. import trends as T
from ..ai import classify as K
from ..ai import claude as C
from . import builder, db, imports, library

DIR = "papers"
SCHOOL_WORDS = re.compile(r"중간|기말|내신|학기|고사\s*\(|[가-힣]+고등학교|[가-힣]{1,8}고\s*[123]")


class TrendProblem(ValueError):
    """시작할 수 없음 — 화면에 그대로 보여 줄 한국어."""


def clean_group(text: str) -> str:
    return " ".join((text or "").split())[:30]


def paper_path(data: str | Path, pid: str) -> Path:
    return Path(data) / DIR / f"{pid}.pdf"


# ---------------------------------------------------------------------------
# 분류 줄
# ---------------------------------------------------------------------------
def _insert(con, *, src: str, ref: str, kind: str, grp: str, exam: str, ym: str, item: dict, model: str) -> None:
    con.execute("INSERT INTO trend_items (src, ref, kind, grp, exam, ym, no, qtype, form, grammar, model, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (src, ref, kind, grp, exam, ym, int(item.get("no") or 0), item["type"], item.get("form") or "객관식",
                 json.dumps(item.get("grammar") or [], ensure_ascii=False), model, db.now()))


def items(con, src: str | None = None, ref: str | None = None) -> list:
    q, args = "SELECT * FROM trend_items WHERE 1 = 1", []
    if src:
        q += " AND src = ?"
        args.append(src)
    if ref:
        q += " AND ref = ?"
        args.append(ref)
    return con.execute(q + " ORDER BY ym DESC, exam, no, id", args).fetchall()


def item(con, tid: int):
    return con.execute("SELECT * FROM trend_items WHERE id = ?", (tid,)).fetchone()


def edit_item(con, tid: int, *, qtype: str, grammar: list[str], grp: str | None = None,
              kind: str | None = None) -> None:
    """선생님이 고침 (★) — 목록에 있는 이름만. 고친 줄은 다시 분류해도 그대로 둔다."""
    t = T.clean_type(qtype)
    if t is None:
        raise TrendProblem(f"모르는 유형이에요: {qtype}")
    g = T.clean_grammar(grammar)
    if t == "어법" and not g:
        g = ["어법(기타)"]
    sets, args = ["qtype = ?", "grammar = ?", "edited = 1"], [t, json.dumps(g, ensure_ascii=False)]
    if grp is not None:
        sets.append("grp = ?")
        args.append(clean_group(grp))
    if kind in T.KINDS:
        sets.append("kind = ?")
        args.append(kind)
    con.execute(f"UPDATE trend_items SET {', '.join(sets)} WHERE id = ?", (*args, tid))


def delete_item(con, tid: int) -> None:
    con.execute("DELETE FROM trend_items WHERE id = ?", (tid,))


def groups(con) -> list[dict]:
    rows = con.execute("SELECT grp, kind, COUNT(*) AS n FROM trend_items WHERE grp != '' GROUP BY grp, kind "
                       "ORDER BY grp").fetchall()
    return [{"grp": r["grp"], "kind": r["kind"], "n": r["n"]} for r in rows]


def scope_items(con, scope: str) -> list[T.Item]:
    q, args = "SELECT * FROM trend_items", []
    if scope in T.KINDS:
        q += " WHERE kind = ?"
        args = [scope]
    elif scope.startswith("grp:"):
        q += " WHERE grp = ?"
        args = [scope[4:]]
    return [T.Item(qtype=r["qtype"], grammar=json.loads(r["grammar"] or "[]"), kind=r["kind"], group=r["grp"],
                   ym=r["ym"], form=r["form"]) for r in con.execute(q, args)]


def scope_label(scope: str) -> str:
    if scope in T.KINDS:
        return T.KINDS[scope] + " 전체"
    if scope.startswith("grp:"):
        return scope[4:]
    return "전체"


# ---------------------------------------------------------------------------
# 서버의 지문 분류
# ---------------------------------------------------------------------------
def unclassified(con) -> list:
    done = {r["ref"] for r in con.execute("SELECT DISTINCT ref FROM trend_items WHERE src = 'passage'")}
    out = []
    for row in library.passages(con):
        if row["id"] in done:
            continue
        lic = row["license"] or ""
        if lic == "original" or row["title"].startswith("교과서"):      # 자작 · 교과서 본문은 기출이 아니다
            continue
        out.append(row)
    return out


def guess_kind(exam: str) -> str:
    return "school" if SCHOOL_WORDS.search(exam or "") else "mock"


def estimate_passages(n: int, model: str) -> float:
    return round(n * K.EST_PASSAGE.get(model, max(K.EST_PASSAGE.values())), 3)


def check_budget(con, est: float) -> None:
    if not imports.key_ready():
        raise TrendProblem("서버에 Claude API 키가 없어요 — PC에서 tutorkit ai key → tutorkit web secret → "
                           "fly deploy --ha=false")
    cap, used = imports.monthly_cap(), imports.month_usd(con)
    if used + est > cap:
        raise TrendProblem(f"이번 달 Claude API 상한을 넘어요 — 쓴 돈 약 ${used:.2f} + 이번 예상 ${est:.2f} "
                           f"> 상한 ${cap:.0f}")


def classify_passages(con, model: str, progress, client: C.ClaudeClient | None = None) -> dict:
    """분류 안 된 지문(자작 제외)을 하나씩 — 상한에 닿으면 멈춘다. → {"done", "failed", "usd", "messages"}"""
    rows = unclassified(con)
    out = {"done": 0, "failed": 0, "usd": 0.0, "messages": []}
    for i, row in enumerate(rows, 1):
        if imports.month_usd(con) >= imports.monthly_cap():
            out["messages"].append(f"이번 달 상한(${imports.monthly_cap():.0f})에 닿아 멈췄어요")
            break
        try:
            p = library.loaded(library.passage(con, row["id"])).passage
        except Exception:  # noqa: BLE001 — 읽히지 않는 지문은 건너뜀
            out["failed"] += 1
            continue
        progress(f"{i}/{len(rows)} {row['name']}: Claude가 분류하는 중")
        client = client or C.ClaudeClient()
        try:
            got = K.passage(client, model, p)
        except K.ClassifyError as e:
            out["failed"] += 1
            out["messages"].append(f"{row['name']}: {e}")
            continue
        except C.ClaudeError as e:
            out["messages"].append(str(e))
            raise RuntimeError(f"{row['name']}에서 멈췄어요 — {e}") from e
        imports.add_month(con, got.usage, got.usd)
        out["usd"] = round(out["usd"] + got.usd, 4)
        with db.Tx(con):
            for it in got.items:
                _insert(con, src="passage", ref=row["id"], kind=guess_kind(p.exam), grp="", exam=p.exam_short,
                        ym=T.parse_ym(p.exam_short) or T.parse_ym(p.exam), item=it, model=model)
        out["done"] += 1
    return out


# ---------------------------------------------------------------------------
# 내신 시험지
# ---------------------------------------------------------------------------
def add_paper(con, data: str | Path, raw: bytes, *, grp: str, exam: str, ym: str, model: str) -> str:
    if not raw:
        raise TrendProblem("시험지 PDF를 골라 주세요")
    if len(raw) > imports.MAX_PDF:
        raise TrendProblem("PDF가 너무 커요 (20MB까지)")
    if not raw[:1024].lstrip().startswith(b"%PDF"):
        raise TrendProblem("PDF 파일이 아니에요")
    grp = clean_group(grp)
    if not grp:
        raise TrendProblem("학교 · 학년 칸을 적어 주세요 (예: 한빛고 2학년) — 이 이름으로 따로 세요")
    exam = " ".join((exam or "").split())[:40]
    ym = T.parse_ym(ym or exam)
    model = model if model in C.MODELS else C.DEFAULT_MODEL
    check_budget(con, K.EST_PAPER.get(model, max(K.EST_PAPER.values())))
    pid = db.new_id("x_", 8)
    path = paper_path(data, pid)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    try:
        pages = K.page_count(path)
    except Exception:  # noqa: BLE001
        path.unlink(missing_ok=True)
        raise TrendProblem("PDF를 열지 못했어요 (암호가 걸렸거나 깨진 파일)") from None
    if pages > K.MAX_PAGES:
        path.unlink(missing_ok=True)
        raise TrendProblem(f"쪽이 너무 많아요 ({pages}쪽) — {K.MAX_PAGES}쪽까지, 시험지만 올려 주세요")
    con.execute("INSERT INTO papers (id, grp, exam, ym, model, status, pages, created_at) "
                "VALUES (?, ?, ?, ?, ?, 'queued', ?, ?)", (pid, grp, exam, ym, model, pages, db.now()))
    return pid


def paper(con, pid: str):
    return con.execute("SELECT * FROM papers WHERE id = ?", (pid,)).fetchone()


def papers(con, n: int = 30) -> list:
    return con.execute("SELECT * FROM papers ORDER BY created_at DESC LIMIT ?", (n,)).fetchall()


def paper_by_job(con, jid: str):
    return con.execute("SELECT * FROM papers WHERE job_id = ?", (jid,)).fetchone()


def set_paper_job(con, pid: str, jid: str) -> None:
    con.execute("UPDATE papers SET job_id = ?, status = 'queued' WHERE id = ?", (jid, pid))


def classify_paper(con, data: str | Path, pid: str, progress, client: C.ClaudeClient | None = None) -> int:
    """→ 분류한 문항 수. 다시 하면 그 시험지의 (선생님이 고치지 않은) 줄을 바꾼다."""
    row = paper(con, pid)
    if row is None:
        raise RuntimeError("시험지 기록이 없어요")
    con.execute("UPDATE papers SET status = 'running', message = '' WHERE id = ?", (pid,))
    if imports.month_usd(con) >= imports.monthly_cap():
        con.execute("UPDATE papers SET status = 'error', message = ?, finished_at = ? WHERE id = ?",
                    (f"이번 달 상한(${imports.monthly_cap():.0f})에 닿았어요", db.now(), pid))
        raise RuntimeError("이번 달 Claude API 상한에 닿았어요")
    progress(f"{row['grp']} {row['exam']}: Claude가 시험지를 읽는 중 ({row['pages']}쪽)")
    client = client or C.ClaudeClient()
    try:
        got = K.paper(client, row["model"] or C.DEFAULT_MODEL, paper_path(data, pid),
                      f"{row['grp']} {row['exam']}".strip())
    except (K.ClassifyError, C.ClaudeError) as e:
        con.execute("UPDATE papers SET status = 'error', message = ?, finished_at = ? WHERE id = ?",
                    (str(e)[:500], db.now(), pid))
        raise RuntimeError(str(e)) from e
    imports.add_month(con, got.usage, got.usd)
    kept = {r["no"] for r in items(con, "paper", pid) if r["edited"]}
    exam = row["exam"] or got.exam
    with db.Tx(con):
        con.execute("DELETE FROM trend_items WHERE src = 'paper' AND ref = ? AND edited = 0", (pid,))
        n = 0
        for it in got.items:
            if it["no"] in kept:
                continue
            _insert(con, src="paper", ref=pid, kind="school", grp=row["grp"], exam=exam,
                    ym=row["ym"] or T.parse_ym(exam), item=it, model=row["model"])
            n += 1
        con.execute("UPDATE papers SET status = 'done', exam = ?, usd = usd + ?, message = ?, finished_at = ? "
                    "WHERE id = ?", (exam, got.usd, f"{len(got.items)}문항 분류", db.now(), pid))
    return n


def delete_paper(con, data: str | Path, pid: str) -> None:
    """시험지 PDF와 그 분류 줄을 지운다."""
    paper_path(data, pid).unlink(missing_ok=True)
    with db.Tx(con):
        con.execute("DELETE FROM trend_items WHERE src = 'paper' AND ref = ?", (pid,))
        con.execute("DELETE FROM papers WHERE id = ?", (pid,))


def forget_passage(con, passage_id: str) -> None:
    """지문을 지우면 그 지문의 분류도 (선생님이 다시 올리면 다시 분류)."""
    con.execute("DELETE FROM trend_items WHERE src = 'passage' AND ref = ?", (passage_id,))


# ---------------------------------------------------------------------------
# 연습 숙제
# ---------------------------------------------------------------------------
def practice(con, data: str | Path, scope: str, n: int, name: str, seed: int = 1, date: str | None = None) -> dict:
    """경향대로 → builder.build_practice 결과 + 안내. 분류가 없으면 BuildError."""
    from ..variants import can_make

    st = T.stats(scope_items(con, scope))
    if not st.items:
        raise builder.BuildError(f"{scope_label(scope)}: 분류한 문항이 없어요 — "
                                 "먼저 지문 분류나 시험지 올리기를 해 주세요")
    pool = [L.passage for L in library.pool(con)]
    picks, notes = T.plan(st, pool, max(1, min(30, n)), seed=seed, can=can_make)
    if not picks:
        raise builder.BuildError("이 경향으로 낼 수 있는 문항을 지문에서 찾지 못했어요 — " + " / ".join(notes))
    made = builder.build_practice([(pk.passage, pk.gen) for pk in picks], data, name, seed=seed, date=date)
    made["info"]["trend"] = {"scope": scope, "label": scope_label(scope), "count": st.items,
                             "types": [[r.name, r.count, round(r.share, 3)] for r in st.types[:8]],
                             "grammar": [[r.name, r.count, round(r.share, 3)] for r in st.grammar[:8]],
                             "notes": notes}
    return made


# ---------------------------------------------------------------------------
# 학생별 보충 자료지 (종이) — 기출 경향 × 이 학생의 정답률
# ---------------------------------------------------------------------------
def supplement(con, sid: str, scope: str, n: int, *, write: bool = True, seed: int = 1):
    """→ (QuestionSet, 설명 줄 list[trends.Priority], 안내). 종이 시험지라 서술형도 (write=True면).

    우선순위 = 기출 비율 × (2 − 이 학생 정답률) — trends.personal. 이미 푼 지문은 다른 지문이 모자랄 때만."""
    from ..variants import build_picks, can_make
    from . import reports, service

    s = service.student(con, sid)
    if s is None:
        raise builder.BuildError("학생이 없어요")
    rep, _ = reports.student_report(con, sid, with_suggestion=False)
    st = T.stats(scope_items(con, scope))
    types = T.PRINT_TYPES if write else T.TYPES
    shares, gshare, rows = T.personal(st, rep.by_type, rep.by_tag, types)
    if not shares:
        raise builder.BuildError("기출 경향도 학생 기록도 없어서 고를 수 없어요 — 기출 경향에서 분류하거나, "
                                 "학생이 과제를 끝낸 뒤에 해 주세요")
    used = {r.label for r in rep.by_source}
    pool = [L.passage for L in library.pool(con)]
    picks, notes = T.plan_shares(shares, gshare, pool, max(1, min(30, n)), seed=seed, types=types, avoid=used,
                                 can=lambda p, g: can_make(p, g, online=False))
    if not picks:
        raise builder.BuildError("이 학생에게 낼 수 있는 문항을 지문에서 찾지 못했어요 — " + " / ".join(notes))
    name = f"{s['alias']} 보충 자료지 {db.today_kst()}"
    qset = build_picks([(pk.passage, pk.gen) for pk in picks], seed=seed, name=name, online=False)
    if not st.items:
        notes.insert(0, f"{scope_label(scope)}에 분류한 기출이 없어서 이 학생의 정답률만으로 골랐어요")
    return qset, rows, notes
