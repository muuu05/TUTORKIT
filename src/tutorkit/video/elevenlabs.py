"""ElevenLabs 목소리 — 유료 합성 목소리 (Eleven v4: 2026-09 Artificial Analysis Speech Arena 블라인드 청취 1·2위권).

    tutorkit voice key                       # 키를 입력 칸에 붙여 넣기 → 확인 후 환경 변수에 (저장소 · 대본 · 채팅 X)
    tutorkit voice engine elevenlabs         # data/voices.json의 engine (되돌리기: voice engine supertonic)
    tutorkit voice list                      # 내 계정의 목소리 (사이트의 Voice Library에서 한국어 목소리를 추가)
    tutorkit voice set narrator "이름"        # 해설 · 인물 목소리 고르기 → tutorkit voice audition
    tutorkit voice popular [--apply]         # Voice Library에서 가장 많은 사람이 추가한 목소리로 역할별 고르기

- 모델은 설정 elevenlabs.model (기본 eleven_v4, 반값은 eleven_v4_turbo). 비트 하나 = 요청 하나:
  한국어 · 영어를 나누지 않고 한 번에 보낸다 (다국어 모델이라 섞인 문장을 한 목소리로 이어 읽는다).
  숫자 · 기호 · 줄임말 · 발음 사전은 speech.py가 읽는 말로 바꿔서 보낸다.
- 대사 말투(Beat.tone, 예: whispers)는 v3 · v4에서 오디오 태그 `[whispers]`로 앞에 붙인다.
- 빠르기는 ElevenLabs가 받는 0.7~1.2로 맞춘다 (역할 빠르기 × 영어만이면 en_speed).
- 받은 소리는 `_api/키.mp3`에 두고, 같은 글 · 목소리 · 설정이면 다시 요청하지 않는다 (요금이 다시 나가지 않게).
  다듬기(무음 자르기 · 음량)는 Supertonic과 같고, 비트 파일은 `03-02.wav`.
- 한 번 실행에 새로 보낼 글자 수 상한: 환경 변수 TUTORKIT_TTS_MAX_CHARS (기본 30000 ≈ 수업 페이지 12편).
- 보낸 글(지문 · 해석)은 ElevenLabs 계정의 생성 기록에 남는다 (기록을 끄는 기능은 엔터프라이즈 전용).
  학생 별칭 · 기록은 보내지 않는다.
- 요금제: 무료 요금제로 만든 소리는 상업적으로 쓸 수 없고, 나중에 유료로 바꿔도 그때 만든 소리는 그대로 상업적 이용 불가
  (ElevenLabs 도움말 "Content created outside of a paid subscription (before or after) cannot be used
  commercially"). 그래서 받은 소리 파일 이름에 그때 요금제(paid · free · unknown)를 붙이고, 지금 유료면 무료 · 모름 때
  받은 소리는 다시 받는다. 요금제는 GET /v1/user/subscription(크레딧 들지 않음)으로, 필요할 때만 실행마다 한 번 묻는다.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .speech import segments
from .voice import Voice
from .voices import VoiceSettings, cast_plan

API = "https://api.elevenlabs.io"
KEY_ENV, BASE_ENV, MAX_ENV = "ELEVENLABS_API_KEY", "ELEVENLABS_BASE_URL", "TUTORKIT_TTS_MAX_CHARS"
SETTINGS = {"output": "mp3_44100_128", "trim_db": -45.0, "head": 0.03, "tail": 0.08, "rms_db": -20.0}
SPEED_LO, SPEED_HI = 0.7, 1.2               # voice_settings.speed (ElevenLabs 문서: 0.7~1.2)
TAG_MODELS = ("eleven_v3", "eleven_v4")     # 오디오 태그 · language_code를 쓰는 모델 (앞부분 일치)
# 정가 (1,000자당 달러, 2026-10 API 요금 페이지) — 이번에 보낸 글의 대략 비용을 보여 주는 데만 쓴다
PRICE_PER_1K = {"eleven_v4": 0.08, "eleven_v4_turbo": 0.04, "eleven_v3": 0.08, "eleven_multilingual_v2": 0.08,
                "eleven_flash_v2_5": 0.04}
DEFAULT_MAX = 30000
PLANS = ("paid", "free", "unknown")          # 받은 소리 파일 이름의 요금제 구분 — 유료 소리를 먼저 찾는다


class ElevenLabsError(RuntimeError):
    """ElevenLabs 요청 실패 — 선생님이 바로 고칠 수 있게 한국어로. code = HTTP 상태 (연결 실패 등은 None)."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


def api_key() -> str:
    """ELEVENLABS_API_KEY — Windows는 `tutorkit voice key`(또는 setx)로 저장한 값을 먼저 (이미 열린 창에서도 바로)."""
    from .. import userenv

    return userenv.get(KEY_ENV)


def _base() -> str:
    base = os.environ.get(BASE_ENV, "").strip().rstrip("/") or API
    # 키를 엉뚱한 곳에 보내지 않게: https 또는 내 PC(시험용)만
    if not (base.startswith("https://") or base.startswith(("http://127.0.0.1", "http://localhost"))):
        raise ElevenLabsError(f"{BASE_ENV}는 https:// 주소만 쓸 수 있어요: {base}")
    return base


def _detail(body: bytes) -> str:
    try:
        d = json.loads(body.decode("utf-8", "replace")).get("detail")
    except (ValueError, AttributeError):
        return body.decode("utf-8", "replace")[:200]
    if isinstance(d, dict):
        return str(d.get("message") or d.get("status") or d)[:200]
    return str(d)[:200]


# 키 권한 이름 → ElevenLabs 화면의 이름 (개발자 → API 키 → 키의 ⋯ → 편집)
PERMISSIONS = {"voices_write": "보이스(Voices) 쓰기", "voices_read": "보이스(Voices) 읽기",
               "text_to_speech": "텍스트 음성 변환(Text to Speech)", "user_read": "사용자(User)",
               "user_write": "사용자(User)"}


def _permission(why: str) -> str:
    """'... missing the permission voices_write ...' → '보이스(Voices) 쓰기' (모르면 원래 이름)."""
    import re

    m = re.search(r"permission\s+([a-z_]+)", why)
    return PERMISSIONS.get(m.group(1), m.group(1)) if m else ""


def _message(code: int, body: bytes) -> str:
    why = _detail(body)
    low = why.lower()
    if "free" in low and any(w in low for w in ("tier", "plan", "users", "subscription", "upgrade")):
        return ("ElevenLabs 무료 요금제에서는 이 요청을 쓸 수 없어요 — 예: Voice Library 목소리는 유료 요금제부터 "
                f"API로 쓸 수 있어요 ({why})")
    if code == 402 or "quota" in low or "credit" in low:
        return f"ElevenLabs 크레딧이 부족해요 — 요금제 · 남은 크레딧(키에 건 한도 포함)을 확인해 주세요 ({why})"
    if code in (401, 403) and "permission" in low:
        need = _permission(why)
        what = f"'{need}' 권한" if need else "이 기능을 쓸 권한"
        return (f"ElevenLabs API 키에 {what}이 없어요 — 사이트의 개발자 → API 키 → 그 키의 ⋯ → 편집에서 켜고 저장해 "
                f"주세요 ({why})")
    if code == 401:
        return f"ElevenLabs API 키가 맞지 않아요 — 환경 변수 {KEY_ENV}를 확인해 주세요 ({why})"
    if code == 404:
        return (f"ElevenLabs에서 목소리를 찾지 못했어요 — tutorkit voice list로 확인하거나, Voice Library 목소리면 "
                f"키에 '보이스(Voices) 쓰기' 권한을 주고 tutorkit voice popular --apply로 내 목소리에 추가해 "
                f"주세요 ({why})")
    if code == 422:
        return f"ElevenLabs가 요청을 받지 않았어요 ({why})"
    if code == 429:
        return f"ElevenLabs 요청이 너무 많아요 — 잠시 뒤 다시 해 주세요 ({why})"
    return f"ElevenLabs 오류 {code} ({why})"


class ElevenLabsClient:
    """표준 라이브러리(urllib)만 쓰는 작은 클라이언트 — 목소리 만들기 · 내 목소리 목록."""

    def __init__(self, key: str | None = None, base: str | None = None, timeout: float = 90.0, retries: int = 3,
                 sleep=time.sleep):
        self.key = key if key is not None else api_key()
        if not self.key:
            raise ElevenLabsError("ElevenLabs API 키가 없어요 — tutorkit voice key 로 넣어 주세요 "
                                  "(입력 칸에 붙여 넣기 · 키는 채팅 · 저장소 · 명령어에 적지 않기)")
        self.base = (base or _base()).rstrip("/")
        self.timeout, self.retries, self.sleep = timeout, retries, sleep

    def _call(self, method: str, path: str, body: dict | None = None, params: dict | None = None,
              accept: str = "application/json") -> tuple[bytes, str]:
        url = self.base + path + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"xi-api-key": self.key, "Accept": accept}
        if data is not None:
            headers["Content-Type"] = "application/json"
        for attempt in range(self.retries + 1):
            req = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:      # noqa: S310 — https 주소만 (_base)
                    return r.read(), r.headers.get("Content-Type", "")
            except urllib.error.HTTPError as e:
                payload = e.read()
                if e.code in (429, 500, 502, 503, 504) and attempt < self.retries:
                    try:
                        wait = float(e.headers.get("Retry-After") or 0)
                    except ValueError:
                        wait = 0.0
                    self.sleep(min(30.0, wait or 2.0 ** attempt))
                    continue
                raise ElevenLabsError(_message(e.code, payload), e.code) from None
            except urllib.error.URLError as e:
                if attempt < self.retries:
                    self.sleep(min(30.0, 2.0 ** attempt))
                    continue
                raise ElevenLabsError(f"ElevenLabs에 연결하지 못했어요 — 인터넷 연결을 확인해 주세요 "
                                      f"({e.reason})") from None
        raise ElevenLabsError("ElevenLabs 요청 실패")          # 도달하지 않음

    def tts(self, voice_id: str, text: str, model: str, *, seed: int | None = None, speed: float = 1.0,
            language: str | None = None, output: str = SETTINGS["output"]) -> tuple[bytes, str]:
        """글 → 소리 (바이트, Content-Type). POST /v1/text-to-speech/{voice_id}."""
        body: dict = {"text": text, "model_id": model}
        if seed is not None:
            body["seed"] = int(seed) % 4294967296
        if language:
            body["language_code"] = language
        if abs(speed - 1.0) > 1e-6:
            body["voice_settings"] = {"speed": round(min(SPEED_HI, max(SPEED_LO, speed)), 3)}
        return self._call("POST", f"/v1/text-to-speech/{urllib.parse.quote(voice_id, safe='')}", body,
                          params={"output_format": output}, accept="audio/mpeg")

    def subscription(self) -> dict:
        """요금제 · 이번 기간에 쓴 양 (GET /v1/user/subscription — tier · character_count · character_limit ·
        next_character_count_reset_unix). 크레딧이 들지 않는다."""
        raw, _ = self._call("GET", "/v1/user/subscription")
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}

    def shared_voices(self, *, language: str = "", gender: str = "", age: str = "", sort: str = "cloned_by_count",
                      size: int = 30, custom_rates: bool = False, search: str = "") -> list[dict]:
        """Voice Library (GET /v1/shared-voices) — sort: cloned_by_count(많이 추가) · usage_character_count_1y ·
        trending · created_date. custom_rates=False면 크레딧 할증 목소리를 뺀다. search = 이름 · 설명 검색어."""
        params: dict = {"page_size": max(1, min(100, size)), "sort": sort}
        for k, v in (("language", language), ("gender", gender), ("age", age), ("search", search.strip())):
            if v:
                params[k] = v
        if not custom_rates:
            params["include_custom_rates"] = "false"
        raw, _ = self._call("GET", "/v1/shared-voices", params=params)
        data = json.loads(raw.decode("utf-8"))
        return list(data.get("voices") or []) if isinstance(data, dict) else []

    def add_shared(self, public_user_id: str, voice_id: str, name: str) -> str:
        """Voice Library 목소리를 내 목소리에 추가 (POST /v1/voices/add/{public_user_id}/{voice_id}) → 목소리 ID.
        Voice Library 목소리는 계정의 목소리 칸(custom voice slots)을 쓰지 않는다 (ElevenLabs 도움말)."""
        q = urllib.parse.quote
        raw, _ = self._call("POST", f"/v1/voices/add/{q(public_user_id, safe='')}/{q(voice_id, safe='')}",
                            {"new_name": name})
        data = json.loads(raw.decode("utf-8") or "{}")
        return (data.get("voice_id") if isinstance(data, dict) else None) or voice_id

    def voices(self, limit: int = 500) -> list[dict]:
        """내 계정에서 쓸 수 있는 목소리 (GET /v2/voices, 쪽 넘김)."""
        out: list[dict] = []
        token = None
        while len(out) < limit:
            params: dict = {"page_size": 100}
            if token:
                params["next_page_token"] = token
            raw, _ = self._call("GET", "/v2/voices", params=params)
            data = json.loads(raw.decode("utf-8"))
            out += data.get("voices") or []
            token = data.get("next_page_token")
            if not data.get("has_more") or not token:
                break
        return out[:limit]


def voice_row(v: dict) -> dict:
    """목소리 하나를 보여 주기 좋게 — 이름 · ID · 성별 · 나이 · 억양 · 확인된 언어."""
    labels = v.get("labels") or {}
    langs = sorted({(x.get("language") or "").lower() for x in v.get("verified_languages") or [] if x.get("language")})
    return {"id": v.get("voice_id", ""), "name": v.get("name", ""), "category": v.get("category", ""),
            "gender": labels.get("gender", ""), "age": labels.get("age", ""), "accent": labels.get("accent", ""),
            "languages": langs, "description": (v.get("description") or labels.get("description") or "")[:60]}


GENDER_KO = {"male": "남성", "female": "여성", "neutral": "중성"}
AGE_KO = {"young": "젊음", "middle_aged": "중년", "old": "노년"}


def shared_tags(r: dict) -> list[str]:
    """shared_row → ['여성', '젊음', 'american'] (CLI 목록 · 폰 목소리 고르기 화면)."""
    return [x for x in (GENDER_KO.get(r["gender"], r["gender"]), AGE_KO.get(r["age"], r["age"]), r["accent"]) if x]


def shared_row(v: dict) -> dict:
    """Voice Library 목소리 하나 — 이름 · ID · 올린 사람 ID · 성별 · 나이 · 언어 · 추가한 사람 수 · 1년 사용량 ·
    할증(rate)."""
    langs = sorted({(x.get("language") or "").lower() for x in v.get("verified_languages") or [] if x.get("language")})
    lang = (v.get("language") or "").lower()
    return {"id": v.get("voice_id", ""), "owner": v.get("public_owner_id", ""), "name": v.get("name", ""),
            "gender": v.get("gender") or "", "age": v.get("age") or "", "accent": v.get("accent") or "",
            "language": lang, "languages": sorted({*langs, lang} - {""}), "category": v.get("category") or "",
            "use_case": v.get("use_case") or "", "users": int(v.get("cloned_by_count") or 0),
            "chars_1y": int(v.get("usage_character_count_1y") or 0), "rate": v.get("rate"),
            "description": (v.get("description") or "")[:60], "preview_url": v.get("preview_url") or ""}


# 역할 → Voice Library 거르기 (성별 · 나이). 해설은 한국어 목소리, 인물은 대사(지문 속 영어)를 읽으니 영어 목소리가 기본
POPULAR_ROLES = (("narrator", "", ""), ("boy", "male", "young"), ("girl", "female", "young"),
                 ("man", "male", "middle_aged"), ("woman", "female", "middle_aged"),
                 ("grandpa", "male", "old"), ("grandma", "female", "old"))


def _fits(row: dict, language: str, gender: str, age: str) -> bool:
    rate = row["rate"]
    surcharge = isinstance(rate, (int, float)) and rate > 1          # 크레딧 할증 목소리 (예: 2배)
    return ((not language or language in row["languages"]) and (not gender or row["gender"] == gender)
            and (not age or row["age"] == age) and not surcharge)


def popular_for(client: ElevenLabsClient, language: str, gender: str = "", age: str = "", take: int = 3,
                skip: tuple[str, ...] = ()) -> list[dict]:
    """그 조건에서 가장 많은 사람이 추가한(cloned_by_count) 목소리 순서대로 take개 (skip ID 빼고, 할증 목소리 빼고).
    서버가 거르기 값을 받지 않거나(422) 결과가 비면 거르기 없이 많이 받아 여기서 거른다."""
    rows: list[dict] = []
    try:
        rows = [shared_row(v) for v in client.shared_voices(language=language, gender=gender, age=age, size=30)]
    except ElevenLabsError as e:
        if e.code != 422:
            raise
    hit = [r for r in rows if _fits(r, language, gender, age) and r["id"] not in skip]
    if not hit:
        rows = [shared_row(v) for v in client.shared_voices(size=100)]
        hit = [r for r in rows if _fits(r, language, gender, age) and r["id"] not in skip]
    hit.sort(key=lambda r: -r["users"])
    return hit[:take]


def popular_plan(client: ElevenLabsClient, narrator_lang: str = "ko", cast_lang: str = "en") -> list[dict]:
    """역할마다 가장 많이 추가된 목소리 (서로 겹치지 않게) → [{role, pick, others}] (없으면 pick None)."""
    plan: list[dict] = []
    used: list[str] = []
    for role, gender, age in POPULAR_ROLES:
        found = popular_for(client, narrator_lang if role == "narrator" else cast_lang, gender, age,
                            skip=tuple(used))
        if found:
            used.append(found[0]["id"])
        plan.append({"role": role, "language": narrator_lang if role == "narrator" else cast_lang,
                     "gender": gender, "age": age, "pick": found[0] if found else None, "others": found[1:]})
    return plan


def resolve(name_or_id: str, rows: list[dict]) -> dict:
    """'이름' 또는 ID → 목소리 하나. 없거나 여럿이면 ValueError (후보를 알려 줌)."""
    q = name_or_id.strip()
    hit = [r for r in rows if r["id"] == q]
    if not hit:
        hit = [r for r in rows if r["name"].casefold() == q.casefold()]
    if not hit:
        hit = [r for r in rows if r["name"].casefold().startswith(q.casefold())]
    if len(hit) == 1:
        return hit[0]
    if not hit:
        raise ValueError(f"내 목소리에 '{q}'가 없어요 — tutorkit voice list로 이름을 확인하거나, "
                         "ElevenLabs 사이트의 Voice Library에서 먼저 추가해 주세요")
    raise ValueError(f"'{q}'에 맞는 목소리가 여럿이에요: " + ", ".join(f"{r['name']} ({r['id']})" for r in hit[:6]))


def plan_class(tier: str | None) -> str:
    """요금제 이름 → 'free' · 'paid' · 'unknown'. 무료 요금제에는 상업적 이용 허락이 없다 (ElevenLabs 도움말)."""
    t = (tier or "").strip().lower()
    if not t:
        return "unknown"
    return "free" if t.startswith("free") else "paid"


def price(model: str, chars: int) -> float:
    return PRICE_PER_1K.get(model, 0.08) * chars / 1000


def text_seed(text: str, voice: str) -> int:
    """같은 글 · 같은 목소리 → 같은 시드 (ElevenLabs는 같은 소리를 보장하지 않지만 되도록 비슷하게)."""
    return int(hashlib.sha1(f"{voice}|{text}".encode()).hexdigest()[:8], 16)


class ElevenLabsVoice(Voice):
    name = "elevenlabs"

    def __init__(self, folder: str | Path, voice: str = "", voices: VoiceSettings | None = None,
                 client: ElevenLabsClient | None = None, max_chars: int | None = None, **settings):
        """voice = 이 대본만 해설 목소리 ID (비우면 voices의 해설), voices = data/voices.json 설정."""
        self.folder = Path(folder)
        self.voices = voices or VoiceSettings()
        ev = self.voices.of("elevenlabs")
        nar = ev.narrator
        self.settings = {**SETTINGS, "model": ev.model or "eleven_v4", "narrator": voice or (nar.voice if nar else ""),
                         "speed": nar.speed if nar else 1.0, **settings}
        if not self.settings["narrator"]:
            raise ValueError("ElevenLabs 해설 목소리를 아직 정하지 않았어요 — tutorkit voice list → "
                             "tutorkit voice set narrator 이름")
        self.names = dict(ev.names)
        if max_chars is None:
            try:
                max_chars = int(os.environ.get(MAX_ENV, "") or DEFAULT_MAX)
            except ValueError:
                max_chars = DEFAULT_MAX
        self.max_chars = max_chars
        self._client = client
        self.plan: dict[str, dict] = {}
        self.manifest_path = self.folder / "manifest.json"
        self.clips: dict[str, dict] = {}
        if self.manifest_path.exists():
            try:
                self.clips = json.loads(self.manifest_path.read_text(encoding="utf-8")).get("clips", {})
            except (OSError, ValueError):
                self.clips = {}
        self.made = 0          # 이번에 새로 만든 비트 파일
        self.sent = 0          # 이번에 ElevenLabs로 보낸 글자 수 (요금 기준)
        self.requests = 0      # 이번에 보낸 요청 수
        self.renewed = 0       # 무료 · 모름 때 받은 소리를 지금(유료) 요금제로 다시 받은 수
        self.used: set[str] = set()        # 이번 대본에 쓴 소리의 요금제 구분 (paid · free · unknown)
        self.sub: dict = {}                # GET /v1/user/subscription 결과 (물어봤을 때만)
        self.account_error = ""            # 요금제를 못 읽은 까닭
        self._account: str | None = None

    # -- 엔진 ------------------------------------------------------------------
    def client(self) -> ElevenLabsClient:
        if self._client is None:
            self._client = ElevenLabsClient()
        return self._client

    def prepare(self, script) -> None:
        self.plan = cast_plan(script, self.voices, "elevenlabs")

    def account(self) -> str:
        """지금 계정의 요금제 구분 'paid' · 'free' · 'unknown' — 실행마다 한 번만 묻는다 (크레딧 들지 않음)."""
        if self._account is None:
            try:
                self.sub = self.client().subscription()
                self._account = plan_class(self.sub.get("tier"))
            except ElevenLabsError as e:
                self._account, self.account_error = "unknown", str(e)
        return self._account

    def reusable(self, plan: str | None) -> bool:
        """그때 요금제가 plan인 소리를 지금 다시 써도 되는지 — 유료 소리는 언제나, 무료 · 모름 소리는
        지금도 유료가 아닐 때만 (유료로 바꾼 뒤에는 다시 받아 수업에 쓸 수 있는 소리로).
        유료 소리만 쓰면 요금제를 묻지도 않는다 (인터넷 없이도)."""
        return plan == "paid" or self.account() != "paid"

    def license(self) -> str:
        """이번 대본 소리의 요금제: 'free'(하나라도 무료) · 'unknown' · 'paid' · ''(소리 없음)."""
        return next((p for p in ("free", "unknown", "paid") if p in self.used), "")

    def role(self, speaker: str = "") -> tuple[str, float]:
        p = self.plan.get(speaker) if speaker else None
        if p:
            return p["voice"], p["speed"]
        return self.settings["narrator"], float(self.settings["speed"])

    def request_text(self, text: str, tone: str = "") -> tuple[str, str | None, bool]:
        """대본 글 → (보낼 글, language_code, 영어만인지). 숫자 · 기호 · 발음 사전은 speech.segments로."""
        segs = segments(text, self.voices.lex())
        if not segs:
            return "", None, False
        langs = {lang for lang, _ in segs}
        joined = " ".join(t for _, t in segs).strip()
        model = self.settings["model"]
        tags = model.startswith(TAG_MODELS)
        if tone and tags:
            joined = f"[{tone.strip()}] {joined}"
        language = None
        if tags and len(langs) == 1:
            language = "en" if langs == {"en"} else "ko"
        return joined, language, langs == {"en"}

    def _key(self, sent: str, language: str | None, seed: int, voice: str, speed: float) -> str:
        s = {k: v for k, v in self.settings.items() if k not in ("narrator", "speed")}
        blob = json.dumps([sent, language, seed, voice, round(speed, 3), s], ensure_ascii=False, sort_keys=True)
        return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]

    def _cached(self, key: str) -> tuple[Path, str] | None:
        """받아 둔 소리 (파일, 그때 요금제) — 유료 소리부터. 요금제가 없는 이름(2.0.0.dev7)은 'unknown'."""
        cache = self.folder / "_api"
        for plan in (*PLANS, ""):
            for ext in (".mp3", ".wav"):
                path = cache / (f"{key}.{plan}{ext}" if plan else f"{key}{ext}")
                if path.exists():
                    return path, plan or "unknown"
        return None

    def fetch(self, sent: str, voice: str, speed: float, language: str | None, seed: int) -> tuple[Path, str]:
        """한 번 받은 소리는 _api/키.요금제.(mp3|wav)로 두고 다시 쓴다 — 같은 글을 두 번 사지 않게.
        단 무료 · 모름 때 받은 소리는 지금 유료면 다시 받는다 (무료 요금제 소리는 상업적 이용 불가). → (파일, 요금제)"""
        key = self._key(sent, language, seed, voice, speed)
        cache = self.folder / "_api"
        hit = self._cached(key)
        if hit and self.reusable(hit[1]):
            return hit
        plan = self.account()
        if self.sent + len(sent) > self.max_chars:
            raise ElevenLabsError(f"이번에 ElevenLabs로 보낼 글이 상한({self.max_chars:,}자)을 넘어요 — "
                                  "대본을 확인하거나 "
                                  f"환경 변수 {MAX_ENV}를 늘려 주세요 (지금까지 {self.sent:,}자)")
        data, ctype = self.client().tts(voice, sent, self.settings["model"], seed=seed, speed=speed,
                                        language=language, output=self.settings["output"])
        if not data:
            raise ElevenLabsError("ElevenLabs가 빈 소리를 보냈어요")
        ext = ".wav" if data[:4] == b"RIFF" or "wav" in ctype else ".mp3"
        cache.mkdir(parents=True, exist_ok=True)
        path = cache / f"{key}.{plan}{ext}"
        path.write_bytes(data)
        self.sent += len(sent)
        self.requests += 1
        self.renewed += hit is not None
        return path, plan

    def audio_for(self, scene: int, beat: int, text: str, speaker: str = "", tone: str = "") -> Path | None:
        sent, language, english = self.request_text(text, tone)
        if not sent:
            return None
        voice, speed = self.role(speaker)
        sp = speed * (self.voices.en_speed if english else 1.0)
        seed = text_seed(sent, voice)            # 자리(비트 번호)가 아니라 글에서 — 앞에 비트가 늘어도 다시 사지 않게
        key = self._key(sent, language, seed, voice, sp)
        stem = f"{scene + 1:02d}-{beat + 1:02d}"
        path = self.folder / f"{stem}.wav"
        old = self.clips.get(stem)
        if path.exists() and old and old.get("key") == key and self.reusable(old.get("plan")):
            self.used.add(old.get("plan") or "unknown")
            return path
        raw, plan = self.fetch(sent, voice, sp, language, seed)
        self.used.add(plan)
        clip = self.polish(raw)
        if not len(clip):
            return None
        from .audio import SR, write_wav

        write_wav(path, clip, SR)
        self.clips[stem] = {"key": key, "text": text, "sent": sent, "language": language, "voice": voice,
                            "voice_name": self.names.get(voice, ""), "speed": round(sp, 3), "speaker": speaker,
                            "tone": tone, "seconds": round(len(clip) / SR, 2), "chars": len(sent), "plan": plan}
        self.made += 1
        self._save()
        return path

    def polish(self, raw: Path):
        """받은 소리 → 44.1kHz 모노 → 앞뒤 무음 정리 → 음량 맞추기 (Supertonic과 같은 기준)."""
        from .audio import SR, decode, normalize_rms, trim_silence

        s = self.settings
        x = trim_silence(decode(raw), SR, s["trim_db"], s["head"], s["tail"])
        return normalize_rms(x, s["rms_db"])

    def render(self, text: str, voice: str, speed: float, tone: str = "", seed: int | None = None):
        """한 줄 견본 (voice say · audition) → (소리, SR, 보낸 글)."""
        from .audio import SR

        sent, language, english = self.request_text(text, tone)
        if not sent:
            raise ValueError("읽을 글이 없어요")
        sp = speed * (self.voices.en_speed if english else 1.0)
        raw, _ = self.fetch(sent, voice, sp, language, text_seed(sent, voice) if seed is None else seed)
        return self.polish(raw), SR, sent

    def _save(self) -> None:
        data = {"engine": "elevenlabs", "settings": self.settings, "cast": self.plan,
                "clips": dict(sorted(self.clips.items()))}
        self.manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    def flagged(self) -> list[tuple[str, dict]]:
        return []

    def describe(self) -> str:
        """'해설 Jiyoung · Mina Seoyeon · Mr. Kim Minho' — 이번 대본에서 쓰는 목소리."""
        def nm(v: str) -> str:
            return self.names.get(v) or v[:8]

        parts = [f"해설 {nm(self.settings['narrator'])}"]
        for p in self.plan.values():
            extra = " (해설 목소리 — look 목소리를 정하지 않음)" if p.get("fallback") else ""
            speed = f"(×{p['speed']:g})" if p["speed"] != 1.0 else ""
            parts.append(f"{p['name']} {nm(p['voice'])}{speed}{extra}")
        return " · ".join(parts)

    def cost_line(self) -> str:
        """'새로 보낸 글 2,410자 · 요청 27번 · 정가 약 $0.19 (eleven_v4)' — 무료 요금제면 무료 크레딧에서."""
        m = self.settings["model"]
        head = f"새로 보낸 글 {self.sent:,}자 · 요청 {self.requests}번"
        if self._account == "free":
            return f"{head} · 무료 요금제 크레딧에서 ({m}, 상업적 이용 불가)"
        return f"{head} · 정가 약 ${price(m, self.sent):.2f} ({m})"
