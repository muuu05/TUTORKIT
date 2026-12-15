"""단어 시험 (2.0.0.dev59) — 워드마스터 고정 · DAY만 고르면 30문항을 학생 폰 숙제로 바로.
진짜 AI 대신 가짜(FakeAI): 쓰기 요청엔 형식에 맞는 문항을, 다시 풀기 요청엔 정답 번호를 돌려준다."""

from __future__ import annotations

import json
import re
from collections import Counter

import pytest

from tutorkit.ai import wordtest as W
from tutorkit.web import create_app, init_data, service, vocab
from tutorkit.web import db as wdb

# 지어낸 단어 목록이 아니라 '단어처럼 생긴' 시험용 낱말 — 글자만 맞으면 된다
POOL = [(40 + i // 40, f"{a}{b}word") for i, (a, b) in
        enumerate((a, b) for a in "abcdefghijklmnopqrstuvwxyz" for b in "abcdefghijklmnopqrstuvwxyz")][:120]


class FakeAI:
    """mode: '' 정상 · 'bad_first'(b2 첫 답의 빈칸이 없음) · 'doubt_once'(b1을 처음 풀 때 다른 번호) ·
    'doubt_always'(b1은 늘 다른 번호 → 빠짐)."""

    def __init__(self, mode: str = ""):
        self.mode, self.calls, self.answers, self.writes, self.checks = mode, 0, {}, 0, 0

    def message(self, *, model, system, messages, max_tokens=0):
        self.calls += 1
        sys_text = system[0]["text"]
        user = messages[-1]["content"][0]["text"]
        usage = {"input_tokens": 1000, "output_tokens": 500}
        if sys_text.startswith(W.MARK + "-CHECK"):
            self.checks += 1
            out = []
            for block in user.split("\n\n"):
                key = re.match(r"\[(\w+)\]", block).group(1)
                opts = re.findall(r"\d\) ([^\n]+?)(?=  \d\)|$)", block.split("\n")[-1])
                pick = [o.lower() for o in opts].index(self.answers[key].lower()) + 1
                if key == "b1" and (self.mode == "doubt_always" or (self.mode == "doubt_once" and self.checks == 1)):
                    pick = pick % 5 + 1
                out.append({"key": key, "pick": pick, "doubt": ""})
            return json.dumps({"answers": out}), usage, "end_turn"
        self.writes += 1
        pool = re.findall(r"\b([a-z]{2}word)\b", user.split("[쓸 문항]")[0])
        free = [w for w in user.split("[남은 단어]")[1].split("\n", 1)[1].split(", ")]
        items = []
        for key, kind, tgt in re.findall(r"^- (\w+) (\w+) target=(\S+)", user, re.M):
            if kind == "common" or tgt.startswith("?"):
                tgt = free.pop(0).strip()
            others = [w for w in pool if w != tgt][:4]
            it = {"key": key, "type": kind, "target": tgt, "why": f"{tgt} 뜻 — 문맥에 맞음"}
            if kind == "blank":
                it.update(sentence="Most students in the class tried to ___ the new rules during the long term.",
                          options=[tgt] + others, answer=tgt)
                if self.mode == "bad_first" and key == "b2" and self.writes == 1:
                    it["sentence"] = "Most students in the class tried hard to follow the new rules this term."
            elif kind == "syn":
                it.update(sentence=f"The council voted to [[{tgt}]] the plan after a long and careful discussion.",
                          options=["approve", "delay", "cancel", "ignore", "question"], answer="approve")
            elif kind == "odd":
                it.update(sentence="The new policy will ___ the way people travel to work every day.",
                          options=["change", "shape", "affect", "alter", tgt], answer=tgt)
            else:
                it.update(sentences=["She tried hard to ___ the problem before the meeting started.",
                                     "Please ___ the box carefully because it is very heavy."],
                          options=[tgt] + others, answer=tgt)
            self.answers[key] = it["answer"]
            items.append(it)
        return json.dumps({"items": items}), usage, "end_turn"


def test_forms_cover_common_inflections():
    assert {"abandoned", "abandoning", "abandons"} <= W.forms("abandon")
    assert {"relies", "relied"} <= W.forms("rely") and "sought" in W.forms("seek")
    assert {"admitted", "admitting"} <= W.forms("admit") and "panicked" in W.forms("panic")
    assert {"decreasing", "decreased"} <= W.forms("decrease") and "gently" in W.forms("gentle")


def test_verify_catches_problems():
    idx = W.form_index(["abandon", "approve", "delay", "cancel", "ignore", "resist"])
    good = {"type": "blank", "target": "abandon", "sentence": "They had to ___ the ship before the storm came.",
            "options": ["abandoned", "approved", "delayed", "cancelled", "ignored"], "answer": "abandoned",
            "why": "abandon 버리다"}
    good["options"][0] = "abandon"
    good["answer"] = "abandon"
    assert W.verify("blank", good, idx, set()) == []
    assert any("이미 씀" in e for e in W.verify("blank", good, idx, {"abandon"}))
    bad = dict(good, sentence="They had to leave the ship before the storm came.")
    assert any("빈칸" in e for e in W.verify("blank", bad, idx, set()))
    bad = dict(good, options=["abandon", "approve", "delay", "cancel", "cancel"])
    assert any("겹침" in e for e in W.verify("blank", bad, idx, set()))
    bad = dict(good, target="happy")
    assert any("DAY 단어가 아님" in e for e in W.verify("blank", bad, idx, set()))
    bad = dict(good, options=["abandon", "happy", "sad", "glad", "mad"])
    assert any("DAY 단어가" in e for e in W.verify("blank", bad, idx, set()))
    syn = {"type": "syn", "target": "resist", "sentence": "Few people can [[resist]] such a tempting offer at all.",
           "options": ["withstand", "abandon", "approve", "resisting", "delay"], "answer": "withstand", "why": "견디다"}
    assert any("target 단어가 있음" in e for e in W.verify("syn", syn, idx, set()))
    assert W.verify("syn", dict(syn, options=["withstand", "abandon", "approve", "cancel", "delay"]), idx, set()) == []


def test_plan_answers_is_balanced_without_triples():
    a = W.plan_answers(30, 7)
    assert Counter(a) == {i: 6 for i in range(5)}
    assert all(not (a[i] == a[i + 1] == a[i + 2]) for i in range(28))


@pytest.mark.parametrize("mode", ["", "bad_first", "doubt_once"])
def test_make_builds_thirty_checked_questions(mode):
    ai = FakeAI(mode)
    got = W.make(ai, "claude-haiku-5-5", POOL, (40, 42), seed=5)
    qs = got.questions
    assert len(qs) == 30 and not got.failed
    assert [q.type_label for q in qs] == [W.LABEL[k] for k in W.KINDS for _ in range(W.COUNTS[k])]
    assert Counter(q.answer for q in qs) == {i: 6 for i in range(5)}
    assert len({q.qid for q in qs}) == 30 and len({q.meta["target"] for q in qs}) == 30
    assert qs[0].source == "워드마스터 수능 2000 DAY 40~42" and qs[0].license == "restricted"
    syn = next(q for q in qs if q.meta["kind"] == "syn")
    assert [r.kind for r in syn.body[0].runs] == ["text", "ul", "text"] and syn.choices[syn.answer] == "approve"
    common = next(q for q in qs if q.meta["kind"] == "common")
    assert len(common.body) == 2 and all(any(r.kind == "blank" for r in p.runs) for p in common.body)
    if mode == "bad_first":
        assert ai.writes >= 2                                          # b2를 고쳐 쓰게 함
    if mode == "doubt_once":
        assert ai.writes >= 2 and ai.checks >= 2                       # 흔들린 b1만 다시 쓰고 다시 풂
    assert got.usd > 0 and got.calls == ai.calls


def test_make_drops_items_that_stay_ambiguous():
    got = W.make(FakeAI("doubt_always"), "claude-haiku-5-5", POOL, (40, 42), seed=5)
    assert len(got.questions) == 29 and [k for k, _ in got.failed] == ["b1"]
    assert "다시 풀었더니" in got.failed[0][1]


def test_make_needs_enough_words():
    with pytest.raises(W.WordTestError):
        W.make(FakeAI(), "claude-haiku-5-5", POOL[:20], (40, 40), seed=1)


# ---------------------------------------------------------------------------
# 서버 흐름
# ---------------------------------------------------------------------------
@pytest.fixture()
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key-not-real-0000000000")
    data = tmp_path / "webdata"
    key = init_data(data)
    app = create_app(data, dev=True, testing=True)
    t = app.test_client()
    assert t.post("/t/login", data={"key": key}).status_code == 302
    t.get("/t/")
    with t.session_transaction() as sess:
        token = sess["csrf"]
    return {"app": app, "t": t, "csrf": token, "data": data}


def _con(srv):
    return wdb.connect(srv["data"] / wdb.DB_NAME, srv["data"] / wdb.ANALYTICS_NAME)


def test_page_without_list_explains(srv):
    html = srv["t"].get("/t/wordtest").get_data(as_text=True)
    assert "단어 시험" in html and "목록이 아직 없어요" in html
    assert "/t/wordtest" in srv["t"].get("/t/passages").get_data(as_text=True)      # 만들기 카드


def test_wordtest_goes_straight_to_student(srv, monkeypatch):
    ai = FakeAI("doubt_once")
    monkeypatch.setattr("tutorkit.ai.claude.AIClient", lambda: ai)
    con = _con(srv)
    vocab.save_list(con, vocab.WORDMASTER, [{"day": d, "word": w, "meaning": ""} for d, w in POOL])
    s, _code = service.add_student(con, "승우")
    t = srv["t"]
    html = t.get("/t/wordtest").get_data(as_text=True)
    assert "DAY 40 (40개)" in html and "승우" in html
    # 없는 DAY · 학생을 안 고르면 막는다 (AI를 부르기 전에)
    r = t.post("/t/wordtest", data={"csrf": srv["csrf"], "d1": "60", "d2": "61", "sids": s["id"]})
    assert r.status_code == 400 and "목록에 있는 DAY" in r.get_data(as_text=True)
    r = t.post("/t/wordtest", data={"csrf": srv["csrf"], "d1": "40", "d2": "42", "model": "claude-haiku-5-5"})
    assert r.status_code == 400 and "학생을 골라" in r.get_data(as_text=True)
    assert ai.calls == 0
    r = t.post("/t/wordtest", data={"csrf": srv["csrf"], "d1": "40", "d2": "42", "sids": s["id"],
                                    "model": "claude-haiku-5-5", "notify": "1"})
    while r.status_code == 302:
        r = t.get(r.headers["Location"])
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "단어 시험 DAY 40~42" in html and "보냈어요" in html
    a = con.execute("SELECT * FROM assignments ORDER BY created_at DESC").fetchone()
    q = json.loads(a["qset"])["questions"]
    assert a["kind"] == "homework" and len(q) == 30 and a["show_answers"] == 1
    assert con.execute("SELECT student_id FROM targets WHERE assignment_id = ?", (a["id"],)).fetchone()[0] == s["id"]
    assert con.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0                  # 미리보기 없이 바로
    # 학습 분석 DB에는 단어 글을 넣지 않는다 — 문항 메타데이터만
    row = con.execute("SELECT * FROM an.items WHERE content = ?", (a["id"],)).fetchone()
    assert row["vtype"] == "wordtest" and row["points"] == "[]"
    vals = " ".join(str(v) for r_ in con.execute("SELECT * FROM an.items WHERE content = ?", (a["id"],))
                    for v in dict(r_).values() if v is not None)
    assert not any(x["meta"]["target"] in vals for x in q)
    assert db_month(con) > 0


def db_month(con) -> float:
    from tutorkit.web import imports

    return imports.month_usd(con)
