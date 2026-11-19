"""기출 PDF 추출 — 문제지(2단)·해설지(3단)에서 문항 블록, [해석], 정답표를 뽑는다.

원칙
  * 텍스트 레이어가 있는 PDF만 대상. 스캔본은 OCR이 먼저 필요하다.
  * 단(column) 경계는 페이지마다 '글자가 하나도 없는 세로 띠'를 찾아 자동으로 정한다.
    (해설지는 회차마다 단 위치가 달라서 고정 좌표를 쓰면 다른 단 글자가 섞인다)
  * 정답 기호(①~⑤)가 이미지로 들어간 해설지가 있으므로, 정답은 반드시
    정답표 이미지를 눈으로 대조해 확정한다 → answer_key_image()로 크롭 이미지를 만든다.
"""
import re

import pdfplumber

QNUM = re.compile(r'^\s*(\d{2})\s*\.\s?')          # 문제지 문항 시작 "21." / "21. "
HNUM = re.compile(r'^\s*(\d{1,2})\s*\.\s*\[출제의도\]')  # 해설지 문항 시작
# [41~42] 같은 묶음 지시문 — 물결은 PDF마다 다른 글자로 들어 있다 (~ ～ ∼ 〜, 한글 문서에서 만든 PDF는 ∼가 흔함).
# 예전에는 ~ ～만 받아서 ∼로 된 문제지는 장문 지문을 통째로 놓쳤다 (2.0.0.dev34)
SET_HDR = re.compile(r'^\s*\[\s*(\d{2})\s*(?:번\s*)?[~～∼〜˜\-–—‐]\s*(\d{2})\s*(?:번\s*)?\]')


def gutters(page, ncol):
    """페이지에서 글자가 없는 세로 띠(단 사이 여백)를 ncol-1개 찾아 x좌표를 돌려준다."""
    W = page.width
    cov = [0] * int(W + 2)
    for c in page.chars:
        if c['top'] < page.height * 0.08 or c['top'] > page.height * 0.92:   # 머리글·쪽번호 제외
            continue
        for x in range(int(c['x0']), int(c['x1']) + 1):
            cov[x] += 1
    gaps, start = [], None
    for x in range(int(W * 0.15), int(W * 0.85)):
        if cov[x] == 0:
            start = x if start is None else start
        elif start is not None:
            gaps.append((x - start, start, x))
            start = None
    gaps.sort(reverse=True)
    picked = sorted((s + e) / 2 for _, s, e in gaps[:ncol - 1] if _ >= 4)
    if len(picked) < ncol - 1:                      # 빈 띠를 못 찾으면 균등 분할
        picked = [W * k / ncol for k in range(1, ncol)]
    return picked


def column_stream(path, ncol):
    """PDF 전체를 '1쪽 1단, 1쪽 2단, ... 2쪽 1단' 순서의 텍스트로 이어 붙인다."""
    out = []
    with pdfplumber.open(path) as pdf:
        for pg in pdf.pages:
            xs = [0, *gutters(pg, ncol), pg.width]
            for a, b in zip(xs[:-1], xs[1:], strict=True):
                out.append(pg.crop((a, 0, b, pg.height)).extract_text() or '')
    return "\n".join(out)


def question_blocks(mun_path, numbers=None):
    """문제지에서 문항 번호별 원문 블록. 묶음 지문([41~42])은 '41_passage' 키로 함께 준다."""
    lines = column_stream(mun_path, 2).split('\n')
    starts = [(i, int(m.group(1))) for i, ln in enumerate(lines)
              for m in [QNUM.match(ln)] if m and 18 <= int(m.group(1)) <= 45]
    hdrs = [(i, int(m.group(1))) for i, ln in enumerate(lines) for m in [SET_HDR.match(ln)] if m]
    res = {}
    for k, (i, n) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        for h, _ in hdrs:
            if i < h < end:
                end = h
                break
        res.setdefault(str(n), "\n".join(lines[i:end]).strip())
    for i, first in hdrs:                        # 장문 묶음 지문
        nxt = [s for s, _ in starts if s > i]
        block = "\n".join(lines[i:(nxt[0] if nxt else len(lines))]).strip()
        if len(block) > 200:                     # 지시문만 있는 [31~34] 같은 묶음은 제외
            res.setdefault(f"{first}_passage", block)
    if numbers:
        keep = {str(n) for n in numbers} | {f"{n}_passage" for n in numbers}
        res = {k: v for k, v in res.items() if k in keep}
    return res


# 해설지의 장문 묶음 머리 — '41~42 장문의 이해' · '[43∼45]' (물결 모양은 PDF마다 다름). 장문 해석은 이 머리 바로 아래에
# 한 번만 있고, 앞뒤 문항 블록에 섞여 들어갔다 (2026.10 고2: 41~42 해석이 40번에, 43~45 해석이 42번에 — 2.0.0.dev40)
HSET = re.compile(r'^\s*\[?\s*(\d{2})\s*(?:번\s*)?[~～∼〜˜\-–—‐]\s*(\d{2})\s*(?:번\s*)?\]?\s*(?:장문|\[해석\]|$)')


def _english_score(block):
    """영어 해설 블록인지 — 영어 낱말(3글자 이상) 수. 국어 · 수학 해설이 한 파일에 든 해설지에서 영어 것을 고른다."""
    return len(re.findall(r'\b[a-z]{3,}\b', block))           # 소문자 낱말 — 수학의 'ABCD' 같은 기호는 세지 않음


def explanation_blocks(hsj_path, numbers=None):
    """해설지에서 문항별 블록([해석] 포함)과, 텍스트로 읽히는 경우의 정답표.
    장문 묶음(41~42 · 43~45)의 해석은 '41_set' 같은 키로 따로 준다.
    여러 과목이 한 파일에 든 해설지(서울시 교육청 3월 등)는 같은 번호가 여러 번 나온다 — 영어 낱말이 가장 많은
    블록을 그 번호의 영어 해설로 고른다 (dev43; 예전에는 맨 처음 것 = 국어 · 수학을 골랐다)."""
    text = column_stream(hsj_path, 3)
    lines = text.split('\n')
    starts = sorted([(i, int(m.group(1))) for i, ln in enumerate(lines) for m in [HNUM.match(ln)] if m])
    sets = [(i, int(m.group(1))) for i, ln in enumerate(lines) for m in [HSET.match(ln)]
            if m and 18 <= int(m.group(1)) < int(m.group(2)) <= 45]
    cuts = sorted([i for i, _ in starts] + [i for i, _ in sets])
    cand: dict[str, list[str]] = {}
    for i, n in starts:
        end = next((c for c in cuts if c > i), len(lines))
        cand.setdefault(str(n), []).append("\n".join(lines[i:end]).strip())
    for i, first in sets:
        end = next((c for c in cuts if c > i), len(lines))
        cand.setdefault(f"{first}_set", []).append("\n".join(lines[i:end]).strip())
    res = {k: max(v, key=_english_score) if len(v) > 1 else v[0] for k, v in cand.items()}
    answers = {a: b for a, b in re.findall(r'(\d{1,2})\s+([①②③④⑤])', "\n".join(lines[:80]))}
    if numbers:
        keep = {str(n) for n in numbers} | {f"{n}_set" for n in numbers}
        res = {k: v for k, v in res.items() if k in keep}
    return res, answers


# 해석 사이에 끼어드는 쪽 머리 · 쪽 번호 (해설지마다 다름)
_NOISE = re.compile(r'^\s*(?:\d{1,3}|\d{4}\s*학년도.{0,12}|전국\s*연합\s*학력\s*평가.{0,20}'
                    r'|•?\s*\S{0,4}\s*영어\s*영역\s*•?|고\s*[123]|정답\s*(?:및|과)\s*해설.{0,10})\s*$')
# 해석이 끝나는 곳: [어구] · [해설] 같은 다음 항목, 또는 어휘 목록('social 사회의' · 'Old Stone Age 구석기 시대')
_ITEM = re.compile(r'^\s*(?:\[[^\]]{1,8}\]|[①②③④⑤]\s*\S+\s*(?:→|->))')   # 다음 항목 · '④ strengthened→destroyed' 풀이
_VOCAB = re.compile(r'^\s*[A-Za-z][A-Za-z\-’\'(),.~/ ]{0,40}[A-Za-z)]\s+[\(\[~]?[가-힣]')


def _ends_translation(rows, j) -> bool:
    ln = rows[j]
    if _ITEM.match(ln):
        return True
    if not _VOCAB.match(ln):
        return False
    if re.match(r'^\s*[a-z]', ln):
        return True
    # 대문자로 시작하면 해석 속 이름('Brighton 같은 …')일 수 있다 — 문장으로 끝나지 않고(어휘는 '.'로 안 끝남)
    # 다음 줄도 어휘 목록 모양일 때만 끝으로 본다
    if re.search(r'[.?!”"’)]\s*$', ln):
        return False
    return j + 1 < len(rows) and bool(_VOCAB.match(rows[j + 1]) or _ITEM.match(rows[j + 1]))


def translation_only(block):
    """해설 블록에서 해석만 잘라낸다.
    ① '[해석]' 표지가 있으면 그 뒤부터 다음 대괄호 항목 전까지.
    ② 표지가 없는 해설지(서울시 교육청 3월 등: '23. [출제의도] …' 다음 줄부터 바로 해석)는 첫 줄 다음부터
       [어구] · [해설] 같은 항목이나 어휘 목록('social 사회의')이 나오기 전까지 (dev43).
    단 사이에 끼어든 쪽 번호 · 쪽 머리 줄은 뺀다."""
    m = re.search(r'\[해석\](.*?)(?=\n\[[^\]]+\]|\Z)', block, re.S)
    if m:
        body_lines = m.group(1).split("\n")
    else:
        rows = block.split("\n")
        if not rows or not (HNUM.match(rows[0]) or HSET.match(rows[0])):
            return ''
        body_lines = []
        for j in range(1, len(rows)):
            if _ends_translation(rows, j):
                break
            body_lines.append(rows[j])
        if not any(re.search(r'[가-힣]', ln) for ln in body_lines):
            return ''
    body = "\n".join(ln for ln in body_lines if not _NOISE.match(ln))
    return re.sub(r'\s+', ' ', body).strip()


def answer_key_image(hsj_path, out_png, page=1, box=(0, 0, 0.42, 0.36), dpi=110):
    """정답표 영역을 이미지로 잘라 저장 — 정답은 이 이미지를 눈으로 보고 확정한다."""
    import pdfplumber
    with pdfplumber.open(hsj_path) as pdf:
        pg = pdf.pages[page - 1]
        W, H = pg.width, pg.height
        im = pg.crop((box[0] * W, box[1] * H, box[2] * W, box[3] * H)).to_image(resolution=dpi)
        im.save(out_png)
    return out_png


def extract(mun_path, hsj_path, numbers):
    """한 회차의 원문·해설을 한 번에 뽑아 dict로 돌려준다."""
    q = question_blocks(mun_path, numbers)
    h, ans = explanation_blocks(hsj_path, numbers)
    return {"questions": q,
            "explanations": h,
            "translations": {k: translation_only(v) for k, v in h.items()},
            "answers_text": {k: v for k, v in ans.items() if not numbers or int(k) in numbers}}
