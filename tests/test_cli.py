import json

import pytest
from typer.testing import CliRunner

from tutorkit.cli import app

from .conftest import EXAMPLES, ORIGINAL

runner = CliRunner()


def test_check_ok():
    r = runner.invoke(app, ["check", str(EXAMPLES / "naesin"), str(ORIGINAL)])
    assert r.exit_code == 0, r.output
    assert "통과" in r.output


def test_check_reports_errors(tmp_path):
    bad = json.loads(ORIGINAL.read_text(encoding="utf-8"))
    bad["sents"][0][1] = ""
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    r = runner.invoke(app, ["check", str(p)])
    assert r.exit_code == 1 and "D105" in r.output


def test_load_error_exit_code(tmp_path):
    p = tmp_path / "broken.json"
    p.write_text("{not json", encoding="utf-8")
    r = runner.invoke(app, ["check", str(p)])
    assert r.exit_code == 2


def test_rules_and_types():
    r = runner.invoke(app, ["rules", "--md"])
    assert r.exit_code == 0 and "| D101 |" in r.output
    r = runner.invoke(app, ["types"])
    assert "grammar-abc" in r.output


@pytest.mark.slow
def test_variant_command_writes_outputs(tmp_path):
    r = runner.invoke(app, ["variant", str(ORIGINAL), "-o", str(tmp_path), "--name", "샘플",
                            "--types", "grammar,order,blank", "--seed", "2"])
    assert r.exit_code == 0, r.output
    for f in ("샘플_student.pdf", "샘플_teacher.pdf", "샘플_questions.json", "샘플_report.json"):
        assert (tmp_path / f).exists(), f
    data = json.loads((tmp_path / "샘플_questions.json").read_text(encoding="utf-8"))
    assert [q["vtype"] for q in data["questions"]] == ["grammar", "order", "blank"]
