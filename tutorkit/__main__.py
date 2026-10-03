# -*- coding: utf-8 -*-
"""명령줄 사용법 (README의 '빠른 시작' 참고)

  python -m tutorkit extract 문제지.pdf 해설지.pdf --q 21,29,32 --exam "2022.11 고1" -o raw/2211.json
  python -m tutorkit naesin examples/naesin -o out --name 2학기기말 --source raw/*.json
  python -m tutorkit vocab examples/vocab/day29-39_t1.json -o out/vocab_t1.pdf
  python -m tutorkit check examples/naesin --source raw/*.json
"""
import argparse, glob, json, os, sys
from . import extract as X, verify as V


def _load_dir(d):
    files = sorted(glob.glob(os.path.join(d, "*.json")))
    return [json.load(open(f, encoding="utf-8")) for f in files]


def _load_sources(paths):
    src = {}
    for p in paths or []:
        for f in glob.glob(p):
            R = json.load(open(f, encoding="utf-8"))
            for k, v in R["questions"].items():
                src[f"{R['exam_short']}|{k.replace('_passage','')}"] = v if not k.endswith('_passage') else v + "\n" + src.get(f"{R['exam_short']}|{k.replace('_passage','')}", "")
    return src


def cmd_extract(a):
    nums = [int(x) for x in a.q.split(",")]
    R = X.extract(a.mun, a.hsj, nums); R["exam_short"] = a.exam
    os.makedirs(os.path.dirname(a.o) or ".", exist_ok=True)
    json.dump(R, open(a.o, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"추출 완료 → {a.o}  (문항 {sorted(R['questions'])}, 해석 {sorted(R['translations'])})")
    if a.keyimg:
        X.answer_key_image(a.hsj, a.keyimg); print(f"정답표 이미지 → {a.keyimg}  ※ 정답은 이 이미지로 확정")


def cmd_check(a):
    P = _load_dir(a.data); ok = True
    probs = V.check_naesin_data(P)
    print("데이터 검사:", "통과" if not probs else f"{len(probs)}건"); [print("  -", p) for p in probs]
    ok &= not probs
    if a.source:
        total, miss = V.check_transcription(P, _load_sources(a.source))
        print(f"원문 대조: 조각 {total}개 중 불일치 {len(miss)}건"); [print("  -", m) for m in miss]
        ok &= not miss
    return ok


def cmd_naesin(a):
    from . import naesin as N
    ok = cmd_check(a)
    if not ok and not a.force:
        sys.exit("검사를 통과하지 못해 중단합니다 (--force로 강제 진행 가능)")
    P = N.autofit(_load_dir(a.data))
    os.makedirs(a.o, exist_ok=True)
    for teacher, tag in ((False, "student"), (True, "teacher")):
        out = os.path.join(a.o, f"{a.name}_{tag}.pdf")
        N.build(P, teacher, out)
        sizes, issues = V.check_naesin_layout(out)
        print(f"  {tag}: 지문별 쪽수 {sizes} | 레이아웃 {'통과' if not issues else issues}")


def cmd_vocab(a):
    from . import vocab as VO
    T = json.load(open(a.test, encoding="utf-8"))
    os.makedirs(os.path.dirname(a.o) or ".", exist_ok=True)
    keys = VO.build(T, a.o)
    print(f"어휘 시험지 → {a.o}  정답 {' '.join(f'{i}{k}' for i, k in enumerate(keys, 1))}")


def main():
    ap = argparse.ArgumentParser(prog="tutorkit")
    sp = ap.add_subparsers(dest="cmd", required=True)
    e = sp.add_parser("extract"); e.add_argument("mun"); e.add_argument("hsj"); e.add_argument("--q", required=True)
    e.add_argument("--exam", required=True); e.add_argument("-o", required=True); e.add_argument("--keyimg")
    c = sp.add_parser("check"); c.add_argument("data"); c.add_argument("--source", nargs="*")
    n = sp.add_parser("naesin"); n.add_argument("data"); n.add_argument("-o", required=True)
    n.add_argument("--name", default="naesin"); n.add_argument("--source", nargs="*"); n.add_argument("--force", action="store_true")
    v = sp.add_parser("vocab"); v.add_argument("test"); v.add_argument("-o", required=True)
    a = ap.parse_args()
    {"extract": cmd_extract, "check": cmd_check, "naesin": cmd_naesin, "vocab": cmd_vocab}[a.cmd](a)


if __name__ == "__main__":
    main()
