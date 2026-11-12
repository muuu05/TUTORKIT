"""렌더링 공통 — Jinja2 템플릿 + WeasyPrint.

데이터(마크업 문자열) → HTML 조각 변환은 여기 필터들이 맡는다.
템플릿은 구조만, CSS는 모양만, 데이터는 내용만 갖는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import jinja2
from markupsafe import Markup, escape

from .. import markup

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


# ---------------------------------------------------------------------------
# 마크업 → HTML
# ---------------------------------------------------------------------------
def _keys_split(text: str, keys: list[str]) -> str:
    """완성 지문의 강조 표현(keys)을 굵은 밑줄로."""
    if not keys:
        return str(escape(text))
    pat = re.compile("|".join(re.escape(k) for k in sorted(keys, key=len, reverse=True)))
    out, last = [], 0
    for m in pat.finditer(text):
        out += [str(escape(text[last : m.start()])), f"<span class='key'>{escape(m.group(0))}</span>"]
        last = m.end()
    out.append(str(escape(text[last:])))
    return "".join(out)


def _nodes(nodes, mode: str, keys: list[str]) -> str:
    out = []
    for nd in nodes:
        if nd.kind == markup.TEXT:
            out.append(_keys_split(nd.text, keys) if mode == "full" else str(escape(nd.text)))
            continue
        inner = _nodes(nd.children, mode, keys)
        if nd.kind == markup.TAG:
            if mode == "pair":
                out.append(f"<span class='tw'><span class='tgt'>{inner}</span><span class='tag'>{nd.n}</span></span>")
            else:
                out.append(inner)
        elif nd.kind == markup.FIX:
            if mode == "full":
                out.append(f"<span class='key'>{inner}</span>")
            elif mode == "pair":
                out.append(f"<b class='fx'>{inner}</b>")
            else:
                out.append(inner)
        elif nd.kind == markup.OK:
            out.append(f"<span class='ok'>{inner}</span>" if mode == "form" else inner)
        elif nd.kind == markup.EN:
            out.append(f"<span class='en'>{inner}</span>")
    return "".join(out)


def en_full(s: str, keys: list[str] | None = None) -> Markup:
    """01 완성 지문: 번호표는 표시 없이, 정답 반영 부분은 굵은 밑줄."""
    return Markup(_nodes(markup.parse(s), "full", keys or []))


def en_pair(s: str) -> Markup:
    """02 대조: 번호표는 밑줄 + 번호, 정답 반영 부분은 굵게."""
    return Markup(_nodes(markup.parse(s), "pair", []))


def rich(s: str) -> Markup:
    """한국어 문장(해석·근거·요지 등): `영어` 구절만 영문 글꼴로."""
    return Markup(_nodes(markup.parse(s), "rich", []))


def form(s: str, show_answer: bool = True) -> Markup:
    """출제 형태: {정답}을 굵은 밑줄로 (교사용)."""
    return Markup(_nodes(markup.parse(s), "form" if show_answer else "rich", []))


@lru_cache(maxsize=1)
def env() -> jinja2.Environment:
    e = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATES)),
        autoescape=jinja2.select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=jinja2.StrictUndefined,
    )
    from ..model import source_label

    e.filters.update(en_full=en_full, en_pair=en_pair, rich=rich, form=form, src=source_label)
    return e


def css(*names: str) -> list[str]:
    """base.css + 지정한 스타일시트들 (한 덩어리로 이어 붙여 하나의 CSS로)."""
    parts = [(TEMPLATES / "base.css").read_text(encoding="utf-8")]
    parts += [(TEMPLATES / n).read_text(encoding="utf-8") for n in names]
    return ["\n".join(parts)]


# ---------------------------------------------------------------------------
# WeasyPrint
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def font_config():
    from weasyprint.text.fonts import FontConfiguration

    return FontConfiguration()


@dataclass
class Rendered:
    """렌더링 결과 — 레이아웃 규칙(L4xx)의 검사 대상."""

    kind: str                       # naesin | variants | vocab
    edition: str                    # student | teacher
    html: str
    css: list[str]
    document: object                # weasyprint.Document
    units: list[str]                # 지문/문항 이름 (앵커 번호 순)
    anchors: dict[str, int] = field(default_factory=dict)   # 앵커 id → 쪽 (0부터)
    inline_line_heights: list[float] = field(default_factory=list)
    pdf: bytes | None = None

    @property
    def pages(self) -> int:
        return len(self.document.pages)

    def write(self, path: str | Path) -> Path:
        if self.pdf is None:
            self.pdf = self.document.write_pdf()
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(self.pdf)
        return p


def render(kind: str, edition: str, html: str, css_texts: list[str], units: list[str],
           inline_line_heights: list[float] | None = None) -> Rendered:
    from weasyprint import CSS, HTML

    fc = font_config()
    doc = HTML(string=html, base_url=str(TEMPLATES)).render(
        stylesheets=[CSS(string=c, font_config=fc) for c in css_texts], font_config=fc)
    anchors: dict[str, int] = {}
    for i, page in enumerate(doc.pages):
        for name in page.anchors:          # 여러 쪽에 걸친 요소는 첫 쪽 기준
            anchors.setdefault(name, i)
    return Rendered(kind, edition, html, css_texts, doc, units, anchors, inline_line_heights or [])


def page_of(rendered: Rendered, anchor: str) -> int | None:
    return rendered.anchors.get(anchor)
