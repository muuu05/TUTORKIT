from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tutorkit.io import Loaded, load_passage, load_passages

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
ORIGINAL = EXAMPLES / "original" / "01_forgetting.json"


@pytest.fixture(scope="session")
def original() -> Loaded:
    """저작권 문제가 없는 자작 지문 (변형 데이터까지 모두 작성됨)."""
    return load_passage(ORIGINAL)


@pytest.fixture(scope="session")
def examples() -> list[Loaded]:
    """실제 수업에 쓴 내신 12지문 (2021~2022 고1 학평)."""
    return sorted(load_passages([str(EXAMPLES / "naesin")]), key=lambda L: L.path.name)   # 시험은 파일 이름 순서로


@pytest.fixture()
def raw_original() -> dict:
    return json.loads(ORIGINAL.read_text(encoding="utf-8"))


@pytest.fixture()
def make(tmp_path):
    """dict → 임시 파일 → Loaded (규칙 테스트용으로 데이터를 일부러 망가뜨릴 때)."""

    def _make(data: dict, name: str = "p.json") -> Loaded:
        path = tmp_path / name
        path.write_text(json.dumps(copy.deepcopy(data), ensure_ascii=False), encoding="utf-8")
        return load_passage(path)

    return _make


@pytest.fixture(autouse=True)
def _no_auto_voice(monkeypatch):
    """시험에서는 목소리를 자동으로 만들지 않는다 (Supertonic이 깔린 PC에서도 모델을 내려받지 않게)."""
    monkeypatch.setenv("TUTORKIT_VOICE", "silent")


@pytest.fixture()
def fake(monkeypatch):
    """가짜 ElevenLabs API 서버 (tests/fake_eleven.py) — ELEVENLABS_BASE_URL · 키를 그쪽으로."""
    pytest.importorskip("numpy")
    from .fake_eleven import KEY, FakeEleven

    f = FakeEleven().start()
    monkeypatch.setenv("ELEVENLABS_BASE_URL", f.base)
    monkeypatch.setenv("ELEVENLABS_API_KEY", KEY)
    yield f
    f.httpd.shutdown()
