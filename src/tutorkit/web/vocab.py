"""단어 (2.0.0.dev25, 선생님: 학생들의 단어가 너무 고민 — 수능 빈출 필수 어휘를, 실전 독해 속에서 외우게).

    word_lists · words      단어 목록 (선생님이 올림: DAY · 단어 [· 뜻]) — 뜻 · 예문은 Claude가 채우고 선생님이 고친다
    words.ctx_*             올린 지문(모의고사 · 교과서) 속에서 그 단어가 나온 문장 · 해석 · 출처 — '실전 독해' 문맥
    vocab_plans             학생마다: 어떤 목록 · 하루 새 단어 수 · 시작 DAY
    vocab_cards             학생 × 단어: 상자(box) · 다음 날(due) · 맞힘 · 틀림 — 간격 반복(라이트너 상자)
    vocab_days              학생 × 날: 새 단어 · 푼 수 · 맞힌 수 · 오늘 끝냄

간격 반복 (설명할 수 있게 — 바꾸면 화면 · 문서의 설명도 함께)
  맞히면 상자 +1 → 다음 날 = 오늘 + INTERVALS[상자], 틀리면 상자 1 · 오늘 안에 다시 (맞힐 때까지).
  처음 본 단어를 바로 맞히면 상자 2부터. 상자 MASTER 이상은 '외움'.
  상자 1~2는 영어 → 뜻, 상자 3부터는 뜻 → 영어 (떠올리기가 더 어려운 쪽), 문맥 문장이 있으면 함께 보여 준다.

단어 목록 · 예문(교과서 · 기출 문장)은 선생님 서버에서 그 학생들에게만 — 학습 분석 DB ·
  PC 내보내기에 단어 글을 넣지 않는다.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import random
import re
import sqlite3

from .. import markup
from . import db

INTERVALS = {1: 1, 2: 2, 3: 4, 4: 7, 5: 15, 6: 30, 7: 60}
MASTER = 6
MAX_WORDS = 5000
MAX_NEW = 60


class VocabProblem(ValueError):
    """화면에 보여 줄 한국어."""


# ---------------------------------------------------------------------------
# 목록
# ---------------------------------------------------------------------------
def clean_word(w: str) -> str:
    return " ".join((w or "").replace(" ", " ").split()).strip(" .,;:")[:60]


_DAY = re.compile(r"^\s*(?:DAY|Day|day|데이)\s*0*(\d{1,3})\s*$")


def parse_list(text: str) -> list[dict]:
    """붙여 넣은 글 · CSV → [{"day", "word", "meaning"}].

    받는 모양: 'DAY 01' 줄 아래 단어들 / 'day,word,meaning' CSV / '단어<탭>뜻' · '단어 - 뜻' · '단어, 뜻' / 단어만."""
    rows, day = [], 0
    text = (text or "").lstrip("﻿")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _DAY.match(line)
        if m:
            day = int(m.group(1))
            continue
        if "," in line and "\t" not in line:
            cells = next(csv.reader([line]))
        else:
            cells = re.split(r"\t| - | — | : ", line, maxsplit=1)
        cells = [c.strip() for c in cells]
        if cells and cells[0].lower() in ("day", "word", "단어"):
            continue                                   # 머리 줄
        d = day
        if len(cells) >= 2 and cells[0].isdigit():     # day,word[,meaning]
            d, cells = int(cells[0]), cells[1:]
        word = clean_word(cells[0])
        if not word or not re.search(r"[A-Za-z]", word):
            continue
        meaning = " ".join(", ".join(cells[1:]).split())[:120] if len(cells) > 1 else ""
        rows.append({"day": d, "word": word, "meaning": meaning})
    return rows


def lists(con: sqlite3.Connection) -> list[sqlite3.Row]:
    return con.execute("SELECT l.*, (SELECT COUNT(*) FROM words w WHERE w.list_id = l.id) AS n, "
                       "(SELECT COUNT(*) FROM words w WHERE w.list_id = l.id AND w.meaning = '') AS no_meaning, "
                       "(SELECT COUNT(*) FROM words w WHERE w.list_id = l.id AND w.ctx_en != '') AS with_ctx, "
                       "(SELECT MAX(day) FROM words w WHERE w.list_id = l.id) AS days, "
                       "(SELECT COUNT(*) FROM vocab_plans p WHERE p.list_id = l.id) AS students "
                       "FROM word_lists l ORDER BY l.created_at").fetchall()


def get_list(con: sqlite3.Connection, lid: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM word_lists WHERE id = ?", (lid,)).fetchone()


def save_list(con: sqlite3.Connection, name: str, rows: list[dict], lid: str | None = None) -> tuple[str, int]:
    """새 목록 또는 이미 있는 목록에 더하기 — 같은 단어는 뜻이 비어 있을 때만 채운다. → (목록 ID, 더한 수)."""
    if not rows:
        raise VocabProblem("단어를 하나도 읽지 못했어요 — 'DAY 01' 줄 아래 한 줄에 하나씩, 또는 '단어, 뜻'")
    if len(rows) > MAX_WORDS:
        raise VocabProblem(f"한 번에 {MAX_WORDS}개까지예요")
    with db.Tx(con):
        if lid is None:
            name = " ".join((name or "").split())[:40]
            if not name:
                raise VocabProblem("목록 이름을 적어 주세요 (예: 수능 필수 2000)")
            if con.execute("SELECT 1 FROM word_lists WHERE name = ?", (name,)).fetchone():
                raise VocabProblem(f"'{name}' 목록이 이미 있어요 — 그 목록 화면에서 더해 주세요")
            lid = db.new_id("wl_", 6)
            con.execute("INSERT INTO word_lists (id, name, created_at) VALUES (?, ?, ?)", (lid, name, db.now()))
        start = con.execute("SELECT COALESCE(MAX(ord), 0) FROM words WHERE list_id = ?", (lid,)).fetchone()[0]
        added = 0
        for i, r in enumerate(rows, 1):
            cur = con.execute("INSERT OR IGNORE INTO words (list_id, day, ord, word, meaning) VALUES (?, ?, ?, ?, ?)",
                              (lid, int(r.get("day") or 0), start + i, r["word"], r.get("meaning", "")))
            if cur.rowcount:
                added += 1
            elif r.get("meaning"):
                con.execute("UPDATE words SET meaning = ? WHERE list_id = ? AND word = ? AND meaning = ''",
                            (r["meaning"], lid, r["word"]))
    return lid, added


def words(con: sqlite3.Connection, lid: str, day: int | None = None, q: str = "") -> list[sqlite3.Row]:
    sql, args = "SELECT * FROM words WHERE list_id = ?", [lid]
    if day is not None:
        sql += " AND day = ?"
        args.append(day)
    if q:
        sql += " AND (word LIKE ? OR meaning LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    return con.execute(sql + " ORDER BY day, ord", args).fetchall()


def edit_word(con: sqlite3.Connection, wid: int, *, meaning: str, pos: str = "") -> None:
    con.execute("UPDATE words SET meaning = ?, pos = ? WHERE id = ?",
                (" ".join(meaning.split())[:120], " ".join(pos.split())[:10], wid))


def delete_list(con: sqlite3.Connection, lid: str) -> None:
    with db.Tx(con):
        ids = [r[0] for r in con.execute("SELECT id FROM words WHERE list_id = ?", (lid,))]
        con.executemany("DELETE FROM vocab_cards WHERE word_id = ?", [(i,) for i in ids])
        con.execute("DELETE FROM words WHERE list_id = ?", (lid,))
        con.execute("DELETE FROM vocab_plans WHERE list_id = ?", (lid,))
        con.execute("DELETE FROM word_lists WHERE id = ?", (lid,))


def export_csv(con: sqlite3.Connection, lid: str) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["day", "word", "meaning"])
    for r in words(con, lid):
        w.writerow([r["day"], r["word"], r["meaning"]])
    return out.getvalue()


# ---------------------------------------------------------------------------
# 지문 속 문장 찾기 — '실전 독해' 문맥 (Claude 없이, 올린 지문에서)
# ---------------------------------------------------------------------------
def forms(word: str) -> re.Pattern:
    """단어 → 흔한 활용형까지 찾는 정규식 (decide → decides · decided · deciding, carry → carried, stop → stopped)."""
    w = re.escape(word.lower())
    stems = {w}
    if word.endswith("e"):
        stems.add(re.escape(word[:-1].lower()))
    if word.endswith("y") and len(word) > 2:
        stems.add(re.escape(word[:-1].lower()) + "i")
    if len(word) >= 3 and re.fullmatch(r"[a-z]*[^aeiou][aeiou][bdgmnprt]", word.lower()):
        stems.add(w + re.escape(word[-1].lower()))
    alt = "|".join(sorted(stems, key=len, reverse=True))
    return re.compile(rf"\b(?:{alt})(?:s|es|d|ed|ing|er|est|ly)?\b" if " " not in word else rf"\b{w}\b", re.I)


def find_contexts(con: sqlite3.Connection, lid: str, only_missing: bool = True) -> int:
    """올린 지문(모의고사 · 교과서 · 자작)의 문장에서 단어가 나온 곳을 찾아 문맥으로 적는다 → 찾은 단어 수.
    짧고(8~35단어) 최근에 올린 지문의 문장을 먼저."""
    from . import library

    sents: list[tuple[str, str, str]] = []
    for row in library.passages(con):
        try:
            p = library.loaded(library.passage(con, row["id"])).passage
        except Exception:  # noqa: BLE001 — 읽히지 않는 지문은 건너뜀
            continue
        for en, ko in p.sents:
            plain = markup.plain(en)
            if 8 <= len(plain.split()) <= 35:
                sents.append((plain, markup.plain(ko), p.ref))
    found = 0
    with db.Tx(con):
        for w in words(con, lid):
            if only_missing and w["ctx_en"]:
                continue
            pat = forms(w["word"])
            hit = next((s for s in sents if pat.search(s[0])), None)
            if hit:
                con.execute("UPDATE words SET ctx_en = ?, ctx_ko = ?, ctx_src = ? WHERE id = ?", (*hit, w["id"]))
                found += 1
    return found


def highlight(sentence: str, word: str) -> list[tuple[str, bool]]:
    """문장 → [(조각, 그 단어인지)] — 화면에서 굵게 (템플릿이 이스케이프)."""
    m = forms(word).search(sentence or "")
    if not m:
        return [(sentence or "", False)]
    return [x for x in ((sentence[:m.start()], False), (m.group(0), True), (sentence[m.end():], False)) if x[0]]


# ---------------------------------------------------------------------------
# 학생 계획 · 오늘의 단어
# ---------------------------------------------------------------------------
def plan(con: sqlite3.Connection, sid: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM vocab_plans WHERE student_id = ?", (sid,)).fetchone()


def set_plan(con: sqlite3.Connection, sid: str, lid: str, daily_new: int, start_day: int, active: bool = True) -> None:
    if not get_list(con, lid):
        raise VocabProblem("단어 목록을 골라 주세요")
    daily_new = max(0, min(MAX_NEW, int(daily_new)))
    con.execute("INSERT INTO vocab_plans (student_id, list_id, daily_new, start_day, active, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(student_id) DO UPDATE SET list_id = excluded.list_id, "
                "daily_new = excluded.daily_new, start_day = excluded.start_day, active = excluded.active, "
                "updated_at = excluded.updated_at",
                (sid, lid, daily_new, max(0, int(start_day)), int(active), db.now()))


def _today() -> str:
    return db.today_kst()


def _day_row(con, sid: str, day: str) -> sqlite3.Row:
    con.execute("INSERT OR IGNORE INTO vocab_days (student_id, day) VALUES (?, ?)", (sid, day))
    return con.execute("SELECT * FROM vocab_days WHERE student_id = ? AND day = ?", (sid, day)).fetchone()


def _new_words(con, sid: str, pl, n: int) -> list[sqlite3.Row]:
    if n <= 0:
        return []
    return con.execute("SELECT w.* FROM words w WHERE w.list_id = ? AND w.day >= ? AND w.meaning != '' "
                       "AND NOT EXISTS (SELECT 1 FROM vocab_cards c WHERE c.student_id = ? AND c.word_id = w.id) "
                       "ORDER BY w.day, w.ord LIMIT ?", (pl["list_id"], pl["start_day"], sid, n)).fetchall()


def today(con: sqlite3.Connection, sid: str) -> dict:
    """오늘 남은 것 — {"plan", "due": 복습할 단어 수, "new": 오늘 더 볼 새 단어 수, "row": 오늘 기록}."""
    pl = plan(con, sid)
    if pl is None or not pl["active"]:
        return {"plan": pl, "due": 0, "new": 0, "row": None, "done": False}
    t = _today()
    row = _day_row(con, sid, t)
    due = con.execute("SELECT COUNT(*) FROM vocab_cards c JOIN words w ON w.id = c.word_id "
                      "WHERE c.student_id = ? AND c.due <= ? AND w.list_id = ?", (sid, t, pl["list_id"])).fetchone()[0]
    new = len(_new_words(con, sid, pl, max(0, pl["daily_new"] - row["new"])))
    return {"plan": pl, "due": due, "new": new, "row": row, "done": due == 0 and new == 0}


def next_card(con: sqlite3.Connection, sid: str, rng: random.Random | None = None) -> dict | None:
    """다음에 물을 단어 → 문제 dict (없으면 None = 오늘 끝). 복습(오래된 것부터) → 새 단어 순서.
    정답은 서버만 안다 — 화면에는 보기와 '문제 번호'(단어 ID)만."""
    rng = rng or random.Random()
    pl = plan(con, sid)
    if pl is None or not pl["active"]:
        return None
    t = _today()
    row = _day_row(con, sid, t)
    card = con.execute("SELECT w.*, c.box FROM vocab_cards c JOIN words w ON w.id = c.word_id "
                       "WHERE c.student_id = ? AND c.due <= ? AND w.list_id = ? AND w.meaning != '' "
                       "ORDER BY c.due, c.last_at LIMIT 1", (sid, t, pl["list_id"])).fetchone()
    is_new = False
    if card is None:
        fresh = _new_words(con, sid, pl, 1) if row["new"] < pl["daily_new"] else []
        if not fresh:
            if not row["done"] and row["answered"]:
                con.execute("UPDATE vocab_days SET done = 1 WHERE student_id = ? AND day = ?", (sid, t))
            return None
        card, is_new = fresh[0], True
    box = 0 if is_new else card["box"]
    mode = "ko" if box <= 2 else "en"            # ko: 영어 → 뜻 고르기, en: 뜻 → 영어 고르기
    pool = con.execute("SELECT id, word, meaning FROM words WHERE list_id = ? AND id != ? AND meaning != '' "
                       "ORDER BY ABS(day - ?), RANDOM() LIMIT 40", (pl["list_id"], card["id"], card["day"])).fetchall()
    others = [r for r in pool if r["meaning"] != card["meaning"] and r["word"] != card["word"]]
    rng.shuffle(others)
    opts = [card] + others[:3]
    rng.shuffle(opts)
    return {"wid": card["id"], "word": card["word"], "pos": card["pos"], "meaning": card["meaning"], "mode": mode,
            "new": is_new, "box": box, "options": [{"id": o["id"], "text": o["meaning"] if mode == "ko" else o["word"]}
                                                   for o in opts],
            "ctx": highlight(card["ctx_en"], card["word"]) if card["ctx_en"] else [],
            "ctx_src": card["ctx_src"], "ex": highlight(card["ex_en"], card["word"]) if card["ex_en"] else []}


def answer(con: sqlite3.Connection, sid: str, wid: int, picked: int) -> dict:
    """채점 · 상자 옮기기 → {"ok", "word", "meaning", "ctx_ko", "ex_ko", "box", "due"}. 이 학생의 목록 단어만."""
    pl = plan(con, sid)
    w = con.execute("SELECT * FROM words WHERE id = ?", (wid,)).fetchone()
    if pl is None or w is None or w["list_id"] != pl["list_id"]:
        raise VocabProblem("이 단어는 지금 목록에 없어요")
    t = _today()
    now = db.now()
    ok = int(picked) == int(wid)
    card = con.execute("SELECT * FROM vocab_cards WHERE student_id = ? AND word_id = ?", (sid, wid)).fetchone()
    with db.Tx(con):
        _day_row(con, sid, t)
        if card is None:
            box = 2 if ok else 1
            due = (dt.date.fromisoformat(t) + dt.timedelta(days=INTERVALS[box])).isoformat() if ok else t
            con.execute("INSERT INTO vocab_cards (student_id, word_id, box, due, right, wrong, first_at, last_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (sid, wid, box, due, int(ok), int(not ok), now, now))
            con.execute("UPDATE vocab_days SET new = new + 1 WHERE student_id = ? AND day = ?", (sid, t))
        else:
            if card["due"] > t:
                raise VocabProblem("오늘 물을 단어가 아니에요")
            box = min(card["box"] + 1, max(INTERVALS)) if ok else 1
            due = (dt.date.fromisoformat(t) + dt.timedelta(days=INTERVALS[box])).isoformat() if ok else t
            con.execute("UPDATE vocab_cards SET box = ?, due = ?, right = right + ?, wrong = wrong + ?, last_at = ? "
                        "WHERE student_id = ? AND word_id = ?", (box, due, int(ok), int(not ok), now, sid, wid))
        con.execute("UPDATE vocab_days SET answered = answered + 1, correct = correct + ? "
                    "WHERE student_id = ? AND day = ?", (int(ok), sid, t))
    return {"ok": ok, "word": w["word"], "pos": w["pos"], "meaning": w["meaning"], "box": box, "due": due,
            "ctx": highlight(w["ctx_en"], w["word"]) if w["ctx_en"] else [], "ctx_ko": w["ctx_ko"],
            "ctx_src": w["ctx_src"], "ex": highlight(w["ex_en"], w["word"]) if w["ex_en"] else [], "ex_ko": w["ex_ko"],
            "mastered": box >= MASTER}


# ---------------------------------------------------------------------------
# 선생님이 보는 숫자
# ---------------------------------------------------------------------------
def progress(con: sqlite3.Connection, sid: str) -> dict:
    pl = plan(con, sid)
    if pl is None:
        return {"plan": None}
    lid = pl["list_id"]
    total = con.execute("SELECT COUNT(*) FROM words WHERE list_id = ?", (lid,)).fetchone()[0]
    cards = con.execute("SELECT c.*, w.word, w.meaning FROM vocab_cards c JOIN words w ON w.id = c.word_id "
                        "WHERE c.student_id = ? AND w.list_id = ?", (sid, lid)).fetchall()
    mastered = sum(1 for c in cards if c["box"] >= MASTER)
    weak = sorted([c for c in cards if c["wrong"]], key=lambda c: (-c["wrong"], c["box"]))[:15]
    days = con.execute("SELECT * FROM vocab_days WHERE student_id = ? ORDER BY day DESC LIMIT 14", (sid,)).fetchall()
    streak = 0
    d = dt.date.fromisoformat(_today())
    done_days = {r["day"] for r in days if r["done"] or r["answered"]}
    while d.isoformat() in done_days:
        streak += 1
        d -= dt.timedelta(days=1)
    return {"plan": pl, "list": get_list(con, lid), "total": total, "seen": len(cards), "mastered": mastered,
            "learning": len(cards) - mastered, "weak": weak, "days": days, "streak": streak,
            "today": today(con, sid)}


def overview(con: sqlite3.Connection) -> dict[str, dict]:
    """홈 카드용 — 학생 ID → {"done": 오늘 끝냄, "answered": 오늘 푼 수, "mastered": 외운 수}."""
    t = _today()
    out: dict[str, dict] = {}
    for r in con.execute("SELECT p.student_id, d.done, d.answered FROM vocab_plans p LEFT JOIN vocab_days d "
                         "ON d.student_id = p.student_id AND d.day = ? WHERE p.active = 1", (t,)):
        out[r["student_id"]] = {"done": bool(r["done"]), "answered": r["answered"] or 0}
    return out


def test_words(con: sqlite3.Connection, sid: str, n: int = 30) -> list[sqlite3.Row]:
    """종이 단어 시험 — 많이 틀린 것 → 상자가 낮은 것 → 최근 본 것 순서로 n개."""
    return con.execute("SELECT w.*, c.box, c.wrong FROM vocab_cards c JOIN words w ON w.id = c.word_id "
                       "WHERE c.student_id = ? ORDER BY c.wrong DESC, c.box, c.last_at DESC LIMIT ?",
                       (sid, max(5, min(100, n)))).fetchall()


# ---------------------------------------------------------------------------
# 단어 시험 (2.0.0.dev59, 선생님 2026-12-15: 만들기 → 단어 시험은 워드마스터 수능 2000으로 고정, DAY만 고른다)
# 목록 글은 선생님 서버에만 (저장소에 넣지 않는다) — 여기서는 이름으로 찾기만.
# ---------------------------------------------------------------------------
WORDMASTER = "워드마스터 수능 2000"


def wordmaster(con: sqlite3.Connection) -> sqlite3.Row | None:
    """단어 시험의 출처 목록 — 이름이 정확히 같으면 그것, 아니면 '워드마스터'가 들어간 가장 오래된 목록."""
    row = con.execute("SELECT * FROM word_lists WHERE name = ? ORDER BY created_at LIMIT 1", (WORDMASTER,)).fetchone()
    return row or con.execute("SELECT * FROM word_lists WHERE name LIKE ? ORDER BY created_at LIMIT 1",
                              ("%워드마스터%",)).fetchone()


def day_counts(con: sqlite3.Connection, lid: str) -> list[tuple[int, int]]:
    return [(r[0], r[1]) for r in con.execute("SELECT day, COUNT(*) FROM words WHERE list_id = ? AND day > 0 "
                                              "GROUP BY day ORDER BY day", (lid,))]


def day_words(con: sqlite3.Connection, lid: str, d1: int, d2: int) -> list[tuple[int, str]]:
    rows = con.execute("SELECT day, word FROM words WHERE list_id = ? AND day BETWEEN ? AND ? ORDER BY day, ord",
                       (lid, d1, d2))
    return [(r["day"], r["word"]) for r in rows]


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def fill_meanings(con: sqlite3.Connection, lid: str, model: str, progress, client=None) -> dict:
    """문맥 찾기(지문) → 뜻이 빈 단어 · 문맥도 예문도 없는 단어만 Claude로 채운다 (선생님이 적은 뜻은 덮지 않음)."""
    from ..ai import claude as C
    from ..ai import words as AW
    from . import imports

    progress("올린 지문에서 문맥 문장을 찾는 중")
    found = find_contexts(con, lid)
    todo = [{"id": w["id"], "word": w["word"], "need_ex": not w["ctx_en"] and not w["ex_en"]}
            for w in words(con, lid) if not w["meaning"] or (not w["ctx_en"] and not w["ex_en"])]
    if not todo:
        return {"contexts": found, "filled": 0, "usd": 0.0}
    if imports.month_usd(con) >= imports.monthly_cap():
        raise RuntimeError(f"이번 달 상한(${imports.monthly_cap():.0f})에 닿았어요")
    client = client or C.AIClient()
    got, usage, usd = AW.fill(client, model, todo, progress)
    imports.add_month(con, usage, usd, calls=(len(todo) + AW.BATCH - 1) // AW.BATCH)
    n = 0
    with db.Tx(con):
        for wid, v in got.items():
            cur = con.execute("SELECT meaning, pos, ex_en FROM words WHERE id = ?", (wid,)).fetchone()
            con.execute("UPDATE words SET meaning = ?, pos = ?, ex_en = ?, ex_ko = ? WHERE id = ?",
                        (cur["meaning"] or v["meaning"], cur["pos"] or v["pos"], cur["ex_en"] or v["ex_en"],
                         v["ex_ko"] if not cur["ex_en"] else
                         con.execute("SELECT ex_ko FROM words WHERE id = ?", (wid,)).fetchone()[0], wid))
            n += 1
    return {"contexts": found, "filled": n, "usd": usd}
