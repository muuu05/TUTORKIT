"""W6xx — 어휘 시험지 (v1 validate를 규칙으로 옮김)."""

from __future__ import annotations

from ..vocab import UNDERLINE, in_range
from . import Finding, Scope, Severity, rule

E, W = Severity.ERROR, Severity.WARN
V = Scope.VOCAB


def _rng(t) -> set[str]:
    return {x.lower() for x in t.get("range_words", [])}


@rule("W601", "빈칸형 문장에 빈칸(___)이 있음", severity=E, scope=V)
def blank_marker(t, ctx):
    for i, q in enumerate(t["blank"], 1):
        if "___" not in q[1]:
            yield Finding(f"빈칸 {i}번: 문장에 ___ 없음")


@rule("W602", "모든 문항 선지 5개", severity=E, scope=V)
def five(t, ctx):
    nb = len(t["blank"])
    for i, q in enumerate(t["blank"] + t["synonym"], 1):
        if len(q[2]) != 5:
            yield Finding(f"{'빈칸' if i <= nb else '동의어'} {i}번: 선지 {len(q[2])}개")


@rule("W603", "빈칸형 선지는 다섯 개 모두 범위 단어", severity=E, scope=V,
      principle="빈칸형 선지는 전부 범위 단어 — 범위 밖 단어로 정답을 소거하지 못하게")
def blank_in_range(t, ctx):
    rng = _rng(t)
    for i, q in enumerate(t["blank"], 1):
        for o in q[2]:
            if not in_range(o, rng):
                yield Finding(f"빈칸 {i}번: '{o}' 범위 밖")


@rule("W604", "동의어형 밑줄 단어는 범위 단어", severity=E, scope=V)
def synonym_in_range(t, ctx):
    rng = _rng(t)
    for i, q in enumerate(t["synonym"], len(t["blank"]) + 1):
        m = UNDERLINE.search(q[1])
        if not m:
            yield Finding(f"동의어 {i}번: 밑줄 <u>단어</u> 없음")
        elif not in_range(m.group(1), rng):
            yield Finding(f"동의어 {i}번: 밑줄 '{m.group(1)}' 범위 밖")
        if t.get("synonym_options_in_range"):
            for o in q[2]:
                if not in_range(o, rng):
                    yield Finding(f"동의어 {i}번: 선지 '{o}' 범위 밖")


@rule("W605", "정답 단어·밑줄 단어가 겹치지 않음", severity=E, scope=V)
def no_dup(t, ctx):
    keys = [q[2][q[3]].lower() for q in t["blank"]]
    keys += [m.group(1).lower() for q in t["synonym"] for m in [UNDERLINE.search(q[1])] if m]
    dup = sorted({k for k in keys if keys.count(k) > 1})
    if dup:
        yield Finding(f"정답·밑줄 단어 중복: {dup}")


@rule("W606", "정답 위치 같은 번호 3연속 금지", severity=W, scope=V,
      principle="정답 위치는 시드 고정 셔플로 분산 — 같은 번호 3연속 금지")
def no_triple(t, ctx):
    seq = [q[3] for q in t["blank"] + t["synonym"]]
    for i in range(len(seq) - 2):
        if seq[i] == seq[i + 1] == seq[i + 2]:
            yield Finding(f"{i + 1}~{i + 3}번 정답이 모두 같은 번호")
