# 설명 영상 · 수업 페이지

수업에서 설명이 부족했던 부분을 **지문 데이터로 만든 짧은 설명 애니메이션**으로 보충합니다.
강의를 찍은 영상이 아니라, 지문 데이터(해석·근거·요지·스토리보드)와 학생 기록을 화면과 내레이션으로 바꾼 것입니다.

| 명령 | 만드는 것 | 재료 |
|---|---|---|
| `tutorkit video passage` | 지문 전체 해설 — 흐름 → 문장별 해석·형광펜·포인트 카드 → 확인 퀴즈 → 정리 | 지문 JSON |
| `tutorkit video review` | 학생 보충 — 놓친 포인트만 다시 풀기 → 정답과 근거 → 문장 전체 → 체크리스트 | 학생 기록 + 지문 JSON |
| `tutorkit video anim` | **지문 내용 애니메이션** — 개념 그림(설명문) · 이야기 연기(일화) + 예측·확인 질문 | 지문 JSON의 스토리보드(`anim`) |
| `tutorkit video voice` | 합성 목소리(Supertonic) 미리 만들기 — 비트마다 음성 파일 + 목록 | 대본 JSON |
| `tutorkit video render` | 고친 대본으로 다시 만들기 (내레이션을 다듬었거나 목소리를 붙일 때) | 대본 JSON |
| `tutorkit voice …` | 목소리 설정 — 해설 · 인물별 목소리, 말 빠르기, 발음 사전, 견본 듣기 (7절) | `data/voices.json` |

결과물은 두 가지입니다 — **mp4 영상**(`--video`, passage·review의 기본)과 **누르는 수업 페이지**(`--play`, anim의 기본).
수업 페이지는 HTML 한 장으로, 질문이 나오면 학생이 답을 눌러야 다음으로 넘어가고, 끝에 **결과 줄**(세트 ID + 답)을 보여 줍니다.
학생이 그 줄을 보내 주면 `tutorkit record`로 그대로 기록됩니다 (문항 은행 · 리포트와 연결).

**내레이션은 데이터에 있는 말만 씁니다.** 해석은 해설지 원본, 설명은 출제 포인트의 근거(`why`)·요지·흐름 그대로입니다.
그림 속 글과 질문은 스토리보드에서 오고, 스토리보드는 지문 내용만으로 쓴 뒤 선생님이 확인합니다 (★).

## 1. 빠른 시작

```bash
pip install -e ".[video]"                 # playwright · numpy · imageio-ffmpeg
python -m playwright install chromium     # 화면을 찍을 브라우저
tutorkit doctor                           # '영상' 항목 확인

# 1) 정지 화면으로 먼저 확인 (몇 초) — 비트마다 PNG + 한 장짜리 미리보기 시트
tutorkit video passage examples/original/01_forgetting.json -o out --stills

# 2) 영상 (mp4 + 자막 srt)
tutorkit video passage examples/original/01_forgetting.json -o out

# 학생 보충 — 기록에서 놓친 포인트를 최근 것부터 5개
tutorkit video review 민지 --pool examples/naesin -o out
tutorkit video review 민지 --pool examples/naesin --since 2026-10-01 --max 3 -o out

# 지문 내용 애니메이션 → 누르는 수업 페이지 (스토리보드가 있는 지문)
tutorkit video anim examples/original/01_forgetting.json -o out --stills          # 정지 화면부터
tutorkit video anim examples/original/01_forgetting.json -o out --bank --date 2026-10-06
tutorkit video anim examples/original/02_first_speech.json -o out --video         # 같은 내용을 mp4로

# 학생이 보낸 결과 줄을 그대로 기록
tutorkit record 민지 "2026-10-06_01_forgetting_s1 ②①③①"

# 해설·보충도 수업 페이지로 (퀴즈를 눌러서 풀기)
tutorkit video passage examples/original/01_forgetting.json -o out --play --bank

# 대본을 고친 뒤 다시 만들기
tutorkit video render out/01_forgetting_script.json -o out [--play]

# 수업 페이지를 만들어 바로 학생에게 (웹 서비스 — docs/WEB.md)
tutorkit web assign examples/original/02_first_speech.json --students 민지 --due 2026-10-09
```

목소리는 기본이 `--voice auto` — **Supertonic이 깔려 있으면 수업 페이지 · 영상에 자동으로 목소리**가 들어간다
(`--stills` · `--script-only`는 빠르게 자막으로). 이야기 장면의 **인물 대사는 그 인물의 목소리**로 읽는다 (7절).

출력 (이름 = 지문 파일 이름, 보충은 `별칭_보충_날짜`):

| 파일 | 내용 |
|---|---|
| `이름.mp4` | 1920×1080 · 30fps · H.264 + AAC (`--preview`는 960×540 · 15fps, `_미리보기.mp4`) |
| `이름.srt` | 자막 파일 (내레이션 전체) — 영상에는 말풍선으로 이미 들어 있다 |
| `이름_script.json` | 대본 — 장면·비트·내레이션·화면 동작. 고쳐서 `video render`로 다시 만든다 |
| `이름_녹음대본.txt` | 직접 녹음할 때 파일 이름과 읽을 문장 |
| `이름_장면/` | `--stills`일 때: 비트마다 정지 화면 + `_미리보기.png` |
| `이름_수업.html` | `--play`일 때: 누르는 수업 페이지 (HTML 한 장, 인터넷 없이 열림) |
| `이름_questions.json` | `--play`일 때: 페이지 속 질문 = 문항 세트 (`--bank`면 문항 은행에도 저장) |
| `이름_목소리/` | 합성 목소리일 때: 비트마다 음성(`03-02.wav`) + `manifest.json` (읽은 글 · 목소리 · 인물 배정) |

## 2. 작업 순서 (★ 확인 지점)

0. (내용 애니메이션) **스토리보드 쓰기** — 지문 JSON의 `anim` (아래 4절). ★ 그림·질문이 지문 내용과 맞는지 확인
1. **대본 만들기** — `--script-only`(브라우저 없이) 또는 `--stills`
2. ★ **대본 확인** — 내레이션 말투, 퀴즈로 고른 포인트, 장면 수. 고칠 곳은 `_script.json`에서 직접 고친다
3. ★ **미리보기 시트 확인** (`--stills`) — 글자가 넘치는 장면은 규칙 M705가 만들기 전에 막는다
4. **영상·수업 페이지 만들기** — `video render` (또는 처음 명령을 `--stills` 없이). 수업에 쓰면 `--play --bank`
5. **전달** — 기출 원문이 들어간 영상·페이지는 공개 업로드·공개 링크로 올리지 않고 해당 학생에게만 보낸다
6. **기록** — 학생이 보낸 결과 줄 → `tutorkit record 별칭 "결과 줄"` → `tutorkit report 별칭`

## 3. 화면 구성

| 장면 | 화면 | 비트 (내레이션 → 화면) |
|---|---|---|
| `title` | 영상 종류 배지 · 제목(형광펜 밑줄) · 출처 · 낙서 장식 | 인사 → 제목 톡, 마스코트 손 흔들기 |
| `summary` | 요지 상자 + 문장 범위별 흐름 | 요지 → 상자 톡 / 범위마다 → 줄이 미끄러져 들어옴 |
| `sentence` | 영어 문장 · 해석 · 포인트 카드 | 문장 번호 → 단어가 하나씩 / 해석 → 올라옴 / 포인트마다 → 형광펜 쓱 + 카드 톡 + 근거 |
| `quiz` | QUIZ 배지 · 문맥 속 두 선택지 · 질문 · 3·2·1 링 | 질문 → 배지 흔들 / (말 없음) 카운트다운 / 정답 → 오답 줄 긋기 · 정답 칸 채움 · 체크 · 딩동 |
| `recap` | 빈 체크박스 목록 | 포인트마다 → 체크 도장 + 표현 · 어법 영역 |
| `end` | 수고했어요! · CLEAR 도장 · 색종이 | 마무리 인사 → 마스코트가 계속 폴짝 |
| `concept` | 위쪽 영어 띠(문장마다 바뀜) + 개념 그림 6종 | 문장마다 해석 → 그림이 한 단계씩, 질문 카드는 `after` 자리에 |
| `shot` | 위쪽 영어 띠 + 무대(교실·집·거리·공원·강당·밤)와 인물 1~3명 | 대사가 있는 문장: 인물이 자기 목소리로 영어 대사(말풍선) → 해설이 해석 / 문장마다 등장·표정 바뀜(심경 변화) |
| `ask` | 마지막 질문 카드 (선택지 2~5개) | 질문 → (기다림) → 정답 · 근거 |

공통: 왼쪽 아래 **마스코트**(형광펜을 든 노트 한 장, tutorkit 자체 캐릭터)와 **말풍선 자막**, 맨 아래 장면별 진행 막대.
말풍선은 내레이션이지만, 화면에 이미 있는 글(해석·흐름·체크리스트 표현)을 그대로 읽는 부분은 말풍선에서 뺀다.

**재미 요소** — 마스코트 표정·동작(인사·가리키기·생각·기뻐하기·폴짝, 눈 깜빡임, 숨쉬기), 단어 등장, 형광펜,
스티커처럼 붙는 카드, 퀴즈 카운트다운, 정답 터짐 효과, 색종이. 효과음 4가지(pop · swish · tick · ding)는
직접 합성한 소리라 저작권 걱정이 없다. 배경음악은 넣지 않는다 (설명에 집중).

## 4. 지문 내용 애니메이션 — 스토리보드 (`anim`)

지문 JSON에 `anim`을 적으면 `video anim`이 그림으로 따라가는 애니메이션을 만듭니다.
설명문은 **개념 그림**(`kind: "concept"`), 일화·이야기는 **이야기 연기**(`kind: "story"`).
내레이션은 문장마다 해설지 해석과 흐름 설명(`summary.flow`) 그대로이고, 그림 속 글·질문만 스토리보드에서 옵니다.

```jsonc
"anim": {
 "kind": "concept",
 "panels": [
  {"type": "contrast", "s": "1~2", "title": "통념 → 반박",
   "a": {"tag": "통념", "text": "망각 = 기억의 실패"}, "b": {"tag": "최근 연구", "text": "망각 = 학습에서 능동적인 역할"},
   "cue": "Yet",
   "ask": {"kind": "예측", "after": 1, "q": "`Most of us assume ~` 다음에는 어떤 내용이 올까요?",
           "options": ["이 생각을 뒤집는 내용", "이 생각을 뒷받침하는 예시"], "answer": 0,
           "why": "… 실제로 2번 문장이 `Yet`으로 반박해요."}},
  {"type": "process", "s": "3~4", "input": "거의 사용되지 않는 세부 사항", "box": "뇌",
   "output": "중요한 정보를 위한 공간", "drop": "놓아준 세부 사항", "steps": [2, 1]}
 ],
 "final": null          // 마지막 질문 (비우면 variants.mc 첫 문항)
}
```

| 개념 그림 (`type`) | 모양 | 단계 |
|---|---|---|
| `contrast` | A ✗ → B ✓ (통념과 주장, 오해와 사실). `cue` = 전환 신호어 도장 | A → 신호어·화살표 → A 줄 긋고 B |
| `chain` | 원인 → 결과 (칸 2~4개, 그림 선택) | 칸마다 |
| `process` | 들어감 → 거름(처리) → 나옴 (+ 버려지는 것) | 들어감·상자 → 흐름 → 나옴 |
| `compare` | 두세 대상 막대 비교 (`level` 1~3, 숫자는 안 보임) | 기준·이름 → 막대 → 왕관 |
| `claim` | (주제 =) `not`이 아니라 `is` | 주제 → not → 줄 긋고 is 형광펜 |
| `example` | 인물 + 상황 + 생각 말풍선 (표정이 `face` → `to`) | 등장 → 생각 |

- `s` = 문장 범위 (`"1~2"`, `"5"`) — 지문 순서대로, 겹치지 않게 (M711). 모든 문장이 한 번씩 나오도록 나누는 것이 좋다.
- `steps` = 문장마다 드러낼 그림 단계 수 (비우면 고르게). `ask.after` = 장면 안 몇 번째 문장 뒤에 물을지 (0 = 장면 전 예측, 비우면 끝).
- 질문 `kind`: **예측**(다음 내용 짐작) · **확인**(방금 읽은 내용) · **추론**(드러나지 않은 의미). `why`에는 근거 문장 번호를 (M713).
- 이야기(`kind: "story"`): `cast`(id · 이름 · `look` boy/girl/man/woman/grandpa/grandma · `color` · 선택: 대사 `voice` · `speed`) +
  `shots`(문장 범위 · `place` · 인물 1~3명: `at` 위치, `face`→`to` 표정과 `change` 문장, `act` enter/jump/shake/walk, `say` 대사).
  **말풍선 `say`는 지문 속 대사 그대로** (끝 문장 부호만 달라도 됨 — M714). 선택: 대사 말투 `tone`(영어 한두 낱말, 예: `whispers`) —
  **지문에 근거가 있을 때만** (예: "she whispered" → `whispers`). ElevenLabs v3 · v4가 그 말투로 읽고, Supertonic은 무시한다.
  표정 15가지: normal · happy · sad · angry · surprised · nervous · relieved · excited · worried · proud · embarrassed ·
  disappointed · grateful · confused · bored.
- 그림 속 글은 짧게 — 제목 16자 · 꼬리표 12자 · 카드 30자 (M715). 길면 글자가 작아지고 그림이 설명문이 된다.
- 예시: [01_forgetting.json](../examples/original/01_forgetting.json) (개념 그림) ·
  [02_first_speech.json](../examples/original/02_first_speech.json) (이야기 연기, 심경 변화)

## 5. 누르는 수업 페이지 (`--play`)

```
시작하기 → (재생) → 질문 카드에서 멈춤 → 학생이 답을 누름 → 맞았는지 · 정답 · 근거 → … → 결과 화면
```

- **질문에서 기다린다** — 영상의 3·2·1 대신 "답을 눌러 보세요". 누르면 정답 공개로 넘어가 이어서 재생한다.
  맞으면 마스코트가 폴짝 + 딩동, 틀리면 아쉬운 표정 + 낮은 소리, 고른 답에 테두리 · 정답에 체크.
- **결과 줄** — 끝 화면에 `세트ID ②①③①`(첫 시도의 답)과 [결과 복사하기] 버튼. 다시 봐도 결과 줄은 바뀌지 않는다.
  `--bank`로 만들면 세트가 문항 은행에 저장되고 결과 줄에 세트 ID가 들어가, 학생이 보낸 줄을 그대로
  `tutorkit record 별칭 "결과 줄"`에 넣으면 된다. `--bank` 없이 만들었으면 `tutorkit record 별칭 out/이름_questions.json "②①…"`.
- **기록이 쌓이는 곳** — 질문은 리포트에서 `애니메이션 · 예측/확인/추론`, 해설·보충의 퀴즈는 `퀴즈 · 어법/어휘`로 묶이고,
  퀴즈는 출제 포인트 단위로 놓친 포인트에도 들어간다.
- **휴대폰 · 아이패드** — 세로로 들면 화면은 위, 아래 칸에 **지금 읽는 영어 문장**(크게) · 해설 자막 · 질문 · 큰 선택지 버튼
  (퀴즈는 빈칸 문장까지). 아이패드 세로는 아래 칸 글씨 · 버튼이 더 크고 가운데 모인다. 가로로 들면 화면이 커지고 질문 카드도
  커지며, 그래도 선택지가 손가락보다 작으면(5지선다 · 문장 속 퀴즈) 화면 위에 **실제 크기 버튼**을 띄운다 (`.tiny`).
  조작: 이전/다음 장면, 재생/일시정지, 소리, 진행 막대 누르기, 키보드(스페이스 · ← → · 1~5).
- **소리** — 효과음은 페이지가 직접 합성하고, 목소리(`--voice`)가 있으면 mp3로 페이지 안에 들어간다 (질문에서 같이 멈춤).
  목소리를 넣으면 파일이 커진다 (예: 4분 분량 약 2.5MB, 목소리 없으면 약 120KB).
- **전달** — HTML 파일 한 장이라 서버 없이 열린다. 이때 학생의 답은 어디로도 전송되지 않고, 학생이 결과 줄을 직접 보내 준다.
  **웹 서비스**(docs/WEB.md)에 `tutorkit web assign`으로 올리면 학생별 코드로 열고, 기록이 자동으로 전달된다 (결과 줄 불필요).
  휴대폰·메신저마다 HTML 파일을 여는 방식이 달라서, 처음 한 번은 실제로 보내 열어 보는 것이 좋다.
  **기출 원문이 들어간 페이지는 공개 링크로 올리지 않고** 해당 학생에게만 보낸다.
- 정답은 페이지 소스에서 바로 보이지 않게 살짝 가려 두었지만 보안 장치는 아니다 (마음먹으면 볼 수 있음).

## 6. 대본 JSON

```json
{
  "schema": "tutorkit.video/1",
  "title": "망각은 기억의 실패가 아니라 여과 장치다 — 지문 해설",
  "mode": "passage",
  "scenes": [
    {"kind": "sentence", "title": "2번 문장", "sub": "자작 01 1번",
     "en": "Yet recent research suggests that forgetting [[1|plays]] an active role in how we learn.",
     "ko": "그러나 최근 연구는 …",
     "cards": [{"label": "수일치 · 동사·준동사", "form": "… forgetting [ {plays} / playing ] an active role"}],
     "beats": [
       {"say": "2번 문장.", "do": ["type:en"], "min_seconds": 2.2},
       {"say": "그러나 최근 연구는 …", "do": ["ko"]},
       {"say": "여기, `plays`! that절의 주어는 …", "do": ["mark:1", "mascot:point", "sfx:swish"]}
     ]}
  ]
}
```

- 장면(scene) = 화면 하나, 비트(beat) = 내레이션 한 덩어리(`say`) + 그동안 일어나는 화면 동작(`do`).
- `en`의 `[[k|표현]]`은 형광펜 구간(k = 1부터), `cards[k-1]`이 k번 구간의 카드다. `say`의 `` `영어` ``는 말풍선에서 굵은 영문 글꼴.
- 비트 길이 = 자막만이면 글자 수 ÷ 초당 7자 + 0.35초, 목소리가 있으면 0.10초 + 목소리 길이 + 0.15초(문장 사이 쉬는 시간 `pause`, 아래) —
  그리고 `min_seconds` 중 긴 쪽.
- 비트의 `spoken`: 목소리가 읽을 글 (비우면 `say`를 다듬어 읽음). 숫자·기호 읽기가 어색할 때만 적는다 — 화면 글은 그대로.
- 비트의 `speaker`: **대사 비트** — 말하는 인물 ID. `say`(지문 속 영어 대사)를 그 인물 목소리로 읽고, 화면에는 자막 대신
  말풍선(`say:ID`)이 뜬다. 이야기 장면을 만들 때 대사가 있는 문장마다 해설 비트 앞에 자동으로 들어간다 (M707).
  `tone`은 그 대사의 말투(스토리보드의 `tone`에서) — ElevenLabs v3 · v4만 쓴다.
- 긴 근거(95자 넘음)는 대본을 만들 때 문장 단위로 나뉘어 여러 비트가 된다.

| 동작 (`do`) | 화면 |
|---|---|
| `show:title` · `show:gist` · `show:quiz` | 제목 · 요지 · 퀴즈 등장 |
| `type:en` | 영어 문장이 단어 단위로 등장 |
| `ko` | 해석이 올라옴 |
| `mark:N` | N번째 형광펜 구간 + N번째 카드 |
| `bullet:N` | N번째 줄 (흐름 · 체크리스트, 0부터) |
| `count` · `answer` | 3·2·1 카운트다운 · 퀴즈 정답 공개 |
| `mascot:normal\|wave\|point\|think\|happy\|cheer\|oops\|answer` | 마스코트 자세 (wave·happy·oops는 잠시 뒤 기본 자세로. answer = 맞으면 happy, 틀리면 oops) |
| `sfx:pop\|swish\|tick\|ding` | 효과음 |
| `en:K` | (개념 그림·이야기) 장면의 K번째 문장 영어를 위쪽 띠에 |
| `step:J` | 그림의 J번째 단계 (0부터) |
| `ask` | 질문 카드 — 수업 페이지에서는 다음 `count`에서 답을 기다림 |
| `face:ID` · `say:ID` | 이야기: 인물 ID의 표정이 바뀜 · 말풍선 |

## 7. 목소리

| `--voice` | 소리 | 비트 길이 |
|---|---|---|
| `auto` (기본) | 설정한 엔진(`tutorkit voice engine`, ElevenLabs는 키가 있을 때) → Supertonic이 깔려 있으면 `supertonic` → `silent` (환경 변수 `TUTORKIT_VOICE`가 있으면 그 값) | — |
| `silent` | 말풍선 자막 + 효과음 | 글자 수로 추정 |
| `recorded:폴더` | 선생님 녹음 + 효과음, 마스코트 입이 소리 크기에 맞춰 움직임 | 녹음 길이에 맞춤 |
| `supertonic[:M4]` | MAJOR 해설 영상과 같은 방식의 합성 목소리 (선생님 PC에서) + 인물 대사 목소리 + 효과음, 입 모양 | 목소리 길이에 맞춤 |
| `elevenlabs` | 유료 합성 목소리 ElevenLabs v4 (인터넷) + 인물 대사 목소리 · 말투 + 효과음, 입 모양 | 목소리 길이에 맞춤 |

`auto`인데 목소리를 만들지 못하면 안내를 띄우고 계속 만든다 — ElevenLabs가 실패하면(인터넷 · 크레딧) Supertonic으로,
그것도 안 되면(처음 모델을 내려받을 인터넷이 없을 때 등) 자막 + 효과음으로. `--voice supertonic`처럼 직접 고르면 그때는 멈추고
이유를 보여 준다. `:M4`를 붙이면 그 대본만 해설 목소리를 바꾼다.

**녹음**: `_녹음대본.txt`의 줄마다 파일 하나 (`03-02.m4a` = 3번 장면 2번 비트). wav · mp3 · m4a 모두 되고, 휴대폰 음성 메모도 된다.
`(Mina)`처럼 이름이 붙은 줄은 그 인물의 대사다. 빠진 파일이 있으면 규칙 M706이 알려 주고, 그 비트는 자막만 나간다.

### 해설 · 인물 목소리 (`data/voices.json`)

```bash
tutorkit voice show                          # 지금 설정 (해설 · look별 목소리 · 빠르기 · 발음 사전)
tutorkit voice audition                      # 목소리 10개 견본 페이지 (해설 문장 · 영어 대사 · 섞인 문장) → 듣고 고르기
tutorkit voice audition --speeds 0.9,1.0,1.1 # 빠르기도 비교
tutorkit voice set narrator M3               # 해설 목소리
tutorkit voice set girl F2,F3 --speed 1.05   # 여학생 인물 목소리 (한 이야기에 여학생이 둘이면 F2, F3 차례로)
tutorkit voice set grandpa M5 --speed 0.85   # 할아버지는 천천히
tutorkit voice set en-speed 0.9              # 영어 부분만 10% 천천히 (해설 속 영어 구절 · 인물 대사 모두)
tutorkit voice set pause 짧게                # 문장 사이 쉬는 시간: 짧게(0.10) · 보통(0.25, 기본) · 길게(0.55) 또는 0~1.5초 숫자
```

- **해설**: 내레이션(한국어 + 영어 구절)을 읽는 목소리. 기본 M4 (MAJOR 설정).
- **인물**: 이야기 장면의 대사를 읽는 목소리. 스토리보드 `cast`의 `look`(boy · girl · man · woman · grandpa · grandma)마다
  목소리 목록이 있고, 한 이야기에서 같은 look의 인물이 여럿 말하면 목록의 다음 목소리를 쓴다. 해설 목소리와도 되도록 겹치지 않게
  고른다. 인물 하나만 따로 정하려면 `cast`에 `"voice": "F3"`, `"speed": 0.9`를 적는다.
- 기본 목록(남학생 M2·M3 · 여학생 F2·F3 · 남자 어른 M1·M5 · 여자 어른 F1·F4 · 할아버지 M5·M1 · 할머니 F5·F4, 노인은 빠르기 0.9)은
  **서로 다르게 들리도록 나눠 둔 시작값일 뿐 들어 보고 고른 것이 아니다** → `voice audition`으로 듣고 `voice set`으로 고른다.
  (Supertonic 문서에는 목소리마다의 나이 · 말투 설명이 없다 — 이름의 M · F로 남성 · 여성을 짐작할 수 있을 뿐)
- 설정 파일에는 비밀값이 없어서 저장소에 들어가도 된다. 설정을 바꾸고 페이지를 다시 만들면 **바뀐 목소리의 비트만** 새로 합성한다.
- 목소리 배정은 엔진마다 따로 적힌다 (`supertonic` · `elevenlabs` 칸). `voice set` · `say` · `audition`은 지금 엔진에 적용되고,
  `--engine supertonic`처럼 다른 엔진을 고를 수 있다. 2.0.0.dev6의 파일(맨 위 `narrator` · `looks`)은 Supertonic 설정으로 읽는다.

### 유료 목소리 — ElevenLabs (Eleven v4)

가장 자연스러운 목소리가 필요할 때. 두 소리를 블라인드로 듣고 고르는 공개 순위(Artificial Analysis Speech Arena,
2026-09)에서 Eleven v4 Turbo · Eleven v4가 1 · 2위다. 다만 순위는 주로 영어 소리라 **한국어는 견본으로 확인**한다.

```powershell
tutorkit voice key                          # 처음 한 번: 입력 칸에 키 붙여 넣기(화면엔 *) → 확인 후 저장
tutorkit voice engine elevenlabs             # 엔진 바꾸기 (되돌리기: tutorkit voice engine supertonic)
tutorkit voice popular [--apply]             # 역할마다 Voice Library에서 가장 많은 사람이 추가한 목소리 (아래)
tutorkit voice library --lang ko [--gender female --age young]   # Voice Library 둘러보기 (많이 추가한 순)
tutorkit voice list --lang ko                # 내 계정의 목소리 (이름 · ID · 성별 · 나이 · 확인된 언어)
tutorkit voice set narrator "이름"            # 해설
tutorkit voice set girl "이름1,이름2"          # 인물 (look마다, 차례대로)
tutorkit voice audition                      # 설정한 목소리의 견본 페이지 (약 1,000자 — 정가 약 0.1달러)
```

1. ElevenLabs 사이트에서 가입 → 요금제(무료 요금제는 상업적 이용 불가 — 과외 수업용이면 유료, 아래 '무료 요금제로 시작해서') →
   설정의 API Keys에서 키 만들기 (키마다 크레딧 한도를 걸 수 있다 — 실수로 많이 쓰는 걸 한 번 더 막기).
2. 사이트의 **Voice Library**에서 언어를 한국어로 걸러 듣고, 해설 · 인물에 쓸 목소리를 **[Add to my voices]** → `voice list`에 나온다.
3. `voice set`이 이름을 목소리 ID로 바꿔 `data/voices.json`의 `elevenlabs`에 적는다 (이름이 여럿 맞으면 후보를 보여 줌).

**많은 사람이 고른 목소리로 한 번에** (`tutorkit voice popular`) — 선생님 결정(2026-10-10): "가장 사람들이 많이 선택한 목소리".
Voice Library(`GET /v1/shared-voices`, `sort=cloned_by_count` = 내 목소리에 추가한 사람 수)에서 역할마다 1위를 고른다.

| 역할 | 거르기 |
|---|---|
| 해설 | 한국어(`--narrator-lang ko`) |
| 남학생 · 여학생 | 영어(`--cast-lang en`) · male/female · young |
| 남자 어른 · 여자 어른 | 영어 · male/female · middle_aged |
| 할아버지 · 할머니 | 영어 · male/female · old |

- 인물은 대사 비트에서 **지문 속 영어 대사만** 읽으니 영어 목소리가 기본이다 (한국어 목소리로: `--cast-lang ko`).
- 크레딧 할증(rate) 목소리는 뺀다 (`include_custom_rates=false`), 역할끼리 겹치지 않게, 1위 다음 후보 2개도 보여 준다.
- `--apply`: 내 목소리에 추가(`POST /v1/voices/add/{public_owner_id}/{voice_id}` — Voice Library 목소리는 목소리 칸을 쓰지 않음)
  → `data/voices.json`의 `elevenlabs`에 해설 · look 목소리와 이름을 적는다. 이미 추가한 목소리는 다시 추가하지 않는다.
  키에 '보이스(Voices) 쓰기' 권한이 없으면 추가하지 않고 Voice Library ID를 그대로 저장한다
  ("You can use voices from the Voice Library directly without saving them to My Voices" — ElevenLabs 도움말).
- 고른 뒤에도 ★ `voice audition`으로 들어 보고, 바꿀 역할만 `voice set`으로.

| 항목 | 값 |
|---|---|
| 모델 | `eleven_v4` (기본, 가장 좋음) · 반값 `eleven_v4_turbo` (`tutorkit voice engine elevenlabs --model eleven_v4_turbo`) |
| 요금 (정가, 1,000자당) | v4 0.08달러 · v4 Turbo 0.04달러 → 수업 페이지 한 편(약 2,400자) 약 0.19달러 · 0.10달러 |
| 한 번에 보낼 글자 상한 | 환경 변수 `TUTORKIT_TTS_MAX_CHARS` (기본 30,000자 ≈ 12편) — 넘으면 멈춤 (실수로 큰 요금 방지) |
| 다시 사지 않기 | 받은 소리는 `이름_목소리/_api/키.요금제.mp3` — 같은 글 · 목소리 · 설정이면 다시 요청하지 않는다 (앞에 비트가 늘어도). 단 무료 요금제 때 받은 소리는 유료로 바꾸면 다시 받는다 |
| 빠르기 | ElevenLabs가 받는 0.7~1.2로 맞춘다 (역할 빠르기 × 영어만이면 en-speed) |
| 보내는 글 | 비트 하나 = 요청 하나. 한국어 · 영어를 나누지 않고 한 번에(한 목소리로 이어 읽음), 숫자 · 기호 · 발음 사전은 읽는 말로 바꿔서 |
| 말투 | 대사 비트의 `tone`(예: `whispers`)을 v3 · v4의 오디오 태그 `[whispers]`로 앞에 붙인다 |

- 명령이 끝나면 `새로 보낸 글 2,410자 · 요청 27번 · 정가 약 $0.19`처럼 이번 비용을 알려 준다. 실제 청구는 요금제 · 할인에 따른다.
- 보낸 글(지문 · 해석)은 ElevenLabs 계정의 생성 기록에 남는다 (기록을 끄는 기능은 엔터프라이즈 전용). 학생 별칭 · 기록은 보내지 않는다.
- 키는 `ELEVENLABS_API_KEY` 환경 변수로만 받는다. `tutorkit voice key`가 입력 칸(화면엔 `*`)으로 받아 ElevenLabs에 확인한 뒤
  사용자 환경 변수에 저장한다 (Windows: setx와 같은 곳 — 저장한 값을 먼저 쓰므로 이미 열린 창에서도 바로).
  **키를 명령어에 직접 쓰지 않는다** — PowerShell 기록에 남는다. `tutorkit voice show` · `tutorkit doctor`는 키가 있는지만 보여 준다.
- 키가 채팅 · 화면 캡처 · 저장소에 들어갔다면 ElevenLabs의 API 키 화면에서 **바로 지우고** 새로 만든다.
- 새 키는 기본으로 권한이 제한돼 있다. tutorkit이 쓰는 권한: 텍스트 음성 변환(Text to Speech) 접근 · 보이스(Voices) 읽기
  (Voice Library 목소리를 내 목소리에 추가까지 하려면 쓰기) · 사용자(User) 접근(요금제 확인). 바꾸기: 개발자 → API 키 → ⋯ → 편집.
- 크레딧이 떨어지거나 인터넷이 끊기면 `auto`는 Supertonic(없으면 자막)으로 계속 만들고 까닭을 알려 준다.

#### 무료 요금제로 시작해서 나중에 유료로

무료 요금제로 먼저 들어 보고 나중에 유료로 바꿔도 된다. 다만 ElevenLabs 이용 조건 때문에 **순서**가 중요하다 (2026-10 확인).

| 무료 요금제 | 내용 |
|---|---|
| 상업적 이용 | 불가 ("The free plan does not include a commercial license and cannot be used for any commercial purpose"). 과외 수업 자료는 상업적 이용으로 보고 유료에서 만든다 (우리 판단 — 애매하면 ElevenLabs에 문의) |
| 나중에 유료로 바꾸면 | 무료 때 만든 소리는 **그대로 상업적 이용 불가** ("Content created outside of a paid subscription (before or after) cannot be used commercially") → 수업에 쓰려면 유료에서 다시 만든다. 유료 때 만든 소리는 계속 쓸 수 있다 |
| API로 쓸 수 있는 목소리 | Voice Library 목소리는 무료 요금제에서 API로 못 쓴다 → tutorkit으로는 기본 목소리만. 기본 목소리는 2026-12-31에 없어지고 새 목소리로 바뀐다고 공지됨 |
| 양 | 월 1만 크레딧 — API 요금 페이지 기준 v4 1만 자(Turbo 2만 자) ≈ 수업 페이지 4편 |
| 공개할 때 | 제목에 "elevenlabs.io" 또는 "11.ai" (우리는 기출 때문에 공개하지 않는다) |

추천 순서:

1. 무료로 가입해 **사이트에서** Voice Library의 한국어 목소리를 들어 본다 (유료 전용 표시가 없는 목소리). 우리 지문 한두 줄을
   사이트의 Text to Speech에 붙여 들어 봐도 된다 — 이 소리는 혼자 듣는 시험용.
2. 그동안 학생 수업은 Supertonic(무료 · PC 안)으로 만든다.
3. 목소리가 정해지면 유료 요금제(Starter부터 상업적 이용 허락)로 바꾸고 → 키 → `voice set` → 수업 페이지.
   2026-10 요금 페이지: Starter 월 6달러, API 정가(v4 1,000자 0.08달러)로 계산하면 v4 약 7.5만 자 ≈ 수업 페이지 30편 (계산값 —
   할인 기간에는 더 많이 표시됨).

tutorkit이 지켜 주는 것:

- 새로 받을 때 요금제를 확인한다 (`GET /v1/user/subscription` — 크레딧 들지 않음, 필요할 때만 실행마다 한 번).
  받은 소리 이름에 그때 요금제를 붙인다 (`_api/키.free.mp3` · `키.paid.mp3`).
- 무료 요금제 소리가 들어가면 명령 끝에 알리고 수업 페이지에 표시해 둔다 → `tutorkit web assign`이 그 페이지를 올리지 않는다
  (내 기기에서 시험으로만 보려면 `--free-voice-ok`).
- 유료로 바꾼 뒤 같은 명령을 다시 실행하면 **무료 때 받은 소리만** 다시 받는다 (유료 때 받은 소리는 그대로 — 요금제를 묻지도 않아서
  인터넷 없이도).
- 요금제를 못 읽으면(키 권한 범위 · 인터넷) `unknown`으로 적고 알린다 — 유료로 확인되면 그 소리도 다시 받는다.
- `tutorkit voice show`에 요금제 · 이번 기간 사용량 · 다시 채워지는 날. 무료 요금제면 `voice list`에도 한 줄 안내.

### 발음 · 말 빠르기

```bash
tutorkit voice say "정답은 ① `less`! 5번 문장에서 나와요."      # 한 줄만 바로 듣기 (어떻게 나눠 읽는지도 보여 줌)
tutorkit voice say "What if I forget everything?" --as girl     # 인물 목소리로 (--as M3처럼 목소리 이름도 됨)
tutorkit voice fix "Mr. Kim" "Mister Kim"                       # 발음 사전 — 모든 대본에 적용
tutorkit voice fix                                              # 사전 목록 · --remove로 빼기
```

- **읽을 글 다듬기** (자동): 한국어는 `ko`, 영어 구절(`` `백틱` ``)과 한글 속 영어 낱말은 `en`으로 나눠 읽고 이어 붙인다.
  숫자·기호는 읽는 말로 — ①→일 번, ②와→이 번과, ①~⑤→일 번부터 오 번, 2번 문장→이 번 문장, 1~4번→일 번부터 사 번,
  4문제→네 문제, 30%→삼십 퍼센트, 한글 속 알파벳 한 글자→이름 ((A)-(C)-(B)→에이, 씨, 비), 괄호·가운뎃점은 쉼.
  영어 줄임말은 풀어서 — Mr.→Mister, Mrs.→Missus, Ms.→Miz, Dr.→Doctor, e.g.→for example, i.e.→that is, etc.→et cetera.
- **발음 사전**(`voice fix`): 여러 대본에 나오는 말을 한 번에 고친다. 영어 낱말은 대소문자 상관없이 낱말 단위로, 한글은 글자 그대로
  바꾼다. 영어를 한글 소리로 바꾸면(`Mina` → `미나`) 그 부분은 한국어 목소리로 읽는다.
- 비트 하나만 고칠 때는 대본 JSON의 그 비트에 `"spoken": "읽을 글"` (화면 글은 그대로).
- **말 빠르기**: 해설 · look마다 `--speed`(0.7~1.5), 영어 부분만 `en-speed`(0.7~1.3). 최종 빠르기 = 역할 빠르기 × (영어면 en-speed).
- **문장 사이 쉬는 시간**(`pause`, 2.0.0.dev18): 문장(비트)마다 따로 만든 소리를 이어 붙일 때 더하는 무음. 보통(0.25초)이면 문장 사이가 약 0.36초,
  장면 끝에 머무는 시간도 0.6초 → 약 0.43초 (사라지는 효과 0.28초는 지킴). **길게(0.55초)는 dev17까지의 간격**(문장 사이 0.66초 ·
  장면 사이 1.86초)이라 소리가 문장마다 끊겨 들리면 짧게로. 이어 붙이는 방식만 바뀌어서 이미 받은 목소리는 그대로 쓰고
  (ElevenLabs 요금 없음), 바꾼 뒤 수업 페이지를 **다시 만들어야** 적용된다 (이미 배정한 페이지는 저장된 소리 그대로).
  소리 조각의 앞 6ms · 뒤 30ms는 서서히 키우고 줄여 '딱' 끊기지 않게 한다 (`audio.fade_edges`).

| 설정 | 값 (MAJOR 정리 문서와 같게) |
|---|---|
| 모델 · 해설 목소리 | supertonic-3 · M4 (M1~M5 · F1~F5 — 바꾸려면 `voice set narrator`) |
| 속도 · 단계 | 1.0 · 16 |
| 시드 | 1000 + 비트 번호 (목소리가 있는 비트를 0부터 센 순서) — 같은 글이면 같은 소리 |
| 무음 자르기 | −45 dB 아래를 무음으로 보고 말 앞 30ms · 뒤 80ms만 남김 |
| 음량 | 클립마다 RMS −20 dBFS (봉우리가 넘치면 덜 키움) |
| 타이밍 | 비트 시작 → 목소리 0.10초 뒤, 목소리 끝 → 0.15초 뒤 다음 비트 (`pause` 보통 0.25초 — 소리 조각 양 끝의 무음 0.11초가 더해져 문장 사이 약 0.36초) |

- **목록**(`이름_목소리/manifest.json`): 비트마다 읽은 글 · 나눈 조각 · 목소리 · 말하는 인물 · 길이 · 말 빠르기(음절/초), 그리고
  이번 대본의 인물 배정(`cast`). 3.8 미만(느림)·9.5 초과(빠름)이거나 합성기가 모르는 글자를 뺐으면 명령이 `!`로 알려 준다.
- 읽을 글 · 목소리 · 설정이 같으면 다시 만들지 않는다 (대본 한 줄을 고치면 그 비트만 새로).
  2.0.0.dev6부터 저장 형식이 바뀌어, 처음 한 번은 모든 비트를 다시 만든다.
- 마스코트 입 모양은 해설 목소리에만 맞춰 움직인다 (대사는 인물이 말함).
- Anaconda에 들어 있는 오래된 brotli(1.2.0 미만)는 MAJOR 때와 같은 방법으로 자동으로 피해 간다 (없는 것으로 취급).

**새 목소리 방식**은 `video/voice.py`의 `Voice`를 상속해 `audio_for(장면, 비트, 문장, speaker, tone) → 음성 파일 경로`만 구현하면 된다
(`speaker` = 대사 인물 ID, 해설이면 빈칸. 대본 전체를 보고 정할 것은 `prepare(script)`에서). 화면·자막·타이밍은 그대로 따라온다.
API 키가 필요한 서비스라면 키는 환경 변수로만 받고 저장소·대본·채팅에 남기지 않는다.

## 8. 규칙 (M7xx)

| ID | 규칙 | 심각도 |
|---|---|---|
| M701 | 대본 구조 — 동작마다 화면에 대상이 있다 (없는 형광펜 구간·줄·퀴즈·그림 단계·인물을 가리키지 않음) | error |
| M702 | 한 화면 읽을 거리 — 문장 45단어 · 줄 7개 · 카드 3장 · 내레이션 120자 이내 | warn |
| M703 | 길이 — 보충 6분 · 내용 애니메이션 8분 · 지문 해설 12분 이내 | warn |
| M704 | 퀴즈·질문 — 선택지가 서로 다르고 정답 번호가 선택지 안에 | error |
| M705 | 화면 넘침 — 모든 장면 · 말풍선 · 질문 카드가 화면 안에 (글자 58%까지 자동 맞춤 후) | error |
| M706 | 녹음 파일이 빠진 비트 | warn |
| M707 | 대사 비트 — 말하는 인물(`speaker`)이 그 장면에 있고, 비트 글이 그 인물의 대사 | error |
| M711 | 스토리보드 문장 범위 — 지문 안에서 차례대로, 겹치지 않게 (`steps` · `ask.after`도) | error |
| M712 | 스토리보드 질문 — 정답이 선택지 안 · 선택지가 서로 다름 | error |
| M713 | 질문의 근거(`why`)는 지문 문장 번호를 들어서 | warn |
| M714 | 이야기 장면 — 등장인물은 `cast`에, 대사(`say`)는 지문 원문 그대로 | error |
| M715 | 그림 속 글은 짧게 — 제목 16자 · 꼬리표 12자 · 카드 30자 | warn |

M701~M707은 대본을 만들 때, M711~M715는 지문 데이터 검사(`tutorkit check`)에서 돈다.
error가 있으면 만들지 않는다. 끄려면 `--ignore M702`처럼 (지문 규칙은 지문의 `rules_ignore`에).

## 9. 만드는 원리 · 속도

```
대본 ─▶ 타임라인(비트마다 시각) ─▶ HTML 한 장 (video.html.j2 + video.css + video.js)
                                     │  seek(t): 시각 t의 화면을 계산 (CSS 애니메이션·타이머 없음)
                                     ▼
                          Chromium(Playwright)으로 프레임마다 찍기 ─▶ ffmpeg ─▶ mp4
                                     ▲
                 효과음 합성 + 녹음 ──┘ (같은 타임라인 → 소리와 화면이 맞음)
```

- **결정적**: 같은 대본이면 몇 번을 만들어도 같은 영상. 화면이 안 바뀐 프레임은 다시 찍지 않고 앞 프레임을 쓴다
  (자작 지문 해설에서 약 70%가 재사용).
- 측정 (2코어 클라우드 환경): 자작 지문(8문장) 해설 4분 32초 → 1080p 30fps 약 3분, `--preview` 약 1분, `--stills` 약 4초.
  코어가 많은 컴퓨터는 `--workers 2`~`4`로 더 빨라진다. 수업 페이지(`--play`)는 프레임을 찍지 않아 몇 초면 끝난다
  (화면 넘침 검사에만 브라우저를 잠깐 씀 — Playwright가 없으면 검사를 건너뛰고 페이지는 만든다).
- 수업 페이지는 같은 HTML을 `player.js`가 실시간으로 돌린다: 시각 t를 흘리다가 질문(`count` 비트)에서 멈추고,
  답을 누르면 `answer` 비트로 건너뛴다. 화면은 1920×1080 무대를 기기 크기에 맞춰 줄인 것.
- ffmpeg는 시스템에 있으면 그것을, 없으면 imageio-ffmpeg에 들어 있는 것을 쓴다.

## 10. 글꼴 · 디자인

- 글꼴은 인쇄물과 같다 (한글 Noto Sans CJK KR, 영어 DejaVu Serif). 없으면 맑은 고딕·Georgia로 대체되어 줄바꿈이
  조금 달라질 수 있지만, 자동 맞춤과 M705가 넘침을 막는다.
- 색은 인쇄물의 먹색·회색에 화면용 강조색 하나(형광펜 노랑)만 더했다 → `video.css`의 `--accent`.
- 마스코트는 `video_mascot.svg`(부품 id를 `video.js`가 움직임), 움직임 종류·길이는 `video.js`의 `ANIM`·`DUR`.
- 디자인을 바꿀 때는 인쇄물과 같이 **선생님 확인 후** — `--stills` 미리보기 시트로 먼저 보여 준다.
