import io, json, os, time
import pytest

os.environ["MAJORKIT_FAKE"] = "1"
os.environ["MAJORKIT_INSECURE"] = "1"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from majorkit import app as A
    monkeypatch.setattr(A, "DATA", tmp_path)
    key = A.new_key()
    c = A.create_app().test_client()
    return c, key, A


def _pdf(pages=3):
    from PIL import Image
    buf = io.BytesIO()
    ims = [Image.new("RGB", (400, 225), "white") for _ in range(pages)]
    ims[0].save(buf, format="PDF", save_all=True, append_images=ims[1:])
    return buf.getvalue()


def _csrf(c):
    with c.session_transaction() as s:
        return s["csrf"]


def _wait(c, lid, status, n=80):
    for _ in range(n):
        if c.get(f"/l/{lid}/status.json").get_json()["status"] == status:
            return
        time.sleep(0.1)
    raise AssertionError(c.get(f"/l/{lid}").get_data(as_text=True)[-600:])


def test_login_required_and_wrong_key(client):
    c, key, _ = client
    assert c.get("/").status_code == 302
    assert "맞지 않아요" in c.post("/login", data={"key": "x"}).get_data(as_text=True)
    assert c.post("/login", data={"key": key}).status_code == 302
    assert c.get("/").status_code == 200


def test_post_needs_csrf(client):
    c, key, _ = client
    c.post("/login", data={"key": key})
    assert c.post("/upload", data={"pdf": (io.BytesIO(_pdf()), "a.pdf")}).status_code == 400


def test_full_flow(client):
    c, key, A = client
    c.post("/login", data={"key": key})
    r = c.post("/upload", data={"pdf": (io.BytesIO(_pdf(7)), "강의.pdf"), "csrf": _csrf(c)}, content_type="multipart/form-data")
    assert r.status_code == 302
    lid = r.headers["Location"].rsplit("/", 1)[1]
    _wait(c, lid, "review")
    page = c.get(f"/l/{lid}").get_data(as_text=True)
    assert "목소리 받고 만들기" in page and "공책" in page
    # 자막 고치기 → 저장
    r = c.post(f"/l/{lid}/script", data={"csrf": _csrf(c), "say.0.0": "고친 <b>자막</b>이에요."})
    assert "saved=1" in r.headers["Location"]
    script = json.loads(c.get(f"/l/{lid}/script.json").get_data(as_text=True))
    assert script["chapters"][0]["beats"][0]["say"] == "고친 <b>자막</b>이에요."
    # 틀린 JSON은 저장하지 않는다
    c.post(f"/l/{lid}/script", data={"csrf": _csrf(c), "json": '{"title":"x","chapters":[]}'})
    assert "저장하지 못했어요" in c.get(f"/l/{lid}").get_data(as_text=True)
    c.post(f"/l/{lid}/make", data={"csrf": _csrf(c)})
    _wait(c, lid, "ready")
    html = c.get(f"/l/{lid}/play").get_data(as_text=True)
    assert "window.LEC=" in html and "고친 &lt;b&gt;자막&lt;/b&gt;이에요." not in html      # 자막은 textContent로 들어간다
    data = json.loads(html.split("window.LEC=", 1)[1].split(";</script>", 1)[0].replace("<\\/", "</"))
    assert len(data["durs"]) == len(data["beats"]) and data["stops"] and data["chapters"][0] == [0, "시작"]
    assert c.get(f"/l/{lid}/audio.mp3").status_code == 200
    assert c.post(f"/l/{lid}/result", json={"key": "c0p.0", "val": 1}, headers={"X-CSRF": _csrf(c)}).get_json()["ok"]
    assert '"c0p.0": 1' in c.get(f"/l/{lid}/play").get_data(as_text=True)


def test_format_escapes_html():
    from majorkit import build
    assert build.fmt("<script>`a<b`**굵게**") == '&lt;script&gt;<code class="mono">a&lt;b</code><b>굵게</b>'


def test_check_reports_problems():
    from majorkit import build
    errs = build.check({"title": "t", "chapters": [{"title": "c", "beats": [{"say": "s", "scene": {"type": "x"}}], "problems": [{"lv": 2, "q": "q", "o": ["a", "a", "b", "c"], "a": 5, "why": ""}]}]})
    assert any("scene.type" in e for e in errs) and any("서로 다른 보기" in e for e in errs) and any("정답 번호" in e for e in errs)


def test_sample_and_bad_upload(client):
    c, key, _ = client
    c.post("/login", data={"key": key})
    assert c.get("/sample/buffer-overflow/").status_code == 200
    assert c.get("/sample/../app.py").status_code in (404, 308, 302)
    assert c.post("/upload", data={"pdf": (io.BytesIO(b"not a pdf"), "a.pdf"), "csrf": _csrf(c)}, content_type="multipart/form-data").status_code == 400
