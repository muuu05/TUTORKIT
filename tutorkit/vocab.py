# -*- coding: utf-8 -*-
"""어휘 시험지 — 빈칸형 + 밑줄 동의어형, 교사용 답지 포함 (흑백 인쇄용)

시험지 JSON 형식
{
  "book": "Word Master 수능2000", "range_label": "DAY 29 ~ 39", "round": 1,
  "range_words": ["adapt", ...],           # 범위 단어 전체 (선지 검증용)
  "blank":   [[난이도, "문장 ___ 문장", [선지5], 정답idx, "뜻", "문장 속 단서"], ...],
  "synonym": [[난이도, "문장 <u>밑줄</u> 문장", [선지5], 정답idx, "밑줄=정답 뜻", "단서"], ...],
  "synonym_options_in_range": false,       # true면 동의어형 선지도 전부 범위 단어여야 함
  "shuffled": false                        # true면 선지 순서를 섞지 않음(배포본 재현용)
}
규칙
  * 빈칸형 선지 5개는 모두 범위 단어(활용형 허용: -s/-ed/-ied/-ing).
  * 동의어형은 밑줄 단어가 범위 단어. 선지는 기본적으로 쉬운 일반 단어.
  * 정답 위치는 시드 고정 셔플로 분산 — 같은 번호 3연속 금지, 번호별 2~4개.
"""
import re, random
from weasyprint import HTML, CSS

KO = '"Noto Sans CJK KR"'; EN = '"DejaVu Serif"'
CIRC = ["\u2460", "\u2461", "\u2462", "\u2463", "\u2464"]


def in_range(word, rng):
    w = word.lower()
    cands = {w, w[:-1], w[:-2], w[:-3]}
    if w.endswith("ied"): cands.add(w[:-3] + "y")
    if w.endswith("ing"): cands |= {w[:-3], w[:-3] + "e"}
    return any(c in rng for c in cands)


def validate(T):
    rng = set(x.lower() for x in T["range_words"]); errs = []
    for qi, q in enumerate(T["blank"], 1):
        if "___" not in q[1]: errs.append(f"빈칸{qi}: 문장에 ___ 없음")
        if len(q[2]) != 5: errs.append(f"빈칸{qi}: 선지 5개 아님")
        errs += [f"빈칸{qi}: '{o}' 범위 밖" for o in q[2] if not in_range(o, rng)]
    for qi, q in enumerate(T["synonym"], len(T["blank"]) + 1):
        m = re.search(r"<u>(\w+)</u>", q[1])
        if not m: errs.append(f"동의어{qi}: 밑줄 없음"); continue
        if not in_range(m.group(1), rng): errs.append(f"동의어{qi}: 밑줄 '{m.group(1)}' 범위 밖")
        if T.get("synonym_options_in_range"):
            errs += [f"동의어{qi}: '{o}' 범위 밖" for o in q[2] if not in_range(o, rng)]
    keys = [q[2][q[3]].lower() for q in T["blank"]] + \
           [re.search(r"<u>(\w+)</u>", q[1]).group(1).lower() for q in T["synonym"] if "<u>" in q[1]]
    dup = {k for k in keys if keys.count(k) > 1}
    if dup: errs.append(f"정답·밑줄 단어 중복: {sorted(dup)}")
    return errs


def _shuffle(q, seed):
    lv, stem, opts, ans, mean, clue = q
    right = opts[ans]; o = opts[:]; random.Random(seed).shuffle(o)
    return [lv, stem, o, o.index(right), mean, clue]


def shuffle_answers(T, base_seed):
    for attempt in range(80):
        B = [_shuffle(q, base_seed * 1000 + attempt * 37 + i) for i, q in enumerate(T["blank"])]
        S = [_shuffle(q, base_seed * 1000 + attempt * 37 + 500 + i) for i, q in enumerate(T["synonym"])]
        seq = [q[3] for q in B + S]; cnt = [seq.count(k) for k in range(5)]
        if not any(seq[i] == seq[i + 1] == seq[i + 2] for i in range(len(seq) - 2)) \
                and max(cnt) <= 4 and min(cnt) >= min(2, len(seq) // 5):
            break
    T["blank"], T["synonym"] = B, S
    return T


CSS_TEXT = """
@page { size:A4; margin:15mm 14mm 14mm 14mm;
  @bottom-center{content:"__FOOT__"; font-family:%(KO)s; font-size:7pt; color:#999;}
  @bottom-right{content:counter(page); font-family:%(KO)s; font-size:7pt; color:#999;} }
*{box-sizing:border-box;}
body{margin:0; font-family:%(KO)s; color:#111; font-size:9.6pt; line-height:1.5;}
.exhead{border:1.4pt solid #111; margin-bottom:4mm;}
.exhead .top{text-align:center; padding:3mm 2mm 2mm; border-bottom:.8pt solid #111;}
.exhead .top .date{font-size:9pt; letter-spacing:.05em; margin-bottom:1.5mm;}
.exhead .top .title{font-size:15pt; font-weight:900;}
.exhead .row{display:table; width:100%%;}
.exhead .cell{display:table-cell; padding:2.2mm 3mm; font-size:8.6pt; vertical-align:middle;}
.exhead .code{border-right:.8pt solid #111; width:46%%;}
.rangebar{background:#111; color:#fff; text-align:center; font-weight:700; font-size:9pt; padding:1.8mm; margin-bottom:4mm;}
.instr{font-weight:700; font-size:9pt; margin:0 0 4mm 0; break-after:avoid;}
.cols{column-count:2; column-gap:8mm; column-rule:.6pt solid #C8C8C8;}
.q{break-inside:avoid; margin-bottom:5mm;}
.qno{font-weight:900; font-size:10.5pt; margin-right:1.5mm;}
.lv{font-size:7.4pt; color:#666; border:.5pt solid #999; border-radius:3mm; padding:.3mm 1.8mm; margin-left:1mm;}
.stem{border:.7pt solid #555; padding:3mm 3.5mm; margin:2mm 0 2.5mm 0; font-family:%(EN)s; font-size:9.2pt; line-height:1.62;}
.stem u{text-underline-offset:2px;}
.opts{font-family:%(EN)s; font-size:9pt; line-height:1.75;}
.opts .o{display:inline-block; margin-right:4mm;}
.cir{font-family:%(KO)s;}
.head2{break-before:column;}
.anspage{page-break-before:always;}
.anshead{font-size:14pt; font-weight:900; border-bottom:1.4pt solid #111; padding-bottom:2mm; margin-bottom:3mm;}
.anshead span{font-size:8.4pt; font-weight:400; color:#666; margin-left:3mm;}
.keyline{background:#111; color:#fff; border-radius:1.5mm; padding:3mm 4mm; font-size:9.5pt; font-weight:700; margin-bottom:5mm; line-height:1.7;}
table.ak{width:100%%; border-collapse:collapse; font-size:8.8pt;}
table.ak th{border-top:1.2pt solid #111; border-bottom:.6pt solid #111; padding:2mm; text-align:left; font-size:8.2pt;}
table.ak td{border-bottom:.4pt solid #DDD; padding:2mm; vertical-align:top;}
table.ak .n{font-weight:900; width:9mm;} table.ak .c{width:9mm; font-weight:700;}
table.ak .w{font-family:%(EN)s; font-weight:700; width:38mm;} table.ak .m{width:42mm;} table.ak .cl{color:#444;}
table.ak tr.div td{border-top:1pt solid #111;}
.note{margin-top:5mm; background:#F2F2F2; border-radius:2mm; padding:4mm 5mm; font-size:8.6pt; line-height:1.7; color:#333;}
""" % {"KO": KO, "EN": EN}


def _opts(lst):
    return "<div class='opts'>" + "".join(
        f"<span class='o'><span class='cir'>{CIRC[i]}</span> {o}</span>" for i, o in enumerate(lst)) + "</div>"


def build(T, out, shuffle=True):
    errs = validate(T)
    if errs:
        raise ValueError("시험지 검증 실패:\n  " + "\n  ".join(errs))
    if shuffle and not T.get("shuffled"):   # 이미 배포한 회차는 정답 순서를 그대로 유지
        T = shuffle_answers(T, T.get("round", 1))
    nB = len(T["blank"]); nS = len(T["synonym"]); r = T.get("round", 1)
    body = f"<div class='cols'><div class='instr'>[1~{nB}] 다음 빈칸에 들어갈 말로 가장 적절한 것을 고르시오.</div>"
    for n, q in enumerate(T["blank"], 1):
        stem = q[1].replace("___", "<span style='letter-spacing:2px'>__________</span>")
        body += f"<div class='q'><span class='qno'>{n}.</span><span class='lv'>{q[0]}</span><div class='stem'>{stem}</div>{_opts(q[2])}</div>"
    if nS:
        body += f"<div class='instr head2'>[{nB+1}~{nB+nS}] 밑줄 친 부분의 의미와 가장 가까운 것을 고르시오.</div>"
        for n, q in enumerate(T["synonym"], nB + 1):
            body += f"<div class='q'><span class='qno'>{n}.</span><span class='lv'>{q[0]}</span><div class='stem'>{q[1]}</div>{_opts(q[2])}</div>"
    body += "</div>"
    allq = list(enumerate(T["blank"], 1)) + list(enumerate(T["synonym"], nB + 1))
    key = "&nbsp;&nbsp;".join(f"<b>{n}</b>{CIRC[q[3]]}" for n, q in allq)
    rows = ""
    for n, q in allq:
        div = " class='div'" if n == nB + 1 else ""
        rows += (f"<tr{div}><td class='n'>{n}</td><td class='c'>{CIRC[q[3]]}</td>"
                 f"<td class='w'>{q[2][q[3]]}</td><td class='m'>{q[4]}</td><td class='cl'>{q[5]}</td></tr>")
    ans = (f"<div class='anspage'><div class='anshead'>제{r}회 정답 및 해설 <span>교사용 · 채점 후 학생 배부</span></div>"
           f"<div class='keyline'>{key}</div><table class='ak'><tr><th>번호</th><th>정답</th><th>정답 단어</th><th>뜻</th><th>문장 속 단서</th></tr>{rows}</table>"
           f"<div class='note'><b>범위</b> &nbsp; {T['book']} {T['range_label']}. 빈칸형은 선지 다섯 개가 모두 범위 단어이며, "
           f"동의어형은 밑줄 단어가 범위 단어입니다.</div></div>")
    html = (f"<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>"
            f"<div class='exhead'><div class='top'><div class='date'>어휘 평가 · 제{r}회</div>"
            f"<div class='title'>{T['book']} &nbsp; {T['range_label']}</div></div>"
            f"<div class='row'><div class='cell code'>범위: <b>{T['range_label']}</b> &nbsp;|&nbsp; 유형: 빈칸 · 동의어</div>"
            f"<div class='cell'>이름 __________ &nbsp; 점수 __________ / 100</div></div></div>"
            f"<div class='rangebar'>[ 제{r}회 · 총 {nB+nS}문항 · 선택형 {nB+nS} ]</div>{body}{ans}</body></html>")
    css = CSS_TEXT.replace("__FOOT__", f"{T['book']} · {T['range_label']} 어휘 평가 · 제{r}회")
    HTML(string=html).write_pdf(out, stylesheets=[CSS(string=css)])
    return [CIRC[q[3]] for _, q in allq]
