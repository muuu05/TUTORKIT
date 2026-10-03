"""문항 은행 · 학생 기록 · 리포트 · 제안."""

import json

import pytest

from tutorkit import bank as B
from tutorkit import report as R
from tutorkit.variants import build_set
from tutorkit.variants.model import CIRCLED


@pytest.fixture()
def data(tmp_path):
    return tmp_path / "data"


@pytest.fixture()
def qset(original):
    return build_set([original.passage], ["grammar", "grammar-abc", "order", "grammar-fix"], seed=5, name="망각 세트")


def test_save_set_is_idempotent_and_versioned(data, qset, original):
    sid, path, created = B.save_set(qset, data, "2026-10-01")
    assert created and sid == "2026-10-01_망각-세트_s5" and path.exists()
    assert B.save_set(qset, data, "2026-10-01")[2] is False             # 같은 내용 → 그대로
    other = build_set([original.passage], ["order"], seed=5, name="망각 세트")
    sid2, _, created2 = B.save_set(other, data, "2026-10-01")
    assert created2 and sid2 == sid + "-2"                              # 이름이 같아도 내용이 다르면 새 ID
    assert [s.set_id for s in B.list_sets(data)] == [sid, sid2]


@pytest.mark.parametrize("text", ["③①④", "3 1 4", "3,1,4", "③ ① ④"])
def test_parse_choice_responses(text, original):
    qs = build_set([original.passage], ["grammar", "order", "insert"], seed=1, name="x")
    assert B.parse_responses(text, qs) == [3, 1, 4]


def test_parse_written_and_blank(qset):
    assert B.parse_responses("2 - 5 2/3", qset) == [2, None, 5, [2.0, 3.0]]


@pytest.mark.parametrize("text, msg", [("2 1", "응답 2개"), ("2 1 9 2/3", "1~5"), ("2 1 5 3", "서술형")])
def test_parse_errors(text, msg, qset):
    with pytest.raises(B.BankError) as e:
        B.parse_responses(text, qset)
    assert msg in str(e.value)


def test_record_requires_banked_set(data, qset):
    with pytest.raises(B.BankError):
        B.record(data, "학생A", qset, [1, 1, 1, [1, 3]])


def _setup(data, qset, responses: str, date="2026-10-01", student="학생A"):
    sid, _, _ = B.save_set(qset, data, date)
    banked = B.load_set(data, sid)
    B.record(data, student, banked, B.parse_responses(responses, banked), date)
    return banked


def test_grading_and_units(data, qset):
    q1, q2 = qset.questions[0], qset.questions[1]            # grammar(밑줄), grammar-abc(네모)
    wrong1 = (q1.answer + 1) % 5                               # 밑줄형: 일부러 틀림
    wrong2 = (q2.answer + 1) % 5
    banked = _setup(data, qset, f"{CIRCLED[wrong1]} {CIRCLED[wrong2]} {CIRCLED[qset.questions[2].answer]} 1/3")
    con = B.open_index(data)
    corr = [r[0] for r in con.execute("SELECT correct FROM responses ORDER BY no")]
    assert corr[:3] == [0.0, 0.0, 1.0] and corr[3] == pytest.approx(1 / 3)
    units = dict(((no, idx), out) for no, idx, out in con.execute("SELECT no, idx, outcome FROM units"))
    assert units[(1, q1.answer)] == "missed" and units[(1, wrong1)] == "misjudged"
    row = banked.questions[1].combos[wrong2]
    for i, p in enumerate(banked.questions[1].meta["points"]):
        assert units[(2, i)] == ("correct" if row[i] == p["right"] else "missed")


def test_index_rebuilds_when_records_change(data, qset):
    banked = _setup(data, qset, "1 1 1 0/3")
    assert B.open_index(data).execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 1
    B.record(data, "학생B", banked, [2, 2, 2, [3, 3]], "2026-10-02")
    con = B.open_index(data)
    assert con.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 2
    assert B.students(con) == ["학생A", "학생B"]


def test_records_are_plain_text_responses_only(data, qset):
    _setup(data, qset, "1 2 3 2/3")
    line = json.loads((data / "records" / "학생A.jsonl").read_text(encoding="utf-8").strip())
    assert line == {"date": "2026-10-01", "set": "2026-10-01_망각-세트_s5", "responses": [1, 2, 3, [2.0, 3.0]]}


def test_report_and_recommend(data, qset, examples):
    answers = [q.answer for q in qset.questions]
    wrong = " ".join(CIRCLED[(a + 1) % 5] if a is not None else "0/3" for a in answers)
    _setup(data, qset, wrong, "2026-10-01")
    _setup(data, qset, wrong, "2026-10-02")
    con = B.open_index(data)
    rep = R.build_report(con, "학생A")
    assert len(rep.sessions) == 2 and rep.answered == 8 and rep.rate == 0.0
    assert {r.label for r in rep.by_type} == {"어법 · 밑줄", "어법 · 네모", "글의 순서", "서술형 · 어법 고치기"}
    assert rep.by_tag and rep.misses
    assert "학생A" in R.format_text(rep)
    sug = R.recommend(con, "학생A", examples, n_passages=2)
    assert set(sug.types) <= {"grammar", "grammar-abc", "order", "grammar-fix"} and sug.weak_types
    assert len(sug.passages) == 2
    assert all(L.passage.ref != "자작 01 1번" for L, _ in sug.passages)    # 이미 푼 지문은 제외
    assert "--bank" in sug.command("학생A", "2026-10-03")


def test_report_since_filter(data, qset):
    _setup(data, qset, "1 1 1 0/3", "2026-09-01")
    _setup(data, qset, "1 1 1 3/3", "2026-10-01")
    con = B.open_index(data)
    assert len(R.build_report(con, "학생A", since="2026-09-15").sessions) == 1


def test_student_alias_is_sanitized():
    assert B.safe_student("학생 A/1") == "학생-A-1"
    with pytest.raises(B.BankError):
        B.safe_student("///")


def test_parse_mixed_compact_and_written(original):
    qs = build_set([original.passage], ["grammar", "order", "grammar-fix", "insert"], seed=1, name="x")
    assert B.parse_responses("③① 2/3 ④", qs) == [3, 1, [2.0, 3.0], 4]
    with pytest.raises(B.BankError) as e:
        B.parse_responses("③① 2/3 ④a", qs)
    assert "'④a'" in str(e.value)
