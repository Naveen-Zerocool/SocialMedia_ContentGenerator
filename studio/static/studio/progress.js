// Poll the campaign status while it is being processed; reload when it finishes.
(function () {
  "use strict";
  const card = document.querySelector("[data-status-url]");
  if (!card) return;
  const url = card.dataset.statusUrl;
  let busy = card.dataset.busy === "1";
  const chipLabels = { done: "done", failed: "failed", rendering: "rendering", pending: "pending", posted: "posted" };

  function update(data) {
    const bar = document.getElementById("progress-bar");
    if (bar) bar.style.width = data.progress.percent + "%";
    const text = document.getElementById("progress-text");
    if (text) text.textContent = data.progress.percent + "% · " + data.progress.posted + " of " + data.progress.outputs + " posted";
    const chip = document.getElementById("status-chip");
    if (chip) { chip.className = "chip " + data.status; chip.textContent = data.status_display; }
    const msg = document.getElementById("status-message");
    if (msg) msg.textContent = data.message;
    const runTime = document.getElementById("run-duration");
    if (runTime && data.run && data.run.display) runTime.textContent = data.run.display;
    Object.entries(data.outputs).forEach(([pk, state]) => {
      document.querySelectorAll('.chip[data-output="' + pk + '"]').forEach((c) => {
        c.className = "chip " + state;
        if (c.dataset.label !== "platform") c.textContent = chipLabels[state] || state;
      });
    });
  }

  async function poll() {
    try {
      const resp = await fetch(url, { headers: { Accept: "application/json" }, credentials: "same-origin" });
      if (!resp.ok) throw new Error(resp.status);
      const data = await resp.json();
      update(data);
      if (busy && !data.busy) {
        location.reload(); // finished: show the new files and text
        return;
      }
      busy = data.busy;
    } catch (e) {
      // Network hiccup: try again on the next tick.
    }
    if (busy) setTimeout(poll, 3000);
  }

  if (busy) setTimeout(poll, 2000);
})();
