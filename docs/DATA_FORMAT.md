# 지문 데이터 형식 — schema v2

내신 지문 1개 = JSON 파일 1개. v1 파일도 그대로 읽힙니다 (`tutorkit migrate --write`로 v2로 정리).
`tutorkit schema`로 JSON Schema 전체를 볼 수 있습니다.

## 필드

```jsonc
{
 "schema": "tutorkit.passage/2",
 "exam": "2022년 11월 고1 전국연합학력평가",   // 머리글에 표시
 "exam_short": "2022.11 고1",                  // 쪽 아래·원문 대조 키
 "no": 21,
 "type": "함축 의미 추론",                      // 원래 유형 (변형 생성기가 참고: '순서', '삽입', '빈칸')
 "title": "한글 제목",
 "license": "restricted",                       // restricted | original | licensed (비우면 시험 이름으로 추정)
 "keys": ["challenge this sacred cow"],         // 01 완성 지문에서 굵은 밑줄로 강조할 표현
 "sents": [["영어 문장", "해설지 해석"], ...],  // 문장 쌍 — 해석은 해설지 원본 그대로
 "para": [8],                                   // 새 문단이 시작하는 문장 번호
 "plabel": {"2": "(C)"},                        // 문단 앞 표지 (순서 문제의 (A)(B)(C))
 "sumline": ["요약문 영어", "요약문 해석"],     // 요약문 유형만
 "foot": ["*단어: 뜻"],
 "summary": {"gist": "요지 한 문장", "flow": [["1~6", "흐름 설명"], ...]},
 "done": "정답 반영 내용 (교사용에만 표시) — 영어는 `백틱`",
 "points": [{"kind": "어법|어휘|흐름|함축", "s": 1, "target": "표현",
             "form": "출제 형태 [ {정답} / 오답 ]", "why": "근거",
             "tags": ["관계사"]}],                  // 선택: 어법 영역 (비우면 근거 문장으로 자동 추정)
 "variants": { ... },                           // 변형 문제용 작성 데이터 (아래)
 "anim": { ... },                               // 지문 내용 애니메이션 스토리보드 (docs/VIDEO.md 4절)
 "rules_ignore": ["D106"],                      // 이 지문에서 끌 규칙
 "note": "규칙을 끈 사유 등 메모"
}
```

## 마크업 4종

| 표기 | 쓰는 곳 | 의미 | 표시 |
|---|---|---|---|
| `[[n\|표현]]` | 영어 문장 | 출제 포인트 n번 위치 | 02 대조에 밑줄 + 번호표 |
| `<<표현>>` | 영어 문장 | 정답 반영 부분 (빈칸 정답, 고친 어법, 삽입 문장) | 01 굵은 밑줄, 02 굵게 |
| `{정답}` | 출제 형태 | 정답 선택지 | 교사용 03에서 굵은 밑줄 |
| `` `영어` `` | 한국어 문장 | 영어 구절 | 영문 글꼴 |

중첩해도 됩니다: `<<But after [[5|this brief moment of rest]], …>>`. 짝이 안 맞으면 D108 오류.
**HTML은 쓰지 않습니다** (D107). 어떻게 보일지는 템플릿이 정합니다.

## 출제 형태(form) 쓰는 법

- 묶음 하나: `"keeping us from doing [ {what} / that ] matters"` — 정답은 `{ }`로 정확히 하나.
- 정답은 **원문에 그대로 있는 표현**이어야 합니다 (D110). 변형 생성기가 이 표현으로 원문 위치를 찾습니다.
- 묶음이 둘 이상이면, 정답이 `target` 안에 들어 있는 묶음이 변형에 쓰입니다.
- 흐름 포인트는 묶음 없이 설명만 적어도 됩니다.

## 변형 문제 작성 데이터 (`variants`)

```jsonc
"variants": {
 "extra_points": [                       // 03에는 안 나오고 변형에만 쓰는 포인트 (형식은 points와 같음)
  {"kind": "어법", "s": 6, "target": "who", "form": "students [ {who} / which ] test themselves", "why": "…"}
 ],
 "blank": [                              // 빈칸 추론 — 문항 하나당 하나
  {"s": 4, "answer": "less a weakness than a filter",
   "distractors": ["오답 1", "오답 2", "오답 3", "오답 4"], "why": "근거"}
 ],
 "order": {"split": [3, 5, 7]},          // (A)(B)(C) 덩어리가 시작하는 문장 번호 (정답 순서 기준)
 "insert": {"s": 5},                     // 주어진 문장으로 뺄 문장 번호
 "mc": [                                 // 주제·제목·요지·주장·일치·불일치 — choices[answer]가 정답
  {"kind": "주제", "choices": ["정답", "오답 1", "오답 2", "오답 3", "오답 4"], "answer": 0, "why": "근거"}
 ],
 "summary": {"sentence": "… (A) … (B) …", "answer": ["A", "B"],
             "distractors": [["A", "x"], ["y", "B"], ["y", "x"], ["z", "w"]], "why": "근거"},
 "irrelevant": {"after": 4, "sentence": "흐름과 무관한 문장", "why": "근거"},
 "arrange": [{"s": 6, "ko": ""}]         // ko를 비우면 그 문장의 해석을 우리말로
}
```

## 지문 내용 애니메이션 스토리보드 (`anim`)

`tutorkit video anim`이 쓰는 그림 계획입니다. 설명문은 개념 그림(`kind: "concept"`, `panels`),
일화·이야기는 이야기 연기(`kind: "story"`, `cast` + `shots`). 장면마다 문장 범위 `s`와 선택 질문 `ask`
(`q` · `options` 2~5개 · `answer` · `why` · `kind` 예측|확인|추론 · `after`)를 적습니다.
그림 속 글과 질문은 **지문 내용만으로** 쓰고, 이야기의 말풍선 `say`는 지문 속 대사 그대로입니다 (규칙 M711~M715).
대사는 그 인물의 목소리로 읽습니다 — 목소리는 `cast`의 `look`에 맞춰 자동(`tutorkit voice show`)이고, 인물 하나만 따로 정할 때
`cast`에 `"voice": "F3"`(목소리 이름) · `"speed": 0.9`(0.7~1.5)를 적습니다. 장면의 인물에 `"tone": "whispers"`처럼
대사 말투를 적을 수 있는데, **지문에 근거가 있을 때만**입니다 ("she whispered" → whispers — ElevenLabs v3·v4가 그 말투로 읽음).
형식과 그림 종류는 [VIDEO.md 4절](VIDEO.md#4-지문-내용-애니메이션--스토리보드-anim),
예시는 [01_forgetting.json](../examples/original/01_forgetting.json) · [02_first_speech.json](../examples/original/02_first_speech.json).

## 어법 영역 태그

학생 리포트는 포인트를 어법 영역별로 모아 봅니다. 포인트에 `tags`가 없으면 근거(`why`) 문장의 핵심어로 추정합니다:
수일치 · 태 · 분사 · 동사·준동사 · 관계사 · 접속사·전치사 · 대명사 · 형용사·부사 · 병렬 · 가정법 · 도치 · 비교 ·
가주어·가목적어 · 어순 (어휘 포인트는 '어휘'). 추정이 틀리면 `tags`를 직접 적어 바로잡습니다.

완전한 예시: [examples/original/01_forgetting.json](../examples/original/01_forgetting.json)
