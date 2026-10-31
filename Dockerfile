# tutorkit 웹 서비스 컨테이너 (Fly.io 등) — docs/WEB.md
# 서버에는 웹 + 폰에서 만들기(수업 페이지 · 변형 숙제) + 노트북 인쇄용 PDF에 필요한 것만 설치한다 (브라우저 없이).
# cryptography는 알림(웹 푸시) 암호화, numpy · imageio-ffmpeg는 목소리(ElevenLabs) 다듬기 · mp3, tinycss2는 규칙 모듈용,
# pdfplumber · pypdfium2는 모의고사 PDF에서 원문 · 해설 · 정답표 그림 뽑기(Claude API로 지문 쓰기 전에),
# weasyprint + pango + 글꼴은 인쇄용 PDF (2.0.0.dev22 — PC의 tutorkit naesin · variant와 같은 모양).

# ⓪ 글꼴만 꺼내는 단계 — 자료 템플릿이 쓰는 Noto Sans CJK 세 굵기(400 · 700 · 900)만 가져온다.
#    패키지 전체(약 300MB)를 넣지 않으려고. PC와 같은 글꼴 파일이라 1쪽 자동 맞춤 결과가 같다 (2026-10-27 비교: 10쪽 모두 같음).
FROM python:3.12-slim AS fonts
RUN apt-get update && apt-get install -y --no-install-recommends fonts-noto-cjk fonts-noto-cjk-extra \
    && mkdir /fonts && cp /usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc \
       /usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc /usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc /fonts/

FROM python:3.12-slim
WORKDIR /app
# ① 시스템 부품: WeasyPrint가 쓰는 pango(글자 배치) + 영문 DejaVu 글꼴. 한글 글꼴 세 개는 ⓪에서 (약 59MB).
#    이 층들은 잘 바뀌지 않아 한 번 올리면 다음 배포부터는 다시 올리지 않는다.
RUN apt-get update && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
      fonts-dejavu-core fontconfig && rm -rf /var/lib/apt/lists/*
COPY --from=fonts /fonts /usr/share/fonts/opentype/noto
RUN fc-cache -f >/dev/null
# ② 파이썬 부품(의존 패키지)만 먼저 — 이 줄이 그대로면 빌더가 지난번 층을 다시 쓰고 레지스트리에도 이미 있어서,
#    코드만 바뀐 배포는 아래의 작은 층(몇 MB)만 올라간다.
#    (예전에는 코드와 부품이 한 층이라 배포 때마다 76MB를 다시 올렸음 — 2026-10-21 올리기가 17분 넘게 멈춤)
RUN pip install --no-cache-dir "flask>=3.0" "pydantic>=2" "jinja2>=3.1" "cryptography>=41" "gunicorn>=22" \
      "numpy>=1.24" "imageio-ffmpeg>=0.4.9" "tinycss2>=1.2" "pdfplumber>=0.10" "pypdfium2>=4"
RUN pip install --no-cache-dir "weasyprint>=62"
# PDF 레이아웃 검사(rules/layout.py)가 lxml로 HTML을 읽는다 — 빠져서 서버 PDF가 모두 실패했었다 (2026-10-31).
# 서버에 없는 부품을 쓰면 tests/test_server_image.py가 잡는다.
RUN pip install --no-cache-dir "lxml>=5"
# ③ tutorkit 코드 (부품은 위에서 설치 — --no-deps)
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --no-deps .
ENV TUTORKIT_WEB_DATA=/data TUTORKIT_WEB_PROXIES=1 PYTHONUNBUFFERED=1
EXPOSE 8080
# 시작할 때 저장소만 준비하고(키는 만들지 않음 · 이전 판 옮기기), 서버를 띄운다. 일꾼은 하나(-w 1) —
# 마감 알림 타이머가 한 번만 돌고, SQLite 파일 하나를 한 프로세스가 쓰게. 인쇄용 PDF는 만들 때만 따로 프로세스를
# 띄워(printjob.py) 메모리(약 350MB)를 끝나면 돌려준다. 선생님 키는 처음 한 번:
#   fly ssh console -C "python -m tutorkit.web key --data /data"
CMD ["sh", "-c", "python -m tutorkit.web prepare && exec gunicorn -w 1 --threads 4 -b 0.0.0.0:8080 tutorkit.web.wsgi:app"]
