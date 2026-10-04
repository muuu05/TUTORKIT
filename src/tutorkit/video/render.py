"""영상 렌더링 — 대본 → 장면 HTML → (Chromium) 프레임 → ffmpeg → mp4.

    with Renderer(script, voice) as r:
        probe = r.probe()            # 자동 맞춤 결과 — 장면마다 글자 비율, 넘침 (프레임을 찍기 전에 규칙 M705로 검사)
        r.video("out/x.mp4")         # 화면 + 효과음 + 목소리
        r.stills("out/x_장면")        # 비트마다 정지 화면 + 한 장짜리 미리보기 시트

화면은 HTML 한 장(video.html.j2 + video.css + video.js)이고, video.js의 seek(t)가 시각 t의 화면을 만든다.
같은 t면 언제나 같은 화면이라, 몇 번을 렌더링해도 결과가 같다. 화면이 안 바뀐 프레임은 앞 프레임을 그대로 쓴다.
"""

from __future__ import annotations

import asyncio
import math
import random
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from markupsafe import Markup, escape

from .. import markup
from ..render import TEMPLATES, env, rich
from .model import Scene, Script
from .timeline import INTRO, TBeat, Timeline, TScene, build, plain
from .voice import Voice

W, H = 1920, 1080
NEVER = 1e9                  # 일어나지 않는 동작의 시각
BRAND = "tutorkit"
MODE_LABEL = {"passage": "지문 해설", "review": "보충 설명", "anim": "내용 애니메이션"}
CHROMIUM_ARGS = ["--font-render-hinting=none", "--disable-lcd-text", "--hide-scrollbars"]


# ---------------------------------------------------------------------------
# 화면 조각 (Python → HTML)
# ---------------------------------------------------------------------------
def _at(t: float | None, anim: str) -> Markup:
    """data-t · data-a 속성. t가 None이면 장면 시작부터 보인다."""
    return Markup(f'data-t="{-1.0 if t is None else t:.3f}" data-a="{anim}"')


def _plus(t: float | None, dt: float) -> float | None:
    return None if t is None else t + dt


def rich_safe(s: str) -> Markup:
    try:
        return rich(s)
    except markup.MarkupError:
        return Markup(escape(s))


def sentence_html(en: str, t_type: float | None, mark_t: dict[int, float | None]) -> Markup:
    """영어 문장 → 단어마다 <span class=w>. [[k|..]]는 형광펜 구간(<span class=mk>)."""
    nodes = markup.parse(en)
    n = max(1, len(markup.plain(en).split()))
    stagger = min(0.07, 1.3 / n)
    order = sorted(t for t in mark_t.values() if t is not None)
    idx = 0

    def words(text: str, bump: float | None) -> str:
        nonlocal idx
        out = []
        for part in re.split(r"(\s+)", text):
            if not part:
                continue
            if part.isspace():
                out.append(" ")
                continue
            t = -1.0 if t_type is None else t_type + idx * stagger
            idx += 1
            b = f' data-b="{bump:.3f}"' if bump is not None else ""
            out.append(f'<span class="w" data-t="{t:.3f}" data-a="word"{b}>{escape(part)}</span>')
        return "".join(out)

    html = []
    for nd in nodes:
        if nd.kind == markup.TAG and nd.n is not None:
            tm = mark_t.get(nd.n)
            later = [t for t in order if tm is not None and t > tm + 1e-6]
            t2 = f' data-t2="{later[0]:.3f}"' if later else ""
            html.append(f'<span class="mk" data-t="{NEVER if tm is None else tm:.3f}" data-a="hl"{t2}>'
                        f'{words(nd.plain(), tm)}</span>')
        else:
            html.append(words(nd.plain(), None))
    return Markup("".join(html))


_GROUP = re.compile(r"\[([^\[\]]*/[^\[\]]*)\]")


def _ctx_words(text: str, n: int, left: bool) -> str:
    ws = text.split()
    if len(ws) <= n:
        return text.strip()
    return ("… " + " ".join(ws[-n:])) if left else (" ".join(ws[:n]) + " …")


def form_html(form: str, context: int = 3) -> Markup:
    """포인트 카드의 출제 형태: [ {정답} / 오답 ] → 정답은 형광 굵게, 오답은 취소선. 앞뒤 문맥은 context단어만."""
    m = _GROUP.search(form)
    if not m:
        return rich_safe_form(form)
    opts = []
    for o in (x.strip() for x in m.group(1).split("/")):
        if o.startswith("{") and o.endswith("}"):
            opts.append(f"<b class='ok'>{escape(o[1:-1])}</b>")
        else:
            opts.append(f"<s>{escape(o)}</s>")
    before = _ctx_words(form[: m.start()], context, left=True)
    after = _ctx_words(form[m.end():], context, left=False)
    return Markup(f"{escape(before)} <span class='grp'>[ {' / '.join(opts)} ]</span> {escape(after)}".strip())


def rich_safe_form(form: str) -> Markup:
    from ..render import form as form_filter

    try:
        return form_filter(form)
    except markup.MarkupError:
        return Markup(escape(form))


def _split(item: str) -> tuple[str, str]:
    head, sep, rest = item.partition(" | ")
    return (head.strip(), rest.strip()) if sep else ("", item.strip())


def _times(ts: TScene) -> dict[str, float]:
    """동작 → 처음 나오는 비트의 시작 시각."""
    out: dict[str, float] = {}
    for b in ts.beats:
        for d in b.do:
            out.setdefault(d, round(b.start, 3))
    return out


def _step_times(ts: TScene) -> dict[int, float]:
    """그림 단계 → 시각 (한 비트 안의 여러 단계는 0.8초 간격으로)."""
    out: dict[int, float] = {}
    for b in ts.beats:
        steps = [int(d[5:]) for d in b.do if d.startswith("step:") and d[5:].isdigit()]
        for k, j in enumerate(steps):
            out[j] = round(b.start + 0.15 + 0.8 * k, 3)
    return out


def _en_strip(sc: Scene, ts: TScene) -> list[dict]:
    """영어 띠 — 문장마다 보이는 구간 [t, t2)."""
    tm = _times(ts)
    starts = [tm.get(f"en:{i + 1}") for i in range(len(sc.sents))]
    out = []
    for i, (en, _ko) in enumerate(sc.sents):
        nxt = next((x for x in starts[i + 1:] if x is not None), None)
        out.append({"en": en, "t": NEVER if starts[i] is None else starts[i], "t2": nxt})
    return out


ASK_LABEL = {"예측": "예측 질문", "확인": "확인 질문", "추론": "생각해 볼 질문"}


def _ask_view(sc: Scene, ts: TScene, qi: int) -> dict | None:
    """질문 카드 — 보이는 구간과 정답 공개 시각. 정답 번호는 HTML에 쓰지 않는다 (cues.keys에 가려서)."""
    if sc.ask is None:
        return None
    tm = _times(ts)
    close, seen = (NEVER if sc.kind == "ask" else ts.end), False
    for b in ts.beats:
        if "answer" in b.do:
            seen = True
            continue
        if seen and b.do:
            close = round(b.start, 3)
            break
    return {"qi": qi, "q": sc.ask.q, "label": ASK_LABEL.get(sc.ask.kind, "질문"), "options": list(sc.ask.options),
            "t_show": tm.get("ask", ts.beats[0].start if ts.beats else ts.start),
            "t_answer": tm.get("answer", NEVER), "t_close": close}


def _confetti(seed: str, seconds: float) -> list[dict]:
    """색종이 — 장면 내내 조금씩 떨어지게 (초당 18장, 최대 120장). 같은 대본이면 같은 모양."""
    rng = random.Random(seed)
    span = max(1.0, seconds - 1.6)
    out = []
    for _ in range(min(120, int(18 * (span + 1.6)))):
        p = [rng.uniform(0, 1900), rng.uniform(0, span), rng.uniform(300, 520), rng.uniform(15, 55),
             rng.uniform(0.5, 1.3), rng.uniform(0, 6.283), rng.uniform(-420, 420), rng.uniform(0.6, 1.8)]
        cls = rng.choices(["c1", "c2", "c3", "c4"], weights=[35, 25, 25, 15])[0] + (" r" if rng.random() < 0.3 else "")
        out.append({"p": ",".join(f"{x:.2f}" for x in p), "cls": cls})
    return out


def _shot_view(sc: Scene, ts: TScene) -> dict:
    from .figures import person_svg, place_svg

    shot, tm = sc.shot or {}, _times(ts)
    cast = shot.get("cast", {})
    enter = round((ts.beats[0].start if ts.beats else ts.start) - 0.3, 3)
    actors = []
    for a in shot.get("actors", []):
        c = cast.get(a["id"], {})
        to = a.get("to") or ""
        actors.append({
            "id": a["id"], "x": a.get("at", 0.5), "name": c.get("name", ""),
            "svg": person_svg(c.get("look", "boy"), c.get("color", "yellow")),
            "face": a.get("face", "normal"), "to": to, "tc": tm.get(f"face:{a['id']}", NEVER) if to else NEVER,
            "act": a.get("act", "stand"), "t": enter,
            "say": a.get("say", ""), "say_t": tm.get(f"say:{a['id']}", NEVER),
        })
    return {"place": place_svg(shot.get("place", "street")), "actors": actors}


def _view(sc: Scene, ts: TScene, title_seed: str, qi: int | None = None) -> dict:
    tm = _times(ts)
    first = ts.beats[0].start if ts.beats else None
    v: dict = {"kind": sc.kind, "title": sc.title, "sub": sc.sub, "t0": ts.start, "t1": ts.end, "dur": ts.dur,
               "quiz": None, "ask": None, "qi": qi}
    if sc.kind == "title":
        v["t_show"] = tm.get("show:title", first)
    elif sc.kind == "summary":
        v["gist"], v["t_gist"] = sc.gist, tm.get("show:gist")
        v["bullets"] = [{"head": h, "text": t, "t": tm.get(f"bullet:{i}")}
                        for i, (h, t) in enumerate(map(_split, sc.bullets))]
    elif sc.kind == "sentence":
        nmarks = len(markup.spans(sc.en).tags) if sc.en else 0
        mark_t = {k: tm.get(f"mark:{k}") for k in range(1, nmarks + 1)}
        v["sent_html"] = sentence_html(sc.en, tm.get("type:en"), mark_t)
        v["ko"], v["t_ko"] = sc.ko, tm.get("ko")
        v["cards"] = [{"label": c.label, "form_html": form_html(c.form),
                       "t": _plus(mark_t.get(k), 0.12) if mark_t.get(k) is not None else None}
                      for k, c in enumerate(sc.cards, 1)]
    elif sc.kind == "quiz" and sc.quiz:
        q = sc.quiz
        v["quiz"] = {"before": q.before, "after": q.after, "ask": q.ask, "qi": qi,
                     "options": [{"text": o} for o in q.options],
                     "t_show": tm.get("show:quiz"), "t_count": tm.get("count", NEVER),
                     "t_answer": tm.get("answer", NEVER)}
    elif sc.kind == "recap":
        v["checks"] = [{"target": h or t, "tags": t if h else "", "t": tm.get(f"bullet:{i}")}
                       for i, (h, t) in enumerate(map(_split, sc.bullets))]
    elif sc.kind == "end":
        v["t_end"] = first
        v["confetti"] = _confetti(title_seed, ts.end - (first if first is not None else ts.start))
    elif sc.kind == "concept" and sc.panel:
        from .anim import panel_steps

        st = _step_times(ts)
        v["panel"] = sc.panel
        if sc.panel["type"] == "example":
            from .figures import person_svg

            v["panel"] = {**sc.panel, "svg": person_svg(sc.panel.get("who", "boy"), "yellow")}
        v["st"] = [st.get(j, -1.0) for j in range(panel_steps(sc.panel))]
        v["en"] = _en_strip(sc, ts)
        if sc.panel["type"] == "compare":
            levels = [it.get("level", 2) for it in sc.panel["items"]]
            v["win"] = levels.index(max(levels)) if levels.count(max(levels)) == 1 else None
    elif sc.kind == "shot" and sc.shot:
        v.update(_shot_view(sc, ts))
        v["en"] = _en_strip(sc, ts)
    if sc.ask is not None and qi is not None:
        v["ask"] = _ask_view(sc, ts, qi)
    if sc.kind in ("quiz", "concept", "shot", "ask"):
        v["t_count"] = tm.get("count", NEVER)
    return v


def _on_screen(sc: Scene) -> list[str]:
    out = [sc.ko, sc.gist]
    if sc.ask:
        out.append(sc.ask.q)
    for b in sc.bullets:
        h, t = _split(b)
        out += [h, t]
    return [plain(x).strip() for x in out if x and x.strip()]


def subtitle_html(sc: Scene, say: str) -> str | None:
    """말풍선 내용. 화면에 이미 있는 글을 그대로 읽는 부분은 뺀다 (남는 말이 짧으면 말풍선 없음)."""
    text = plain(say).strip()
    if not text:
        return None
    for s in _on_screen(sc):
        if len(s) >= 2 and text.endswith(s):
            rest = text[: len(text) - len(s)].strip(" ,.:—-")
            return str(escape(rest)) if len(rest) >= 10 else None
    return str(rich_safe(say))


def _mascot(tl: Timeline, qmap: dict[int, int]) -> list[list]:
    """마스코트 자세 일정 [시각, 자세(, 질문 번호)] — answer는 정답이면 happy, 틀리면 oops (수업 페이지)."""
    out: list[list] = []
    for ts in tl.scenes:
        first = next((d[7:] for d in (ts.beats[0].do if ts.beats else []) if d.startswith("mascot:")), "normal")
        out.append([round(ts.start, 3), first])
        for b in ts.beats[1:]:
            for d in b.do:
                if d.startswith("mascot:"):
                    pose = d[7:]
                    out.append([round(b.start, 3), pose, qmap.get(ts.index, -1)] if pose == "answer"
                               else [round(b.start, 3), pose])
    return out


def question_scenes(script: Script) -> dict[int, int]:
    """질문이 있는 장면 → 질문 번호 (0부터, 대본 순서)."""
    out, q = {}, 0
    for i, sc in enumerate(script.scenes):
        if (sc.kind == "quiz" and sc.quiz) or sc.ask is not None:
            out[i] = q
            q += 1
    return out


def answer_key(script: Script) -> list[int]:
    keys = []
    for sc in script.scenes:
        if sc.kind == "quiz" and sc.quiz:
            keys.append(sc.quiz.answer)
        elif sc.ask is not None:
            keys.append(sc.ask.answer)
    return keys


def encode_keys(keys: list[int]) -> str:
    """정답을 HTML 소스에서 바로 보이지 않게 살짝 가린다 (보안이 아니라 엿보기 방지)."""
    return "".join(chr(97 + (k + 3 * q + 5) % 26) for q, k in enumerate(keys))


def mouth_track(tl: Timeline, fps: float) -> str:
    """목소리 크기 → 프레임마다 입 모양 0(닫힘)·1(조금)·2(크게)."""
    if not tl.voiced:
        return ""
    import numpy as np

    from .audio import SR
    from .timeline import audio_track

    voice = audio_track(tl, sfx=False, voice=True)
    n = int(math.ceil(tl.total * fps))
    hop = SR / fps
    rms = np.zeros(n, dtype=np.float32)
    for i in range(n):
        seg = voice[int(i * hop): int((i + 1) * hop)]
        rms[i] = float(np.sqrt(np.mean(seg * seg))) if len(seg) else 0.0
    loud = rms[rms > 1e-4]
    ref = float(np.percentile(loud, 90)) if len(loud) else 1.0
    lv = rms / max(ref, 1e-6)
    st = np.where(lv < 0.15, 0, np.where(lv < 0.5, 1, 2))
    for i in range(1, n - 1):                      # 한 프레임짜리 깜빡임 없애기
        if st[i - 1] == st[i + 1] != st[i]:
            st[i] = st[i - 1]
    return "".join(map(str, st.tolist()))


def voice_data_uri(tl: Timeline, bitrate: str = "64k") -> str:
    """수업 페이지에 넣을 목소리 — 목소리만 한 줄(mp3, 모노)로 → data: URI. 목소리가 없으면 ''.

    효과음은 페이지가 직접 합성하므로 넣지 않는다 (답을 기다리는 동안 목소리만 멈추면 된다).
    mp3는 거의 모든 브라우저(휴대폰 포함)에서 재생된다. mp3 인코더가 없는 ffmpeg면 m4a(AAC)로.
    """
    if not tl.voiced:
        return ""
    import base64

    from .audio import ffmpeg_exe, write_wav
    from .timeline import audio_track

    with tempfile.TemporaryDirectory(prefix="tutorkit-voice-") as d:
        wav = write_wav(Path(d) / "voice.wav", audio_track(tl, sfx=False, voice=True))
        err = ""
        for ext, mime, codec in (("mp3", "audio/mpeg", ["-c:a", "libmp3lame"]),
                                 ("m4a", "audio/mp4", ["-c:a", "aac", "-movflags", "+faststart"])):
            out = Path(d) / f"voice.{ext}"
            res = subprocess.run([ffmpeg_exe(), "-v", "error", "-y", "-i", str(wav), "-ac", "1", *codec,
                                  "-b:a", bitrate, str(out)], capture_output=True)
            if res.returncode == 0 and out.exists():
                return f"data:{mime};base64," + base64.b64encode(out.read_bytes()).decode("ascii")
            err = res.stderr.decode(errors="replace")[-300:]
        raise RuntimeError(f"ffmpeg(목소리) 실패: {err}")


def build_html(script: Script, tl: Timeline, fps: float = 30, interactive: bool = False,
               meta: dict | None = None) -> str:
    """영상·수업 페이지 HTML. interactive=True면 누르는 수업 페이지(player.js) — 질문에서 답을 기다린다."""
    from ..variants.model import CIRCLED
    from .figures import icon_svg

    qmap = question_scenes(script)
    pairs = list(zip(script.scenes, tl.scenes, strict=True))
    scenes = [_view(sc, ts, f"{script.title}:{i}", qmap.get(i)) for i, (sc, ts) in enumerate(pairs)]
    subs: list[list] = []
    for sc, ts in pairs:
        for b in ts.beats:
            html = subtitle_html(sc, b.say)
            if html:
                cont = bool(subs) and abs(subs[-1][1] - b.start) < 1e-6
                subs.append([round(b.start, 3), round(b.end, 3), html, "", cont])
    holds = []
    for i, ts in enumerate(tl.scenes):
        if i in qmap:
            tm = _times(ts)
            if "count" in tm and "answer" in tm:
                holds.append({"q": qmap[i], "t": tm["count"], "resume": tm["answer"], "scene": i})
    cues = {"scenes": [[round(ts.start, 3), round(ts.end, 3)] for ts in tl.scenes], "subs": subs,
            "mascot": _mascot(tl, qmap), "mouth": mouth_track(tl, fps), "mouthFps": fps, "total": round(tl.total, 3),
            "keys": encode_keys(answer_key(script)), "holds": holds, "interactive": interactive,
            "sfx": [[round(b.start, 3), d[4:]] for ts in tl.scenes for b in ts.beats for d in b.do
                    if d.startswith("sfx:")],
            "titles": [sc.title for sc in script.scenes], **(meta or {})}
    read = lambda n: Markup((TEMPLATES / n).read_text(encoding="utf-8"))  # noqa: E731
    css = read("video.css") + read("video_anim.css") + (read("player.css") if interactive else "")
    return env().get_template("video.html.j2").render(
        title=script.title, scenes=scenes, cues=cues, brand=BRAND, mode_label=MODE_LABEL.get(script.mode, ""),
        css=Markup(css), js=read("video.js"), player_js=read("player.js") if interactive else "",
        mascot=read("video_mascot.svg"), interactive=interactive, circled=CIRCLED, icon=icon_svg,
        burst=[i * 36 + 8 for i in range(10)], at=_at, at2=_at2, plus=_plus)


def _at2(t: float | None, anim: str, t2: float | None) -> Markup:
    """data-t · data-a · data-t2 (보이는 끝 시각)."""
    end = "" if t2 is None or t2 >= NEVER else f' data-t2="{t2:.3f}"'
    return Markup(f'data-t="{-1.0 if t is None else t:.3f}" data-a="{anim}"{end}')


# ---------------------------------------------------------------------------
# 렌더러
# ---------------------------------------------------------------------------
@dataclass
class Probe:
    scenes: list[dict]           # {scene, k, ok, h, w}
    subs: list[dict]             # {sub, cls, ok, h}
    asks: list[dict] = field(default_factory=list)   # 장면 위 질문 카드 {scene, k, ok, h}

    @property
    def ok(self) -> bool:
        return all(s["ok"] for s in self.scenes + self.subs + self.asks)


@dataclass
class VideoResult:
    path: Path
    seconds: float
    frames: int
    captured: int
    size: tuple[int, int]


@dataclass
class _Counter:
    total: int
    done: int = 0
    captured: int = 0
    callback: object = None
    _next: float = field(default=0.1)

    def tick(self) -> None:
        self.done += 1
        if self.callback and self.done / self.total >= self._next - 1e-9:
            self.callback(self.done, self.total, self.captured)
            self._next += 0.1


def _run(coro):
    return asyncio.run(coro)


class Renderer:
    def __init__(self, script: Script, voice: Voice | None = None, fps: float = 30, preview: bool = False):
        self.script = script
        self.voice = voice or Voice()
        self.preview = preview
        self.fps = fps
        self.scale = 0.5 if preview else 1.0
        self.timeline = build(script, self.voice)
        self._tmp = Path(tempfile.mkdtemp(prefix="tutorkit-video-"))
        self.html_path = self._tmp / "video.html"
        self.html_path.write_text(build_html(script, self.timeline, fps), encoding="utf-8")
        self._probe: Probe | None = None

    # -- 맥락 관리 --
    def __enter__(self) -> Renderer:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    @property
    def frames(self) -> int:
        return int(math.ceil(self.timeline.total * self.fps))

    # -- 브라우저 --
    async def _open(self, browser, scale: float | None = None):
        page = await browser.new_page(viewport={"width": W, "height": H},
                                      device_scale_factor=self.scale if scale is None else scale)
        await page.goto(self.html_path.as_uri())
        await page.evaluate("document.fonts.ready.then(() => true)")
        probe = await page.evaluate("window.fitAll()")
        return page, probe

    async def _probe_async(self) -> Probe:
        from playwright.async_api import async_playwright

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(args=CHROMIUM_ARGS)
            try:
                _, raw = await self._open(browser)
            finally:
                await browser.close()
        return Probe(raw["scenes"], raw["subs"], raw.get("asks", []))

    def probe(self) -> Probe:
        if self._probe is None:
            self._probe = _run(self._probe_async())
        return self._probe

    # -- 영상 --
    async def _segment(self, browser, frames: range, out: Path, counter: _Counter, quality: int, crf: int, preset: str):
        from .audio import ffmpeg_exe

        page, _ = await self._open(browser)
        cmd = [ffmpeg_exe(), "-v", "error", "-y", "-f", "image2pipe", "-framerate", f"{self.fps:g}", "-c:v", "mjpeg",
               "-i", "-", "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
               "-r", f"{self.fps:g}", str(out)]
        proc = await asyncio.create_subprocess_exec(*cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                                    stderr=subprocess.PIPE)
        last = None
        try:
            for i in frames:
                changed = await page.evaluate("t => window.seek(t)", i / self.fps)
                if changed or last is None:
                    last = await page.screenshot(type="jpeg", quality=quality)
                    counter.captured += 1
                proc.stdin.write(last)
                await proc.stdin.drain()
                counter.tick()
        finally:
            proc.stdin.close()
            err = await proc.stderr.read()
            rc = await proc.wait()
            await page.close()
        if rc != 0:
            raise RuntimeError(f"ffmpeg(영상) 실패: {err.decode(errors='replace')[-600:]}")

    async def _video_async(self, segs: list[Path], workers: int, counter: _Counter, quality: int, crf: int,
                           preset: str) -> None:
        from playwright.async_api import async_playwright

        n = self.frames
        bounds = [round(n * k / workers) for k in range(workers + 1)]
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(args=CHROMIUM_ARGS)
            try:
                await asyncio.gather(*[self._segment(browser, range(bounds[k], bounds[k + 1]), segs[k], counter,
                                                     quality, crf, preset) for k in range(workers)])
            finally:
                await browser.close()

    def video(self, out: str | Path, workers: int = 1, progress=None, sfx: bool = True) -> VideoResult:
        from .audio import ffmpeg_exe, write_wav
        from .timeline import audio_track

        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        workers = max(1, min(workers, 8, self.frames))
        segs = [self._tmp / f"seg{k:02d}.mp4" for k in range(workers)]
        counter = _Counter(self.frames, callback=progress)
        quality, crf, preset = (80, 26, "veryfast") if self.preview else (90, 20, "veryfast")
        _run(self._video_async(segs, workers, counter, quality, crf, preset))
        # 소리를 영상보다 조금 길게 → -shortest가 영상 길이에 맞춘다 (마지막 프레임이 잘리지 않게)
        pad = self.frames / self.fps - self.timeline.total + 0.3
        wav = write_wav(self._tmp / "audio.wav", audio_track(self.timeline, sfx=sfx, pad=pad))
        lst = self._tmp / "segments.txt"
        quoted = [s.as_posix().replace("'", "'\\''") for s in segs]
        lst.write_text("".join(f"file '{q}'\n" for q in quoted), encoding="utf-8")
        cmd = [ffmpeg_exe(), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(wav),
               "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest",
               "-movflags", "+faststart", str(out)]
        res = subprocess.run(cmd, capture_output=True)
        if res.returncode != 0:
            raise RuntimeError(f"ffmpeg(합치기) 실패: {res.stderr.decode(errors='replace')[-600:]}")
        size = (int(W * self.scale), int(H * self.scale))
        return VideoResult(out, self.timeline.total, self.frames, counter.captured, size)

    # -- 정지 화면 --
    def still_times(self) -> list[tuple[str, float]]:
        """비트마다 동작이 끝난 뒤의 시각 (장면-비트 번호, 초)."""
        out = []
        for ts in self.timeline.scenes:
            beats = ts.beats or [TBeat(ts.index, 0, ts.start + INTRO, ts.end, "", [])]
            for b in beats:
                end = min(b.end, ts.end)
                # 움직임이 끝나고, 다음 글로 넘어가기 전
                t = end - 0.35 if end - b.start > 1.2 else (b.start + end) / 2
                if any(d == "count" for d in b.do):
                    t = b.start + 1.4
                out.append((f"{ts.index + 1:02d}-{b.beat + 1:02d}", t))
        return out

    async def _stills_async(self, out_dir: Path, times: list[tuple[str, float]]) -> list[Path]:
        from playwright.async_api import async_playwright

        paths = []
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(args=CHROMIUM_ARGS)
            try:
                page, _ = await self._open(browser, scale=0.5)
                for name, t in times:
                    await page.evaluate("t => window.seek(t)", t)
                    p = out_dir / f"{name}.png"
                    await page.screenshot(path=str(p))
                    paths.append(p)
            finally:
                await browser.close()
        return paths

    def stills(self, out_dir: str | Path, sheet: bool = True) -> list[Path]:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        paths = _run(self._stills_async(out_dir, self.still_times()))
        if sheet and paths:
            paths.append(contact_sheet(paths, out_dir / "_미리보기.png"))
        return paths


def contact_sheet(paths: list[Path], out: Path, cols: int = 4, width: int = 480) -> Path:
    """정지 화면 여러 장 → 한 장 (번호 붙임)."""
    from PIL import Image, ImageDraw

    thumbs = []
    for p in paths:
        im = Image.open(p).convert("RGB")
        im.thumbnail((width, width * 9 // 16))
        thumbs.append((p.stem, im))
    th = width * 9 // 16
    rows = math.ceil(len(thumbs) / cols)
    sheet = Image.new("RGB", (cols * (width + 12) + 12, rows * (th + 40) + 12), "#E9E8E1")
    draw = ImageDraw.Draw(sheet)
    for i, (name, im) in enumerate(thumbs):
        x, y = 12 + (i % cols) * (width + 12), 12 + (i // cols) * (th + 40)
        sheet.paste(im, (x, y))
        draw.text((x + 4, y + th + 8), name, fill="#161616")
    sheet.save(out)
    return out
