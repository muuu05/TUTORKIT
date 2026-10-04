"""WSGI 입구 — PythonAnywhere의 WSGI 설정 파일이나 gunicorn이 부른다 (docs/WEB.md).

    환경 변수 TUTORKIT_WEB_DATA = 서버 저장소 폴더 (python -m tutorkit.web init 으로 만든 곳)
"""

from tutorkit.web import create_app

app = create_app()
application = app
