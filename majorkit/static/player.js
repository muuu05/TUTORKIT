// MajorKit 재생기 — 강의 데이터(window.LEC) 하나로 화면 · 효과음 · 문제를 그린다.
//   LEC = {id, title, beats:[…], durs:[초…], chapters:[[비트, 이름]…], stops:[{at, resume, title, items}], results:{}, audio:url}
(function () {
  'use strict';
  const L = window.LEC, B = L.beats, $ = id => document.getElementById(id);
  const cl = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
  const ease = x => 1 - Math.pow(1 - cl(x), 3);
  const back = x => { x = cl(x); const c = 1.70158; return 1 + (c + 1) * Math.pow(x - 1, 3) + c * Math.pow(x - 1, 2); };
  const GAP = 0.45; let T = [], END = 0, EV = [];
  (function setup() { let t = 0.5; T = L.durs.map(d => { const a = [t, d]; t += d + GAP; return a; }); END = t + 0.5;
    B.forEach((b, i) => { const [t0, d] = T[i];
      if (i > 0 && (B[i - 1].s !== b.s || (b.pts && B[i - 1].pts && B[i - 1].pts.t !== b.pts.t))) EV.push([t0 - .12, 'whoosh']);
      if (b.pts) (b.pts.add || []).forEach(f => EV.push([t0 + d * f, 'pop2']));
      if (b.grid) { let n = 0; changes(i).forEach(c => { EV.push([t0 + .3 + n * .18, c.bad ? 'bad' : 'pop']); n++; }); if (b.grid.verdict) EV.push([t0 + d * .5, b.grid.verdict[0] === 'ok' ? 'ok' : 'error']); }
      if (b.quiz) { if (b.ph === 'ask') EV.push([t0, 'q']); if (b.ph === 'reveal') EV.push([t0 + .25, 'ding']); }
    }); EV.sort((a, b) => a[0] - b[0]); })();
  function changes(i) { const g = B[i].grid, pv = i > 0 && B[i - 1].grid && B[i - 1].grid.id === g.id ? B[i - 1].grid : null, out = []; if (!pv) return out;
    g.rows.forEach((r, ri) => r.v.forEach((x, ci) => { const p = pv.rows[ri]; if (p && (p.v[ci] !== x || (p.c || [])[ci] !== (r.c || [])[ci])) out.push({ ri, ci, bad: (r.c || [])[ci] === 'x' }); })); return out; }

  // ---- 효과음 (브라우저에서 합성)
  let AC = null;
  function beep(kind) { if (!AC) return; const now = AC.currentTime; const tone = (f0, f1, dur, vol, type, at) => { const o = AC.createOscillator(), g = AC.createGain(); o.type = type || 'sine'; o.frequency.setValueAtTime(f0, now + (at || 0)); o.frequency.linearRampToValueAtTime(f1, now + (at || 0) + dur);
      g.gain.setValueAtTime(vol, now + (at || 0)); g.gain.exponentialRampToValueAtTime(0.0001, now + (at || 0) + dur); o.connect(g).connect(AC.destination); o.start(now + (at || 0)); o.stop(now + (at || 0) + dur + .02); };
    if (kind === 'pop') tone(520, 880, .09, .10); else if (kind === 'pop2') tone(700, 1050, .07, .06); else if (kind === 'bad') tone(180, 110, .25, .12, 'square');
    else if (kind === 'error') { tone(330, 300, .16, .10, 'sawtooth'); tone(220, 150, .34, .10, 'sawtooth', .16); } else if (kind === 'ok') { tone(660, 660, .09, .08); tone(990, 990, .22, .08, 'sine', .09); }
    else if (kind === 'q') { tone(523, 523, .12, .09); tone(659, 659, .12, .09, 'sine', .12); tone(784, 784, .3, .09, 'sine', .24); } else if (kind === 'ding') { tone(880, 880, .6, .10); tone(1320, 1320, .6, .05); }
    else if (kind === 'whoosh') tone(300, 900, .25, .03, 'triangle'); }

  // ---- 화면
  function seek(t) { let i = 0; for (let k = 0; k < T.length; k++) if (t >= T[k][0]) i = k;
    const [t0, d] = T[i], p = cl((t - t0) / d), dt = t - t0, b = B[i], prev = i > 0 ? B[i - 1].s : null, k = ease((dt + .12) / .5);
    document.querySelectorAll('#stage .scene').forEach(el => { const id = el.id.slice(2); let o = 0, x = 0; if (id === b.s) { o = (prev === b.s || i === 0) ? 1 : k; x = (1 - o) * 70; } else if (id === prev && prev !== b.s) { o = 1 - k; x = -k * 70; } el.style.opacity = o; el.style.transform = `translateX(${x}px)`; });
    const badge = b.badge || (b.pts && b.pts.badge) || (b.s === 'quiz' ? '풀어 보기' : ''); $('badge').style.opacity = badge ? 1 : 0; $('badge').textContent = badge; $('badge').style.background = badge === '풀어 보기' ? '#f29d1f' : badge === '비유' ? '#8456d8' : '#2fa866'; $('badge').style.color = '#fff';
    const ck = ease(dt / .3), cap = $('cap'); cap.textContent = b.say; cap.style.fontSize = b.say.length > 118 ? '20px' : b.say.length > 95 ? '22px' : '24px'; cap.style.opacity = ck; cap.style.transform = `translateY(${(1 - ck) * 10}px)`;
    let flash = 0, mood = b.tts && dt < d ? 'talk' : 'idle';
    if (b.s === 'title') { const q = b.title; $('tt-k').textContent = q.kicker || ''; $('tt-h').innerHTML = q.h; $('tt-s').innerHTML = q.sub || '';
      $('tt-p').innerHTML = (q.pills || []).map((x, j) => { const a = (t - (t0 + d * (.3 + .15 * j))) / .4; return `<span class="pill" style="opacity:${cl(a * 2)};transform:translateY(${(1 - back(cl(a))) * 16}px)"><b>${j + 1}</b>${x}</span>`; }).join(''); }
    if (b.s === 'pts') { const q = b.pts; $('ptst').innerHTML = q.t; const Lp = $('ptsl');
      if (q.code) { Lp.style.display = 'block'; Lp.innerHTML = '<div class="panel"><pre style="font-size:18px">' + q.code.lines.map((l, j) => `<span class="${(q.code.bad || []).includes(j) ? 'bad' : (q.code.hl || []).includes(j) ? 'hl' : ''}">${l || ' '}</span>`).join('') + '</pre></div>'; }
      else if (q.term) { Lp.style.display = 'block'; const n = Math.ceil(cl(p / .6) * q.term.length); Lp.innerHTML = '<div class="panel term" style="min-width:470px;min-height:0">' + q.term.map((l, j) => `<div style="opacity:${j < n ? 1 : 0}">${l || '&nbsp;'}</div>`).join('') + '</div>'; }
      else Lp.style.display = 'none';
      $('ptsr').innerHTML = q.items.map((h, j) => { let a = 1; if (j >= q.upto) { const f = (q.add || [])[j - q.upto]; a = f === undefined ? 0 : (t - (t0 + d * f)) / .45; }
        return `<div class="pitem" style="opacity:${cl(a * 2.5)};transform:${a < 1 ? `translateY(${(1 - back(cl(a))) * 20}px) scale(${.92 + .08 * back(cl(a))})` : 'none'}">${h}</div>`; }).join(''); }
    if (b.s === 'grid') { const g = b.grid; $('gridt').innerHTML = g.t; const ch = changes(i); let h = '';
      g.rows.forEach((r, ri) => { h += `<div class="lab">${r.lab}</div>`; const wide = r.v.length === 1;
        r.v.forEach((x, ci) => { const cls = (r.c || [])[ci] || ''; let tr = 'none'; const n = ch.findIndex(c => c.ri === ri && c.ci === ci);
          if (n >= 0) { const a = t - (t0 + .3 + n * .18); if (a < 0) x = B[i - 1].grid.rows[ri].v[ci]; else if (a < .3) tr = `scale(${1 + .25 * (1 - a / .3)})`; else if (cls === 'x' && a < .75) tr = `translateX(${Math.sin(a * 55) * 6 * (1 - (a - .3) / .45)}px)`; if (cls === 'x' && a >= 0 && a < .4) { flash = Math.max(flash, .14 * (1 - a / .4)); mood = 'shock'; } }
          const foc = (g.focus || []).includes(ri); h += `<div class="cell ${cls}${wide ? ' wide' : ''}" style="transform:${tr};${r.v.length > 4 ? 'font-size:22px;' : ''}${foc ? `box-shadow:0 0 0 4px #f29d1f, 0 0 ${14 + 8 * Math.sin(t * 6)}px #f29d1f88` : ''}">${x}</div>`; });
        for (let z = r.v.length; z < 4 && !wide; z++) h += '<div></div>'; h += `<div class="side">${r.side || ''}</div>`; });
      $('g2').innerHTML = h; $('gnote').innerHTML = (g.note || []).map(x => `<span>${x}</span>`).join('');
      const v = $('gverdict'); if (g.verdict && p > .45) { v.className = 'verdict ' + g.verdict[0]; v.textContent = g.verdict[1]; v.style.opacity = 1; v.style.transform = `scale(${back((t - (t0 + d * .45)) / .4)})`; if (g.verdict[0] === 'ok' && p < .8) mood = 'happy'; } else v.style.opacity = 0; }
    if (b.s === 'quiz') { const Q = b.quiz, reveal = b.ph === 'reveal'; $('qtag').textContent = Q.tag || '문제'; $('qtext').innerHTML = Q.q;
      $('opts').innerHTML = Q.o.map((o, j) => { let a = 1; if (b.ph === 'ask') a = (t - (t0 + d * .45 + j * .18)) / .3; return `<div class="opt${reveal ? (j === Q.a ? ' right' : ' dim') : ''}" style="opacity:${cl(a)};transform:translateY(${(1 - back(cl(a))) * 16}px)"><b>${'ABCD'[j]}</b>${o}${reveal && j === Q.a ? ' ✓' : ''}</div>`; }).join('');
      $('timer').style.opacity = 0; $('think').textContent = ''; if (b.ph === 'think') mood = 'think'; if (reveal && dt < 1.5) mood = 'happy'; }
    $('flash').style.opacity = flash;
    const m = $('mas'), blink = (t % 3.7) < .12; let y = Math.sin(t * 2.2) * 2, rot = 0, eh = blink ? 3 : 14, ew = 11, mh = 6, mw = 18, et = 27;
    if (mood === 'talk') { mh = 5 + Math.abs(Math.sin(t * 11)) * 11; mw = 16; y += Math.sin(t * 5) * 1.5; } if (mood === 'shock') { eh = 19; ew = 15; mh = 16; mw = 14; rot = Math.sin(t * 50) * 7; }
    if (mood === 'happy') { y -= Math.abs(Math.sin(t * 9)) * 12; mh = 13; mw = 26; eh = blink ? 3 : 10; } if (mood === 'think') { et = 23; rot = -8; mh = 5; mw = 10; }
    m.style.transform = `translateY(${y}px) rotate(${rot}deg)`; for (const e of [$('ey1'), $('ey2')]) { e.style.height = eh + 'px'; e.style.width = ew + 'px'; e.style.top = et + 'px'; }
    const mo = $('mouth'); mo.style.height = mh + 'px'; mo.style.width = mw + 'px'; mo.style.marginLeft = (-mw / 2) + 'px'; $('masq').style.opacity = mood === 'think' ? 1 : 0; }

  // ---- 재생기
  const au = $('au'), total = END, tl = $('tl'), CH = L.chapters, STOPS = L.stops.slice().sort((a, b) => a.at - b.at), LV = { 1: '기본', 2: '응용', 3: '심화', 4: '공책' };
  const fmt = s => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');
  let res = L.results || {}, passed = {}, stopNow = null, lastT = 0;
  const startOf = bi => bi < T.length ? T[bi][0] : total - .3;
  function save(key, val) { if (res[key] !== undefined) return; res[key] = val; fetch(L.result_url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRF': L.csrf }, body: JSON.stringify({ key, val }) }).catch(() => { }); }
  function fit() { $('stage').style.transform = 'scale(' + ($('frame').clientWidth / 1280) + ')'; } addEventListener('resize', fit); fit();
  CH.forEach(([bi, name], j) => { if (j) { const i = document.createElement('i'); i.style.left = (100 * T[bi][0] / total) + '%'; tl.appendChild(i); }
    const b = document.createElement('button'); b.className = 'chap'; b.textContent = name; b.onclick = () => jump(T[bi][0] - .1); $('chaps').appendChild(b); });
  STOPS.forEach(s => { const b = document.createElement('b'); b.style.left = (100 * startOf(s.at) / total) + '%'; tl.appendChild(b); });
  function paint() { const t = au.currentTime || 0; seek(Math.min(t, total - .05)); $('tlf').style.width = (100 * t / total) + '%'; $('bar').style.width = (100 * t / total) + '%'; $('time').textContent = fmt(t) + ' / ' + fmt(total);
    let k = 0; CH.forEach(([bi], j) => { if (t >= T[bi][0] - .2) k = j; }); [...$('chaps').children].forEach((el, j) => el.classList.toggle('on', j === k)); $('play').textContent = au.paused ? '▶ 재생' : '❚❚ 멈춤'; }
  function loop() { const t = au.currentTime || 0;
    if (!au.paused && !stopNow) { for (const e of EV) if (e[0] > lastT && e[0] <= t) beep(e[1]);
      for (const s of STOPS) { const at = startOf(s.at) - .25; if (lastT < at && t >= at && !passed[s.at]) { passed[s.at] = 1; au.pause(); au.currentTime = at; openStop(s); break; } } }
    lastT = t; paint(); requestAnimationFrame(loop); }
  function jump(t) { closeStop(); au.currentTime = Math.max(0, Math.min(total - .4, t)); lastT = au.currentTime; STOPS.forEach(s => { if (startOf(s.at) - .25 > au.currentTime) passed[s.at] = 0; }); paint(); }
  function play() { $('start').hidden = true; if (!AC) { try { AC = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { } } if (stopNow) return; au.play().catch(() => { }); }
  $('start').onclick = play; $('play').onclick = () => { if (au.paused) play(); else au.pause(); };
  addEventListener('keydown', e => { if (e.target.closest && e.target.closest('input,textarea')) return;
    if (e.key === 'ArrowLeft') { e.preventDefault(); jump((au.currentTime || 0) - (e.shiftKey ? 30 : 5)); } else if (e.key === 'ArrowRight') { e.preventDefault(); jump((au.currentTime || 0) + (e.shiftKey ? 30 : 5)); }
    else if (e.key === ' ' && !(e.target.closest && e.target.closest('button'))) { e.preventDefault(); if (au.paused) play(); else au.pause(); } });
  const SP = [1, 1.25, 1.5, .8]; let spi = 0; $('speed').onclick = () => { spi = (spi + 1) % SP.length; au.playbackRate = SP[spi]; $('speed').textContent = SP[spi] + '배'; };
  function tlSeek(e) { const r = tl.getBoundingClientRect(); jump(total * Math.max(0, Math.min(1, (e.clientX - r.left) / r.width))); }
  tl.addEventListener('pointerdown', e => { tl.setPointerCapture(e.pointerId); tlSeek(e); }); tl.addEventListener('pointermove', e => { if (e.buttons) tlSeek(e); });
  function closeStop() { stopNow = null; $('panel').hidden = true; }
  function after(s) { closeStop(); passed[s.at] = 1; if (s.at >= B.length) { result(); return; } au.currentTime = startOf(s.resume) - .2; lastT = au.currentTime; au.play().catch(() => { }); }
  function openStop(s) { stopNow = s; let k = 0; const P = $('panel'); P.hidden = false;
    const show = () => { const it = s.items[k], key = s.key + '.' + k, last = k === s.items.length - 1;
      P.innerHTML = `<h3>${s.title} · ${k + 1} / ${s.items.length}</h3><p class="qq"><span class="lv l${it.lv}">${LV[it.lv]}</span>${it.q}</p><div class="os"></div><div id="fb"></div>`;
      const os = P.querySelector('.os'); let done = false; const step = () => { if (last) after(s); else { k++; show(); } };
      if (!it.o) { os.innerHTML = '<p class="nb">공책에 직접 풀어 보세요. 다 풀었으면 풀이를 열어 맞춰 보세요.</p><div class="ctl"><button class="pb pri" id="so">풀이 보기</button></div>';
        $('so').onclick = () => { os.innerHTML = '<div class="solw"><div class="sol">' + it.sol + '</div></div>'; $('fb').innerHTML = '<div class="ctl" style="margin-top:4px"><span style="font-weight:700">내 풀이는?</span><button class="pb" id="y1">맞았어요</button><button class="pb" id="y0">틀렸어요</button></div>';
          $('y1').onclick = () => { save(key, 1); step(); }; $('y0').onclick = () => { save(key, 0); step(); }; }; }
      const finish = pick => { done = true; [...os.children].forEach((b, j) => { b.disabled = true; if (j === it.a) b.classList.add('right'); else if (j === pick) b.classList.add('wrong'); }); save(key, pick === it.a ? 1 : 0);
        $('fb').innerHTML = `<p class="why"><b>${pick === it.a ? '맞았어요.' : '아쉬워요.'}</b> ${it.why || ''}</p><div class="ctl" style="margin-top:10px"><button class="pb pri" id="nx">${last ? '이어 보기 →' : '다음 문제 →'}</button></div>`; $('nx').onclick = step; $('nx').focus(); };
      (it.o || []).forEach((txt, j) => { const b = document.createElement('button'); b.className = 'o'; b.innerHTML = '<b>' + 'ABCD'[j] + '.</b> ' + txt; b.onclick = () => { if (!done) finish(j); }; os.appendChild(b); });
      const sk = document.createElement('button'); sk.className = 'pb'; sk.textContent = '건너뛰기'; sk.style.justifySelf = 'start'; sk.onclick = () => after(s); P.appendChild(sk); P.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); };
    show(); }
  function result() { const keys = []; STOPS.forEach(s => s.items.forEach((it, k) => keys.push([s, k, it]))); const ok = keys.filter(([s, k]) => res[s.key + '.' + k] === 1).length;
    const by = [1, 2, 3, 4].map(l => { const a = keys.filter(x => x[2].lv === l); return a.length ? LV[l] + ' ' + a.filter(([s, k]) => res[s.key + '.' + k] === 1).length + '/' + a.length : ''; }).filter(Boolean).join(' · ');
    const wrong = keys.filter(([s, k]) => res[s.key + '.' + k] === 0), P = $('panel'); P.hidden = false;
    P.innerHTML = `<h3>결과 (처음 고른 답 기준)</h3><p class="qq">${keys.length}문제 중 ${ok}문제 정답 <span style="font-weight:500;font-size:15px">(${by})</span></p>` + (wrong.length ? '<p class="sum">다시 볼 곳:</p>' : '') + '<div class="ctl" id="wr"></div>';
    [...new Set(wrong.map(([s]) => s))].forEach(s => { const b = document.createElement('button'); b.className = 'pb'; b.textContent = s.title; b.onclick = () => { jump(startOf(s.at) - 8); passed[s.at] = 0; play(); }; $('wr').appendChild(b); }); }
  au.addEventListener('ended', () => { const s = STOPS.find(s => s.at >= B.length && !passed[s.at]); if (s) { passed[s.at] = 1; openStop(s); } else result(); });
  window.MK = { seek, jump, T, total, STOPS, openStop, au };
  paint(); requestAnimationFrame(loop);
})();
