"""말할 글 다듬기 — 화면 글(내레이션) → 음성 합성기가 읽을 글.

    segments("정답은 ① `less`! 2번 문장에서 나와요.")
      → [("ko", "정답은 일 번"), ("en", "less!"), ("ko", "이 번 문장에서 나와요.")]

- 영어 구절(`백틱`)과 한글 속 영어 낱말은 en, 나머지는 ko로 나눈다 (언어마다 따로 읽어 이어 붙인다).
- 한국어 쪽의 숫자·기호는 읽는 말로 바꾼다: ①→일 번, 2번→이 번, 1~4번→일 번부터 사 번, 3문제→세 문제, %→퍼센트,
  한글 속 알파벳 한 글자는 이름으로 ((A)-(C)-(B) → 에이, 씨, 비).
- 영어 쪽의 줄임말은 풀어 읽는다: Mr. → Mister, Dr. → Doctor, e.g. → for example …
- 발음 사전(data/voices.json의 lexicon)은 나누기 전에 적용한다 — 모든 대본에서 같은 말을 같은 방식으로.
- 그래도 어색하면 대본 JSON의 그 비트에 "spoken"(읽을 글)을 적는다 — 그 글을 그대로 읽는다.
"""

from __future__ import annotations

import re

from .. import markup

_DIG = "영일이삼사오육칠팔구"
_NATIVE = ["", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉"]
_TENS = ["", "열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔"]
# 고유어 수사로 읽는 단위 (바로 붙어 있을 때). '번'은 '2번 문장'처럼 번호로 쓰므로 한자어로 읽는다.
NATIVE_COUNTERS = ("번째", "가지", "마리", "시간", "문제", "문장", "단어", "군데", "개", "명", "살", "줄", "곳")
_CIRCLED = {chr(0x2460 + i): i + 1 for i in range(20)}          # ①~⑳
_COUNTER = "|".join(NATIVE_COUNTERS + ("번",))
_RANGE = re.compile(rf"(\d+)\s*[~〜–-]\s*(\d+)\s*({_COUNTER})?")
_NUM = re.compile(rf"(\d+(?:\.\d+)?)\s*({_COUNTER}|%)?")
_LATIN = re.compile(r"[A-Za-z][A-Za-z'’]*(?:[\s-]+[A-Za-z][A-Za-z'’]*)*")
_HANGUL = re.compile(r"[가-힣]")
_SPACES = re.compile(r"\s+")
# 한글 속 알파벳 한 글자 (앞뒤가 알파벳이 아닐 때) → 이름
_LETTER_NAMES = ("에이 비 씨 디 이 에프 지 에이치 아이 제이 케이 엘 엠 엔 오 피 큐 알 에스 티 유 브이 더블유 "
                 "엑스 와이 제트").split()
LETTER_KO = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", _LETTER_NAMES, strict=True))
_LETTER = re.compile(r"(?<![A-Za-z])([A-Z])(?![A-Za-z'’])")
# 영어 줄임말 → 읽는 말 (합성기가 글자를 하나씩 읽거나 마침표에서 끊지 않게)
EN_ABBR = [(r"\bMr\.", "Mister"), (r"\bMrs\.", "Missus"), (r"\bMs\.", "Miz"), (r"\bDr\.", "Doctor"),
           (r"\be\.g\.", "for example"), (r"\bi\.e\.", "that is"), (r"\betc\.", "et cetera"),
           (r"\bvs\.", "versus")]
_LATIN_ONLY = re.compile(r"^[A-Za-z][A-Za-z .'’-]*$")
# '번' 뒤 조사 (받침 ㄴ에 맞는 꼴로): ②와 → 이 번과, ③는 → 삼 번은
_AFTER_N = {"와": "과", "과": "과", "는": "은", "은": "은", "가": "이", "이": "이", "를": "을", "을": "을",
            "로": "으로", "으로": "으로", "예요": "이에요", "이에요": "이에요", "야": "이야", "이야": "이야",
            "랑": "이랑", "이랑": "이랑", "도": "도", "만": "만", "의": "의", "에": "에", "부터": "부터",
            "까지": "까지"}
_PARTICLES = "|".join(sorted(_AFTER_N, key=len, reverse=True))


def sino(n: int) -> str:
    """한자어 수사: 0~9999만. 1은 십·백·천·만 앞에서 생략 (십, 백, 천, 만)."""
    if n == 0:
        return "영"
    out = []
    for big, word in ((10**8, "억"), (10**4, "만")):
        if n >= big:
            head, n = divmod(n, big)
            out.append(("" if head == 1 and word == "만" else _below(head)) + word)
    if n:
        out.append(_below(n))
    return "".join(out)


def _below(n: int) -> str:
    s = []
    for unit, word in ((1000, "천"), (100, "백"), (10, "십")):
        d, n = divmod(n, unit)
        if d:
            s.append(("" if d == 1 else _DIG[d]) + word)
    if n:
        s.append(_DIG[n])
    return "".join(s)


def native(n: int, counter: str = "") -> str:
    """고유어 수사 (1~99, 단위 앞 형태): 한·두·세·네·스무 … 그 밖의 수는 한자어로."""
    if not 1 <= n <= 99:
        return sino(n)
    if n == 1 and counter == "번째":
        return "첫"
    tens, ones = divmod(n, 10)
    if tens == 2 and ones == 0:
        return "스무"
    return _TENS[tens] + _NATIVE[ones]


def _num(text: str, counter: str | None) -> str:
    if "." in text:
        whole, frac = text.split(".", 1)
        word = sino(int(whole)) + " 점 " + " ".join(_DIG[int(c)] for c in frac)
    elif counter in NATIVE_COUNTERS:
        word = native(int(text), counter)
    else:
        word = sino(int(text))
    if counter == "%":
        return word + " 퍼센트"
    return f"{word} {counter}" if counter else word


_PAREN_PARTICLE = re.compile(r"([가-힣])\(([^()]*)\)([가-힣]{1,2})(?=[\s,.!?]|$)")


def move_parens(text: str) -> str:
    """'안도감(relief)은' → '안도감은 (relief)' — 괄호 속 말을 조사 뒤로 (조사가 따로 떨어져 읽히지 않게)."""
    return _PAREN_PARTICLE.sub(r"\1\3 (\2)", text)


def normalize_ko(text: str) -> str:
    """한국어 쪽 글 → 읽는 말 (숫자·기호 · 알파벳 한 글자)."""
    text = re.sub(r"\(([A-Za-z0-9])\)", r"\1", text)          # (A) · (1) → 괄호 없이 (쉼표로 끊기지 않게)
    text = re.sub(r"([①-⑳])\s*[~〜–-]\s*([①-⑳])(\s*번)?",                    # ①~⑤ → 일 번부터 오 번
                  lambda m: f" {sino(_CIRCLED[m.group(1)])} 번부터 {sino(_CIRCLED[m.group(2)])} 번 ", text)
    text = re.sub(rf"([①-⑳])(\s*번)?({_PARTICLES})?",                           # ③ · ③번 · ②와 → 삼 번 · 이 번과
                  lambda m: f" {sino(_CIRCLED[m.group(1)])} 번{_AFTER_N.get(m.group(3) or '', '')} ", text)
    text = _RANGE.sub(lambda m: f"{_num(m.group(1), m.group(3))}부터 {_num(m.group(2), m.group(3))}", text)
    text = _NUM.sub(lambda m: _num(m.group(1), m.group(2)), text)
    text = _LETTER.sub(lambda m: LETTER_KO[m.group(1)], text)
    for a, b in (("(", ", "), (")", ", "), ("[", ", "), ("]", ", "), ("·", ", "), ("—", ", "), ("–", ", "), ("-", ", "),
                 ("→", ", "), ("/", ", "), ("~", "… "), ("‘", ""), ("’", ""), ("“", ""), ("”", ""), ('"', ""),
                 ("'", ""), ("「", ""), ("」", ""), ("『", ""), ("』", "")):
        text = text.replace(a, b)
    return _tidy(text)


def normalize_en(text: str) -> str:
    for pat, word in EN_ABBR:
        text = re.sub(pat, word, text)
    for a, b in (("→", " to "), ("~", " "), ("/", ", "), ("—", ", "), ("(", ", "), (")", ", "), ("[", ", "),
                 ("]", ", "), ("“", '"'), ("”", '"'), ("’", "'"), ("‘", "'")):
        text = text.replace(a, b)
    return _tidy(text)


def _tidy(text: str) -> str:
    text = _SPACES.sub(" ", text)
    text = re.sub(r"\s+([,.!?])", r"\1", text)
    text = re.sub(r",(\s*,)+", ",", text)
    text = re.sub(r"([.!?])\s*,", r"\1", text)
    return text.strip().lstrip(", ").strip()


def _raw_segments(say: str) -> list[tuple[str, str]]:
    try:
        nodes = markup.parse(say)
    except markup.MarkupError:
        nodes = None
    out: list[tuple[str, str]] = []
    if nodes is None:
        parts = [("text", say)]
    else:
        parts = [("en" if nd.kind == markup.EN else "text", nd.plain()) for nd in nodes]
    for kind, text in parts:
        if kind == "en" and not _HANGUL.search(text):
            out.append(("en", text))
            continue
        pos = 0
        for m in _LATIN.finditer(text):           # 한글 속 영어 낱말 (2글자 이상)
            if len(m.group(0).replace(" ", "")) < 2:
                continue
            out.append(("ko", text[pos:m.start()]))
            out.append(("en", m.group(0)))
            pos = m.end()
        out.append(("ko", text[pos:]))
    return out


def apply_lexicon(text: str, lexicon: list[tuple[str, str]] | None) -> str:
    """발음 사전 — 영어 낱말(알파벳만)은 낱말 경계에서 대소문자 상관없이, 그 밖에는 글자 그대로 바꾼다."""
    for src, dst in lexicon or []:
        src = src.strip()
        if not src:
            continue
        if _LATIN_ONLY.match(src):
            text = re.sub(rf"(?<![A-Za-z]){re.escape(src)}(?![A-Za-z])", lambda m, d=dst: d, text, flags=re.I)
        else:
            text = text.replace(src, dst)
    return text


def segments(say: str, lexicon: list[tuple[str, str]] | None = None) -> list[tuple[str, str]]:
    """내레이션 → [(언어, 읽을 글)]. 같은 언어는 합치고, 문장 부호는 앞 조각에 붙인다."""
    merged: list[list[str]] = []
    for lang, text in _raw_segments(move_parens(apply_lexicon(say, lexicon))):
        if merged and lang == "ko" and merged[-1][0] == "en":
            lead = re.match(r"[\s]*[!?.,…]+", text)          # 영어 뒤에 붙은 '!', ', '는 영어 조각으로
            if lead:
                merged[-1][1] += lead.group(0).strip()
                text = text[lead.end():]
        if not text:
            continue
        if merged and merged[-1][0] == lang:
            merged[-1][1] += text
        elif lang == "ko" and not _HANGUL.search(text) and not re.search(r"\d|[①-⑳]", text) and merged:
            merged[-1][1] += text                 # "!", ". " 같은 문장 부호는 앞(영어) 조각에
        else:
            merged.append([lang, text])
    out = []
    for lang, text in merged:
        norm = normalize_ko(text) if lang == "ko" else normalize_en(text)
        if re.search(r"[0-9A-Za-z가-힣]", norm):
            out.append((lang, norm))
    return out


def syllables(segs: list[tuple[str, str]]) -> int:
    """음절 수 (한글 글자 + 영어 낱말의 모음 묶음) — 말 빠르기 검사용."""
    n = 0
    for lang, text in segs:
        n += len(_HANGUL.findall(text))
        if lang == "en":
            for w in re.findall(r"[A-Za-z']+", text):
                groups = re.findall(r"[aeiouy]+", w.lower())
                k = len(groups) - (1 if w.lower().endswith("e") and len(groups) > 1 else 0)
                n += max(1, k)
    return n
