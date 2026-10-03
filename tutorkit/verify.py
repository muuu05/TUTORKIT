# -*- coding: utf-8 -*-
"""자동 검수 — 자료를 학생에게 주기 전에 반드시 통과시킨다.

1. check_naesin_data   : 번호표 [[n|..]] 순서·개수가 출제 포인트와 맞는지, 문장 번호 일치, 정답 표시 {..}, 해석 누락
2. check_transcription : 완성 지문의 영어 조각이 기출 원문에 그대로 있는지 (정답 반영 <<..>> 부분은 제외)
3. check_naesin_layout : 지문마다 02가 2쪽째에 시작하고 03이 마지막 한 쪽에 들어갔는지
"""
import re
import pdfplumber

TAG = re.compile(r"\[\[(\d+)\|(.+?)\]\]")


def check_naesin_data(passages):
    problems = []
    for P in passages:
        name = f"{P['exam_short']} {P['no']}번"
        tags = [(int(m.group(1)), si) for si, (en, _) in enumerate(P["sents"], 1) for m in TAG.finditer(en)]
        nums = [n for n, _ in tags]
        if nums != list(range(1, len(nums) + 1)):
            problems.append(f"{name}: 번호표 순서가 1부터 연속이 아님 {nums}")
        if len(tags) != len(P["points"]):
            problems.append(f"{name}: 번호표 {len(tags)}개 ≠ 출제 포인트 {len(P['points'])}개")
        else:
            for n, si in tags:
                if P["points"][n - 1]["s"] != si:
                    problems.append(f"{name}: 포인트 {n}번의 문장 번호({P['points'][n-1]['s']}) ≠ 실제 위치({si})")
        for k, p in enumerate(P["points"], 1):
            if p["kind"] != "흐름" and not re.search(r"\{.+?\}", p["form"]):
                problems.append(f"{name}: 포인트 {k}번 출제 형태에 정답 표시 {{}} 없음")
        for si, (en, ko) in enumerate(P["sents"], 1):
            if not ko.strip():
                problems.append(f"{name}: {si}번 문장 해석 없음")
    return problems


def _norm(t):
    t = t.replace('\u00ad', '-')                      # 소프트 하이픈(high­tech) → 하이픈
    for a, b in (('’', "'"), ('‘', "'"), ('“', '"'), ('”', '"'), ('―', '-'), ('—', '-'), ('–', '-')):
        t = t.replace(a, b)
    t = re.sub(r'\s*-\s*', '-', t)                     # 줄바꿈으로 생긴 대시 주변 공백 제거
    t = re.sub(r'[①②③④⑤]', '', t)
    t = re.sub(r'\((?:[a-e])\)', '', t)                # (a)~(e) 밑줄 표지
    t = re.sub(r'\s+', ' ', t)
    return t.lower().strip()


def check_transcription(passages, sources, min_len=4):
    """sources: {"2022.11 고1|21": 원문 텍스트, ...} — extract.question_blocks 결과를 넣는다."""
    misses, total = [], 0
    for P in passages:
        raw = sources.get(f"{P['exam_short']}|{P['no']}")
        if raw is None:
            misses.append((P['exam_short'], P['no'], 0, '(원문 없음 — 대조 생략)'))
            continue
        O = _norm(raw.replace('\n', ' '))
        sents = [s for s, _ in P["sents"]] + ([P["sumline"][0]] if P.get("sumline") else [])
        for si, en in enumerate(sents, 1):
            t = TAG.sub(r"\2", en)
            for frag in re.split(r"<<.+?>>", t):
                f = _norm(frag).strip(' .,')
                if len(f) < min_len:
                    continue
                total += 1
                if f not in O:
                    misses.append((P['exam_short'], P['no'], si, f[:90]))
    return total, misses


def check_naesin_layout(pdf_path):
    with pdfplumber.open(pdf_path) as pdf:
        texts = [pg.extract_text() or '' for pg in pdf.pages]
    starts = [i for i, t in enumerate(texts) if '전국연합학력평가 ·' in t or '모의평가 ·' in t or '수학능력시험 ·' in t]
    starts.append(len(texts))
    issues, sizes = [], []
    for k in range(len(starts) - 1):
        a, b = starts[k], starts[k + 1]
        sizes.append(b - a)
        p02 = [i for i in range(a, b) if '문장별 원문 · 해석' in texts[i]]
        p03 = [i for i in range(a, b) if '어법 · 어휘 출제 포인트' in texts[i]]
        if not p02 or p02[0] != a + 1:
            issues.append(f"지문{k+1}: 02가 2쪽째에 시작하지 않음")
        if not p03 or p03[0] != b - 1:
            issues.append(f"지문{k+1}: 03이 마지막 한 쪽에 들어가지 않음 (쪽 {a+1}~{b})")
    return sizes, issues
