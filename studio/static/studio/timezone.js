// Use the browser's time zone for every time shown in the app and the admin.
// While the time zone is set to "automatic" (the default), keep the cookie in step with
// the browser and reload once so server-rendered times use it. A zone chosen by hand on
// the time zone page is left alone.
(function () {
  "use strict";
  function getCookie(name) {
    const m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
    // Django quotes cookie values containing "/" (e.g. "Asia/Kolkata"); strip the quotes.
    return m ? decodeURIComponent(m[1]).replace(/^"(.*)"$/, "$1") : null;
  }
  function setCookie(name, value) {
    document.cookie = name + "=" + value + "; path=/; max-age=31536000; samesite=lax";
  }
  let browser = null;
  try { browser = Intl.DateTimeFormat().resolvedOptions().timeZone; } catch (e) { /* very old browser */ }
  window.contentStudioBrowserTimezone = browser;
  if (!browser || !/^[A-Za-z0-9_+\-\/]+$/.test(browser)) return;
  if ((getCookie("tz_mode") || "auto") !== "auto") return;
  if (getCookie("tz") === browser) return;
  setCookie("tz", browser);
  setCookie("tz_mode", "auto");
  // Reload once per zone change (guard against loops if cookies are blocked).
  try {
    if (sessionStorage.getItem("tz_reloaded") === browser) return;
    sessionStorage.setItem("tz_reloaded", browser);
  } catch (e) { return; }
  location.reload();
})();
