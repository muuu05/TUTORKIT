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


@pytest.mark.slow
def test_bank_record_report_flow(tmp_path):
    data = tmp_path / "data"
    r = runner.invoke(app, ["variant", str(ORIGINAL), "-o", str(tmp_path / "out"), "--name", "흐름",
                            "--types", "grammar,order", "--seed", "3", "--bank", "--data", str(data),
                            "--date", "2026-10-01"])
    assert r.exit_code == 0, r.output
    assert "문항 은행 저장: 2026-10-01_흐름_s3" in r.output
    r = runner.invoke(app, ["record", "학생A", "2026-10-01_흐름_s3", "①②", "--data", str(data), "--date", "2026-10-01"])
    assert r.exit_code == 0, r.output
    assert "학생A · 2026-10-01_흐름_s3:" in r.output
    r = runner.invoke(app, ["record", "학생A", "2026-10-01_흐름_s3", "①", "--data", str(data)])
    assert r.exit_code == 1 and "응답 1개" in r.output
    pdf = tmp_path / "out" / "리포트.pdf"
    r = runner.invoke(app, ["report", "학생A", "--data", str(data), "--pdf", str(pdf),
                            "--pool", str(EXAMPLES / "naesin")])
    assert r.exit_code == 0, r.output
    assert pdf.exists() and "응시 1회" in r.output
    r = runner.invoke(app, ["recommend", "학생A", "--pool", str(EXAMPLES / "naesin"), "--data", str(data)])
    assert r.exit_code == 0 and "tutorkit variant" in r.output
    r = runner.invoke(app, ["bank", "stats", "--data", str(data)])
    assert "세트 1 · 문항 2 · 학생 1 · 응시 1" in r.output


def test_doctor_fonts_without_fc_list(tmp_path, monkeypatch):
    """윈도우처럼 fc-list가 없으면 글꼴 폴더에서 찾는다 (내 계정에만 설치된 경우 따로 알림)."""
    import shutil

    from tutorkit import cli

    (tmp_path / "Fonts").mkdir()
    (tmp_path / "Fonts" / "NotoSansCJKkr-Regular.otf").write_bytes(b"")
    (tmp_path / "user").mkdir()
    (tmp_path / "user" / "DejaVuSerif.ttf").write_bytes(b"")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(cli, "_font_dirs", lambda: [("system", tmp_path / "Fonts"), ("user", tmp_path / "user")])
    assert cli._fonts() == {"Noto Sans CJK KR": "system", "DejaVu Serif": "user"}
    (tmp_path / "user" / "DejaVuSerif.ttf").unlink()
    assert cli._fonts()["DejaVu Serif"] == ""
