"""python -m majorkit key   — 새 로그인 키 (한 번만 보여 줌, 예전 키 · 로그인은 모두 무효)
python -m majorkit serve — 내 PC에서 시험 (http://127.0.0.1:8090)"""
import os
import sys

from . import app as A

cmd = sys.argv[1] if len(sys.argv) > 1 else ""
if cmd == "key":
    print(f"저장소: {A.DATA.resolve()}")
    print("새 키 (지금만 보여요 — 적어 두고, 채팅 · 저장소에 붙이지 마세요):\n\n  " + A.new_key() + "\n")
elif cmd == "serve":
    os.environ.setdefault("MAJORKIT_INSECURE", "1")
    A.create_app().run("127.0.0.1", 8090)
else:
    print(__doc__)
