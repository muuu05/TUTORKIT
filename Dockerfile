FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN pip install --no-cache-dir "flask>=3.0" "gunicorn>=22" "pypdfium2>=4" "pillow>=10"
COPY majorkit ./majorkit
ENV MAJORKIT_DATA=/data PYTHONUNBUFFERED=1
# 일꾼(-w) 하나 — SQLite 파일 하나 · 작업 스레드 하나
CMD ["gunicorn", "-w", "1", "--threads", "6", "--timeout", "120", "-b", "0.0.0.0:8080", "majorkit.wsgi:app"]
