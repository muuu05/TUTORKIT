"""서버 이미지(Dockerfile)에 설치한 부품만으로 서버 코드가 도는지 — PC에는 있고 서버에는 없는 패키지를 쓰면 실패.

2026-10-31: PDF 레이아웃 검사가 lxml을 쓰는데 Dockerfile에 없어서 서버의 PDF 만들기가 모두 실패했다
('ModuleNotFoundError: No module named lxml'). 그 뒤로 이 시험이 Dockerfile의 pip 줄을 읽어, 거기 없는 패키지
(그 패키지들이 끌고 오는 것은 허용)를 import하면 실패하게 막은 채로 서버 코드 · PDF 만들기를 돌린다.
"""

import importlib.metadata as md
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FORGET = ROOT / "examples" / "original" / "01_forgetting.json"


def server_packages() -> list[str]:
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8").replace("\\\n", " ")     # 줄 이음(\) 풀기
    pkgs = []
    for line in re.findall(r"pip install[^\n]*", text):
        pkgs += [re.split(r"[<>=!~\[ ]", q, maxsplit=1)[0] for q in re.findall(r'"([^"]+)"', line)]
    return pkgs


BLOCKER = '''
import importlib.metadata as md, re, sys
def norm(n): return re.sub(r"[-_.]+", "-", n).lower()
seen, todo = set(), [norm(x) for x in {pkgs!r}]
while todo:
    n = todo.pop()
    if n in seen:
        continue
    seen.add(n)
    try:
        for r in md.requires(n) or []:
            if "extra ==" not in r:
                todo.append(norm(re.split(r"[ ;<>=!~\\[(]", r, maxsplit=1)[0]))
    except md.PackageNotFoundError:
        pass
dist = md.packages_distributions()
blocked = {{m for m, ds in dist.items() if not any(norm(d) in seen for d in ds)}} - {{"tutorkit"}}
class B:
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] in blocked:
            raise ModuleNotFoundError("서버 이미지에 없음: " + name)
        return None
sys.meta_path.insert(0, B())
'''


def test_dockerfile_lists_packages():
    pkgs = server_packages()
    assert {"flask", "weasyprint", "lxml", "pdfplumber"} <= set(pkgs)


@pytest.fixture()
def blocked_env(tmp_path):
    pytest.importorskip("weasyprint")
    pytest.importorskip("flask")
    missing = [p for p in server_packages() if not _installed(p)]
    if missing:
        pytest.skip(f"이 PC에 없는 서버 부품: {missing}")
    (tmp_path / "sitecustomize.py").write_text(BLOCKER.format(pkgs=server_packages()), encoding="utf-8")
    return {"PYTHONPATH": f"{tmp_path}{':' if sys.platform != 'win32' else ';'}{ROOT / 'src'}",
            "PYTHONIOENCODING": "utf-8", "PATH": __import__("os").environ.get("PATH", "")}


def _installed(name: str) -> bool:
    try:
        md.distribution(name)
        return True
    except md.PackageNotFoundError:
        return False


def test_server_modules_import_with_server_packages(blocked_env):
    code = ("import tutorkit.web, tutorkit.web.studio, tutorkit.web.teacher, tutorkit.web.student, "
            "tutorkit.web.printjob, tutorkit.web.vocab, tutorkit.ai.craft, tutorkit.ai.textbook, tutorkit.ai.author; "
            "import lxml; print('ok')")
    r = subprocess.run([sys.executable, "-c", code], env=blocked_env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr[-1500:]


def test_print_job_runs_with_server_packages(blocked_env, tmp_path):
    """서버와 같은 부품만으로 내신 자료 PDF(학생용) 하나 — 레이아웃 검사까지."""
    job = {"kind": "naesin", "title": "서버 부품 시험", "editions": ["student"],
           "passages": [{"name": "forget", "body": FORGET.read_text(encoding="utf-8")}]}
    spec = tmp_path / "job.json"
    spec.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "tutorkit.web.printjob", str(spec), str(tmp_path / "out")],
                       env=blocked_env, capture_output=True, text=True, timeout=300)
    assert "서버 이미지에 없음" not in r.stdout + r.stderr, (r.stdout + r.stderr)[-1500:]
    res = json.loads(r.stdout.strip().splitlines()[-1])
    assert "files" in res and res["files"][0]["pages"] >= 1, res
