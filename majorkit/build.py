"""AI가 쓴 강의(JSON) → 검사 → 재생기가 쓰는 모양(beats · chapters · stops)으로.

글은 모두 여기서 안전한 HTML로 바꾼다 (AI · 사람이 쓴 글을 그대로 innerHTML에 넣지 않게):
`코드` → <code>, **굵게** → <b>, 줄바꿈 → <br>. 그 밖의 태그는 전부 글자로.
"""
from __future__ import annotations

import html
import re

KINDS = {"": "", "buf": "buf", "ok": "w", "bad": "x", "mark": "can", "ghost": "ghost"}
BADGES = ("", "비유", "생각 넓히기", "보충")
THINK = 5.0


def fmt(text) -> str:
    s = html.escape(str(text or ""), quote=False)
    s = re.sub(r"`([^`\n]+)`", r'<code class="mono">\1</code>', s)
    s = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", s)
    return s.replace("\n", "<br>")


def code(line) -> str:
    return html.escape(str(line or ""), quote=False)


def _need(cond, where, why, errs):
    if not cond:
        errs.append(f"{where}: {why}")
    return cond


def check(lec: dict) -> list[str]:
    """고칠 곳 목록 (빈 목록이면 통과). AI에게 그대로 돌려주어 고쳐 쓰게 한다."""
    errs: list[str] = []
    _need(isinstance(lec.get("title"), str) and lec["title"].strip(), "title", "강의 제목이 필요", errs)
    chs = lec.get("chapters")
    if not _need(isinstance(chs, list) and chs, "chapters", "챕터가 하나 이상 필요", errs):
        return errs
    for ci, ch in enumerate(chs):
        w = f"chapters[{ci}]"
        _need(str(ch.get("title") or "").strip(), w, "title 필요", errs)
        beats = ch.get("beats")
        if not _need(isinstance(beats, list) and beats, w, "beats가 하나 이상 필요", errs):
            continue
        for bi, b in enumerate(beats):
            wb = f"{w}.beats[{bi}]"
            if "quiz" in b:
                q = b["quiz"]
                _check_choice(q, wb + ".quiz", errs)
                for part in ("ask", "reveal"):
                    _need(isinstance(q.get(part), dict) and str(q[part].get("say") or "").strip(), wb, f"quiz.{part}.say 필요", errs)
                continue
            _need(str(b.get("say") or "").strip(), wb, "say(자막) 필요", errs)
            _need(len(str(b.get("say") or "")) <= 190, wb, "say가 너무 김(190자까지) — 두 비트로 나누기", errs)
            sc = b.get("scene")
            if not _need(isinstance(sc, dict), wb, "scene 필요", errs):
                continue
            if sc.get("type") == "pts":
                items = sc.get("items") or []
                _need(str(sc.get("title") or "").strip(), wb, "scene.title 필요", errs)
                _need(isinstance(items, list) and len(items) <= 6, wb, "items는 6개까지", errs)
                _need(isinstance(sc.get("show", len(items)), int) and 0 <= sc.get("show", len(items)) <= len(items), wb, "show는 0~items 수", errs)
                _need(len(sc.get("code") or []) <= 16 and len(sc.get("term") or []) <= 10, wb, "code 16줄 · term 10줄까지", errs)
                _need(sc.get("badge", "") in BADGES, wb, f"badge는 {BADGES} 중 하나", errs)
            elif sc.get("type") == "grid":
                rows = sc.get("rows") or []
                _need(str(sc.get("title") or "").strip(), wb, "scene.title 필요", errs)
                _need(isinstance(rows, list) and 1 <= len(rows) <= 6, wb, "rows는 1~6줄", errs)
                for ri, r in enumerate(rows if isinstance(rows, list) else []):
                    cells = r.get("cells") or []
                    _need(isinstance(cells, list) and 1 <= len(cells) <= 8, f"{wb}.rows[{ri}]", "cells는 1~8칸", errs)
                    for k in r.get("kind") or []:
                        _need(k in KINDS, f"{wb}.rows[{ri}]", f"kind는 {tuple(KINDS)} 중 하나", errs)
            else:
                errs.append(f"{wb}: scene.type은 pts 또는 grid")
        for pi, p in enumerate(ch.get("problems") or []):
            wp = f"{w}.problems[{pi}]"
            _need(p.get("lv") in (1, 2, 3, 4), wp, "lv는 1(기본) · 2(응용) · 3(심화) · 4(공책)", errs)
            if p.get("lv") == 4:
                _need(str(p.get("q") or "").strip() and str(p.get("sol") or "").strip(), wp, "공책 문제는 q와 sol(풀이) 필요", errs)
            else:
                _check_choice(p, wp, errs)
    return errs


def _check_choice(q, where, errs):
    _need(isinstance(q, dict) and str(q.get("q") or "").strip(), where, "q 필요", errs)
    o = (q or {}).get("o")
    ok = _need(isinstance(o, list) and len(o) == 4 and len({str(x) for x in o}) == 4, where, "o는 서로 다른 보기 4개", errs)
    _need(isinstance((q or {}).get("a"), int) and 0 <= q["a"] <= 3, where, "a는 정답 번호 0~3", errs)
    _need(str((q or {}).get("why") or "").strip(), where, "why(왜 그런지) 필요", errs)
    return ok


def compile_lecture(lec: dict) -> dict:
    """검사를 통과한 강의 → {title, beats, chapters, stops}. durs는 목소리를 받은 뒤 붙인다."""
    errs = check(lec)
    if errs:
        raise ValueError("\n".join(errs))
    beats: list[dict] = []
    chapters: list[list] = []
    stops: list[dict] = []
    intro = lec.get("intro") or {}
    beats.append({"s": "title", "say": intro.get("say") or lec["title"], "tts": intro.get("tts") or intro.get("say") or lec["title"],
                  "title": {"kicker": fmt(intro.get("kicker") or "오늘의 주제"), "h": fmt(lec["title"]), "sub": fmt(intro.get("question") or ""),
                            "pills": [fmt(x) for x in (intro.get("outline") or [])[:5]]}})
    chapters.append([0, "시작"])
    for ci, ch in enumerate(lec["chapters"]):
        name = (f"{ch['slides']}쪽 · " if str(ch.get("slides") or "").strip() else "") + str(ch["title"]).strip()
        chapters.append([len(beats), name])
        prev = None
        qn = 0
        for b in ch["beats"]:
            if "quiz" in b:
                q = b["quiz"]
                quiz = {"tag": "문제", "q": fmt(q["q"]), "o": [fmt(x) for x in q["o"]], "a": q["a"]}
                beats.append({"s": "quiz", "ph": "ask", "quiz": quiz, "say": q["ask"]["say"], "tts": q["ask"].get("tts") or q["ask"]["say"]})
                think = len(beats)
                beats.append({"s": "quiz", "ph": "think", "quiz": quiz, "say": "잠깐 멈추고 생각해 보세요.", "dur": THINK})
                beats.append({"s": "quiz", "ph": "reveal", "quiz": quiz, "say": q["reveal"]["say"], "tts": q["reveal"].get("tts") or q["reveal"]["say"]})
                stops.append({"at": think, "resume": think + 1, "key": f"c{ci}q{qn}", "title": "영상 속 문제",
                              "items": [{"lv": q.get("lv") if q.get("lv") in (1, 2, 3) else 2, "q": quiz["q"], "o": quiz["o"], "a": q["a"], "why": fmt(q["why"])}]})
                qn += 1
                prev = None
                continue
            sc = b["scene"]
            out = {"say": b["say"], "tts": b.get("tts") or b["say"]}
            if sc["type"] == "pts":
                items = [fmt(x) for x in sc.get("items") or []]
                show = sc.get("show", len(items))
                upto = prev["show"] if prev and prev["type"] == "pts" and prev["title"] == sc["title"] and prev["show"] <= show else 0
                k = show - upto
                pts = {"t": fmt(sc["title"]), "items": items[:show], "upto": upto, "add": [round(.2 + .6 * j / max(1, k), 3) for j in range(k)]}
                if sc.get("code"):
                    pts["code"] = {"lines": [code(x) for x in sc["code"]], "hl": list(sc.get("hl") or []), "bad": list(sc.get("bad") or [])}
                elif sc.get("term"):
                    pts["term"] = [code(x) for x in sc["term"]]
                if sc.get("badge"):
                    pts["badge"] = sc["badge"]
                out.update(s="pts", pts=pts)
                prev = {"type": "pts", "title": sc["title"], "show": show}
            else:
                rows = [{"lab": fmt(r.get("label") or ""), "v": [fmt(x) for x in r["cells"]],
                         "c": [KINDS.get(k, "") for k in (r.get("kind") or [])] + [""] * (len(r["cells"]) - len(r.get("kind") or [])),
                         "side": fmt(r.get("side") or "")} for r in sc["rows"]]
                grid = {"id": sc["title"], "t": fmt(sc["title"]), "rows": rows, "focus": list(sc.get("focus") or []), "note": [fmt(x) for x in (sc.get("note") or [])[:5]]}
                v = sc.get("verdict")
                if isinstance(v, dict) and str(v.get("text") or "").strip():
                    grid["verdict"] = ["ok" if v.get("ok") else "no", str(v["text"])[:40]]
                out.update(s="grid", grid=grid)
                if sc.get("badge") in BADGES and sc.get("badge"):
                    out["badge"] = sc["badge"]
                prev = {"type": "grid", "title": sc["title"], "show": 0}
            beats.append(out)
        probs = ch.get("problems") or []
        if probs:
            items = []
            for p in sorted(probs, key=lambda p: p["lv"]):
                if p["lv"] == 4:
                    items.append({"lv": 4, "q": fmt(p["q"]), "sol": fmt(p["sol"])})
                else:
                    items.append({"lv": p["lv"], "q": fmt(p["q"]), "o": [fmt(x) for x in p["o"]], "a": p["a"], "why": fmt(p["why"])})
            stops.append({"at": len(beats), "resume": len(beats), "key": f"c{ci}p", "title": f"{name} 연습 문제", "items": items})
    outro = lec.get("outro") or {}
    if str(outro.get("say") or "").strip():
        chapters.append([len(beats), "정리"])
        items = [fmt(x) for x in (outro.get("items") or [])[:5]]
        beats.append({"s": "pts", "say": outro["say"], "tts": outro.get("tts") or outro["say"],
                      "pts": {"t": "정리", "items": items, "upto": 0, "add": [round(.15 + .6 * j / max(1, len(items)), 3) for j in range(len(items))]}})
    return {"title": lec["title"], "beats": beats, "chapters": chapters, "stops": stops}


def counts(lec: dict) -> dict:
    c = compile_lecture(lec)
    lv = {1: 0, 2: 0, 3: 0, 4: 0}
    for s in c["stops"]:
        for it in s["items"]:
            lv[it["lv"]] += 1
    return {"beats": len(c["beats"]), "chars": sum(len(b.get("tts") or "") for b in c["beats"]), "problems": lv}
