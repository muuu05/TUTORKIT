// 작업 진행을 실시간으로 (2.0.0.dev49, 선생님: 만드는 중인지 구분이 잘 안 감)
//  - 모든 선생님 화면 위 진행 띠: /t/jobs-active.json을 3초마다 (화면이 보일 때만)
//  - 작업 화면: /t/jobs/<ID>.json을 2초마다 — 단계 · 막대 · 걸린 시간 · 마지막 소식 · 지나온 소식, 끝나면 결과 화면으로
(function () {
  "use strict";
  function fmt(sec) {
    if (sec == null) return "-";
    sec = Math.max(0, Math.round(sec));
    var m = Math.floor(sec / 60), s = sec % 60;
    return m ? m + "분 " + (s < 10 ? "0" : "") + s + "초" : s + "초";
  }
  function ago(sec) {
    if (sec == null) return "-";
    if (sec < 5) return "방금";
    return fmt(sec) + " 전";
  }
  function kst(iso) {
    try {
      var d = new Date(iso);
      return d.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
                                             timeZone: "Asia/Seoul" });
    } catch (e) { return ""; }
  }
  function getJSON(url, ok) {
    fetch(url, { credentials: "same-origin", cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (d) ok(d); })
      .catch(function () {});
  }

  // ---- 진행 띠 -------------------------------------------------------------
  var band = document.getElementById("jobband");
  if (band) {
    var bandUrl = band.getAttribute("data-src");
    var bt = band.querySelector(".txt"), bm = band.querySelector(".mini i");
    var tick = function () {
      if (document.hidden) return;
      getJSON(bandUrl, function (d) {
        var js = d.jobs || [];
        if (!js.length) { band.hidden = true; return; }
        var run = js.filter(function (j) { return j.status === "running"; })[0] || js[0];
        var wait = js.length - (run.status === "running" ? 1 : 0);
        var msg = (run.status === "running" ? "만드는 중 · " : "차례 기다림 · ") + run.label +
                  (run.progress ? " — " + run.progress : "") + (wait > 0 ? " · 기다리는 작업 " + wait + "개" : "") +
                  (run.elapsed != null ? " · " + fmt(run.elapsed) : "");
        bt.textContent = msg;
        band.href = js.length > 1 ? d.all : run.page;
        band.classList.toggle("stall", !!run.stalled);
        if (bm) {
          bm.parentNode.hidden = !run.fraction;
          if (run.fraction) bm.style.width = Math.round(100 * run.fraction[0] / run.fraction[1]) + "%";
        }
        band.hidden = false;
      });
    };
    tick();
    setInterval(tick, 3000);
    document.addEventListener("visibilitychange", tick);
  }

  // ---- 작업 화면 ------------------------------------------------------------
  var live = document.getElementById("joblive");
  if (live) {
    var src = live.getAttribute("data-src");
    var el = function (id) { return document.getElementById(id); };
    var last = null, base = Date.now();
    var paint = function (j) {
      var st = j.status;
      var steps = live.querySelectorAll(".steps li");
      var idx = st === "queued" ? 0 : st === "running" ? 1 : 2;
      for (var i = 0; i < steps.length; i++) {
        steps[i].className = i < idx ? "done" : i === idx ? (st === "error" && i === 2 ? "bad" : st === "done" && i === 2 ? "done" : "on") : "";
      }
      el("jl-msg").textContent = st === "queued" ? (j.ahead ? "앞에 작업 " + j.ahead + "개 — 끝나면 바로 시작해요" : "곧 시작해요")
                                 : (j.progress || "시작하는 중");
      var bar = el("jl-bar");
      if (j.fraction) {
        bar.classList.remove("indet");
        bar.firstElementChild.style.width = Math.round(100 * j.fraction[0] / j.fraction[1]) + "%";
        el("jl-frac").textContent = j.fraction[0] + " / " + j.fraction[1];
      } else {
        bar.classList.toggle("indet", st === "running" || st === "queued");
        el("jl-frac").textContent = "";
      }
      el("jl-stall").hidden = !j.stalled;
      var log = el("jl-log");
      if (log && j.log) {
        log.innerHTML = "";
        j.log.forEach(function (x) {
          var li = document.createElement("li");
          var t = document.createElement("span"); t.className = "t"; t.textContent = kst(x[0]);
          var m = document.createElement("span"); m.textContent = x[1];
          li.appendChild(t); li.appendChild(m); log.appendChild(li);
        });
        log.scrollTop = log.scrollHeight;
      }
    };
    var clock = function () {           // 1초마다 걸린 시간 · 마지막 소식을 혼자 센다 (서버는 2초마다)
      if (!last) return;
      var add = (Date.now() - base) / 1000;
      el("jl-elapsed").textContent = last.elapsed != null ? fmt(last.elapsed + (last.status === "running" ? add : 0)) : "-";
      el("jl-quiet").textContent = last.status === "running" ? ago(last.quiet + add) : "-";
    };
    var poll = function () {
      getJSON(src, function (d) {
        var j = d.live || {};
        last = j; base = Date.now();
        paint(j);
        clock();
        if (j.status === "done" || j.status === "error") {
          setTimeout(function () { location.replace(d.page); }, j.status === "done" ? 900 : 300);
        }
      });
    };
    poll();
    setInterval(poll, 2000);
    setInterval(clock, 1000);
  }
})();
