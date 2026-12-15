"""단어 시험 (2.0.0.dev59, 선생님 2026-12-15: 만들기 → 단어는 워드마스터 수능 2000으로 고정, DAY만 고르면 학생 폰으로).

    make(client, model, pool, days, seed, progress, got)   DAY 단어 → 검사를 통과한 문항(Question) 목록

문항 형식 = 상우 단어 시험지(2026-11-21, 프로젝트 문서 'tutorkit-단어시험지-형식')
  blank   빈칸에 들어갈 말로 가장 적절한 것 — 한 문장, 같은 품사 · 같은 꼴 단어 5개, 정답 = DAY 단어(활용형 가능)
  syn     밑줄 친 부분과 의미가 가장 가까운 것 — 밑줄 = DAY 단어, 선지 = 단어 또는 짧은 구
  odd     빈칸에 들어갈 말로 가장 어색한 것 — 맞는 선지 4 + 어색한 선지 1(정답 = DAY 단어)
  common  두 문장의 빈칸에 공통으로 들어갈 말 — 같은 다의어(정답 = DAY 단어)
  30문항 = 12 · 8 · 4 · 6. 정답 번호는 서버가 ①~⑤ 고르게(30문항이면 각 6) · 세 번 연속 같지 않게.

선생님이 미리보기 없이 바로 보내기로 정했으니(2026-12-15) 서버 검사가 마지막 관문이다 — 느슨하게 만들지 않는다.
  * 형식: 빈칸 · 밑줄 개수, 선지 5개 · 겹침 없음, 정답 = 선지 중 하나, 문장 길이
  * 정답 · 밑줄 단어가 고른 DAY의 단어(활용형 포함)인지, 한 시험에서 같은 단어를 두 번 묻지 않는지
  * 빈칸 · 공통 빈칸의 선지는 5개 중 3개 이상이 고른 DAY 단어 (상우 시험지는 전체 85%)
  * 다시 풀기: 같은 모델이 정답을 모른 채 풀어 보고, 고른 번호가 다르거나 '정답이 둘'이라고 하면
    그 문항을 고쳐 쓰게 한다
  통과하지 못한 문항은 빼고, 빈 자리는 아직 안 쓴 DAY 단어로 한 번 더 채운다(같은 검사).
  그래도 MAX_MISSING개보다 많이 비거나 한 유형이 절반 아래면 보내지 않는다 — shortfall()을 부르는 쪽이 오류로.

통과 기준(선생님 2026-12-15): 틀린 개수가 PASS_WRONG개를 넘으면 '통과 못 함' — 세트의 pass_wrong에 적어 둔다.
"""

from __future__ import annotations

import json
import random
import re
from collections import Counter
from dataclasses import dataclass, field

from ..variants.model import CIRCLED, Paragraph, Question, Run, Solution, question_id
from . import claude as C

MARK = "TUTORKIT-WORDTEST"
KINDS = ("blank", "syn", "odd", "common")
COUNTS = {"blank": 12, "syn": 8, "odd": 4, "common": 6}
PREFIX = {"blank": "b", "syn": "s", "odd": "o", "common": "c"}
STEM = {"blank": "빈칸에 들어갈 말로 가장 적절한 것은?",
        "syn": "밑줄 친 부분과 의미가 가장 가까운 것은?",
        "odd": "빈칸에 들어갈 말로 가장 어색한 것은?",
        "common": "두 문장의 빈칸에 공통으로 들어갈 말로 가장 적절한 것은?"}
LABEL = {"blank": "어휘 · 빈칸", "syn": "어휘 · 밑줄 의미", "odd": "어휘 · 어색한 것", "common": "어휘 · 공통 빈칸"}
CHUNK = 15
FIX_ROUNDS = 2
MAX_MISSING = 6                                  # 이만큼까지 빠져도 보냄 — 30문항이면 최소 24 (선생님 2026-12-15)
MIN_OK = sum(COUNTS.values()) - MAX_MISSING
PASS_WRONG = 6                                   # 이만큼까지 틀리면 통과, 넘으면 '통과 못 함' (선생님 2026-12-15)
MAX_DAYS = 10
EST_Q = C.extend_est({"claude-haiku-5-5": 0.0004, "claude-sonnet-5-5": 0.006, "claude-opus-5-5": 0.012})

BL = re.compile(r"_{3,}")
UL = re.compile(r"\[\[([^\[\]]{1,40})\]\]")
OPT_OK = re.compile(r"^[A-Za-z][A-Za-z' -]{0,38}[A-Za-z]$|^[A-Za-z]$")

SYSTEM = f"""{MARK}
당신은 한국 고등학생의 수능 영어 어휘 시험 문항을 씁니다. 단어장은 워드마스터 수능 2000이고,
선생님이 고른 DAY의 단어로만 냅니다. 학생은 휴대폰으로 풀고 서버가 채점합니다.

문항 유형 (선생님이 쓰는 단어 시험지 형식)
- blank: 발문 "{STEM['blank']}" — 영어 문장 하나에 빈칸(___) 하나. 정답은 target 단어(문장에 맞게 활용해도 됨).
  선지 5개는 모두 같은 품사 · 같은 꼴(정답이 과거형이면 모두 과거형)이고, 그중 4개 이상은 [이번 DAY 단어]에서.
  오답은 넣으면 뜻이 분명히 어긋나야 합니다.
- syn: 발문 "{STEM['syn']}" — 문장 속 target 단어(활용형 가능)를 [[ ]]로 감쌉니다(한 곳만).
  정답은 그 문맥에서 뜻이 같은 다른 단어 또는 짧은 구(예: deeply moved). 오답 4개는 문맥상 뜻이 분명히 다르고,
  되도록 [이번 DAY 단어]에서. target 단어 자체나 그 활용형은 선지에 넣지 않습니다.
- odd: 발문 "{STEM['odd']}" — 문장 하나에 빈칸 하나. 선지 5개 중 4개는 넣으면 자연스럽고, target 하나만 어색합니다
  (정답 = target). 자연스러운 4개는 목록 밖 단어여도 됩니다.
- common: 발문 "{STEM['common']}" — 영어 문장 두 개에 빈칸이 하나씩. 같은 단어(같은 꼴)가 두 문장에서 서로 다른
  뜻으로 쓰입니다(다의어). target은 [남은 단어]에서 다의어를 골라 적고, 선지 5개는 같은 품사 · 같은 꼴,
  4개 이상은 [이번 DAY 단어]에서. 오답은 두 문장 중 적어도 하나에 분명히 안 맞아야 합니다.

공통 규칙
- 문장은 자연스러운 영어, 8~22단어, 수능 · 모의고사 지문 같은 내용(학교 · 과학 · 사회 · 일상).
  실제 사람 이름 · 회사 · 유명인은 쓰지 않습니다.
- 정답은 하나만입니다. 다른 선지를 넣어도 말이 되면 안 됩니다(odd는 어색한 선지가 하나만).
- 선지는 영어 단어 또는 짧은 구(1~3단어)만, 서로 겹치지 않게, 번호 없이.
- answer에는 정답 선지를 그대로(선지에 있는 글자 그대로) 적습니다.
- why: 한국어 한 줄 — 정답 단어의 뜻과 정답인 까닭(예: "abandon 버리다 — 계획을 '포기하다'").
- target 단어로 쓰기 어려우면 [남은 단어]에서 다른 단어를 골라 target에 적어도 됩니다(같은 단어 두 번 금지).

답은 JSON 하나만:
{{"items": [
 {{"key": "b1", "type": "blank", "target": "abandon", "sentence": "… ___ …", "options": ["…", "…", "…", "…", "…"],
   "answer": "abandoned", "why": "…"}},
 {{"key": "s1", "type": "syn", "target": "…", "sentence": "… [[word]] …", "options": [5개], "answer": "…", "why": "…"}},
 {{"key": "o1", "type": "odd", "target": "…", "sentence": "… ___ …", "options": [5개], "answer": "…", "why": "…"}},
 {{"key": "c1", "type": "common", "target": "…", "sentences": ["… ___ …", "… ___ …"], "options": [5개],
   "answer": "…", "why": "…"}}]}}
"""

CHECK = f"""{MARK}-CHECK
당신은 수능 영어 어휘 문항을 푸는 학생입니다. 문항마다 가장 알맞은 선지 번호(1~5)를 하나 고릅니다
("어색한 것"을 묻는 문항은 어색한 선지). 정답이 둘 이상으로 보이거나 하나도 없으면 doubt에 짧게 적습니다.
답은 JSON 하나만: {{"answers": [{{"key": "b1", "pick": 3, "doubt": ""}}, …]}}
"""

IRREGULAR = {
    "seek": {"sought"}, "withdraw": {"withdrew", "withdrawn"}, "strike": {"struck", "stricken"},
    "sink": {"sank", "sunk"}, "swear": {"swore", "sworn"}, "weep": {"wept"}, "flee": {"fled"},
    "lay": {"laid"}, "forbid": {"forbade", "forbidden"}, "foretell": {"foretold"}, "mislead": {"misled"},
    "undergo": {"underwent", "undergone"}, "overtake": {"overtook", "overtaken"}, "overcome": {"overcame"},
    "withstand": {"withstood"}, "undertake": {"undertook", "undertaken"}, "arise": {"arose", "arisen"},
    "grind": {"ground"}, "sweep": {"swept"}, "creep": {"crept"}, "fling": {"flung"}, "cling": {"clung"},
    "tread": {"trod", "trodden"}, "leap": {"leapt"}, "ride": {"rode", "ridden"}, "blow": {"blew", "blown"},
    "swing": {"swung"}, "stink": {"stank", "stunk"}, "weave": {"wove", "woven"}, "string": {"strung"},
    "shrink": {"shrank", "shrunk"}, "seize": {"seized"}, "spread": {"spread"}, "shed": {"shed"},
    "burst": {"burst"}, "cast": {"cast"}, "bid": {"bid"}, "bet": {"bet"}, "thrust": {"thrust"},
    "bear": {"bore", "borne"}, "deal": {"dealt"}, "mean": {"meant"}, "buy": {"bought"}, "lead": {"led"},
    "feed": {"fed"}, "hold": {"held"}, "keep": {"kept"}, "lose": {"lost"}, "build": {"built"},
    "dwell": {"dwelt", "dwelled"}, "spill": {"spilt", "spilled"}, "rid": {"rid"}, "split": {"split"},
}


class WordTestError(ValueError):
    """화면에 보여 줄 한국어."""


@dataclass
class Got:
    questions: list[Question] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)       # (문항 key, 까닭)
    usage: dict = field(default_factory=dict)
    usd: float = 0.0
    calls: int = 0
    pool_share: float = 0.0


# ---------------------------------------------------------------------------
# 낱말 꼴
# ---------------------------------------------------------------------------
def forms(word: str) -> set[str]:
    """DAY 단어 → 시험 문장에 나올 수 있는 꼴(소문자). 규칙 활용 + 자주 쓰는 불규칙."""
    w = word.lower().strip()
    out = {w}
    if not w:
        return out
    if " " in w or "-" in w:
        return out | {w + "s"}
    out |= {w + "s", w + "es", w + "ed", w + "d", w + "ing", w + "er", w + "est", w + "ly", w + "r", w + "st"}
    if w.endswith("e"):
        out |= {w[:-1] + "ing", w[:-1] + "y"}
    if w.endswith("ie"):
        out |= {w[:-2] + "ying"}
    if len(w) > 2 and w.endswith("y") and w[-2] not in "aeiou":
        out |= {w[:-1] + s for s in ("ies", "ied", "ier", "iest", "ily", "iness")}
    if re.search(r"(?:^|[^aeiou])[aeiou][bdfgklmnprtvz]$", w):
        out |= {w + w[-1] + s for s in ("ed", "ing", "er", "est")}
    if w.endswith("ic"):
        out |= {w + "ally", w + "al"}
    if w.endswith("le"):
        out |= {w[:-1] + "y"}
    if w.endswith("c"):
        out |= {w + "ked", w + "king"}
    out |= IRREGULAR.get(w, set())
    return out


def form_index(words: list[str]) -> dict[str, str]:
    """꼴 → DAY 단어 (짧은 단어의 꼴이 긴 단어와 겹치면 단어 자체를 먼저)."""
    idx: dict[str, str] = {}
    for w in sorted(words, key=len, reverse=True):
        for f in forms(w):
            idx.setdefault(f, w)
    for w in words:
        idx[w.lower()] = w
    return idx


def _norm(s: str) -> str:
    return " ".join(str(s or "").split())


# ---------------------------------------------------------------------------
# 검사
# ---------------------------------------------------------------------------
def verify(kind: str, it: dict, idx: dict[str, str], used: set[str]) -> list[str]:
    """한 문항 → 걸린 까닭 목록(빈 목록이면 통과). idx = 고른 DAY의 꼴 → 단어."""
    errs: list[str] = []
    if it.get("type") != kind:
        errs.append(f"type이 {kind}가 아님")
    target = _norm(it.get("target")).lower()
    if target not in {w.lower() for w in idx.values()}:
        errs.append(f"target '{target}'이 고른 DAY 단어가 아님")
    elif target in used:
        errs.append(f"target '{target}'을 다른 문항에서 이미 씀")
    opts = it.get("options")
    if not isinstance(opts, list) or len(opts) != 5:
        return errs + ["선지는 5개"]
    opts = [_norm(o) for o in opts]
    if len({o.lower() for o in opts}) != 5:
        errs.append("선지끼리 겹침")
    bad = [o for o in opts if not OPT_OK.match(o) or len(o.split()) > 3]
    if bad:
        errs.append(f"선지는 영어 단어 · 짧은 구만 ({', '.join(bad[:2])})")
    ans = _norm(it.get("answer"))
    if ans.lower() not in [o.lower() for o in opts]:
        errs.append("answer가 선지에 없음")
    tforms = forms(target)
    texts = it.get("sentences") if kind == "common" else [it.get("sentence")]
    if not isinstance(texts, list) or len(texts) != (2 if kind == "common" else 1) or \
            not all(isinstance(t, str) and t.strip() for t in texts):
        return errs + ["문장 수가 맞지 않음 (common은 sentences 2개, 나머지는 sentence 1개)"]
    for t in texts:
        n = len(re.sub(r"\[\[|\]\]", "", BL.sub("x", t)).split())
        if not 6 <= n <= 30:
            errs.append(f"문장 길이 {n}단어 (8~22단어로)")
    if kind == "syn":
        if BL.search(texts[0]) or len(UL.findall(texts[0])) != 1:
            errs.append("밑줄 [[ ]] 한 곳만, 빈칸 없이")
        elif UL.search(texts[0]).group(1).strip().lower() not in tforms:
            errs.append("밑줄 친 단어가 target(활용형)과 다름")
        if any(o.lower() in tforms for o in opts):
            errs.append("선지에 target 단어가 있음")
    else:
        for t in texts:
            if len(BL.findall(t)) != 1 or UL.search(t):
                errs.append("문장마다 빈칸 ___ 한 곳, 밑줄 없이")
                break
        if ans.lower() not in tforms:
            errs.append("정답이 target 단어(활용형)가 아님")
    if kind in ("blank", "common"):
        inpool = sum(o.lower() in idx for o in opts)
        if inpool < 3:
            errs.append(f"선지 중 DAY 단어가 {inpool}개 (3개 이상)")
    why = _norm(it.get("why"))
    if not re.search(r"[가-힣]", why):
        errs.append("why는 한국어 한 줄")
    return errs


# ---------------------------------------------------------------------------
# 묻기
# ---------------------------------------------------------------------------
def _parse(text: str, list_key: str) -> list[dict]:
    t = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if m:
        t = m.group(1)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise WordTestError("AI의 답에서 JSON을 찾지 못했어요")
    try:
        obj = C.loads_lenient(t[a:b + 1])
    except ValueError as e:
        raise WordTestError(f"AI의 답을 읽지 못했어요 ({e})") from e
    xs = obj.get(list_key) if isinstance(obj, dict) else None
    if not isinstance(xs, list):
        raise WordTestError(f"답에 {list_key} 목록이 없어요")
    return [x for x in xs if isinstance(x, dict)]


def _ask(client, model: str, system: str, user: str, got: Got, max_tokens: int = 16000) -> str:
    text, usage, _stop = client.message(model=model, system=[{"type": "text", "text": system,
                                                               "cache_control": {"type": "ephemeral"}}],
                                        messages=[{"role": "user", "content": [{"type": "text", "text": user}]}],
                                        max_tokens=max_tokens)
    got.calls += 1
    C.add_usage(got.usage, usage)
    got.usd = round(got.usd + C.cost_usd(model, usage), 4)
    return text


def _pool_text(pool: list[tuple[int, str]]) -> str:
    by: dict[int, list[str]] = {}
    for d, w in pool:
        by.setdefault(d, []).append(w)
    return "\n".join(f"DAY {d}: " + ", ".join(ws) for d, ws in sorted(by.items()))


def task_text(todo: list[tuple[str, str, str]], pool: list[tuple[int, str]], free: list[str],
              fixes: dict[str, str] | None = None) -> str:
    lines = [f"[이번 DAY 단어] ({len(pool)}개 — 선지는 주로 여기서)", _pool_text(pool), "", "[쓸 문항]"]
    for key, kind, target in todo:
        lines.append(f"- {key} {kind} target={target or '?(남은 단어에서 다의어)'}"
                     + (f"  ← 고칠 점: {fixes[key]}" if fixes and key in fixes else ""))
    lines += ["", "[남은 단어] (target을 바꾸거나 common을 고를 때만)", ", ".join(free) or "(없음)"]
    return "\n".join(lines)


def plan_answers(n: int, seed: int) -> list[int]:
    """정답 자리(0~4): 고르게(30이면 각 6), 세 번 연속 같지 않게."""
    rng = random.Random(f"{seed}:wordtest")
    base = [i % 5 for i in range(n)]
    for _ in range(500):
        rng.shuffle(base)
        if all(not (base[i] == base[i + 1] == base[i + 2]) for i in range(n - 2)):
            return base
    return base


def _place(opts: list[str], ans: str, at: int) -> tuple[list[str], int]:
    i = [o.lower() for o in opts].index(ans.lower())
    rest = opts[:i] + opts[i + 1:]
    return rest[:at] + [opts[i]] + rest[at:], at


def _split(text: str, mark: re.Pattern) -> tuple[str, str, str]:
    m = mark.search(text)
    inner = m.group(1).strip() if m.groups() else ""
    return text[:m.start()], inner, text[m.end():]


def to_question(kind: str, it: dict, at: int, source: str, day_of: dict[str, int], model: str) -> Question:
    opts, ans = _place([_norm(o) for o in it["options"]], _norm(it["answer"]), at)
    if kind == "syn":
        a, inner, b = _split(_norm(it["sentence"]), UL)
        body = [Paragraph(runs=[Run(kind="text", text=a), Run(kind="ul", text=inner), Run(kind="text", text=b)])]
    else:
        texts = it["sentences"] if kind == "common" else [it["sentence"]]
        body = []
        for t in texts:
            a, _, b = _split(_norm(t), BL)
            body.append(Paragraph(runs=[Run(kind="text", text=a), Run(kind="blank"), Run(kind="text", text=b)]))
    target = _norm(it["target"]).lower()
    q = Question(vtype="wordtest", type_label=LABEL[kind], stem=STEM[kind], body=body, choices=opts, answer=ans,
                 solution=Solution(answer_text=f"{CIRCLED[ans]} {opts[ans]}", lines=[_norm(it["why"])[:200]]),
                 source=source, license="restricted",
                 meta={"generator": "wordtest", "kind": kind, "target": target, "day": day_of.get(target, 0),
                       "model": model})
    q.qid = question_id(q)
    return q


def _check_text(items: list[tuple[str, str, dict, list[str]]]) -> str:
    out = []
    for key, kind, it, opts in items:
        texts = it["sentences"] if kind == "common" else [it["sentence"]]
        body = " / ".join(UL.sub(lambda m: f"<u>{m.group(1)}</u>", t) for t in texts)
        out.append(f"[{key}] {STEM[kind]}\n{body}\n" + "  ".join(f"{i + 1}) {o}" for i, o in enumerate(opts)))
    return "\n\n".join(out)


# ---------------------------------------------------------------------------
# 만들기
# ---------------------------------------------------------------------------
def make(client, model: str, pool: list[tuple[int, str]], days: tuple[int, int], seed: int,
         progress=lambda m: None, got: Got | None = None, counts: dict[str, int] | None = None) -> Got:
    """pool = [(DAY, 단어)…] (고른 DAY 범위). → Got(questions = 검사 · 다시 풀기를 통과한 문항, 유형 순서대로).

    ① 모두 쓰기 → 검사에 걸린 문항 고쳐 쓰기(FIX_ROUNDS번) → 다시 풀기(흔들리면 고쳐 쓰기, FIX_ROUNDS번)
    ② 빈 자리 다시 채우기 — 아직 target으로 쓰지 않은 DAY 단어로 새로 한 번(고쳐 쓰기 · 다시 풀기는 1번씩).
    보낼지(빈 자리 · 유형별 수)는 부르는 쪽이 shortfall()로 정한다."""
    got = got if got is not None else Got()
    counts = counts or COUNTS
    words = [w for _, w in pool]
    if len(set(w.lower() for w in words)) < sum(counts.values()):
        raise WordTestError(f"고른 DAY의 단어가 {len(words)}개라 {sum(counts.values())}문항을 낼 수 없어요 "
                            "— DAY를 늘려 주세요")
    idx = form_index(words)
    day_of = {w.lower(): d for d, w in pool}
    rng = random.Random(f"{seed}:targets")
    order = list(dict.fromkeys(w.lower() for w in words))
    rng.shuffle(order)
    kind_of: dict[str, str] = {}                               # 문항 key → 유형 (key 순서 = 유형 순서)
    target_of: dict[str, str] = {}                             # 서버가 정한 target ('' = common, AI가 고름)
    k = 0
    for kind in KINDS:
        for n in range(1, counts.get(kind, 0) + 1):
            key = f"{PREFIX[kind]}{n}"
            kind_of[key] = kind
            target_of[key] = order[k] if kind != "common" else ""
            k += kind != "common"
    keys = list(kind_of)
    done: dict[str, dict] = {}
    fixes: dict[str, str] = {}
    used: set[str] = set()
    checked: set[str] = set()
    retired: set[str] = set()                                  # 빈 자리를 채우며 내려놓은 target
    source = f"워드마스터 수능 2000 DAY {days[0]}" + (f"~{days[1]}" if days[1] != days[0] else "")

    def free_words() -> list[str]:
        taken = used | {t for t in target_of.values() if t} | retired
        return [w for w in order if w not in taken][:160]

    def write_round(todo: list[str], label: str) -> None:
        for start in range(0, len(todo), CHUNK):
            part = todo[start:start + CHUNK]
            progress(f"{label} {min(start + CHUNK, len(todo))}/{len(todo)}")
            task = task_text([(k_, kind_of[k_], target_of[k_]) for k_ in part], pool, free_words(), fixes)
            try:
                items = _parse(_ask(client, model, SYSTEM, task, got), "items")
            except WordTestError as e:
                for key in part:
                    fixes[key] = str(e)
                continue
            by_key = {_norm(x.get("key")): x for x in items}
            for key in part:
                it = by_key.get(key)
                if it is None:
                    fixes[key] = "답에 이 문항이 없어요"
                    continue
                errs = verify(kind_of[key], it, idx, used)
                if errs:
                    fixes[key] = " / ".join(errs)
                    continue
                done[key] = it
                used.add(_norm(it["target"]).lower())
                fixes.pop(key, None)

    def drop(key: str, why: str) -> None:
        used.discard(_norm(done.pop(key)["target"]).lower())
        fixes[key] = why

    def ask_check(pending: list[str], shown: dict[str, tuple[list[str], int]]) -> dict[str, dict] | None:
        text = _check_text([(k_, kind_of[k_], done[k_], shown[k_][0]) for k_ in pending])
        for attempt in range(2):                               # 답이 깨지면 한 번 더 묻는다
            try:
                return {_norm(x.get("key")): x for x in _parse(_ask(client, model, CHECK, text, got, max_tokens=8000),
                                                               "answers")}
            except WordTestError:
                if attempt:
                    return None
        return None

    def check_rounds(scope: list[str], phase: int, rounds: int) -> None:
        """다시 풀기 — 정답을 모른 채 풀게 해서, 고른 번호가 다르거나 '정답이 둘'이라 하면 고쳐 쓰게(rounds번).
        끝까지 흔들리거나 확인하지 못한 문항은 뺀다(보내지 않는다)."""
        for rnd in range(rounds + 1):
            pending = [k_ for k_ in scope if k_ in done and k_ not in checked]
            if not pending:
                break
            shown: dict[str, tuple[list[str], int]] = {}
            for key in pending:
                perm = [_norm(o) for o in done[key]["options"]]
                random.Random(f"{seed}:{key}:{phase}:{rnd}").shuffle(perm)
                shown[key] = (perm, [o.lower() for o in perm].index(_norm(done[key]["answer"]).lower()))
            progress(f"다시 풀어 확인하는 중 {len(pending)}문항" + ("" if rnd == 0 else f" ({rnd})"))
            picks = ask_check(pending, shown)
            if picks is None:
                if phase == 0:
                    raise WordTestError("다시 풀기 답을 읽지 못했어요 — 다시 만들어 주세요")
                break                                          # 빈 자리 채우기는 확인 못 한 채로 두면 빠진다
            wrong = []
            for key in pending:
                p = picks.get(key) or {}
                try:
                    pick = int(p.get("pick")) - 1
                except (TypeError, ValueError):
                    pick = -1
                doubt = _norm(p.get("doubt"))
                if pick == shown[key][1] and not doubt:
                    checked.add(key)
                    continue
                mark = CIRCLED[pick] if 0 <= pick < 5 else "답 없음"
                why = f"정답을 모른 채 다시 풀었더니 {mark}을 골랐어요" + (f" — {doubt}" if doubt else "")
                wrong.append(key)
                drop(key, why + " · 정답이 하나만 되게 고쳐 주세요")
            if wrong and rnd < rounds:
                write_round(wrong, f"정답이 흔들린 문항 고치는 중 ({rnd + 1})")
        for key in [k_ for k_ in scope if k_ in done and k_ not in checked]:
            drop(key, "다시 풀기 확인을 못 했어요")

    # ① 모두 쓰기 · 고쳐 쓰기 · 다시 풀기
    write_round(keys, "단어 문항 쓰는 중")
    for rnd in range(1, FIX_ROUNDS + 1):
        todo = [k_ for k_ in keys if k_ not in done]
        if not todo:
            break
        write_round(todo, f"고쳐 쓰는 중 ({rnd})")
    check_rounds(keys, 0, FIX_ROUNDS)

    # ② 빈 자리 다시 채우기 — 아직 쓰지 않은 DAY 단어로 (없으면 같은 단어로 한 번 더)
    empty = [k_ for k_ in keys if k_ not in done]
    if empty:
        spare = [w for w in free_words() if w not in used]
        for key in empty:
            if kind_of[key] != "common" and spare:
                retired.add(target_of[key])
                target_of[key] = spare.pop(0)
            fixes.pop(key, None)
        write_round(empty, "빈 자리 다시 채우는 중")
        again = [k_ for k_ in empty if k_ not in done]
        if again:
            write_round(again, "빈 자리 고쳐 쓰는 중")
        check_rounds(empty, 1, 1)

    got.failed = [(k_, fixes.get(k_, "만들지 못했어요")) for k_ in keys if k_ not in done]
    seq = [k_ for k_ in keys if k_ in done]
    at = plan_answers(len(seq), seed)
    got.questions = [to_question(kind_of[key], done[key], at[i], source, day_of, model) for i, key in enumerate(seq)]
    for n, q in enumerate(got.questions, 1):
        q.no = n
    opts = [o for q in got.questions for o in q.choices]
    got.pool_share = round(sum(o.lower() in idx for o in opts) / len(opts), 2) if opts else 0.0
    return got


def shortfall(questions: list[Question], counts: dict[str, int] | None = None) -> str:
    """보내면 안 되는 까닭(한국어, '…라'로 끝남) — 보내도 되면 ''.
    빈 자리가 MAX_MISSING개보다 많거나, 한 유형이 정한 수의 절반 아래면 보내지 않는다."""
    counts = counts or COUNTS
    total = sum(counts.values())
    if len(questions) < total - MAX_MISSING:
        return f"검사를 통과한 문항이 {len(questions)}개뿐이라({total}개 중 {total - MAX_MISSING}개 이상 필요)"
    have = Counter(q.meta.get("kind") for q in questions)
    for kind, n in counts.items():
        need = (n + 1) // 2
        if have[kind] < need:
            name = LABEL[kind].split(" · ")[-1]
            return f"'{name}' 문항이 {have[kind]}개뿐이라({n}개 중 {need}개 이상 필요)"
    return ""


def estimate(n: int, model: str) -> float:
    return round(n * EST_Q.get(model, max(EST_Q.values())), 3)


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
