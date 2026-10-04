/* 설명 영상 — 결정적(deterministic) 애니메이션.
 *
 * window.seek(t)   시각 t(초)의 화면을 만든다. 같은 t면 언제나 같은 화면 (CSS 애니메이션·타이머를 쓰지 않는다).
 *                  화면이 바뀌었으면 true — 렌더러는 false인 프레임에서 앞 프레임을 그대로 쓴다.
 * window.fitAll()  장면마다 글자 크기(--k)를 줄여 무대에 맞추고, 말풍선·질문 카드 크기를 정한다 → 넘침 보고.
 * window.TK        질문 상태 — key[q] = 정답 번호, chosen[q] = 학생이 고른 번호 (누르는 수업 페이지에서만 채워짐).
 *
 * 요소의 data-t = 등장 시각, data-a = 움직임 종류 (아래 ANIM). 모든 시각은 render.py가 타임라인에서 정한다.
 */
(() => {
  "use strict";
  const C = window.CUES;
  const KMIN = 0.58;          // 글자 크기 최소 비율
  const BUB_ONE = 140;        // 말풍선이 이보다 높으면 (3줄 이상) 작은 글자로
  const BUB_MAX = 184;        // 말풍선 최대 높이
  const KEYS = [...(C.keys || "")].map((ch, q) => (((ch.charCodeAt(0) - 97 - 3 * q - 5) % 26) + 26) % 26);
  const TK = (window.TK = window.TK || { chosen: {} });
  TK.key = KEYS;

  // ---- 바뀐 값만 쓴다 (dirty 표시) ----------------------------------------
  let cache = new WeakMap();
  let dirty = false;
  const memo = (el) => { let c = cache.get(el); if (!c) { c = {}; cache.set(el, c); } return c; };
  const S = (el, prop, v) => { const c = memo(el); v = String(v); if (c[prop] !== v) { c[prop] = v; el.style.setProperty(prop, v); dirty = true; } };
  const A = (el, name, v) => { const c = memo(el); const k = "@" + name; v = String(v); if (c[k] !== v) { c[k] = v; el.setAttribute(name, v); dirty = true; } };
  const H = (el, html) => { const c = memo(el); if (c.$h !== html) { c.$h = html; el.innerHTML = html; dirty = true; } };
  const T = (el, text) => { const c = memo(el); if (c.$t !== text) { c.$t = text; el.textContent = text; dirty = true; } };
  const show = (el, on) => { if (el) A(el, "display", on ? "inline" : "none"); };

  // ---- 수학 ----------------------------------------------------------------
  const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
  const lerp = (a, b, e) => a + (b - a) * e;
  const r1 = (v) => Math.round(v * 10) / 10;
  const r2 = (v) => Math.round(v * 100) / 100;
  const r3 = (v) => Math.round(v * 1000) / 1000;
  const eOut = (p) => 1 - Math.pow(1 - p, 3);
  const eInOut = (p) => (p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2);
  const eBack = (p) => { const c1 = 1.70158, c3 = c1 + 1; return 1 + c3 * Math.pow(p - 1, 3) + c1 * Math.pow(p - 1, 2); };

  // ---- 움직임 ---------------------------------------------------------------
  const DUR = { none: 0.01, up: 0.45, pop: 0.5, word: 0.32, slide: 0.42, card: 0.48, stamp: 0.36, hl: 0.5, ok: 0.42,
                strike: 0.36, draw: 0.6, badge: 1.3, count: 3.4, burst: 0.75, confetti: 99, swap: 0.3, dim: 0.45,
                line: 0.4, grow: 0.9, flow: 99, person: 99, modal: 0.3, opt: 0.42 };
  const ANIM = {
    none() {},
    up(el, p) {
      const e = eOut(p);
      S(el, "opacity", r3(e));
      S(el, "transform", p >= 1 ? "none" : `translateY(${r2((1 - e) * 26)}px)`);
    },
    pop(el, p) {
      const e = eBack(p);
      S(el, "opacity", r3(clamp(p * 3)));
      S(el, "transform", p >= 1 ? "none" : `scale(${r3(0.6 + 0.4 * e)})`);
    },
    word(el, p, t, it) {
      const e = eBack(p);
      let tr = p >= 1 ? "none" : `translateY(${r2((1 - e) * 22)}px)`;
      if (it.b !== null) {                       // 형광펜이 지나갈 때 살짝 뛰어오름
        const q = (t - it.b) / 0.42;
        if (q >= 0 && q < 1) tr = `translateY(${r2(-14 * Math.sin(Math.PI * q))}px)`;
      }
      S(el, "opacity", r3(clamp(p * 2.5)));
      S(el, "transform", tr);
    },
    slide(el, p) {
      const e = eOut(p);
      S(el, "opacity", r3(e));
      S(el, "transform", p >= 1 ? "none" : `translateX(${r2(-(1 - e) * 44)}px)`);
    },
    card(el, p) {
      const e = eBack(p);
      S(el, "opacity", r3(clamp(p * 2.5)));
      S(el, "transform", p >= 1 ? "none" : `scale(${r3(0.55 + 0.45 * e)}) rotate(${r2((1 - e) * -6)}deg)`);
    },
    stamp(el, p) {
      const e = eOut(p);
      S(el, "opacity", r3(clamp(p * 3)));
      S(el, "transform", p >= 1 ? "none" : `scale(${r3(1.8 - 0.8 * e)}) rotate(${r2((1 - e) * -24)}deg)`);
    },
    hl(el, p, t, it) {
      S(el, "--hl", r3(eInOut(p)));
      S(el, "--hlc", it.t2 !== null && t >= it.t2 ? "var(--accent-soft)" : "var(--accent)");
    },
    ok(el, p) { S(el, "--okp", r3(eOut(p))); },
    strike(el, p) { const e = eOut(p); S(el, "--sp", r3(e)); S(el, "opacity", r3(1 - 0.5 * e)); },
    line(el, p) { S(el, "--sp", r3(eOut(p))); },
    dim(el, p) { const e = eOut(p); S(el, "opacity", r3(1 - 0.5 * e)); S(el, "filter", e > 0 ? `grayscale(${r2(e)})` : "none"); },
    grow(el, p, t, it) { S(el, "width", `${r1(it.v * eOut(p) * 100)}%`); },
    swap(el, p, t, it) {                         // [t, t2) 동안 보임 (영어 띠 · 바뀌는 꼬리표)
      const vin = it.t < 0 ? 1 : clamp((t - it.t) / 0.3);
      const vout = it.t2 === null ? 1 : clamp((it.t2 - t) / 0.25);
      S(el, "opacity", r3(Math.min(vin, vout)));
    },
    modal(el, p, t, it) {                        // 질문 카드 — [t, t2) 동안
      const vin = clamp((t - it.t) / 0.3);
      const vout = it.t2 === null ? 1 : clamp((it.t2 - t) / 0.3);
      const v = Math.min(vin, vout);
      S(el, "opacity", r3(v));
      S(el, "pointer-events", v > 0.5 ? "auto" : "none");
      const card = it.card;
      if (card) S(card, "transform", vin >= 1 ? "none" : `translateY(${r2((1 - eOut(vin)) * 40)}px) scale(${r3(0.94 + 0.06 * eOut(vin))})`);
    },
    opt(el, p, t, it) {                          // 선택지 — 정답 공개 때 정답은 노랑+체크, 나머지는 줄 긋고 흐리게
      const key = KEYS[it.q], e = eOut(p);
      if (it.i === key) { S(el, "--okp", r3(e)); S(el, "--sp", 0); S(el, "opacity", 1); }
      else { S(el, "--okp", 0); S(el, "--sp", r3(e)); S(el, "opacity", r3(1 - 0.5 * e)); }
      const picked = TK.chosen[it.q] === it.i;
      if (it.picked !== picked) { it.picked = picked; el.classList.toggle("picked", picked); dirty = true; }
    },
    draw(el, p, t, it) { S(el, "opacity", p > 0 ? 1 : 0); S(el, "stroke-dashoffset", r2((1 - eInOut(p)) * it.len)); },
    badge(el, p, t, it) {                        // 튀어나온 뒤 좌우로 흔들림
      const dt = t - it.t;
      const q = clamp(dt / 0.45), e = eBack(q);
      const w = dt > 0.3 && dt < 1.3 ? 7 * Math.sin((dt - 0.3) * 2 * Math.PI * 2.2) * (1.3 - dt) : 0;
      S(el, "opacity", r3(clamp(q * 3)));
      S(el, "transform", q >= 1 && Math.abs(w) < 0.01 ? "none" : `scale(${r3(0.6 + 0.4 * e)}) rotate(${r2(w)}deg)`);
    },
    count(el, p, t, it) {                        // 3·2·1 — 링이 줄어들고 숫자가 톡
      const dt = t - it.t;
      const vis = dt < 0 ? 0 : dt < 3.0 ? clamp(dt / 0.2) : clamp(1 - (dt - 3.0) / 0.3);
      S(el, "opacity", r3(vis));
      const rem = clamp(1 - dt / 3);
      A(it.ring, "stroke-dashoffset", r2(439.82 * (1 - rem)));
      T(it.num, String(dt < 0 ? 3 : Math.max(1, 3 - Math.floor(dt))));
      const f = dt - Math.floor(dt);
      S(it.num, "transform", dt >= 0 && dt < 3 && f < 0.25 ? `scale(${r3(1 + 0.4 * (1 - f / 0.25))})` : "none");
    },
    burst(el, p, t, it) {                        // 정답 칸에서 터지는 동그라미
      const dt = t - it.t;
      const on = dt >= 0 && dt < 0.75 && (it.q === null || KEYS[it.q] === it.i);
      S(el, "opacity", on ? 1 : 0);
      if (!on) return;
      const q = dt / 0.75, e = eOut(q);
      for (const pt of it.parts) {
        const r = e * pt.r;
        S(pt.el, "transform", `translate(${r2(Math.cos(pt.ang) * r)}px, ${r2(Math.sin(pt.ang) * r)}px) scale(${r3(1 - 0.55 * q)})`);
        S(pt.el, "opacity", r3(q < 0.55 ? 1 : 1 - (q - 0.55) / 0.45));
      }
    },
    confetti(el, p, t, it) {                     // 마무리 색종이
      const dt0 = t - it.t;
      S(el, "opacity", dt0 >= 0 ? 1 : 0);
      if (dt0 < 0) return;
      for (const c of it.parts) {
        const dt = dt0 - c.d;
        const y = -60 + c.v * dt + 70 * dt * dt;
        if (dt < 0 || y > 1140) { S(c.el, "opacity", 0); continue; }
        const x = c.x0 + c.a * Math.sin(2 * Math.PI * c.f * dt + c.ph);
        S(c.el, "opacity", 1);
        S(c.el, "transform", `translate(${r2(x)}px, ${r2(y)}px) rotate(${r2(c.w * dt)}deg) scaleX(${r3(Math.cos(2 * Math.PI * c.ff * dt))})`);
      }
    },
    flow(el, p, t, it) {                         // 걸러내기 — 조각이 거름망으로 들어가 몇 개만 별이 되어 나온다
      const dt0 = t - it.t;
      S(el, "opacity", dt0 >= 0 ? 1 : 0);
      if (dt0 < 0) return;
      for (const c of it.parts) {
        const dt = dt0 - c.d;
        if (dt < 0 || dt >= 1.9) { S(c.el, "opacity", 0); continue; }
        let x, y, kept = false;
        if (dt < 0.9) {
          const e = eInOut(dt / 0.9);
          x = lerp(15 + (c.j - 0.5) * 12, 50, e);
          y = lerp(22 + (c.j - 0.5) * 18, 24, e) - Math.sin(Math.PI * e) * 7;
        } else if (c.k) {
          const e = eOut((dt - 0.9) / 0.9);
          x = lerp(50, 84 + (c.j - 0.5) * 8, e);
          y = 24 - Math.sin(Math.PI * e) * 9;
          kept = true;
        } else {
          const e = (dt - 0.9) / 0.9;
          x = 50 + (c.j - 0.5) * 22 * e;
          y = lerp(26, 98, e * e);
        }
        S(c.el, "opacity", dt > 1.6 ? r3((1.9 - dt) / 0.3) : 1);
        S(c.el, "left", `${r1(x)}%`);
        S(c.el, "top", `${r1(y)}%`);
        if (c.kept !== kept) { c.kept = kept; c.el.classList.toggle("kept", kept); dirty = true; }
      }
    },
    person(el, p, t, it) {                       // 인물 — 등장 · 떨림 · 점프 · 숨쉬기 · 표정
      const dt = t - it.t;
      let tx = 0, ty = 0;
      if (it.act === "enter") {
        const q = clamp(dt / 0.9);
        tx = (1 - eOut(q)) * (it.left ? -460 : 460);
        ty = q < 1 ? -Math.abs(Math.sin(q * Math.PI * 4)) * 14 : 0;
        S(el, "opacity", dt < 0 ? 0 : 1);
      } else {
        S(el, "opacity", r3(clamp((dt + 0.3) / 0.3)));
      }
      const face = it.to && t >= it.tc ? it.to : it.face;
      if (it.act === "jump" && dt >= 0) { const q = (dt % 2.6) / 0.5; if (q < 1) ty = -40 * 4 * q * (1 - q); }
      if (it.act === "shake" && face === it.face) tx += [0, 3, 0, -3][Math.floor(t * 14) % 4];
      const bob = [0, -2, -3, -2][Math.floor((t + it.phase) / 0.6) % 4];
      const fc = t - it.tc;
      const sc = it.to && fc >= 0 && fc < 0.45 ? 1 + 0.07 * Math.sin((Math.PI * fc) / 0.45) : 1;
      S(el, "transform", `translate(${r1(tx)}px, ${r1(ty + bob)}px) scale(${r3(sc)})`);
      for (const g of it.faces) A(g, "display", g === it.faceMap[face] ? "inline" : "none");
    },
  };

  // ---- 장면 ----------------------------------------------------------------
  const num = (v) => (v === undefined || v === "" ? null : parseFloat(v));
  const parseItem = (el) => {
    const d = el.dataset;
    const it = { el, a: d.a, t: parseFloat(d.t), t2: num(d.t2), b: num(d.b), q: num(d.q), i: num(d.opt) };
    if (!(it.a in ANIM)) it.a = "none";
    if (it.a === "draw") { it.len = el.getTotalLength(); el.style.strokeDasharray = String(it.len); }
    if (it.a === "count") { it.ring = el.querySelector(".ring"); it.num = el.querySelector(".num"); }
    if (it.a === "grow") it.v = parseFloat(d.v || "1");
    if (it.a === "modal") it.card = el.querySelector(".ask-card");
    if (it.a === "burst") {
      it.parts = [...el.children].map((i) => ({ el: i, ang: (parseFloat(i.dataset.ang) * Math.PI) / 180, r: 120 }));
    }
    if (it.a === "confetti") {
      it.parts = [...el.children].map((i) => {
        const [x0, d0, v, a, f, ph, w, ff] = i.dataset.c.split(",").map(Number);
        return { el: i, x0, d: d0, v, a, f, ph, w, ff };
      });
    }
    if (it.a === "flow") {
      it.parts = [...el.children].map((i) => ({ el: i, k: i.dataset.k === "1", d: parseFloat(i.dataset.d), j: parseFloat(i.dataset.j) }));
    }
    if (it.a === "person") {
      it.face = d.face || "normal"; it.to = d.to || ""; it.tc = num(d.tc) ?? 1e9; it.act = d.act || "stand";
      it.faces = [...el.querySelectorAll(".f")];
      it.faceMap = Object.fromEntries(it.faces.map((g) => [[...g.classList].find((c) => c.startsWith("f-")).slice(2), g]));
      const x = parseFloat(el.style.left || "50");
      it.left = x < 50;
      it.phase = (x * 0.037) % 0.6;
    }
    return it;
  };
  const scenes = [...document.querySelectorAll(".scene")].map((el, i) => ({
    el, t0: C.scenes[i][0], t1: C.scenes[i][1],
    stage: el.querySelector(".stage"), fit: el.querySelector(".fit"), top: el.querySelector(".top"),
    deco: el.querySelector(".doodles"), cards: [...el.querySelectorAll(".ask-layer:not(.solo) .ask-card")],
    items: [...el.querySelectorAll("[data-a]")].map(parseItem),
  }));
  const segs = [...document.querySelectorAll(".progress .cur")];
  const wrap = document.querySelector(".subtitle");
  const bubble = document.querySelector(".bubble");

  // ---- 마스코트 --------------------------------------------------------------
  const $ = (id) => document.getElementById(id);
  const M = { body: $("m-body"), shadow: $("m-shadow"), al: $("m-al"), ar: $("m-ar"), pen: $("m-pen"),
              eo: $("m-eo"), ec: $("m-ec"), eh: $("m-eh"), ms: $("m-ms"), mo: $("m-mo"), m1: $("m-m1"), mt: $("m-mt"),
              q: $("m-q"), spark: $("m-spark"), sweat: $("m-sweat") };
  const POSE = {
    normal: { al: 0, ar: 0, eyes: "o", mouth: "ms", pen: 0 },
    wave: { al: 0, ar: -118, eyes: "o", mouth: "mo", pen: 0 },
    point: { al: 0, ar: -64, eyes: "o", mouth: "ms", pen: 1 },
    think: { al: 0, ar: 118, eyes: "up", mouth: "mt", pen: 0 },
    happy: { al: 112, ar: -112, eyes: "h", mouth: "mo", pen: 0 },
    cheer: { al: 112, ar: -112, eyes: "h", mouth: "mo", pen: 0 },     // happy + 계속 뜀 (마무리)
    oops: { al: 26, ar: -26, eyes: "o", mouth: "mt", pen: 0 },        // 아쉬워요 (틀렸을 때)
  };
  const HOLD = { wave: 2.4, happy: 2.6, oops: 2.6 };   // 이 시간이 지나면 기본 자세로 돌아감
  const resolve = (e) => {                     // answer → 정답이면 happy, 틀리면 oops (영상에서는 늘 happy)
    if (!e || e[1] !== "answer") return e ? e[1] : "normal";
    const ch = TK.chosen[e[2]];
    return ch === undefined || ch === KEYS[e[2]] ? "happy" : "oops";
  };

  const poseAt = (t) => {
    let i = -1;
    for (let k = 0; k < C.mascot.length; k++) { if (C.mascot[k][0] <= t) i = k; else break; }
    let pose = i >= 0 ? resolve(C.mascot[i]) : "normal";
    let prev = i > 0 ? resolve(C.mascot[i - 1]) : "normal";
    let dt = i >= 0 ? t - C.mascot[i][0] : t;
    if (i > 0 && HOLD[prev] !== undefined && C.mascot[i][0] - C.mascot[i - 1][0] > HOLD[prev]) prev = "normal";
    if (HOLD[pose] !== undefined && dt > HOLD[pose]) { dt -= HOLD[pose]; prev = pose; pose = "normal"; }
    if (!POSE[pose]) pose = "normal";
    if (!POSE[prev]) prev = "normal";
    return { pose, prev, dt };
  };

  const mascot = (t) => {
    const { pose, prev, dt } = poseAt(t);
    const P = POSE[pose], Q = POSE[prev];
    const k = eBack(clamp(dt / 0.32));
    let al = Q.al + (P.al - Q.al) * k;
    let ar = Q.ar + (P.ar - Q.ar) * k;
    if (pose === "wave") ar += 16 * Math.sin((2 * Math.PI * dt) / 0.55) * clamp(dt / 0.3);
    let jy = 0, sx = 1, sy = 1;
    if (pose === "happy" || pose === "cheer") {
      const jumps = pose === "happy" ? [0, 0.75] : [0, 0.75, 2.2, 2.95, 4.4, 5.15, 6.6, 7.35, 8.8, 9.55];
      for (const j0 of jumps) {
        const q = (dt - j0) / 0.55;
        if (q >= 0 && q < 1) jy = -44 * 4 * q * (1 - q);
        const l = (dt - j0 - 0.55) / 0.16;
        if (l >= 0 && l < 1) { sy = 1 - 0.09 * Math.sin(Math.PI * l); sx = 1 + 0.07 * Math.sin(Math.PI * l); }
      }
    }
    if (pose === "oops" && dt < 0.5) { const q = dt / 0.5; sy = 1 - 0.07 * Math.sin(Math.PI * q); sx = 1 + 0.05 * Math.sin(Math.PI * q); }
    const bob = [0, -1.5, -2.5, -1.5][Math.floor(t / 0.6) % 4];   // 숨쉬기 (끊어서 → 정지 프레임 재사용)
    A(M.body, "transform", `translate(0 ${r2(jy + bob)}) translate(100 200) scale(${r3(sx)} ${r3(sy)}) translate(-100 -200)`);
    A(M.shadow, "transform", `translate(100 206) scale(${r3(1 + jy / 110)} 1) translate(-100 -206)`);
    A(M.al, "transform", `rotate(${r2(al)} 46 124)`);
    A(M.ar, "transform", `rotate(${r2(ar)} 154 124)`);
    const F = dt >= 0.08 ? P : Q;
    const blink = F.eyes !== "h" && t % 3.7 > 3.56;
    show(M.eo, !blink && F.eyes !== "h");
    show(M.ec, blink);
    show(M.eh, !blink && F.eyes === "h");
    A(M.eo, "transform", F.eyes === "up" ? "translate(3 -4)" : "translate(0 0)");
    let mouth = F.mouth;
    if (C.mouth) {                                // 목소리가 있으면 입 모양을 소리 크기에 맞춤
      const m = C.mouth[Math.floor(t * C.mouthFps)];
      if (m === "1") mouth = "m1";
      else if (m === "2") mouth = "mo";
    }
    show(M.ms, mouth === "ms"); show(M.mo, mouth === "mo"); show(M.m1, mouth === "m1"); show(M.mt, mouth === "mt");
    const qv = pose === "think" ? eBack(clamp((dt - 0.1) / 0.3)) : 0;
    A(M.q, "transform", `translate(178 22) scale(${r3(Math.max(0, qv))})`);
    const sp = pose === "cheer" ? clamp(dt / 0.25)
      : pose === "happy" ? clamp(dt / 0.25) * (dt > 2.2 ? clamp(1 - (dt - 2.2) / 0.3) : 1) : 0;
    A(M.spark, "opacity", r3(sp));
    A(M.pen, "opacity", F.pen ? 1 : 0);
    show(M.sweat, pose === "oops");
  };

  // ---- 말풍선 (자막) ---------------------------------------------------------
  const subtitle = (t) => {
    let cur = null;
    for (const s of C.subs) { if (t >= s[0] && t < s[1]) { cur = s; break; } }
    TK.sub = cur ? cur[2] : "";
    let en = "";                                   // 지금 읽는 영어 문장 (수업 페이지 아래 칸용)
    for (const e of C.ens || []) { if (t >= e[0] && t < e[1]) { en = e[2]; break; } }
    TK.en = en;
    if (!cur) { S(wrap, "opacity", 0); return; }
    H(bubble, cur[2]);
    A(bubble, "class", cur[3] ? `bubble ${cur[3]}` : "bubble");
    const p = clamp((t - cur[0]) / 0.18);
    S(wrap, "opacity", cur[4] ? 1 : r3(eOut(p)));          // 앞 말풍선에서 이어지면 깜빡이지 않게
    S(bubble, "transform", p >= 1 ? "none" : `scale(${r3(0.94 + 0.06 * eOut(p))})`);
  };

  const progress = (t) => {
    segs.forEach((cur, i) => {
      const [a, b] = C.scenes[i];
      S(cur, "width", `${Math.floor(clamp((t - a) / (b - a)) * 10) * 10}%`);
    });
  };

  // ---- seek ------------------------------------------------------------------
  window.seek = (t) => {
    t = Math.max(0, +t || 0);
    dirty = false;
    const last = scenes.length - 1;
    scenes.forEach((sc, i) => {
      const on = (t >= sc.t0 && t < sc.t1) || (i === last && t >= sc.t1);
      S(sc.el, "display", on ? "block" : "none");
      if (!on) return;
      TK.scene = i;
      const pin = eOut(clamp((t - sc.t0) / 0.45));
      const pout = i === last ? 1 : clamp((sc.t1 - t) / 0.28);
      const tx = (1 - pin) * 70 - (1 - pout) * 40;
      S(sc.stage, "opacity", r3(Math.min(pin, pout)));
      S(sc.stage, "transform", Math.abs(tx) < 0.01 ? "none" : `translateX(${r2(tx)}px)`);
      S(sc.top, "opacity", r3(Math.min(pin, pout)));
      if (sc.deco) S(sc.deco, "opacity", r3(pout));
      for (const it of sc.items) ANIM[it.a](it.el, clamp((t - it.t) / DUR[it.a]), t, it);
    });
    mascot(t);
    subtitle(t);
    progress(t);
    return dirty;
  };
  window.markDirty = () => { dirty = true; };

  // ---- 자동 맞춤 · 넘침 검사 -------------------------------------------------
  window.fitAll = () => {
    const out = { scenes: [], subs: [], asks: [] };
    scenes.forEach((sc, i) => {
      sc.el.style.display = "block";
      const H0 = sc.stage.clientHeight, W0 = sc.stage.clientWidth;
      let k = 1, ok = false;
      for (;;) {
        sc.fit.style.setProperty("--k", String(k));
        const over = sc.fit.offsetHeight > H0 + 0.5 || sc.fit.scrollWidth > W0 + 0.5;
        if (!over) { ok = true; break; }
        if (k <= KMIN + 1e-9) break;
        k = Math.max(KMIN, Math.round((k - 0.04) * 100) / 100);
      }
      out.scenes.push({ scene: i, k, ok, h: sc.fit.offsetHeight, w: sc.fit.scrollWidth });
      for (const card of sc.cards) {               // 장면 위 질문 카드도 무대 안에
        let ka = 1, fits = false;
        for (;;) {
          card.style.setProperty("--ka", String(ka));
          if (card.offsetHeight <= H0 - 10 && card.scrollWidth <= W0 + 0.5) { fits = true; break; }
          if (ka <= KMIN + 1e-9) break;
          ka = Math.max(KMIN, Math.round((ka - 0.04) * 100) / 100);
        }
        out.asks.push({ scene: i, k: ka, ok: fits, h: card.offsetHeight });
      }
      sc.el.style.display = "none";
    });
    wrap.style.opacity = "1";
    C.subs.forEach((s, j) => {
      bubble.className = "bubble";
      bubble.innerHTML = s[2];
      let cls = "";
      if (bubble.offsetHeight > BUB_ONE) { cls = "sm"; bubble.className = "bubble sm"; }
      s[3] = cls;
      out.subs.push({ sub: j, cls, ok: bubble.offsetHeight <= BUB_MAX, h: bubble.offsetHeight });
    });
    bubble.className = "bubble";
    bubble.innerHTML = "";
    wrap.style.opacity = "0";
    cache = new WeakMap();                       // 다음 seek가 모든 값을 다시 쓰게
    return out;
  };
})();
