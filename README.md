# tutorkit — 과외 자료 제작 툴킷

김병무 × Claude가 함께 만들어 온 수능·내신 영어 과외 자료의 **제작 방식 전체를 코드로 고정한 툴킷**입니다.
지문을 데이터(JSON)로 정리하면, **규칙으로 검수**한 뒤 흑백 인쇄용 PDF를 만듭니다.

```
기출 PDF ──extract──▶ 원문·해석 ──(Claude와 작성)──▶ 지문 JSON ──check──▶ 규칙 검수
                                                         │
                         ┌───────────────────────────────┼──────────────────────┐
                         ▼                               ▼                      ▼
                  내신 대비 자료 PDF               변형 문제 PDF + 문항 JSON    어휘 시험지 PDF
                  (학생용 · 교사용)                (학생용 · 교사용)
```

| 명령 | 결과물 |
|---|---|
| `tutorkit naesin` | 내신 대비 지문 분석 자료 — 01 완성 지문 + 핵심 정리 / 02 문장별 원문·해석 / 03 어법·어휘 출제 포인트 |
| `tutorkit variant` | 변형 문제 — 어법·어휘(밑줄·네모), 글의 순서, 문장 삽입, 빈칸, 서술형 어법 고치기 |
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
- **글꼴**: 한글 `Noto Sans CJK KR`, 영문 `DejaVu Serif`. (Ubuntu: `fonts-noto-cjk fonts-noto-cjk-extra fonts-dejavu-core`)
  다른 글꼴로 대체되면 줄바꿈이 달라져 1쪽 자동 맞춤 결과가 바뀔 수 있으니 `tutorkit doctor`로 꼭 확인하세요.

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

**error**는 PDF를 만들지 않고, **warn**은 만들되 알립니다. 예외가 꼭 필요하면 지문 JSON에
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
| `grammar-fix` | 서술형: 어법상 틀린 부분 찾아 고치기 | 어법 포인트 2개 이상 |

## 6. 폴더 구조

```
src/tutorkit/
  model.py  markup.py  io.py      데이터 모델 · 마크업 파서 · 읽기/쓰기/v1 변환
  rules/                          규칙 엔진 (data · source · license · layout · variant · vocab)
  render/   templates/            Jinja2 템플릿 + CSS → WeasyPrint
  variants/                       변형 문제 생성기
  extract.py  vocab.py  cli.py
examples/naesin/                  실제 수업에 쓴 내신 12지문 (2021~2022 고1 학평)
examples/original/                자작 지문 (저작권 걱정 없는 예시 · 변형 데이터 포함)
examples/vocab/                   어휘 시험지 7회분 (DAY 29~39)
docs/                             설계 · 데이터 형식 · 규칙 · 변형 문제 · 로드맵
tests/                            pytest (빠른 테스트 + 렌더링 테스트)
```

## 7. 개발

```bash
pytest -m "not slow"        # 빠른 테스트 (약 1초)
pytest                      # 렌더링 포함 전체 (약 2분)
ruff check src tests
tutorkit rules --md > docs/RULES.md   # 규칙을 바꾸면 문서도 다시 생성 (CI가 확인)
```

GitHub Actions가 push마다 테스트·린트·예시 데이터 검사를 돌립니다. 설계 배경은 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
앞으로의 계획은 [docs/ROADMAP.md](docs/ROADMAP.md)에 있습니다.

## 8. 저작권 메모 (법률 자문 아님)

- 저작권법 제32조는 시험을 위한 복제를 허용하지만 **영리 목적은 제외**합니다. 기출 문제를 문제집·참고서 등에
  싣는 것은 이 면책에 해당하지 않는다는 것이 정부 법령정보(찾기쉬운 생활법령) 설명입니다.
- 2024년에는 평가원이 기출 문제(시·소설 포함)를 홈페이지에 게시한 것도 공정이용이 아니라는 판결이 확정되었다고 보도되었습니다.
- 그래서 이 툴킷은 지문마다 `license`를 둡니다. 기출·교과서 지문(`restricted`)은 **본인 수업용 가공**에만 쓰고,
  판매·공유용은 `--profile distribute`로 빌드해 자작(`original`)·이용 허락(`licensed`) 지문만 통과시킵니다 (규칙 P302).
- 정식 서비스 전에는 출판사·출제 기관과의 이용 허락과 법률 검토가 필요합니다.
- **이 저장소는 기출 원문을 담고 있으므로 비공개(private)로 유지합니다.**

---
버전 2.0.0.dev0 · [변경 기록](CHANGELOG.md)
