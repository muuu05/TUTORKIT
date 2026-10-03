# -*- coding: utf-8 -*-
"""내신 대비 지문 분석 자료 — 학생용/교사용 (흑백 인쇄용)

데이터 마크업
  [[n|표현]]  02 대조에 밑줄+번호표, 03 출제 포인트 n번과 연결
  <<표현>>    정답 반영 부분 (01 굵은 밑줄, 02 굵게)
  {정답}      03 출제 형태 안의 정답 선택지 (교사용에서 굵은 밑줄)
"""
import re, sys, json
from weasyprint import HTML, CSS

KO = '"Noto Sans CJK KR"'
EN = '"DejaVu Serif"'

CSS_TEXT = """
@page {
  size: A4; margin: 21mm 21mm 19mm 21mm;
  @bottom-left  { content: string(runfoot); font-family: %(KO)s; font-size: 7.2pt; color: #A0A0A0; }
  @bottom-right { content: counter(page); font-family: %(KO)s; font-size: 7.6pt; color: #A0A0A0; }
}
* { box-sizing: border-box; }
body { margin: 0; font-family: %(KO)s; color: #161616; font-size: 9.8pt; line-height: 1.7; }
.runfoot { string-set: runfoot content(); height: 0; overflow: hidden; font-size: 1pt; color: transparent; }

/* ---------- 지문 헤더 ---------- */
.psg { page-break-before: always; }
.psg:first-of-type { page-break-before: auto; }
.phead { display: table; width: 100%%; border-bottom: 1.6pt solid #161616; padding-bottom: 4.5mm; margin-bottom: 8mm; }
.phead .l { display: table-cell; vertical-align: bottom; }
.phead .r { display: table-cell; vertical-align: bottom; text-align: right; width: 30mm; }
.phead .meta { font-size: 8.4pt; color: #6B6B6B; letter-spacing: .04em; margin-bottom: 2.4mm; }
.phead .meta b { color: #161616; }
.phead h1 { margin: 0; font-size: 17pt; font-weight: 900; letter-spacing: -.3pt; line-height: 1.32; }
.badge { display: inline-block; font-size: 8.6pt; font-weight: 700; padding: 1.3mm 3.4mm; border-radius: 1mm; letter-spacing: .05em; }
.badge.stu { border: 1.1pt solid #161616; color: #161616; }
.badge.tch { background: #161616; color: #fff; }

/* ---------- 섹션 ---------- */
.block { margin-bottom: 0; }
.block.np { page-break-before: always; }
.sec { margin: 0 0 6mm 0; font-size: 11.5pt; font-weight: 900; break-after: avoid; }
.sec .n { display: inline-block; background: #161616; color: #fff; font-size: 8.2pt; font-weight: 700;
          padding: .7mm 2.2mm; margin-right: 2.6mm; border-radius: .8mm; vertical-align: 1pt; letter-spacing: .05em; }
.sec .sub { font-size: 8.4pt; font-weight: 400; color: #7A7A7A; margin-left: 2.2mm; }
.cont { font-size: 8.4pt; color: #9A9A9A; margin: 0 0 5mm 0; }

/* ---------- 01 완성 지문 ---------- */
.full { font-family: %(EN)s; font-size: 10.8pt; line-height: 2.2; text-align: justify; color: #111; }
.full .sn { font-family: %(KO)s; font-size: 6.8pt; font-weight: 700; color: #161616; border: .8pt solid #8A8A8A;
            border-radius: .8mm; padding: 0 1.1mm; margin: 0 1.4mm 0 .6mm; vertical-align: 2.4pt; line-height: 1; }
.full .ind { display: inline-block; width: 1.2em; }
.full .pl { font-family: %(KO)s; font-size: 8.4pt; font-weight: 900; color: #161616; margin-right: 1.2mm; }
.full .key { text-decoration: underline; text-decoration-thickness: 1pt; text-underline-offset: 3px; font-weight: 700; }
.foot { font-size: 8.2pt; color: #6B6B6B; margin-top: 3.6mm; line-height: 1.65; }
.done { margin-top: 6mm; border: .9pt solid #161616; border-radius: 1.6mm; padding: 4.6mm 5.4mm; font-size: 9.4pt; line-height: 1.8; }
.done .t { display: block; font-weight: 900; font-size: 9pt; margin-bottom: 1.4mm; letter-spacing: .03em; }
.done .en { font-family: %(EN)s; }

/* ---------- 핵심 정리 ---------- */
.sum { margin-top: 6mm; background: #F1F1F1; border-radius: 1.6mm; padding: 4.6mm 5.6mm 4.4mm 5.6mm; break-inside: avoid; }
.sum .h { font-size: 9.6pt; font-weight: 900; margin-bottom: 2.6mm; letter-spacing: .02em; }
.sum .gist { font-size: 10pt; font-weight: 700; line-height: 1.72; margin-bottom: 2.8mm; }
.sum .lb { display: inline-block; font-size: 7.6pt; font-weight: 700; color: #fff; background: #161616; border-radius: .7mm;
           padding: .2mm 1.8mm; margin-right: 2mm; vertical-align: 1pt; }
.flow { display: table; width: 100%%; margin-top: 1.6mm; }
.flow .r { display: table-cell; width: 15mm; font-size: 8pt; font-weight: 700; color: #555; vertical-align: top; padding-top: .5mm; }
.flow .d { display: table-cell; font-size: 9.2pt; line-height: 1.72; vertical-align: top; }
.flow .d .en { font-family: %(EN)s; }
.sans { margin-top: 3.6mm; padding-top: 3.2mm; border-top: .6pt solid #C9C9C9; font-size: 9.2pt; line-height: 1.75; }
.sans .en { font-family: %(EN)s; }
.lb.o { background: #fff; color: #161616; border: .9pt solid #161616; }
.sline { margin-top: 5mm; border-top: .8pt solid #161616; border-bottom: .8pt solid #161616; padding: 3.4mm 0; font-size: 10.2pt; line-height: 1.9; }
.sline .en { font-family: %(EN)s; }
.sline .lb { display: inline-block; margin-right: 2.6mm; }
.sum.top { margin-top: 0; }
.pair .no span { white-space: nowrap; }

/* ---------- 02 문장별 대조 ---------- */
.pair { display: table; width: 100%%; border-bottom: .5pt solid #DADADA; padding: 4.4mm 0 4.8mm 0; break-inside: avoid; }
.pair.first { border-top: 1pt solid #161616; }
.pair .no { display: table-cell; width: 11mm; vertical-align: top; padding-top: .9mm; }
.pair .no span { display: inline-block; min-width: 6mm; padding-left: .6mm; padding-right: .6mm; text-align: center; font-size: 7.8pt; font-weight: 700;
                 border: .9pt solid #161616; border-radius: .8mm; padding: .2mm 0; }
.pair .tx { display: table-cell; vertical-align: top; }
.pair .en { font-family: %(EN)s; font-size: 10.4pt; line-height: 1.85; color: #111; }
.pair .ko { font-size: 9.3pt; line-height: 1.78; color: #444; margin-top: 2.2mm;
            border-left: 1.3pt solid #C4C4C4; padding-left: 3.2mm; }
.tw { white-space: nowrap; }
.fx { font-weight: 700; }
.tgt { text-decoration: underline; text-decoration-thickness: .9pt; text-underline-offset: 2.6px; }
.tag { display: inline-block; font-family: %(KO)s; font-size: 6.6pt; font-weight: 700; color: #fff; background: #161616;
       border-radius: 1.9mm; min-width: 3.8mm; height: 3.8mm; line-height: 3.8mm; padding: 0 .7mm; text-align: center;
       margin-left: .8mm; vertical-align: 2.5pt; }

/* ---------- 03 출제 포인트 ---------- */
.pt { display: table; width: 100%%; border-bottom: .5pt solid #DADADA; padding: 4.6mm 0 5mm 0; break-inside: avoid; }
.pt.first { border-top: 1pt solid #161616; }
.pt .tg { display: table-cell; width: 10mm; vertical-align: top; padding-top: .3mm; }
.pt .tg .tag { min-width: 5mm; height: 5mm; line-height: 5mm; font-size: 8pt; margin: 0; vertical-align: 0; border-radius: 2.5mm; }
.pt .bd { display: table-cell; vertical-align: top; }
.pt .hd { font-size: 8.6pt; color: #6B6B6B; margin-bottom: 2mm; }
.pt .hd .tx { font-family: %(EN)s; color: #161616; font-size: 9.6pt; }
.kind { display: inline-block; font-size: 7.8pt; font-weight: 700; padding: .3mm 2mm; border-radius: .7mm; margin-right: 2mm; }
.kind.g { background: #161616; color: #fff; }
.kind.v { border: .9pt solid #161616; color: #161616; }
.kind.i { background: #DCDCDC; color: #161616; }
.pt .form { font-family: %(EN)s; font-size: 10.2pt; line-height: 1.7; }
.pt .row { display: table; width: 100%%; margin-top: 2mm; }
.pt .row .k { display: table-cell; width: 12mm; font-size: 8.2pt; font-weight: 900; vertical-align: top; padding-top: .3mm; }
.pt .row .v { display: table-cell; font-size: 9.3pt; line-height: 1.72; vertical-align: top; }
.pt .row .v .en { font-family: %(EN)s; font-weight: 700; }
.pt .row.why .v { color: #333; }
.ok { font-weight: 700; text-decoration: underline; text-decoration-thickness: 1.1pt; text-underline-offset: 2.6px; }
.pt .form .br { color: #8A8A8A; }
.memo { margin-top: 2mm; }
.memo i { display: block; height: 9mm; border-bottom: .5pt dashed #B9B9B9; }
"""

def css():
    return CSS_TEXT % {"KO": KO, "EN": EN}

TAG_RE = re.compile(r"\[\[(\d+)\|(.+?)\]\]")   # [[n|표현]] → 밑줄 + 번호표

def mark(en, with_tags=True):
    def rep(m):
        n, t = m.group(1), m.group(2)
        return f"<span class='tw'><span class='tgt'>{t}</span><span class='tag'>{n}</span></span>" if with_tags else t
    en = FIX_RE.sub(lambda m: f"<b class='fx'>{m.group(1)}</b>", en)
    return TAG_RE.sub(rep, en)

FIX_RE = re.compile(r"<<(.+?)>>")          # <<표현>> → 정답 반영 부분

def plain(en):
    en = TAG_RE.sub(lambda m: m.group(2), en)
    return FIX_RE.sub(lambda m: f"<span class='key'>{m.group(1)}</span>", en)

KIND = {"어법": "g", "어휘": "v", "함축": "i", "흐름": "i"}

def summary_html(P, teacher):
    if not P.get("summary"):
        return ""
    S = P["summary"]
    fl = "".join(f"<div class='flow'><div class='r'>문장 {a}</div><div class='d'>{b}</div></div>" for a, b in S["flow"])
    ans = ""
    if teacher and P.get("done"):
        ans = f"<div class='sans'><span class='lb o'>정답</span>{P['done']}</div>"
    return (f"<div class='sum'><div class='h'>핵심 정리</div>"
            f"<div class='gist'><span class='lb'>요지</span>{S['gist']}</div>"
            f"<div><span class='lb'>흐름</span></div>{fl}{ans}</div>")

def render_passage(P, teacher):
    badge = "<span class='badge tch'>교사용</span>" if teacher else "<span class='badge stu'>학생용</span>"
    h = [f"<section class='psg'><div class='runfoot'>{P['exam_short']} {P['no']}번 · {'교사용' if teacher else '학생용'}</div>",
         f"<div class='phead'><div class='l'><div class='meta'><b>{P['exam']}</b> &nbsp;·&nbsp; {P['no']}번 &nbsp;·&nbsp; {P['type']}</div>"
         f"<h1>{P['title']}</h1></div><div class='r'>{badge}</div></div>"]

    # 01 완성 지문
    body = []
    for i, (en, ko) in enumerate(P["sents"], 1):
        s = plain(en)
        for k in P.get("keys", []):
            s = s.replace(k, f"<span class='key'>{k}</span>")
        lead = "<br/><span class='ind'></span>" if i in P.get("para", []) else ""
        lab = P.get("plabel", {}).get(str(i))
        if lab:
            lead += f"<span class='pl'>{lab}</span>"
        body.append(f"{lead}<span class='sn'>{i}</span>{s}")
    h.append("<div class='block'><div class='sec'><span class='n'>01</span>완성 지문<span class='sub'>정답을 반영한 지문</span></div>")
    tight = " style='line-height:1.95'" if P.get("tight") else ""
    h.append(f"<div class='full'{tight}>{' '.join(body)}</div>")
    if P.get("foot"):
        h.append(f"<div class='foot'>{'<br/>'.join(P['foot'])}</div>")
    if P.get("sumline"):
        h.append(f"<div class='sline'><span class='lb o'>요약문</span><span class='en'>{plain(P['sumline'][0])}</span></div>")
    sum_html = summary_html(P, teacher)
    if sum_html and not P.get("_sum02"):
        h.append(sum_html)
    elif teacher and P.get("done") and not P.get("summary"):
        h.append(f"<div class='done'><span class='t'>정답 반영</span>{P['done']}</div>")
    h.append("</div>")

    # 02 문장별 대조
    if P.get("_sum02"):
        h.append(f"<div class='block np'>{summary_html(P, teacher).replace('sum', 'sum top', 1)}</div>")
        h.append("<div class='block'><div class='sec' style='margin-top:9mm'><span class='n'>02</span>문장별 원문 · 해석"
                 "<span class='sub'>번호표가 붙은 밑줄은 03 출제 포인트와 연결</span></div>")
    else:
        h.append("<div class='block np'><div class='sec'><span class='n'>02</span>문장별 원문 · 해석"
                 "<span class='sub'>번호표가 붙은 밑줄은 03 출제 포인트와 연결</span></div>")
    for i, (en, ko) in enumerate(P["sents"], 1):
        first = " first" if i == 1 else ""
        h.append(f"<div class='pair{first}'><div class='no'><span>{i}</span></div><div class='tx'>"
                 f"<div class='en'>{mark(en)}</div><div class='ko'>{ko}</div></div></div>")
    if P.get("sumline"):
        en, ko = P["sumline"]
        h.append(f"<div class='pair'><div class='no'><span>요약</span></div><div class='tx'>"
                 f"<div class='en'>{mark(en)}</div><div class='ko'>{ko}</div></div></div>")
    h.append("</div>")

    # 03 출제 포인트
    h.append("<div class='block np'><div class='sec'><span class='n'>03</span>어법 · 어휘 출제 포인트"
             + ("<span class='sub'>수업 중 필기</span>" if not teacher else "<span class='sub'>출제 형태 · 정답 · 근거</span>")
             + "</div>")
    for k, p in enumerate(P["points"], 1):
        kind = f"<span class='kind {KIND[p['kind']]}'>{p['kind']}</span>"
        hd = f"<div class='hd'>{kind}{p['s']}번 문장 &nbsp;·&nbsp; <span class='tx'>{p['target']}</span></div>"
        if teacher:
            form = re.sub(r"\{(.+?)\}", r"<span class='ok'>\1</span>", p['form'])
            inner = (f"{hd}<div class='form'>{form}</div>"
                     f"<div class='row why'><div class='k'>근거</div><div class='v'>{p['why']}</div></div>")
        else:
            inner = f"{hd}<div class='memo'><i></i><i></i></div>"
        first = " first" if k == 1 else ""
        h.append(f"<div class='pt{first}'><div class='tg'><span class='tag'>{k}</span></div><div class='bd'>{inner}</div></div>")
    h.append("</div></section>")
    return "".join(h)

def _p02_page(P):
    import io, pdfplumber
    html = "<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>" + render_passage(P, True) + "</body></html>"
    buf = io.BytesIO(HTML(string=html).write_pdf(stylesheets=[CSS(string=css())]))
    with pdfplumber.open(buf) as pdf:
        for i, pg in enumerate(pdf.pages, 1):
            if "문장별 원문" in (pg.extract_text() or ""):
                return i
    return 99

def autofit(passages):
    for P in passages:
        for mode in ("normal", "tight", "sum02"):
            P["tight"] = mode in ("tight", "sum02")
            P["_sum02"] = mode == "sum02"
            if _p02_page(P) == 2:
                break
        print(f"  {P['exam_short']} {P['no']}번 → {mode}")
    return passages

def build(passages, teacher, out):
    html = "<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>" + \
           "".join(render_passage(P, teacher) for P in passages) + "</body></html>"
    HTML(string=html).write_pdf(out, stylesheets=[CSS(string=css())])
    print("written", out)
