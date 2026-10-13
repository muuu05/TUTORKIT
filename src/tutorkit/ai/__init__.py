"""Claude API로 지문 데이터 쓰기 — 모의고사 PDF에서 뽑은 원문 · 해설지를 tutorkit 지문 JSON으로.

    claude.py   Messages API 작은 클라이언트 (urllib) · 요금 · 오류 안내
    author.py   번호 · 시험 이름 읽기, 작성 지침 + 예시로 묻고, 규칙 검사(S201 원문 · S202 해석) 결과로 고쳐 쓰기
    guide.md    작성 지침 (서버 이미지에 docs/가 없어서 패키지 안에)
    examples/   유형별 완성 데이터 예시 (examples/와 같은 파일 — tests가 같은지 확인)

키는 환경 변수 ANTHROPIC_API_KEY로만 (PC: `tutorkit ai key`, 서버: `tutorkit web secret`).
선생님 확인(★) 없이 학생에게 가지 않는다 — 만든 지문은 [만들기]에서 미리보기 뒤에 배정한다.
"""
