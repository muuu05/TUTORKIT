"""설명 영상 — 지문 데이터·학생 기록으로 16:9 설명 애니메이션(mp4)을 만든다.

    script.py    대본 만들기 (지문 전체 해설 / 학생 보충)        — 지문 데이터에 있는 설명만 쓴다
    variety.py   같은 말 줄이기 — 말머리 돌려 쓰기 · 이미 읽은 설명을 자막으로만 (규칙 M716)
    buildinfo.py 만든 설정(버전 · 목소리 · 쉬는 시간 …) 기록 — 학습 분석 DB의 contents.params, 글은 넣지 않는다
    model.py     대본 = 장면(Scene) → 비트(Beat: 내레이션 + 화면 동작, mute = 자막만)
    voice.py     목소리 부품 (silent · recorded:폴더 · 새 방식은 Voice 상속)
    timeline.py  비트마다 시각 (음성 길이 또는 글자 수) · 자막(SRT)
    audio.py     효과음 합성 · 음성 섞기 (numpy, ffmpeg)
    render.py    장면 HTML → Chromium 프레임 → ffmpeg mp4 (playwright)

필요한 것: `pip install -e ".[video]"` 후 `python -m playwright install chromium`.
대본·규칙 검사(`--script-only`)는 이것들 없이도 된다.
"""

from .model import Beat, Card, Quiz, Scene, Script

__all__ = ["Beat", "Card", "Quiz", "Scene", "Script"]
