"""목소리 설정 — 해설(내레이션) 목소리 · 인물별 목소리 · 말 빠르기 · 발음 사전.

    data/voices.json   (선생님 PC의 설정 파일 — 비밀값이 없어 저장소에 들어가도 된다)

    {
      "narrator": {"voice": "M4", "speed": 1.0},
      "looks": {"girl": {"voices": ["F2", "F3"], "speed": 1.0}, ...},
      "en_speed": 1.0,
      "lexicon": [{"from": "Mr.", "to": "Mister"}]
    }

- 해설: 지문 해설 · 보충 · 내용 애니메이션의 내레이션(한국어 + 영어 구절)을 읽는 목소리.
- 인물: 이야기 장면의 대사(대사 비트, Beat.speaker)를 읽는 목소리. 스토리보드 cast의 voice가 있으면 그것,
  없으면 look(boy · girl · man · woman · grandpa · grandma)의 목록에서 — 한 이야기에서 같은 look의 인물이
  여럿 말하면 목록의 다음 목소리로 (서로 다르게 들리게). 해설 목소리와도 겹치지 않게 고른다.
- en_speed: 영어 부분만 빠르기 배수 (0.9 = 10% 느리게 — 학생이 영어를 알아듣기 쉽게).
- lexicon(발음 사전): 모든 대본에 적용 — 어색하게 읽는 말을 한 번만 고치면 된다.
  비트 하나만 고칠 때는 대본 JSON의 그 비트에 spoken (speech.py).
- 기본 목소리는 서로 다르게 나눠 둔 것일 뿐, 들어 보고 고른 것이 아니다
  → `tutorkit voice audition`으로 견본을 듣고 `tutorkit voice set`으로 고른다.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

LOOKS = ("boy", "girl", "man", "woman", "grandpa", "grandma")
LOOK_KO = {"boy": "남학생", "girl": "여학생", "man": "남자 어른", "woman": "여자 어른",
           "grandpa": "할아버지", "grandma": "할머니"}
SUPERTONIC_VOICES = ("M1", "M2", "M3", "M4", "M5", "F1", "F2", "F3", "F4", "F5")
SPEED_MIN, SPEED_MAX = 0.7, 1.5
FILE = "voices.json"


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Role(_M):
    voice: str = Field(min_length=1)
    speed: float = Field(default=1.0, ge=SPEED_MIN, le=SPEED_MAX)


class LookVoices(_M):
    voices: list[str] = Field(min_length=1)
    speed: float = Field(default=1.0, ge=SPEED_MIN, le=SPEED_MAX)


class LexEntry(_M):
    from_: str = Field(alias="from", min_length=1)
    to: str


def _default_looks() -> dict[str, LookVoices]:
    # 서로 다르게 들리도록 나눠 둔 시작값 (해설 M4와 겹치지 않게) — 들어 보고 `tutorkit voice set`으로 바꾼다
    return {"boy": LookVoices(voices=["M2", "M3"]), "girl": LookVoices(voices=["F2", "F3"]),
            "man": LookVoices(voices=["M1", "M5"]), "woman": LookVoices(voices=["F1", "F4"]),
            "grandpa": LookVoices(voices=["M5", "M1"], speed=0.9),
            "grandma": LookVoices(voices=["F5", "F4"], speed=0.9)}


class VoiceSettings(_M):
    engine: str = "supertonic"
    narrator: Role = Field(default_factory=lambda: Role(voice="M4"))
    looks: dict[str, LookVoices] = Field(default_factory=_default_looks)
    en_speed: float = Field(default=1.0, ge=0.7, le=1.3)
    lexicon: list[LexEntry] = Field(default_factory=list)

    def look(self, name: str) -> LookVoices:
        """look의 목소리 목록 (설정에 없으면 기본값, 그래도 없으면 해설 목소리)."""
        return self.looks.get(name) or _default_looks().get(name) or LookVoices(voices=[self.narrator.voice])

    def lex(self) -> list[tuple[str, str]]:
        return [(e.from_, e.to) for e in self.lexicon]


def settings_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / FILE


def load_settings(data_dir: str | Path | None) -> VoiceSettings:
    """data/voices.json → 설정 (없으면 기본값). 파일이 잘못됐으면 ValueError (어디가 틀렸는지)."""
    if data_dir is None:
        return VoiceSettings()
    path = settings_path(data_dir)
    if not path.exists():
        return VoiceSettings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        vs = VoiceSettings.model_validate(data)
    except (OSError, ValueError, ValidationError) as e:
        raise ValueError(f"목소리 설정 파일을 읽지 못했습니다 ({path}): {e}") from e
    # 파일에 일부 look만 적었으면 나머지는 기본값으로
    looks = {**_default_looks(), **vs.looks}
    return vs.model_copy(update={"looks": looks})


def save_settings(data_dir: str | Path, vs: VoiceSettings) -> Path:
    path = settings_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(vs.model_dump(mode="json", by_alias=True), ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8")
    return path


def cast_plan(script, vs: VoiceSettings) -> dict[str, dict]:
    """대본의 대사 인물 → {voice, speed, name, look}. 말하는 순서대로 고르고, 같은 목소리가 겹치지 않게.

    cast에 voice를 직접 적은 인물을 먼저 자리 잡고, 나머지는 look 목록에서 아직 안 쓴 목소리를 고른다
    (목록을 다 썼으면 첫 목소리를 다시 쓴다). 해설 목소리도 '쓴 것'으로 쳐서 되도록 피한다.
    """
    cast: dict[str, dict] = {}
    speakers: list[str] = []
    for sc in script.scenes:
        if sc.shot:
            cast.update(sc.shot.get("cast", {}))
        for b in sc.beats:
            if b.speaker and b.speaker not in speakers:
                speakers.append(b.speaker)
    used = {vs.narrator.voice}
    plan: dict[str, dict] = {}
    for sid in speakers:                          # 1) 직접 고른 목소리
        c = cast.get(sid, {})
        if c.get("voice"):
            used.add(c["voice"])
    for sid in speakers:                          # 2) look에 맞춰 자동
        c = cast.get(sid, {})
        look = c.get("look", "boy")
        lv = vs.look(look)
        voice = c.get("voice") or next((v for v in lv.voices if v not in used), lv.voices[0])
        used.add(voice)
        plan[sid] = {"voice": voice, "speed": float(c.get("speed") or lv.speed), "name": c.get("name") or sid,
                     "look": look}
    return plan


def describe(vs: VoiceSettings) -> list[str]:
    """`tutorkit voice show`의 줄들."""
    out = [f"해설: {vs.narrator.voice} (빠르기 {vs.narrator.speed:g})"]
    for look in LOOKS:
        lv = vs.look(look)
        out.append(f"{LOOK_KO[look]}({look}): {', '.join(lv.voices)} (빠르기 {lv.speed:g})")
    out.append(f"영어 부분 빠르기: × {vs.en_speed:g}")
    if vs.lexicon:
        out.append("발음 사전: " + " · ".join(f"{e.from_} → {e.to}" for e in vs.lexicon))
    else:
        out.append("발음 사전: (비어 있음) — tutorkit voice fix \"어색한 말\" \"읽을 말\"")
    return out
