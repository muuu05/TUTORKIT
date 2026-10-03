"""기출 PDF 추출 — 실제 시험지 대신 같은 구조(2단 문제지·3단 해설지)의 합성 PDF로 검사한다."""

import pytest
from weasyprint import HTML

from tutorkit import extract as X

pytestmark = pytest.mark.slow

COLS = "<style>@page{size:A4;margin:15mm} body{font-family:'DejaVu Serif','Noto Sans CJK KR';font-size:9pt}" \
       ".c{column-count:%d;column-gap:12mm} p{margin:0 0 3mm 0}</style>"


def _pdf(tmp_path, name, ncol, paras):
    html = COLS % ncol + "<div class='c'>" + "".join(f"<p>{p}</p>" for p in paras) + "</div>"
    path = tmp_path / name
    HTML(string=html).write_pdf(str(path))
    return str(path)


def test_question_blocks_two_columns(tmp_path):
    body = ["Many people believe that habits are hard to change, yet small cues shape them every day. " * 3]
    paras = []
    for n in range(18, 26):
        paras += [f"{n}. 다음 글의 요지로 가장 적절한 것은?", f"Question {n} text. " + body[0]]
    mun = _pdf(tmp_path, "mun.pdf", 2, paras)
    blocks = X.question_blocks(mun, [19, 23])
    assert set(blocks) == {"19", "23"}
    assert blocks["19"].startswith("19.") and "Question 19 text." in blocks["19"]
    assert "Question 20" not in blocks["19"]


def test_explanation_and_translation_three_columns(tmp_path):
    paras = []
    for n in range(18, 24):
        paras += [f"{n}. [출제의도] 요지 파악", f"[해석] {n}번 문항의 해석 문장입니다. 두 번째 문장입니다.",
                  "[해설] 해설 내용", "[Words and Phrases] habit 습관"]
    hsj = _pdf(tmp_path, "hsj.pdf", 3, paras)
    blocks, _ = X.explanation_blocks(hsj, [21])
    assert set(blocks) == {"21"}
    assert X.translation_only(blocks["21"]) == "21번 문항의 해석 문장입니다. 두 번째 문장입니다."
