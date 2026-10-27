"""기출 경향 — 모의고사 · 내신 기출에서 자주 나오는 독해 유형 · 어법 영역을 세고, 그 비율대로 연습 숙제를 짠다.

    분류 하나 = 문항 하나 (또는 지문 하나): 독해 유형 1개 + (어법이면) 어법 영역 여러 개
    분류는 Claude가 하고(ai/classify.py), 이 파일은 정해 둔 이름만 받아 센다 — 모르는 이름은 버린다.

세는 법 (설명할 수 있게 단순하게):
    무게 = 0.5 ** (시험이 지난 햇수 / HALF_LIFE) — 최근 시험일수록 크게. 시험 연월을 모르면 무게 1.
    유형 비율 = 그 유형 무게 합 / 전체 무게 합,  어법 영역 비율 = 그 영역 무게 합 / 어법 영역 전체 무게 합.
    문항이 적으면 비율이 크게 흔들린다 — 화면에 '문항 수'를 같이 보여 주고,
    연습 숙제는 선생님이 미리보기로 확인한다 (★).

연습 숙제 (plan):
    온라인으로 풀 수 있는 유형(변형 생성기가 있는 것)만, 비율대로 n문항을 나눈다 (큰 나머지 방식).
    어법 문항은 자주 나오는 어법 영역이 많이 든 지문부터 고른다. 지문 데이터에 없는 문항은 만들지 않는다.
"""

from __future__ import annotations

import datetime as dt
import random
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from .tags import GRAMMAR_TAGS, point_tags

HALF_LIFE = 1.0          # 해 — 1년 전 시험은 절반 무게

# 독해 유형 (수능 · 모의고사 · 내신 공통 이름) → 연습 숙제에 쓰는 변형 생성기 (온라인 선택형만, 없으면 빈 칸)
# 생성기 ID는 variants/generators.py, mc는 variants.mc의 kind로 다시 거른다.
TYPES: dict[str, tuple[str, ...]] = {
    "글의 목적": (),
    "심경 · 분위기": (),
    "주장": ("mc:주장",),
    "함축 의미": (),
    "요지": ("mc:요지",),
    "주제": ("mc:주제",),
    "제목": ("mc:제목",),
    "도표 · 실용문": (),
    "내용 일치 · 불일치": ("mc:일치", "mc:불일치"),
    "어법": ("grammar", "grammar-abc"),
    "어휘": ("vocab", "vocab-abc"),
    "빈칸 추론": ("blank",),
    "무관한 문장": ("irrelevant",),
    "글의 순서": ("order",),
    "문장 삽입": ("insert",),
    "요약문 완성": ("summary",),
    "장문 독해": (),
    "서술형": (),                 # 서술형(어법 고치기 · 배열 영작 · 조건 영작 · 요약)은 온라인 숙제에서 빠진다 → PDF로
    "기타": (),
}
GRAMMAR = [t for t, _ in GRAMMAR_TAGS] + ["어법(기타)"]
FORMS = ("객관식", "서술형")
KINDS = {"mock": "모의고사", "school": "내신"}

# 지문 데이터의 type(예: "빈칸 추론", "글의 순서 배열") → 위 이름.
# 분류 전에 Claude에게 주는 힌트이자, 답에 유형이 없을 때의 대략값.
_TYPE_HINTS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"목적"), "글의 목적"),
    (re.compile(r"심경|분위기"), "심경 · 분위기"),
    (re.compile(r"함축|밑줄 친 .*의미"), "함축 의미"),
    (re.compile(r"주장"), "주장"),
    (re.compile(r"요지"), "요지"),
    (re.compile(r"요약"), "요약문 완성"),
    (re.compile(r"주제"), "주제"),
    (re.compile(r"제목"), "제목"),
    (re.compile(r"도표|안내문|실용"), "도표 · 실용문"),
    (re.compile(r"일치"), "내용 일치 · 불일치"),
    (re.compile(r"어법"), "어법"),
    (re.compile(r"어휘|낱말"), "어휘"),
    (re.compile(r"빈칸"), "빈칸 추론"),
    (re.compile(r"무관"), "무관한 문장"),
    (re.compile(r"순서"), "글의 순서"),
    (re.compile(r"삽입|주어진 문장"), "문장 삽입"),
    (re.compile(r"장문"), "장문 독해"),
    (re.compile(r"서술|영작|배열"), "서술형"),
]


def type_hint(text: str) -> str:
    """'빈칸 추론(어구)' 같은 원래 유형 글 → TYPES의 이름 (모르면 '기타')."""
    t = " ".join((text or "").split())
    for pat, name in _TYPE_HINTS:
        if pat.search(t):
            return name
    return "기타"


def clean_type(name: str) -> str | None:
    """Claude가 준 유형 이름 → TYPES의 이름 (띄어쓰기 · 가운뎃점 차이는 봐줌, 모르면 None)."""
    key = re.sub(r"[\s·・/,]", "", name or "")
    for t in TYPES:
        if re.sub(r"[\s·・/,]", "", t) == key:
            return t
    return None


def clean_grammar(names: Iterable[str]) -> list[str]:
    """어법 영역 이름 목록 → GRAMMAR에 있는 것만, 순서 · 중복 정리."""
    want = {re.sub(r"[\s·・/]", "", g): g for g in GRAMMAR}
    out: list[str] = []
    for n in names or []:
        g = want.get(re.sub(r"[\s·・/]", "", str(n)))
        if g and g not in out:
            out.append(g)
    return out


_YM = re.compile(r"(20\d\d)\s*[.\-/년]\s*(\d{1,2})")


def parse_ym(text: str) -> str:
    """'2025.09 고2' · '2025년 6월' → '2025-09'. 연도만 있으면 그해 1월, 없으면 ''."""
    t = text or ""
    m = _YM.search(t)
    if m and 1 <= int(m.group(2)) <= 12:
        return f"{m.group(1)}-{int(m.group(2)):02d}"
    m = re.search(r"(20\d\d)", t)
    return f"{m.group(1)}-01" if m else ""


@dataclass
class Item:
    qtype: str
    grammar: list[str] = field(default_factory=list)
    kind: str = "mock"           # mock · school
    group: str = ""              # 학교 · 학년 이름 (선생님이 붙임, 모의고사는 보통 비움)
    ym: str = ""                 # 시험 연월 'YYYY-MM'
    form: str = "객관식"


def weight(ym: str, today: dt.date | None = None, half_life: float = HALF_LIFE) -> float:
    if not ym:
        return 1.0
    try:
        y, m = (int(x) for x in ym.split("-")[:2])
    except ValueError:
        return 1.0
    today = today or dt.date.today()
    years = max(0.0, (today.year - y) + (today.month - m) / 12.0)
    return 0.5 ** (years / half_life)


@dataclass
class Row:
    name: str
    count: int
    weight: float
    share: float                 # 0~1


@dataclass
class Stats:
    items: int
    types: list[Row]
    grammar: list[Row]
    grammar_items: int           # 어법 영역이 하나라도 있는 문항 수


def stats(items: Iterable[Item], today: dt.date | None = None) -> Stats:
    items = list(items)
    tc: dict[str, list[float]] = {}
    gc: dict[str, list[float]] = {}
    g_items = 0
    for it in items:
        w = weight(it.ym, today)
        tc.setdefault(it.qtype, []).append(w)
        if it.grammar:
            g_items += 1
        for g in it.grammar:
            gc.setdefault(g, []).append(w)

    def rows(c: dict[str, list[float]]) -> list[Row]:
        total = sum(sum(v) for v in c.values()) or 1.0
        out = [Row(k, len(v), round(sum(v), 3), sum(v) / total) for k, v in c.items()]
        return sorted(out, key=lambda r: (-r.weight, -r.count, r.name))

    return Stats(len(items), rows(tc), rows(gc), g_items)


def allocate(shares: dict[str, float], n: int) -> dict[str, int]:
    """n문항을 비율대로 (큰 나머지 방식) — 합이 정확히 n. 비율이 0인 것은 0."""
    shares = {k: v for k, v in shares.items() if v > 0}
    total = sum(shares.values())
    if n <= 0 or total <= 0:
        return {}
    raw = {k: n * v / total for k, v in shares.items()}
    out = {k: int(x) for k, x in raw.items()}
    left = n - sum(out.values())
    for k in sorted(raw, key=lambda k: (-(raw[k] - out[k]), -shares[k], k))[:left]:
        out[k] += 1
    return {k: v for k, v in out.items() if v > 0}


def fill(shares: dict[str, float], caps: dict[str, int], n: int) -> dict[str, int]:
    """비율대로 나누되 유형마다 caps(쓸 수 있는 지문 수)를 넘지 않게 — 넘친 몫은 남은 유형에 비율대로 다시."""
    out: dict[str, int] = {}
    live = {k: v for k, v in shares.items() if caps.get(k, 0) > 0 and v > 0}
    left = n
    while left > 0 and live:
        part = allocate(live, left)
        moved = False
        for k, x in part.items():
            room = caps[k] - out.get(k, 0)
            take = min(x, room)
            if take:
                out[k] = out.get(k, 0) + take
                left -= take
                moved = True
            if out.get(k, 0) >= caps[k]:
                live.pop(k, None)
        if not moved:
            break
    return {k: v for k, v in out.items() if v > 0}


def practicable(st: Stats) -> dict[str, float]:
    """연습 숙제로 낼 수 있는 유형만 남긴 비율 (생성기가 있는 유형)."""
    return {r.name: r.weight for r in st.types if TYPES.get(r.name)}


def grammar_score(passage, shares: dict[str, float]) -> float:
    """지문의 어법 포인트가 자주 나오는 어법 영역을 얼마나 담았나 — 어법 문항을 낼 지문 고르기."""
    s = 0.0
    for pt in [*passage.points, *passage.variants.extra_points]:
        if pt.kind == "어법":
            tags, _ = point_tags(pt)
            s += sum(shares.get(t, 0.0) for t in tags)
    return s


@dataclass
class Pick:
    qtype: str
    gen: str                     # 생성기 ID (mc는 'mc:제목'처럼)
    passage: object              # model.Passage
    want: int = 1


def plan(st: Stats, passages: list, n: int, seed: int = 1, can=None) -> tuple[list[Pick], list[str]]:
    """→ (고른 것, 안내). passages = model.Passage 목록, can(passage, gen) → 이 지문으로 그 문항을 만들 수 있나.

    유형마다 배정된 문항 수만큼 서로 다른 지문에서 하나씩. 지문이 모자란 유형의 몫은 다른 유형에 비율대로 넘기고
    안내에 적는다 (fill)."""
    picks, notes = plan_shares(practicable(st), {r.name: r.share for r in st.grammar}, passages, n, seed, can)
    rest = [r.name for r in st.types if not TYPES.get(r.name) and r.share >= 0.05]
    if rest:
        notes.append("온라인 연습으로 못 내는 유형: " + " · ".join(rest) + " — 수업 · PDF 자료로")
    return picks, notes


def plan_shares(shares: dict[str, float], gshare: dict[str, float], passages: list, n: int, seed: int = 1,
                can=None, *, types: dict[str, tuple[str, ...]] | None = None,
                avoid: set[str] | None = None) -> tuple[list[Pick], list[str]]:
    """plan의 본체 — shares(유형 → 무게)대로. types: 유형 → 생성기 (기본 TYPES, PDF는 PRINT_TYPES),
    avoid: 이미 푼 지문 ref — 다른 지문이 모자랄 때만 쓴다."""
    types = types or TYPES
    avoid = avoid or set()
    rng = random.Random(f"trends:{seed}")
    notes: list[str] = []
    shares = {k: v for k, v in shares.items() if types.get(k) and v > 0}
    cands: dict[str, list[tuple[int, float, float, object, str]]] = {}
    for qtype in shares:
        cs = []
        for p in passages:
            for gen in types[qtype]:
                if can is None or can(p, gen):
                    score = grammar_score(p, gshare) if qtype == "어법" else 0.0
                    cs.append((int(getattr(p, "ref", "") in avoid), score, rng.random(), p, gen))
                    break
        cs.sort(key=lambda c: (c[0], -c[1], c[2]))
        cands[qtype] = cs
    want = allocate(shares, n)                 # 무게 그대로의 몫
    alloc = fill(shares, {k: len(v) for k, v in cands.items()}, n)    # 지문이 모자란 몫은 다른 유형으로
    for qtype, k in sorted(want.items(), key=lambda x: -x[1]):
        have = len(cands.get(qtype, []))
        if have < k:
            notes.append(f"{qtype}: 경향대로면 {k}문항인데 쓸 수 있는 지문이 {have}개뿐이에요 — "
                         f"모자란 만큼 다른 유형으로 채웠어요 (지문 데이터에 {qtype} 변형 자료를 더하면 늘어요)")
    picks: list[Pick] = []
    for qtype, k in sorted(alloc.items(), key=lambda x: -x[1]):
        picks += [Pick(qtype, gen, p) for _, _, _, p, gen in cands[qtype][:k]]
    if len(picks) < n:
        notes.append(f"{n}문항을 내려 했지만 지금 지문으로는 {len(picks)}문항까지만 만들 수 있어요")
    if any(getattr(pk.passage, "ref", "") in avoid for pk in picks):
        notes.append("이미 푼 지문도 섞였어요 (안 푼 지문이 모자라서)")
    return picks, notes


# ---------------------------------------------------------------------------
# 학생별 보충 (기출 경향 × 이 학생의 정답률)
# ---------------------------------------------------------------------------
# 종이 자료(PDF)는 서술형도 낼 수 있다 — 온라인 숙제(TYPES)와 다른 점은 이것뿐
PRINT_TYPES: dict[str, tuple[str, ...]] = {**TYPES, "서술형": ("grammar-fix", "arrange")}
MIN_COUNT = 2            # report.MIN_COUNT와 같게 — 이보다 적게 푼 유형은 정답률을 쓰지 않는다

_GEN_TYPE = {"grammar": "어법", "grammar-abc": "어법", "vocab": "어휘", "vocab-abc": "어휘", "order": "글의 순서",
             "insert": "문장 삽입", "blank": "빈칸 추론", "summary": "요약문 완성", "irrelevant": "무관한 문장",
             "grammar-fix": "서술형", "arrange": "서술형"}


def gen_type(key: str, label: str = "") -> str:
    """리포트의 유형 줄(생성기 ID · 이름) → 기출 경향의 유형 이름. mc는 이름(주제 · 제목 …)으로."""
    return _GEN_TYPE.get(key) or type_hint(label)


@dataclass
class Priority:
    name: str
    trend: float                 # 기출 비율 (0~1, 경향이 없으면 0)
    rate: float | None           # 이 학생 정답률 (푼 문항이 MIN_COUNT보다 적으면 None)
    total: int
    weight: float                # 우선순위 = (기출 비율 또는 1) × (2 − 정답률)


def personal(st: Stats, by_type: list, by_tag: list, types: dict[str, tuple[str, ...]] | None = None
             ) -> tuple[dict[str, float], dict[str, float], list[Priority]]:
    """→ (유형 무게, 어법 영역 무게, 설명 줄). 설명할 수 있게 단순하게:

        우선순위 = 기출 비율 × (2 − 이 학생 정답률)   — 자주 나오고 약한 유형이 크게.
        정답률은 그 유형을 MIN_COUNT문항 이상 풀었을 때만 (아니면 × 1).
        기출 경향이 비어 있으면 기출 비율 대신 1 (이 학생이 푼 유형끼리 약한 순서)."""
    types = types or PRINT_TYPES
    c: dict[str, list[float]] = {}
    for r in by_type:
        t = gen_type(r.key, r.label)
        cur = c.setdefault(t, [0.0, 0])
        cur[0] += r.correct
        cur[1] += r.total
    trend = {r.name: r.share for r in st.types}
    names = [t for t in (trend if trend else c) if types.get(t)]
    rows: list[Priority] = []
    for t in names:
        got = c.get(t)
        rate = got[0] / got[1] if got and got[1] >= MIN_COUNT else None
        base = trend.get(t, 0.0) if trend else 1.0
        rows.append(Priority(t, trend.get(t, 0.0), rate, int(got[1]) if got else 0,
                             round(base * (2 - (rate if rate is not None else 1.0)), 4)))
    rows.sort(key=lambda r: (-r.weight, r.name))
    tag_rate = {r.label: r.rate for r in by_tag if r.total >= MIN_COUNT}
    gbase = {r.name: r.share for r in st.grammar} or {g: 1.0 for g in tag_rate}
    gshare = {g: w * (2 - tag_rate.get(g, 1.0)) for g, w in gbase.items()}
    return {r.name: r.weight for r in rows if r.weight > 0}, gshare, rows
