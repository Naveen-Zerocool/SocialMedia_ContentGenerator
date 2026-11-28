// Tabs, copy-to-clipboard buttons, character counters and the "full post" preview.
(function () {
  "use strict";

  // --- Tabs (remember the last platform in the URL hash) ---
  const tabs = Array.from(document.querySelectorAll(".tab"));
  function selectTab(tab) {
    tabs.forEach((t) => {
      const on = t === tab;
      t.setAttribute("aria-selected", on ? "true" : "false");
      document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
    });
    history.replaceState(null, "", "#" + tab.id);
  }
  tabs.forEach((t) => t.addEventListener("click", () => selectTab(t)));
  const fromHash = location.hash && document.getElementById(location.hash.slice(1));
  if (fromHash && fromHash.classList.contains("tab")) selectTab(fromHash);

  // --- Clipboard ---
  async function copyText(text, button) {
    try {
      await navigator.clipboard.writeText(text);
    } catch (e) {
      // Fallback for http:// pages where the Clipboard API is unavailable.
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    const old = button.textContent;
    button.textContent = "Copied ✓";
    button.classList.add("copied");
    setTimeout(() => { button.textContent = old; button.classList.remove("copied"); }, 1500);
  }

  document.querySelectorAll("button.copy").forEach((b) => {
    b.addEventListener("click", () => copyText(document.getElementById(b.dataset.copy).value, b));
  });

  // --- Full post text (body + hashtags, following each platform's convention) ---
  function hashtagList(panel) {
    const el = panel.querySelector('[name="hashtags"]');
    if (!el) return [];
    return el.value.split(/[\s,]+/).map((h) => h.replace(/^#+/, "")).filter(Boolean).map((h) => "#" + h);
  }

  function fullPost(panel) {
    const bodyEl = panel.querySelector('[name="' + panel.dataset.bodyField + '"]');
    const body = bodyEl ? bodyEl.value.trim() : "";
    const join = panel.dataset.hashtagJoin;
    const tags = hashtagList(panel);
    if (!join || !tags.length) return body;
    if (join === "youtube") {
      const lower = body.toLowerCase();
      const missing = tags.filter((t) => !lower.includes(t.toLowerCase()));
      return missing.length ? (body + "\n\n" + missing.join(" ")).trim() : body;
    }
    return body ? body + join + tags.join(" ") : tags.join(" ");
  }

  function setCounter(counter, length) {
    const limit = parseInt(counter.dataset.limit, 10);
    counter.textContent = length + " / " + limit;
    counter.classList.toggle("over", length > limit);
  }

  function refresh(panel) {
    panel.querySelectorAll(".counter[data-for]").forEach((c) => {
      setCounter(c, document.getElementById(c.dataset.for).value.length);
    });
    const full = panel.querySelector(".full-post");
    if (full) {
      full.value = fullPost(panel);
      const fc = panel.querySelector(".full-counter");
      if (fc) setCounter(fc, full.value.length);
    }
  }

  document.querySelectorAll(".panel").forEach((panel) => {
    refresh(panel);
    panel.addEventListener("input", () => refresh(panel));
    const btn = panel.querySelector(".copy-full");
    if (btn) btn.addEventListener("click", () => copyText(panel.querySelector(".full-post").value, btn));
  });
})();
