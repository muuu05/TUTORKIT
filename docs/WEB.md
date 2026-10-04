# 웹 서비스 — 학생별 코드 · 과제 링크 · 앱처럼 쓰기 · 알림 · 학습 분석 DB

수업 자료(누르는 수업 페이지 · 변형 문제 숙제)를 학생에게 보내고, 학생마다 **했는지 안 했는지**와 답을 한 곳에서 보고,
그 기록을 **데이터로 쌓는** tutorkit의 서버입니다. 학생은 링크를 한 번 열어 **홈 화면에 추가**하면 앱처럼 쓰고,
새 과제와 마감을 **알림**으로 받습니다 (스토어 앱이 아니라 웹 앱 — 앱 심사 · 등록비 없음).

```
선생님 PC                          서버 (Fly.io 도쿄)                                  학생 휴대폰 (홈 화면의 tutorkit)
tutorkit video anim / variant ─┐
tutorkit web assign ───────────┼──▶ 과제 저장 ──▶ 새 과제 알림 ───────────────────▶ 알림 → 과제 열기
                               │                  (첫 번째만 링크를 카톡으로)            코드 입력 (기기마다 한 번)
                               │    운영 DB: 학생별 시도 · 점수 · 다시 본 횟수 ◀── 기록 ── 수업 페이지 · 숙제
                               │    학습 분석 DB: 모든 행동 (별칭 없이)      ◀── 기록 ──
tutorkit web status / sync ◀───┴─── 대시보드 /t (휴대폰에서도) · 마감 전날 저녁 알림
tutorkit report · recommend  ◀── data/records (학생별 기록 파일) · data/analytics (학습 분석 DB 사본)
```

## 1. 한눈에

| 누가 | 하는 일 |
|---|---|
| 학생 | 링크 → **코드**(예: `K7M-QX4`) 한 번 → 내 과제 → 수업 페이지 · 숙제. **홈 화면에 추가** → 앱처럼, **[알림 켜기]** → 새 과제 · 마감 전날 알림 |
| 선생님 (대시보드 `/t`) | 과제마다 **완료 · 하는 중 · 안 함**, 점수, 다시 본 횟수, 문항별 정답률과 선택 분포 · [안 한 학생에게 알림] · 학생 추가와 코드 재발급 · 학습 분석 DB |
| 선생님 (PC) | `tutorkit web assign`(과제 올리기 + 알림) · `status`(누가 했는지) · `sync`(기록 가져오기 → 리포트 · 다음 수업 제안) |

**데이터베이스는 두 개입니다** (서버 저장소 폴더의 파일 두 개).

- **운영 DB** (`tutorkit.db`) — 수업을 굴리는 데 필요한 것: 학생(별칭 · 코드 해시), 과제(문항 세트 · 정답), 학생 × 과제의
  **시도**(첫 시도의 답 · 점수 · 다시 본 횟수 · 시각), 알림 주소. 대시보드의 학생 화면과, `tutorkit web sync`로 가져온
  `data/records/별칭.jsonl`(지금까지 쓰던 기록 파일과 같은 모양)에서 학생마다 따로 봅니다.
- **학습 분석 DB** (`analytics.db`) — 나중에 수업을 개선하고 *어떤 콘텐츠가 학생에게 도움이 되는지* 판단하려고 따로 쌓는 곳.
  모든 학생의 모든 행동(열기 · 시작 · 질문 · 답 · 답 바꾸기 · 장면 이동 · 처음부터 다시 · 끝 · 제출 · 알림)을 시간 순서대로,
  **지우지 않고** 쌓습니다. 학생은 별칭 없이 학생 ID(`s_…`)로만 나오고, 과제 제목 · 세트 이름(별칭이 들어갈 수 있음) ·
  문항 글 · 지문 문장은 넣지 않습니다. 끝 · 제출 행동에는 첫 시도 결과가 함께 적혀 이 DB만으로 콘텐츠별 결과를 볼 수 있습니다.

  | 표 | 내용 |
  |---|---|
  | `learners` | 학습자 ID · 처음 등록한 때 (ID ↔ 별칭 표는 운영 DB에만) |
  | `contents` | 콘텐츠(과제) — 종류(수업 페이지 · 숙제) · 문항 수 · 원 지문 · 마감 · 만든 때 · 세트 열쇠(세트 ID의 해시) |
  | `assigned` | 누가 무엇을 받았는지 — 완료율의 분모 |
  | `items` | 문항 — 문항 ID(qid, 문항 은행과 같은 내용 해시) · 유형 · 정답 번호 · 선지 수 · 출제 포인트(문장 번호 · 종류 · 어법 영역) |
  | `events` | 행동 한 줄씩 — 학생 ID · 콘텐츠 · 종류 · 문항 번호 · 장면 시각 · 내용(고른 답, 끝 · 제출 때는 첫 시도 결과) |

  대시보드의 **[학습 분석 DB]**에서 행동 기록(JSONL) · 콘텐츠 정보(JSON) · DB 파일을 내려받고, PC에서 sync하면
  `data/analytics/`에 사본이 쌓입니다 (`events.jsonl` · `contents.json`). 학생 ID ↔ 별칭 표는 분석 사본과 떨어진
  `data/web/students.json`에만 둡니다 — 분석용으로 넘길 때는 `data/analytics/`만.

## 2. 수업마다 하는 일

```powershell
# 1) 자료 만들기 (지금처럼)
tutorkit video anim examples/original/02_first_speech.json -o out            # 누르는 수업 페이지
tutorkit variant examples/original/01_forgetting.json -o out --name 망각변형 --types grammar,blank,insert

# 2) 올리기 → 링크 + 받는 학생에게 새 과제 알림
tutorkit web assign out/02_first_speech_수업.html --students 민지,현우 --due 2026-10-10
tutorkit web assign out/망각변형_questions.json --students 민지 --due 2026-10-10

# 1)+2) 한 번에: 지문 파일을 주면 수업 페이지(목소리 포함)를 만들어 문항 은행에 넣고 바로 올림
tutorkit web assign examples/original/02_first_speech.json --students 민지,현우 --due 2026-10-10

# 3) 누가 했는지 (대시보드 /t 에서도)
tutorkit web status

# 4) 기록 가져오기 → 리포트 · 다음 수업 제안
tutorkit web sync
tutorkit report 민지
```

- 알림을 켠 학생에게는 링크를 보낼 필요가 없습니다. 아직 앱을 쓰지 않는 학생에게만 링크를 카톡으로 (`assign`이 누구에게 알림이 갔는지 알려 줌).
  알림 없이 올리려면 `--no-notify`.
- `assign`은 문항 세트를 내 문항 은행(`data/sets`)에도 저장합니다 — sync한 기록이 그 세트로 채점되도록.
- 지문 파일(`.json`)을 주면 스토리보드가 있으면 내용 애니메이션, 없으면 지문 해설 수업 페이지를 `out/`에 만들어 올립니다
  (`--voice` · `-o`로 바꿈). 스토리보드 확인(`video anim --stills`, ★)을 마친 지문에 쓰세요.
- 변형 숙제에서 **서술형(배열 영작 · 어법 고쳐 쓰기)은 빠집니다** (손으로 쓰는 문항은 PDF로). 빠진 수를 알려 줍니다.
- 숙제는 제출 뒤에 정답과 해설을 보여 줍니다. 숨기려면 `--hide-answers` (대시보드의 과제 설정에서도 바꿀 수 있음).
- 수업 페이지는 **2.0.0.dev4 이후에 만든 페이지**여야 기록을 보냅니다 (`tutorkit video anim`으로 다시 만들기).
- 학생은 끝낸 과제도 다시 열 수 있고, 점수는 **첫 시도**로 남습니다. 다시 열기 · 처음부터 다시 · 뒤로 가기는 '다시 본 횟수'로 셉니다.
- 다시 풀게 하려면 대시보드의 과제 화면에서 [다시 풀게] (그때까지의 행동 기록은 학습 분석 DB에 남음).

## 3. 학생 화면

1. 선생님이 보낸 링크(또는 서버 주소)를 열면 **코드 입력** — 코드는 기기마다 한 번만 넣으면 기억됩니다 (180일).
2. **내 과제**: 할 일 (마감 · 하는 중) / 끝낸 과제 (점수). 아래쪽 **[앱처럼 쓰기]** 카드:
   - 안드로이드(크롬): [홈 화면에 추가] 버튼, 없으면 브라우저 메뉴(⋮)의 *홈 화면에 추가* · *앱 설치*
   - 아이폰: Safari의 *공유* 버튼 → *홈 화면에 추가*. 홈 화면의 앱으로 처음 열 때 코드를 한 번 더 물어볼 수 있습니다
   - **[알림 켜기]** → 휴대폰이 허용을 물으면 *허용*. 아이폰 · 아이패드는 **iOS 16.4 이상 + 홈 화면에 추가한 앱에서만** 알림을 켤 수 있습니다
3. **수업 페이지**: 지금까지의 누르는 수업 페이지 그대로. 끝 화면에 "선생님께 전달됐어요" — 인터넷이 끊겼으면
   [다시 보내기]와 함께 예전 결과 줄이 나옵니다.
4. **숙제**: 한 화면에 문항이 차례로. 답은 고를 때마다 저장(다른 기기에서 이어 풀기 가능), 같은 답을 다시 누르면 지워짐.
   [제출하기] → 한 번 더 확인 → 채점. 시간 제한은 없습니다 (D115 원칙).
5. 인터넷이 끊긴 채 앱을 열면 "인터넷에 연결되어 있지 않아요" 안내가 나옵니다 (과제 · 답은 기기에 저장하지 않음).

**휴대폰 · 아이패드**가 기본 기기입니다 — 아이폰 SE · 15(세로 · 가로)와 아이패드(세로 · 가로)로 모든 화면을 찍어 점검했습니다.
누르는 것은 44px 이상(머리 메뉴 · 로고 포함), 빨리 두 번 눌러도 화면이 확대되지 않고, 코드 칸은 대문자 · `ABC-234` 꼴로 자동 정리.
아이패드처럼 큰 터치 화면은 글씨 · 버튼 · 여백을 1.2배로 키웁니다(PC는 그대로). 수업 페이지의 휴대폰 화면은 docs/VIDEO.md 5절.

## 4. 처음 설치 — Fly.io 도쿄 (유료, 한 달 약 2.3달러)

[Fly.io](https://fly.io) — 서버 한 대를 늘 켜 두고(링크를 열 때 기다리지 않고, 마감 전날 알림 타이머가 돎) 학생 기록은
디스크(볼륨)에 쌓습니다. 서울 지역은 없고 **도쿄(nrt)**가 가장 가깝습니다. 가격(2026-10 [가격표](https://fly.io/docs/about/pricing/)
기준 — 바뀔 수 있음): 가장 작은 기계(shared-cpu-1x · 256MB) 30일에 2.19달러 + 디스크 1GB 월 0.15달러.
디스크는 **매일 자동 스냅샷**(기본 5일 보관, 10GB까지 무료)이 찍힙니다. 카드 등록이 필요합니다.

**① fly 명령 설치 · 로그인** (PowerShell, 한 번 — 설치 뒤 새 창에서):

```powershell
iwr https://fly.io/install.ps1 -useb | iex
fly auth login
```

**② 앱 만들기** — 앱 이름은 영어 소문자 · 숫자 · `-`로, 전 세계에서 하나뿐이어야 합니다 (예: `tutorkit-bm`):

```powershell
cd C:\Users\bmkim\Downloads\tutorkit
fly apps create tutorkit-bm
```

`fly.toml` 첫 줄을 `app = "tutorkit-bm"`으로 고칩니다 (메모장).

**③ 디스크 · 배포** — 기계는 **꼭 한 대** (SQLite 파일이 디스크 하나에 있으므로):

```powershell
fly volumes create tutorkit_data --region nrt --size 1     # 기계가 한 대뿐이라는 경고가 나오면 y
fly deploy --ha=false
```

배포는 Fly의 원격 빌더가 `Dockerfile`로 이미지를 만듭니다 (PC에 Docker가 없어도 됨). 끝나면 `https://tutorkit-bm.fly.dev`.

**④ 선생님 키** — 한 번만 나옵니다 → 비밀번호 관리자에:

```powershell
fly ssh console -C "python -m tutorkit.web key --data /data"
```

`https://tutorkit-bm.fly.dev/t`에서 선생님 키로 로그인 → [학생]에서 별칭으로 학생 추가 → 나온 코드를 학생에게
(코드는 그때만 보이고, 잃어버리면 재발급).

**⑤ 내 PC 설정** (PowerShell, 한 번 — 새 창부터 적용):

```powershell
setx TUTORKIT_SERVER "https://tutorkit-bm.fly.dev"
setx TUTORKIT_TEACHER_KEY "선생님키"
tutorkit web status
```

키는 내 PC의 환경 변수에만 둡니다. 채팅 · 저장소 · 대본에 붙이지 않습니다. 잃어버렸거나 새어 나갔으면 ④를 다시
(이전 키는 바로 무효).

**업데이트** — tutorkit을 새로 받으면(`git pull`) 같은 폴더에서 `fly deploy`. 기록(디스크)은 그대로이고,
새 판이 처음 켜질 때 필요한 표를 만들고 옮깁니다 (예: 2.0.0.dev4의 행동 기록 → 학습 분석 DB).

**설정 (선택)** — `fly.toml`의 `[env]`에서: `TUTORKIT_WEB_URL`(링크 · 알림 서명에 쓸 주소, 기본은 들어온 주소),
`TUTORKIT_APP_NAME`(학생 홈 화면에 보일 앱 이름, 기본 `tutorkit`). 바꾼 뒤 `fly deploy`.

**비용 줄이기 · 늘리기** — 메모리가 모자라면 `fly scale memory 512`(30일 3.69달러). 디스크 사용량은 대시보드의
[운영 DB 백업] · [학습 분석 DB] 파일 크기로 짐작할 수 있습니다 (학생 수십 명 · 1년이면 수십 MB 수준).

## 5. 다른 곳에 두기 — PythonAnywhere

카드 없이 먼저 써 보거나(무료 — 웹 앱 1개 · 512MB, 한 달마다 로그인해 연장), 명령줄 없이 웹 화면으로 관리하고 싶을 때
(유료 Developer 월 10달러 — 연장 불필요). 서버가 미국 · 유럽에 있어 Fly.io 도쿄보다 조금 느립니다.

**① 저장소 받기** — Consoles → Bash에서 (저장소가 비공개라 읽기 전용 *배포 키*를 씁니다):

```bash
ssh-keygen -t ed25519 -f ~/.ssh/tutorkit_deploy -N ""
cat ~/.ssh/tutorkit_deploy.pub
```

나온 한 줄(공개 키)을 GitHub 저장소 **Settings → Deploy keys → Add deploy key**에 붙이고, *Allow write access*는 끈 채 저장.
공개 키는 보여도 되지만, `~/.ssh/tutorkit_deploy`(비밀 키)는 어디에도 붙이지 않습니다.

```bash
printf 'Host github.com\n  IdentityFile ~/.ssh/tutorkit_deploy\n' >> ~/.ssh/config
git clone git@github.com:muuu05/TUTORKIT.git          # 처음 묻는 질문에는 yes
```

**② 부품 · 저장소 · 선생님 키** — 아래 `3.12`는 ③에서 고를 Python 버전과 같게:

```bash
pip3.12 install --user "flask>=3.0" "pydantic>=2" "jinja2>=3.1" "cryptography>=41"
cd ~/TUTORKIT/src && python3.12 -m tutorkit.web init --data ~/tutorkit-data
```

선생님 키가 **한 번만** 나옵니다 → 비밀번호 관리자에. 저장소(`~/tutorkit-data`)는 코드 폴더 밖이라 `git pull`해도
기록이 건드려지지 않습니다.

**③ 웹 앱** — Web 탭 → *Add a new web app* → *Manual configuration* → Python 3.12 →
*WSGI configuration file*을 열어 내용을 모두 아래로 바꾸고(아이디 세 곳) 저장:

```python
import os, sys
os.environ["TUTORKIT_WEB_DATA"] = "/home/아이디/tutorkit-data"
os.environ["TUTORKIT_WEB_URL"] = "https://아이디.pythonanywhere.com"
os.environ["TUTORKIT_WEB_IP_HEADER"] = "X-Real-IP"
os.environ["TUTORKIT_WEB_REMINDERS"] = "0"
sys.path.insert(0, "/home/아이디/TUTORKIT/src")
from tutorkit.web.wsgi import application
```

Web 탭의 *Security*에서 **Force HTTPS**를 켜고 맨 위 **Reload**. PC 설정은 4절 ⑤와 같습니다(주소만 바꿔서).
마감 전날 알림은 서버 안 타이머 대신 *Tasks* 탭의 매일 작업으로: 시각은 UTC 기준이라 **10:10**(한국 19:10),
명령 `cd ~/TUTORKIT/src && python3.12 -m tutorkit.web remind --data ~/tutorkit-data`.
선생님 키를 다시 만들 때는 `cd ~/TUTORKIT/src && python3.12 -m tutorkit.web key --data ~/tutorkit-data`.

무료 계정은 서버에서 바깥으로 나가는 연결이 허용 목록의 사이트로만 제한돼, 알림이 푸시 서비스에 닿지 않을 수 있습니다
(유료 계정은 제한 없음). 그때는 과제 링크를 카톡으로 보내면 됩니다 — 나머지 기능은 그대로입니다.

**업데이트** — 서버 Bash에서 `cd ~/TUTORKIT && git pull` → Web 탭 **Reload**.

## 6. 알림

| 알림 | 언제 | 누구에게 |
|---|---|---|
| 새 과제가 왔어요 | `web assign`으로 올릴 때 · 대시보드에서 학생을 더할 때 | 받은 학생 |
| 내일 마감이에요 | 마감 전날 저녁 7시 뒤 한 번 (과제를 만든 지 12시간 안이면 건너뜀) | 아직 끝내지 않은 학생 |
| 아직 끝내지 않은 과제가 있어요 | 대시보드 과제 화면의 [안 한 학생에게 알림] (같은 과제는 30분에 한 번) | 아직 끝내지 않은 학생 |

- 알림은 학생이 **[알림 켜기]를 눌러 허락한 기기**에만 갑니다. 대시보드의 학생 목록 · 과제 화면에서 누가 켰는지 보입니다.
- 알림을 누르면 그 과제가 바로 열립니다. 보낸 알림은 과제 화면의 '보낸 알림'과 학습 분석 DB('알림' 행동)에 남습니다
  — 알림을 받은 뒤 과제를 했는지 볼 수 있게.
- 알림 내용(과제 제목 · 마감)은 **잠금 화면에 보일 수 있습니다.** 과제 제목에 민감한 말을 쓰지 않습니다.
- 알림 내용은 표준 웹 푸시 암호화(RFC 8291)로 보내 브라우저 회사의 푸시 서비스도 읽지 못하고, 우리 서버가 보냈다는 서명(VAPID,
  RFC 8292)이 붙습니다. 서명 열쇠는 서버 저장소 폴더의 `vapid.pem` — 채팅 · 저장소에 남기지 않습니다.

## 7. 개인정보 · 보안

- **실명 대신 별칭.** 학생 정보는 별칭과 코드 해시뿐이고, 기기 주소(IP) · 기기 정보는 저장하지 않습니다.
- **알림 주소**: 학생이 [알림 켜기]를 누른 기기의 알림 주소(푸시 구독)만 운영 DB에 둡니다. [알림 끄기] · [다른 학생으로] ·
  코드 재발급 · 학생 삭제 때 지우고, 알림이 더 이상 닿지 않는 주소는 자동으로 지웁니다. 내보내기 · 학습 분석 DB에는 들어가지 않습니다.
  서버는 알려진 푸시 서비스(구글 · 애플 · 모질라 · 마이크로소프트) 주소로만 보냅니다.
- **코드**: 6자리(헷갈리는 0 · O · 1 · I · L 제외), 서버에는 해시만. 재발급하면 이전 코드와 그 코드로 들어와 있던 기기가 모두 나가집니다.
  틀린 코드는 기기마다 10분에 20번, 서버 전체 10분에 200번까지만 받습니다 (기기 구분은 프록시가 넣는 머리말 —
  Fly.io `Fly-Client-IP`, PythonAnywhere `X-Real-IP` — 로만, 저장하지 않음).
- **선생님 키**: 서버에는 scrypt 해시만. 대시보드의 모든 변경은 CSRF 토큰을 확인합니다.
- **학생은 자기 기록만**: 서버는 페이지가 보낸 ID를 믿지 않고 로그인한 학생으로 찾으며, 답은 서버가 다시 채점합니다.
  다른 사이트에서 학생 대신 기록을 보내는 요청(Origin이 다른 요청)은 거절합니다.
- **숙제의 정답은 제출 전 페이지에 없습니다** (서버에서 채점, L406 원칙). 수업 페이지는 바로 반응하려고 정답을 살짝 가려 넣지만 보안 장치는 아닙니다.
- **기출 원문**: 과제는 코드를 넣은 학생만 열 수 있고, 모든 페이지에 검색 엔진 차단(`noindex`, robots.txt)이 걸려 있습니다.
  그래도 서버에 올리는 것이므로 저작권 메모(README)의 원칙대로 수업용으로만 씁니다.
- **학습 분석 DB**: 지우지 않고 쌓기만 합니다. 학생이 기록 삭제를 원할 때만 학생 화면의 [학생과 기록 모두 지우기]로
  운영 DB · 학습 분석 DB의 그 학생 기록을 모두 지웁니다 (PC에 sync해 둔 파일은 따로).
- **백업**: Fly.io 디스크의 매일 스냅샷, 대시보드의 [운영 DB 백업] · [학습 분석 DB → DB 파일 통째로], `tutorkit web sync`(기록 파일이 git 저장소에 쌓임).

## 8. 내 컴퓨터에서 시험하기

```powershell
pip install -e ".[web]"
tutorkit web init --data webdata
tutorkit web serve --data webdata                 # 학생 http://127.0.0.1:8000/  선생님 /t
tutorkit web serve --data webdata --host 0.0.0.0  # 같은 와이파이의 휴대폰에서 http://PC주소:8000/
```

시험용 서버는 내 컴퓨터가 켜져 있을 때만 열리므로, 학생에게 줄 링크는 4 · 5절의 서버로 만듭니다.
홈 화면에 추가 · 알림은 https 주소(또는 PC 자신의 `127.0.0.1`)에서만 동작해서, 와이파이로 연 휴대폰에서는 시험할 수 없습니다.
`webdata/`는 git에 들어가지 않습니다 (.gitignore).

## 9. 만든 방식

- Flask + SQLite 파일 두 개: 운영 DB(`tutorkit.db` — `students` · `assignments`(문항 세트와 정답은 서버에만) · `targets` ·
  `attempts` · `push_subs` · `notices`)와 학습 분석 DB(`analytics.db`). 요청마다 한 연결에 두 파일을 붙여(ATTACH) 한 트랜잭션으로
  쓰므로 시도와 행동 기록이 어긋나지 않습니다. 코드: `src/tutorkit/web/` — service.py(규칙) · analytics.py(학습 분석 DB) ·
  notify.py(누구에게 언제) · webpush.py(암호화 · 서명, 표준 라이브러리 + cryptography) · pwa.py(앱 설명서 · 서비스 워커).
- 수업 페이지는 `video anim`이 만든 HTML 그대로 저장하고, 열 때 기록 설정(`window.TK_REPORT`)만 끼워 넣습니다.
  `player.js`가 행동을 모아 4초마다 · 창을 닫을 때(sendBeacon) 보냅니다.
- 숙제 화면은 문항 세트(`QuestionSet`)를 휴대폰용으로 그린 것 — 지문 표기(밑줄 · 네모 · 빈칸 · 삽입 위치 · 문장 번호)는 PDF와 같습니다.
- 웹 앱: `manifest.webmanifest`(이름 · 아이콘 · 시작 화면) + 서비스 워커 `sw.js`(알림 표시 · 누르면 과제 열기 · 끊겼을 때 안내).
- 명령줄은 표준 라이브러리 HTTP로 `/api/t/…`를 부르고(`Authorization: Bearer 선생님키`), sync는 이미 가져온 시도를 기억해 두 번 쓰지 않습니다.
