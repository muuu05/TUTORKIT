# 인강 스튜디오 (전공 공부용)

강의 슬라이드의 **내용을 바탕으로** 인강처럼 설명하고, 문제에서 멈춰 직접 답을 누르는 학습 페이지를 만든다.
과외 도구 tutorkit과는 별개. 지금은 견본 한 편(Buffer Overflow, 슬라이드 5~11쪽)과 그것을 만든 도구가 들어 있다.
결정 사항은 `docs/결정.md`.

교수님 슬라이드에서 나온 내용이므로 **비공개 · 본인 공부용**. 슬라이드 PDF는 저장소에 넣지 않는다 (.gitignore).

## 구조

    lectures/buffer-overflow/
      beats.js     대본 + 화면 지시 (say 자막 · tts 읽을 글 · dur 소리 없는 비트 · 장면별 지시)
      page.html    장면과 엔진 — window.setup(길이들, 간격) · window.seek(초) · window.sfx()
      dur.json     비트별 소리 길이(초)
      shell.html   재생기(슬라이드 한 쪽 = 영상 하나 · 영상 목록 · 멈추는 문제 · 영상 끝 연습 문제 · 공책 문제 · 결과)
      build.py     page.html + beats.js + shell.html → site/…/index.html
    site/buffer-overflow/   완성본 (index.html + lecture.mp3)
    tools/
      ingang_voice.py   대본 JSON → ElevenLabs 소리(wav) + dur.json (tutorkit의 목소리 설정 · 캐시 사용, 노트북에서)
      mix.py            목소리 + 효과음 → audio.wav (효과음은 page의 sfx() 시간표에서)
      render.js         Playwright로 프레임을 찍어 mp4 (check: 비트별 정지 화면)

## 만드는 순서 (지금은 손으로)

1. `beats.js` 작성 → `node -e` 로 say/tts/dur만 뽑아 JSON
2. 노트북: `python tools/ingang_voice.py 대본.json 소리폴더` (ElevenLabs 키는 환경 변수 — 저장소 · 채팅에 적지 않는다)
3. `node tools/render.js <폴더> check` → `python tools/mix.py <폴더> <소리폴더>` → mp3로
4. `python lectures/buffer-overflow/build.py <ing 폴더> <재생기 폴더>` → index.html

## 아직 없는 것

올리기 · AI 대본 작성 · 대본 확인 화면 · 작업 큐 · Fly 배포. 장면은 손으로 짠 것이라, AI가 쓰게 하려면 장면 틀을 데이터로 부르는 형식부터 만들어야 한다.
