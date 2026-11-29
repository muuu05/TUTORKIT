"""모의고사 PDF에서 가져오기 — 문제지 · 해설지 PDF + 번호 → 번호마다 지문 JSON(Claude API) → 지문 목록.

    create()   PDF를 /data/imports/<ID>/에 두고 기록 하나 (시험 이름은 비우면 문제지 첫 쪽에서 읽음)
    run()      뒤에서(작업 큐) — 원문 · 해설 뽑기 → 정답표 그림 → 번호마다 쓰기 · 검사 · 고쳐 쓰기 → 지문으로 저장
    retry      잘 안 된 번호만 다시 (이미 된 번호는 다시 사지 않음) — 모델을 바꿀 수 있다
               (싼 모델로 먼저, 안 된 것만 좋은 모델로)

비용: 시작 전에 대략값, 끝나면 실제값(응답의 토큰 수 × 공식 요금). 한 달 상한(TUTORKIT_AI_MONTHLY_USD, 기본 20달러)을
넘으면 새로 시작하지 않고, 하던 가져오기도 다음 번호에서 멈춘다. 만든 지문은 선생님 확인(★) 뒤에 수업에 쓴다.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
from pathlib import Path

from ..ai import author as A
from ..ai import claude as C
from . import builder, db, library

DIR = "imports"
MONTHLY_ENV, DEFAULT_MONTHLY = "TUTORKIT_AI_MONTHLY_USD", 20.0
# 한 지문 대략 달러 — 입력 약 1.5만 토큰(지침 · 예시 1만은 캐시) · 출력 1~1.5만 토큰
# (지문 JSON 4~8천 + 생각 — 생각도 출력 요금),
# 고쳐 쓰기를 셋 중 하나꼴로 넣어 공식 요금(2026-10-21 확인)으로 계산한 어림값. 실제값은 끝난 뒤 응답의 토큰 수로.
EST_PER_UNIT = C.extend_est({"claude-haiku-5-5": 0.01, "claude-sonnet-5-5": 0.20, "claude-opus-5-5": 0.35})
MAX_PDF = 20 * 1024 * 1024


class ImportProblem(ValueError):
    """시작할 수 없음 — 폰 화면에 그대로 보여 줄 한국어 안내."""


def key_ready() -> bool:
    """Claude · OpenAI 중 하나라도 키가 있으면 (모델 고르기에는 키가 있는 쪽만 나온다)."""
    from ..ai import openai_api as O

    return bool(os.environ.get(C.KEY_ENV, "").strip() or os.environ.get(O.KEY_ENV, "").strip())


def monthly_cap() -> float:
    try:
        return max(0.0, float(os.environ.get(MONTHLY_ENV, "") or DEFAULT_MONTHLY))
    except ValueError:
        return DEFAULT_MONTHLY


def month_key() -> str:
    return dt.datetime.now(db.KST).strftime("%Y-%m")


def month_usd(con) -> float:
    row = con.execute("SELECT usd FROM ai_usage WHERE month = ?", (month_key(),)).fetchone()
    return float(row["usd"]) if row else 0.0


def add_month(con, usage: dict, usd: float, calls: int = 1) -> None:
    con.execute("INSERT INTO ai_usage (month, calls, input_tokens, output_tokens, cache_write, cache_read, usd) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(month) DO UPDATE SET calls = calls + excluded.calls, "
                "input_tokens = input_tokens + excluded.input_tokens, "
                "output_tokens = output_tokens + excluded.output_tokens, "
                "cache_write = cache_write + excluded.cache_write, cache_read = cache_read + excluded.cache_read, "
                "usd = usd + excluded.usd",
                (month_key(), calls, usage.get("input_tokens", 0), usage.get("output_tokens", 0),
                 usage.get("cache_creation_input_tokens", 0), usage.get("cache_read_input_tokens", 0), usd))


def estimate(numbers: list[int], model: str) -> float:
    return round(len(A.units_of(numbers)) * EST_PER_UNIT.get(model, max(EST_PER_UNIT.values())), 2)


def folder(data: str | Path, iid: str) -> Path:
    return Path(data) / DIR / iid


def _is_pdf(raw: bytes) -> bool:
    return raw[:1024].lstrip().startswith(b"%PDF")


def create(con, data: str | Path, *, mun: bytes, hsj: bytes, numbers_text: str, exam_short: str, model: str,
           variants: bool, anim: bool) -> str:
    """검사 → PDF 저장 → 기록. 틀리면 ImportProblem (무엇을 고칠지)."""
    if not key_ready():
        raise ImportProblem("서버에 Claude API 키가 없어요 — PC에서 tutorkit ai key → tutorkit web secret → "
                           "fly deploy --ha=false")
    for raw, what in ((mun, "문제지"), (hsj, "해설지")):
        if not raw:
            raise ImportProblem(f"{what} PDF를 골라 주세요")
        if len(raw) > MAX_PDF:
            raise ImportProblem(f"{what} PDF가 너무 커요 (20MB까지)")
        if not _is_pdf(raw):
            raise ImportProblem(f"{what} 파일이 PDF가 아니에요")
    try:
        numbers = A.parse_numbers(numbers_text)
    except A.AuthorError as e:
        raise ImportProblem(str(e)) from e
    model = model if model in C.MODELS else C.DEFAULT_MODEL
    cap, used, est = monthly_cap(), month_usd(con), estimate(numbers, model)
    if used + est > cap:
        raise ImportProblem(f"이번 달 Claude API 상한을 넘어요 — 쓴 돈 약 ${used:.2f} + 이번 예상 ${est:.2f} "
                            f"> 상한 ${cap:.0f} (fly.toml의 {MONTHLY_ENV}로 바꿀 수 있어요)")
    iid = db.new_id("i_", 8)
    d = folder(data, iid)
    d.mkdir(parents=True, exist_ok=True)
    (d / "mun.pdf").write_bytes(mun)
    (d / "hsj.pdf").write_bytes(hsj)
    exam_short = " ".join((exam_short or "").split())[:30]
    exam = exam_short
    try:
        found, found_short = A.detect_exam(A.first_page_text(d / "mun.pdf"))
    except Exception:  # noqa: BLE001 — 읽히지 않는 PDF면 아래에서 안내
        found, found_short = "", ""
    if not exam_short:
        exam, exam_short = found, found_short
    elif found and found_short == exam_short:
        exam = found
    if not exam_short:
        shutil.rmtree(d, ignore_errors=True)
        raise ImportProblem("시험 이름을 읽지 못했어요 — '시험 이름' 칸에 적어 주세요 (예: 2025.09 고2)")
    db.set_meta(con, "ai_model", model)
    con.execute("INSERT INTO imports (id, exam, exam_short, numbers, model, opts, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'queued', ?)",
                (iid, exam, exam_short, json.dumps(numbers), model,
                 json.dumps({"variants": variants, "anim": anim}), db.now()))
    return iid


def get(con, iid: str):
    return con.execute("SELECT * FROM imports WHERE id = ?", (iid,)).fetchone()


def by_job(con, jid: str):
    return con.execute("SELECT * FROM imports WHERE job_id = ?", (jid,)).fetchone()


def recent(con, n: int = 8) -> list:
    return con.execute("SELECT * FROM imports ORDER BY created_at DESC LIMIT ?", (n,)).fetchall()


def result(row) -> dict:
    return json.loads(row["result"] or "{}") if row else {}


def set_job(con, iid: str, jid: str) -> None:
    con.execute("UPDATE imports SET job_id = ?, status = 'queued' WHERE id = ?", (jid, iid))


def set_model(con, iid: str, model: str) -> str:
    """다시 하기 전에 모델 바꾸기 (모르는 모델이면 그대로). → 쓸 모델."""
    row = get(con, iid)
    model = model if model in C.MODELS else (row["model"] or C.DEFAULT_MODEL)
    con.execute("UPDATE imports SET model = ? WHERE id = ?", (model, iid))
    return model


def stronger(model: str) -> str:
    """다시 할 때 처음 골라 둘 모델 — 한 단계 좋은 것 (가장 좋은 것이면 그대로)."""
    prov = C.provider_of(model)                              # 같은 회사 안에서 (Claude는 Claude, GPT는 GPT)
    keys = [k for k, v in C.MODELS.items() if v.get("provider", "claude") == prov]
    i = keys.index(model) if model in keys else len(keys) - 1
    return keys[min(i + 1, len(keys) - 1)]


def delete(con, data: str | Path, iid: str) -> None:
    """가져오기 기록과 올린 PDF를 지운다 (만든 지문은 그대로)."""
    shutil.rmtree(folder(data, iid), ignore_errors=True)
    con.execute("DELETE FROM imports WHERE id = ?", (iid,))


def _save(con, iid: str, res: dict, status: str | None = None) -> None:
    usd = round(sum(u.get("usd", 0.0) for u in res.get("units", [])), 4)
    text = json.dumps(res, ensure_ascii=False)
    if status:
        con.execute("UPDATE imports SET result = ?, usd = ?, status = ?, finished_at = ? WHERE id = ?",
                    (text, usd, status, db.now() if status != "running" else None, iid))
    else:
        con.execute("UPDATE imports SET result = ?, usd = ? WHERE id = ?", (text, usd, iid))


def run(con, data: str | Path, iid: str, progress) -> None:
    """작업 큐에서 — 이미 된 번호(ok · warn)는 건너뛴다 (다시 하기). 키 · 크레딧 오류면 멈추고 까닭을 남긴다."""
    row = get(con, iid)
    if row is None:
        raise RuntimeError("가져오기 기록이 없어요")
    numbers, opts = json.loads(row["numbers"]), json.loads(row["opts"] or "{}")
    exam, short, model = row["exam"], row["exam_short"], row["model"] or C.DEFAULT_MODEL
    d = folder(data, iid)
    res = result(row)
    done = {u["no"]: u for u in res.get("units", []) if u.get("status") in ("ok", "warn")}
    _save(con, iid, res, "running")
    progress("PDF에서 원문 · 해설 뽑는 중")
    units = A.extract_units(d / "mun.pdf", d / "hsj.pdf", numbers)
    png = d / "answers.png"
    if not png.exists():
        try:
            from .. import extract as X

            X.answer_key_image(str(d / "hsj.pdf"), str(png), dpi=150)
        except Exception:  # noqa: BLE001 — 정답표 그림은 덤 (없으면 해설로)
            png = None
    res["answers"] = {str(k): v for u in units for k, v in u.answers.items()}
    res["has_answer_image"] = bool(png and png.exists())
    out = []
    client, system = None, None
    for i, u in enumerate(units, 1):
        if u.no in done:
            out.append(done[u.no])
            continue
        entry = {"no": u.no, "label": u.label, "numbers": list(u.numbers), "status": "failed", "usd": 0.0,
                 "model": model}
        if u.problem:
            entry["message"] = u.problem
            out.append(entry)
            continue
        if month_usd(con) >= monthly_cap():
            entry["message"] = f"이번 달 상한(${monthly_cap():.0f})에 닿아 멈췄어요"
            out.append(entry)
            continue
        client = client or C.AIClient()
        system = system or A.system_blocks()
        prefix = A.image_block(png) if png and png.exists() else []
        name = library.clean_name(f"{short} {u.no}")
        step = f"{u.label} ({i}/{len(units)})"
        progress(f"{step}: Claude가 쓰는 중")
        try:
            got = A.author(client, model, u, exam=exam, exam_short=short, name=name,
                           variants=opts.get("variants", True), anim=opts.get("anim", True), system=system,
                           prefix=prefix, progress=lambda m, step=step: progress(f"{step}: {m}"))
        except C.ClaudeError as e:
            entry["message"] = str(e)
            out.append(entry)
            res["units"] = out + [x for x in res.get("units", []) if x["no"] not in {o["no"] for o in out}]
            _save(con, iid, res, "error")
            raise RuntimeError(f"{u.label}에서 멈췄어요 — {e}") from e
        add_month(con, got.usage, got.usd, calls=got.rounds)
        entry.update(usd=got.usd, rounds=got.rounds, tokens=got.usage)
        saved = None
        if got.text:
            try:
                saved, _ = library.save_passage(con, name, got.text, sources=u.sources(short),
                                                origin=f"ai:{model}:{iid}")
            except builder.BuildError as e:                    # 이 번호만 실패 — 나머지 번호는 계속
                entry["message"] = "형식이 맞지 않아 저장하지 못했어요: " + str(e).splitlines()[0][:200]
        if saved is not None:
            errs = [v for v in got.problems if v["severity"] == "error"]
            warns = [v for v in got.problems if v["severity"] == "warn"]
            dropped = getattr(got, "dropped", [])
            note = (f"{' · '.join(dropped)}는 형식이 맞지 않아 뺐어요 — 지문 화면에서 다시 쓸 수 있어요"
                    if dropped else "")
            entry.update(pid=saved["id"], name=saved["name"], title=saved["title"], errors=len(errs),
                         warnings=len(warns),
                         status="ok" if got.ok and not warns and not dropped else ("warn" if got.ok else "error"),
                         message=note if got.ok else "고쳐 쓰고도 남은 문제: " + " / ".join(got.fix[:3]))
        elif got.text:
            pass
        else:
            entry["message"] = "Claude가 쓴 글을 지문으로 읽지 못했어요: " + " / ".join(got.fix[:2])
        out.append(entry)
        res["units"] = out
        _save(con, iid, res)
    res["units"] = out
    bad = any(u["status"] in ("failed", "error") for u in out)
    _save(con, iid, res, "partial" if bad else "done")
