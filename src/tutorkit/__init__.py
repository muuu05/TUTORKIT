"""tutorkit — 과외 자료 제작 툴킷 (김병무 × Claude)

데이터(지문 JSON) → 규칙 검수 → 흑백 인쇄용 PDF.

모듈
  model      지문 데이터 모델 (schema v2, v1 호환)
  markup     인라인 마크업 파서 ([[n|..]] · <<..>> · {..} · `..`)
  io         읽기·쓰기·v1 변환
  rules      규칙 엔진 — 제작 원칙을 검사 가능한 규칙으로 (D·S·P·L·V·W)
  render     Jinja2 템플릿 + WeasyPrint (naesin · variants · vocab)
  variants   변형 문제 생성기 (12유형)
  tags       출제 포인트의 어법 영역 태그 (직접 지정 또는 자동 추정)
  bank       문항 은행 · 학생 기록 (텍스트 원본 + SQLite 색인)
  report     학생 리포트 · 다음 수업 제안
  extract    기출 PDF(문제지·해설지)에서 문항·해석·정답표 추출
  vocab      어휘 시험지 데이터 (범위 판정·정답 셔플)
"""

__version__ = "2.0.0.dev37"
