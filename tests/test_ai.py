"""모의고사 PDF에서 가져오기 — Claude API로 지문 쓰기 · 원문/해석 대조(S201 · S202) · 고쳐 쓰기 · 비용 · 오류.

진짜 Claude API 대신 가짜 서버(fake_claude.py), 진짜 기출 대신 자작 지문(01_forgetting)으로 만든 '시험지'.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

import pytest
from typer.testing import CliRunner

from .conftest import EXAMPLES
from .fake_claude import FORGET, KEY, FakeClaude, plain_english

pytest.importorskip("flask")

from tutorkit.ai import author as A  # noqa: E402
from tutorkit.ai import claude as C  # noqa: E402
from tutorkit.web import create_app, init_data  # noqa: E402
from tutorkit.web import db as wdb  # noqa: E402

FAKE_PDF = b"%PDF-1.4\n% fake\n"


@pytest.fixture()
def claude(monkeypatch):
    f = FakeClaude().start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f.base)
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    yield f
    f.httpd.shutdown()


@pytest.fixture()
def srv(tmp_path):
    data = tmp_path / "webdata"
    key = init_data(data)
    app = create_app(data, dev=True, testing=True)
    t = app.test_client()
    assert t.post("/t/login", data={"key": key}).status_code == 302
    t.get("/t/")
    with t.session_transaction() as sess:
        token = sess["csrf"]
    return {"app": app, "t": t, "csrf": token, "data": data, "key": key}


def forgetting_unit(no: int = 21) -> A.Unit:
    """자작 지문으로 만든 '시험지' 한 문항 — 빈칸 문항처럼 (원문 · 해설지 [해석])."""
    d = json.loads(FORGET.read_text(encoding="utf-8"))
    passage = " ".join(plain_english(en) for en, _ in d["sents"])
    q = (f"{no}. 다음 빈칸에 들어갈 말로 가장 적절한 것은?\n{passage}\n① less a weakness than a filter "
         "② a flaw to fix ③ a sign of age ④ a habit to break ⑤ a cost of speed")
    ko = " ".join(k for _, k in d["sents"])
    return A.Unit(no, (no,), questions=q, explanation=f"{no}. [출제의도] 빈칸 추론\n[해석] {ko}\n[해설] …",
                  translation=ko, answers={no: "①"})


def start(srv, numbers="21", exam="2025.09 고2", **extra):
    form = {"csrf": srv["csrf"], "numbers": numbers, "exam": exam, "model": "claude-opus-5-5", "variants": "1",
            "anim": "1", "mun": (__import__("io").BytesIO(FAKE_PDF), "mun.pdf"),
            "hsj": (__import__("io").BytesIO(FAKE_PDF), "hsj.pdf"), **extra}
    return srv["t"].post("/t/import", data=form, content_type="multipart/form-data")


def follow(srv, r):
    while r.status_code == 302:
        r = srv["t"].get(r.headers["Location"])
    return r


# ---------------------------------------------------------------------------
# 작은 부품
# ---------------------------------------------------------------------------
def test_numbers_exam_and_reply_parsing():
    assert A.parse_numbers("21, 29 31 - 34") == [21, 29, 31, 32, 33, 34]
    assert A.parse_numbers("41~42, 21번") == [21, 41, 42]
    for bad in ("", "3", "21, abc", "18-45"):
        with pytest.raises(A.AuthorError):
            A.parse_numbers(bad)
    assert A.units_of([21, 41, 42, 44]) == [(21, (21,)), (41, (41, 42)), (43, (43, 44, 45))]
    assert A.detect_exam("2025학년도 9월 고2 전국연합학력평가 문제지 영어 영역") == ("2025년 9월 고2 전국연합학력평가",
                                                                       "2025.09 고2")
    assert A.detect_exam("2026학년도 대학수학능력시험 9월 모의평가 문제지")[1] == "2025.09 모평"
    assert A.detect_exam("2026학년도 대학수학능력시험 문제지")[1] == "2025.11 수능"
    assert A.detect_exam("영어 영역") == ("", "")
    assert json.loads(A.parse_json_reply('설명이에요\n```json\n{"a": 1}\n```\n끝')) == {"a": 1}
    assert json.loads(A.parse_json_reply('앞 {"b": [1, 2]} 뒤')) == {"b": [1, 2]}
    with pytest.raises(ValueError):
        A.parse_json_reply("JSON 없음")
    usage = {"input_tokens": 20000, "output_tokens": 6000}
    assert C.cost_usd("claude-opus-5-5", usage) == 0.2 and C.cost_usd("claude-sonnet-5-5", usage) == 0.1
    assert C.cost_usd("claude-haiku-5-5", usage) == 0.005                     # 20000×0.10 + 6000×0.50
    big = {"input_tokens": 20000, "cache_read_input_tokens": 90000, "output_tokens": 6000}   # 요청 하나 10만 넘음
    assert C.cost_usd("claude-haiku-5-5", big) == 0.0295                      # 비싼 구간: 0.50 · 0.05 · 2.50
    assert C.cost_usd("모르는-모델", usage) == C.cost_usd("gpt-6.2-astra", usage)   # 모르면 가장 비싼 값으로
    assert list(C.MODELS)[0] == C.DEFAULT_MODEL == "claude-haiku-5-5"         # 싼 것부터, 기본은 가장 싼 것
    assert A.example_for(forgetting_unit()) == "02_2211_32.json"                       # 빈칸 → 빈칸 예시


def test_package_examples_match_repo():
    """서버 이미지에는 examples/가 없어서 패키지 안에 같은 파일을 둔다 — 서로 달라지지 않게."""
    for f in A.EXAMPLES.glob("*.json"):
        repo = next(EXAMPLES.rglob(f.name))
        assert f.read_bytes() == repo.read_bytes(), f.name
    assert set(A.FULL_EXAMPLES) | {n for _, n in A.TYPE_EXAMPLES} | {A.DEFAULT_EXAMPLE, A.SET_EXAMPLE} <= \
        {f.name for f in A.EXAMPLES.glob("*.json")}


def test_translation_rule_s202(make, raw_original):
    """해석을 다듬으면 S202 — 해설지 [해석]과 글자 그대로 (띄어쓰기 · 따옴표 · `백틱`은 상관없음)."""
    from tutorkit.rules import Context, Scope, run

    L = make(raw_original)
    p = L.passage
    ko = " ".join(k for _, k in p.sents)
    src = {f"{p.exam_short}|{p.no}": " ".join(plain_english(en) for en, _ in p.sents), f"{p.exam_short}|{p.no}|ko": ko}
    ctx = Context(sources=src)
    assert [v for v in run(Scope.SOURCE, L, ctx) if v.rule in ("S201", "S202")] == []
    bad = dict(raw_original)
    bad["sents"] = [list(s) for s in raw_original["sents"]]
    bad["sents"][2][1] = bad["sents"][2][1].replace("확보한다", "만든다")
    bad["sents"][0][1] = bad["sents"][0][1].replace(" ", "  ")                   # 띄어쓰기만 다름 → 괜찮음
    vs = [v for v in run(Scope.SOURCE, make(bad, "bad.json"), ctx) if v.rule == "S202"]
    assert len(vs) == 1 and "3번 문장" in vs[0].message


def test_client_errors_and_retry(claude):
    sleeps = []
    c = C.ClaudeClient(sleep=sleeps.append)
    assert "claude-opus-5-5" in c.models()
    claude.mode = "429_once"
    text, usage, stop = c.message(model="claude-opus-5-5", system=[{"type": "text", "text": "x"}],
                                  messages=[{"role": "user", "content": [{"type": "text", "text":
                                             "exam: 시험\nexam_short: 2025.09 고2\nno: 21\n"}]}])
    assert sleeps and stop == "end_turn" and usage["output_tokens"] == 4000 and '"exam_short": "2025.09 고2"' in text
    claude.mode = "credit"
    with pytest.raises(C.ClaudeError, match="크레딧이 부족해요"):
        c.message(model="claude-opus-5-5", system=[], messages=[{"role": "user", "content": "x"}])
    with pytest.raises(C.ClaudeError, match="키가 맞지 않아요"):
        C.ClaudeClient(key="wrong-key-000000000000000000").models()


def test_client_spend_limits(claude):
    """Console에서 정한 사용 한도(400) · 등급의 한 달 최대 사용액(429, 다시 해 봐야 안 됨 → 바로 멈춤)."""
    sleeps = []
    c = C.ClaudeClient(sleep=sleeps.append)
    msg = [{"role": "user", "content": "x"}]
    claude.mode = "spend_limit"
    with pytest.raises(C.ClaudeError, match="Spend limits에서") as e:
        c.message(model="claude-opus-5-5", system=[], messages=msg)
    assert e.value.code == 400 and "크레딧" not in str(e.value)
    claude.mode, claude.calls = "tier_cap", 0
    with pytest.raises(C.ClaudeError, match="한국 오전 9시") as e:
        c.message(model="claude-opus-5-5", system=[], messages=msg)
    assert e.value.code == 429 and claude.calls == 1 and sleeps == []


# ---------------------------------------------------------------------------
# 폰 화면 · 서버에서 끝까지
# ---------------------------------------------------------------------------
def test_import_writes_checked_passage(srv, claude, monkeypatch):
    monkeypatch.setattr("tutorkit.ai.author.extract_units", lambda mun, hsj, nums: [forgetting_unit(n) for n in nums])
    t = srv["t"]
    page = t.get("/t/import").get_data(as_text=True)
    assert "모의고사 PDF에서 가져오기" in page and "이번 달 약 $0.00 / 상한 $20" in page
    assert re.search(r'value="claude-haiku-5-5" selected>Haiku 5.5 · 가장 쌈 · 약 \$0.01', page), page[:4000]
    assert "Opus 5.5 · 가장 좋음 · 약 $0.35" in page
    assert "모의고사 PDF에서 가져오기" in t.get("/t/passages").get_data(as_text=True)
    r = follow(srv, start(srv))
    body = r.get_data(as_text=True)
    assert r.status_code == 200 and "2025.09 고2 · 21번" in body, body[:3000]
    assert "검사 통과" in body or "경고 있음" in body
    req = claude.got[0]
    assert req["model"] == "claude-opus-5-5" and req["system"][-1]["cache_control"] == {"type": "ephemeral"}
    task = req["messages"][0]["content"][-1]["text"]
    assert "exam_short: 2025.09 고2" in task and "[해설지 [해석]만" in task and "02_2211_32.json" in task
    assert "variants" in task and "anim" in task and "S201" in req["system"][0]["text"]
    con = wdb.connect(srv["data"] / wdb.DB_NAME)
    row = con.execute("SELECT * FROM passages").fetchone()
    assert row["name"] == "2025.09 고2 21" and row["origin"].startswith("ai:claude-opus-5-5:i_")
    assert json.loads(row["source"])["2025.09 고2|21|ko"].startswith("우리 대부분은")
    imp = con.execute("SELECT * FROM imports").fetchone()
    assert imp["status"] == "done" and imp["usd"] > 0
    unit = json.loads(imp["result"])["units"][0]
    assert unit["status"] in ("ok", "warn") and unit["errors"] == 0 and unit["rounds"] == 1, unit
    assert con.execute("SELECT usd, calls FROM ai_usage").fetchone()["calls"] == 1
    p = t.get(f"/t/p/{row['id']}").get_data(as_text=True)
    assert "AI 작성" in p and "내용 확인" in p and "less a weakness than a filter" in p and "S201 · S202" in p
    # 고쳐 올려도 원본과 계속 대조 — 해석을 다듬으면 S202 경고
    d = json.loads(row["body"])
    d["sents"][0][1] = "대부분의 사람은 망각을 그냥 기억 실패라고 본다."
    from io import BytesIO

    t.post("/t/passages", data={"csrf": srv["csrf"], "files": [(BytesIO(json.dumps(d, ensure_ascii=False).encode()),
                                                                "2025.09 고2 21.json")]},
           content_type="multipart/form-data")
    probs = json.loads(con.execute("SELECT problems, origin FROM passages").fetchone()["problems"])
    assert any(x["rule"] == "S202" for x in probs)
    assert con.execute("SELECT origin FROM passages").fetchone()["origin"] == ""          # 선생님이 고쳐 올림


def test_import_fixes_after_check_then_retry(srv, claude, monkeypatch):
    monkeypatch.setattr("tutorkit.ai.author.extract_units", lambda mun, hsj, nums: [forgetting_unit(n) for n in nums])
    claude.mode = "bad_first"                                   # 첫 답은 원문 한 낱말을 바꿈 → S201 → 고쳐 쓰기
    follow(srv, start(srv))
    assert claude.calls == 2
    second = claude.got[1]["messages"]
    assert len(second) == 3 and "S201" in second[2]["content"] and "원문" in second[2]["content"]
    con = wdb.connect(srv["data"] / wdb.DB_NAME)
    res = json.loads(con.execute("SELECT result FROM imports").fetchone()["result"])
    assert res["units"][0]["rounds"] == 2 and res["units"][0]["status"] in ("ok", "warn")
    # 끝내 못 읽으면 '못 만듦' → 다시 하기
    claude.mode, claude.calls = "garbage", 0
    r = follow(srv, start(srv, numbers="29"))
    body = r.get_data(as_text=True)
    assert "못 만듦" in body and "안 된 번호만 다시" in body and claude.calls == 3
    iid = re.search(r"/t/import/(i_[a-z0-9]+)/retry", body).group(1)
    claude.mode = "ok"
    r = follow(srv, srv["t"].post(f"/t/import/{iid}/retry", data={"csrf": srv["csrf"]}))
    assert "검사 통과" in r.get_data(as_text=True) or "경고 있음" in r.get_data(as_text=True)


def test_import_cheap_first_then_stronger_retry(srv, claude, monkeypatch):
    """싼 모델(Haiku)로 먼저 → 안 된 번호만 한 단계 좋은 모델(처음 골라 둠)로 다시 — 된 번호는 다시 사지 않음."""
    monkeypatch.setattr("tutorkit.ai.author.extract_units", lambda mun, hsj, nums: [forgetting_unit(n) for n in nums])
    claude.mode = "garbage"
    body = follow(srv, start(srv, numbers="29", model="claude-haiku-5-5")).get_data(as_text=True)
    assert "못 만듦" in body and {g["model"] for g in claude.got} == {"claude-haiku-5-5"}
    assert re.search(r'value="claude-sonnet-5-5" selected>Sonnet 5.5 · 중간', body), body[-3000:]
    assert "Haiku 5.5 · 3번 써서" in body
    iid = re.search(r"/t/import/(i_[a-z0-9]+)/retry", body).group(1)
    claude.mode, n = "ok", len(claude.got)
    r = follow(srv, srv["t"].post(f"/t/import/{iid}/retry", data={"csrf": srv["csrf"], "model": "claude-sonnet-5-5"}))
    body = r.get_data(as_text=True)
    assert "Sonnet 5.5 · 1번 써서" in body and [g["model"] for g in claude.got[n:]] == ["claude-sonnet-5-5"]
    con = wdb.connect(srv["data"] / wdb.DB_NAME)
    assert con.execute("SELECT origin FROM passages").fetchone()["origin"].startswith("ai:claude-sonnet-5-5:")
    assert con.execute("SELECT model FROM imports").fetchone()["model"] == "claude-sonnet-5-5"
    assert wdb.get_meta(con, "ai_model") == "claude-haiku-5-5"            # 다음 가져오기는 여전히 싼 모델로
    # 모르는 모델을 보내면 그대로 (Sonnet)
    srv["t"].post(f"/t/import/{iid}/retry", data={"csrf": srv["csrf"], "model": "gpt-5"})
    assert con.execute("SELECT model FROM imports").fetchone()["model"] == "claude-sonnet-5-5"


def test_import_guards(srv, claude, monkeypatch):
    monkeypatch.setattr("tutorkit.ai.author.extract_units", lambda mun, hsj, nums: [forgetting_unit(n) for n in nums])
    assert "PDF가 아니에요" in start(srv, mun=(__import__("io").BytesIO(b"hello"), "x.pdf")).get_data(as_text=True)
    assert "18~45번" in start(srv, numbers="5").get_data(as_text=True)
    r = start(srv, exam="")                                                    # 가짜 PDF라 시험 이름을 못 읽음
    assert r.status_code == 400 and "시험 이름을 읽지 못했어요" in r.get_data(as_text=True)
    monkeypatch.setenv("TUTORKIT_AI_MONTHLY_USD", "0.1")
    assert "상한을 넘어요" in start(srv).get_data(as_text=True)
    monkeypatch.delenv("TUTORKIT_AI_MONTHLY_USD")
    claude.mode = "credit"                                                     # 크레딧 부족 → 멈추고 까닭
    body = follow(srv, start(srv)).get_data(as_text=True)
    assert "크레딧이 부족해요" in body and "못 만듦" in body
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    r = start(srv)
    assert r.status_code == 400 and "Claude API 키가 없어요" in r.get_data(as_text=True)
    assert srv["app"].test_client().get("/t/import").status_code == 302         # 선생님만


def test_cli_ai_key_and_secret(claude, tmp_path, monkeypatch):
    from tutorkit.cli import app as cli

    saved = {}
    monkeypatch.setattr("tutorkit.userenv.save", lambda name, value: saved.__setitem__(name, value))
    run = CliRunner().invoke
    monkeypatch.setattr("tutorkit.userenv.read_secret", lambda prompt: KEY)
    r = run(cli, ["ai", "key"])
    assert r.exit_code == 0 and saved == {"ANTHROPIC_API_KEY": KEY} and KEY not in r.output and "키 확인" in r.output
    saved.clear()
    monkeypatch.setattr("tutorkit.userenv.read_secret", lambda prompt: "sk-ant-wrong-000000000000000000")
    r = run(cli, ["ai", "key"])
    assert r.exit_code == 2 and not saved and "저장하지 않았어요" in r.output
    assert run(cli, ["ai", "key", "--remove"]).exit_code == 0 and saved == {"ANTHROPIC_API_KEY": None}
    # web secret: 있는 키를 모두 한 번에 (값은 화면에 안 보이게)
    calls = []

    class Done:
        returncode, stdout, stderr = 0, "Secrets are staged", ""

    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/fly" if name == "fly" else None)
    monkeypatch.setattr("subprocess.run", lambda cmd, **kw: calls.append((cmd, kw)) or Done())
    monkeypatch.setenv("ELEVENLABS_API_KEY", "sk_el_value_for_test")
    (tmp_path / "fly.toml").write_text('app = "tutorkit-bm"\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    r = run(cli, ["web", "secret"])
    assert r.exit_code == 0 and "ELEVENLABS_API_KEY, ANTHROPIC_API_KEY" in r.output and KEY not in r.output
    assert calls[0][1]["input"] == f"ELEVENLABS_API_KEY=sk_el_value_for_test\nANTHROPIC_API_KEY={KEY}\n"


@pytest.mark.slow
def test_extract_units_from_pdfs_end_to_end(srv, claude, tmp_path):
    """같은 구조(2단 문제지 · 3단 해설지)의 합성 PDF → 원문 · [해석] 뽑기 → 가짜 Claude → 대조 통과."""
    weasyprint = pytest.importorskip("weasyprint")
    from io import BytesIO

    u = forgetting_unit(21)
    css = ("<style>@page{size:A4;margin:15mm} body{font-family:'DejaVu Serif','Noto Sans CJK KR';font-size:9pt}"
           ".c{column-count:%d;column-gap:12mm} p{margin:0 0 3mm 0}</style>")
    head = "<p>2025학년도 9월 고2 전국연합학력평가 문제지 영어 영역</p>"
    q = [f"<p>{n}. 다음 글의 요지로 가장 적절한 것은?</p><p>Filler text for question {n}. " * 2 + "</p>"
         for n in (18, 19, 20)]
    q.append("".join(f"<p>{line}</p>" for line in u.questions.split("\n")))
    q.append("<p>22. 다음 글의 주제로 가장 적절한 것은?</p><p>Another passage about habits.</p>")
    mun = weasyprint.HTML(string=css % 2 + head + "<div class='c'>" + "".join(q) + "</div>").write_pdf()
    h = []
    for n in (19, 20, 21, 22):
        tr = u.translation if n == 21 else f"{n}번 문항의 해석입니다."
        h += [f"<p>{n}. [출제의도] 내용 파악</p>", f"<p>[해석] {tr}</p>", "<p>[해설] 해설 내용</p>"]
    hsj = weasyprint.HTML(string=css % 3 + "<div class='c'>" + "".join(h) + "</div>").write_pdf()
    form = {"csrf": srv["csrf"], "numbers": "21", "exam": "", "model": "claude-sonnet-5-5", "variants": "1",
            "mun": (BytesIO(mun), "mun.pdf"), "hsj": (BytesIO(hsj), "hsj.pdf")}
    body = follow(srv, srv["t"].post("/t/import", data=form, content_type="multipart/form-data")).get_data(as_text=True)
    assert "2025.09 고2 · 21번" in body and ("검사 통과" in body or "경고 있음" in body), body[:3000]
    task = claude.got[0]["messages"][0]["content"][-1]["text"]
    assert "Most of us assume that forgetting" in task and "우리 대부분은 망각이" in task and "anim" not in task
    assert claude.got[0]["model"] == "claude-sonnet-5-5"
    con = wdb.connect(srv["data"] / wdb.DB_NAME)
    probs = json.loads(con.execute("SELECT problems FROM passages").fetchone()["problems"])
    assert not [x for x in probs if x["rule"] in ("S201", "S202")], probs
    assert threading.active_count() >= 1
    assert Path(srv["data"] / "imports").exists()


@pytest.mark.parametrize("hdr", ["[41~42] 다음 글을 읽고", "[41～42] 다음 글을 읽고", "[41∼42] 다음 글을 읽고",
                                 "[43〜45] 다음 글을 읽고", " [41 ~ 42] 다음", "[41-42] 다음", "[41번~42번] 다음"])
def test_set_header_accepts_every_tilde(hdr):
    """한글 문서에서 만든 PDF는 물결이 ∼(U+223C) — 예전에는 장문 지문을 통째로 놓쳐 41~42 · 43~45가 늘 S201에 걸렸다."""
    from tutorkit.extract import SET_HDR

    assert SET_HDR.match(hdr)


def test_set_without_passage_is_not_written(monkeypatch):
    """장문 문항은 찾았는데 지문이 없으면 쓰지 않고 까닭을 알린다 (원문 없이 쓰면 대조가 다 걸리고 돈만 듦)."""
    from tutorkit import extract as X

    monkeypatch.setattr(X, "question_blocks", lambda *a, **k: {"41": "41. 윗글의 제목으로", "42": "42. 밑줄 친"})
    monkeypatch.setattr(X, "explanation_blocks", lambda *a, **k: ({"41": "41. [출제의도] x\n[해석] 해석"}, {}))
    u = A.extract_units("m.pdf", "h.pdf", [41])[0]
    assert u.numbers == (41, 42) and "장문 지문" in u.problem and "41~42" in u.problem


def test_source_label_shows_set_range():
    from tutorkit.model import source_label

    assert source_label("2022.03 고1 41번") == "2022.03 고1 41~42번"
    assert source_label("2025.11 수능 43번") == "2025.11 수능 43~45번"
    assert source_label("2022.11 고1 21번") == "2022.11 고1 21번"
    assert source_label("교과서 3과 41번") == "교과서 3과 41번"


def test_anim_level_out_of_range_is_clamped():
    from tutorkit.model import CompareItem

    assert CompareItem(text="a", level=0).level == 1 and CompareItem(text="a", level=7).level == 3


def test_salvage_drops_broken_optional_section(monkeypatch):
    """anim · variants 형식 오류만 남으면 그 칸만 빼고 지문은 살린다 — 원문 대조 문제가 남으면 손대지 않는다."""
    calls = []

    def fake_must_fix(text, name, **kw):
        calls.append(json.loads(text))
        return ([], ["ok"]) if "anim" not in json.loads(text) else (["형식: x.json: anim.panels.2.type: bad"], [])

    monkeypatch.setattr(A, "must_fix", fake_must_fix)
    bad = ["형식: x.json: anim.panels.2.type: bad"]
    res = A.Authored(41, text=json.dumps({"no": 41, "anim": {"panels": []}}), fix=bad)
    A._salvage(res, "x", exam_short="2026.10 고2", no=41, sources={})
    assert res.ok and res.dropped == ["anim"] and "anim" not in json.loads(res.text)
    res = A.Authored(41, text=json.dumps({"no": 41}), fix=["S201 1번 문장 조각이 원문에 없음"])
    A._salvage(res, "x", exam_short="2026.10 고2", no=41, sources={})
    assert not res.ok and not res.dropped


def test_hsj_set_translation_and_page_numbers(monkeypatch):
    """해설지 장문 해석은 '41~42 장문의 이해' 머리 아래 한 번만 — 앞 번호(40)나 다음 묶음에 섞이지 않게,
    단 사이에 끼어든 쪽 번호 줄은 해석에서 뺀다 (2026.10 고2에서 실제로 남, dev40). 지어낸 글로 시험."""
    from tutorkit import extract as X

    stream = "\n".join([
        "정답표", "40. [출제의도] 요약", "[해석] 사십 번 해석이다.", "41~42 장문의 이해", "[해석] 장문 하나의",
        "3", "해석이다.", "41. [출제의도] 제목", "42. [출제의도] 어휘", "43∼45 장문의 이해", "[해석]", "(A)",
        "장문 둘의 해석이다.", "43. [출제의도] 순서", "44. [출제의도] 지칭", "45. [출제의도] 내용"])
    monkeypatch.setattr(X, "column_stream", lambda path, n: stream)
    h, _ = X.explanation_blocks("x.pdf")
    assert X.translation_only(h["40"]) == "사십 번 해석이다."
    assert X.translation_only(h["41_set"]) == "장문 하나의 해석이다."
    assert X.translation_only(h["43_set"]) == "(A) 장문 둘의 해석이다."
    assert X.translation_only(h["42"]) == ""                     # 다음 묶음 해석이 42번에 붙지 않음
    monkeypatch.setattr(X, "question_blocks", lambda *a, **k: {
        "41_passage": "[41~42] 다음 글 " + "x" * 200, "41": "41. q", "42": "42. q",
        "43_passage": "[43~45] 다음 글 " + "y" * 200, "43": "43. q", "44": "44. q", "45": "45. q"})
    u41, u43 = A.extract_units("m.pdf", "h.pdf", [41, 43])
    assert u41.translation == "장문 하나의 해석이다." and u43.translation.endswith("장문 둘의 해석이다.")


def test_api_import_checks_like_web(srv, claude):
    """자동 업로더용 모의고사 가져오기 입구 — 선생님 키로만, 웹과 같은 검사 (dev42)."""
    import base64

    api = srv["app"].test_client()
    H = {"Authorization": f"Bearer {srv['key']}"}
    junk = base64.b64encode(b"not a pdf").decode()
    assert api.post("/api/t/import", json={"mun": junk, "hsj": junk, "numbers": "21"}).status_code == 401
    assert api.post("/api/t/import", json={"mun": "!!", "hsj": junk, "numbers": "21"}, headers=H).status_code == 400
    r = api.post("/api/t/import", json={"mun": junk, "hsj": junk, "numbers": "21"}, headers=H)
    assert r.status_code == 400 and "PDF가 아니에요" in r.json["error"]


def test_hsj_without_haeseok_label_and_other_subjects(monkeypatch):
    """서울시 교육청 3월 해설지처럼 '[해석]' 표지 없이 바로 해석이 오고 어휘 목록으로 끝나는 모양,
    여러 과목이 한 파일에 있어 같은 번호가 두 번 나오는 해설지 (dev43). 지어낸 글로 시험."""
    from tutorkit import extract as X

    stream = "\n".join([
        "30. [출제의도] 원의 성질을 이용하여 선분의 길이를 구한다.", "삼각형 ABC 에서 AB = 3 이다.",
        "23. [출제의도] 글의 주제를 추론한다.", "사람들은 더 많은 휴가를 받게", "2023학년도 6월",
        "되었다. 철도가 생기면서",
        "Brighton 같은 리조트가 생겼다.", "social 사회의", "economic 경제의",
        "30. [출제의도] 문맥상 적절하지 않은 어휘를 찾는다.", "산업 사회가 바뀌었다.", "④ strengthened→destroyed",
        "employment 고용", "growth 성장"])
    monkeypatch.setattr(X, "column_stream", lambda path, n: stream)
    h, _ = X.explanation_blocks("x.pdf")
    want = "사람들은 더 많은 휴가를 받게 되었다. 철도가 생기면서 Brighton 같은 리조트가 생겼다."
    assert X.translation_only(h["23"]) == want
    assert X.translation_only(h["30"]) == "산업 사회가 바뀌었다."                 # 수학 30번이 아니라 영어 30번
