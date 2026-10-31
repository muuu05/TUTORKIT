"""데이터 읽기·쓰기 — 지문 JSON/YAML 로드, v1 → v2 변환, 정돈된 JSON 저장."""

from __future__ import annotations

import glob
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from . import markup
from .model import SCHEMA_ID, Passage


class DataError(Exception):
    """데이터 파일을 읽을 수 없음 (형식 오류 목록을 담는다)."""

    def __init__(self, problems: list[str]):
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass
class Loaded:
    passage: Passage
    path: Path
    legacy_html: int = 0          # v1 HTML 표기를 자동 변환한 개수
    legacy_fields: list[str] = field(default_factory=list)


def _read_raw(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in (".yaml", ".yml"):
        import yaml

        return yaml.safe_load(text)
    return json.loads(text)


def _upgrade(raw, where: str, fields: list[str]):
    """문자열 안의 v1 HTML 표기를 v2 마크업으로 (재귀)."""
    if isinstance(raw, str):
        new, k = markup.upgrade_legacy_html(raw)
        if k:
            fields.append(where)
        return new, k
    if isinstance(raw, list):
        out, total = [], 0
        for i, x in enumerate(raw):
            y, k = _upgrade(x, f"{where}[{i}]", fields)
            out.append(y)
            total += k
        return out, total
    if isinstance(raw, dict):
        out, total = {}, 0
        for key, x in raw.items():
            y, k = _upgrade(x, f"{where}.{key}" if where else key, fields)
            out[key] = y
            total += k
        return out, total
    return raw, 0


def _friendly(e: ValidationError) -> list[str]:
    msgs = []
    for err in e.errors():
        loc = ".".join(str(x) for x in err["loc"])
        msgs.append(f"{loc}: {err['msg']}")
    return msgs


def load_passage(path: str | os.PathLike) -> Loaded:
    p = Path(path)
    try:
        raw = _read_raw(p)
    except (json.JSONDecodeError, OSError) as e:
        raise DataError([f"{p.name}: 읽기 실패 — {e}"]) from e
    return parse_passage(raw, p)


def parse_passage(raw, path: str | os.PathLike) -> Loaded:
    """이미 읽은 지문(dict) → Loaded. path는 이름 · 오류 표시에만 (서버에 올린 지문은 파일이 없다)."""
    p = Path(path)
    if not isinstance(raw, dict):
        raise DataError([f"{p.name}: 최상위가 객체({{}})가 아님"])
    fields: list[str] = []
    upgraded, n = _upgrade(raw, "", fields)
    try:
        passage = Passage.model_validate(upgraded)
    except ValidationError as e:
        raise DataError([f"{p.name}: {m}" for m in _friendly(e)]) from e
    return Loaded(passage, p, n, fields)


def parse_passage_text(text: str, name: str) -> Loaded:
    """지문 JSON 글 → Loaded (폰에서 올린 파일 · 붙여 넣은 글)."""
    try:
        raw = json.loads(text.lstrip("\ufeff"))
    except json.JSONDecodeError as e:
        raise DataError([f"{name}: JSON을 읽지 못함 — {e.msg} ({e.lineno}번째 줄 {e.colno}번째 글자)"]) from e
    return parse_passage(raw, Path(f"{name}.json"))


def expand(paths: list[str]) -> list[Path]:
    """파일·폴더·glob을 받아 지문 파일 목록으로 (파일명 순)."""
    out: list[Path] = []
    for item in paths:
        p = Path(item)
        if p.is_dir():
            out += sorted(x for x in p.iterdir() if x.suffix.lower() in (".json", ".yaml", ".yml"))
        elif any(ch in item for ch in "*?["):
            out += sorted(Path(x) for x in glob.glob(item))
        elif p.exists():
            out.append(p)
        else:
            raise DataError([f"{item}: 파일이나 폴더가 없음"])
    return out


def load_passages(paths: list[str]) -> list[Loaded]:
    loaded, problems = [], []
    for p in expand(paths):
        try:
            loaded.append(load_passage(p))
        except DataError as e:
            problems += e.problems
    if problems:
        raise DataError(problems)
    if not loaded:
        raise DataError(["읽을 지문 파일이 없음"])
    from .ordering import sort_passages

    return sort_passages(loaded, key=lambda L: L.passage)       # 만드는 자료는 늘 낮은 번호부터 (2026-10-31 선생님)


# ---------------------------------------------------------------------------
# 저장 — 문장 쌍은 한 줄에, 객체는 키마다 한 줄에 (git diff가 읽기 좋게)
# ---------------------------------------------------------------------------
_PAIR_PARENTS = {"sents", "flow"}
_INLINE = {"sumline", "split", "para", "keys", "rules_ignore"}


def _fmt(v, indent: int = 0, key: str | None = None, parent: str | None = None) -> str:
    pad = " " * indent
    if isinstance(v, dict):
        if not v:
            return "{}"
        items = [f"{pad} {json.dumps(k, ensure_ascii=False)}: {_fmt(x, indent + 1, k)}" for k, x in v.items()]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    if isinstance(v, (list, tuple)):
        if not v:
            return "[]"
        scalars = all(not isinstance(x, (dict, list, tuple)) for x in v)
        short = len(json.dumps(list(v), ensure_ascii=False)) <= 96
        if scalars and (parent in _PAIR_PARENTS or key in _INLINE or short):
            return json.dumps(list(v), ensure_ascii=False)
        items = [pad + " " + _fmt(x, indent + 1, parent=key) for x in v]
        return "[\n" + ",\n".join(items) + "\n" + pad + "]"
    return json.dumps(v, ensure_ascii=False)


_ANIM_ORDER = {
    "panel": ("type", "s", "title"),
    "ask": ("kind", "after", "q", "options", "answer", "why"),
    "shot": ("s", "title", "place", "actors"),
    "actor": ("id", "at", "face", "to", "change", "act", "say"),
}


def _ordered(d: dict, first: tuple[str, ...], last: tuple[str, ...] = ()) -> dict:
    head = {k: d[k] for k in first if k in d}
    tail = {k: d[k] for k in last if k in d}
    return {**head, **{k: v for k, v in d.items() if k not in head and k not in tail}, **tail}


def _order_anim(anim: dict) -> dict:
    """스토리보드를 사람이 읽기 좋은 순서로 (type · 범위 · 제목 → 내용 → steps · ask)."""
    def ask(a):
        return _ordered(a, _ANIM_ORDER["ask"]) if isinstance(a, dict) else a

    panels = [_ordered({**p, **({"ask": ask(p["ask"])} if "ask" in p else {})}, _ANIM_ORDER["panel"], ("steps", "ask"))
              for p in anim.get("panels", [])]
    shots = [_ordered({**sh, "actors": [_ordered(a, _ANIM_ORDER["actor"]) for a in sh.get("actors", [])],
                       **({"ask": ask(sh["ask"])} if "ask" in sh else {})}, _ANIM_ORDER["shot"], ("ask",))
             for sh in anim.get("shots", [])]
    out = {**anim}
    if panels:
        out["panels"] = panels
    if shots:
        out["shots"] = shots
    if "final" in out:
        out["final"] = ask(out["final"])
    return out


def dump_passage(passage: Passage) -> str:
    data = passage.model_dump(by_alias=True, exclude_defaults=True, mode="json")
    data = {"schema": SCHEMA_ID, **{k: v for k, v in data.items() if k != "schema"}}
    if "anim" in data:
        data["anim"] = _order_anim(data["anim"])
    return _fmt(data) + "\n"


def save_passage(passage: Passage, path: str | os.PathLike) -> None:
    Path(path).write_text(dump_passage(passage), encoding="utf-8")


# ---------------------------------------------------------------------------
# 기출 원문 (extract 결과) — 원문 대조 규칙 S201용
# ---------------------------------------------------------------------------
def load_sources(patterns: list[str] | None) -> dict[str, str]:
    """{"2022.11 고1|21": 원문 텍스트, "2022.11 고1|21|ko": 해설지 [해석]} — 묶음 지문(41_passage)은 해당 번호 원문
    앞에 붙인다. [해석]이 있으면 해석 대조(S202)에도 쓴다."""
    src: dict[str, str] = {}
    for pat in patterns or []:
        for f in sorted(glob.glob(pat)):
            raw = json.loads(Path(f).read_text(encoding="utf-8"))
            short = raw.get("exam_short", "")
            for k, v in raw.get("questions", {}).items():
                base = k.replace("_passage", "")
                key = f"{short}|{base}"
                src[key] = (v + "\n" + src.get(key, "")) if k.endswith("_passage") else (src.get(key, "") + "\n" + v)
            for k, v in (raw.get("translations") or {}).items():
                if v:
                    src[f"{short}|{k}|ko"] = v
    return {k: v.strip() for k, v in src.items()}
