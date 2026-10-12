"""서버 콘솔용 작은 명령 — typer 없이 (PythonAnywhere · Fly.io 서버에서).

    python -m tutorkit.web init    --data 저장소    처음 한 번: 준비 + 선생님 키 (한 번만 보임)
    python -m tutorkit.web key     --data 저장소    선생님 키 새로 만들기 (이전 키는 바로 무효)
    python -m tutorkit.web prepare --data 저장소    준비만 (키는 만들지 않음 — 컨테이너 시작용)
    python -m tutorkit.web remind  --data 저장소    마감 전날 알림을 지금 한 번 확인 (서버 안 타이머가 없는 곳용)
"""

from __future__ import annotations

import argparse

from . import data_dir, init_data, prepare, set_teacher_key, store_exists


def _show(key: str, rotated: bool = False) -> None:
    print("선생님 키 (지금 한 번만 보입니다 — 비밀번호 관리자에 적어 두세요):\n")
    print(f"    {key}\n")
    print("· 대시보드(/t) 로그인과 PC에 씁니다 — PC에는 저장소 폴더에서 `tutorkit web connect`(입력 칸에 붙여 넣기).")
    print("· 채팅 · 저장소 · 캡처에 붙이지 마세요.")
    if rotated:
        print("· 이전 키는 이제 못 쓰고, 그 키로 로그인해 있던 기기도 모두 로그아웃됩니다 (새 키로 다시 로그인).")


def _remind(data) -> None:
    import os

    from . import VAPID_FILE, db, notify

    if not store_exists(data):
        raise SystemExit(f"서버 저장소가 없습니다: {data_dir(data)}")
    d = prepare(data)
    if notify.webpush is None or not (d / VAPID_FILE).exists():
        raise SystemExit("알림을 보낼 수 없습니다 — cryptography 설치 필요")
    cfg = {"DB": str(d / db.DB_NAME), "ANALYTICS": str(d / db.ANALYTICS_NAME), "VAPID_KEY": str(d / VAPID_FILE),
           "PUSH_SUBJECT": os.environ.get("TUTORKIT_WEB_URL", "").strip().rstrip("/") or None}
    print(f"마감 전날 알림: {notify.run_due(cfg)}명에게 보냄")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m tutorkit.web")
    ap.add_argument("command", choices=["init", "key", "prepare", "remind"])
    ap.add_argument("--data", default=None, help="저장소 폴더 (기본: TUTORKIT_WEB_DATA 또는 ./webdata)")
    a = ap.parse_args(argv)
    if a.command == "prepare":
        print(f"준비됨: {prepare(a.data)}")
    elif a.command == "remind":
        _remind(a.data)
    elif a.command == "init":
        key = init_data(a.data)
        print(f"저장소: {data_dir(a.data)}")
        if key:
            _show(key)
        else:
            print(f"이미 준비돼 있습니다. 선생님 키를 바꾸려면: python -m tutorkit.web key --data {data_dir(a.data)}")
    else:
        if not store_exists(a.data):
            raise SystemExit(f"서버 저장소가 없습니다: {data_dir(a.data)}\n"
                             "  --data로 저장소 폴더를 지정하세요 (처음 설치라면 init).")
        _show(set_teacher_key(a.data), rotated=True)


if __name__ == "__main__":
    main()
