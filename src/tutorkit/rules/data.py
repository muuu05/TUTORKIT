"""D1xx — 지문 데이터 무결성."""

from __future__ import annotations

import re

from .. import markup
from ..model import parse_forms
from . import Finding, Scope, Severity, rule

E, W = Severity.ERROR, Severity.WARN
P = Scope.PASSAGE


def _text_fields(p) -> list[tuple[str, str]]:
    """(위치, 문자열) — 마크업이 들어갈 수 있는 모든 필드."""
    out = [("title", p.title), ("done", p.done)]
    for i, (en, ko) in enumerate(p.sents, 1):
        out += [(f"{i}번 문장(영)", en), (f"{i}번 문장(해석)", ko)]
    if p.sumline:
        out += [("요약문(영)", p.sumline[0]), ("요약문(해석)", p.sumline[1])]
    out += [(f"foot[{i}]", f) for i, f in enumerate(p.foot)]
    if p.summary:
        out.append(("요지", p.summary.gist))
        out += [(f"흐름[{i}]", d) for i, (_, d) in enumerate(p.summary.flow)]
    for i, pt in enumerate(p.all_points(), 1):
        out += [(f"포인트 {i} form", pt.form), (f"포인트 {i} why", pt.why)]
    return out


def _tags(p):
    """[(번호, 문장 번호, 표현)] — 마크업 오류가 있으면 빈 목록 (D108이 따로 보고)."""
    found = []
    for si, (en, _) in enumerate(p.sents, 1):
        try:
            found += [(n, si, t) for n, t in markup.tags_in(en)]
        except markup.MarkupError:
            return []
    return found


@rule("D101", "번호표 [[n|..]]는 1부터 빠짐없이 차례로", severity=E, scope=P,
      principle="02 대조의 번호표와 03 출제 포인트 번호가 1:1로 이어진다")
def tags_sequential(L, ctx):
    nums = [n for n, _, _ in _tags(L.passage)]
    if nums != list(range(1, len(nums) + 1)):
        yield Finding(f"번호표 순서 {nums}", hint="번호표는 문장 순서대로 1, 2, 3 …")


@rule("D102", "번호표 개수 = 출제 포인트 개수", severity=E, scope=P)
def tags_count(L, ctx):
    p = L.passage
    tags = _tags(p)
    if tags and len(tags) != len(p.points):
        yield Finding(f"번호표 {len(tags)}개 ≠ 출제 포인트 {len(p.points)}개")


@rule("D103", "출제 포인트의 문장 번호 = 번호표가 있는 문장", severity=E, scope=P)
def tags_sentence(L, ctx):
    p = L.passage
    tags = _tags(p)
    if len(tags) != len(p.points):
        return
    for n, si, _ in tags:
        if 1 <= n <= len(p.points) and p.points[n - 1].s != si:
            yield Finding(f"포인트 {n}번 문장 번호 {p.points[n - 1].s} ≠ 실제 위치 {si}")


@rule("D104", "어법·어휘 출제 형태에 '[ {정답} / 오답 ]' 표시", severity=E, scope=P,
      principle="교사용 03에서 정답 선택지를 굵은 밑줄로 보여 준다")
def form_answer(L, ctx):
    for i, pt in enumerate(L.passage.all_points(), 1):
        if pt.kind in ("어법", "어휘") and not parse_forms(pt.form):
            yield Finding(f"포인트 {i}번 ({pt.kind}) 출제 형태에 정답 묶음이 없음: {pt.form[:50]}",
                          hint="예: 'helps [ {to reveal} / revealing ]' — 정답은 { }로 정확히 하나")
        elif pt.kind == "함축" and "{" not in pt.form:
            yield Finding(f"포인트 {i}번 (함축) 출제 형태에 정답 표시 {{ }} 없음")


@rule("D105", "모든 문장에 해석", severity=E, scope=P, principle="학생용에도 해설지 해석을 그대로 보여 준다")
def translations(L, ctx):
    for si, (_, ko) in enumerate(L.passage.sents, 1):
        if not ko.strip():
            yield Finding(f"{si}번 문장 해석 없음")


@rule("D106", "출제 포인트는 지문당 핵심 5~6개", severity=W, scope=P,
      principle="내신 자료 확정 사항 (2026-10): 출제 포인트는 지문당 핵심 5~6개")
def points_count(L, ctx):
    n = len(L.passage.points)
    if not 5 <= n <= 6:
        yield Finding(f"출제 포인트 {n}개", hint="핵심만 5~6개로 맞추거나, 예외면 rules_ignore에 D106")


@rule("D107", "데이터에 HTML 금지 — 내용과 디자인 분리", severity=E, scope=P,
      principle="디자인은 템플릿에 고정하고 데이터는 내용만 담는다 (영어 구절은 `백틱`)")
def no_html(L, ctx):
    for where, s in _text_fields(L.passage):
        tags = markup.html_tags(s)
        if tags:
            yield Finding(f"{where}에 HTML 태그 {tags[:3]}", hint="영어 구절은 `백틱`으로, 강조는 마크업으로")


@rule("D118", "v1 HTML 표기는 v2 마크업으로 갱신", severity=W, scope=P,
      principle="읽을 때 자동 변환하지만, 파일 자체를 v2로 바꿔 두어야 데이터가 깨끗하다")
def legacy_html(L, ctx):
    if L.legacy_html:
        yield Finding(f"v1 HTML 표기 {L.legacy_html}개를 자동 변환해 읽음 ({', '.join(L.legacy_fields[:3])})",
                      hint="`tutorkit migrate 경로 --write`로 파일을 v2 형식으로 갱신")


@rule("D108", "마크업 짝이 맞음 ([[n|..]] · <<..>> · {..} · `..`)", severity=E, scope=P)
def markup_balanced(L, ctx):
    for where, s in _text_fields(L.passage):
        try:
            markup.parse(s)
        except markup.MarkupError as e:
            yield Finding(f"{where}: {e}")


@rule("D109", "출제 포인트의 target = 번호표 안 표현", severity=W, scope=P)
def target_matches(L, ctx):
    p = L.passage
    tags = {n: t for n, _, t in _tags(p)}
    for i, pt in enumerate(p.points, 1):
        if i in tags and tags[i].strip() != pt.target.strip():
            yield Finding(f"포인트 {i}번 target '{pt.target}' ≠ 번호표 '{tags[i]}'")


@rule("D110", "출제 형태의 정답이 원문 문장에 그대로 있음", severity=W, scope=P,
      principle="변형 문제 생성기가 원문에서 위치를 찾을 수 있어야 한다")
def form_in_sentence(L, ctx):
    p = L.passage
    for i, pt in enumerate(p.all_points(), 1):
        o = pt.options
        if not o or not 1 <= pt.s <= len(p.sents):
            continue
        try:
            text = p.en_plain(pt.s)
        except markup.MarkupError:
            continue
        if o.right not in text:
            yield Finding(f"포인트 {i}번 정답 '{o.right}'이(가) {pt.s}번 문장에 없음")


@rule("D111", "핵심 정리(요지·흐름) 있음", severity=W, scope=P,
      principle="내신 자료 구성: 완성 지문 + 핵심 정리 + 문장별 대조 + 출제 포인트")
def has_summary(L, ctx):
    s = L.passage.summary
    if not s or not s.gist.strip():
        yield Finding("요지 없음")
    elif not s.flow:
        yield Finding("흐름 없음")


@rule("D112", "정답 반영 내용(done) 있음 — 교사용", severity=W, scope=P)
def has_done(L, ctx):
    if L.passage.type == "교과서":                   # 교과서 본문은 원래 문항이 없어 '정답 반영'이 없다
        return
    if not L.passage.done.strip():
        yield Finding("done 비어 있음 (교사용 핵심 정리에 정답이 빠짐)")


_RANGE = re.compile(r"^\s*(\d+)\s*(?:[~\-–]\s*(\d+))?\s*$")


@rule("D113", "흐름의 문장 범위가 올바름", severity=W, scope=P)
def flow_ranges(L, ctx):
    p = L.passage
    if not p.summary:
        return
    n = len(p.sents)
    for i, (rng, _) in enumerate(p.summary.flow):
        m = _RANGE.match(rng)
        if not m:
            yield Finding(f"흐름[{i}] 범위 '{rng}' 형식 오류", hint="'1~6' 또는 '7'")
            continue
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if not 1 <= a <= b <= n:
            yield Finding(f"흐름[{i}] 범위 '{rng}'가 문장 수({n})를 벗어남")


@rule("D114", "문단·표지 문장 번호가 범위 안", severity=E, scope=P)
def para_ranges(L, ctx):
    p = L.passage
    n = len(p.sents)
    for s in p.para:
        if not 1 <= s <= n:
            yield Finding(f"para {s}가 문장 수({n})를 벗어남")
    for k in p.plabel:
        if not k.isdigit() or not 1 <= int(k) <= n:
            yield Finding(f"plabel '{k}'가 문장 번호가 아님")


_TIME = re.compile(r"제한\s*시간|목표\s*시간|시간\s*배분|\d+\s*분\s*(?:안에|이내|컷)|타이머")


@rule("D115", "시간표·제한 시간 표기 금지", severity=W, scope=P,
      principle="시간 감각은 학생이 직접 겪어 체득한다 — 자료에 시간표를 넣지 않는다")
def no_time_table(L, ctx):
    for where, s in _text_fields(L.passage):
        m = _TIME.search(s)
        if m:
            yield Finding(f"{where}에 시간 표기 '{m.group(0)}'")


@rule("D116", "강조 표현(keys)이 지문에 그대로 있음", severity=W, scope=P)
def keys_exist(L, ctx):
    p = L.passage
    try:
        full = " ".join(markup.plain(en) for en, _ in p.sents)
    except markup.MarkupError:
        return
    for k in p.keys:
        if k not in full:
            yield Finding(f"keys '{k}'가 지문에 없음 (강조가 표시되지 않음)")


@rule("D117", "변형 문제 작성 데이터가 지문과 맞음", severity=E, scope=P,
      principle="생성기가 잘못된 위치를 고르지 않도록 작성 단계에서 막는다")
def variant_data(L, ctx):
    p = L.passage
    n = len(p.sents)
    v = p.variants
    for i, b in enumerate(v.blank):
        if not 1 <= b.s <= n:
            yield Finding(f"blank[{i}] 문장 번호 {b.s}가 범위 밖")
            continue
        try:
            text = p.en_plain(b.s)
        except markup.MarkupError:
            continue
        k = text.count(b.answer)
        if k != 1:
            yield Finding(f"blank[{i}] 정답 '{b.answer}'이(가) {b.s}번 문장에 {k}번 있음 (정확히 1번이어야 함)")
        opts = [b.answer, *b.distractors]
        if len({o.strip().lower() for o in opts}) != 5:
            yield Finding(f"blank[{i}] 선지 중복")
    if v.order:
        a, b2, c = v.order.split
        if not 2 <= a < b2 < c <= n:
            yield Finding(f"order.split {v.order.split} — 2 ≤ A < B < C ≤ 문장 수({n})여야 함")
    if v.insert and not 2 <= v.insert.s <= n:
        yield Finding(f"insert.s {v.insert.s}가 범위 밖 (2~{n})")
    for i, pt in enumerate(v.extra_points, 1):
        if not 1 <= pt.s <= n:
            yield Finding(f"extra_points[{i}] 문장 번호 {pt.s}가 범위 밖")
    for i, m in enumerate(v.mc):
        if len({c.strip().lower() for c in m.choices}) != 5:
            yield Finding(f"mc[{i}] ({m.kind}) 선지 중복")
    if v.summary:
        sm = v.summary
        if sm.sentence.count("(A)") != 1 or sm.sentence.count("(B)") != 1:
            yield Finding("summary.sentence에 (A)와 (B)가 한 번씩 있어야 함")
        pairs = [tuple(x.strip().lower() for x in pr) for pr in [sm.answer, *sm.distractors]]
        if len(set(pairs)) != 5:
            yield Finding("summary 선지 쌍이 겹침 (정답 쌍과 같은 오답 쌍 포함)")
    if v.irrelevant:
        if not 1 <= v.irrelevant.after <= n:
            yield Finding(f"irrelevant.after {v.irrelevant.after}가 범위 밖 (1~{n})")
        if n < 5:
            yield Finding(f"무관한 문장 문제는 5문장 이상 필요 (지금 {n}문장)")
    for i, a in enumerate(v.arrange):
        if not 1 <= a.s <= n:
            yield Finding(f"arrange[{i}] 문장 번호 {a.s}가 범위 밖")
            continue
        try:
            k = len(p.en_plain(a.s).split())
        except markup.MarkupError:
            continue
        if not 6 <= k <= 20:
            yield Finding(f"arrange[{i}] {a.s}번 문장 {k}단어 — 6~20단어만")


WHY_TOTAL = 1100   # 교사용 03(포인트 6개)이 한 쪽에 드는 근거 글자 수 — 03 자동 맞춤까지 써서 잰 값 (dev41)


@rule("D121", "출제 포인트 근거(why)가 교사용 03 한 쪽에 들어갈 만큼", severity=W, scope=P,
      principle="03은 마지막 한 쪽 — 근거는 포인트마다 한두 문장 (L402가 PDF에서 다시 확인)")
def why_fits_one_page(L, ctx):
    total = sum(len(pt.why or "") for pt in L.passage.points)
    if total > WHY_TOTAL:
        longest = max(L.passage.points, key=lambda pt: len(pt.why or ""))
        yield Finding(f"근거가 합쳐 {total}자 (한 쪽에 약 {WHY_TOTAL}자) — 교사용 03이 두 쪽에 걸칠 수 있음",
                      hint=f"포인트마다 한두 문장(100자 안팎)으로 — 가장 긴 것: {longest.s}번 문장 '{longest.target}'")


@rule("D120", "같은 지문(시험·번호)이 두 번 들어가지 않음", severity=W, scope=Scope.PASSAGES)
def duplicates(loaded, ctx):
    seen: dict[str, str] = {}
    for L in loaded:
        ref = L.passage.ref
        if ref in seen:
            yield Finding(f"{ref}가 {seen[ref]}와 {L.path.name}에 중복")
        seen[ref] = L.path.name
