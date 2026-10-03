"""어휘 시험지 데이터 — 범위 판정과 정답 위치 셔플.

시험지 JSON 형식 (v1과 같음)
{
  "book": "Word Master 수능2000", "range_label": "DAY 29 ~ 39", "round": 1,
  "range_words": ["adapt", ...],            # 범위 단어 전체 (선지 검증용)
  "blank":   [[난이도, "문장 ___ 문장", [선지5], 정답idx, "뜻", "문장 속 단서"], ...],
  "synonym": [[난이도, "문장 <u>밑줄</u> 문장", [선지5], 정답idx, "밑줄=정답 뜻", "단서"], ...],
  "synonym_options_in_range": false,        # true면 동의어형 선지도 전부 범위 단어여야 함
  "shuffled": false                         # true면 선지 순서를 섞지 않음 (배포본 재현용)
}
규칙은 rules/vocab.py (W6xx).
"""

from __future__ import annotations

import random
import re

CIRC = ("①", "②", "③", "④", "⑤")
UNDERLINE = re.compile(r"<u>(\w+)</u>")


def in_range(word: str, rng: set[str]) -> bool:
    """활용형(-s, -ed, -ied, -ing)까지 범위 단어로 인정."""
    w = word.lower()
    cands = {w, w[:-1], w[:-2], w[:-3]}
    if w.endswith("ied"):
        cands.add(w[:-3] + "y")
    if w.endswith("ing"):
        cands |= {w[:-3], w[:-3] + "e"}
    return any(c in rng for c in cands)


def _shuffle(q, seed):
    lv, stem, opts, ans, mean, clue = q
    right = opts[ans]
    o = opts[:]
    random.Random(seed).shuffle(o)
    return [lv, stem, o, o.index(right), mean, clue]


def shuffle_answers(test: dict, base_seed: int) -> dict:
    """시드 고정 셔플 — 같은 번호 3연속 금지, 번호별 2~4개가 되도록 다시 섞는다."""
    blank, syn = test["blank"], test["synonym"]
    for attempt in range(80):
        b = [_shuffle(q, base_seed * 1000 + attempt * 37 + i) for i, q in enumerate(blank)]
        s = [_shuffle(q, base_seed * 1000 + attempt * 37 + 500 + i) for i, q in enumerate(syn)]
        seq = [q[3] for q in b + s]
        cnt = [seq.count(k) for k in range(5)]
        if not any(seq[i] == seq[i + 1] == seq[i + 2] for i in range(len(seq) - 2)) \
                and max(cnt) <= 4 and min(cnt) >= min(2, len(seq) // 5):
            break
    return {**test, "blank": b, "synonym": s}


def prepared(test: dict, shuffle: bool = True) -> dict:
    """출력할 순서로 정리된 시험지 (이미 배포한 회차는 shuffled=true로 순서 유지)."""
    if shuffle and not test.get("shuffled"):
        return shuffle_answers(test, test.get("round", 1))
    return test


def answer_marks(test: dict) -> list[str]:
    return [CIRC[q[3]] for q in test["blank"] + test["synonym"]]
