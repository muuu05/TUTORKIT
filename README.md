# MajorKit (전공 공부용 인강 서비스)

강의 슬라이드 PDF를 올리면 → AI가 슬라이드 **내용을 바탕으로** 자세한 설명 대본과 난이도별 문제를 쓰고 → 읽어 보고 고친 뒤 →
목소리(ElevenLabs)를 받아 → 문제에서 멈추는 인강으로 본다. 과외 도구 tutorkit과는 별개이고, 혼자 쓰는 서비스다. 결정 사항은 `docs/결정.md`.

교수님 슬라이드에서 나온 내용이므로 **비공개 · 본인 공부용**. 슬라이드 PDF는 저장소에 넣지 않는다.

## 구조

    majorkit/
      app.py      웹 (로그인 · 올리기 · 작업 일꾼 · 대본 확인 · 재생)
      ai.py       Claude API로 대본 쓰기 (plan → 묶음마다 write, 검사에 걸리면 한 번 고쳐 쓰게)  ·  guide.md 작성 지침
      build.py    AI가 쓴 강의(JSON) 검사 → 재생기 모양(beats · chapters · stops), 글을 안전한 HTML로
      tts.py      ElevenLabs 목소리 → 줄마다 캐시 → mp3 하나
      static/     player.js(장면 · 효과음 · 타임라인 · 문제) · player.css
      samples/    손으로 만든 견본 (Buffer Overflow 전체, 23분 · 문제 51개)
    lectures/ · tools/   견본을 만들 때 쓴 대본 · 엔진 · 도구 (서비스에는 들어가지 않음)

## 서버 (Fly.io, 쓸 때만 켜짐)

    fly apps create majorkit-bm          # 한 번만
    fly deploy --ha=false --yes          # 디스크(majorkit_data 1GB)는 첫 배포 때 만들어진다
    fly secrets set ANTHROPIC_API_KEY=… ELEVENLABS_API_KEY=… -a majorkit-bm     # 키는 본인이 직접 (채팅 · 저장소에 적지 않기)
    fly ssh console -a majorkit-bm -C "python -m majorkit key"                   # 로그인 키 (한 번만 보여 줌)

- 기계 하나 · 일꾼 하나 (SQLite 파일 하나). 요청이 없으면 꺼지고 열면 켜진다 — 작업 중 화면을 열어 두면 꺼지지 않고, 꺼졌다 켜져도 하던 곳부터 잇는다.
- AI 한 달 상한 `MAJORKIT_AI_MONTHLY_USD`(기본 10달러), 목소리는 강의 한 편 30,000자까지.
- 내 PC에서 시험: `MAJORKIT_FAKE=1 python -m majorkit key` → `MAJORKIT_FAKE=1 python -m majorkit serve` (AI · 목소리 없이 견본 내용으로)

## 테스트

    pytest -q tests

## 아직 없는 것

mp4 내려받기 · 틀린 문제 다시 풀기(간격 반복) · 대본 확인 화면에서 문제를 칸으로 고치기(지금은 JSON) · 여러 사람 쓰기.
AI가 쓰는 화면은 두 가지 틀(pts 목록/코드/터미널 · grid 칸)이라, 손으로 짠 견본(날아가는 바이트)만큼 맞춤은 아니다.
