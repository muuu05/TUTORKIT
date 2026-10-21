"""가짜 Claude API 서버 — 요청 모양을 보고, 자작 지문(01_forgetting)으로 만든 '지문 JSON'을 돌려준다.

mode: ok · bad_first(첫 답만 원문 한 낱말을 바꿈 → S201) · bad_always · garbage(JSON 없음) · credit(크레딧 부족) ·
429_once(한 번 막힌 뒤 됨) · spend_limit(Console에서 정한 사용 한도) · tier_cap(등급의 한 달 최대 사용액).
test_ai가 쓴다.
"""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KEY = "sk-ant-test-key-not-real-0000000000"
FORGET = Path(__file__).resolve().parent.parent / "examples" / "original" / "01_forgetting.json"


def plain_english(en: str) -> str:
    """완성 지문 문장 → 시험지 원문처럼 (번호표 표시 떼고, 정답 반영 부분은 빈칸)."""
    en = re.sub(r"\[\[\d+\|([^\]]*?)\]\]", r"\1", en)
    return re.sub(r"<<.*?>>", "__________", en)


def passage_reply(task: str, *, altered: bool = False) -> dict:
    d = json.loads(FORGET.read_text(encoding="utf-8"))
    exam = re.search(r"^exam: (.*)$", task, re.M).group(1)
    short = re.search(r"^exam_short: (.*)$", task, re.M).group(1)
    no = int(re.search(r"^no: (\d+)", task, re.M).group(1))
    d.update(exam=exam, exam_short=short, no=no, license="restricted", type="빈칸 추론")
    if altered:
        en, ko = d["sents"][1]
        d["sents"][1] = [en.replace("recent research", "new research"), ko]
    return d


class FakeClaude:
    def __init__(self):
        self.got: list[dict] = []
        self.mode = "ok"
        self.calls = 0

    def start(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj, headers=None):
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("content-type", "application/json")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _auth(self) -> bool:
                if self.headers.get("x-api-key") != KEY or self.headers.get("anthropic-version") != "2023-06-01":
                    self._send(401, {"type": "error", "error": {"type": "authentication_error",
                                                                "message": "invalid x-api-key"}})
                    return False
                return True

            def do_GET(self):
                if not self._auth():
                    return
                if self.path.startswith("/v1/models"):
                    self._send(200, {"data": [{"id": "claude-opus-5-5"}, {"id": "claude-sonnet-5-5"},
                                              {"id": "claude-haiku-5-5"}]})
                else:
                    self._send(404, {"type": "error", "error": {"type": "not_found_error", "message": "no"}})

            def do_POST(self):
                if not self._auth():
                    return
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)).decode("utf-8"))
                fake.got.append(body)
                fake.calls += 1
                if fake.mode == "credit":
                    return self._send(400, {"type": "error", "error": {"type": "invalid_request_error",
                                      "message": "Your credit balance is too low to access the Anthropic API."}})
                if fake.mode == "spend_limit":                 # 공식 문서의 오류 모양 (rate-limits, 2026-10-13)
                    return self._send(400, {"type": "error", "error": {"type": "invalid_request_error", "message":
                                      "You have reached your specified API usage limits. You will regain access on "
                                      "2026-11-01 at 00:00 UTC."}})
                if fake.mode == "tier_cap":
                    return self._send(429, {"type": "error", "error": {"type": "rate_limit_error", "message":
                                      "Monthly spend limit reached.",
                                      "details": {"error_code": "enforced_spend_limit_reached"}}})
                if fake.mode == "429_once" and fake.calls == 1:
                    return self._send(429, {"type": "error", "error": {"type": "rate_limit_error", "message": "slow"}},
                                      {"retry-after": "0"})
                task = body["messages"][0]["content"][-1]["text"]
                first = len(body["messages"]) == 1
                if fake.mode == "garbage":
                    text = "죄송해요, 지금은 쓸 수 없어요."
                else:
                    altered = fake.mode == "bad_always" or (fake.mode == "bad_first" and first)
                    text = "```json\n" + json.dumps(passage_reply(task, altered=altered), ensure_ascii=False) + "\n```"
                usage = {"input_tokens": 3000, "output_tokens": 4000,
                         "cache_creation_input_tokens": 9000 if fake.calls == 1 else 0,
                         "cache_read_input_tokens": 0 if fake.calls == 1 else 9000}
                self._send(200, {"id": "msg_fake", "type": "message", "role": "assistant", "model": body["model"],
                                 "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                                 "usage": usage})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self
