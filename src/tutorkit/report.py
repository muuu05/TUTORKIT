"""학생 리포트와 다음 수업 제안 — 문항 은행 색인(SQLite)을 조회한다.

리포트는 '판단 근거'를 보여 주는 것이고, 다음 수업을 정하는 것은 선생님이다.
제안(recommend)은 약한 유형·영역과 아직 안 푼 지문을 골라 실행할 명령까지 보여 줄 뿐, 대신 만들지 않는다.
"""

from __future__ import annotations

import datetime as dt
import json
import random
import sqlite3
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field

from .io import Loaded


def num(x: float) -> str:
    """점수 표기: 정수면 정수로, 아니면 소수 한 자리."""
    x = round(x, 1)
    return str(int(x)) if x == int(x) else f"{x:.1f}"


def pad(s: str, width: int) -> str:
    """한글처럼 두 칸을 차지하는 글자를 고려해 터미널에서 칸을 맞춘다."""
    w = sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)
    return s + " " * max(0, width - w)


WEAK_TYPE_RATE = 0.8     # 유형 정답률이 이보다 낮으면 '약한 유형'
WEAK_TAG_RATE = 0.7      # 영역(포인트 단위) 정답률이 이보다 낮으면 '약한 영역'
MIN_COUNT = 2            # 표본이 이보다 적으면 판단하지 않는다


@dataclass
class Row:
    label: str
    correct: float
    total: int
    key: str = ""

    @property
    def rate(self) -> float:
        return self.correct / self.total if self.total else 0.0

    @property
    def pct(self) -> int:
        return round(self.rate * 100)

    @property
    def score(self) -> str:
        return f"{num(self.correct)}/{self.total}"


@dataclass
class Miss:
    date: str
    source: str
    s: int
    target: str
    right: str
    tags: list[str]
    auto: bool
    why: str
    outcome: str            # missed | misjudged


@dataclass
class Session:
    date: str
    set_id: str
    name: str
    correct: float
    total: int

    @property
    def pct(self) -> int:
        return round(self.correct / self.total * 100) if self.total else 0


@dataclass
class StudentReport:
    student: str
    since: str | None
    sessions: list[Session]
    by_type: list[Row]
    by_tag: list[Row]
    by_source: list[Row]
    misses: list[Miss]
    auto_tags: bool

    @property
    def answered(self) -> int:
        return sum(s.total for s in self.sessions)

    @property
    def rate(self) -> float:
        n = self.answered
        return sum(s.correct for s in self.sessions) / n if n else 0.0

    @property
    def period(self) -> str:
        if not self.sessions:
            return "-"
        a, b = self.sessions[0].date, self.sessions[-1].date
        return a if a == b else f"{a} ~ {b}"

    def weakest(self, rows: list[Row]) -> Row | None:
        cand = [r for r in rows if r.total >= MIN_COUNT]
        return min(cand, key=lambda r: (r.rate, -r.total)) if cand else None


def _where(student: str, since: str | None) -> tuple[str, list]:
    sql, args = "a.student = ?", [student]
    if since:
        sql += " AND a.date >= ?"
        args.append(since)
    return sql, args


def build_report(con: sqlite3.Connection, student: str, since: str | None = None) -> StudentReport:
    w, args = _where(student, since)
    sessions = [Session(*row) for row in con.execute(f"""
        SELECT a.date, a.set_id, s.name, SUM(r.correct), COUNT(*)
        FROM attempts a JOIN sets s ON s.set_id = a.set_id JOIN responses r ON r.attempt = a.id
        WHERE {w} GROUP BY a.id ORDER BY a.date, a.id""", args)]

    def grouped(col: str) -> list[Row]:
        rows = [Row(label, c or 0.0, n, key) for label, key, c, n in con.execute(f"""
            SELECT q.{col}, q.vtype, SUM(r.correct), COUNT(*)
            FROM responses r JOIN attempts a ON a.id = r.attempt
            JOIN questions q ON q.set_id = r.set_id AND q.no = r.no
            WHERE {w} GROUP BY q.{col}""", args)]
        return sorted(rows, key=lambda r: (r.rate, -r.total, r.label))

    tag_c: dict[str, float] = defaultdict(float)
    tag_n: dict[str, int] = defaultdict(int)
    misses: list[Miss] = []
    auto_used = False
    for date, source, s, target, right, tags, auto, why, outcome in con.execute(f"""
            SELECT a.date, q.source, p.s, p.target, p.right, p.tags, p.auto_tags, p.why, u.outcome
            FROM units u JOIN attempts a ON a.id = u.attempt
            JOIN points p ON p.set_id = u.set_id AND p.no = u.no AND p.idx = u.idx
            JOIN questions q ON q.set_id = u.set_id AND q.no = u.no
            WHERE {w} ORDER BY a.date DESC, a.id DESC""", args):
        tag_list = json.loads(tags)
        auto_used |= bool(auto)
        for t in tag_list:
            tag_n[t] += 1
            tag_c[t] += outcome == "correct"
        if outcome != "correct":
            misses.append(Miss(date, source, s, target, right, tag_list, bool(auto), why, outcome))
    by_tag = sorted((Row(t, tag_c[t], tag_n[t]) for t in tag_n), key=lambda r: (r.rate, -r.total, r.label))
    return StudentReport(student, since, sessions, grouped("type_label"), by_tag, grouped("source"),
                         misses, auto_used)


def format_text(rep: StudentReport) -> str:
    if not rep.sessions:
        return f"{rep.student}: 기록 없음"
    head = f"응시 {len(rep.sessions)}회 · {rep.answered}문항 · 정답률 {round(rep.rate * 100)}%"
    out = [f"{rep.student} — {rep.period} · {head}"]

    def table(title: str, rows: list[Row], threshold: float, limit: int = 12) -> None:
        if not rows:
            return
        out.append(f"\n[{title}]  (낮은 순)")
        for r in rows[:limit]:
            bar = "█" * round(r.rate * 10) + "·" * (10 - round(r.rate * 10))
            flag = "  ← 약함" if r.total >= MIN_COUNT and r.rate < threshold else ""
            out.append(f"  {pad(r.label, 20)} {bar} {r.score:>6} {r.pct:>3}%{flag}")

    table("유형별", rep.by_type, WEAK_TYPE_RATE)
    table("어법·어휘 영역별" + (" — 일부 자동 분류" if rep.auto_tags else ""), rep.by_tag, WEAK_TAG_RATE)
    if rep.misses:
        out.append("\n[놓친 포인트] (최근 순)")
        for m in rep.misses[:10]:
            kind = "놓침" if m.outcome == "missed" else "헷갈림"
            out.append(f"  {m.date} {m.source} {m.s}번 문장 `{m.right}` ({'·'.join(m.tags)}, {kind})")
    out.append("\n[응시 기록]")
    for s in rep.sessions:
        out.append(f"  {s.date}  {pad(s.name, 24)} {num(s.correct)}/{s.total} ({s.pct}%)")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# 다음 수업 제안
# ---------------------------------------------------------------------------
DEFAULT_TYPES = ["grammar-abc", "order", "insert", "grammar-fix"]


@dataclass
class Suggestion:
    weak_types: list[Row] = field(default_factory=list)
    weak_tags: list[Row] = field(default_factory=list)
    types: list[str] = field(default_factory=list)
    passages: list[tuple[Loaded, list[str]]] = field(default_factory=list)   # (지문, 고른 이유)
    note: str = ""

    def command(self, student: str, date: str | None = None) -> str:
        date = date or dt.date.today().isoformat()
        files = " ".join(f'"{L.path.as_posix()}"' for L, _ in self.passages)
        seed = int(date.replace("-", ""))
        return (f'tutorkit variant {files} -o out --name "{student}-보강-{date}" '
                f'--types {",".join(self.types)} --seed {seed} --bank')


def _feasible(passage, vtype: str) -> bool:
    from .variants import GENERATORS, NotApplicable

    try:
        GENERATORS[vtype].fn(passage, random.Random(0), lambda: 0)
        return True
    except NotApplicable:
        return False


def recommend(con: sqlite3.Connection, student: str, pool: list[Loaded], n_passages: int = 3,
              since: str | None = None) -> Suggestion:
    rep = build_report(con, student, since)
    sug = Suggestion()
    by_vtype: dict[str, Row] = {}
    for r in rep.by_type:                       # mc는 종류가 여럿이라 생성기 단위로 다시 묶는다
        cur = by_vtype.setdefault(r.key, Row(r.key, 0.0, 0, r.key))
        cur.correct += r.correct
        cur.total += r.total
    sug.weak_types = sorted((r for r in by_vtype.values() if r.total >= MIN_COUNT and r.rate < WEAK_TYPE_RATE),
                            key=lambda r: r.rate)[:3]
    sug.weak_tags = [r for r in rep.by_tag if r.total >= MIN_COUNT and r.rate < WEAK_TAG_RATE][:3]
    sug.types = [r.key for r in sug.weak_types] or DEFAULT_TYPES
    if not sug.weak_types:
        sug.note = "아직 약한 유형을 판단할 기록이 부족해 기본 유형으로 제안합니다." if rep.answered < 10 \
            else "모든 유형이 기준 이상입니다 — 새 지문으로 실전 감각을 유지하는 구성을 제안합니다."
    used = {row[0] for row in con.execute(
        "SELECT DISTINCT q.source FROM responses r JOIN attempts a ON a.id = r.attempt "
        "JOIN questions q ON q.set_id = r.set_id AND q.no = r.no WHERE a.student = ?", [student])}
    weak = {r.label for r in sug.weak_tags}
    from .tags import point_tags

    scored = []
    for order, L in enumerate(pool):
        p = L.passage
        if p.ref in used:
            continue
        hits = sorted({t for pt in p.all_points() for t in point_tags(pt)[0]} & weak)
        ok_types = [t for t in sug.types if _feasible(p, t)]
        if not ok_types:
            continue
        reasons = []
        if hits:
            reasons.append(f"약한 영역 포인트: {', '.join(hits)}")
        reasons.append(f"만들 수 있는 유형 {len(ok_types)}/{len(sug.types)}")
        scored.append((-(len(hits) * 2 + len(ok_types)), order, L, reasons))
    sug.passages = [(L, reasons) for _, _, L, reasons in sorted(scored, key=lambda x: (x[0], x[1]))[:n_passages]]
    if not sug.passages:
        extra = "후보 지문 중 아직 안 푼 지문이 없습니다 — --pool에 새 지문 폴더를 지정하세요."
        sug.note = f"{sug.note} {extra}".strip()
    return sug


def format_suggestion(sug: Suggestion, student: str) -> str:
    out = [f"{student} — 다음 수업 제안 (결정은 선생님이)"]
    if sug.weak_types:
        out.append("  약한 유형: " + ", ".join(f"{r.label} {r.pct}% ({r.score})" for r in sug.weak_types))
    if sug.weak_tags:
        out.append("  약한 영역: " + ", ".join(f"{r.label} {r.pct}% ({r.score})" for r in sug.weak_tags))
    if sug.note:
        out.append(f"  참고: {sug.note}")
    out.append("  유형: " + ", ".join(sug.types))
    for L, reasons in sug.passages:
        out.append(f"  지문: {L.passage.ref} 「{L.passage.title}」 — {'; '.join(reasons)}")
    if sug.passages:
        out.append("\n실행할 명령:\n  " + sug.command(student))
    return "\n".join(out)


# ---------------------------------------------------------------------------
# PDF (교사용 리포트)
# ---------------------------------------------------------------------------
def render_pdf(rep: StudentReport, sug: Suggestion | None = None):
    from .render import css, env, render

    html = env().get_template("report.html.j2").render(
        r=rep, sug=sug, weak_tag=WEAK_TAG_RATE, weak_type=WEAK_TYPE_RATE, min_count=MIN_COUNT,
        made=dt.date.today().isoformat())
    return render("report", "teacher", html, css("report.css"), units=[rep.student])
