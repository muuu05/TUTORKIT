"""유형 × 난이도로 변형 문제 쓰기 (Claude API) — 2.0.0.dev25,
선생님: 시험 전후로 다양한 유형의 변형 문제를 많이, 문제 수는 직접.

    CELLS                        선생님 화면의 칸 (유형 · 난이도) — 보내 준 사진의 구성
    write(client, model, p, want) 지문 하나 + [(칸, 개수)] → 문항(Question) 목록 + 못 만든 것

원칙
  * 지문은 원문 그대로 — 변형 표지(밑줄 · 네모 · 빈칸 · 위치 · 번호)를 걷어 내고 정답을 넣으면 원문과 같아야 한다.
    서버가 칸마다 이것을 대조하고(verify), 다르면 Claude에게 알려 고쳐 쓰게 한다. 끝까지 다르면 그 문항은 버린다.
  * 순서 문제의 선지 · 정답, 객관식 정답 번호 배치는 서버가 정한다 (Claude가 쓴 정답 '내용'만 믿고, 번호는 고르게).
  * 학생 화면 · 문제 쪽에 정답이 없다 (L406) — 해설(why)은 풀이 쪽에만.
  * 기본 모델은 가장 싼 Haiku (CLAUDE.md). 비용은 응답의 토큰 수 × 공식 요금.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

from .. import markup
from ..model import Passage
from ..variants import AnswerPlanner
from ..variants.generators import ORDER_CHOICES
from ..variants.model import CIRCLED, Paragraph, Question, Run, Solution, question_id
from . import claude as C

MARK = "TUTORKIT-CRAFT"
FIX_ROUNDS = 2
CHUNK = 6                       # 요청 하나에 쓰게 할 문항 수 (답이 너무 길어 잘리지 않게)
MAX_TOTAL = 80                  # 한 번에 만들 문항 수 상한
# 문항당 어림 (생각 포함)
EST_Q = C.extend_est({"claude-haiku-5-5": 0.004, "claude-sonnet-5-5": 0.05, "claude-opus-5-5": 0.10})
LEVELS = ("고등(상)", "고등(하)", "중등")

# (유형 ID, 화면 이름, 칸들) — 보내 준 사진 순서
GROUPS: list[tuple[str, str, tuple[str, ...]]] = [
    ("gist", "요지", LEVELS), ("topic", "주제", LEVELS), ("title", "제목", LEVELS),
    ("match", "내용 일치", LEVELS), ("mismatch", "내용 불일치", LEVELS),
    ("blank", "빈칸", ("절 빈칸", "구 빈칸", "단어 빈칸")),
    ("summary", "요약", LEVELS), ("irrelevant", "무관한 문장", LEVELS),
    ("grammar", "어법", ("밑줄", "양자택일")), ("vocab", "어휘", ("밑줄", "양자택일")),
    ("etc", "기타", ("함축의미", "순서", "삽입")),
]
CELLS = [f"{g}:{lv}" for g, _, lvs in GROUPS for lv in lvs]
NAMES = {g: name for g, name, _ in GROUPS}

STEMS = {
    "gist": "다음 글의 요지로 가장 적절한 것은?", "topic": "다음 글의 주제로 가장 적절한 것은?",
    "title": "다음 글의 제목으로 가장 적절한 것은?", "match": "다음 글의 내용과 일치하는 것은?",
    "mismatch": "다음 글의 내용과 일치하지 <<않는>> 것은?", "blank": "다음 빈칸에 들어갈 말로 가장 적절한 것은?",
    "summary": "다음 글의 내용을 한 문장으로 요약하고자 한다. 빈칸 (A), (B)에 들어갈 말로 가장 적절한 것은?",
    "irrelevant": "다음 글에서 전체 흐름과 관계 <<없는>> 문장은?",
    "grammar:밑줄": "다음 글의 밑줄 친 부분 중, 어법상 <<틀린>> 것은?",
    "grammar:양자택일": "(A), (B), (C)의 각 네모 안에서 어법에 맞는 표현으로 가장 적절한 것은?",
    "vocab:밑줄": "다음 글의 밑줄 친 부분 중, 문맥상 낱말의 쓰임이 적절하지 <<않은>> 것은?",
    "vocab:양자택일": "(A), (B), (C)의 각 네모 안에서 문맥에 맞는 낱말로 가장 적절한 것은?",
    "etc:함축의미": "밑줄 친 부분이 다음 글에서 의미하는 바로 가장 적절한 것은?",
    "etc:순서": "주어진 글 다음에 이어질 글의 순서로 가장 적절한 것은?",
    "etc:삽입": "글의 흐름으로 보아, 주어진 문장이 들어가기에 가장 적절한 곳은?",
}
# 칸 → (문항 은행 · 리포트에 쓰는 생성기 ID, 화면 유형 이름, 작성형 객관식이면 kind)
VTYPE = {"gist": ("mc", "요지", "요지"), "topic": ("mc", "주제", "주제"), "title": ("mc", "제목", "제목"),
         "match": ("mc", "내용 일치", "일치"), "mismatch": ("mc", "내용 불일치", "불일치"),
         "blank": ("blank", "빈칸 추론", ""), "summary": ("summary", "요약문 완성", ""),
         "irrelevant": ("irrelevant", "무관한 문장", ""),
         "grammar:밑줄": ("grammar", "어법 · 밑줄", ""), "grammar:양자택일": ("grammar-abc", "어법 · 네모", ""),
         "vocab:밑줄": ("vocab", "어휘 · 밑줄", ""), "vocab:양자택일": ("vocab-abc", "어휘 · 네모", ""),
         "etc:함축의미": ("mc", "함축 의미", "함축"), "etc:순서": ("order", "글의 순서", ""),
         "etc:삽입": ("insert", "문장 삽입", "")}


def kind_of(cell: str) -> str:
    """'title:고등(상)' → 'title' · 'grammar:밑줄' → 'grammar:밑줄' (모양이 다른 칸은 칸 그대로)."""
    g, _, lv = cell.partition(":")
    return cell if g in ("grammar", "vocab", "etc") else g


def label(cell: str) -> str:
    g, _, lv = cell.partition(":")
    return lv if g == "etc" else f"{NAMES[g]} · {lv}"


class CraftError(ValueError):
    """화면에 보여 줄 한국어."""


# ---------------------------------------------------------------------------
# 지시
# ---------------------------------------------------------------------------
LEVEL_GUIDE = """난이도
- 고등(상): 수능 고난도. 선지는 지문 표현을 그대로 쓰지 않고 바꿔 쓴(paraphrase) 추상적인 말. 오답은 매력적으로 —
  지문 일부만 맞음 · 지나친 일반화 · 반대 방향 · 지문에 없는 내용. 제목 · 주제 선지는 영어, 요지는 한국어.
- 고등(하): 모의고사 기본. 선지는 지문의 핵심어를 일부 살린 직접적인 말, 오답은 분명히 구별된다. 제목 ·
  주제는 영어, 요지는 한국어.
- 중등: 중학 내신 수준. 선지는 모두 짧고 쉬운 한국어, 오답은 지문과 명백히 다르다.
- 내용 일치 · 불일치 선지는 난이도와 상관없이 한국어(수능처럼). 난이도는 바꿔 쓴 정도와 오답의 미묘함으로.
- 빈칸: '절 빈칸'은 주어 · 동사가 있는 절 하나, '구 빈칸'은 3~8단어 구,
  '단어 빈칸'은 핵심어 한 단어. 선지는 같은 형태 · 비슷한 길이."""

FORMAT = """표기 (text 안에서만)
- 밑줄: [①|표현] … [⑤|표현] (함축의미는 번호 없이 [u|표현] 하나)
- 네모(양자택일): [(A) 보기1 / 보기2] — (A)(B)(C) 세 개, 보기 2개씩
- 빈칸: ________ (밑줄 문자 8개). 요약문 빈칸은 after에 (A) · (B)
- 삽입 위치: ( ① ) … ( ⑤ ) — 지문에서 주어진 문장을 뺀 자리 포함 5곳
- 무관한 문장 번호: 문장 앞에 ① … ⑤ (첫 문장에는 번호를 붙이지 않는다)

칸별로 쓸 것 (key는 요청한 칸 이름 그대로)
- 요지 · 주제 · 제목 · 일치 · 불일치: text = 지문 그대로(표기 없음), choices 5, answer
- 빈칸: text = 지문에서 한 곳을 ________로, choices 5 (정답은 원래 있던 말 그대로), answer
- 요약: text = 지문 그대로, after = "요약문 … (A) … (B) …" (영어 한 문장), combos 5줄 [[A, B]], answer
- 무관한 문장: text = 지문 + 흐름과 무관한 새 문장 하나를 끼우고 번호 ①~⑤, answer = 끼운 문장의 번호
- 어법 밑줄: text = 지문에 밑줄 5개, 그중 정답 하나만 틀린 형태로 바꾼다. fix = 그 자리에 원래 있던 말, answer
- 어휘 밑줄: 어법 밑줄과 같고, 정답 하나만 문맥상 반대 · 어색한 낱말로 바꾼다. fix = 원래 낱말
- 어법 · 어휘 양자택일: text = 네모 3개(보기 하나는 원래 말), boxes = [{"label": "(A)", "answer": "원래 말"}, …],
  combos 5줄 [[A, B, C]] 중 정답 조합은 정확히 하나, answer
- 함축의미: text = 지문에 [u|비유적 표현] 하나, choices 5 (한국어 또는 영어), answer
- 순서: given = 앞부분 1~2문장, parts = {"(A)": …, "(B)": …, "(C)": …} (나머지를 세 덩어리로 섞어서),
  order = "C-A-B"처럼 정답 순서
  (A-B-C 순서는 안 됨 — 연결어 · 지시어 단서가 있는 곳에서 자른다)
- 삽입: given = 지문에서 뺀 문장 하나(단서가 분명한 문장), text = 나머지 지문 + ( ① )~( ⑤ ), answer = 원래 자리의 번호
- 모든 칸: why = 풀이 줄 1~3개 (한국어, 근거 문장을 들어서, 속의 영어는 `백틱`)
- answer는 1~5 (선지 · 번호 위치)
- why에서 선지를 가리킬 때는 ①~⑤ 기호로 쓴다 ('3번'처럼 숫자로 쓰지 않는다)"""

SYSTEM = f"""{MARK}
당신은 한국 고등학교 영어 내신 · 수능 대비 변형 문제를 쓰는 도우미입니다. 주어진 지문 하나로,
  요청한 칸마다 요청한 개수만큼 씁니다.

반드시 지킬 것
- 지문 영어는 한 글자도 바꾸지 않는다. 변형 표기를 걷어 내고 정답을 넣으면 원문과 같아야 한다 (서버가 대조한다).
  바꾸는 것은 어법 · 어휘 밑줄의 정답 한 곳, 네모의 오답 보기, 무관한 문장 하나(새로 쓴 문장)뿐.
- 정답은 하나로 확실해야 한다. 오답마다 '왜 틀렸는지'를 지문 근거로 댈 수 있어야 한다.
- 같은 칸을 여러 개 요청하면 서로 다른 문제로 (다른 곳 · 다른 선지).
- 지어낸 사실을 선지 · 풀이에 정답으로 쓰지 않는다. HTML 금지.

{LEVEL_GUIDE}

{FORMAT}

답은 JSON 하나만: {{"questions": [{{"key": "title:고등(상)", "text": "…", "choices": ["…", …], "answer": 3,
  "why": ["…"]}}, …]}}
"""

HARD_GUIDE = """고난도 모드 (내신 3~4점 · 수능 3점 수준) — 모든 칸에 적용
- 객관식은 매력적인 오답을 2개 이상: 지문 낱말을 그대로 가져와 뜻을 비틀기 · 일부만 맞음 · 원인과 결과 뒤집기 ·
  지나친 일반화. 정답 선지는 지문 표현을 그대로 쓰지 않고 바꿔 쓴다(빈칸은 원래 말 그대로).
- 빈칸: 세부 사항 · 예시가 아니라 글의 핵심 주장 · 결론이 담긴 자리를 비운다. 오답은 정답과 같은 형태 · 비슷한 길이로,
  지문 낱말을 섞어 그럴듯하게. 반대 방향 선지는 하나까지만.
- 어법 밑줄: 다섯 곳 모두 자주 나오는 문법 포인트
  (분사 · 관계사 / 관계부사 · 멀리 떨어진 주어와의 수 일치 · 동사와 준동사 ·
  대명사 · 병렬 · 태 · 형용사 / 부사)에. 틀린 곳은 겉보기에 자연스러워 문장 구조를 따져야 찾을 수 있게.
- 어휘 밑줄: 단순 반의어 바꾸기를 피하고, 앞뒤 문장의 논리를 따져야 어색함이 보이는 낱말로.
- 양자택일: 헷갈리는 짝(형태가 비슷한 낱말 · 능동/수동 · 관계사 what/that 등)으로.
- 순서: 연결어 하나로 풀리지 않게, 지시어와 내용 흐름을 함께 따져야 하는 곳에서 자른다.
- 삽입: 지시어 하나만으로 답이 바로 보이지 않게, 앞뒤 논리 전환이 단서가 되는 문장을 고른다.
- 함축의미: 가장 추상적인 표현을 고르고, 오답에 글자 그대로의 풀이를 넣는다.
- 요약: (A) · (B) 모두 바꿔 쓴 말, 한쪽만 맞는 조합을 2개 이상.
- why: 정답 근거와 함께 가장 매력적인 오답이 왜 틀렸는지도 한 줄로."""


def system_text(hard: bool = False) -> str:
    """시스템 지시 — 고난도면 HARD_GUIDE를 덧붙인다."""
    return SYSTEM + "\n\n" + HARD_GUIDE if hard else SYSTEM



def task_text(p: Passage, want: list[str], focus: str = "") -> str:
    en = " ".join(p.en_plain(i) for i in range(1, len(p.sents) + 1))
    ko = " ".join(markup.plain(k) for _, k in p.sents)
    asks = "\n".join(f"- {c}" for c in want)
    must = ""
    if focus and any(c.startswith(("grammar:", "vocab:")) for c in want):
        must = (f"[선생님이 꼭 내라고 한 포인트] {focus}\n"
                "— 이 지문에 해당 구문이 있으면, 어법(밑줄 · 양자택일) 칸은 반드시 그 구문을 밑줄 · 네모 하나로 넣고"
                " 그 자리를 정답(틀린 형태 · 고를 자리)으로 삼는다. why에 그 문법을 한 줄로 설명. "
                "해당 구문이 없으면 이 줄은 무시.\n\n")
    return (f"[지문 — {p.ref} · {p.title}]\n{en}\n\n[해석 (이해용 — 문제에 옮기지 않는다)]\n{ko}\n\n"
            f"{must}[쓸 문항 — 한 줄에 하나씩, 같은 칸이 여러 번이면 서로 다르게]\n{asks}\n\nJSON 하나만.")


# ---------------------------------------------------------------------------
# 표기 읽기 · 원문 대조
# ---------------------------------------------------------------------------
_TOKEN = re.compile(r"\[(?P<ul>[①②③④⑤u])\|(?P<ult>[^\]]+)\]"
                    r"|\[\((?P<bx>[A-C])\)\s*(?P<bxt>[^\]]+)\]"
                    r"|(?:\((?P<bl>[AB])\)\s*)?(?P<blank>_{3,})"
                    r"|\(\s*(?P<slot>[①②③④⑤])\s*\)"
                    r"|(?P<num>[①②③④⑤])")


def tokens(text: str) -> list[dict]:
    out, pos = [], 0
    for m in _TOKEN.finditer(text or ""):
        if m.start() > pos:
            out.append({"k": "text", "t": text[pos:m.start()]})
        if m.group("ul"):
            out.append({"k": "ul", "label": "" if m.group("ul") == "u" else m.group("ul"), "t": m.group("ult")})
        elif m.group("bx"):
            out.append({"k": "box", "label": f"({m.group('bx')})",
                        "opts": [o.strip() for o in m.group("bxt").split("/")]})
        elif m.group("blank"):
            out.append({"k": "blank", "label": f"({m.group('bl')})" if m.group("bl") else ""})
        elif m.group("slot"):
            out.append({"k": "slot", "label": m.group("slot")})
        else:
            out.append({"k": "num", "label": m.group("num")})
        pos = m.end()
    if pos < len(text or ""):
        out.append({"k": "text", "t": text[pos:]})
    return out


def norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", markup.plain(s or "").lower().replace("’", "'")).split())


def filled(toks: list[dict], *, ul: dict | None = None, box: dict | None = None, blank: str = "",
           drop_num: str = "") -> str:
    """표기를 걷어 낸 글 — ul: {번호: 바꿔 넣을 말}, box: {표지: 고를 보기}, blank: 빈칸에 넣을 말,
      drop_num: 뺄 번호 문장."""
    parts: list[str] = []
    skipping = False
    for t in toks:
        k = t["k"]
        if k == "num":
            skipping = t["label"] == drop_num
            continue
        if skipping:
            if k == "text":
                m = re.match(r"(.*?[.!?][\"”’']?)(\s|$)(.*)", t["t"], re.S)
                if m:
                    parts.append(m.group(3))
                    skipping = False
            continue
        if k == "text":
            parts.append(t["t"])
        elif k == "ul":
            parts.append((ul or {}).get(t["label"], t["t"]))
        elif k == "box":
            parts.append((box or {}).get(t["label"], t["opts"][0] if t["opts"] else ""))
        elif k == "blank":
            parts.append(blank)
    return "".join(parts)


def _count(toks, kind) -> list[str]:
    return [t["label"] for t in toks if t["k"] == kind]


def _five(xs) -> bool:
    return isinstance(xs, list) and len(xs) == 5 and all(isinstance(x, (str, list)) and x for x in xs)


def verify(cell: str, q: dict, original: str) -> list[str]:
    """칸 하나의 답 → 고칠 것 (빈 목록이면 통과). original = 지문 영어 전체."""
    kind = kind_of(cell)
    errs: list[str] = []
    want = norm(original)
    toks = tokens(q.get("text", ""))
    try:
        ans = int(q.get("answer") or 0)
    except (TypeError, ValueError):
        ans = 0
    if kind != "etc:순서" and not 1 <= ans <= 5:
        errs.append("answer는 1~5")
    same = "표기를 걷어 내고 정답을 넣은 글이 원문과 달라요 — 지문 영어를 한 글자도 바꾸지 마세요"
    if kind in ("gist", "topic", "title", "match", "mismatch", "summary", "etc:함축의미"):
        if norm(filled(toks)) != want:
            errs.append(same)
        if kind == "etc:함축의미" and _count(toks, "ul") != [""]:
            errs.append("함축의미는 [u|표현] 밑줄 하나")
    if kind in ("gist", "topic", "title", "match", "mismatch", "blank", "etc:함축의미") and not _five(q.get("choices")):
        errs.append("choices는 5개")
    if kind == "blank":
        if _count(toks, "blank") != [""]:
            errs.append("빈칸 ________ 하나")
        elif _five(q.get("choices")) and 1 <= ans <= 5 and norm(filled(toks, blank=q["choices"][ans - 1])) != want:
            errs.append("정답 선지를 빈칸에 넣은 글이 원문과 달라요 — 정답은 원래 있던 말 그대로")
    if kind == "summary":
        after = q.get("after", "")
        if after.count("(A)") != 1 or after.count("(B)") != 1:
            errs.append("after(요약문)에 (A) · (B) 한 번씩")
        elif after.index("(A)") > after.index("(B)"):          # dev53: (B)가 먼저면 묶음 검사(V504)에서 전체가 멈췄음
            errs.append("after(요약문)에서 (A)가 (B)보다 앞에 — 요약문 순서대로 (A) 먼저")
        combos = q.get("combos")
        if not (_five(combos) and all(isinstance(r, list) and len(r) == 2 for r in combos)):
            errs.append("combos는 [A, B] 5줄")
    if kind == "irrelevant":
        if _count(toks, "num") != list(CIRCLED):
            errs.append("번호 ①~⑤가 순서대로 하나씩")
        elif 1 <= ans <= 5 and norm(filled(toks, drop_num=CIRCLED[ans - 1])) != want:
            errs.append("정답 번호 문장을 빼면 원문과 같아야 해요 (끼운 문장 하나만 새로, 나머지는 원문 그대로)")
    if kind in ("grammar:밑줄", "vocab:밑줄"):
        if _count(toks, "ul") != list(CIRCLED):
            errs.append("밑줄 [①|…]~[⑤|…]가 순서대로 하나씩")
        elif 1 <= ans <= 5:
            fix = str(q.get("fix") or "")
            if not fix:
                errs.append("fix(정답 자리에 원래 있던 말)를 적어 주세요")
            elif norm(filled(toks, ul={CIRCLED[ans - 1]: fix})) != want:
                errs.append("정답 밑줄을 fix로 되돌린 글이 원문과 달라요 — 정답 한 곳만 바꾸고 나머지는 원문 그대로")
            else:
                wrong = next(t["t"] for t in toks if t["k"] == "ul" and t["label"] == CIRCLED[ans - 1])
                if norm(wrong) == norm(fix):
                    errs.append("정답 밑줄이 원래 말과 같아요 — 틀린 형태로 바꿔야 해요")
    if kind in ("grammar:양자택일", "vocab:양자택일"):
        boxes = [t for t in toks if t["k"] == "box"]
        right = {b.get("label"): str(b.get("answer", "")) for b in q.get("boxes") or [] if isinstance(b, dict)}
        if [b["label"] for b in boxes] != ["(A)", "(B)", "(C)"] or any(len(b["opts"]) != 2 for b in boxes):
            errs.append("네모 [(A) 보기 / 보기] (A)(B)(C) 세 개, 보기 2개씩")
        elif any(right.get(b["label"]) not in b["opts"] for b in boxes):
            errs.append("boxes의 answer는 그 네모의 보기 중 하나 그대로")
        else:
            if norm(filled(toks, box=right)) != want:
                errs.append("네모마다 정답 보기를 넣은 글이 원문과 달라요")
            combos = q.get("combos")
            key = [right[b["label"]] for b in boxes]
            if not (_five(combos) and all(isinstance(r, list) and len(r) == 3 for r in combos)):
                errs.append("combos는 [A, B, C] 5줄")
            elif [r for r in combos].count(key) != 1 or not 1 <= ans <= 5 or combos[ans - 1] != key:
                errs.append("정답 조합(boxes의 answer)이 combos에 정확히 한 번, answer 자리에")
    if kind == "etc:순서":
        parts = q.get("parts") or {}
        order = [x.strip().strip("()") for x in str(q.get("order", "")).split("-")]
        if sorted(parts) != ["(A)", "(B)", "(C)"] or tuple(order) not in ORDER_CHOICES:
            errs.append("parts는 (A)(B)(C) 세 덩어리, order는 'C-A-B'처럼 (A-B-C는 안 됨)")
        elif norm(" ".join([q.get("given", "")] + [parts[f"({x})"] for x in order])) != want:
            errs.append("given + 정답 순서로 이은 글이 원문과 달라요")
    if kind == "etc:삽입":
        if _count(toks, "slot") != list(CIRCLED):
            errs.append("위치 ( ① )~( ⑤ )가 순서대로 하나씩")
        elif 1 <= ans <= 5:
            given = str(q.get("given") or "")
            rebuilt = []
            for t in toks:
                if t["k"] == "slot":
                    if t["label"] == CIRCLED[ans - 1]:
                        rebuilt.append(f" {given} ")
                elif t["k"] == "text":
                    rebuilt.append(t["t"])
            if not given or norm("".join(rebuilt)) != want:
                errs.append("주어진 문장을 정답 위치에 넣은 글이 원문과 달라요")
    if not q.get("why"):
        errs.append("why(풀이 줄)를 적어 주세요")
    return errs


# ---------------------------------------------------------------------------
# 문항으로
# ---------------------------------------------------------------------------
def _runs(toks: list[dict]) -> list[Run]:
    runs: list[Run] = []
    pending_num = ""
    for t in toks:
        k = t["k"]
        if k == "text":
            if pending_num:
                m = re.match(r"\s*(.*?[.!?][\"”’']?)(\s|$)(.*)", t["t"], re.S)
                sent, rest = (m.group(1), m.group(2) + m.group(3)) if m else (t["t"].strip(), "")
                runs.append(Run(kind="num", label=pending_num, text=sent))
                pending_num = ""
                if rest:
                    runs.append(Run(kind="text", text=rest))
            else:
                runs.append(Run(kind="text", text=t["t"]))
        elif k == "ul":
            runs.append(Run(kind="ul", label=t["label"], text=t["t"]))
        elif k == "box":
            runs.append(Run(kind="box", label=t["label"], options=t["opts"]))
        elif k == "blank":
            runs.append(Run(kind="blank", label=t["label"]))
        elif k == "slot":
            runs.append(Run(kind="slot", label=t["label"]))
        elif k == "num":
            pending_num = t["label"]
    return runs


def _why(q: dict) -> list[str]:
    w = q.get("why") or []
    return [str(x) for x in (w if isinstance(w, list) else [w]) if str(x).strip()][:4]


def _moved(lines: list[str], ans: int, k: int, n: int = 5) -> list[str]:
    """정답을 ans 자리에서 k 자리로 옮기면 나머지 선지는 순서를 지킨 채 밀린다.
    Claude가 쓴 해설의 ①~⑤도 같은 자리로 바꿔 적는다 (안 바꾸면 해설이 엉뚱한 선지를 가리킴)."""
    if ans == k or not (0 <= ans < n):
        return lines
    new = {}
    for i in range(n):
        if i == ans:
            new[i] = k
        else:
            j = i if i < ans else i - 1
            new[i] = j if j < k else j + 1
    table = str.maketrans({CIRCLED[i]: CIRCLED[new[i]] for i in range(n)})
    # '3번은 ···' · '1번, 2번' 처럼 숫자로 쓴 선지 번호도 (지문 출처 '교과서 6번'은 앞이 낱말이라 건드리지 않음)
    num = re.compile(r"(?<![\w.])(?<!과서 )(?<!고[123] )([1-5])번(?=[은는이가과와을를의도,·\s]|$)")
    return [num.sub(lambda m: CIRCLED[new[int(m.group(1)) - 1]], x.translate(table)) for x in lines]


def to_question(cell: str, q: dict, p: Passage, nxt) -> Question:
    """검사를 통과한 답 → Question. 객관식 선지는 정답 번호를 nxt()로 다시 배치한다."""
    kind = kind_of(cell)
    vtype, tlabel, mc_kind = VTYPE[kind]
    try:                                   # 순서 문항은 answer가 "B-C-A"처럼 올 수 있다 (dev51)
        ans = int(q.get("answer") or 0) - 1
    except (TypeError, ValueError):
        ans = -1
    toks = tokens(q.get("text", ""))
    base = dict(vtype=vtype, type_label=tlabel, source=p.ref, source_title=p.title,
                license=p.effective_license, foot=list(p.foot),
                meta={"generator": vtype, "craft": cell, "kind": mc_kind or None, "ai": True})
    lines = _why(q)
    if kind in ("gist", "topic", "title", "match", "mismatch", "blank", "etc:함축의미"):
        choices = [str(c) for c in q["choices"]]
        right = choices[ans]
        k = nxt()
        others = [c for i, c in enumerate(choices) if i != ans]
        choices = others[:k] + [right] + others[k:]
        lines = _moved(lines, ans, k)
        if kind == "blank":
            lines.append(f"빈칸 정답: `{right}`")
        return Question(stem=STEMS.get(kind, ""), body=[Paragraph(runs=_runs(toks))], choice_style="text",
                        choices=choices, answer=k, solution=Solution(answer_text=f"{CIRCLED[k]} {right}", lines=lines),
                        **base)
    if kind == "summary":
        rows = [list(map(str, r)) for r in q["combos"]]
        right = rows[ans]
        k = nxt()
        others = [r for i, r in enumerate(rows) if i != ans]
        rows = others[:k] + [right] + others[k:]
        lines = _moved(lines, ans, k)
        after = [Run(kind="blank", label=part) if part in ("(A)", "(B)") else Run(kind="text", text=part)
                 for part in re.split(r"(\(A\)|\(B\))", q["after"]) if part]
        return Question(stem=STEMS["summary"], body=[Paragraph(runs=_runs(toks))], after=[Paragraph(runs=after)],
                        choice_style="combo", combo_header=["(A)", "(B)"], combos=rows, answer=k,
                        solution=Solution(answer_text=f"{CIRCLED[k]} `{right[0]}` – `{right[1]}`", lines=lines), **base)
    if kind in ("grammar:양자택일", "vocab:양자택일"):
        rows = [list(map(str, r)) for r in q["combos"]]
        right = rows[ans]
        k = nxt()
        others = [r for i, r in enumerate(rows) if i != ans]
        rows = others[:k] + [right] + others[k:]
        lines = _moved(lines, ans, k)
        return Question(stem=STEMS[kind], body=[Paragraph(runs=_runs(toks))], choice_style="combo",
                        combo_header=["(A)", "(B)", "(C)"], combos=rows, answer=k,
                        solution=Solution(answer_text=f"{CIRCLED[k]} " + " – ".join(f"`{x}`" for x in right),
                                          lines=lines), **base)
    if kind == "etc:순서":
        order = tuple(x.strip().strip("()") for x in str(q["order"]).split("-"))
        k = ORDER_CHOICES.index(order)
        choices = [f"({x}) – ({y}) – ({z})" for x, y, z in ORDER_CHOICES]
        body = [Paragraph(label=lab, runs=[Run(kind="text", text=str(q["parts"][lab]))])
                for lab in ("(A)", "(B)", "(C)")]
        return Question(stem=STEMS[kind], given=[Paragraph(runs=[Run(kind="text", text=str(q["given"]))])], body=body,
                        choice_style="text", choices=choices, answer=k,
                        solution=Solution(answer_text=f"{CIRCLED[k]} {choices[k]}", lines=lines), **base)
    if kind == "etc:삽입":
        return Question(stem=STEMS[kind], given=[Paragraph(runs=[Run(kind="text", text=str(q["given"]))])],
                        body=[Paragraph(runs=_runs(toks))], choice_style="inline", choices=list(CIRCLED), answer=ans,
                        solution=Solution(answer_text=CIRCLED[ans], lines=lines), **base)
    if kind == "irrelevant":
        return Question(stem=STEMS[kind], body=[Paragraph(runs=_runs(toks))], choice_style="inline",
                        choices=list(CIRCLED), answer=ans, solution=Solution(answer_text=CIRCLED[ans], lines=lines),
                        **base)
    # 어법 · 어휘 밑줄
    wrong = next(t["t"] for t in toks if t["k"] == "ul" and t["label"] == CIRCLED[ans])
    return Question(stem=STEMS[kind], body=[Paragraph(runs=_runs(toks))], choice_style="inline",
                    choices=list(CIRCLED), answer=ans,
                    solution=Solution(answer_text=f"{CIRCLED[ans]} `{wrong}` → `{q['fix']}`", lines=lines), **base)


# ---------------------------------------------------------------------------
# 쓰기
# ---------------------------------------------------------------------------
@dataclass
class Got:
    questions: list[Question] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)       # (칸, 까닭)
    usage: dict = field(default_factory=dict)
    usd: float = 0.0
    calls: int = 0


def _parse(text: str) -> list[dict]:
    t = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if m:
        t = m.group(1)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise CraftError("Claude의 답에서 JSON을 찾지 못했어요")
    try:
        obj = C.loads_lenient(t[a:b + 1])
    except ValueError as e:
        raise CraftError(f"Claude의 답을 읽지 못했어요 ({e})") from e
    qs = obj.get("questions") if isinstance(obj, dict) else None
    if not isinstance(qs, list):
        raise CraftError("답에 questions 목록이 없어요")
    return [q for q in qs if isinstance(q, dict)]


def expand(counts: dict[str, int]) -> list[str]:
    """{칸: 개수} → 칸 목록 (화면 순서)."""
    return [c for c in CELLS for _ in range(max(0, int(counts.get(c, 0))))]


def write(client: C.ClaudeClient, model: str, p: Passage, want: list[str], planner: AnswerPlanner,
          progress=lambda m: None, hard: bool = False, focus: str = "") -> Got:
    got = Got()
    original = " ".join(p.en_plain(i) for i in range(1, len(p.sents) + 1))
    system = [{"type": "text", "text": system_text(hard), "cache_control": {"type": "ephemeral"}}]
    for start in range(0, len(want), CHUNK):
        todo = want[start:start + CHUNK]
        messages = [{"role": "user", "content": [{"type": "text", "text": task_text(p, todo, focus)}]}]
        done: dict[int, dict] = {}
        why: dict[int, str] = {}
        for rnd in range(FIX_ROUNDS + 1):
            progress(f"{p.ref}: {', '.join(label(c) for c in todo[:3])}{' …' if len(todo) > 3 else ''}"
                     + (" 쓰는 중" if rnd == 0 else f" 고쳐 쓰는 중 ({rnd})"))
            text, usage, stop = client.message(model=model, system=system, messages=messages, max_tokens=24000)
            got.calls += 1
            C.add_usage(got.usage, usage)
            got.usd = round(got.usd + C.cost_usd(model, usage), 4)
            try:
                answers = _parse(text)
            except CraftError as e:
                answers, err = [], str(e) + (" (답이 길어 잘림)" if stop == "max_tokens" else "")
                for i in range(len(todo)):
                    if i not in done:
                        why[i] = err
            pending = [i for i in range(len(todo)) if i not in done]
            pool = {i: [] for i in pending}
            for a in answers:                                  # 칸 이름으로 짝짓기 (같은 칸 여러 개는 순서대로)
                for i in pending:
                    if todo[i] == a.get("key") and not pool[i]:
                        pool[i].append(a)
                        break
            fixes = []
            for i in pending:
                if not pool[i]:
                    why.setdefault(i, "답에 이 칸이 없어요")
                    fixes.append(f"- {i + 1}번째 ({todo[i]}): 답에 없어요 — 써 주세요")
                    continue
                errs = verify(todo[i], pool[i][0], original)
                if errs:
                    why[i] = " / ".join(errs)
                    fixes.append(f"- {i + 1}번째 ({todo[i]}): " + " / ".join(errs))
                else:
                    done[i] = pool[i][0]
                    why.pop(i, None)
            if not fixes or rnd == FIX_ROUNDS:
                break
            messages += [{"role": "assistant", "content": [{"type": "text", "text": text}]},
                         {"role": "user", "content": [{"type": "text", "text":
                          "검사에서 아래 칸이 걸렸어요. 걸린 칸만 고쳐서 같은 형식의 JSON으로 다시 주세요 "
                          "(key는 그대로):\n"
                          + "\n".join(fixes)}]}]
        for i, cell in enumerate(todo):
            if i in done:
                try:                       # 한 문항이 이상해도 묶음 전체를 버리지 않는다 (dev51)
                    q = to_question(cell, done[i], p, planner.next)
                except Exception as e:     # noqa: BLE001
                    got.failed.append((cell, f"문항으로 바꾸지 못했어요 ({type(e).__name__})"))
                    continue
                if q.choice_style in ("text", "combo"):
                    planner.commit(q.answer)
                q.qid = question_id(q)
                got.questions.append(q)
            else:
                got.failed.append((cell, why.get(i, "만들지 못했어요")))
    return got


def estimate(n: int, model: str) -> float:
    return round(n * EST_Q.get(model, max(EST_Q.values())), 3)


HARD_PCTS = (0, 10, 20, 30, 50, 100)      # 고난도 비중(%) — 화면 고르기


def exam_plan(n_passages: int, cells: list[str], seed: int) -> list[list[str]]:
    """실전 시험지형(dev57): 칸 목록(시험지 전체) → 지문마다 칸 목록. 지문마다 문항 수가 고르고(차이 1 이하),
    한 지문에 같은 유형(gist · grammar …)이 겹치지 않게 나눈다. 같은 날 · 같은 묶음이면 같은 배치."""
    rng = random.Random(f"{seed}:exam")
    plan: list[list[str]] = [[] for _ in range(max(1, n_passages))]
    todo = list(cells)
    rng.shuffle(todo)
    todo.sort(key=lambda c: -sum(x.split(":")[0] == c.split(":")[0] for x in cells))   # 많은 유형부터 흩뿌림
    for c in todo:
        kind = c.split(":")[0]
        low = min(len(x) for x in plan)
        pool = [i for i, x in enumerate(plan) if len(x) == low and all(y.split(":")[0] != kind for y in x)]
        if not pool:
            pool = [i for i, x in enumerate(plan) if all(y.split(":")[0] != kind for y in x)] or \
                   [i for i, x in enumerate(plan) if len(x) == low]
        plan[rng.choice(pool)].append(c)
    rank = {c: n for n, c in enumerate(CELLS)}
    return [sorted(x, key=lambda c: rank.get(c, 0)) for x in plan]


def hard_pairs(plan: list[list[str]], pct: int, seed: int) -> set[tuple[int, int]]:
    """칸 수가 지문마다 다른 계획(실전형)에서 전체의 pct%를 고난도로 — (지문 번호, 칸 번호)."""
    pairs = [(i, j) for i, x in enumerate(plan) for j in range(len(x))]
    k = round(len(pairs) * max(0, min(100, pct)) / 100)
    return set(random.Random(f"{seed}:hard").sample(pairs, k)) if k else set()


def hard_slots(n_passages: int, n_want: int, pct: int, seed: int) -> set[tuple[int, int]]:
    """전체 문항(지문 × 칸) 가운데 pct%만 고난도로 — (지문 번호, 칸 번호) 집합. 지문 · 유형에 고르게 흩뿌린다."""
    total = n_passages * n_want
    k = round(total * max(0, min(100, pct)) / 100)
    if k <= 0:
        return set()
    if k >= total:
        return {(i, j) for i in range(n_passages) for j in range(n_want)}
    rng = random.Random(f"{seed}:hard")
    # 칸(유형)마다 고르게: 칸 번호를 돌려 가며 지문을 섞어 고른다
    order = [(i, j) for j in rng.sample(range(n_want), n_want) for i in rng.sample(range(n_passages), n_passages)]
    cols = [order[j * n_passages:(j + 1) * n_passages] for j in range(n_want)]
    picked, r = [], 0
    while len(picked) < k:
        for col in cols:
            if r < len(col) and len(picked) < k:
                picked.append(col[r])
        r += 1
    return set(picked)


def write_mixed(client: C.ClaudeClient, model: str, p: Passage, want: list[str], hard_idx: set[int],
                planner: AnswerPlanner, progress=lambda m: None, focus: str = "") -> Got:
    """한 지문에서 일부 칸만 고난도로 — 보통 칸 · 고난도 칸을 따로 부르고 합친다 (보통 다음 고난도)."""
    normal = [c for j, c in enumerate(want) if j not in hard_idx]
    hard = [c for j, c in enumerate(want) if j in hard_idx]
    out = Got()
    for cells, h in ((normal, False), (hard, True)):
        if not cells:
            continue
        g = write(client, model, p, cells, planner, progress=progress, hard=h, focus=focus)
        out.questions += g.questions
        out.failed += g.failed
        out.usd += g.usd
        out.calls += g.calls
        for k2, v in (g.usage or {}).items():
            out.usage[k2] = out.usage.get(k2, 0) + v if isinstance(v, (int, float)) else v
    return out


def new_planner(seed: int) -> AnswerPlanner:
    return AnswerPlanner(random.Random(f"{seed}:craft"))
