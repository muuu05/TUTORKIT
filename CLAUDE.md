# CLAUDE.md — 이 저장소에서 일하는 Claude를 위한 지침

tutorkit은 김병무 선생님의 수능·내신 영어 과외 자료를 만드는 툴킷입니다.
**선생님은 지문 데이터와 결정을, Claude는 데이터 작성·코드·검수를** 맡습니다.
지금은 선생님 본인의 도구이고, 실사용으로 검증된 기능만 나중에 서비스로 올립니다.

## 반드시 지킬 것

1. **★ 확인 지점에서 멈춘다.** 구성 결정 · 샘플 1지문 · 변형 문제 확인 · 최종 배포 전에는 선생님 확인을 받는다.
2. **디자인(`src/tutorkit/templates/`)은 선생님 확인 없이 바꾸지 않는다.** 바꿔야 하면 샘플 1지문 PDF로 먼저 보여 준다.
3. **PDF는 `tutorkit check`를 통과한 데이터로만 만든다.** 규칙을 끄려면 지문의 `rules_ignore`에 ID를 넣고 `note`에 사유를 쓴다.
4. **해석은 해설지 원본 그대로.** 다듬거나 새로 쓰지 않는다. 원문 영어는 `--source`로 대조(S201)한다.
5. **데이터에 HTML을 쓰지 않는다.** 한국어 문장 속 영어 구절은 `백틱`, 그 밖의 표기는 마크업 4종만 (아래).
6. **정답 표시는 교사용·풀이 쪽에만.** 학생용·문제 쪽에 정답이 보이면 안 된다 (L406).
7. **시간표·제한 시간을 자료에 넣지 않는다.** 시간 감각은 학생이 직접 체득한다 (D115).
8. 기출 원문이 담긴 결과물은 외부에 배포하지 않는다. 판매·공유용은 `--profile distribute`로 빌드 (P302).

## 데이터 작성 요령 (지문 1개 = JSON 1개, 자세히: docs/DATA_FORMAT.md)

| 표기 | 의미 |
|---|---|
| `[[n\|표현]]` | 출제 포인트 n번 위치 — 문장 순서대로 1부터, 포인트 개수와 같게 |
| `<<표현>>` | 정답 반영 부분 (빈칸 정답, 고친 어법, 삽입 문장) |
| `{정답}` | 출제 형태 안 정답 — `"helps [ {to reveal} / revealing ] our ..."` |
| `` `영어` `` | 한국어 문장(근거·정답 설명 등) 속 영어 구절 |

- 출제 포인트는 **지문당 핵심 5~6개**. `target`은 번호표 안 표현과 똑같이, `form`의 정답은 원문에 그대로 있는 표현으로.
- 지문을 새로 만들면 `"license"`를 적는다: 기출·교과서 `restricted`, 자작 `original`, 이용 허락 `licensed`.
- `tutorkit schema`로 JSON Schema를 볼 수 있다.

## 변형 문제 데이터 (`variants`, 자세히: docs/VARIANTS.md)

- 생성기가 `NotApplicable`로 알려 주는 안내(무엇을 몇 개 더)를 그대로 따라 채운다.
- `extra_points`: 03에는 안 나오고 변형에만 쓰는 포인트. 어법 밑줄형은 어법 포인트 5개, 어휘 밑줄형은 어휘 포인트 5개가 필요하다.
  오답은 **원문 자리에 넣었을 때 확실히 틀리는 것** 하나로 (정답이 둘이 되면 안 된다).
- `blank`: 오답 4개는 정답과 길이·문법 형태를 비슷하게, 그럴듯하지만 근거 문장으로 분명히 배제되게.
- `order.split`: (A)(B)(C) 경계는 지시어·연결어로 이어지는 단서가 있는 문장에서 자른다. 지정하지 않으면 자동 추정 + V505 경고(★).
- `insert.s`: 앞뒤에 지시어·대명사·연결어 단서가 있는 문장. 지정하지 않으면 자동 선택 + V505 경고(★).
- `mc`·`summary`·`irrelevant`는 작성형 — 정답이 하나로 확실해야 하고, 오답마다 '왜 틀렸는지'를 근거 문장 번호로 댈 수 있어야 한다.
- `arrange.s`: 핵심 구문(관계사·분사구문 등)이 들어 있는 6~20단어 문장.
- 포인트의 어법 영역이 자동 추정과 다르면 `tags`를 직접 적는다 (리포트의 영역별 정답률이 이것을 쓴다).

## 문항 은행 · 학생 기록 (자세히: docs/BANK.md)

- 수업에 실제로 쓰는 세트만 `--bank`로 저장한다 (시험 삼아 만든 세트는 저장하지 않는다).
- 수업 후 `tutorkit record 별칭 세트ID "③① 2/3"` — 학생 실명 대신 별칭. 기록 파일은 git에 들어가므로 저장소는 비공개.
- `data/records/*.jsonl`은 학생이 고른 답만 담는다. 직접 고치지 말고, 잘못 기록했으면 선생님께 확인 후 그 줄만 지운다.
- 리포트·제안은 판단 근거일 뿐이다. 다음 수업 구성은 선생님이 정한다 (★).

## 설명 영상 · 수업 페이지 (자세히: docs/VIDEO.md)

- 내레이션은 데이터(해석·근거·요지·학생 기록)에 있는 말만 — 대본 JSON에 새 설명을 지어 넣지 않는다.
- 순서: `--stills`(정지 화면 시트)로 먼저 보여 드리고 ★ 대본·화면 확인 → 영상 렌더링 · 수업 페이지.
- 기출 원문이 들어간 영상·수업 페이지는 공개 업로드·공개 링크용으로 만들지 않는다 (해당 학생에게만 전달).
- 목소리 서비스의 API 키는 환경 변수로만 — 저장소·대본·채팅에 남기지 않는다. (Supertonic은 키가 필요 없는 로컬 모델,
  ElevenLabs는 `ELEVENLABS_API_KEY` — 넣기는 `tutorkit voice key` 입력 칸으로만, 키를 명령어에 쓰지 않게 안내한다).
  키가 채팅 · 캡처에 보이면 쓰지 말고 바로 폐기(삭제)를 안내한다. 유료 목소리는 받은 소리를 캐시해 같은 글을 다시 사지 않고,
  한 번에 보낼 글자 상한을 둔다.
- ElevenLabs **무료 요금제로 만든 소리는 상업적 이용 불가**(나중에 유료로 바꿔도 그때 소리는 그대로) — 받은 소리에 요금제를 적고,
  무료 소리가 든 수업 페이지는 `web assign`이 올리지 않는다 (`--free-voice-ok`는 선생님 기기 시험용만). 유료로 바꾸면 다시 받는다.
- 스토리보드(`anim`)는 **지문 내용만으로** 쓴다: 그림 속 글은 지문의 주장·대상·관계를 짧게(M715), 이야기 말풍선은
  지문 속 대사 그대로(M714), 질문의 `why`는 근거 문장 번호를 들어서(M713). 쓴 뒤 ★ 선생님 확인.
  설명문 → 개념 그림(contrast·chain·process·compare·claim·example), 일화·심경 변화 → 이야기 연기(cast·shots).
- **같은 설명은 소리로 한 번만** (2026-10-24, 선생님: 같은 문장이 너무 자주 반복): 앞에서 읽어 준 설명(`why` · 이미 말한 흐름 줄)은 다시 소리 내지 않고
  자막으로만(`Beat.mute`), 틀에 박힌 말머리("N번 문장." · "퀴즈!" · "정답은 …" · "정리하면,")는 `video/variety.py`의 표에서 번호로 돌려 쓴다 —
  표의 첫 말은 예전 말 그대로 두어 이미 받은 소리를 다시 쓴다. 대본 만드는 코드를 고칠 때 규칙 M716(같은 문장을 소리로 두 번)이 걸리지 않게,
  새 설명을 지어 넣어 채우지 않는다.
- 수업에 쓰는 수업 페이지만 `--play --bank`로 저장한다. 학생이 보낸 결과 줄은 `tutorkit record 별칭 "결과 줄"`.
- 합성 목소리가 숫자·기호를 어색하게 읽으면: 여러 대본에 나오는 말은 발음 사전(`tutorkit voice fix`), 그 비트만이면
  대본 비트의 `spoken`을 고친다 (화면 글 `say`는 그대로).
- 인물 대사는 대사 비트(`speaker`)로 그 인물 목소리가 읽는다 — 대사 비트의 `say`는 말풍선 글(지문 속 대사) 그대로 (M707).
  목소리 · 빠르기는 `data/voices.json`(`tutorkit voice set`)이나 `cast`의 `voice` · `speed`로, 선생님이 견본을 듣고 고른다 (★).
  대사 말투 `tone`(예: whispers)은 **지문에 근거가 있을 때만** 적는다 ("she whispered" → whispers) — 새 연기를 지어내지 않는다.

## 웹 서비스 (자세히: docs/WEB.md)

- 학생은 **별칭 + 코드**로만 구분한다. 실명 · 연락처 · 기기 주소(IP)를 저장하는 기능을 더하지 않는다.
  알림 주소(푸시 구독)만 예외 — 학생이 [알림 켜기]로 허락한 기기만 두고, 끄기 · 다른 학생으로 · 코드 재발급 · 삭제 때 지우며,
  내보내기 · 학습 분석 DB에는 넣지 않는다.
- 선생님 키 · 학생 코드 · 배포 키(SSH 비밀 키) · 서버 저장소의 비밀 파일(`secret.key` · `vapid.pem`)은 채팅 · 저장소 · 대본에
  남기지 않는다 (키는 PC 환경 변수, 코드는 해시만). PC에 넣기는 `tutorkit web connect` 입력 칸으로만 — 키를 명령어에 쓰지 않게 안내한다.
  잊었으면 서버 콘솔에서 새로 만들고(이전 키 · 그 키로 로그인한 기기 모두 무효) 다시 `web connect`.
- 채점은 서버가 저장된 세트로 다시 한다 — 페이지가 보낸 판정을 믿는 코드를 만들지 않는다. 숙제 페이지에 제출 전 정답을 넣지 않는다 (L406).
- **학습 분석 DB**(`analytics.db`)는 지우지 않는다 (학생 삭제 요청만 예외). 별칭 · 과제 제목 · 세트 이름 · 문항 글 · 지문 문장을
  넣지 않는다 — 학생은 학생 ID, 문항은 qid, 세트는 해시로. 운영 DB와 같은 트랜잭션으로 쓴다 (analytics.py).
- 학습 분석 DB의 `contents.params`(수업을 만든 설정)에는 숫자 · 짧은 이름만 — 문장 · 지문 · 제목은 넣지 않는다 (`video/buildinfo.py`가 허용한 칸 ·
  값의 모양만 통과시킨다). 이 기록으로 설정을 스스로 바꾸는 기능(회귀 · 밴딧 등)은 학생 수가 충분해진 뒤 '제안'까지만 — 바꾸는 것은 선생님이 정한다 (★).
- 알림 문구는 잠금 화면에 보일 수 있다 — 과제 제목 · 마감까지만. 점수 · 틀린 문항 같은 내용을 알림에 넣지 않는다.
- 서버 저장소(`tutorkit.db` · `analytics.db`)를 직접 고치지 않는다. 필요하면 service.py · analytics.py의 함수로, 선생님 확인 후.
- Fly.io는 기계 한 대(`fly deploy --ha=false`) — SQLite 파일이 디스크 하나에 있다. 기계 · 일꾼(gunicorn -w)을 늘리지 않는다.
- **선생님 앱**(2026-10-21): 학생 앱(`/manifest.webmanifest`, id · scope `/`)과 따로 설치되는 `/t/manifest.webmanifest`
  (id · scope `/t/`, 먹색 아이콘 `teacher-*.png`). 선생님 화면 템플릿은 `t_base`를 쓰거나 `t_login`처럼 manifest · apptitle · touchicon
  블록을 선생님 것으로 — 학생 manifest로 두면 홈 화면에 추가했을 때 학생 첫 화면이 열린다.
- 선생님 로그인은 쓸 때마다 다시 180일 · 로그인한 날부터 1년이면 키를 다시 (2026-10-21). 키를 새로 만들면 모든 기기 로그아웃.
- **카카오톡 안의 브라우저**(사용자 에이전트 `KAKAOTALK`, 휴대폰): 선생님 화면은 열지 않는다(`inapp.teacher_blocked`) — 카톡 안에서
  선생님 키를 받는 화면을 만들지 않는다. 학생 화면은 열되 맨 위에 [인터넷 앱으로 열기] (`web/inapp.py`, 2026-10-21 결정).
- **폰에서 만들기**(`/t/passages` · `web/studio.py` · `builder.py`): 선생님은 폰으로 다 관리한다 (2026-10-12 결정). 지문 JSON은 Claude가
  만들어 선생님이 폰으로 올린다 — 서버의 지문에는 기출 원문이 있으니 선생님 화면에서만. 서버에서 만든 수업 페이지는 브라우저
  넘침 검사 없이 만들므로 **폰 미리보기(★)** 뒤에 배정한다. ElevenLabs 키는 서버 비밀값(`tutorkit web secret`)으로만.
- **모의고사 PDF에서 가져오기**(`/t/import` · `web/imports.py` · `ai/`): 서버가 문제지 · 해설지 PDF에서 원문 · [해석]을 뽑고 Claude API가
  지문 JSON을 쓴다 (2026-10-13 결정 — 해석은 해설지 원본, 주로 글자가 있는 PDF). 원칙:
  - 영어 원문 · 해석은 글자 그대로 — 뽑은 원문 · [해석]을 대조 원본으로 두고 S201 · S202로 검사, 걸리면 고쳐 쓰게 한다.
    이 대조를 끄거나 느슨하게 만들지 않는다. [해석]을 못 뽑은 번호는 쓰지 않는다 (해석을 지어내지 않게).
  - AI가 쓴 지문은 `AI 작성` 표시 — 선생님이 내용 확인 · 미리보기(★) 뒤에 배정한다. 정답은 정답표 그림으로 확인.
  - Claude API 키(`ANTHROPIC_API_KEY`)는 `tutorkit ai key` 입력 칸 → `tutorkit web secret`으로만. 한 달 상한(`TUTORKIT_AI_MONTHLY_USD`).
  - GPT도 골라 쓴다(2026-11-29 선생님: 상황에 따라 Claude · GPT를 내가 지정): `OPENAI_API_KEY`는 `tutorkit ai key --openai`로만.
    AI를 부르는 새 코드는 `C.AIClient()`(모델로 회사를 고름)와 `C.ready_models()`(키 있는 모델만)를 쓰고, 비용 표는 `C.extend_est`로 GPT 칸을 채운다.
    어느 회사 모델이든 검사 · 대조 · 상한은 똑같이 — GPT라고 검사를 느슨하게 하지 않는다. 요금이 바뀌면 `openai_api.MODELS`와 확인일을 함께 고친다.
  - 기본 모델은 가장 싼 Haiku 5.5 (2026-10-21, 선생님: 비용이 너무 비싸다) — 기본을 비싼 모델로 바꾸지 않는다.
    검사를 통과하지 못한 번호만 결과 화면의 [안 된 번호만 다시]에서 좋은 모델로 (선생님이 고름).
  - 작성 지침은 `src/tutorkit/ai/guide.md`(서버 이미지에 docs/가 없어서 패키지 안). 데이터 규칙 · 형식을 바꾸면 guide.md도 함께 고친다.
    예시는 `src/tutorkit/ai/examples/` — examples/와 같은 파일이어야 한다 (test_ai가 확인).
- **기출 경향**(`/t/trends` · `trends.py` · `web/trends.py` · `ai/classify.py`, 2026-10-26 선생님 결정: 서버 지문 + 내신 시험지 PDF, 학교 · 학년별,
  Claude가 분류, 결과는 자주 나오는 유형 연습 숙제): 분류는 정해 둔 이름 목록에서만 — 모르는 이름은 버리고 지어내지 않는다. 시험지 글 · 지문 글은
  분류 결과에 저장하지 않는다. 세는 법은 설명할 수 있게(최근 가중 빈도) — 예측 모델로 바꾸지 않는다(회차가 적음). 연습 숙제는 올린 지문의
  변형 자료로만 만들고 미리보기(★) 뒤 배정. 선생님이 고친 줄(`edited`)은 다시 분류해도 덮지 않는다. 학습 분석 DB에 넣지 않는다.
- **노트북에서 수업 자료**(`/t/print` · `web/printing.py` · `web/printjob.py` · `t_board`, 2026-10-27 선생님 결정: 인쇄용 PDF를 웹에서 · 학생별 보충 자료지 ·
  수업 화면(판서) · 학부모용 분석지, 서버 웹 화면에서): PDF는 PC 명령과 같은 템플릿 · 같은 검사(지문 오류면 만들지 않음, 레이아웃 오류면 '_검수실패')로,
  따로 띄운 프로세스에서 하나씩 만든다 (웹 프로세스 안에서 WeasyPrint를 부르지 않는다 — 메모리). 학부모용에는 지문 글 · 놓친 표현 · 세트 이름을 넣지 않고,
  평가 문장을 지어내지 않는다(숫자 + 선생님 글만). 학부모용 이름 · 의견은 DB에 저장하지 않으며 PDF는 하루 뒤 지운다. 보충 자료지 우선순위는
  설명할 수 있게 `기출 비율 × (2 − 정답률)` — 바꾸면 화면 · 문서의 설명도 함께. 새 PDF 템플릿(`parent.*`)은 선생님 확인(★) 뒤 고친다.
- **단원 워크북**(`/t/units` · `workbook.py` · `rules/unit.py` · `render/workbook.py` · `web/units.py`, 2026-10-27 선생님: 보내 준 '영어II 3과 워크북' 같은 자료,
  자세히 docs/WORKBOOK.md): 교과서 본문은 `text`(검사용)에만 — PDF · 숙제에 본문 문장을 통째로 싣지 않는다 (U110). '의미 한 줄' · 구문 분석 · 흐름은
  해설지 해석이 아니라 Claude가 쓴 풀이라서 선생님 확인(★, `confirmed` · [확인했어요]) 전에는 PDF · 숙제를 만들지 않고, 다시 올리면 확인이 풀린다.
  정답은 교사용에만. 새 템플릿(`workbook.*`)은 선생님이 보낸 샘플 모양 — 바꾸면 샘플로 먼저 보여 준다.
- **교과서 본문**(2026-10-28 선생님): 교과서 영어 본문 · 해석은 단원 `text` · `trans`에 글자 그대로(고치지 않음, 해석은 교과서 · 자습서에 있는 것만 — 새로 쓰지 않음)
  두고 **수업용 '지문 분석' 판에만** 싣는다 (워크북 · 학부모용 · 온라인 숙제 · 학생 화면에는 본문 없음, 파일 이름 '수업용', 밖으로 공유하지 않음).
  사진에서 읽은 본문은 선생님이 대조 · 확인(★) 전에는 만들지 않는다. 교과서 지문은 기출이 아니라 경향 분류에서 뺀다.
- **학교별 기출**(`web/schools.py`): 시험지 · 분류 · 스타일 메모는 학교 단위로 저장(학교 이름 = grp). 학교 이름은 학생과 이어지므로 운영 DB에만 두고 학습 분석 DB에 넣지 않는다.
  스타일은 세어서 보여 줄 뿐 평가 문장을 지어내지 않는다.
- **유형 × 난이도 변형**(`/t/craft` · `ai/craft.py`, 2026-10-30): 지문 영어는 원문 그대로 — 표기를 걷고 정답을 넣으면 원문과 같아야 하고(`verify`), 이 대조를
  끄거나 느슨하게 만들지 않는다. 정답 번호 배치는 서버가. 결과는 초안 → 미리보기(★) 뒤 배정.
- **교과서 → 영상 · 변형**(`units.author_passages`): 확인(★)한 단원만, 영어 · 해석은 S201 · S202 대조. 유형 · 제목 · license는 고정, done은 빈 글.
- **단어**(`web/vocab.py`, 2026-10-30 선생님: 수능 빈출 필수 어휘를 실전 독해로): 간격 반복은 설명할 수 있게(상자 · INTERVALS) — 바꾸면 화면 · 문서 설명도 함께.
  뜻 · 예문은 Claude가 채우고 선생님이 고친다(선생님이 적은 뜻은 덮지 않음). 문맥은 올린 지문의 실제 문장을 먼저, 없을 때만 '예문(작성)'으로 구분.
  단어 목록(교재에서 뽑은 것)은 저장소에 넣지 않는다 — 선생님 서버에만. 학습 분석 DB에 단어 글을 넣지 않는다.
- **단어 시험**(`/t/wordtest` · `ai/wordtest.py`, dev59, 2026-12-15 선생님: 출처는 워드마스터 수능 2000 고정, DAY만 고르면 학생에게):
  30문항(빈칸 12 · 밑줄 의미 8 · 어색한 것 4 · 공통 빈칸 6, 상우 단어 시험지 형식)을 미리보기 없이 바로 숙제로 배정한다(선생님 결정) —
  그래서 서버 검사(`verify`: 형식 · DAY 단어 · 선지, 그다음 정답을 숨기고 다시 풀어 대조)가 마지막 관문이다. 이 검사를 끄거나 느슨하게 만들지 않고,
  통과 못 한 문항은 빼고 빈 자리는 안 쓴 DAY 단어로 한 번 더 채운다 — 그래도 6개(`MAX_MISSING`)보다 많이 비거나 한 유형이 절반 아래면 보내지 않는다(`shortfall`).
  정답 번호 배치는 서버가. 학생 통과 기준: 틀린 개수가 6개(`PASS_WRONG`, 세트의 `pass_wrong`)를 넘으면 '통과 못 함' — 학생 결과 · 선생님 과제 화면에
  표시만 하고 재시험은 만들지 않는다(선생님 선택), 알림에는 넣지 않는다. 학습 분석 DB에는 qid · 유형만(단어 글 · target 없음).
- **자료 속 지문 순서**(`ordering.py`, 2026-10-31 선생님: 앞으로 제작하는 모든 자료는 오름차순): 같은 시험은 번호 순, 여러 시험은 먼저 치른 것부터,
  교과서 · 자작은 뒤에 이름 자연 순서. 새로 자료를 만드는 코드도 지문 목록을 `sort_passages`로 정렬한 뒤 만든다 (정답 번호 배치는 정렬한 뒤에).
- **만들기 흐름**(2026-11-01 선생님: 난잡해서 쓰기 어려움): ① 자료 고르기(`MAKE` 카드) → ② 지문 고르기(`/t/make/<자료>`, 출처 · 시험별 · 낮은 번호부터)
  → ③ 설정. 새 자료 기능을 더하면 `MAKE`에 카드로 넣고 같은 흐름을 따른다 — 만들기 첫 화면에 단추를 늘어놓지 않는다.
  '내가 고른 순서'(order=manual · porder)는 끝까지 그 순서로, 아니면 `sort_passages`.
- **선생님 홈**(`/t/`)은 학생별 카드(정보를 줄여 눈이 편하게), 학생 화면에서 관리. 과제 삭제는 학습 분석 기록을 남긴다.
- **한꺼번에 만들기 · 자동화**(2026-11-12 선생님: 간단한 명령 한 번으로 자동으로): 단원 화면 · 단원 목록 · `web make` · `/api/t/units/batch`가 같은 함수
  (`studio.start_unit_batch`) — 확인(★)한 단원만, 작업은 서버가 하나씩(jobs 잠금), 하나가 실패해도 나머지는 계속. 숙제 · 수업 페이지는 초안까지(배정은 선생님).
  감시(`web watch`)는 이름 규칙에 맞는 교과서 본문 PDF와 첫 쪽이 영어 문제지 · 해설지인 PDF 짝만 올리고, 실패는 '올림'으로 적지 않는다.
  exam4you 등 사이트 로그인 · 비밀번호는 Claude가 넣지 않는다 (선생님이 로그인해 둔 브라우저만).
- **학생 자료함 · 자료 이름 · 중복**(2026-11-29 선생님, `printing.py` · `_files.html.j2` · `t_student`): 자료 이름은 규칙(`nice_name` — 학생 · 출처 · 종류 · 판)으로,
  AI로 짓지 않는다. 같은 내용 판단은 `fingerprint`(제목 뺀 spec) — 새 PDF 만드는 코드는 `_print_job`/`printing.make`에 meta(student_id · category · source)를
  넘기고 중복이면 먼저 묻는다(조용히 덮어쓰거나 조용히 건너뛰지 않는다). 학생 자료함에 든 자료는 기한 없이 두고, 학생을 지우면 '정하지 않음'으로 돌린다.
  올린 파일은 정해 둔 확장자만(UPLOAD_EXT). 작업 진행 소식은 `jobs._say`로 — 'n/m'을 넣으면 화면 막대가 된다.
- **교사용은 답지 · 교사용 자료 DB**(dev56, 2026-12-05 선생님): 변형 문제 · 워크북의 교사용은 답지(번호 · 정답 · 정답 이유)만 — 문제를 다시 싣지 않는다
  (시범 수업형 trial과 지문 분석 자료는 예외). 교사용 · 교사용 리포트 PDF 행은 `teacher_prints.db`(tp.prints)에 — 새로 prints를 읽는 코드는
  `all_prints`, 넣기는 `printing.table_for(edition)`, 고치기 · 지우기는 `printing._both`로.
- **종이 답 입력**(`/t/s/<학생>/paper`, `service.record_paper`): 종이로 푼 워크북 · 시험지 · 보충 자료지 · 직접 만든 시험의 답을 선생님이 넣으면 서버가
  세트의 정답으로 채점해 학생 화면에 안 보이는 과제(`paper=1`)로 적는다 — 리포트 · 학부모 분석지 · web sync가 함께 센다. 서술형은 [점수, 만점].

## 명령

```bash
tutorkit check examples/naesin                    # 데이터 규칙
tutorkit naesin DATA -o out --name 이름 [--source "raw/*.json"]
tutorkit variant DATA -o out --name 이름 --types grammar,order,insert --seed 1 [--per-page 2] [--trial]
tutorkit vocab TEST.json -o out/x.pdf
tutorkit workbook 단원.json -o out                # 단원 워크북 학생용 · 교사용 (docs/WORKBOOK.md)
tutorkit extract 문제지.pdf 해설지.pdf --q 21,29 --exam "2022.11 고1" -o raw/x.json --keyimg raw/x_key.png
tutorkit migrate DATA --write                     # v1 JSON → v2
tutorkit record 별칭 세트ID "③① 2/3"              # 학생 답 기록 → 채점
tutorkit report 별칭 --pdf out/리포트.pdf --pool examples/naesin
tutorkit recommend 별칭 --pool examples/naesin
tutorkit video passage DATA -o out [--stills | --preview | --script-only] [--voice recorded:폴더] [--play --bank]
tutorkit video review 별칭 --pool examples/naesin -o out [--since 날짜 --max 5] [--play --bank]
tutorkit video anim DATA -o out [--stills] [--bank --date 날짜] [--video]     # 기본: 누르는 수업 페이지
tutorkit video voice out/이름_script.json [--voice supertonic:M4]              # 합성 목소리만 먼저
tutorkit video render out/이름_script.json -o out [--voice auto|silent|supertonic:M4] [--play]
tutorkit voice key [--remove]                     # ElevenLabs 키: 입력 칸에 붙여 넣기 → 확인 → 사용자 환경 변수
tutorkit voice show | engine supertonic|elevenlabs [--model eleven_v4_turbo] | list [--lang ko]
tutorkit voice popular [--apply] · voice library --lang ko   # ElevenLabs: 많은 사람이 추가한 목소리로 역할별
tutorkit voice audition [--speeds 0.9,1.0] | set girl F2,F3 [--speed 1.0] | set en-speed 0.9 | set pause 짧게|보통|길게  # ElevenLabs는 이름으로
tutorkit voice say "읽을 글" [--as girl|M3] [--tone whispers] · voice fix "Mr. Kim" "Mister Kim"   # 한 줄 듣기 · 발음 사전
tutorkit record 별칭 "세트ID ②①③"                 # 수업 페이지의 결과 줄 그대로
tutorkit web assign out/이름_수업.html --students 민지,현우 [--due 날짜] [--no-notify]   # 과제 올리기 → 링크 + 알림
                                                    # (ElevenLabs 무료 요금제 소리가 든 페이지는 막음 — --free-voice-ok는 시험용)
tutorkit web assign 지문.json --students 민지 [--due 날짜]                  # 수업 페이지를 만들어서 바로 (목소리 포함)
tutorkit web assign out/이름_questions.json --students 민지 [--hide-answers]  # 변형 숙제 (서술형은 빠짐)
tutorkit web status | sync | add-student 별칭                                 # 누가 했는지 · 기록 가져오기 · 학생 등록
tutorkit web connect [--remove]                                              # 선생님 키: 입력 칸 → 서버 확인 → 사용자 환경 변수
tutorkit ai key [--openai] [--remove]                                        # AI 키(Claude 기본 · --openai는 GPT): 입력 칸 → 확인
tutorkit web textbook 파일.pdf [--model haiku|sonnet|opus] · web watch [폴더]   # 교과서 PDF → 단원 (exam4you 파일 이름 인식, 확인(★)은 선생님)
tutorkit web watch --install | --uninstall                                   # 노트북 로그인 때 감시 저절로 (교과서 · 모의고사 짝, 로그 ~/.tutorkit/watch.log)
tutorkit web mock 문제지.pdf 해설지.pdf -n 21,29,41-45 [--model]               # 모의고사 가져오기 (웹과 같은 검사)
tutorkit web units · web make 단원이름… [--kinds workbook,analysis,homework,lesson]   # 확인(★)한 단원 → 자료 한꺼번에 (초안은 미리보기 ★ 뒤 배정)
tutorkit web push 지문들 [--voices] · web secret                              # 지문 · 목소리 설정을 서버로 · 키들을 서버 비밀값으로
tutorkit web init | key | serve --data webdata                               # 서버 저장소 · 선생님 키 · 내 PC에서 시험
python -m tutorkit.web init | key | prepare | remind --data 저장소           # 서버 콘솔 (Fly.io: fly ssh console -C "…")
tutorkit bank list | stats | rebuild
tutorkit rules | types | schema | doctor
```

## 개발 규칙

- 테스트: `pytest -m "not slow"`(빠름) → 렌더링을 건드렸으면 `pytest`(전체). 린트: `ruff check src tests`.
- 규칙을 추가·수정하면 `tutorkit rules --md > docs/RULES.md` (CI가 일치 여부를 확인). 규칙 ID는 한 번 정하면 바꾸지 않는다.
- 새 원칙을 선생님이 정하면: 규칙으로 만들 수 있는지 먼저 검토하고, 규칙 + 실패하는 데이터 테스트를 함께 추가한다.
- 템플릿 수정 후에는 예시 12지문의 쪽수·자동 맞춤 결과가 그대로인지 확인한다 (`tests/test_render.py`의 V1_PAGES).
- PDF·기출 PDF(`raw/`)·출력물(`out/`)은 커밋하지 않는다 (.gitignore). 저장소는 비공개 유지.
