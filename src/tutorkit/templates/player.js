/* 누르는 수업 페이지 — video.js의 seek(t)를 실시간으로 돌리고, 질문에서 학생의 답을 기다린다.
 *
 * 질문(holds)에 닿으면 시계가 멈추고, 답을 누르면 정답 공개 시각으로 넘어가 이어서 재생한다.
 * 효과음은 Web Audio로 직접 합성하고(파일 없음), 목소리가 있으면 시계에 맞춰 같이 재생한다.
 * 끝나면 첫 시도의 답을 '결과 한 줄'로 보여 준다 → 학생이 선생님께 보내면 `tutorkit record`로 기록.
 */
(() => {
  "use strict";
  const C = window.CUES, TK = window.TK;
  const CIRCLED = ["①", "②", "③", "④", "⑤"];
  const $ = (s) => document.querySelector(s);
  const player = $(".player"), scaler = $(".scaler"), viewport = $(".viewport");
  const startScreen = $(".start-screen"), resultScreen = $(".result-screen");
  const panelSub = $(".panel-sub"), panelAsk = $(".panel-ask"), panelFb = $(".panel-fb"), sceneLabel = $(".c-scene");
  const holds = C.holds || [];
  const resumes = new Map(holds.map((h) => [h.resume.toFixed(3), h]));
  const nq = (C.keys || "").length;
  let t = 0, playing = false, last = 0, hold = null, muted = false, finished = false, fbScene = -1;
  const done = new Set();
  const first = {};                                    // 첫 시도의 답 (다시 봐도 바뀌지 않음)

  // ---- 화면 크기 맞춤 ----------------------------------------------------------
  const fitView = () => {
    const s = Math.min(viewport.clientWidth / 1920, viewport.clientHeight / 1080);
    scaler.style.transform = `translate(-50%, -50%) scale(${s})`;
  };
  addEventListener("resize", fitView);
  // 휴대폰을 돌려 가로·세로가 바뀌면 질문 카드 크기가 달라진다 → 다시 맞춤
  const short = matchMedia("(orientation: landscape) and (max-height: 520px)");
  const refit = () => { window.fitAll(); window.seek(t); };
  if (short.addEventListener) short.addEventListener("change", refit);

  // ---- 효과음 (Web Audio 합성) -------------------------------------------------
  let ac = null;
  const ctx = () => {
    if (!ac) { const A = window.AudioContext || window.webkitAudioContext; ac = A ? new A() : null; }
    return ac;
  };
  const env = (g, at, peak, decay, len) => {
    g.gain.setValueAtTime(0.0001, at);
    g.gain.exponentialRampToValueAtTime(peak, at + 0.006);
    g.gain.exponentialRampToValueAtTime(0.0001, at + Math.max(len, decay * 4));
  };
  const osc = (freq, at, len, peak, decay, to) => {
    const a = ctx(), o = a.createOscillator(), g = a.createGain();
    o.type = "sine";
    o.frequency.setValueAtTime(freq, at);
    if (to) o.frequency.exponentialRampToValueAtTime(to, at + len);
    env(g, at, peak, decay, len);
    o.connect(g).connect(a.destination);
    o.start(at);
    o.stop(at + len + 0.05);
  };
  const SFX = {
    pop: (at) => osc(520, at, 0.12, 0.25, 0.035, 1420),
    ding: (at) => { osc(1318.5, at, 0.9, 0.16, 0.28); osc(1975.5, at, 0.9, 0.1, 0.28); },
    no: (at) => osc(240, at, 0.32, 0.22, 0.09, 150),
    swish: (at) => {
      const a = ctx(), n = Math.floor(a.sampleRate * 0.24), buf = a.createBuffer(1, n, a.sampleRate), d = buf.getChannelData(0);
      for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(Math.sin((Math.PI * i) / n), 2) * 0.35;
      const src = a.createBufferSource(), f = a.createBiquadFilter();
      f.type = "bandpass"; f.frequency.value = 2400; f.Q.value = 0.7;
      src.buffer = buf; src.connect(f).connect(a.destination); src.start(at);
    },
    tick: () => {},                                    // 수업 페이지에는 3·2·1 대신 '답을 눌러 보세요'
  };
  const sfx = (kind) => {
    const a = ctx();
    if (muted || !a || !SFX[kind]) return;
    if (a.state === "suspended") a.resume();
    try { SFX[kind](a.currentTime + 0.01); } catch (e) { /* 소리 없이 계속 */ }
  };

  // ---- 목소리 (있으면) -----------------------------------------------------------
  const voice = C.voice ? new Audio(C.voice) : null;
  const syncVoice = () => {
    if (!voice) return;
    voice.muted = muted;
    if (!playing || hold || finished) { if (!voice.paused) voice.pause(); return; }
    if (voice.paused) { voice.currentTime = Math.min(t, voice.duration || t); voice.play().catch(() => {}); }
    else if (Math.abs(voice.currentTime - t) > 0.25) voice.currentTime = t;
  };

  // ---- 질문 ------------------------------------------------------------------
  const optionEls = (q) => [...document.querySelectorAll(`.ask-opt[data-q="${q}"], .opt[data-q="${q}"]`)];
  const quizLine = (scene) => {                         // 퀴즈 문장 — 선택지 자리를 빈칸으로
    const ql = scene && scene.querySelector(".qline");
    if (!ql) return "";
    const c = ql.cloneNode(true);
    const o = c.querySelector(".opts");
    if (o) { const b = document.createElement("span"); b.className = "blank"; b.textContent = "?"; o.replaceWith(b); }
    return `<div class="pctx">${c.innerHTML}</div>`;
  };
  const startHold = (h) => {
    hold = h;
    player.classList.add("waiting");
    const els = optionEls(h.q);
    const layer = document.querySelector(`.ask-layer[data-q="${h.q}"]`);
    const scene = els[0] ? els[0].closest(".scene") : null;
    const qtext = layer ? layer.querySelector(".ask-q").innerHTML : ((scene && scene.querySelector(".ask")) || {}).innerHTML || "";
    panelAsk.innerHTML = `<div class="pq">${qtext}</div>${layer ? "" : quizLine(scene)}` + els.map((el, i) => {
      const tx = el.querySelector(".tx") ? el.querySelector(".tx").innerHTML : el.firstChild.textContent.trim();
      return `<button type="button" data-i="${i}">${CIRCLED[i]} ${tx}</button>`;
    }).join("");
    panelAsk.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => answer(+b.dataset.i)));
    syncVoice();
  };
  const answer = (i) => {
    if (!hold) return;
    const q = hold.q;
    TK.chosen[q] = i;
    if (first[q] === undefined) first[q] = i;
    done.add(q);
    player.classList.remove("waiting");
    panelAsk.innerHTML = "";
    t = hold.resume;
    hold = null;
    last = performance.now();
    const ok = i === TK.key[q];
    sfx(ok ? "ding" : "no");
    panelFb.className = `panel-fb ${ok ? "ok" : "no"}`;            // 휴대폰 세로: 맞았는지 크게
    panelFb.textContent = ok ? "맞았어요!" : `아쉬워요! 정답은 ${CIRCLED[TK.key[q]]}`;
    fbScene = sceneAt(t);
    if (window.markDirty) window.markDirty();
  };
  document.addEventListener("click", (e) => {
    const el = e.target.closest(".ask-opt[data-q], .opt[data-q]");
    if (el && hold && +el.dataset.q === hold.q) answer(+el.dataset.opt);
  });

  // ---- 재생 ------------------------------------------------------------------
  const sceneAt = (x) => {
    let k = 0;
    C.scenes.forEach((s, i) => { if (x >= s[0]) k = i; });
    return k;
  };
  const label = () => {
    const k = sceneAt(t);
    sceneLabel.textContent = `${k + 1}/${C.scenes.length} · ${C.titles[k] || ""}`;
  };
  let lastSub = null;
  const clearFb = () => { fbScene = -1; panelFb.className = "panel-fb"; panelFb.textContent = ""; };
  const syncPanel = () => {
    if (TK.sub !== lastSub) { lastSub = TK.sub; panelSub.innerHTML = hold ? "" : TK.sub || ""; }
    if (fbScene !== -1 && sceneAt(t) !== fbScene) clearFb();
    label();
  };
  const play = () => { if (finished) return; playing = true; last = performance.now(); player.classList.add("playing"); syncVoice(); };
  const pause = () => { playing = false; player.classList.remove("playing"); syncVoice(); };
  const jump = (x) => {
    t = Math.max(0, Math.min(x, C.total - 0.01));
    if (hold && Math.abs(t - hold.t) > 0.01) { hold = null; player.classList.remove("waiting"); panelAsk.innerHTML = ""; }
    clearFb();
    window.seek(t);
    syncPanel();
    if (voice) voice.currentTime = t;
  };

  const step = (now, dtFixed) => {
    if (!playing || hold || finished) { last = now; return; }
    const dt = dtFixed ?? Math.max(0, Math.min(0.1, (now - last) / 1000));   // rAF 시각은 클릭보다 앞설 수 있다
    last = now;
    let nt = t + dt;
    const h = holds.find((x) => !done.has(x.q) && t <= x.t + 1e-6 && nt >= x.t);
    if (h) nt = h.t;
    for (const [st, kind] of C.sfx || []) {
      if (st > t && st <= nt && !(resumes.has(st.toFixed(3)) && (kind === "ding"))) sfx(kind);
    }
    t = nt;
    if (t >= C.total) { t = C.total; window.seek(t); finish(); return; }
    window.seek(t);
    syncPanel();
    if (h) startHold(h);
    syncVoice();
  };
  const frame = (now) => { requestAnimationFrame(frame); step(now); };

  // ---- 끝 · 결과 ---------------------------------------------------------------
  const finish = () => {
    finished = true;
    pause();
    const marks = [];
    let right = 0;
    for (let q = 0; q < nq; q++) {
      const a = first[q];
      const ok = a !== undefined && a === TK.key[q];
      right += ok ? 1 : 0;
      marks.push(`<li class="${ok ? "ok" : "no"}">${q + 1}번 ${a === undefined ? "–" : CIRCLED[a]}</li>`);
    }
    $(".result-score").textContent = nq ? `${nq}문제 중 ${right}문제 정답 (첫 시도)` : "끝까지 함께 했어요!";
    $(".result-list").innerHTML = marks.join("");
    const code = Array.from({ length: nq }, (_, q) => (first[q] === undefined ? "-" : CIRCLED[first[q]])).join("");
    const line = `${C.set_id || C.lesson || ""} ${code}`.trim();
    $(".result-code").textContent = line;
    $(".result-code-wrap").hidden = !nq;
    resultScreen.hidden = false;
  };
  $(".copy-btn").addEventListener("click", async (e) => {
    const text = $(".result-code").textContent;
    try { await navigator.clipboard.writeText(text); }
    catch (err) {
      const r = document.createRange(); r.selectNodeContents($(".result-code"));
      const s = getSelection(); s.removeAllRanges(); s.addRange(r);
      try { document.execCommand("copy"); } catch (err2) { /* 직접 선택해서 복사 */ }
    }
    e.target.classList.add("done");
    e.target.textContent = "복사했어요";
  });
  $(".again-btn").addEventListener("click", () => {
    resultScreen.hidden = true;
    finished = false;
    done.clear();
    TK.chosen = {};
    jump(0);
    play();
  });

  // ---- 조작 ------------------------------------------------------------------
  $(".start-btn").addEventListener("click", () => {
    const a = ctx();
    if (a && a.state === "suspended") a.resume();
    startScreen.hidden = true;
    play();
  });
  $(".c-play").addEventListener("click", () => (playing ? pause() : play()));
  $(".c-prev").addEventListener("click", () => {
    const k = sceneAt(t);
    jump(t - C.scenes[k][0] > 1.5 || k === 0 ? C.scenes[k][0] : C.scenes[k - 1][0]);
  });
  $(".c-next").addEventListener("click", () => {
    const k = sceneAt(t);
    if (k < C.scenes.length - 1) jump(C.scenes[k + 1][0]);
  });
  $(".c-mute").addEventListener("click", () => { muted = !muted; player.classList.toggle("muted", muted); syncVoice(); });
  document.querySelectorAll(".progress .seg").forEach((seg, i) => seg.addEventListener("click", () => jump(C.scenes[i][0])));
  addEventListener("keydown", (e) => {
    if (!startScreen.hidden) return;
    if (e.code === "Space") { e.preventDefault(); playing ? pause() : play(); }
    else if (e.key === "ArrowLeft") $(".c-prev").click();
    else if (e.key === "ArrowRight") $(".c-next").click();
    else if (hold && /^[1-5]$/.test(e.key)) answer(+e.key - 1);
  });
  document.addEventListener("visibilitychange", () => { if (document.hidden && playing) pause(); });

  // 시험용 손잡이 (자동 검사에서 씀)
  window.tkPlayer = {
    state: () => ({ t, playing, finished, hold: hold ? hold.q : null, chosen: { ...TK.chosen }, first: { ...first },
                    voice: voice ? { t: voice.currentTime, paused: voice.paused, error: !!voice.error } : null }),
    jump, answer, play, pause, finish,
    advance: (sec) => { const end = t + sec; while (t < end - 1e-9 && !hold && !finished && playing) step(performance.now(), Math.min(0.1, end - t)); },
  };

  const init = () => {
    window.fitAll();
    fitView();
    window.seek(0);
    syncPanel();
    requestAnimationFrame(frame);
    // 웹 글꼴이 늦게 도착하면 글자 폭이 바뀐다 → 다시 맞춤
    if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener("loadingdone", refit);
  };
  (document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve()).then(init);
})();
