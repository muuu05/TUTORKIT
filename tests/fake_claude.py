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
UNIT = Path(__file__).resolve().parent.parent / "examples" / "units" / "01_forgetting_unit.json"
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


def craft_reply(task: str, bad: bool = False) -> dict:
    """요청한 칸마다 규칙에 맞는 답 (지문을 기계적으로 바꿔서) — bad면 첫 칸의 지문 글을 한 낱말 바꾼다."""
    en = task.split("]\n", 1)[1].split("\n\n[해석", 1)[0].strip()
    keys = re.findall(r"^- (\S+:\S+(?: \S+)?)$", task.split("[쓸 문항", 1)[1], re.M)
    ss = re.split(r"(?<=[.!?])\s+", en)
    ch = ["first idea", "second idea", "third idea", "fourth idea", "fifth idea"]
    out = []
    for key in keys:
        g = key.split(":")[0]
        q = {"key": key, "answer": 2, "why": ["근거는 2번 문장"]}
        if g in ("gist", "topic", "title", "match", "mismatch"):
            q.update(text=en, choices=ch)
        elif g == "summary":
            q.update(text=en, after="Memory (A) when we (B) it.", combos=[[f"a{i}", f"b{i}"] for i in range(5)])
        elif g == "blank":
            w = ss[0].split()
            q.update(text=" ".join(["________"] + w[1:] + ss[1:]), choices=[w[0], "x1", "x2", "x3", "x4"], answer=1)
        elif key == "etc:함축의미":
            w = en.split(" ", 1)
            q.update(text=f"[u|{w[0]}] {w[1]}", choices=ch)
        elif g == "irrelevant":
            mid = ss[1:3] + ["Bananas are yellow."] + ss[3:5]
            parts = [ss[0]] + [f"{c} {x}" for c, x in zip("①②③④⑤", mid, strict=False)]
            q.update(text=" ".join(parts + ss[5:]), answer=3)
        elif key in ("grammar:밑줄", "vocab:밑줄"):
            w = en.split(" ")
            idx = [1, 5, 9, 13, 17]
            orig = w[idx[1]]
            for c, i in zip("①②③④⑤", idx, strict=True):
                w[i] = f"[{c}|{w[i] + 'zz' if c == '②' else w[i]}]"
            q.update(text=" ".join(w), fix=orig, answer=2)
        elif key in ("grammar:양자택일", "vocab:양자택일"):
            w = en.split(" ")
            idx = [2, 6, 10]
            right = [w[i] for i in idx]
            for lab, i in zip("ABC", idx, strict=True):
                w[i] = f"[({lab}) {w[i]} / wrong{lab}]"
            combos = [[f"o{i}a", f"o{i}b", f"o{i}c"] for i in range(5)]
            combos[1] = right
            q.update(text=" ".join(w),
                     boxes=[{"label": f"({x})", "answer": r} for x, r in zip("ABC", right, strict=True)],
                     combos=combos, answer=2)
        elif key == "etc:순서":
            q.update(given=ss[0], parts={"(C)": " ".join(ss[1:3]), "(A)": " ".join(ss[3:5]), "(B)": " ".join(ss[5:])},
                     order="C-A-B")
        elif key == "etc:삽입":
            rest = ss[:3] + ss[4:]
            marks = ["①", "②", "③", "④", "⑤"] + [""] * 20
            text = " ".join(f"{x} ( {c} )" if c else x for x, c in zip(rest, marks, strict=False))
            q.update(given=ss[3], text=text, answer=3)
        out.append(q)
    if bad and out and "text" in out[0]:
        out[0]["text"] = out[0]["text"].replace(" the ", " a ", 1)
    return {"questions": out}


class FakeClaude:
    def __init__(self):
        self.got: list[dict] = []
        self.mode = "ok"
        self.calls = 0
        self.textbook_trans = True
        self.paper_items = [
            {"no": 18, "type": "어법", "form": "객관식", "grammar": ["관계사", "수일치"]},
            {"no": 19, "type": "어법", "form": "객관식", "grammar": ["관계사", "분사"]},
            {"no": 20, "type": "빈칸 추론", "form": "객관식", "grammar": []},
            {"no": 21, "type": "글의 순서", "form": "객관식"},
            {"no": 22, "type": "서술형", "form": "서술형", "grammar": ["태"]},
            {"no": 23, "type": "모르는 유형"},
            {"no": 23, "type": "어휘"},                                   # 같은 번호 두 번 → 첫 줄만
        ]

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
                system = "".join(b.get("text", "") for b in body.get("system") or [])
                if "TUTORKIT-CLASSIFY" in system:                     # 기출 경향 분류 (ai/classify.py)
                    return self._classify(body, task)
                if "TUTORKIT-WORDS" in system:                        # 단어 뜻 채우기 (ai/words.py)
                    ws = [json.loads(x) for x in body["messages"][0]["content"][-1]["text"].splitlines()[1:]]
                    text = json.dumps({"words": [{"id": w["id"], "pos": "동사", "meaning": f"{w['word']}의 뜻",
                                                  "ex_en": f"I {w['word']} it." if w["need_ex"] else "",
                                                  "ex_ko": "예문 해석" if w["need_ex"] else ""} for w in ws]},
                                      ensure_ascii=False)
                    return self._send(200, {"id": "msg_fake", "type": "message", "role": "assistant",
                                            "model": body["model"], "content": [{"type": "text", "text": text}],
                                            "stop_reason": "end_turn", "usage": {"input_tokens": 900,
                                                                                 "output_tokens": 900}})
                if "TUTORKIT-CRAFT" in system:                        # 유형 × 난이도 변형 (ai/craft.py)
                    first = len(body["messages"]) == 1
                    text = json.dumps(craft_reply(body["messages"][0]["content"][-1]["text"],
                                                  bad=fake.mode == "craft_bad_first" and first), ensure_ascii=False)
                    return self._send(200, {"id": "msg_fake", "type": "message", "role": "assistant",
                                            "model": body["model"], "content": [{"type": "text", "text": text}],
                                            "stop_reason": "end_turn", "usage": {"input_tokens": 4000,
                                                                                 "output_tokens": 1200}})
                if "TUTORKIT-TEXTBOOK-READ" in system:                # 교과서 본문 읽기 (ai/textbook.py)
                    return self._textbook_read(body)
                if "TUTORKIT-TEXTBOOK-WRITE" in system:               # 풀이 쓰기
                    return self._textbook_write(body)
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

            def _textbook_read(self, body):
                u = json.loads(UNIT.read_text(encoding="utf-8"))
                if fake.mode == "textbook_garbage":
                    text = "읽을 수 없어요."
                else:
                    secs = [{"key": s["key"], "title": s["title"], "sents": list(s["text"]),
                             "trans": list(s["trans"]) if fake.textbook_trans else []} for s in u["sections"]]
                    if fake.mode == "textbook_altered":                 # 사진을 틀리게 읽은 경우
                        secs[0]["sents"][0] = secs[0]["sents"][0].replace("memory", "memorie", 1)
                    text = "```json\n" + json.dumps({"title": u["title"], "sections": secs, "notes": []},
                                                   ensure_ascii=False) + "\n```"
                self._send(200, {"id": "msg_fake", "type": "message", "role": "assistant", "model": body["model"],
                                 "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                                 "usage": {"input_tokens": 6000, "output_tokens": 1500}})

            def _textbook_write(self, body):
                u = json.loads(UNIT.read_text(encoding="utf-8"))
                for s in u["sections"]:             # 본문을 일부러 틀리게 — 서버가 초안 것으로 되돌려야 한다
                    s["text"] = ["TAMPERED."] * len(s["text"])
                u["license"] = "original"
                text = "```json\n" + json.dumps(u, ensure_ascii=False) + "\n```"
                self._send(200, {"id": "msg_fake", "type": "message", "role": "assistant", "model": body["model"],
                                 "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                                 "usage": {"input_tokens": 9000, "output_tokens": 9000}})

            def _classify(self, body, task):
                has_pdf = any(c.get("type") == "document" for c in body["messages"][0]["content"])
                if fake.mode == "classify_garbage":
                    text = "분류할 수 없어요."
                elif has_pdf:
                    text = json.dumps({"exam": "가상고 2학년 1학기 중간", "items": fake.paper_items},
                                      ensure_ascii=False)
                else:
                    orig = re.search(r"원래 유형\(데이터에 적힌 것\): (.*)", task).group(1)
                    obj = {"type": "어법", "grammar": ["관계사", "동사·준동사", "없는영역"]} if "어법" in orig else \
                        {"type": "빈칸 추론" if "빈칸" in orig else "글의 순서", "grammar": []}
                    text = "```json\n" + json.dumps(obj, ensure_ascii=False) + "\n```"
                self._send(200, {"id": "msg_fake", "type": "message", "role": "assistant", "model": body["model"],
                                 "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                                 "usage": {"input_tokens": 5000, "output_tokens": 800}})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self
