/* 숙제 — 고를 때마다 서버에 저장하고, 제출하면 서버가 채점한다 (정답은 이 파일에 없다). */
(() => {
  "use strict";
  const hw = document.getElementById("hw");
  if (!hw || hw.dataset.preview === "1" || hw.dataset.finished === "1") return;
  const total = +hw.dataset.total;
  const doneN = document.getElementById("done-n"), saving = document.getElementById("saving");
  const sheet = document.getElementById("sheet"), sheetMsg = document.getElementById("sheet-msg");
  const sheetErr = document.getElementById("sheet-err");
  const chosen = {};
  hw.querySelectorAll(".opt.on").forEach((b) => { chosen[b.dataset.q] = +b.dataset.c; });

  const post = (url, body) => fetch(url, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-Requested-With": "tutorkit" },
    body: JSON.stringify(body),
  }).then(async (r) => {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || `저장하지 못했어요 (${r.status})`);
    return data;
  });

  // 같은 문항은 마지막 선택만 보낸다 (네트워크가 느려도 순서가 꼬이지 않게)
  const pending = new Map();
  let busy = false;
  const flush = async () => {
    if (busy || !pending.size) return;
    busy = true;
    saving.textContent = "저장 중…";
    const [q, c] = pending.entries().next().value;
    pending.delete(q);
    try {
      await post(hw.dataset.answer, { q: +q, choice: c });
      saving.textContent = pending.size ? "저장 중…" : "저장됨";
    } catch (e) {
      if (!pending.has(q)) pending.set(q, c);
      saving.textContent = "저장 안 됨 — 다시 시도할게요";
      await new Promise((ok) => setTimeout(ok, 2500));
    }
    busy = false;
    flush();
  };

  const paint = (q) => {
    hw.querySelectorAll(`.opt[data-q="${q}"]`).forEach((b) => {
      const on = chosen[q] === +b.dataset.c;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
    doneN.textContent = Object.keys(chosen).length;
  };

  hw.addEventListener("click", (e) => {
    const b = e.target.closest(".opt[data-q]");
    if (!b) return;
    const q = b.dataset.q, c = +b.dataset.c;
    if (chosen[q] === c) delete chosen[q]; else chosen[q] = c;      // 같은 답을 다시 누르면 지움
    paint(q);
    pending.set(q, chosen[q] === undefined ? null : chosen[q]);
    flush();
  });

  document.getElementById("submit-open").addEventListener("click", () => {
    const left = total - Object.keys(chosen).length;
    sheetMsg.textContent = left ? `아직 답하지 않은 문항이 ${left}개 있어요. 제출하면 답을 바꿀 수 없어요.`
      : "제출하면 답을 바꿀 수 없어요.";
    sheetErr.hidden = true;
    sheet.hidden = false;
  });
  document.getElementById("submit-cancel").addEventListener("click", () => { sheet.hidden = true; });
  document.getElementById("submit-go").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    for (let i = 0; i < 40 && (pending.size || busy); i++) { flush(); await new Promise((ok) => setTimeout(ok, 150)); }
    try {
      await post(hw.dataset.submit, {});
      location.reload();
    } catch (err) {
      sheetErr.textContent = err.message;
      sheetErr.hidden = false;
      btn.disabled = false;
    }
  });
})();
