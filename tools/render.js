const { chromium } = require('playwright'); const fs = require('fs'); const { spawn } = require('child_process');
(async () => {
  const [dir, mode] = [process.argv[2], process.argv[3]];
  const durs = JSON.parse(fs.readFileSync(dir + '/dur.json')); const beats = JSON.parse(fs.readFileSync(dir + '/beats.json'));
  const FPS = 15, GAP = 0.45;
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: mode === 'check' ? 1 : 1.5 });
  const errs = []; p.on('pageerror', e => errs.push(String(e)));
  await p.goto('file://' + dir + '/page.html');
  const total = await p.evaluate(([d, g]) => window.setup(d, g), [durs, GAP]);
  fs.writeFileSync(dir + '/sfx.json', JSON.stringify({ total, gap: GAP, ev: await p.evaluate(() => window.sfx()) }));
  if (mode === 'check') { let t = 0.5; for (let i = 0; i < durs.length; i++) { for (const [n, f] of [['a', 0.6], ['b', 0.98]]) { await p.evaluate(x => window.seek(x), t + durs[i] * f); await p.screenshot({ path: `${dir}/chk-${String(i + 1).padStart(2, '0')}${n}.jpg`, quality: 55, type: 'jpeg' }); } t += durs[i] + GAP; } console.log('total', total, errs); await b.close(); return; }
  const ff = spawn('ffmpeg', ['-v', 'error', '-y', '-f', 'image2pipe', '-framerate', String(FPS), '-c:v', 'mjpeg', '-i', '-', '-i', dir + '/audio.wav', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21', '-pix_fmt', 'yuv420p', '-r', '30', '-c:a', 'aac', '-b:a', '160k', '-shortest', '-movflags', '+faststart', dir + '/out.mp4'], { stdio: ['pipe', 'inherit', 'inherit'] });
  const n = Math.ceil(total * FPS);
  for (let f = 0; f < n; f++) { await p.evaluate(x => window.seek(x), f / FPS); const buf = await p.screenshot({ type: 'jpeg', quality: 90 }); if (!ff.stdin.write(buf)) await new Promise(r => ff.stdin.once('drain', r)); }
  ff.stdin.end(); await new Promise(r => ff.on('close', r)); await b.close(); console.log('frames', n, 'total', total, errs);
})();
