"""폰에서 만들기 — 지문 올리기 · 검사 · 수업 페이지(목소리) · 변형 숙제 · 미리보기 · 배정 · 목소리 ·
리포트 · PC 명령."""

from __future__ import annotations

import json
import re
import threading
from io import BytesIO

import pytest
from typer.testing import CliRunner

from .conftest import EXAMPLES

pytest.importorskip("flask")
np = pytest.importorskip("numpy")

from tutorkit.web import create_app, init_data, prepare  # noqa: E402
from tutorkit.web import db as wdb  # noqa: E402

STORY = EXAMPLES / "original" / "02_first_speech.json"
FORGET = EXAMPLES / "original" / "01_forgetting.json"
XH = {"X-Requested-With": "tutorkit"}


@pytest.fixture()
def srv(tmp_path):
    data = tmp_path / "webdata"
    key = init_data(data)
    app = create_app(data, dev=True, testing=True)
    api = app.test_client()
    H = {"Authorization": f"Bearer {key}"}
    codes = {a: api.post("/api/t/students", json={"alias": a}, headers=H).json["code"] for a in ("민지", "현우")}
    t = app.test_client()
    assert t.post("/t/login", data={"key": key}).status_code == 302
    t.get("/t/")
    with t.session_transaction() as sess:
        token = sess["csrf"]
    sids = {s["alias"]: s["id"] for s in api.get("/api/t/students", headers=H).json["students"]}
    return {"app": app, "key": key, "H": H, "codes": codes, "data": data, "api": api, "t": t, "csrf": token,
            "sids": sids}


def upload(srv, *paths, text: str = "", name: str = ""):
    data = {"csrf": srv["csrf"], "files": [(BytesIO(p.read_bytes()), p.name) for p in paths]}
    if text:
        data.update(text=text, name=name)
    return srv["t"].post("/t/passages", data=data, content_type="multipart/form-data")


def pid_of(resp) -> str:
    return re.search(r"/t/p/(p_[a-z0-9]+)", resp.headers["Location"]).group(1)


def student(srv, alias):
    c = srv["app"].test_client()
    assert c.post("/login", data={"code": srv["codes"][alias]}).status_code == 302
    return c


def test_upload_check_list_and_errors(srv):
    t = srv["t"]
    assert srv["app"].test_client().get("/t/passages").status_code == 302           # 선생님만
    r = upload(srv, STORY)
    assert r.status_code == 302 and "saved=1" in r.headers["Location"]
    pid = pid_of(r)
    page = t.get(r.headers["Location"]).get_data(as_text=True)
    assert "스토리보드" in page and "수업 페이지 만들기" in page and "변형 숙제 만들기" in page and "저장했어요" in page
    assert "자막 + 효과음" in page                                              # 서버에 키 · ElevenLabs 설정이 없음
    lst = t.get("/t/passages").get_data(as_text=True)
    assert "떨리는 첫 발표" in lst                                  # 목록은 시험별 · 번호 · 제목 (2.0.0.dev31)
    # 같은 이름은 바꿔 저장, 여러 개 · 틀린 JSON은 결과 목록으로
    r = upload(srv, STORY, FORGET, text="{not json", name="망가진")
    body = r.get_data(as_text=True)
    assert r.status_code == 400 and "바꿔 저장" in body and "새로 저장" in body and "JSON을 읽지 못함" in body
    assert t.post("/t/passages", data={"text": "{}"}).status_code == 400              # CSRF 없음
    rows = srv["api"].post("/api/t/passages", headers=srv["H"], json={"items": [
        {"name": "story-copy", "text": STORY.read_text(encoding="utf-8")}]}).json["results"]
    assert rows[0]["ok"] and rows[0]["created"]
    assert t.get(f"/t/p/{pid}.json").get_json()["sents"]
    assert t.post(f"/t/p/{pid}/delete", data={"csrf": srv["csrf"]}).status_code == 302
    assert t.get(f"/t/p/{pid}").status_code == 404


def test_lesson_build_preview_assign(srv):
    t = srv["t"]
    pid = pid_of(upload(srv, STORY))
    r = t.post(f"/t/p/{pid}/lesson", data={"csrf": srv["csrf"]})
    assert r.status_code == 302 and "/t/jobs/" in r.headers["Location"]
    r = t.get(r.headers["Location"])                                       # 시험에서는 바로 끝남 → 초안으로
    assert r.status_code == 302 and "/t/d/" in r.headers["Location"], r.get_data(as_text=True)
    did = r.headers["Location"].rsplit("/", 1)[-1]
    draft = t.get(f"/t/d/{did}").get_data(as_text=True)
    assert "자막 + 효과음" in draft and "미리보기" in draft and "민지" in draft
    prev = t.get(f"/t/d/{did}/preview").get_data(as_text=True)
    assert "What if I forget everything?" in prev and "window.TK_REPORT = " not in prev
    assert "배정 전 초안" in t.get("/t/passages").get_data(as_text=True)
    r = t.post(f"/t/d/{did}/assign", data={"csrf": srv["csrf"], "title": "첫 발표 (폰)", "sids": [srv["sids"]["민지"]],
                                           "due": "2026-12-01", "notify": "1"})
    assert r.status_code == 302 and "/t/a/" in r.headers["Location"]
    aid = r.headers["Location"].rsplit("/", 1)[-1]
    a = [x for x in srv["api"].get("/api/t/assignments", headers=srv["H"]).json["assignments"] if x["id"] == aid][0]
    assert a["kind"] == "lesson" and a["title"] == "첫 발표 (폰)" and a["set_id"] and a["due"] == "2026-12-01"
    assert [s["alias"] for s in a["students"] if s["assigned"]] == ["민지"]
    assert (srv["data"] / "bank" / "sets" / f"{a['set_id']}.json").exists()          # 서버 문항 은행
    assert "What if I forget everything?" in student(srv, "민지").get(f"/a/{aid}").get_data(as_text=True)
    assert 'id="drafts"' not in t.get("/t/passages").get_data(as_text=True)
    assert t.post(f"/t/d/{did}/assign", data={"csrf": srv["csrf"]}).headers["Location"].endswith(aid)   # 두 번 X


def test_lesson_with_elevenlabs_on_server(srv, fake, monkeypatch):
    """서버 비밀값의 키 + 서버 목소리 설정으로 목소리를 넣고, 무료 요금제 소리는 배정을 막는다."""
    from tutorkit.web import voicectl

    from .fake_eleven import settings

    monkeypatch.delenv("TUTORKIT_VOICE")
    voicectl.save(srv["data"], settings())
    t = srv["t"]
    pid = pid_of(upload(srv, STORY))
    page = t.get(f"/t/p/{pid}").get_data(as_text=True)
    assert "ElevenLabs eleven_v4 — 약" in page and "정가 약 $" in page
    r = t.get(t.post(f"/t/p/{pid}/lesson", data={"csrf": srv["csrf"]}).headers["Location"])
    did = r.headers["Location"].rsplit("/", 1)[-1]
    draft = t.get(f"/t/d/{did}").get_data(as_text=True)
    assert "ElevenLabs — 해설 Jiyoung" in draft and "새로 보낸 글" in draft and fake.got
    assert "data:audio" in t.get(f"/t/d/{did}/preview").get_data(as_text=True)
    jobrow = wdb.connect(srv["data"] / wdb.DB_NAME).execute("SELECT * FROM jobs").fetchone()
    assert jobrow["status"] == "done" and jobrow["progress"] == "끝"
    # 무료 요금제: 소리에 표시 → 배정은 '시험용' 체크가 있어야
    fake.tier = "free"
    (srv["data"] / "voice_cache").rename(srv["data"] / "old_cache")             # 새로 받게
    r = t.get(t.post(f"/t/p/{pid}/lesson", data={"csrf": srv["csrf"]}).headers["Location"])
    did2 = r.headers["Location"].rsplit("/", 1)[-1]
    assert "무료 요금제" in t.get(f"/t/d/{did2}").get_data(as_text=True)
    r = t.post(f"/t/d/{did2}/assign", data={"csrf": srv["csrf"], "sids": [srv["sids"]["민지"]]})
    assert r.status_code == 400 and "시험으로만" in r.get_data(as_text=True)
    r = t.post(f"/t/d/{did2}/assign", data={"csrf": srv["csrf"], "sids": [srv["sids"]["민지"]], "free_ok": "1"})
    assert r.status_code == 302


def test_lesson_pause_setting_reaches_server_build(srv, fake, monkeypatch):
    """폰에서 정한 쉬는 시간이 서버의 수업 페이지 만들기에 쓰이고, 이미 받은 목소리는 다시 사지 않는다."""
    from tutorkit.io import load_passage
    from tutorkit.web import builder, voicectl

    from .fake_eleven import settings

    monkeypatch.delenv("TUTORKIT_VOICE")
    L = load_passage(STORY)

    def build(pause):
        voicectl.save(srv["data"], settings(pause=pause))
        return builder.build_lesson(L, srv["data"], "story")

    long = build(0.55)
    bought = len(fake.got)
    assert bought > 0 and long["info"]["voice"] == "elevenlabs"
    short = build(0.10)
    assert len(fake.got) == bought                                  # 받아 둔 소리 그대로 — 새로 사지 않음
    n = short["info"]["voiced"]
    assert n == long["info"]["voiced"] > 5
    saved = long["info"]["seconds"] - short["info"]["seconds"]
    assert 0 < saved <= 0.45 * n + 0.1                              # 목소리 있는 비트마다 최대 0.45초씩 짧아진다
    assert "data:audio" in short["page"]


def test_server_lesson_records_settings_and_buys_only_spoken_lines(srv, fake, monkeypatch):
    """서버가 만든 수업 페이지에 만든 설정이 들어 있고, 소리 없는 줄(이미 읽은 설명 · 정리 줄)은 사지 않는다."""
    from tutorkit.io import load_passage
    from tutorkit.video.buildinfo import from_page
    from tutorkit.web import builder, voicectl

    from .fake_eleven import settings

    monkeypatch.delenv("TUTORKIT_VOICE")
    L = load_passage(EXAMPLES / "naesin" / "04_2209_23.json")         # 스토리보드가 없어 지문 해설 (퀴즈 · 정리가 있다)
    voicectl.save(srv["data"], settings(pause=0.25))
    script = builder.script_of(L)
    spoken = [b for sc in script.scenes for b in sc.beats if b.say and not b.mute]
    muted = [b for sc in script.scenes for b in sc.beats if b.say and b.mute]
    assert muted and builder.estimate_chars(script, voicectl.settings(srv["data"])) > 0
    made = builder.build_lesson(L, srv["data"], "forget")
    assert made["info"]["voiced"] == len(spoken) and len(fake.got) <= len(spoken)     # 같은 글은 한 번만 사기도 한다
    got = from_page(made["page"])
    assert got["script"] == "passage" and got["engine"] == "elevenlabs" and got["pause"] == 0.25
    assert got["muted"] == len(muted) and got["voiced"] == len(spoken) and got["model"]
    assert not re.search(r"[가-힣]", json.dumps(got, ensure_ascii=False))     # 글이 없다


def test_lesson_job_error_is_shown(srv, monkeypatch):
    t = srv["t"]
    pid = pid_of(upload(srv, STORY))

    def boom(*a, **kw):
        raise RuntimeError("시험용 실패")

    monkeypatch.setattr("tutorkit.web.builder.build_lesson", boom)
    r = t.get(t.post(f"/t/p/{pid}/lesson", data={"csrf": srv["csrf"]}).headers["Location"])
    body = r.get_data(as_text=True)
    assert r.status_code == 200 and "시험용 실패" in body and "지문으로 돌아가기" in body
    jid = re.search(r"/t/jobs/(j_[a-z0-9]+)", t.post(f"/t/p/{pid}/lesson", data={"csrf": srv["csrf"]})
                    .headers["Location"]).group(1)
    assert t.get(f"/t/jobs/{jid}.json").get_json()["status"] == "error"


def test_homework_build_and_assign(srv):
    t = srv["t"]
    pid = pid_of(upload(srv, FORGET))
    page = t.get(f"/t/p/{pid}").get_data(as_text=True)
    assert 'name="types" value="grammar"' in page and "못 만드는 유형" in page or 'value="arrange"' in page
    r = t.post(f"/t/p/{pid}/homework", data={"csrf": srv["csrf"], "types": ["grammar", "vocab", "insert", "blank",
                                                                             "arrange"], "name": "망각 숙제"})
    assert r.status_code == 302, r.get_data(as_text=True)
    did = r.headers["Location"].rsplit("/", 1)[-1]
    draft = t.get(f"/t/d/{did}").get_data(as_text=True)
    assert "망각 숙제" in draft and "서술형 1개" in draft
    assert "망각 숙제" in t.get(f"/t/d/{did}/preview").get_data(as_text=True)
    r = t.post(f"/t/d/{did}/assign", data={"csrf": srv["csrf"], "sids": [srv["sids"]["현우"]], "show_answers": "1"})
    aid = r.headers["Location"].rsplit("/", 1)[-1]
    a = [x for x in srv["api"].get("/api/t/assignments", headers=srv["H"]).json["assignments"] if x["id"] == aid][0]
    assert a["kind"] == "homework" and a["set_id"].endswith("_s1")
    r = t.post(f"/t/p/{pid}/homework", data={"csrf": srv["csrf"]})
    assert r.status_code == 400 and "유형을 하나 이상" in r.get_data(as_text=True)


def test_voices_page_popular_pick_sample(srv, fake):
    from tutorkit.web import voicectl

    t = srv["t"]
    page = t.get("/t/voices").get_data(as_text=True)
    assert "서버 비밀값에 있음" in page and "starter" in page and "가장 많이 고른 목소리로 정하기" in page
    from .fake_eleven import KEY

    assert KEY not in page
    pop = t.get("/t/voices/popular")
    body = pop.get_data(as_text=True)
    assert "Hana" in body and "Liam" in body and "Olivia" not in body and "media-src 'self' data: blob: https:" in \
        pop.headers["Content-Security-Policy"]
    form = {"csrf": srv["csrf"]}
    for role, vid in re.findall(r'name="([a-z]+)_id" value="([^"]+)"', body):
        form[f"{role}_id"] = vid
        form[f"{role}_name"] = re.search(rf'name="{role}_name" value="([^"]+)"', body).group(1)
    assert t.post("/t/voices/popular", data=form).status_code == 302
    vs = voicectl.settings(srv["data"])
    assert vs.engine == "elevenlabs" and vs.elevenlabs.narrator.voice == "kor00000000000000001"
    assert not fake.added                                                     # 내 목소리에 추가하지 않고 ID로
    pick = t.get("/t/voices/pick?role=girl").get_data(as_text=True).split("여학생 목소리 고르기", 1)[1]
    assert "Emma" in pick and "Liam" not in pick and "여성 · 젊음" in pick          # 여학생 = female · young
    assert t.post("/t/voices/set", data={"csrf": srv["csrf"], "role": "girl", "voice": "eng00000000000000003",
                                         "name": "Emma"}).status_code == 302
    assert voicectl.settings(srv["data"]).look("girl", "elevenlabs").voices == ["eng00000000000000003"]
    smp = t.post("/t/voices/sample", data={"csrf": srv["csrf"], "role": "narrator"}).get_data(as_text=True)
    assert "data:audio" in smp and "새로 보낸 글" in smp and fake.got[-1]["voice"] == "kor00000000000000001"
    assert t.post("/t/voices/engine", data={"csrf": srv["csrf"], "engine": "supertonic"}).status_code == 302
    assert voicectl.settings(srv["data"]).engine == "supertonic"


def test_voices_page_pause(srv):
    """문장 사이 쉬는 시간 — 폰에서 짧게 · 보통 · 길게 고른다 (바꾸면 서버 설정에 저장)."""
    from tutorkit.web import voicectl

    t = srv["t"]
    page = t.get("/t/voices").get_data(as_text=True)
    assert "문장 사이 쉬는 시간" in page and "다시 만들어야" in page
    assert re.search(r'<option value="0\.25" selected>보통 \(0\.25초\) — 기본</option>', page)
    assert "짧게 (0.1초)" in page and "길게 (0.55초)" in page
    r = t.post("/t/voices/pause", data={"csrf": srv["csrf"], "pause": "0.1"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/t/voices#pause")
    assert voicectl.settings(srv["data"]).pause == 0.1
    assert re.search(r'<option value="0\.1" selected>짧게', t.get("/t/voices").get_data(as_text=True))
    assert t.post("/t/voices/pause", data={"csrf": srv["csrf"], "pause": "길게"}).status_code == 302
    assert voicectl.settings(srv["data"]).pause == 0.55
    bad = t.post("/t/voices/pause", data={"csrf": srv["csrf"], "pause": "9"})
    assert bad.status_code == 400 and "0~1.5초 사이" in bad.get_data(as_text=True)
    assert voicectl.settings(srv["data"]).pause == 0.55                         # 틀린 값은 저장하지 않는다
    assert t.post("/t/voices/pause", data={"pause": "0.1"}).status_code in (400, 403)      # CSRF 없이는 안 됨
    voicectl.save(srv["data"], voicectl.settings(srv["data"]).model_copy(update={"pause": 0.3}))
    assert "직접 정한 값 (0.3초)" in t.get("/t/voices").get_data(as_text=True)     # 손으로 적은 값도 보인다


def test_report_and_boost(srv, examples):
    t = srv["t"]
    pid = pid_of(upload(srv, FORGET))
    upload(srv, *[L.path for L in examples[:3]])                               # 아직 안 푼 지문 후보
    r = t.post(f"/t/p/{pid}/homework", data={"csrf": srv["csrf"], "types": ["grammar", "vocab", "insert", "blank"],
                                             "name": "망각 숙제"})
    did = r.headers["Location"].rsplit("/", 1)[-1]
    aid = t.post(f"/t/d/{did}/assign", data={"csrf": srv["csrf"], "sids": [srv["sids"]["민지"]]}).headers[
        "Location"].rsplit("/", 1)[-1]
    sid = srv["sids"]["민지"]
    assert "아직 끝낸 과제가 없어요" in t.get(f"/t/s/{sid}/report").get_data(as_text=True)
    c = student(srv, "민지")
    c.get(f"/a/{aid}")
    sets = list((srv["data"] / "bank" / "sets").glob("*.json"))
    qs = json.loads(sets[0].read_text(encoding="utf-8"))["questions"]
    for i, q in enumerate(qs):
        c.post(f"/api/a/{aid}/answer", json={"q": i, "choice": (q["answer"] + 1) % 5 if i % 2 else q["answer"]},
               headers=XH)
    c.post(f"/api/a/{aid}/submit", headers=XH)
    rep = t.get(f"/t/s/{sid}/report").get_data(as_text=True)
    assert "전체 정답률" in rep and "유형별" in rep and "망각 숙제" in rep and "다음 수업 제안" in rep
    assert "리포트 · 다음 수업 제안" in t.get(f"/t/s/{sid}").get_data(as_text=True)
    pids = re.findall(r'name="pids" value="(p_[a-z0-9]+)"', rep)
    types = re.findall(r'name="types" value="([a-z\-]+)"', rep)
    assert pids and types and not {"grammar-fix", "arrange"} & set(types)       # 온라인 숙제는 선택형만
    assert "놓침" in rep or "헷갈림" in rep
    r = t.post(f"/t/s/{sid}/boost", data={"csrf": srv["csrf"], "pids": pids[:1], "types": types})
    assert r.status_code == 302 and f"for={sid}" in r.headers["Location"], r.get_data(as_text=True)
    draft = t.get(r.headers["Location"]).get_data(as_text=True)
    assert "민지 보강" in draft and re.search(rf'value="{sid}" checked', draft)
    sync = srv["api"].get("/api/t/sync", headers=srv["H"]).get_json()
    assert sync["sets"] and all(k == v["set_id"] for k, v in sync["sets"].items())


def test_write_types_match_generators(original):
    """폰 리포트 제안에서 빼는 서술형 유형 = 생성기가 쓰는 답(choice_style write)만 만드는 유형."""
    import random

    from tutorkit.variants import GENERATORS, NotApplicable
    from tutorkit.web.builder import WRITE_TYPES

    write = set()
    for gid, g in GENERATORS.items():
        try:
            made = g.fn(original.passage, random.Random(0), lambda: 0)
        except NotApplicable:
            continue
        if made and all(q.choice_style == "write" for q in made):
            write.add(gid)
    assert write == set(WRITE_TYPES)


def test_stale_jobs_marked_on_prepare(srv):
    con = wdb.connect(srv["data"] / wdb.DB_NAME)
    con.execute("INSERT INTO jobs (id, kind, status, created_at) VALUES ('j_x', 'lesson', 'running', ?)", (wdb.now(),))
    prepare(srv["data"])
    row = con.execute("SELECT status, error FROM jobs WHERE id = 'j_x'").fetchone()
    assert row["status"] == "error" and "다시 켜져서" in row["error"]


def test_cli_push_secret_and_sync_sets(srv, tmp_path, monkeypatch):
    """PC에서: 지문 · 목소리 설정 올리기, 키를 서버 비밀값으로(화면에 안 보이게), sync가 서버 세트를 은행에."""
    from werkzeug.serving import make_server

    from tutorkit.cli import app as cli
    from tutorkit.video.voices import save_settings

    from .fake_eleven import settings

    httpd = make_server("127.0.0.1", 0, srv["app"])
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv("TUTORKIT_SERVER", f"http://127.0.0.1:{httpd.server_port}")
    monkeypatch.setenv("TUTORKIT_TEACHER_KEY", srv["key"])
    run = CliRunner().invoke
    data = tmp_path / "data"
    save_settings(data, settings())
    try:
        bad = tmp_path / "bad.json"
        bad.write_text("{oops", encoding="utf-8")
        r = run(cli, ["web", "push", str(STORY), str(FORGET), str(bad), "--voices", "--data", str(data)])
        assert r.exit_code == 1 and "지문 2개 올림 · 실패 1개" in r.output and "bad" in r.output, r.output
        assert "목소리 설정 올림 — 엔진 elevenlabs" in r.output
        t = srv["t"]
        listing = t.get("/t/passages").get_data(as_text=True)
        assert "떨리는 첫 발표" in listing and "망각은" in listing
        pid = re.search(r'href="/t/p/(p_[a-z0-9]+)"[^>]*>(?:(?!</a>).)*망각은', listing, re.S).group(1)
        r = t.post(f"/t/p/{pid}/homework", data={"csrf": srv["csrf"], "types": ["grammar", "vocab"]})
        hw = r.headers["Location"].rsplit("/", 1)[-1]
        aid = t.post(f"/t/d/{hw}/assign", data={"csrf": srv["csrf"], "sids": [srv["sids"]["민지"]]}).headers[
            "Location"].rsplit("/", 1)[-1]
        c = student(srv, "민지")
        c.get(f"/a/{aid}")
        c.post(f"/api/a/{aid}/submit", headers=XH)
        r = run(cli, ["web", "sync", "--data", str(data)])
        assert r.exit_code == 0 and "기록 1줄" in r.output, r.output                # 서버에서 만든 세트도 은행에
        assert list((data / "sets").glob("*.json"))
    finally:
        httpd.shutdown()
    # 키를 서버 비밀값으로 — fly secrets import에 표준 입력으로만, 화면에는 안 보이게
    calls = []

    class Done:
        returncode, stdout, stderr = 0, "Secrets are staged for the first deployment", ""

    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/fly" if name == "fly" else None)
    monkeypatch.setattr("subprocess.run", lambda cmd, **kw: calls.append((cmd, kw)) or Done())
    monkeypatch.setenv("ELEVENLABS_API_KEY", "sk_secret_value_for_test")
    (tmp_path / "fly.toml").write_text('app = "tutorkit-bm"\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    r = run(cli, ["web", "secret"])
    assert r.exit_code == 0, r.output
    cmd, kw = calls[0]
    assert cmd == ["/usr/bin/fly", "secrets", "import", "-a", "tutorkit-bm", "--stage"]
    assert kw["input"] == "ELEVENLABS_API_KEY=sk_secret_value_for_test\n" and "sk_secret" not in r.output
    assert kw["encoding"] == "utf-8" and kw["errors"] == "replace"                # 한국어 Windows(cp949)에서도
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    assert run(cli, ["web", "secret"]).exit_code == 2


def test_new_teacher_key_logs_out_other_devices(srv):
    """선생님 키를 새로 만들면(잊었거나 새어 나갔을 때) 예전 키로 들어온 기기 · PC 명령 모두 막힌다."""
    from tutorkit.web import set_teacher_key

    t = srv["t"]
    assert t.get("/t/").status_code == 200
    new = set_teacher_key(srv["data"])
    r = t.get("/t/")
    assert r.status_code == 302 and "/t/login" in r.headers["Location"]
    assert srv["api"].get("/api/t/students", headers=srv["H"]).status_code == 401
    t2 = srv["app"].test_client()
    assert t2.post("/t/login", data={"key": new}).status_code == 302
    assert t2.get("/t/").status_code == 200
    with t2.session_transaction() as sess:
        assert sess["kmark"] and new not in json.dumps(dict(sess))              # 키 자체는 세션에 없음
    t2.get("/t/")
    with t2.session_transaction() as sess:
        token = sess["csrf"]
    assert t2.post("/t/logout", data={"csrf": token}).status_code == 302
    with t2.session_transaction() as sess:
        assert "kmark" not in sess and "teacher" not in sess


def test_cli_web_connect(srv, tmp_path, monkeypatch):
    """선생님 키 넣기 — 입력 칸(화면엔 *) → 서버에 확인 → 사용자 환경 변수. 틀리면 저장하지 않는다."""
    from werkzeug.serving import make_server

    from tutorkit.cli import _web_target
    from tutorkit.cli import app as cli

    httpd = make_server("127.0.0.1", 0, srv["app"])
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    saved = {}
    monkeypatch.setattr("tutorkit.userenv.save", lambda name, value: saved.__setitem__(name, value))
    monkeypatch.delenv("TUTORKIT_SERVER", raising=False)
    monkeypatch.delenv("TUTORKIT_TEACHER_KEY", raising=False)
    monkeypatch.chdir(tmp_path)                                                # fly.toml 없는 폴더
    run = CliRunner().invoke
    try:
        monkeypatch.setattr("tutorkit.userenv.read_secret", lambda prompt: srv["key"])
        r = run(cli, ["web", "connect"])
        assert r.exit_code == 2 and "서버 주소를 모르겠어요" in r.output and not saved
        r = run(cli, ["web", "connect", "--server", base])
        assert r.exit_code == 0 and "학생 2명" in r.output and srv["key"] not in r.output, r.output
        assert saved == {"TUTORKIT_SERVER": base, "TUTORKIT_TEACHER_KEY": srv["key"]}
        saved.clear()
        monkeypatch.setattr("tutorkit.userenv.read_secret", lambda prompt: "wrong-key-long-enough-000")
        r = run(cli, ["web", "connect", "--server", base])
        assert r.exit_code == 2 and "받지 않아요" in r.output and not saved
        monkeypatch.setattr("tutorkit.userenv.read_secret", lambda prompt: "")
        assert run(cli, ["web", "connect", "--server", base]).exit_code == 2 and not saved
        monkeypatch.setattr("tutorkit.userenv.read_secret", lambda prompt: "short key")
        assert run(cli, ["web", "connect", "--server", base]).exit_code == 2 and not saved
        (tmp_path / "fly.toml").write_text('app = "tutorkit-bm"\n', encoding="utf-8")
        monkeypatch.setattr("tutorkit.userenv.read_secret", lambda prompt: srv["key"])
        r = run(cli, ["web", "connect", "--no-check"])                        # 주소는 fly.toml의 앱에서
        assert r.exit_code == 0 and saved["TUTORKIT_SERVER"] == "https://tutorkit-bm.fly.dev", r.output
        assert run(cli, ["web", "connect", "--remove"]).exit_code == 0 and saved["TUTORKIT_TEACHER_KEY"] is None
        assert run(cli, ["web", "connect", "--server", "http://example.com"]).exit_code == 2   # https만
        monkeypatch.setenv("TUTORKIT_SERVER", "http://127.0.0.1:9")            # 옛 주소가 남아 있으면 안내
        r = run(cli, ["web", "connect"])
        assert r.exit_code == 2 and "--server https://tutorkit-bm.fly.dev" in r.output, r.output
    finally:
        httpd.shutdown()
    # PC 명령은 저장한 값(Windows 사용자 환경 변수)을 이 창에 남은 옛 값보다 먼저 쓴다
    monkeypatch.setenv("TUTORKIT_TEACHER_KEY", "old-window-value")
    monkeypatch.setattr("tutorkit.userenv._saved", lambda name: {"TUTORKIT_TEACHER_KEY": "saved-new"}.get(name, ""))
    assert _web_target("https://x.fly.dev/") == ("https://x.fly.dev", "saved-new")


LANDSCAPE_PROBE = """(inset) => {
  const W = innerWidth, out = [];
  for (const el of document.querySelectorAll('body *')) {
    const leaf = !el.childElementCount && (el.textContent || '').trim();
    if (!leaf && !['BUTTON', 'INPUT', 'SELECT', 'A'].includes(el.tagName)) continue;
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (r.width < 2 || r.height < 2 || cs.visibility === 'hidden' || cs.display === 'none') continue;
    if (r.left < inset - 0.5 || r.right > W - inset + 0.5)
      out.push((el.tagName + ' ' + (el.textContent || '')).trim().slice(0, 30));
  }
  return {n: out.length, hit: out.slice(0, 4), zoom: getComputedStyle(document.body).zoom,
          sw: document.documentElement.scrollWidth};
}"""


@pytest.mark.slow
def test_phone_landscape_keeps_clear_of_notch(srv):
    """아이폰을 가로로 돌렸을 때(노치 · 둥근 모서리 쪽 안전 영역 47px): 선생님 · 학생 화면의 글과 버튼이
    안전 영역 안쪽에 있고, 아이패드용 1.2배 확대가 걸리지 않는다 (선생님이 폰 가로 화면에서 '좀 가려짐'을 찾음)."""
    from werkzeug.serving import make_server

    from .test_video import _chromium_ok

    if not _chromium_ok():
        pytest.skip("Chromium 없음")
    from playwright.sync_api import sync_playwright

    pid = pid_of(upload(srv, STORY))
    httpd = make_server("127.0.0.1", 0, srv["app"])
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            ctx = b.new_context(viewport={"width": 844, "height": 390}, is_mobile=True, has_touch=True)
            p = ctx.new_page()
            try:
                ctx.new_cdp_session(p).send("Emulation.setSafeAreaInsetsOverride",
                                            {"insets": {"top": 0, "left": 47, "right": 47, "bottom": 21}})
            except Exception:  # noqa: BLE001
                b.close()
                pytest.skip("이 Chromium은 안전 영역을 흉내 내지 못함")
            p.goto(base + "/t/login")
            p.fill("#key", srv["key"])
            with p.expect_navigation():
                p.tap("button[type=submit]")
            for path in ("/t/", "/t/passages", f"/t/p/{pid}", "/t/voices"):
                p.goto(base + path)
                r = p.evaluate(LANDSCAPE_PROBE, 47)
                assert r["n"] == 0 and r["zoom"] == "1" and r["sw"] == 844, (path, r)
            p.goto(base + "/")
            p.fill("#code", srv["codes"]["민지"])
            with p.expect_navigation():
                p.tap("button[type=submit]")
            r = p.evaluate(LANDSCAPE_PROBE, 47)
            assert r["n"] == 0 and r["zoom"] == "1", r
            b.close()
    finally:
        httpd.shutdown()


def test_jobs_cancel_hide_and_names(srv):
    """작업 목록 (2.0.0.dev52, 선생님 2026-12-04): 무엇을 만드는지 보이고 · 취소 · 목록에서 지우기."""
    from tutorkit.web import jobs

    t, paths = srv["t"], {"db": srv["data"] / wdb.DB_NAME}
    con = wdb.connect(paths["db"])
    pid = pid_of(upload(srv, STORY))
    name = con.execute("SELECT name, title FROM passages WHERE id = ?", (pid,)).fetchone()

    # 1) 기다리는 작업 취소 → 시작하지 않는다
    q = jobs.create(con, "craft", title="승우 변형 ① — 지문 5개 · 80문항")
    ran = []
    r = t.post(f"/t/jobs/{q}/cancel", data={"csrf": srv["csrf"]})
    assert r.status_code == 302 and "msg=" in r.headers["Location"]
    jobs.start(paths, q, lambda c, p: ran.append(1), inline=True)
    row = jobs.get(con, q)
    assert not ran and row["status"] == "error" and row["cancel"] == 1 and "취소" in row["error"]

    # 2) 만드는 중 취소 → 다음 진행 소식에서 멈춤 (안쪽의 except Exception에 잡히지 않음)
    m = jobs.create(con, "print", title="워크북 · 승우 워크북 (교사용)")
    steps = []

    def work(c, progress):
        progress("1/3")
        steps.append(1)
        jobs.cancel(c, m)
        try:
            progress("2/3")
        except Exception:  # noqa: BLE001 — 작업 코드가 넓게 잡아도 취소는 지나간다
            steps.append("swallowed")
        steps.append("after")
        return None

    jobs.start(paths, m, work, inline=True)
    row = jobs.get(con, m)
    assert steps == [1] and row["status"] == "error" and row["cancel"] == 1 and "만드는 중에 멈춤" in row["error"]

    # 3) 목록: 이름이 보이고, 취소한 것은 '취소함', 지우면 사라진다 (기록은 남음)
    page = t.get("/t/jobs").get_data(as_text=True)
    assert "승우 변형 ① — 지문 5개 · 80문항" in page and "워크북 · 승우 워크북 (교사용)" in page
    assert "취소함" in page and "목록에서 지우기" in page
    assert t.post(f"/t/jobs/{q}/hide", data={"csrf": srv["csrf"]}).status_code == 302
    page = t.get("/t/jobs").get_data(as_text=True)
    assert "승우 변형 ①" not in page and jobs.get(con, q) is not None

    # 4) 만드는 중인 작업은 지울 수 없고, 예전 작업(이름 없음)은 지문 이름으로
    old = jobs.create(con, "lesson", pid)
    assert not jobs.hide(con, old)
    assert name["name"] in jobs.describe(con, jobs.get(con, old))
    con.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (old,))
    r = t.post("/t/jobs/clear", data={"csrf": srv["csrf"]})
    assert r.status_code == 302 and "msg=" in r.headers["Location"]
    assert con.execute("SELECT COUNT(*) FROM jobs WHERE hidden = 0 AND status IN ('done', 'error')").fetchone()[0] == 0

    # 5) 다른 사이트로 돌려보내지 않는다 · 없는 작업은 404
    r = t.post(f"/t/jobs/{old}/cancel", data={"csrf": srv["csrf"], "back": "https://evil.example/"})
    assert r.headers["Location"].startswith("/t/jobs")
    assert t.post("/t/jobs/j_nope/cancel", data={"csrf": srv["csrf"]}).status_code == 404


def test_new_jobs_get_titles(srv):
    t = srv["t"]
    pid = pid_of(upload(srv, FORGET))
    t.post(f"/t/p/{pid}/lesson", data={"csrf": srv["csrf"]})
    con = wdb.connect(srv["data"] / wdb.DB_NAME)
    row = con.execute("SELECT title FROM jobs WHERE kind = 'lesson' ORDER BY created_at DESC LIMIT 1").fetchone()
    assert " · " in row["title"]      # 지문 이름 · 제목
    band = t.get("/t/jobs-active.json").get_json()
    assert "jobs" in band


def test_bulk_jobs_prints_drafts_and_auto_tidy(srv, monkeypatch):
    """여러 개 한꺼번에 (선생님 2026-12-04: 하나씩 옮기려니 너무 귀찮다) + 오래된 작업 자동 정리."""
    import datetime as dt

    from tutorkit.web import jobs, library, printing

    t = srv["t"]
    con = wdb.connect(srv["data"] / wdb.DB_NAME)
    # 작업: 둘은 기다리는 중, 하나는 끝남 → 한꺼번에 취소 · 지우기
    a, b, c = (jobs.create(con, "craft", title=f"묶음 {x}") for x in "ABC")
    con.execute("UPDATE jobs SET status = 'done', finished_at = ? WHERE id = ?", (wdb.now(), c))
    r = t.post("/t/jobs/bulk", data={"csrf": srv["csrf"], "op": "cancel", "ids": [a, b, c]})
    assert "msg=" in r.headers["Location"]
    assert all(jobs.get(con, j)["cancel"] == 1 for j in (a, b))
    t.post("/t/jobs/bulk", data={"csrf": srv["csrf"], "op": "hide", "ids": [a, b, c]})
    assert con.execute("SELECT COUNT(*) FROM jobs WHERE hidden = 0").fetchone()[0] == 0
    page = t.get("/t/jobs").get_data(as_text=True)
    assert "묶음 A" not in page

    # 자동 정리: 끝난 지 8일 → 빠짐, 실패한 지 8일 → 남음(14일까지)
    d, e = jobs.create(con, "print", title="오래된 끝"), jobs.create(con, "print", title="오래된 실패")
    old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%S")
    con.execute("UPDATE jobs SET status = 'done', finished_at = ? WHERE id = ?", (old, d))
    con.execute("UPDATE jobs SET status = 'error', error = 'x', finished_at = ? WHERE id = ?", (old, e))
    page = t.get("/t/jobs").get_data(as_text=True)
    assert "오래된 끝" not in page and "오래된 실패" in page and "저절로" in page

    # 만든 PDF: 고른 것을 한꺼번에 학생 자료함으로 → 지우기
    out = srv["data"] / "prints" / "r_bulk"
    out.mkdir(parents=True)
    for n in ("s.pdf", "t.pdf"):
        (out / n).write_bytes(b"%PDF-1.4")
    printing.save(con, "j_x", "set", "변형 묶음", out, [{"edition": "student", "file": "s.pdf"},
                                                          {"edition": "teacher", "file": "t.pdf"}])
    ids = [r["id"] for r in con.execute("SELECT id FROM all_prints WHERE job_id = 'j_x'")]
    page = t.get("/t/prints").get_data(as_text=True)
    assert 'form="bulkp"' in page and "모두 고르기" in page
    sid = srv["sids"]["민지"]
    r = t.post("/t/prints/bulk", data={"csrf": srv["csrf"], "op": "move", "ids": ids, "student_id": sid,
                                       "category": "mock", "next": "/t/prints?s=none"})
    assert r.status_code == 302 and r.headers["Location"].startswith("/t/prints?s=none&msg=")
    rows = con.execute("SELECT student_id, category FROM all_prints WHERE job_id = 'j_x'").fetchall()
    assert all(x["student_id"] == sid and x["category"] == "mock" for x in rows)
    assert 'form="bulkp"' in t.get(f"/t/s/{sid}?tab=files").get_data(as_text=True)
    r = t.post("/t/prints/bulk", data={"csrf": srv["csrf"], "op": "delete", "ids": ids, "next": "https://evil.example"})
    assert r.headers["Location"].startswith("/t/prints")
    assert con.execute("SELECT COUNT(*) FROM all_prints WHERE job_id = 'j_x'").fetchone()[0] == 0
    assert t.post("/t/prints/bulk", data={"csrf": srv["csrf"], "op": "move", "ids": ["r_nope"],
                                          "student_id": "s_nope"}).status_code == 302   # 고른 것이 없으면 그냥 안내

    # 배정 전 초안 여러 개 지우기
    pid = pid_of(upload(srv, FORGET))
    t.post(f"/t/p/{pid}/homework", data={"csrf": srv["csrf"], "types": ["grammar"], "name": "초안1"})
    t.post(f"/t/p/{pid}/homework", data={"csrf": srv["csrf"], "types": ["grammar"], "name": "초안2"})
    dids = [d["id"] for d in library.drafts(con, 60)]
    assert len(dids) >= 2 and 'form="bulkd"' in t.get("/t/passages").get_data(as_text=True)
    r = t.post("/t/drafts/bulk", data={"csrf": srv["csrf"], "op": "delete", "ids": dids})
    assert r.status_code == 302 and not library.drafts(con, 60)


def test_fresh_save_drops_stale_source(srv):
    """dev55: 단원 섹션을 나눠 다시 올리면 예전 원문(source)과 대조하지 않는다 (S201로 목록에서 빠지던 것)."""
    from tutorkit.web import library

    con = wdb.connect(srv["data"] / wdb.DB_NAME)
    text = (EXAMPLES / "original" / "01_forgetting.json").read_text(encoding="utf-8")
    library.save_passage(con, "교과서_t_2", text, sources={"x|1": "Completely different source text."})
    row, _ = library.save_passage(con, "교과서_t_2", text)                 # 예전처럼: 옛 원문과 계속 대조
    assert any(p["rule"] == "S201" for p in library.problems(row))
    row, _ = library.save_passage(con, "교과서_t_2", text, sources={})     # 단원에서 새로
    assert not any(p["rule"] == "S201" for p in library.problems(row)) and not row["source"]
