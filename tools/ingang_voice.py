"""인강: 대본(JSON: [{say, tts} | {dur}]) → 줄마다 소리(wav) + 길이. python ingang_voice.py 대본.json 폴더"""
import json, sys
from pathlib import Path
from tutorkit.video.audio import SR, decode
from tutorkit.video.voice import make_voice
from tutorkit.video.voices import load_settings

beats = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
v = make_voice("elevenlabs", out, load_settings("data"))
dur = []
for j, b in enumerate(beats):
    if not b.get("tts"):
        dur.append(float(b["dur"])); continue
    p = v.audio_for(0, j, b["tts"])
    dur.append(round(len(decode(p)) / SR, 3))
    print(j + 1, dur[-1], flush=True)
(out / "dur.json").write_text(json.dumps(dur), encoding="utf-8")
print("sent", v.sent, "total", round(sum(dur), 1))
