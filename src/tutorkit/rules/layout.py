"""L4xx — 레이아웃·디자인 규칙. 렌더링 결과(render.Rendered)를 검사한다.

  * 위치 검사는 WeasyPrint의 앵커(요소 id → 쪽 번호)로 한다 — PDF 글자 검색보다 정확하다.
  * 색은 완성된 PDF에서, 테두리·여백은 템플릿 CSS에서 확인한다.
"""

from __future__ import annotations

import io
import re

import tinycss2

from . import Finding, Scope, Severity, rule

D = Scope.DOCUMENT

# 넉넉한 여백 — 기준값 (내신 자료 확정 사항: '다닥다닥 붙어 답답하면 안 됨')
MIN_PAGE_MARGIN_MM = 15.0
MIN_BODY_LINE_HEIGHT = 1.6
MIN_PASSAGE_LINE_HEIGHT = 1.8

# 지문을 감싸는 요소 (테두리 박스 금지 대상) — 문서 종류별
PASSAGE_CONTAINERS = {
    "naesin": ("psg", "block", "full"),
    "variants": ("q", "vbody", "vpsg", "given", "chunk", "after"),
}
PASSAGE_TEXT = {"naesin": ("full",), "variants": ("vbody",)}

# 학생용·문제 쪽에 나오면 안 되는 정답 표시
ANSWER_CLASSES = {
    "naesin": ("ok", "sans", "done", "why"),
    "variants": ("is-answer", "ok", "why"),
}


def _page(r, anchor: str) -> int | None:
    return r.anchors.get(anchor)


# ---------------------------------------------------------------------------
# 앵커 기반 위치 검사
# ---------------------------------------------------------------------------
@rule("L401", "문장별 대조(02)는 지문마다 2쪽째에서 시작", severity=Severity.ERROR, scope=D,
      principle="섹션은 항상 같은 자리 — 1쪽 완성 지문 + 핵심 정리 / 2쪽부터 문장별 대조", applies_to=("naesin",))
def sec02_on_page2(r, ctx):
    for i, unit in enumerate(r.units):
        start, s02 = _page(r, f"p{i}-start"), _page(r, f"p{i}-s02")
        if start is None or s02 is None:
            yield Finding("위치 표지(앵커)를 찾지 못함", where=unit)
        elif s02 != start + 1:
            yield Finding(f"02가 {s02 - start + 1}쪽째에 시작", where=unit,
                          hint="완성 지문이 1쪽을 넘침 — 지문 줄 간격·핵심 정리 위치를 자동 맞춤이 못 고친 경우")


@rule("L402", "출제 포인트(03)는 마지막 한 쪽에 모두", severity=Severity.ERROR, scope=D,
      principle="섹션은 항상 같은 자리 — 마지막 한 쪽 출제 포인트", applies_to=("naesin",))
def sec03_last_page(r, ctx):
    for i, unit in enumerate(r.units):
        s03, end = _page(r, f"p{i}-s03"), _page(r, f"p{i}-end")
        if s03 is None or end is None:
            yield Finding("위치 표지(앵커)를 찾지 못함", where=unit)
        elif s03 != end:
            yield Finding(f"03이 {end - s03 + 1}쪽에 걸침", where=unit, hint="출제 포인트를 줄이거나 근거를 다듬기")


@rule("L407", "문항 하나가 두 쪽에 걸치지 않음", severity=Severity.ERROR, scope=D,
      principle="문제는 한눈에 — 지문과 선지가 갈라지면 풀이 흐름이 끊긴다", applies_to=("variants",))
def question_one_page(r, ctx):
    for i, unit in enumerate(r.units):
        a, b = _page(r, f"q{i}-start"), _page(r, f"q{i}-end")
        if a is None or b is None:
            yield Finding("위치 표지(앵커)를 찾지 못함", where=unit)
        elif a != b:
            yield Finding(f"{a + 1}~{b + 1}쪽에 걸침", where=unit, hint="--per-page 1로 바꾸거나 지문을 나누기")


# ---------------------------------------------------------------------------
# PDF 색 검사
# ---------------------------------------------------------------------------
def _is_gray(color) -> bool:
    if color is None or isinstance(color, str):
        return True                      # 패턴 등 — 판단 보류
    c = tuple(color) if isinstance(color, (list, tuple)) else (color,)
    if len(c) in (0, 1):
        return True
    if len(c) == 3:
        return max(c) - min(c) <= 1 / 255 + 1e-6
    if len(c) == 4:                      # CMYK — C=M=Y=0이면 무채색
        return max(c[:3]) <= 1e-6
    return False


@rule("L403", "흑백 인쇄 — PDF의 모든 색이 무채색", severity=Severity.ERROR, scope=D,
      principle="흑백 프린트 최적화: 색 대신 명도·굵기·테두리·음영으로만 위계를 만든다",
      applies_to=("naesin", "variants", "vocab", "report"))
def grayscale(r, ctx):
    if not r.pdf:
        return
    import pdfplumber

    bad: dict[str, int] = {}
    with pdfplumber.open(io.BytesIO(r.pdf)) as pdf:
        for pno, page in enumerate(pdf.pages, 1):
            objs = page.chars + page.rects + page.lines + page.curves
            for o in objs:
                for key in ("non_stroking_color", "stroking_color"):
                    col = o.get(key)
                    if not _is_gray(col):
                        bad.setdefault(f"{pno}쪽 {col}", 0)
                        bad[f"{pno}쪽 {col}"] += 1
    for where, n in list(bad.items())[:5]:
        yield Finding(f"유채색 {n}곳", where=where, hint="템플릿 CSS의 색을 회색 계열(#RRGGBB에서 R=G=B)로")


# ---------------------------------------------------------------------------
# CSS 검사 — 테두리 박스, 여백
# ---------------------------------------------------------------------------
def _rules(css_texts):
    for css in css_texts:
        yield from tinycss2.parse_stylesheet(css, skip_comments=True, skip_whitespace=True)


def _decls(node):
    out = {}
    for d in tinycss2.parse_declaration_list(node.content, skip_comments=True, skip_whitespace=True):
        if d.type == "declaration":
            out[d.lower_name] = tinycss2.serialize(d.value).strip()
    return out


def _last(selector: str) -> str:
    """'.pair .en' → '.en' (자손 결합자 뒤 마지막 요소)."""
    return re.split(r"[\s>+~]+", selector.strip())[-1]


def _classes_in_selector(sel: str) -> set[str]:
    return set(re.findall(r"\.([A-Za-z0-9_-]+)", sel))


def _visible(value: str) -> bool:
    v = value.lower()
    return not (v in ("", "none", "0", "0px", "0mm", "0pt", "hidden") or v.startswith("none") or v.startswith("0 "))


@rule("L404", "지문을 테두리 박스에 가두지 않음", severity=Severity.ERROR, scope=D,
      principle="지문을 테두리 박스에 가두는 디자인 사용 금지 (답답함) — 위아래 선만 허용",
      applies_to=("naesin", "variants"))
def no_passage_box(r, ctx):
    targets = set(PASSAGE_CONTAINERS.get(r.kind, ()))
    for node in _rules(r.css):
        if node.type != "qualified-rule":
            continue
        sel = tinycss2.serialize(node.prelude).strip()
        # 선택자의 '마지막 요소'가 지문 컨테이너일 때만 (자손 요소 꾸밈은 제외)
        if not any(_classes_in_selector(_last(part)) & targets for part in sel.split(",")):
            continue
        d = _decls(node)
        sides = {s for s in ("left", "right", "top", "bottom") if _visible(d.get(f"border-{s}", ""))}
        if _visible(d.get("border", "")):
            sides = {"left", "right", "top", "bottom"}
        boxed = {"left", "right"} <= sides or len(sides) >= 3
        if boxed or _visible(d.get("outline", "")) or _visible(d.get("box-shadow", "")):
            yield Finding(f"'{sel}'에 테두리 박스", hint="지문은 테두리 없이, 구분이 필요하면 위·아래 선만")


def _mm(token: str) -> float | None:
    m = re.fullmatch(r"([\d.]+)(mm|cm|pt|px|in)?", token.strip())
    if not m:
        return None
    v, unit = float(m.group(1)), m.group(2) or "px"
    return v * {"mm": 1, "cm": 10, "pt": 25.4 / 72, "px": 25.4 / 96, "in": 25.4}[unit]


def _line_height(value: str) -> float | None:
    try:
        return float(value)
    except ValueError:
        return None


@rule("L405", "넉넉한 여백 — 쪽 여백·줄 간격 기준", severity=Severity.WARN, scope=D,
      principle="자료가 다닥다닥 붙어 답답하면 안 된다 — 정보 전달이 가장 중요하므로 여백을 넉넉히",
      applies_to=("naesin", "variants"))
def generous_spacing(r, ctx):
    passage = set(PASSAGE_TEXT.get(r.kind, ()))
    for node in _rules(r.css):
        if node.type == "at-rule" and node.lower_at_keyword == "page" and node.content:
            margin = _decls(node).get("margin")
            if margin:
                vals = [_mm(t) for t in margin.split()]
                if any(v is not None and v < MIN_PAGE_MARGIN_MM for v in vals):
                    yield Finding(f"@page 여백 {margin} — {MIN_PAGE_MARGIN_MM:g}mm 미만")
        elif node.type == "qualified-rule":
            sel = tinycss2.serialize(node.prelude).strip()
            lh = _line_height(_decls(node).get("line-height", ""))
            if lh is None:
                continue
            if sel.strip() == "body" and lh < MIN_BODY_LINE_HEIGHT:
                yield Finding(f"본문 줄 간격 {lh} — {MIN_BODY_LINE_HEIGHT} 미만")
            elif any(_classes_in_selector(_last(x)) & passage for x in sel.split(",")) \
                    and lh < MIN_PASSAGE_LINE_HEIGHT:
                yield Finding(f"'{sel}' 지문 줄 간격 {lh} — {MIN_PASSAGE_LINE_HEIGHT} 미만")
    for style_lh in getattr(r, "inline_line_heights", ()):
        if style_lh < MIN_PASSAGE_LINE_HEIGHT:
            yield Finding(f"자동 맞춤 지문 줄 간격 {style_lh} — {MIN_PASSAGE_LINE_HEIGHT} 미만")


# ---------------------------------------------------------------------------
# HTML 검사 — 정답 표시 위치
# ---------------------------------------------------------------------------
def _has_class_xpath(cls: str) -> str:
    return f'contains(concat(" ", normalize-space(@class), " "), " {cls} ")'


@rule("L406", "정답 표시는 교사용·풀이 쪽에만", severity=Severity.ERROR, scope=D,
      principle="정답 강조는 풀이 페이지에만 — 문제 페이지에 두면 풀이 경험이 무너진다",
      applies_to=("naesin", "variants"))
def answers_only_on_solutions(r, ctx):
    import lxml.html

    tree = lxml.html.fromstring(r.html)
    classes = ANSWER_CLASSES.get(r.kind, ())
    if r.kind == "naesin" and r.edition == "student":
        for cls in classes:
            n = len(tree.xpath(f"//*[{_has_class_xpath(cls)}]"))
            if n:
                yield Finding(f"학생용에 정답 요소 .{cls} {n}개")
    if r.kind == "variants":
        for cls in classes:
            n = len(tree.xpath(f"//*[{_has_class_xpath('q')}]//*[{_has_class_xpath(cls)}]"))
            if n:
                yield Finding(f"문제 쪽에 정답 요소 .{cls} {n}개")
        if r.edition == "student":
            n = len(tree.xpath(f"//*[{_has_class_xpath('sol')}]"))
            if n:
                yield Finding(f"학생용에 풀이 {n}개")
