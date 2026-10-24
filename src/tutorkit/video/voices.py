"""목소리 설정 — 쓰는 엔진 · 해설(내레이션) 목소리 · 인물별 목소리 · 말 빠르기 · 발음 사전.

    data/voices.json   (선생님 PC의 설정 파일 — 비밀값이 없어 저장소에 들어가도 된다. API 키는 환경 변수로만)

    {
      "engine": "supertonic",                     # supertonic (무료, PC 안) | elevenlabs (유료, ElevenLabs v4)
      "en_speed": 1.0,
      "pause": 0.25,
      "lexicon": [{"from": "Mr.", "to": "Mister"}],
      "supertonic": {"narrator": {"voice": "M4", "speed": 1.0},
                     "looks": {"girl": {"voices": ["F2", "F3"], "speed": 1.0}, ...}},
      "elevenlabs": {"model": "eleven_v4", "narrator": {"voice": "목소리 ID", "speed": 1.0},
                     "looks": {...}, "names": {"목소리 ID": "이름"}}
    }

- 해설: 지문 해설 · 보충 · 내용 애니메이션의 내레이션(한국어 + 영어 구절)을 읽는 목소리.
- 인물: 이야기 장면의 대사(대사 비트, Beat.speaker)를 읽는 목소리. 스토리보드 cast의 voice가 있으면 그것,
  없으면 look(boy · girl · man · woman · grandpa · grandma)의 목록에서 — 한 이야기에서 같은 look의 인물이
  여럿 말하면 목록의 다음 목소리로 (서로 다르게 들리게). 해설 목소리와도 겹치지 않게 고른다.
- 목소리 이름은 엔진마다 다르다: Supertonic은 M1~M5 · F1~F5, ElevenLabs는 내 계정의 목소리 ID
  (`tutorkit voice list`로 보고 `tutorkit voice set`이 이름을 ID로 바꿔 적는다 — names는 보여 주기용).
- en_speed: 영어 부분만 빠르기 배수 (0.9 = 10% 느리게 — 학생이 영어를 알아듣기 쉽게).
- pause: 문장(비트) 사이에 더하는 쉬는 시간(초) — 0.10 짧게 · 0.25 보통(기본) · 0.55 길게 (2.0.0.dev17까지의 간격).
  이미 만든 소리는 그대로 두고 이어 붙이는 간격만 바뀌므로 다시 만들어도 목소리 요금이 들지 않는다.
- lexicon(발음 사전): 모든 대본 · 모든 엔진에 적용 — 어색하게 읽는 말을 한 번만 고치면 된다.
  비트 하나만 고칠 때는 대본 JSON의 그 비트에 spoken (speech.py).
- Supertonic 기본 목소리는 서로 다르게 나눠 둔 것일 뿐, 들어 보고 고른 것이 아니다
  → `tutorkit voice audition`으로 견본을 듣고 `tutorkit voice set`으로 고른다.
- 2.0.0.dev6의 파일(맨 위에 narrator · looks)은 supertonic 설정으로 읽는다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

LOOKS = ("boy", "girl", "man", "woman", "grandpa", "grandma")
LOOK_KO = {"boy": "남학생", "girl": "여학생", "man": "남자 어른", "woman": "여자 어른",
           "grandpa": "할아버지", "grandma": "할머니"}
ENGINES = ("supertonic", "elevenlabs")
ENGINE_KO = {"supertonic": "Supertonic (무료 · PC 안)", "elevenlabs": "ElevenLabs (유료 · 인터넷)"}
SUPERTONIC_VOICES = ("M1", "M2", "M3", "M4", "M5", "F1", "F2", "F3", "F4", "F5")
ELEVENLABS_MODELS = ("eleven_v4", "eleven_v4_turbo", "eleven_v3", "eleven_multilingual_v2", "eleven_flash_v2_5")
SPEED_MIN, SPEED_MAX = 0.7, 1.5
PAUSE_MIN, PAUSE_MAX = 0.0, 1.5
PAUSE_SHORT, PAUSE_DEFAULT, PAUSE_LONG = 0.10, 0.25, 0.55         # 길게 = 2.0.0.dev17까지의 간격
PAUSE_CHOICES = ((PAUSE_SHORT, "짧게"), (PAUSE_DEFAULT, "보통"), (PAUSE_LONG, "길게"))   # 화면 · 명령의 고르기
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
    # Supertonic: 서로 다르게 들리도록 나눠 둔 시작값 (해설 M4와 겹치지 않게) — 들어 보고 `voice set`으로 바꾼다
    return {"boy": LookVoices(voices=["M2", "M3"]), "girl": LookVoices(voices=["F2", "F3"]),
            "man": LookVoices(voices=["M1", "M5"]), "woman": LookVoices(voices=["F1", "F4"]),
            "grandpa": LookVoices(voices=["M5", "M1"], speed=0.9),
            "grandma": LookVoices(voices=["F5", "F4"], speed=0.9)}


class EngineVoices(_M):
    """엔진 하나의 목소리 배정 — 해설 + look별 목록 (+ ElevenLabs: 모델 · 목소리 ID → 이름)."""

    model: str = ""
    narrator: Role | None = None
    looks: dict[str, LookVoices] = Field(default_factory=dict)
    names: dict[str, str] = Field(default_factory=dict)

    def label(self, voice: str) -> str:
        """보여 줄 이름 (ElevenLabs는 ID 대신 이름)."""
        return self.names.get(voice, voice)


def _supertonic() -> EngineVoices:
    return EngineVoices(narrator=Role(voice="M4"), looks=_default_looks())


def _elevenlabs() -> EngineVoices:
    return EngineVoices(model="eleven_v4")


class VoiceSettings(_M):
    engine: Literal["supertonic", "elevenlabs"] = "supertonic"
    en_speed: float = Field(default=1.0, ge=0.7, le=1.3)
    pause: float = Field(default=PAUSE_DEFAULT, ge=PAUSE_MIN, le=PAUSE_MAX)
    lexicon: list[LexEntry] = Field(default_factory=list)
    supertonic: EngineVoices = Field(default_factory=_supertonic)
    elevenlabs: EngineVoices = Field(default_factory=_elevenlabs)

    def of(self, engine: str | None = None) -> EngineVoices:
        return self.elevenlabs if (engine or self.engine) == "elevenlabs" else self.supertonic

    def narrator(self, engine: str | None = None) -> Role | None:
        return self.of(engine).narrator

    def look(self, name: str, engine: str | None = None) -> LookVoices | None:
        """look의 목소리 목록 (Supertonic은 설정에 없으면 기본값, ElevenLabs는 정하지 않았으면 None)."""
        ev = self.of(engine)
        if name in ev.looks:
            return ev.looks[name]
        if (engine or self.engine) == "supertonic":
            return _default_looks().get(name)
        return None

    def lex(self) -> list[tuple[str, str]]:
        return [(e.from_, e.to) for e in self.lexicon]

    def with_engine(self, engine: str, ev: EngineVoices) -> VoiceSettings:
        return self.model_copy(update={"elevenlabs" if engine == "elevenlabs" else "supertonic": ev})


def settings_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / FILE


def _upgrade(data: dict) -> dict:
    """2.0.0.dev6 형식(맨 위 narrator · looks = Supertonic) → 엔진별 형식."""
    if isinstance(data, dict) and ("narrator" in data or "looks" in data):
        data = dict(data)
        sup = dict(data.get("supertonic") or {})
        if "narrator" in data:
            sup.setdefault("narrator", data.pop("narrator"))
        if "looks" in data:
            sup.setdefault("looks", data.pop("looks"))
        data["supertonic"] = sup
    return data


def load_settings(data_dir: str | Path | None) -> VoiceSettings:
    """data/voices.json → 설정 (없으면 기본값). 파일이 잘못됐으면 ValueError (어디가 틀렸는지)."""
    if data_dir is None:
        return VoiceSettings()
    path = settings_path(data_dir)
    if not path.exists():
        return VoiceSettings()
    try:
        data = _upgrade(json.loads(path.read_text(encoding="utf-8")))
        vs = VoiceSettings.model_validate(data)
    except (OSError, ValueError, ValidationError) as e:
        raise ValueError(f"목소리 설정 파일을 읽지 못했습니다 ({path}): {e}") from e
    sup = vs.supertonic
    if sup.narrator is None:
        sup = sup.model_copy(update={"narrator": Role(voice="M4")})
    sup = sup.model_copy(update={"looks": {**_default_looks(), **sup.looks}})   # 일부 look만 적었으면 나머지는 기본값
    el = vs.elevenlabs if vs.elevenlabs.model else vs.elevenlabs.model_copy(update={"model": "eleven_v4"})
    return vs.model_copy(update={"supertonic": sup, "elevenlabs": el})


def save_settings(data_dir: str | Path, vs: VoiceSettings) -> Path:
    path = settings_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(vs.model_dump(mode="json", by_alias=True, exclude_none=True), ensure_ascii=False,
                               indent=1) + "\n", encoding="utf-8")
    return path


def cast_plan(script, vs: VoiceSettings, engine: str | None = None) -> dict[str, dict]:
    """대본의 대사 인물 → {voice, speed, name, look, fallback}. 말하는 순서대로 고르고, 같은 목소리가 겹치지 않게.

    cast에 voice를 직접 적은 인물을 먼저 자리 잡고, 나머지는 look 목록에서 아직 안 쓴 목소리를 고른다
    (목록을 다 썼으면 첫 목소리를 다시 쓴다). 해설 목소리도 '쓴 것'으로 쳐서 되도록 피한다.
    look의 목소리를 아직 정하지 않았으면(ElevenLabs) 해설 목소리로 읽고 fallback=True로 알린다.
    cast의 voice는 그 엔진의 목소리 이름일 때만 쓴다 (Supertonic의 F3을 ElevenLabs에 보내지 않게).
    """
    engine = engine or vs.engine
    ev = vs.of(engine)
    narrator = ev.narrator.voice if ev.narrator else ""
    cast: dict[str, dict] = {}
    speakers: list[str] = []
    for sc in script.scenes:
        if sc.shot:
            cast.update(sc.shot.get("cast", {}))
        for b in sc.beats:
            if b.speaker and b.speaker not in speakers:
                speakers.append(b.speaker)

    def own(v: str) -> bool:          # 이 엔진의 목소리 이름인지
        return bool(v) and ((v in SUPERTONIC_VOICES) == (engine == "supertonic"))

    used = {narrator}
    plan: dict[str, dict] = {}
    for sid in speakers:                          # 1) 직접 고른 목소리
        v = cast.get(sid, {}).get("voice", "")
        if own(v):
            used.add(v)
    for sid in speakers:                          # 2) look에 맞춰 자동
        c = cast.get(sid, {})
        look = c.get("look", "boy")
        lv = vs.look(look, engine)
        fallback = False
        if own(c.get("voice", "")):
            voice = c["voice"]
        elif lv:
            voice = next((v for v in lv.voices if v not in used), lv.voices[0])
        else:
            voice, fallback = narrator, True
        used.add(voice)
        speed = float(c.get("speed") or (lv.speed if lv else 1.0))
        plan[sid] = {"voice": voice, "speed": speed, "name": c.get("name") or sid, "look": look,
                     "fallback": fallback}
    return plan


def parse_pause(value) -> float:
    """'짧게' · '보통' · '길게' 또는 초 단위 숫자(0~1.5) → 쉬는 시간(초). 모르는 값이면 ValueError."""
    names = {n: v for v, n in PAUSE_CHOICES}
    if isinstance(value, str) and value.strip() in names:
        return names[value.strip()]
    try:
        x = float(value)
    except (TypeError, ValueError) as e:
        raise ValueError("쉬는 시간은 짧게 · 보통 · 길게 중에서 골라 주세요") from e
    if not PAUSE_MIN <= x <= PAUSE_MAX:
        raise ValueError(f"쉬는 시간은 {PAUSE_MIN:g}~{PAUSE_MAX:g}초 사이로 해 주세요")
    return round(x, 3)


def pause_label(pause: float) -> str:
    """'보통 (0.25초)' — 고르는 값이면 이름과 함께, 아니면 숫자만."""
    name = next((n for v, n in PAUSE_CHOICES if abs(v - pause) < 1e-6), "")
    return f"{name} ({pause:g}초)" if name else f"{pause:g}초"


def describe(vs: VoiceSettings) -> list[str]:
    """`tutorkit voice show`의 줄들 — 쓰는 엔진의 배정 + 공통 설정."""
    ev = vs.of()
    out = [f"엔진: {ENGINE_KO[vs.engine]}" + (f" · 모델 {ev.model}" if vs.engine == "elevenlabs" else "")]
    if ev.narrator:
        out.append(f"해설: {ev.label(ev.narrator.voice)} (빠르기 {ev.narrator.speed:g})")
    else:
        out.append("해설: (아직 안 정함) — tutorkit voice list → tutorkit voice set narrator 이름")
    for look in LOOKS:
        lv = vs.look(look)
        if lv:
            out.append(f"{LOOK_KO[look]}({look}): {', '.join(ev.label(v) for v in lv.voices)} (빠르기 {lv.speed:g})")
        else:
            out.append(f"{LOOK_KO[look]}({look}): (아직 안 정함 — 해설 목소리로 읽음)")
    out.append(f"영어 부분 빠르기: × {vs.en_speed:g}")
    out.append(f"문장 사이 쉬는 시간: {pause_label(vs.pause)}")
    if vs.lexicon:
        out.append("발음 사전: " + " · ".join(f"{e.from_} → {e.to}" for e in vs.lexicon))
    else:
        out.append("발음 사전: (비어 있음) — tutorkit voice fix \"어색한 말\" \"읽을 말\"")
    return out
