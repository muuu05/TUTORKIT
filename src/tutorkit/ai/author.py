"""모의고사 한 문항 → tutorkit 지문 JSON (Claude API) — 원문 뽑기 · 작성 · 규칙 검사 · 고쳐 쓰기.

    parse_numbers("21, 29 31-34")      → [21, 29, 31, 32, 33, 34]   (읽기 18~45번, 한 번에 12개까지)
    detect_exam(첫 쪽 글)               → ("2025년 9월 고2 전국연합학력평가", "2025.09 고2")
    extract_units(문제지, 해설지, 번호) → 번호(장문은 묶음)마다 원문 · 해설 · [해석] · 정답
    author(client, …)                  → 지문 JSON — 검사(S201 원문 · S202 해석 · 데이터 규칙)에서 나온 문제를
                                          알려 주고 다시 쓰게 한다 (FIX_ROUNDS번까지)

원칙: 영어 원문과 해석은 글자 그대로 (CLAUDE.md 4 · S201 · S202) — 그래서 PDF에서 뽑은 원문 · [해석]을 대조
원본(sources)으로 두고 검사한다. 해설지 [해석]이 없는 번호는 쓰지 않는다 (해석을 지어내지 않게).
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import claude as C

HERE = Path(__file__).parent
EXAMPLES = HERE / "examples"
MAX_NUMBERS = 12
FIX_ROUNDS = 2
SETS = {41: (41, 42), 42: (41, 42), 43: (43, 44, 45), 44: (43, 44, 45), 45: (43, 44, 45)}   # 장문 묶음
# 지시문 단서 → 같은 유형의 완성 데이터 예시 (examples/naesin과 같은 파일)
TYPE_EXAMPLES = ((("순서",), "10_2111_37.json"), (("주어진 문장",), "11_2111_39.json"), (("요약",), "06_2209_40.json"),
                 (("빈칸",), "02_2211_32.json"), (("어법",), "03_2211_29.json"), (("낱말", "문맥"), "12_2111_30.json"),
                 (("의미하는",), "01_2211_21.json"))
DEFAULT_EXAMPLE, SET_EXAMPLE = "04_2209_23.json", "08_2203_41.json"
FULL_EXAMPLES = ("01_forgetting.json", "02_first_speech.json")    # 변형 · 스토리보드(개념 그림 · 이야기)까지 다 쓴 예
POOR_FIT = {25: "도표", 26: "인물 일치", 27: "안내문", 28: "안내문"}   # 지문 자료로는 잘 안 맞는 번호 (안내만)


class AuthorError(ValueError):
    """가져오기를 시작할 수 없음 — 폰 화면에 그대로 보여 줄 한국어 안내."""


# ---------------------------------------------------------------------------
# 번호 · 시험 이름
# ---------------------------------------------------------------------------
def parse_numbers(text: str) -> list[int]:
    """'21, 29 31-34' → [21, 29, 31, 32, 33, 34] — 읽기(18~45)만, 겹치면 하나로, 12개까지."""
    text = re.sub(r"\s*[-~–]\s*", "-", (text or "").strip())
    out: list[int] = []
    for part in re.split(r"[,\s·/]+", text):
        if not part:
            continue
        m = re.fullmatch(r"(\d{1,2})(?:번)?(?:-(\d{1,2})(?:번)?)?", part)
        if not m:
            raise AuthorError(f"번호를 읽지 못했어요: '{part}' — 예: 21, 29, 31-34")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        for n in range(min(a, b), max(a, b) + 1):
            if not 18 <= n <= 45:
                raise AuthorError(f"{n}번은 가져올 수 없어요 — 읽기 문항(18~45번)만")
            if n not in out:
                out.append(n)
    if not out:
        raise AuthorError("가져올 번호를 적어 주세요 — 예: 21, 29, 31-34")
    if len(out) > MAX_NUMBERS:
        raise AuthorError(f"한 번에 {MAX_NUMBERS}개까지예요 (지금 {len(out)}개) — 나눠서 가져와 주세요")
    return sorted(out)


def detect_exam(text: str) -> tuple[str, str]:
    """문제지 첫 쪽 글 → (시험 이름, 짧은 이름). 못 읽으면 ("", "") — 선생님이 적는다.

    평가원 모의평가 · 수능은 학년도 앞해에 치르므로 짧은 이름은 치른 해로 (2026학년도 9월 모평 → 2025.09 모평)."""
    t = re.sub(r"\s+", " ", text or "")
    m = re.search(r"(20\d\d)\s*학년도\s*대학수학능력시험\s*(\d{1,2})\s*월\s*모의\s*평가", t)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        return f"{y}학년도 대학수학능력시험 {mo}월 모의평가", f"{y - 1}.{mo:02d} 모평"
    m = re.search(r"(20\d\d)\s*(?:학년도|년)\s*(\d{1,2})\s*월\s*고\s*([123])\s*(?:학년\s*)?"
                  r"전국\s*연합\s*학력\s*평가", t)
    if m:
        y, mo, g = int(m.group(1)), int(m.group(2)), m.group(3)
        return f"{y}년 {mo}월 고{g} 전국연합학력평가", f"{y}.{mo:02d} 고{g}"
    m = re.search(r"(20\d\d)\s*학년도\s*대학수학능력시험", t)
    if m:
        y = int(m.group(1))
        return f"{y}학년도 대학수학능력시험", f"{y - 1}.11 수능"
    return "", ""


def first_page_text(pdf_path: str | Path) -> str:
    import pdfplumber

    with pdfplumber.open(str(pdf_path)) as pdf:
        return (pdf.pages[0].extract_text() or "") if pdf.pages else ""


# ---------------------------------------------------------------------------
# 원문 · 해설 뽑기 (tutorkit.extract — 글자가 들어 있는 PDF)
# ---------------------------------------------------------------------------
@dataclass
class Unit:
    no: int                        # 지문 번호 (장문은 묶음의 첫 번호)
    numbers: tuple[int, ...]       # 이 지문에 딸린 문항 번호
    passage: str = ""              # 장문 묶음 지문 ([41~42] …)
    questions: str = ""            # 문항 블록(지시문 · 지문 · 선지)
    explanation: str = ""          # 해설지 블록
    translation: str = ""          # 해설지 [해석]
    answers: dict = field(default_factory=dict)   # {번호: '③'} 글자로 읽힌 정답
    problem: str = ""              # 뽑지 못한 까닭 (있으면 쓰지 않음)

    @property
    def label(self) -> str:
        return f"{self.numbers[0]}~{self.numbers[-1]}번" if len(self.numbers) > 1 else f"{self.no}번"

    @property
    def source_en(self) -> str:
        return "\n".join(x for x in (self.passage, self.questions) if x)

    def sources(self, exam_short: str) -> dict[str, str]:
        return {f"{exam_short}|{self.no}": self.source_en, f"{exam_short}|{self.no}|ko": self.translation}


def units_of(numbers: list[int]) -> list[tuple[int, tuple[int, ...]]]:
    out: list[tuple[int, tuple[int, ...]]] = []
    for n in numbers:
        first, nums = (SETS[n][0], SETS[n]) if n in SETS else (n, (n,))
        if all(first != u[0] for u in out):
            out.append((first, nums))
    return out


def extract_units(mun: str | Path, hsj: str | Path, numbers: list[int]) -> list[Unit]:
    """문제지(2단) · 해설지(3단) PDF → 번호마다 Unit. 장문(41~42 · 43~45)은 묶음 하나로."""
    from .. import extract as X

    q = X.question_blocks(str(mun), None)
    h, answers = X.explanation_blocks(str(hsj), None)
    out = []
    for first, nums in units_of(numbers):
        u = Unit(first, nums)
        u.passage = q.get(f"{first}_passage", "") if len(nums) > 1 else ""
        u.questions = "\n".join(q[str(k)] for k in nums if str(k) in q)
        u.explanation = "\n".join(h[str(k)] for k in nums if str(k) in h)
        if len(nums) > 1:                                # 장문은 묶음 머리 아래의 해석을 먼저 (dev40)
            u.translation = X.translation_only(h.get(f"{first}_set", ""))
        for k in nums:
            u.translation = u.translation or X.translation_only(h.get(str(k), ""))
        u.answers = {k: answers[str(k)] for k in nums if str(k) in answers}
        if not u.questions and not u.passage:
            u.problem = f"문제지에서 {u.label}을 찾지 못했어요 (글자가 들어 있는 모의고사 PDF인지 확인해 주세요)"
        elif len(nums) > 1 and not u.passage:       # 장문 지문 없이 쓰면 원문 대조(S201)가 다 걸린다
            u.problem = (f"문제지에서 {u.label} 장문 지문([{nums[0]}~{nums[-1]}] 아래 글)을 찾지 못했어요 — "
                         "글자가 들어 있는 모의고사 PDF인지 확인해 주세요")
        elif not u.translation:
            u.problem = (f"해설지에서 {u.label} [해석]을 찾지 못했어요 — 해석은 해설지 원본만 쓰니, "
                         "그 회차 해설지 PDF를 올렸는지 확인해 주세요")
        out.append(u)
    return out


# ---------------------------------------------------------------------------
# 묻기
# ---------------------------------------------------------------------------
def _example(name: str) -> str:
    return (EXAMPLES / name).read_text(encoding="utf-8").strip()


def _rules_text() -> str:
    """작성에 필요한 규칙만 (데이터 D · 원문 S · 변형 V · 스토리보드 M71x) — 코드의 규칙 목록에서."""
    from ..rules import REGISTRY

    keep = [r for r in sorted(REGISTRY.values(), key=lambda r: r.id)
            if r.id[0] in "DSV" or r.id.startswith("M71")]
    return "\n".join(f"- {r.id} ({r.severity.value}) {r.title}" for r in keep)


def system_blocks() -> list[dict]:
    """지침 + 규칙 + 다 쓴 예시 — 묻는 문항이 달라도 같으니 캐시해서 다음 번호부터 싸게."""
    parts = [(HERE / "guide.md").read_text(encoding="utf-8").strip(),
             "## 규칙 목록 (검사에서 돈다)\n\n" + _rules_text()]
    for name in FULL_EXAMPLES:
        parts.append(f"## 다 쓴 예시 — {name} (자작 지문: 변형 · 스토리보드까지)\n\n{_example(name)}")
    return [{"type": "text", "text": "\n\n".join(parts), "cache_control": {"type": "ephemeral"}}]


def image_block(png: str | Path) -> list[dict]:
    """정답표 그림 (가져오기 하나에 같은 그림 — 캐시 끝점)."""
    data = base64.b64encode(Path(png).read_bytes()).decode("ascii")
    return [{"type": "text", "text": "[정답표 그림 — 해설지 첫 쪽에서 잘라 낸 것. 정답은 이 그림과 해설로 확인]"},
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data},
             "cache_control": {"type": "ephemeral"}}]


def example_for(u: Unit) -> str:
    if len(u.numbers) > 1:
        return SET_EXAMPLE
    stem = u.questions[:200]
    for keys, name in TYPE_EXAMPLES:
        if any(k in stem for k in keys):
            return name
    return DEFAULT_EXAMPLE


def task_text(u: Unit, *, exam: str, exam_short: str, variants: bool, anim: bool) -> str:
    ans = ", ".join(f"{k}번 {v}" for k, v in u.answers.items()) or "글자로 읽히지 않음 — 정답표 그림과 해설로 확인"
    want = ["지문 JSON (sents · points 5~6 · summary · done · 해당하면 keys · para · plabel · sumline · foot)"]
    if variants:
        want.append("variants — 이 지문에 맞는 변형 데이터")
    if anim:
        want.append("anim — 스토리보드 (설명문은 concept, 일화 · 심경 변화는 story)")
    lines = [
        "[이번 문항]",
        f"exam: {exam}",
        f"exam_short: {exam_short}",
        f"no: {u.no}" + (f"  (장문 묶음 {u.label} — 한 지문으로)" if len(u.numbers) > 1 else ""),
        f"정답표에서 글자로 읽힌 정답: {ans}",
        "",
        f"[같은 유형의 완성 데이터 예시 — {example_for(u)}]",
        _example(example_for(u)),
        "",
    ]
    if u.passage:
        lines += ["[문제지 — 장문 묶음 지문 (PDF에서 뽑은 그대로)]", u.passage, ""]
    lines += ["[문제지 — 문항 (PDF에서 뽑은 그대로: 지시문 · 지문 · 선지)]", u.questions or "(없음)", "",
              "[해설지 — 이 문항 블록]", u.explanation or "(없음)", "",
              "[해설지 [해석]만 — 해석은 이 글에서 그대로 잘라 쓴다]", u.translation, "",
              "[만들 것]", *[f"- {w}" for w in want],
              "JSON 객체 하나만 낸다 (코드 블록 · 설명 없이)."]
    return "\n".join(lines)


def parse_json_reply(text: str) -> str:
    """답에서 JSON 객체 하나를 꺼내 정돈된 글로 — 코드 블록 · 앞뒤 설명이 섞여도. 못 찾으면 ValueError."""
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if m:
        t = m.group(1)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("JSON 객체가 없어요")
    obj = C.loads_lenient(t[a:b + 1])
    if not isinstance(obj, dict):
        raise ValueError("JSON 객체가 아니에요")
    return json.dumps(obj, ensure_ascii=False, indent=1)


def must_fix(text: str, name: str, *, exam_short: str, no: int, sources: dict[str, str]) -> tuple[list[str], list]:
    """고쳐야 할 것 (오류 · 해석 대조 S202 · 시험 이름/번호) + 전체 검사 결과."""
    from ..web import builder

    try:
        L = builder.read_passage(text, name)
    except builder.BuildError as e:
        return [f"형식: {line}" for line in str(e).splitlines()[:15]], []
    p = L.passage
    fix = []
    if p.exam_short != exam_short or p.no != no:
        fix.append(f"exam_short는 '{exam_short}', no는 {no}로 (지금 '{p.exam_short}' · {p.no})")
    if (p.effective_license or "") != "restricted":
        fix.append("license는 \"restricted\" (기출)")
    problems = builder.check(L, sources=sources)
    for v in problems:
        if v["severity"] == "error" or v["rule"] in ("S202", "D121"):     # D121: 근거가 길면 03이 두 쪽 (L402)
            fix.append(f"{v['rule']} {v['message']}" + (f" — {v['hint']}" if v.get("hint") else ""))
    return fix[:25], problems


def fix_text(fix: list[str]) -> str:
    return ("[검사 결과] 아래를 고쳐서 JSON 전체를 다시 내 줘 (JSON만). 원문 영어와 해설지 해석은 글자 그대로.\n"
            + "\n".join(f"- {x}" for x in fix))


# ---------------------------------------------------------------------------
# 쓰기
# ---------------------------------------------------------------------------
@dataclass
class Authored:
    no: int
    text: str = ""                 # 마지막으로 읽힌 JSON (없으면 '')
    ok: bool = False               # 고칠 것 없이 끝남
    rounds: int = 0
    usage: dict = field(default_factory=dict)
    usd: float = 0.0
    fix: list[str] = field(default_factory=list)      # 마지막에도 남은 고칠 것
    problems: list = field(default_factory=list)      # 마지막 검사 결과 전체
    dropped: list[str] = field(default_factory=list)  # 형식 오류로 뺀 선택 칸 (anim · variants)


def author(client: C.ClaudeClient, model: str, u: Unit, *, exam: str, exam_short: str, name: str,
           variants: bool = True, anim: bool = True, system: list[dict] | None = None,
           prefix: list[dict] | None = None, rounds: int = FIX_ROUNDS, progress=None, task: str | None = None,
           lock=None) -> Authored:
    """한 지문 쓰기 → 검사 → 고칠 것이 있으면 알려 주고 다시 (rounds번까지).
    task: 묻는 글을 바꿀 때 (교과서), lock: 읽은 JSON 글 → 고정할 칸을 덮어쓴 JSON 글 (검사 전에)."""
    system = system or system_blocks()
    task = task or task_text(u, exam=exam, exam_short=exam_short, variants=variants, anim=anim)
    messages: list[dict] = [{"role": "user", "content": [*(prefix or []), {"type": "text", "text": task}]}]
    sources = u.sources(exam_short)
    res = Authored(u.no)
    best: list[str] | None = None                    # 지금까지 가장 나은 답의 고칠 것
    fix: list[str] = []
    for r in range(rounds + 1):
        res.rounds = r + 1
        if progress:
            progress("Claude가 쓰는 중" if r == 0 else f"검사에서 나온 것 고쳐 쓰는 중 ({r}번째)")
        reply, usage, stop = client.message(model=model, system=system, messages=messages)
        C.add_usage(res.usage, usage)
        res.usd = round(res.usd + C.cost_usd(model, usage), 4)          # 요청마다 (요금 구간이 요청 하나 기준)
        try:
            text = parse_json_reply(reply)
            if lock:
                text = lock(text)
        except ValueError as e:
            long = " — 너무 길어 끝까지 못 썼어요: variants · anim은 꼭 필요한 것만" if stop == "max_tokens" else ""
            fix = [f"JSON을 읽지 못했어요 ({e}){long}"]
        else:
            fix, problems = must_fix(text, name, exam_short=exam_short, no=u.no, sources=sources)
            if best is None or len(fix) <= len(best):               # 더 나아진 답만 남긴다
                res.text, res.problems, best = text, problems, fix
        if not fix:
            res.ok = True
            break
        messages += [{"role": "assistant", "content": reply}, {"role": "user", "content": fix_text(fix)}]
    res.fix = [] if res.ok else (best if best is not None else fix)
    if not res.ok and res.text:
        _salvage(res, name, exam_short=exam_short, no=u.no, sources=sources)
    return res


OPTIONAL = ("anim", "variants")   # 없어도 지문은 쓸 수 있는 칸 — 여기 형식 오류 때문에 지문 전체를 버리지 않는다


def _salvage(res: Authored, name: str, *, exam_short: str, no: int, sources: dict[str, str]) -> None:
    """고쳐 쓰고도 남은 문제가 선택 칸(anim · variants)의 형식 오류뿐이면 그 칸만 빼고 지문은 살린다.
    (2026-11-12, 41~42 장문: 스토리보드 숫자 하나(level 0) 때문에 지문 전체가 저장되지 않았다 — dev39)"""
    bad = set()
    for f in res.fix:
        if not f.startswith("형식:"):
            return                                           # 원문 대조 · 데이터 오류가 남았으면 손대지 않는다
        path = f.split(": ")[-2] if f.count(": ") >= 2 else ""
        top = path.split(".")[0].strip()
        if top not in OPTIONAL:
            return
        bad.add(top)
    if not bad:
        return
    obj = json.loads(res.text)
    for k in bad:
        obj.pop(k, None)
    text = json.dumps(obj, ensure_ascii=False, indent=1)
    fix, problems = must_fix(text, name, exam_short=exam_short, no=no, sources=sources)
    if fix:
        return
    res.text, res.problems, res.ok = text, problems, True
    res.dropped = sorted(bad)
    res.fix = []


# ---------------------------------------------------------------------------
# 교과서 지문 (2.0.0.dev25, 선생님: 지문의 원천은 모의고사 기출 아니면 교과서 — 두 가지로 모든 것을)
# ---------------------------------------------------------------------------
def textbook_unit(no: int, sents: list[tuple[str, str]]) -> Unit:
    """교과서 지문(본문 · 해석이 단원에서 확인된 것) → 대조 원본이 있는 Unit."""
    return Unit(no, (no,), passage=" ".join(en for en, _ in sents), translation=" ".join(ko for _, ko in sents))


def textbook_task(p_json: dict, *, variants: bool = True, anim: bool = True) -> str:
    want = ["지문 JSON — sents는 아래 그대로(영어 · 해석 글자 그대로, 출제 포인트 자리에만 [[n|표현]] 표지), "
            "points 5~6(내신 어법 · 어휘 · 서술형으로 나올 만한 곳), summary(요지 · 흐름), keys"]
    if variants:
        want.append("variants — 이 지문에 맞는 변형 데이터 "
                    "(blank · order.split · insert.s · mc · summary · irrelevant 등)")
    if anim:
        want.append("anim — 스토리보드 (설명문은 concept, 일화 · 심경 변화는 story)")
    lines = ["[이번 지문 — 교과서 본문 (선생님이 확인한 본문 · 해석)]",
             f"exam: {p_json['exam']}", f"exam_short: {p_json['exam_short']}", f"no: {p_json['no']}",
             "type: 교과서 (원래 문항이 없음 — done은 빈 글, type · title · exam · license는 그대로)", "",
             f"[완성 데이터 예시 — {DEFAULT_EXAMPLE}]", _example(DEFAULT_EXAMPLE), "",
             "[지금 데이터 — sents의 영어 · 해석을 한 글자도 바꾸지 않는다]",
             json.dumps(p_json, ensure_ascii=False, indent=1), "",
             "[만들 것]", *[f"- {w}" for w in want], "JSON 객체 하나만 낸다 (코드 블록 · 설명 없이)."]
    return "\n".join(lines)


def textbook_lock(p_json: dict):
    """Claude가 바꾸면 안 되는 칸 — 시험 이름 · 번호 · 유형 · 제목 · license · done은 원래 것으로."""
    def lock(text: str) -> str:
        obj = json.loads(text)
        for k in ("exam", "exam_short", "no", "type", "title", "license"):
            obj[k] = p_json[k]
        if p_json.get("para"):                       # 교과서 문단 나눔도 그대로
            obj["para"] = p_json["para"]
        obj["done"] = ""
        return json.dumps(obj, ensure_ascii=False, indent=1)
    return lock
