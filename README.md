# tutorkit — 과외 자료 제작 툴킷

김병무 × Claude가 함께 만들어 온 수능·내신 영어 과외 자료의 **제작 방식 전체를 코드로 고정한 툴킷**입니다.
지문을 데이터(JSON)로 정리하면, **규칙으로 검수**한 뒤 흑백 인쇄용 PDF와 설명 영상을 만듭니다.

```
기출 PDF ──extract──▶ 원문·해석 ──(Claude와 작성)──▶ 지문 JSON ──check──▶ 규칙 검수
                                                         │
                         ┌───────────────────────────────┼──────────────────────┐
                         ▼                               ▼                      ▼
                  내신 대비 자료 PDF               변형 문제 PDF + 문항 JSON    어휘 시험지 PDF
                  (학생용 · 교사용)                (학생용 · 교사용)
                                                         │ --bank
                                                         ▼
                                  문항 은행 → 학생 답 기록 → 리포트 → 다음 수업 제안
                                                                    │
                     지문 JSON ─────────────────────────────────────┴──▶ 설명 영상 (mp4)
                                                       지문 해설 · 놓친 포인트 보충
```

| 명령 | 결과물 |
|---|---|
| `tutorkit naesin` | 내신 대비 지문 분석 자료 — 01 완성 지문 + 핵심 정리 / 02 문장별 원문·해석 / 03 어법·어휘 출제 포인트 |
| `tutorkit variant` | 변형 문제 12유형 — 어법·어휘(밑줄·네모), 순서, 삽입, 빈칸, 주제·제목·요지 등, 요약문, 무관한 문장, 서술형(어법 고치기·배열 영작) |
| `tutorkit record` · `report` · `recommend` | 학생 답 기록 → 자동 채점 → 유형·어법 영역별 리포트(PDF) → 다음 수업 제안 |
| `tutorkit video` | 설명 영상(16:9 mp4) · 누르는 수업 페이지 — 지문 전체 해설 · 학생이 놓친 포인트 보충 · 지문 내용 애니메이션(개념 그림 · 이야기 연기). 질문에서 학생이 답을 눌러야 넘어가고, 결과 줄을 `record`로 기록 |
| `tutorkit web` | 웹 서비스 — 학생별 코드로 들어와 수업 페이지·변형 숙제를 하고, 했는지 안 했는지·답·다시 본 기록이 자동으로 쌓임. 홈 화면에 추가하는 웹 앱 + 새 과제·마감 알림, 학습 분석 DB (대시보드 + `sync`로 리포트 연결) |
| `tutorkit vocab` | 어휘 시험지 — 빈칸형·동의어형 + 교사용 정답 쪽 |
| `tutorkit check` | 데이터 규칙 검사만 (PDF 없음) |
| `tutorkit extract` | 기출 문제지(2단)·해설지(3단) PDF에서 문항 원문·[해석]·정답표 추출 |
| `tutorkit rules` | 규칙 목록 — 자료 제작 원칙을 검사 가능한 규칙으로 고정한 것 |

---

## 1. 설치

Python 3.10 이상이 필요합니다.

```bash
git clone https://github.com/<계정>/TUTORKIT.git
cd TUTORKIT
pip install -e ".[dev]"
tutorkit doctor          # WeasyPrint와 글꼴 확인
```

- **PDF 엔진(WeasyPrint)** 은 Pango 라이브러리가 필요합니다. 운영체제별 설치는 WeasyPrint 공식 문서의
  설치 안내를 따릅니다. (Ubuntu: `libpango-1.0-0 libpangoft2-1.0-0`)
  - **Windows**: [MSYS2](https://www.msys2.org)를 기본 경로(`C:\msys64`)에 설치 → 시작 메뉴의 **MSYS2 UCRT64** 창에서
    `pacman -S mingw-w64-ucrt-x86_64-pango`. WeasyPrint가 `C:\msys64\ucrt64\bin`을 자동으로 찾습니다.
    다른 경로라면 환경 변수 `WEASYPRINT_DLL_DIRECTORIES`에 그 `bin` 폴더를 지정합니다.
    (doctor의 `cannot load library 'libgobject-2.0-0'`은 이 단계가 빠졌다는 뜻)
- **글꼴**: 한글 `Noto Sans CJK KR`, 영문 `DejaVu Serif`. (Ubuntu: `fonts-noto-cjk fonts-noto-cjk-extra fonts-dejavu-core`)
  다른 글꼴로 대체되면 줄바꿈이 달라져 1쪽 자동 맞춤 결과가 바뀔 수 있으니 `tutorkit doctor`로 꼭 확인하세요.
  - **Windows·Mac**: [Noto Sans CJK KR](https://github.com/googlefonts/noto-cjk/releases/download/Sans2.004/07_NotoSansCJKkr.zip),
    [DejaVu](https://github.com/dejavu-fonts/dejavu-fonts/releases/download/version_2_37/dejavu-fonts-ttf-2.37.zip)를
    받아 압축을 풀고 글꼴 파일을 **모든 사용자용으로 설치**합니다 (내 계정에만 설치하면 PDF 엔진이 못 찾을 수 있음).
- **설명 영상**(선택): `pip install -e ".[video]"` 후 `python -m playwright install chromium`. 영상을 안 만들면 필요 없고,
  PDF 엔진이 없어도 영상은 만들어집니다.
- **Anaconda**를 쓰면 base 환경의 다른 패키지와 버전이 부딪힐 수 있습니다 (예: base의 streamlit은 Pillow 12 미만,
  tutorkit의 pdfplumber는 Pillow 12.2 이상을 요구). tutorkit 전용 환경을 권장합니다:
  `conda create -n tutorkit python=3.12` → `conda activate tutorkit` → 그 안에서 설치.

## 2. 빠른 시작

```bash
# 데이터 검사 (규칙 위반을 ✗/! 로 보여 줌)
tutorkit check examples/naesin

# 내신 대비 자료 — 학생용·교사용 PDF (검사 실패 시 중단)
tutorkit naesin examples/naesin -o out --name 2학기기말

# 변형 문제 — 유형과 시드 지정 (같은 시드면 같은 문항)
tutorkit variant examples/original -o out --name 망각-변형 \
    --types grammar,vocab,grammar-abc,order,insert,blank,grammar-fix --seed 1

# 어휘 시험지
tutorkit vocab examples/vocab/day29-39_t1.json -o out/vocab_t1.pdf

# 기출 PDF에서 필요한 문항만 추출 (정답표는 이미지로 눈으로 확정)
tutorkit extract 문제지.pdf 해설지.pdf --q 21,29,32 --exam "2022.11 고1" -o raw/2211.json --keyimg raw/2211_key.png
tutorkit naesin data/ -o out --source "raw/*.json"     # 원문 대조(S201)까지

# 문항 은행 · 학생 기록 (자세히: docs/BANK.md)
tutorkit variant data/2학기/ -o out --name 민지-10월1주 --types grammar-abc,order --seed 1 --bank
tutorkit record 민지 2026-10-03_민지-10월1주_s1 "③① 2/3"
tutorkit report 민지 --pdf out/민지_리포트.pdf --pool examples/naesin

# 설명 영상 (자세히: docs/VIDEO.md) — --stills로 정지 화면부터 확인
tutorkit video passage examples/original/01_forgetting.json -o out --stills
tutorkit video passage examples/original/01_forgetting.json -o out
tutorkit video review 민지 --pool examples/naesin -o out
tutorkit video anim examples/original/02_first_speech.json -o out --bank   # 누르는 수업 페이지
tutorkit record 민지 "2026-10-06_02_first_speech_s1 ①①①"                  # 학생이 보낸 결과 줄
```

출력 폴더에는 PDF와 함께 `이름_report.json`(규칙 검사 결과), 변형 문제는 `이름_questions.json`(생성 문항 데이터)이 저장됩니다.
레이아웃 규칙을 통과하지 못한 PDF는 파일 이름에 `_검수실패`가 붙어 실수로 배포되지 않습니다.

## 3. 작업 순서와 확인 지점 (Claude와 함께 할 때)

자료는 아래 순서로 만들고, **★ 단계에서는 반드시 멈추고 선생님의 확인을 받습니다.**

1. **원본 확보** — 문제지·해설지 PDF 매칭, `extract`로 문항 추출, 정답은 정답표 *이미지*로 확정
2. ★ **구성 결정** — 넣을 섹션, 원문 상태(정답 반영 여부), 학생용/교사용 분리, 변형 유형
3. ★ **샘플 1지문** — 레이아웃·간격·양을 보고 수정 (디자인은 데이터와 분리되어 있어 수정이 싸다)
4. **전체 데이터 작성** — 지문마다 JSON 1개 ([데이터 형식](docs/DATA_FORMAT.md))
5. **자동 검수** — `tutorkit check` 통과 전에는 PDF를 만들지 않는다
6. ★ **변형 문제 확인** — 자동 추정한 순서 경계·삽입 문장(V505 경고)은 선생님이 확인
7. ★ **최종 확인 후 배포**

## 4. 규칙 — 원칙을 코드로

자료 제작 원칙은 모두 고정 ID가 붙은 규칙입니다. 전체 목록: [docs/RULES.md](docs/RULES.md)

| 범주 | 예 |
|---|---|
| D 데이터 | 번호표·출제 포인트 짝, 해석 누락, 출제 포인트 5~6개, 데이터에 HTML 금지, 시간표 금지 |
| S 원문 대조 | 정답 반영 부분을 뺀 모든 영어가 기출 원문과 글자 그대로 같은지 |
| P 출처·배포 | 기출·교과서 지문은 배포용 빌드(`--profile distribute`)에서 자동 차단 |
| L 레이아웃 | 02는 2쪽째, 03은 마지막 한 쪽 / 무채색만 / 지문 테두리 박스 금지 / 넉넉한 여백 / 정답은 풀이 쪽에만 |
| V 변형 문제 | 선지 5개·정답 1개, 표지 개수, 정답 번호 3연속 금지·쏠림 방지 |
| W 어휘 시험지 | 빈칸형 선지는 모두 범위 단어, 정답·밑줄 단어 중복 금지 |
| M 설명 영상 | 대본 동작마다 화면 대상, 한 화면 읽을 거리, 영상 길이, 퀴즈 정답, 화면 넘침, 빠진 녹음, 스토리보드(범위·질문·대사·글 길이) |

**error**는 PDF·영상을 만들지 않고, **warn**은 만들되 알립니다. 예외가 꼭 필요하면 지문 JSON에
`"rules_ignore": ["D106"]`과 `"note": "사유"`를 함께 적습니다.

## 5. 변형 문제

출제 포인트(03)를 그대로 재활용해 수능형 문항을 만듭니다. 데이터가 모자라면 **무엇을 몇 개 더 작성하면 되는지** 알려 줍니다.
자세한 내용: [docs/VARIANTS.md](docs/VARIANTS.md)

| 유형 | 형식 | 필요한 데이터 |
|---|---|---|
| `grammar` / `vocab` | 밑줄 5지선다 (어법상 틀린 것 / 문맥상 적절하지 않은 것) | 어법·어휘 포인트 5개 |
| `grammar-abc` / `vocab-abc` | 네모 (A)(B)(C) 조합 | 포인트 3개 |
| `order` | 주어진 글 + (A)(B)(C) 순서 | 문장 4개 이상 (경계 지정 권장) |
| `insert` | 주어진 문장 + ( ① )~( ⑤ ) | 문장 6개 이상 (뺄 문장 지정 권장) |
| `blank` | 빈칸 5지선다 | 정답 표현 + 오답 4개 (직접 작성) |
| `mc` | 주제·제목·요지·주장·내용 일치/불일치 | 선지 5개 (직접 작성) |
| `summary` | 요약문 완성 (A)(B) | 요약문 + 정답 쌍 + 오답 쌍 4개 (직접 작성) |
| `irrelevant` | 전체 흐름과 관계없는 문장 | 끼울 위치 + 무관한 문장 (직접 작성) |
| `grammar-fix` | 서술형: 어법상 틀린 부분 찾아 고치기 | 어법 포인트 2개 이상 |
| `arrange` | 서술형: 우리말에 맞게 단어 배열 | 6~20단어 문장 (지정 권장) |

## 6. 문항 은행 · 학생 기록

수업에 쓴 세트를 `--bank`로 저장하고, 수업 후 학생 답을 `record`로 기록하면 바로 채점됩니다.
`report`는 유형·어법 영역(수일치·관계사 등)별 정답률과 놓친 포인트를 보여 주고(교사용 PDF 포함),
`recommend`는 약한 유형·영역과 아직 안 푼 지문을 골라 실행할 명령까지 제안합니다. 결정은 선생님이 합니다.

원본은 `data/sets/*.json`(세트)과 `data/records/*.jsonl`(학생 답)이라는 텍스트 파일이고 git으로 관리됩니다.
조회용 SQLite 색인은 그 파일들에서 자동으로 다시 만듭니다. 자세히: [docs/BANK.md](docs/BANK.md)

## 7. 설명 영상

수업에서 설명이 부족했던 부분을 지문 데이터로 만든 짧은 애니메이션으로 보충합니다. 자세히: [docs/VIDEO.md](docs/VIDEO.md)

- `video passage` — 지문 전체 해설: 흐름 → 문장별 해석·형광펜·포인트 카드 → 확인 퀴즈 → 정리
- `video review` — 학생 기록에서 놓친 포인트만: 다시 풀기(3·2·1) → 정답과 근거 → 문장 전체 → 체크리스트
- `video anim` — 지문 내용 애니메이션: 스토리보드(`anim`)대로 개념 그림(설명문) · 이야기 연기(일화) + 예측·확인 질문
- `--play` — 누르는 수업 페이지(HTML 한 장): 질문에서 답을 눌러야 넘어가고, 끝의 결과 줄을 `tutorkit record`로 기록
- 목소리: Supertonic이 깔려 있으면 자동으로 합성 목소리(MAJOR와 같은 방식, `pip install supertonic`), 아니면 말풍선 자막 + 효과음.
  `--voice recorded:폴더`로 선생님 녹음도 됩니다. 이야기의 **인물 대사는 인물마다 다른 목소리**로 (`cast`의 look에 맞춰 자동)
- `tutorkit voice` — 목소리 견본 듣기(`audition`) · 해설/인물 목소리와 빠르기 고르기(`set`) · 한 줄 들어 보기(`say`) · 발음 사전(`fix`)
- 유료 목소리 **ElevenLabs v4**(`tutorkit voice engine elevenlabs`, 키는 `tutorkit voice key`로 환경 변수 `ELEVENLABS_API_KEY`에) — 대사 말투(`tone`)까지,
  받은 소리는 캐시해 같은 글을 다시 사지 않음 · 실패하면 Supertonic으로 계속 · 무료 요금제 소리는 표시하고 올리지 않음
  (유료로 바꾸면 그 소리만 다시 받음 — docs/VIDEO.md '무료 요금제로 시작해서')
  · `tutorkit voice popular --apply`로 역할마다 Voice Library에서 가장 많이 추가된 목소리를 한 번에
- **폰에서 다 관리** — 대시보드 [만들기]에서 지문 JSON 올리기 → 서버가 수업 페이지(목소리) · 변형 숙제를 만들고 →
  미리보기 → 배정, [목소리] · 학생 [리포트] → 보강 숙제 (docs/WEB.md 2절의 2). 처음 한 번 `tutorkit web secret` → `fly deploy`
- **모의고사 PDF에서 가져오기** — 문제지 · 해설지 PDF + 번호를 올리면 서버가 원문 · [해석]을 뽑고 Claude API가 지문 데이터
  (출제 포인트 · 변형 · 스토리보드)를 씀. 원문 · 해석은 PDF와 글자 그대로 대조(S201 · S202)해 고쳐 쓰게, 한 달 상한 ·
  `AI 작성` 표시 · 선생님 확인(★) (docs/WEB.md 2절의 3). 키는 `tutorkit ai key` → `tutorkit web secret`
- 내레이션은 데이터(해석·근거·요지)에 있는 말만 씁니다. 대본 JSON을 확인·수정한 뒤 `video render`로 만듭니다 (★).
  다른 음성 방식은 `Voice` 부품 하나만 추가하면 됩니다.

### 웹 서비스 — 링크로 보내고, 했는지 확인하고, 데이터로 쌓기

자세히: [docs/WEB.md](docs/WEB.md) (Fly.io 도쿄 설치 · PythonAnywhere 안내 포함)

- 학생: 링크 → 코드 한 번 → 내 과제 → 수업 페이지 · 변형 숙제 (기록은 자동 전달, 숙제는 서버가 채점하고 제출 뒤에만 정답)
- 웹 앱: 홈 화면에 추가하면 앱처럼 열리고, [알림 켜기]를 누른 기기는 새 과제 · 마감 전날 알림을 받음 (스토어 · 심사 없음)
- 선생님: 대시보드 `/t`에서 과제별 완료 · 하는 중 · 안 함, 점수, 다시 본 횟수, 문항별 정답률 · [안 한 학생에게 알림] · 학생 추가와 코드 재발급
- PC: `tutorkit web assign 파일 --students 민지,현우` → 링크 + 알림 (지문 파일을 주면 수업 페이지를 만들어서) · `tutorkit web status` ·
  `tutorkit web sync` → `tutorkit report`
- 휴대폰 · 아이패드 기본: 큰 버튼(44px+) · 수업 페이지 아래 칸에 지금 읽는 영어 문장 · 가로 화면의 작은 선택지는 실제 크기 버튼으로
- DB 두 개: 운영 DB(학생별 시도 → `data/records`) + **학습 분석 DB**(모든 행동, 별칭 없이 학생 ID — 어떤 콘텐츠가 도움이 되는지
  판단하는 데 씀, sync하면 `data/analytics/`)

## 8. 폴더 구조

```
src/tutorkit/
  model.py  markup.py  io.py      데이터 모델 · 마크업 파서 · 읽기/쓰기/v1 변환
  rules/                          규칙 엔진 (data · source · license · layout · variant · vocab)
  render/   templates/            Jinja2 템플릿 + CSS → WeasyPrint
  variants/                       변형 문제 생성기 (12유형)
  tags.py  bank.py  report.py     어법 영역 태그 · 문항 은행·학생 기록 · 리포트·제안
  video/                          설명 영상 · 수업 페이지 (대본 · 그림 · 목소리 · 타임라인 · 효과음 · 렌더링)
  web/                            웹 서비스 (Flask · SQLite 두 개 — 학생 코드 · 과제 · 기록 · 알림 · 웹 앱 · 학습 분석 DB · API)
  extract.py  vocab.py  cli.py
examples/naesin/                  실제 수업에 쓴 내신 12지문 (2021~2022 고1 학평)
examples/original/                자작 지문 (저작권 걱정 없는 예시 · 변형 데이터 포함)
examples/vocab/                   어휘 시험지 7회분 (DAY 29~39)
data/                             문항 은행·학생 기록 (수업에 쓰면서 쌓임, 비공개 저장소 전제)
docs/                             설계 · 데이터 형식 · 규칙 · 변형 문제 · 문항 은행 · 설명 영상 · 웹 서비스 · 로드맵
Dockerfile  fly.toml              웹 서비스 배포 (Fly.io 도쿄) — PythonAnywhere는 docs/WEB.md
tests/                            pytest (빠른 테스트 + 렌더링 테스트)
```

## 9. 개발

```bash
pytest -m "not slow"        # 빠른 테스트 (약 1초)
pytest                      # PDF·영상 렌더링 포함 전체 (약 3분)
ruff check src tests
tutorkit rules --md > docs/RULES.md   # 규칙을 바꾸면 문서도 다시 생성 (CI가 확인)
```

GitHub Actions가 push마다 테스트·린트·예시 데이터 검사를 돌립니다. 설계 배경은 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
앞으로의 계획은 [docs/ROADMAP.md](docs/ROADMAP.md)에 있습니다.

## 10. 저작권 · 개인정보 메모 (법률 자문 아님)

- 저작권법 제32조는 시험을 위한 복제를 허용하지만 **영리 목적은 제외**합니다. 기출 문제를 문제집·참고서 등에
  싣는 것은 이 면책에 해당하지 않는다는 것이 정부 법령정보(찾기쉬운 생활법령) 설명입니다.
- 2024년에는 평가원이 기출 문제(시·소설 포함)를 홈페이지에 게시한 것도 공정이용이 아니라는 판결이 확정되었다고 보도되었습니다.
- 그래서 이 툴킷은 지문마다 `license`를 둡니다. 기출·교과서 지문(`restricted`)은 **본인 수업용 가공**에만 쓰고,
  판매·공유용은 `--profile distribute`로 빌드해 자작(`original`)·이용 허락(`licensed`) 지문만 통과시킵니다 (규칙 P302).
- 정식 서비스 전에는 출판사·출제 기관과의 이용 허락과 법률 검토가 필요합니다.
- 설명 영상도 같습니다 — 기출 원문이 들어간 영상은 공개 업로드하지 말고 해당 학생에게만 전달합니다.
- 학생 기록에는 실명 대신 **별칭**을 씁니다.
- **이 저장소는 기출 원문과 학생 기록을 담고 있으므로 비공개(private)로 유지합니다.**

---
버전 2.0.0.dev2 · [변경 기록](CHANGELOG.md)
