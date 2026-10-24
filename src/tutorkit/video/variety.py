"""같은 말이 자꾸 들리지 않게 — 말머리 돌려 쓰기 · 이미 읽어 준 말은 소리 없이 자막으로만.

    pick(말머리 표, 번호, …)       번호(1부터)에 맞는 말머리 — 같은 번호는 늘 같은 말 (지문을 고쳐도 다른 자리는 그대로)
    sentences(글)                  내레이션을 문장 단위로 (`영어` 표기 안에서는 나누지 않는다)
    runs(글, heard)                문장 단위로 [(이미 읽었나, 글), …] — 대본 만들기(script._said)가 쓴다
    repeated(대본)                 아직 소리 내어 두 번 읽는 문장 (규칙 M716 · 측정)

원칙 (docs/VIDEO.md '같은 말 줄이기'):
- 설명은 지문 데이터(해석 · 근거 · 요지)에서만 온다 — 여기서 새 설명을 지어내지 않는다.
  돌려 쓰는 것은 '여기, X!' 같은 말머리뿐이고, 표의 첫 말이 예전 말 그대로라서 첫 등장은 바뀌지 않는다.
- 말머리는 조사(이/가 · 은/는 · 예요/이에요)가 받침에 따라 달라지는 `영어` 낱말 뒤에 붙이지 않는다 —
  합성기가 받침을 모르고 읽는다.
"""

from __future__ import annotations

import re

from .. import markup
from .model import Beat, Script

# ---------------------------------------------------------------------------
# 말머리 표 — 같은 뜻의 말을 돌려 쓴다. 첫 번째 말은 예전 말 그대로.
# ---------------------------------------------------------------------------
SENTENCE_OPEN = ("{n}번 문장.", "다음은 {n}번 문장이에요.", "{n}번 문장, 볼게요.", "이어서 {n}번 문장이에요.",
                 "{n}번 문장을 읽어 봐요.", "자, {n}번 문장.")
POINT_HEAD = ("여기, `{t}`!", "`{t}`, 이 부분이에요.", "`{t}`에 주목해요.", "`{t}` 부분을 볼게요.")
QUIZ_LEAD = ("퀴즈!", "하나 더, 퀴즈!", "이번에도 퀴즈!", "퀴즈 하나 더!")
QUIZ_REDO = ("다시 풀어 볼까요?", "한 번 더 풀어 봐요.", "다시 도전해 봐요!", "이번에는 맞혀 봐요.")
ANSWER_HEAD = ("정답은 {a}!", "정답, {a}!", "답은 {a}!", "자, 정답은 {a}!")
FLOW_LEAD = ("정리하면,", "여기까지 정리하면,", "흐름을 정리하면,")
FLOW_HEAD = ("{r}번 문장,", "이어서 {r}번 문장,", "그리고 {r}번 문장,")
WHOLE_SENTENCE = ("문장 전체로 다시 볼게요.", "이번에는 문장 전체로 볼게요.", "문장 전체로 확인해요.")
REMEMBER = ("`{t}`, 이 자리를 기억해 두세요.", "이 자리에는 `{t}`, 기억해 두세요.", "`{t}` 자리, 꼭 기억해 두세요.",
            "`{t}`, 잊지 말고 기억해 두세요.")

MIN_REPEAT = 12          # 이보다 짧은 말('정답은 ②!' 같은)은 우연히 같을 수 있어 반복으로 안 센다 (글자 수, 공백 포함)
MUTE_CPS = 14.0          # 이미 들은 말을 자막으로만 보여 줄 때 훑어 읽는 속도 (글자/초) — 처음 읽는 속도(7)의 두 배
MUTE_MIN, MUTE_MAX = 1.4, 3.2

_END = re.compile(r"(?<=[.!?])\s+")
_STRIP = re.compile(r"[\W_]+")
_HEAD = re.compile(r"^[^,]{1,16},\s+(?=\S)")        # '3번 문장, ' · '정리하면, ' 같은 짧은 말머리


def pick(table: tuple[str, ...], no: int, heard: set[str] | None = None, **kw: str) -> str:
    """번호(1부터)에 맞는 말머리. 번호가 표 길이를 넘으면 처음부터 다시 돈다.

    heard(앞에서 소리로 읽은 문장)를 주면, 그 말이 이미 나왔을 때(같은 낱말을 가리키는 포인트가 또 나온 경우 등)
    표의 다음 말로 넘어간다 — 같은 말머리를 같은 낱말에 두 번 쓰지 않는다."""
    for i in range(len(table)):
        text = table[(no - 1 + i) % len(table)].format(**kw)
        if heard is None or not is_long(text) or key(text) not in heard:
            return text
    return table[(no - 1) % len(table)].format(**kw)


def _plain(s: str) -> str:
    try:
        return markup.plain(s)
    except markup.MarkupError:
        return s


def sentences(text: str) -> list[str]:
    """문장 끝(. ! ?)에서 나눈다 — `영어` 표기 안에서는 나누지 않는다."""
    parts, last = [], 0
    for m in _END.finditer(text):
        if text[: m.start()].count("`") % 2 == 0:
            parts.append(text[last: m.start()])
            last = m.end()
    parts.append(text[last:])
    return [x for x in parts if x]


def key(sentence: str) -> str:
    """같은 말인지 비교하는 모양 — 글자와 숫자만 (공백 · 문장 부호 · `백틱` 무시, 영어는 소문자)."""
    return _STRIP.sub("", _plain(sentence)).lower()


def is_long(sentence: str) -> bool:
    """반복으로 셀 만큼 긴 말인가 (MIN_REPEAT자 이상)."""
    return len(_plain(sentence)) >= MIN_REPEAT


def glance(text: str) -> float:
    """이미 들은 말을 자막으로만 보여 줄 시간(초) — 훑어 읽을 만큼, 너무 짧지도 길지도 않게."""
    return round(min(MUTE_MAX, max(MUTE_MIN, len(_plain(text)) / MUTE_CPS)), 2)


def runs(text: str, heard: set[str]) -> list[tuple[bool, str]]:
    """text를 문장 단위로 보고 [(이미 읽었나, 글), …] — 이어지는 같은 쪽끼리 묶는다.

    heard = 앞에서 소리로 읽은 문장의 key 집합. 이번에 새로 읽는 긴 문장은 heard에 적어 둔다
    (그래서 뒤에서 또 나오면 '읽었음')."""
    out: list[tuple[bool, str]] = []
    for u in sentences(text):
        long_, k = is_long(u), key(u)
        quiet = long_ and k in heard
        if long_ and not quiet:
            heard.add(k)
        if out and out[-1][0] == quiet:
            out[-1] = (quiet, f"{out[-1][1]} {u}")
        else:
            out.append((quiet, u))
    return out


# ---------------------------------------------------------------------------
# 검사 · 측정 — 대본(손으로 고친 것 포함)에서 소리 내어 두 번 읽는 문장
# ---------------------------------------------------------------------------
def counted(beat: Beat) -> bool:
    """반복을 따질 비트인가 — 해설 내레이션만. 인물 대사(영어) · 직접 고친 발음(spoken)은 뺀다.

    해석(`ko`)과 영어 띠(`en:K`)를 읽는 비트는 지문 자체의 내용이고, 퀴즈·질문을 내는 비트('어법상 맞는 것은?')는
    문제 그 자체라서 — 같은 말이 또 나와도 다시 읽는 게 맞다."""
    if not beat.say or beat.mute or beat.speaker or beat.spoken:
        return False
    return not any(d in ("ko", "show:quiz", "ask") or d.startswith("en:") for d in beat.do)


def _keys(sentence: str) -> set[str]:
    """한 문장의 비교 모양들 — 짧은 말머리('3번 문장, ')가 붙어 있으면 그것을 뗀 모양도."""
    out = {key(sentence)}
    m = _HEAD.match(sentence)
    if m and is_long(sentence[m.end():]):
        out.add(key(sentence[m.end():]))
    return out


def repeated(script: Script) -> list[tuple[int, int, str]]:
    """소리 내어 두 번 이상 읽는 문장 — (장면 번호, 비트 번호, 문장). 처음 읽는 것은 세지 않는다."""
    heard: set[str] = set()
    out: list[tuple[int, int, str]] = []
    for si, sc in enumerate(script.scenes):
        for bi, b in enumerate(sc.beats):
            if not b.say or b.mute or b.speaker:
                continue
            for u in sentences(b.say):
                if not is_long(u):
                    continue
                ks = _keys(u)
                if counted(b) and ks & heard:
                    out.append((si, bi, u))
                else:
                    heard |= ks
    return out
