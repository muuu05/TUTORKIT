# 웹 서비스 — 학생별 코드 · 과제 링크 · 자동 기록

수업 자료(누르는 수업 페이지 · 변형 문제 숙제)를 **링크로 보내고**, 학생마다 **했는지 안 했는지**와 답을
한 곳에서 보고, 그 기록을 **데이터로 쌓는** tutorkit의 서버입니다.

```
선생님 PC                          서버 (PythonAnywhere 또는 Fly.io)                 학생 휴대폰
tutorkit video anim / variant ─┐
tutorkit web assign ───────────┼──▶ 과제 저장 ──▶ 링크 ───────────(카톡)──────────▶ 링크 열기
                               │                                                    코드 입력 (한 번, 기기에 기억)
                               │    학생별 시도 · 점수 · 다시 본 횟수  ◀── 기록 ──── 수업 페이지 · 숙제
                               │    큰 통 (모든 행동, 가명 ID)        ◀── 기록 ────
tutorkit web status / sync ◀───┴─── 대시보드 /t (휴대폰에서도)
tutorkit report · recommend  ◀── data/records (학생별 기록 파일)
```

## 1. 한눈에

| 누가 | 하는 일 |
|---|---|
| 학생 | 링크 → **코드**(예: `K7M-QX4`) 한 번 입력 → 내 과제 목록 → 수업 페이지 · 숙제. 기록은 자동으로 전달 (결과 줄을 보낼 필요 없음) |
| 선생님 (대시보드 `/t`) | 과제마다 **완료 · 하는 중 · 안 함**, 점수, 다시 본 횟수, 문항별 정답률과 선택 분포 · 학생 추가와 코드 재발급 · 내보내기 |
| 선생님 (PC) | `tutorkit web assign`(과제 올리기) · `status`(누가 했는지) · `sync`(기록 가져오기 → 리포트 · 다음 수업 제안) |

**기록은 두 층으로 쌓입니다.**

- **학생별 기록** — 학생 × 과제마다 시도 한 줄: 첫 시도의 답, 점수, 다시 본 횟수, 시각. 대시보드의 학생 화면과,
  `tutorkit web sync`로 가져온 `data/records/별칭.jsonl`(지금까지 쓰던 기록 파일과 같은 모양)에서 학생마다 따로 봅니다.
- **큰 통** — 모든 학생의 모든 행동(열기 · 시작 · 질문 · 답 · 답 바꾸기 · 장면 이동 · 처음부터 다시 · 끝 · 제출)을 시간 순서대로.
  지우지 않고 쌓이며, 내보낼 때는 **별칭 대신 무작위 학생 ID**(`s_…`)만 씁니다. 나중에 문항 난이도 · 오답 선택지 분석,
  어려운 장면 찾기 같은 발전용 데이터입니다. sync하면 `data/web/events.jsonl`에 이어 붙고, ID ↔ 별칭 표는
  `data/web/students.json`에 따로 둡니다 (분석용으로 넘길 때는 events만).

## 2. 수업마다 하는 일

```powershell
# 1) 자료 만들기 (지금처럼)
tutorkit video anim examples/original/02_first_speech.json -o out            # 누르는 수업 페이지
tutorkit variant examples/original/01_forgetting.json -o out --name 망각변형 --types grammar,blank,insert

# 2) 올리기 → 링크가 나옴 (카톡으로 학생에게)
tutorkit web assign out/02_first_speech_수업.html --students 민지,현우 --due 2026-10-10
tutorkit web assign out/망각변형_questions.json --students 민지 --due 2026-10-10

# 3) 누가 했는지 (대시보드 /t 에서도)
tutorkit web status

# 4) 기록 가져오기 → 리포트 · 다음 수업 제안
tutorkit web sync
tutorkit report 민지
```

- `assign`은 문항 세트를 내 문항 은행(`data/sets`)에도 저장합니다 — sync한 기록이 그 세트로 채점되도록.
- 변형 숙제에서 **서술형(배열 영작 · 어법 고쳐 쓰기)은 빠집니다** (손으로 쓰는 문항은 PDF로). 빠진 수를 알려 줍니다.
- 숙제는 제출 뒤에 정답과 해설을 보여 줍니다. 숨기려면 `--hide-answers` (대시보드의 과제 설정에서도 바꿀 수 있음).
- 수업 페이지는 **이번 버전 이후에 만든 페이지**여야 기록을 보냅니다 (`tutorkit video anim`으로 다시 만들기).
- 학생은 끝낸 과제도 다시 열 수 있고, 점수는 **첫 시도**로 남습니다. 다시 열기 · 처음부터 다시 · 뒤로 가기는 '다시 본 횟수'로 셉니다.
- 다시 풀게 하려면 대시보드의 과제 화면에서 [다시 풀게] (그때까지의 행동 기록은 큰 통에 남음).

## 3. 학생 화면

1. 선생님이 보낸 링크를 열면 **코드 입력** 화면 — 코드는 한 번만 넣으면 그 기기에 기억됩니다 (180일).
2. **내 과제**: 할 일 (마감 · 하는 중) / 끝낸 과제 (점수).
3. **수업 페이지**: 지금까지의 누르는 수업 페이지 그대로. 끝 화면에 "선생님께 전달됐어요" — 인터넷이 끊겼으면
   [다시 보내기]와 함께 예전 결과 줄이 나옵니다.
4. **숙제**: 한 화면에 문항이 차례로. 답은 고를 때마다 저장(다른 기기에서 이어 풀기 가능), 같은 답을 다시 누르면 지워짐.
   [제출하기] → 한 번 더 확인 → 채점. 시간 제한은 없습니다 (D115 원칙).

## 4. 처음 설치 — PythonAnywhere (무료)

[PythonAnywhere](https://www.pythonanywhere.com) 무료 계정: 웹 앱 1개 · 디스크 512MB · 주소 `https://아이디.pythonanywhere.com`.
**쓰지 않으면 한 달 뒤 꺼집니다** — 안내 메일이 오면 로그인해서 Web 탭에서 연장하면 됩니다 (파일과 기록은 그대로).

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
pip3.12 install --user "flask>=3.0" "pydantic>=2" "jinja2>=3.1"
cd ~/TUTORKIT/src && python3.12 -m tutorkit.web init --data ~/tutorkit-data
```

선생님 키가 **한 번만** 나옵니다 → 비밀번호 관리자에 적어 두세요. 저장소(`~/tutorkit-data`)는 코드 폴더 밖이라
`git pull`해도 기록이 건드려지지 않습니다.

**③ 웹 앱** — Web 탭 → *Add a new web app* → *Manual configuration* → Python 3.12 →
*WSGI configuration file*을 열어 내용을 모두 아래로 바꾸고(아이디 두 곳) 저장:

```python
import os, sys
os.environ["TUTORKIT_WEB_DATA"] = "/home/아이디/tutorkit-data"
os.environ["TUTORKIT_WEB_URL"] = "https://아이디.pythonanywhere.com"
sys.path.insert(0, "/home/아이디/TUTORKIT/src")
from tutorkit.web.wsgi import application
```

Web 탭의 *Security*에서 **Force HTTPS**를 켜고 맨 위 **Reload**. `https://아이디.pythonanywhere.com/t`에서 선생님 키로
로그인 → [학생]에서 별칭으로 학생 추가 → 나온 코드를 학생에게 (코드는 그때만 보이고, 잃어버리면 재발급).

**④ 내 PC 설정** (PowerShell, 한 번 — 새 창부터 적용):

```powershell
setx TUTORKIT_SERVER "https://아이디.pythonanywhere.com"
setx TUTORKIT_TEACHER_KEY "선생님키"
tutorkit web status
```

키는 내 PC의 환경 변수에만 둡니다. 채팅 · 저장소 · 대본에 붙이지 않습니다. 잃어버렸거나 새어 나갔으면
서버 Bash에서 `cd ~/TUTORKIT/src && python3.12 -m tutorkit.web key --data ~/tutorkit-data` (이전 키는 바로 무효).

**업데이트** — tutorkit을 새로 받으면: 서버 Bash에서 `cd ~/TUTORKIT && git pull` → Web 탭 **Reload**.

## 5. 다른 곳에 두기 — Fly.io (도쿄, 항상 켜짐)

PythonAnywhere의 한 달 연장이 번거롭거나 학생이 많아지면. 무료 플랜은 없고, 가장 작은 기계가 30일에 2.19달러,
디스크가 GB당 월 0.15달러입니다 (2026-10 [가격표](https://fly.io/docs/about/pricing/) 기준 — 바뀔 수 있음).
저장소에 `Dockerfile`과 `fly.toml`이 들어 있습니다.

```powershell
fly auth login
fly launch --no-deploy --copy-config          # 앱 이름을 정하면 fly.toml의 app이 바뀜
fly volumes create tutorkit_data --region nrt --size 1
fly deploy
fly ssh console -C "python -m tutorkit.web key --data /data"   # 선생님 키 (한 번만 보임)
```

PC의 `TUTORKIT_SERVER`를 `https://앱이름.fly.dev`로 바꾸면 나머지는 같습니다. 기록은 볼륨(`/data`)에 쌓입니다.

## 6. 개인정보 · 보안

- **실명 대신 별칭.** 학생 정보는 별칭과 코드 해시뿐이고, 기기 주소(IP) · 기기 정보는 저장하지 않습니다.
- **코드**: 6자리(헷갈리는 0 · O · 1 · I · L 제외), 서버에는 해시만. 재발급하면 이전 코드와 그 코드로 들어와 있던 기기가 모두 나가집니다.
  틀린 코드는 기기마다 10분에 20번, 서버 전체 10분에 200번까지만 받습니다.
- **선생님 키**: 서버에는 scrypt 해시만. 대시보드의 모든 변경은 CSRF 토큰을 확인합니다.
- **학생은 자기 기록만**: 서버는 페이지가 보낸 ID를 믿지 않고 로그인한 학생으로 찾으며, 답은 서버가 다시 채점합니다.
  다른 사이트에서 학생 대신 기록을 보내는 요청(Origin이 다른 요청)은 거절합니다.
- **숙제의 정답은 제출 전 페이지에 없습니다** (서버에서 채점, L406 원칙). 수업 페이지는 바로 반응하려고 정답을 살짝 가려 넣지만 보안 장치는 아닙니다.
- **기출 원문**: 과제는 코드를 넣은 학생만 열 수 있고, 모든 페이지에 검색 엔진 차단(`noindex`, robots.txt)이 걸려 있습니다.
  그래도 서버에 올리는 것이므로 저작권 메모(README)의 원칙대로 수업용으로만 씁니다.
- **지우기**: 학생 화면의 [학생과 기록 모두 지우기] — 시도와 큰 통의 행동 기록까지 지웁니다 (PC에 sync해 둔 파일은 따로).
- **백업**: 대시보드의 [저장소 백업](SQLite 파일 하나)과 `tutorkit web sync`(기록 파일이 git 저장소에 쌓임) 두 가지.

## 7. 내 컴퓨터에서 시험하기

```powershell
pip install -e ".[web]"
tutorkit web init --data webdata
tutorkit web serve --data webdata                 # 학생 http://127.0.0.1:8000/  선생님 /t
tutorkit web serve --data webdata --host 0.0.0.0  # 같은 와이파이의 휴대폰에서 http://PC주소:8000/
```

시험용 서버는 내 컴퓨터가 켜져 있을 때만 열리므로, 학생에게 줄 링크는 4 · 5절의 서버로 만듭니다.

## 8. 만든 방식

- Flask + SQLite 파일 하나(`tutorkit.db`): `students` · `assignments`(문항 세트와 정답은 서버에만) · `targets`(받은 학생) ·
  `attempts`(학생 × 과제) · `events`(큰 통). 코드: `src/tutorkit/web/` (service.py가 모든 규칙, 화면과 API는 그것을 부름).
- 수업 페이지는 `video anim`이 만든 HTML 그대로 저장하고, 열 때 기록 설정(`window.TK_REPORT`)만 끼워 넣습니다.
  `player.js`가 행동을 모아 4초마다 · 창을 닫을 때(sendBeacon) 보냅니다.
- 숙제 화면은 문항 세트(`QuestionSet`)를 휴대폰용으로 그린 것 — 지문 표기(밑줄 · 네모 · 빈칸 · 삽입 위치 · 문장 번호)는 PDF와 같습니다.
- 명령줄은 표준 라이브러리 HTTP로 `/api/t/…`를 부르고(`Authorization: Bearer 선생님키`), sync는 이미 가져온 시도를 기억해 두 번 쓰지 않습니다.
