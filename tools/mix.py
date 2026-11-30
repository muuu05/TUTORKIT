import json, sys, wave, numpy as np
D, V = sys.argv[1], sys.argv[2]
SR = 44100
meta = json.load(open(D + '/sfx.json')); durs = json.load(open(D + '/dur.json')); beats = json.load(open(D + '/beats.json'))
out = np.zeros(int(SR * (meta['total'] + 0.5)), dtype=np.float32)
def put(t, x, g=1.0):
    i = max(0, int(t * SR)); x = x[:len(out) - i]; out[i:i + len(x)] += x * g
def rd(p):
    w = wave.open(p); a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    return a.reshape(-1, w.getnchannels()).mean(1)
t = 0.5
for j, d in enumerate(durs):
    if beats[j].get('tts'): put(t, rd(f'{V}/01-{j+1:02d}.wav'))
    t += d + meta['gap']
rng = np.random.default_rng(7)
def env(n, a=0.004, k=6.0):
    x = np.arange(n) / SR; return np.minimum(1, x / a) * np.exp(-k * x / (n / SR))
def tone(f0, f1, dur, k=6.0, harm=()):
    n = int(SR * dur); x = np.arange(n) / SR; f = f0 + (f1 - f0) * x / dur; ph = 2 * np.pi * np.cumsum(f) / SR
    y = np.sin(ph) + sum(a * np.sin(m * ph) for m, a in harm); return (y * env(n, k=k)).astype(np.float32)
def noise(dur, k=5.0, lp=0.2):
    n = int(SR * dur); y = rng.standard_normal(n).astype(np.float32)
    for i in range(1, n): y[i] = y[i - 1] + lp * (y[i] - y[i - 1])
    return y * env(n, k=k)
def whoosh():
    n = int(SR * .4); y = noise(.4, k=0, lp=.08); w = np.sin(np.pi * np.arange(n) / n) ** 2; return (y * w).astype(np.float32)
S = {
 'key': (noise(.03, k=8, lp=.6), .10), 'tick': (tone(1400, 1400, .03, k=9), .06), 'tock': (tone(900, 900, .05, k=8), .08), 'thud': (tone(160, 70, .22, k=5), .30),
 'pop': (tone(520, 880, .09, k=5), .16), 'pop2': (tone(700, 1050, .07, k=6), .09),
 'bad': (tone(180, 110, .25, k=4, harm=((2, .5), (3, .35))), .16),
 'error': (np.concatenate([tone(330, 300, .16, k=3, harm=((3, .4),)), tone(220, 150, .34, k=3, harm=((3, .4),))]), .20),
 'ok': (np.concatenate([tone(660, 660, .09, k=4), tone(990, 990, .22, k=5)]), .12),
 'q': (np.concatenate([tone(523, 523, .12, k=3), tone(659, 659, .12, k=3), tone(784, 784, .35, k=5)]), .14),
 'ding': (tone(880, 880, .7, k=6, harm=((1.5, .5), (2, .3))), .16),
 'whoosh': (whoosh(), .22),
}
for tt, kind in meta['ev']:
    x, g = S[kind]; put(tt, x, g)
out = np.clip(out, -1, 1)
w = wave.open(D + '/audio.wav', 'w'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((out * 32767).astype(np.int16).tobytes()); w.close()
from collections import Counter; print(len(out) / SR, Counter(k for _, k in meta['ev']))
