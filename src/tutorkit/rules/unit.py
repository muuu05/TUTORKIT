"""U1xx — 단원 워크북 (workbook.Unit). 본문은 싣지 않고, 있으면 대조에만 쓴다."""

from __future__ import annotations

import re

from .. import workbook as WB
from . import Finding, Scope, Severity, rule

E, W = Severity.ERROR, Severity.WARN
U = Scope.UNIT
_HTML = re.compile(r"<\s*/?\s*[a-zA-Z][^>]*>")


def _texts(u):
    """학생이 보는 글 전부 (데이터에 HTML이 섞였는지 보려고)."""
    for sec in u.sections:
        yield sec.key, sec.gist
        for f in sec.flow:
            yield sec.key, f.text
        yield from ((sec.key, p) for p in sec.points)
        for ln in sec.analysis:
            yield sec.key, ln.syntax
            yield sec.key, ln.meaning
        yield from ((sec.key, g.frag) for g in sec.grammar)
        yield from ((sec.key, c) for c in sec.chain)
        yield from ((sec.key, o.text) for o in sec.ox)
    for q in u.questions:
        yield "종합", q.stem
        yield from (("종합", c) for c in q.choices)
    yield from (("단어", w.note) for w in u.words)
    for r in u.grammar_rules:
        yield "어법 총정리", r.name
        yield "어법 총정리", r.point
    yield from (("구문 암기표", f"{p.en} {p.ko}") for p in u.phrases)


@rule("U101", "섹션 이름이 겹치지 않고 본문 문장 수가 맞음", severity=E, scope=U)
def sections_ok(u, ctx):
    keys = [s.key for s in u.sections]
    dup = sorted({k for k in keys if keys.count(k) > 1})
    if dup:
        yield Finding(f"섹션 이름 중복: {', '.join(dup)}")
    for sec in u.sections:
        if sec.text and len(sec.text) != sec.sents:
            yield Finding(f"본문 {len(sec.text)}문장인데 sents={sec.sents}", where=sec.key)


@rule("U102", "문장 번호가 섹션의 문장 수 안", severity=E, scope=U)
def numbers_in_range(u, ctx):
    for sec in u.sections:
        bad = sorted({x.s for x in [*sec.analysis, *sec.grammar, *sec.refs] if x.s > sec.sents})
        if bad:
            yield Finding(f"문장 번호 {bad} — 이 섹션은 {sec.sents}문장", where=sec.key)
        for f in sec.flow:
            sp = f.span()
            if sp is None or sp[1] > sec.sents:
                yield Finding(f"흐름 범위 '{f.s}'", where=sec.key, hint="'1-2' 또는 '7'처럼, 문장 수 안에서")


@rule("U103", "어법 선택 조각: 괄호 하나 · 보기 2~3개 · 정답 하나 {}", severity=E, scope=U,
      principle="정답이 하나로 확실해야 한다")
def picks_ok(u, ctx):
    for sec in u.sections:
        for g in sec.grammar:
            p = WB.pick_parts(g.frag)
            if p is None:
                yield Finding(f"문장 {g.s} 조각 형식: {g.frag}", where=sec.key,
                              hint="'…in return ({for} / of) distributing…'처럼 괄호 하나, 정답에만 { }")
            elif len({o.lower() for o in p[1]}) != len(p[1]):
                yield Finding(f"문장 {g.s} 보기가 겹침: {p[1]}", where=sec.key)


@rule("U104", "종합 문제: 선지 5개 · 정답 1~5 · 선지 겹치지 않음", severity=E, scope=U)
def questions_ok(u, ctx):
    for i, q in enumerate(u.questions, 1):
        if len(q.choices) != 5:
            yield Finding(f"{i}번 선지 {len(q.choices)}개")
        norm = [" ".join(c.lower().split()) for c in q.choices]
        if len(set(norm)) != len(norm):
            yield Finding(f"{i}번 선지 중복")
        if q.kind not in WB.QKINDS:
            yield Finding(f"{i}번 유형 '{q.kind}'", hint=" · ".join(WB.QKINDS))


@rule("U105", "흐름 도식 줄마다 빈칸 { }이 있음", severity=E, scope=U)
def chain_ok(u, ctx):
    for sec in u.sections:
        for i, line in enumerate(sec.chain, 1):
            if not WB.blanks(line):
                yield Finding(f"{i}번째 줄에 빈칸 없음: {line}", where=sec.key)


@rule("U106", "단어: 섹션 · 문장 번호가 맞고 겹치지 않음", severity=E, scope=U)
def words_ok(u, ctx):
    seen: set[str] = set()
    for w in u.words:
        sec = u.section(w.sec)
        if sec is None:
            yield Finding(f"'{w.en}'의 섹션 '{w.sec}'이 없음")
        elif w.s > sec.sents:
            yield Finding(f"'{w.en}' {w.sec}·{w.s} — 이 섹션은 {sec.sents}문장")
        key = w.en.strip().lower()
        if key in seen:
            yield Finding(f"단어 중복: {w.en}")
        seen.add(key)
        if not w.en.strip() or not w.ko.strip():
            yield Finding(f"빈 단어 · 뜻: {w.en!r} / {w.ko!r}")


@rule("U107", "문장별 구문 분석이 모든 문장에 있음", severity=W, scope=U)
def analysis_covers(u, ctx):
    for sec in u.sections:
        if not sec.analysis:
            continue
        have = {x.s for x in sec.analysis}
        miss = [i for i in range(1, sec.sents + 1) if i not in have]
        if miss:
            yield Finding(f"구문 분석이 없는 문장 {miss}", where=sec.key)


@rule("U108", "흐름 역할은 정해 둔 이름 · 범위가 겹치지 않고 모두 덮음", severity=E, scope=U,
      principle="구조 지도의 '역할 보기'와 같은 이름")
def flow_ok(u, ctx):
    for sec in u.sections:
        if not sec.flow:
            continue
        covered: list[int] = []
        for f in sec.flow:
            if f.role not in WB.ROLES:
                yield Finding(f"역할 '{f.role}'", where=sec.key, hint=" · ".join(WB.ROLES))
            sp = f.span()
            if sp:
                covered += range(sp[0], sp[1] + 1)
        dup = sorted({i for i in covered if covered.count(i) > 1})
        miss = [i for i in range(1, sec.sents + 1) if i not in covered]
        if dup:
            yield Finding(f"흐름 범위가 겹침: 문장 {dup}", where=sec.key)
        if miss:
            yield Finding(f"흐름에 빠진 문장 {miss}", where=sec.key)


@rule("U109", "본문이 있으면: 어법 조각(정답을 넣은 글) · 단어가 그 문장에 있음", severity=E, scope=U,
      principle="교과서 문장과 글자 그대로 (S201과 같은 뜻)")
def against_text(u, ctx):
    for sec in u.sections:
        if not sec.text:
            continue
        for g in sec.grammar:
            if g.s > len(sec.text) or WB.pick_parts(g.frag) is None:
                continue
            want = WB.plain(WB.filled(g.frag))
            if want and want not in WB.plain(sec.text[g.s - 1]):
                yield Finding(f"문장 {g.s} 조각이 본문과 다름: {WB.filled(g.frag)}", where=sec.key,
                              hint=f"본문: {sec.text[g.s - 1]}")
    for w in u.words:
        sec = u.section(w.sec)
        if sec is None or not sec.text or w.s > len(sec.text):
            continue
        head = WB.plain(w.en).split(" ")[0]
        head = head[:-1] if len(head) > 4 and head.endswith("e") else head     # resemble → resembl(ing)
        if head and head not in WB.plain(sec.text[w.s - 1]):
            yield Finding(f"단어 '{w.en}'이 {w.sec} 문장 {w.s}에 보이지 않음", where="단어",
                          hint="문장 번호를 확인 (변화형이면 그대로 둬도 됨 — rules_ignore에 U109)")


@rule("U110", "교과서 본문을 통째로 싣지 않음 (조각은 짧게)", severity=E, scope=U,
      principle="본문 없이 교과서를 옆에 펴고 푸는 활동지 — 저작권")
def no_full_text(u, ctx):
    for sec in u.sections:
        for g in sec.grammar:
            n = len(WB.plain(WB.filled(g.frag)).split())
            if n > 12:
                yield Finding(f"문장 {g.s} 조각이 {n}단어 — 12단어까지", where=sec.key)
        if not sec.text:
            continue
        full = [WB.plain(t) for t in sec.text if len(t.split()) >= 6]
        for k, txt in _texts(u):
            if k != sec.key and k != "종합":
                continue
            low = WB.plain(txt)
            for f in full:
                if f.rstrip(".!?\"'") and f.rstrip(".!?\"'") in low:
                    yield Finding(f"본문 문장이 그대로 들어 있음: {txt[:60]}…", where=k)
                    break


@rule("U111", "의미 한 줄 · 구문 분석 · 흐름은 선생님 확인(★) 뒤에", severity=W, scope=U,
      principle="Claude가 쓴 풀이 — 해설지 해석이 아님")
def confirmed(u, ctx):
    if not u.confirmed:
        yield Finding("아직 선생님이 확인하지 않았어요 (서버: 단원 화면의 [확인했어요], PC: \"confirmed\": true)")


@rule("U112", "데이터에 HTML을 쓰지 않음", severity=E, scope=U)
def no_html(u, ctx):
    for k, t in _texts(u):
        if _HTML.search(t or ""):
            yield Finding(f"HTML 태그: {t[:60]}", where=k)


@rule("U113", "해석(trans)은 문장 수와 같고, 어법 총정리의 위치가 실제 문장", severity=E, scope=U,
      principle="해석은 교과서 · 자습서 해설 그대로 — 모르는 문장은 빈 글로 두고 지어내지 않는다")
def trans_and_places(u, ctx):
    for sec in u.sections:
        if sec.trans and len(sec.trans) != sec.sents:
            yield Finding(f"해석 {len(sec.trans)}문장인데 sents={sec.sents}", where=sec.key,
                          hint="모르는 문장은 빈 글(\"\")로 자리를 지켜 주세요")
    for r in u.grammar_rules:
        for place in r.places:
            m = re.fullmatch(r"\s*(.+?)\s*[-·](\d+)\s*", place.replace("§", "§"))
            sec = u.section(m.group(1)) if m else None
            if not m or sec is None or not 1 <= int(m.group(2)) <= sec.sents:
                yield Finding(f"'{r.name}'의 위치 '{place}'", where="어법 총정리",
                              hint="섹션 key 뒤에 -문장 번호 (예: §2-1, 도입-4)")


@rule("U114", "문단 시작 번호(para)가 문장 범위 안 · 오름차순", severity=E, scope=U,
      principle="교과서 · 모의고사 지문은 문단 · 소제목별로 나눠 보여야 읽힌다 (2026-11-05 선생님: 구성이 한 덩어리)")
def para_range(u, ctx):
    for sec in u.sections:
        if any(not 1 < p <= sec.sents for p in sec.para) or sec.para != sorted(set(sec.para)):
            yield Finding(f"문단 시작 {sec.para} — 이 섹션은 {sec.sents}문장", where=sec.key,
                          hint="2부터 문장 수까지, 겹치지 않게 오름차순")


@rule("U115", "긴 섹션은 문단이나 소제목으로 나눔", severity=W, scope=U,
      principle="한 덩어리로 된 긴 본문은 읽기 어렵다 — 사진에서 소제목 · 문단을 못 읽었을 수 있다")
def long_section(u, ctx):
    for sec in u.sections:
        if sec.sents >= 12 and not sec.para:
            yield Finding(f"{sec.sents}문장이 한 덩어리", where=sec.key,
                          hint="단원 화면에서 [문단 나누기] · [섹션 나누기]로 교과서처럼 나눠 주세요")
