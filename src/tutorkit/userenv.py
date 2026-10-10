"""사용자 환경 변수 — 비밀(API 키)을 화면에 보이지 않게 받아 사용자 환경 변수에 두고 읽기.

키 · 비밀은 환경 변수로만 둔다 (CLAUDE.md). 이 모듈은 값을 화면에 출력하지 않는다.

- Windows: `setx`와 같은 곳(HKCU\\Environment)에 쓰고 읽는다. 저장한 값을 먼저 쓰므로 이미 열려 있던
  PowerShell 창에서도 새 창을 열지 않고 바로 쓰이고, 그 창에 남은 옛 값 때문에 헷갈리지 않는다.
- 다른 OS: 프로세스 환경 변수만 읽는다 (저장은 셸 설정 파일에 직접).
"""

from __future__ import annotations

import os
import sys

ENV_KEY = "Environment"


def _saved(name: str) -> str:
    """Windows 사용자 환경 변수(HKCU\\Environment)의 값 — 없거나 Windows가 아니면 ''."""
    if sys.platform != "win32":
        return ""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ENV_KEY) as k:
            value, _ = winreg.QueryValueEx(k, name)
        return str(value).strip()
    except OSError:
        return ""


def get(name: str) -> str:
    """저장한 사용자 환경 변수(Windows) → 이 프로세스의 환경 변수 순서로."""
    return _saved(name) or os.environ.get(name, "").strip()


def save(name: str, value: str | None) -> None:
    """사용자 환경 변수에 저장 (None이면 지움). Windows만 — 다른 OS는 RuntimeError로 안내."""
    if sys.platform != "win32":
        raise RuntimeError(f"이 PC는 Windows가 아니라서 셸 설정 파일에 직접 넣어 주세요: export {name}=…")
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ENV_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if value is None:
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value
    _announce()


def _announce() -> None:
    """새로 여는 창에 환경 변수가 바뀌었다고 알림 (setx와 같은 방식) — 실패해도 저장은 그대로."""
    try:
        import ctypes

        result = ctypes.c_size_t()
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, ENV_KEY, 0x0002, 3000, ctypes.byref(result))
    except Exception:  # noqa: BLE001 — 알림은 덤
        pass


def read_secret(prompt: str) -> str:
    """화면에 보이지 않게 한 줄 입력 — Windows 창에서는 글자마다 *, 붙여 넣기(Ctrl+V · 오른쪽 클릭) 가능."""
    if sys.platform == "win32" and sys.stdin.isatty():
        import msvcrt

        sys.stdout.write(prompt)
        sys.stdout.flush()
        buf: list[str] = []
        while True:
            ch = msvcrt.getwch()
            if ch in ("\r", "\n"):
                break
            if ch == "\x03":                                   # Ctrl+C
                sys.stdout.write("\n")
                raise KeyboardInterrupt
            if ch == "\x08":                                   # 지우기
                if buf:
                    buf.pop()
                    sys.stdout.write("\b \b")
                    sys.stdout.flush()
                continue
            if ch in ("\x00", "\xe0"):                         # 화살표 같은 특수 키는 건너뜀
                msvcrt.getwch()
                continue
            if ch < " ":
                continue
            buf.append(ch)
            sys.stdout.write("*")
            sys.stdout.flush()
        sys.stdout.write("\n")
        sys.stdout.flush()
        return _unwrap("".join(buf))
    import getpass

    return _unwrap(getpass.getpass(prompt))


def _unwrap(text: str) -> str:
    """붙여 넣기 표시(터미널의 bracketed paste: ESC[200~ … ESC[201~)가 섞여 들어오면 떼어 낸다."""
    for mark in ("\x1b[200~", "\x1b[201~", "[200~", "[201~"):
        text = text.replace(mark, "")
    return text.strip()
