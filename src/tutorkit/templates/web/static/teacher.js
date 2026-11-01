/* 선생님 화면 — 링크 복사 · 되돌릴 수 없는 일은 한 번 더 묻기 (브라우저 confirm 대신 화면 안에서). */
(() => {
  "use strict";
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-copy]");
    if (!b) return;
    const input = document.querySelector(b.dataset.copy);
    try { await navigator.clipboard.writeText(input.value); }
    catch (err) { input.select(); try { document.execCommand("copy"); } catch (e2) { /* 직접 선택해 복사 */ } }
    b.textContent = "복사했어요";
  });
  document.querySelectorAll("form[data-confirm]").forEach((f) => {
    f.addEventListener("submit", (e) => {
      if (f.dataset.ok === "1") return;
      e.preventDefault();
      if (f.querySelector(".ask")) return;
      const box = document.createElement("div");
      box.className = "note ask";
      box.style.marginTop = "6px";
      box.innerHTML = '<div class="msg"></div><div class="row" style="margin-top:6px">'
        + '<button type="button" class="btn small yes">네</button><button type="button" class="btn small ghost no">아니요</button></div>';
      box.querySelector(".msg").textContent = f.dataset.confirm;
      box.querySelector(".yes").addEventListener("click", () => { f.dataset.ok = "1"; f.requestSubmit ? f.requestSubmit() : f.submit(); });
      box.querySelector(".no").addEventListener("click", () => box.remove());
      f.appendChild(box);
    });
  });
  // 오래 걸리는 보내기(PDF 올리기) — 두 번 누르지 않게 단추를 잠그고 '올리는 중'으로
  document.querySelectorAll("form[data-busy]").forEach((f) => {
    f.addEventListener("submit", (e) => {
      if (f.dataset.sent === "1") { e.preventDefault(); return; }
      f.dataset.sent = "1";
      setTimeout(() => f.querySelectorAll("button[type=submit]").forEach((b) => {
        b.disabled = true; b.textContent = f.dataset.busy;
      }), 0);
    });
  });
})();

/* 유형 × 난이도 변형 문제 — 고른 지문 수 × 칸 합을 바로 보여 준다 */
(() => {
  "use strict";
  const f = document.querySelector("form[data-craft]");
  if (!f) return;
  const show = () => {
    const p = f.querySelectorAll("input[name=pid]:checked").length;
    let n = 0;
    f.querySelectorAll("input[data-cell]").forEach((i) => { n += Math.max(0, parseInt(i.value || "0", 10) || 0); });
    f.querySelector("[data-craft-p]").textContent = p;
    f.querySelector("[data-craft-n]").textContent = n;
    f.querySelector("[data-craft-total]").textContent = p * n;
  };
  f.querySelectorAll("[data-preset]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();                                   // 고른 지문은 그대로 두고 칸만 채운다
    const p = JSON.parse(a.dataset.preset || "{}");
    f.querySelectorAll("input[data-cell]").forEach((i) => { i.value = p[i.name.slice(2)] || 0; });
    show();
  }));
  f.addEventListener("input", show);
  f.addEventListener("change", show);
})();

/* 만들기 ② 지문 고르기 — 고른 수 · '내가 고른 순서'(누른 순서대로 ①②③) */
(() => {
  "use strict";
  const f = document.querySelector("form[data-picker]");
  if (!f) return;
  const many = f.dataset.picker === "many";
  const max = parseInt(f.dataset.max || "1", 10);
  const seq = [];
  const C = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳";
  const manual = () => many && (f.querySelector("input[name=order]:checked") || {}).value === "manual";
  const show = () => {
    const boxes = [...f.querySelectorAll("input[name=p]:checked")];
    f.querySelectorAll(".seq").forEach((s) => { s.textContent = ""; });
    if (manual()) seq.forEach((v, i) => {
      const box = f.querySelector(`input[name=p][value="${v}"]`);
      if (box) box.closest(".pick-line").querySelector(".seq").textContent = C[i] || `${i + 1}`;
    });
    const n = boxes.length;
    const msg = f.querySelector("[data-picked]");
    if (msg) msg.textContent = many ? `${n}개 고름${n > max ? ` — ${max}개까지예요` : ""}` : (n ? "골랐어요" : "지문 하나를 골라 주세요");
  };
  f.addEventListener("change", (e) => {
    const t = e.target;
    if (t.name === "p" && many) {
      const i = seq.indexOf(t.value);
      if (t.checked && i < 0) seq.push(t.value);
      if (!t.checked && i >= 0) seq.splice(i, 1);
    }
    show();
  });
  f.addEventListener("submit", () => {
    if (!manual()) return;                    // 자동: 화면 순서(= 번호 순서) 그대로 보낸다
    f.querySelectorAll("input[name=p]").forEach((b) => { b.disabled = true; });
    seq.forEach((v) => {
      const h = document.createElement("input");
      h.type = "hidden"; h.name = "p"; h.value = v; f.appendChild(h);
    });
  });
  show();
})();
