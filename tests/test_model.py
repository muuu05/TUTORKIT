import json

import pytest

from tutorkit.io import DataError, dump_passage, load_passage
from tutorkit.model import Passage, parse_form, parse_forms


def test_parse_form_single():
    o = parse_form("Our language helps [ {to reveal} / revealing ] our deeper assumptions.")
    assert o.right == "to reveal" and o.wrongs == ("revealing",)
    assert o.before.endswith("helps ") and o.after.startswith(" our")


def test_parse_form_multi_group_uses_target():
    form = "from [ {unstable} / stable ] self-sufficiency to safer mutual [ {interdependence} / independence ]"
    assert len(parse_forms(form)) == 2
    assert parse_form(form) is None
    assert parse_form(form, target="mutual interdependence").right == "interdependence"


@pytest.mark.parametrize("bad", ["no group here", "[ a / b ] without answer", "[ {a} / {b} ] two answers"])
def test_parse_form_invalid(bad):
    assert parse_form(bad) is None


def test_v1_file_loads_and_upgrades(tmp_path, raw_original):
    raw = dict(raw_original)
    raw.pop("schema")
    raw["done"] = "빈칸 = <span class='en'>less a weakness than a filter</span>"
    p = tmp_path / "v1.json"
    p.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    L = load_passage(p)
    assert L.legacy_html == 1 and L.legacy_fields == ["done"]
    assert L.passage.done == "빈칸 = `less a weakness than a filter`"


def test_unknown_field_is_rejected(make, raw_original):
    raw_original["summry"] = {}
    with pytest.raises(DataError) as e:
        make(raw_original)
    assert "summry" in str(e.value)


def test_license_inference():
    base = dict(exam_short="x", no=1, type="t", title="t", sents=[("a", "b")])
    assert Passage(exam="2022년 11월 고1 전국연합학력평가", **base).effective_license == "restricted"
    assert Passage(exam="2학기 교과서 3과", **base).effective_license == "restricted"
    assert Passage(exam="자작 지문 — 망각", **base).effective_license == "original"
    assert Passage(exam="학원 프린트", **base).effective_license is None
    assert Passage(exam="학원 프린트", license="licensed", **base).effective_license == "licensed"


def test_dump_roundtrip(original, tmp_path):
    text = dump_passage(original.passage)
    p = tmp_path / "r.json"
    p.write_text(text, encoding="utf-8")
    assert load_passage(p).passage == original.passage
    # 문장 쌍은 한 줄에 (git diff가 읽기 좋게)
    assert '  ["Most of us assume that forgetting is simply a failure of memory.", ' in text


def test_examples_are_v2_files(examples):
    for L in examples:
        assert L.legacy_html == 0, L.path.name
        assert L.path.read_text(encoding="utf-8").startswith('{\n "schema": "tutorkit.passage/2"')
