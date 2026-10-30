"""인라인 마크업 — 데이터 문자열 안의 표기를 트리로 파싱한다.

    [[n|표현]]   출제 포인트 n번 위치 (02 대조: 밑줄 + 번호표)
    <<표현>>     정답 반영 부분 (빈칸 정답, 고친 어법, 삽입 문장)
    {정답}       출제 형태 안의 정답 선택지
    `영어`       한국어 문장 속 영어 구절 (영문 글꼴로 표시)

원칙: 데이터에는 HTML을 쓰지 않는다. 어떻게 보일지는 render 계층이 정한다.
v1 정규식 치환과 달리 중첩(<<... [[5|...]] ...>>)과 짝 오류를 정확히 잡는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

TEXT, TAG, FIX, OK, EN = "text", "tag", "fix", "ok", "en"
_CLOSE = {TAG: "]]", FIX: ">>", OK: "}", EN: "`"}
_TAG_OPEN = re.compile(r"\[\[(\d+)\|")


@dataclass
class Node:
    kind: str
    text: str = ""
    n: int | None = None
    children: list[Node] = field(default_factory=list)

    def plain(self) -> str:
        return self.text if self.kind == TEXT else "".join(c.plain() for c in self.children)


class MarkupError(ValueError):
    """짝이 맞지 않거나 형식이 틀린 마크업."""

    def __init__(self, message: str, pos: int, source: str = ""):
        snippet = source[max(0, pos - 12) : pos + 12] if source else ""
        super().__init__(f"{message} (위치 {pos}{', …' + snippet + '…' if snippet else ''})")
        self.pos = pos


def parse(s: str) -> list[Node]:
    """문자열을 마크업 트리로 바꾼다. 짝이 안 맞으면 MarkupError."""
    root = Node("root")
    stack: list[Node] = [root]
    buf: list[str] = []
    i = 0

    def flush() -> None:
        if buf:
            stack[-1].children.append(Node(TEXT, "".join(buf)))
            buf.clear()

    def push(node: Node) -> None:
        flush()
        stack[-1].children.append(node)
        stack.append(node)

    while i < len(s):
        top = stack[-1]
        closer = _CLOSE.get(top.kind)
        if closer and s.startswith(closer, i):
            flush()
            stack.pop()
            i += len(closer)
            continue
        if s.startswith("[[", i):
            m = _TAG_OPEN.match(s, i)
            if not m:
                raise MarkupError("'[[' 뒤에 '번호|'가 없음", i, s)
            push(Node(TAG, n=int(m.group(1))))
            i = m.end()
            continue
        if s.startswith("<<", i):
            push(Node(FIX))
            i += 2
            continue
        if s[i] == "{":
            push(Node(OK))
            i += 1
            continue
        if s[i] == "`":
            push(Node(EN))
            i += 1
            continue
        for stray in ("]]", ">>", "}"):
            if s.startswith(stray, i):
                raise MarkupError(f"짝이 없는 닫는 표기 '{stray}'", i, s)
        buf.append(s[i])
        i += 1

    flush()
    if len(stack) > 1:
        raise MarkupError(f"닫히지 않은 표기 — '{_CLOSE[stack[-1].kind]}' 필요", len(s), s)
    return root.children


def plain(s: str) -> str:
    """마크업을 모두 걷어낸 순수 텍스트."""
    return "".join(n.plain() for n in parse(s))


@dataclass
class Spans:
    """순수 텍스트와, 그 안에서 각 마크업이 차지하는 [start, end) 구간."""

    text: str
    tags: dict[int, tuple[int, int]]
    fixes: list[tuple[int, int]]


def spans(s: str) -> Spans:
    tags: dict[int, tuple[int, int]] = {}
    fixes: list[tuple[int, int]] = []
    out: list[str] = []

    def walk(nodes: list[Node]) -> None:
        for nd in nodes:
            if nd.kind == TEXT:
                out.append(nd.text)
                continue
            start = sum(map(len, out))
            walk(nd.children)
            end = sum(map(len, out))
            if nd.kind == TAG and nd.n is not None:
                tags[nd.n] = (start, end)
            elif nd.kind == FIX:
                fixes.append((start, end))

    walk(parse(s))
    return Spans("".join(out), tags, fixes)


def tags_in(s: str) -> list[tuple[int, str]]:
    """문자열 안의 번호표 [[n|표현]]를 등장 순서대로 (n, 표현)으로."""
    found: list[tuple[int, str]] = []

    def walk(nodes: list[Node]) -> None:
        for nd in nodes:
            if nd.kind == TAG and nd.n is not None:
                found.append((nd.n, nd.plain()))
            walk(nd.children)

    walk(parse(s))
    return found


def contains(s: str, kind: str) -> bool:
    def walk(nodes: list[Node]) -> bool:
        return any(nd.kind == kind or walk(nd.children) for nd in nodes)

    return walk(parse(s))


# ---------------------------------------------------------------------------
# v1 데이터에 섞여 있던 HTML 표기 → v2 마크업
# ---------------------------------------------------------------------------
_LEGACY = [
    (re.compile(r"<span class=['\"]en['\"]>(.*?)</span>", re.S), r"`\1`"),
    (re.compile(r"<span class=['\"]ko['\"]>(.*?)</span>", re.S), r"\1"),
    (re.compile(r"<i>(.*?)</i>", re.S), r"`\1`"),
]
# 진짜 HTML 태그 이름만 — 해석 속 〈Minority Report〉 같은 꺾쇠 제목(<Minority Report>)은 태그가 아니다 (2026-10-30)
_HTML_NAMES = ("a|abbr|b|big|blockquote|br|code|del|div|em|font|h[1-6]|hr|i|img|ins|kbd|li|mark|ol|p|pre|q|s|"
               "small|span|strike|strong|sub|sup|table|tbody|td|th|thead|tr|tt|u|ul")
_ANY_TAG = re.compile(rf"</?(?:{_HTML_NAMES})(?:\s[^<>]*)?/?>", re.I)


def upgrade_legacy_html(s: str) -> tuple[str, int]:
    """v1의 <span class='en'> 등을 v2 마크업으로 바꾼다. (결과, 바꾼 개수)."""
    count = 0
    for pat, rep in _LEGACY:
        s, k = pat.subn(rep, s)
        count += k
    return s, count


def html_tags(s: str) -> list[str]:
    """문자열에 남아 있는 HTML 태그 목록 (<<마크업>>은 태그로 보지 않는다)."""
    masked = s.replace("<<", "\x00\x00").replace(">>", "\x01\x01")
    return [m.group(0) for m in _ANY_TAG.finditer(masked)]
