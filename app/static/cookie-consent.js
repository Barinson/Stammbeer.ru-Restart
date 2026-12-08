(() => {
  "use strict";

  const notice = document.getElementById("cookieNotice");
  if (!notice) return;
  const panel = document.getElementById("cookiePreferences");
  const checkbox = document.getElementById("cookieAnalytics");
  const openers = document.querySelectorAll("[data-cookie-settings]");
  const map = document.querySelector("[data-consent-map]");
  const footer = document.querySelector(".site-footer");
  const { version, counter, page, webvisor } = notice.dataset;
  const key = "stamm_cookie_consent";
  const ageKey = "stamm_age_confirmed_session";
  let memoryChoice;
  let tag;
  let started = false;
  let reloading = false;
  let focusedOpener;

  function storedChoice(storageName) {
    try {
      const record = JSON.parse(window[storageName].getItem(key));
      const timestamp = typeof record?.updatedAt === "string" ? Date.parse(record.updatedAt) : NaN;
      return record?.version === version && typeof record.analytics === "boolean"
        && Number.isFinite(timestamp) && new Date(timestamp).toISOString() === record.updatedAt
        ? record : null;
    } catch {
      return null;
    }
  }

  function choice() {
    return memoryChoice ?? storedChoice("sessionStorage") ?? storedChoice("localStorage");
  }

  function save(analytics) {
    const record = { version, analytics, updatedAt: new Date().toISOString() };
    // A grant must survive a storage read. An in-memory refusal remains safe
    // when the browser blocks both stores.
    memoryChoice = analytics ? undefined : record;
    try {
      localStorage.setItem(key, JSON.stringify(record));
      try { sessionStorage.removeItem(key); } catch { /* Optional fallback. */ }
      memoryChoice = undefined;
      return true;
    } catch {
      try {
        sessionStorage.setItem(key, JSON.stringify(record));
        memoryChoice = undefined;
        return true;
      } catch {
        if (analytics) return false;
        // A full store may still allow removing an older grant. Otherwise retain
        // the refusal in memory and avoid reloading into a stale grant.
        try {
          localStorage.removeItem(key);
          sessionStorage.removeItem(key);
          return true;
        } catch {
          return !storedChoice("localStorage")?.analytics && !storedChoice("sessionStorage")?.analytics;
        }
      }
    }
  }

  function ageConfirmed() {
    if (document.documentElement.dataset.ageConfirmed === "yes") return true;
    try { return sessionStorage.getItem(ageKey) === "yes"; } catch { return false; }
  }

  function analyticsAllowed() {
    return Boolean(counter && page === location.pathname && !location.search && !location.hash
      && ageConfirmed() && choice()?.analytics === true);
  }

  function cleanupAnalytics() {
    const isMetrika = (name) => /^_ym(?:_|\d+_)/.test(name);
    for (const storageName of ["localStorage", "sessionStorage"]) {
      try {
        const storage = window[storageName];
        for (let index = storage.length - 1; index >= 0; index--) {
          const name = storage.key(index);
          if (isMetrika(name)) storage.removeItem(name);
        }
      } catch { /* Storage can be disabled. */ }
    }
    const names = new Set(["_ym_d", "_ym_uid", "_ym_isad", "_ym_visorc"]);
    for (const cookie of document.cookie.split(";")) {
      const name = cookie.split("=", 1)[0].trim();
      if (isMetrika(name) && /^[\w-]+$/.test(name)) names.add(name);
    }
    const paths = new Set(["/", "/account", "/business", "/beer", "/gallery", "/contacts", "/visit", "/cookies"]);
    let path = "";
    for (const part of location.pathname.split("/").filter(Boolean)) {
      if (!/^[\w-]+$/.test(part)) break;
      path += "/" + part;
      paths.add(path);
    }
    const hostname = location.hostname;
    const domains = [""];
    if (hostname === "stammbeer.ru" || hostname.endsWith(".stammbeer.ru")) {
      domains.push("; Domain=stammbeer.ru");
    }
    if (hostname.includes(".") && hostname !== "stammbeer.ru") domains.push("; Domain=" + hostname);

    for (const name of names) {
      for (const path of paths) {
        const variants = path === "/" ? ["/"] : [path, path + "/"];
        for (const variant of variants) {
          for (const domain of domains) {
            const expired = name + "=; Max-Age=0; Path=" + variant + domain;
            document.cookie = expired;
            if (location.protocol === "https:") document.cookie = expired + "; Secure; SameSite=None; Partitioned";
          }
        }
      }
    }
  }

  function startAnalytics() {
    if (tag || reloading || !analyticsAllowed()) return;
    const id = Number(counter);
    window.ym = function () { (window.ym.a ||= []).push(arguments); };
    window.ym.l = Date.now();
    const script = document.createElement("script");
    tag = script;
    script.async = true;
    script.referrerPolicy = "no-referrer";
    script.src = "https://mc.yandex.ru/metrika/tag.js?id=" + id;
    script.addEventListener("load", () => {
      if (tag !== script || reloading || !analyticsAllowed()) return;
      started = true;
      window.ym(id, "init", {
        defer: true,
        webvisor: webvisor === "1",
        clickmap: false,
        trackLinks: false,
        accurateTrackBounce: false,
        ecommerce: false,
      });
      window.ym(id, "hit", location.origin + page, { title: document.title, referer: "" });
    }, { once: true });
    document.head.append(script);
  }

  function stopAnalytics(canReload) {
    const wasLoaded = Boolean(tag);
    if (started) {
      try { window.ym(Number(counter), "destruct"); } catch { /* Reload also unloads the runtime. */ }
    }
    started = false;
    tag?.remove();
    tag = undefined;
    if (wasLoaded) window.ym = () => {};
    if (map?.hasAttribute("src")) {
      map.hidden = true;
      map.removeAttribute("src");
    }
    cleanupAnalytics();
    // Only the editorial allowlist can load the tag; these pages have no account
    // or checkout forms. Never reload if an editable form has since appeared.
    if (wasLoaded && canReload && !document.querySelector("main form, [contenteditable=true]")) {
      reloading = true;
      location.reload();
    }
  }

  function updateOffset() {
    const overlap = footer ? Math.max(0, window.innerHeight - footer.getBoundingClientRect().top) : 0;
    for (const element of [notice, panel]) {
      // Keep at least the controls reachable on short screens and tall footers.
      const offset = Math.min(overlap, Math.max(0, window.innerHeight - element.offsetHeight - 24));
      element.style.setProperty("--cookie-footer-offset", offset + "px");
    }
  }

  function sync() {
    const current = choice();
    if (analyticsAllowed()) {
      startAnalytics();
      if (map && !map.hasAttribute("src")) {
        map.src = map.dataset.consentMap;
        map.hidden = false;
      }
    } else if (tag || map?.hasAttribute("src")) {
      stopAnalytics(true);
    } else if (current?.analytics === false) {
      cleanupAnalytics();
    }
    notice.hidden = !panel.hidden || Boolean(current) || !ageConfirmed() || notice.dataset.notice !== "1" || !counter;
    updateOffset();
  }

  function closePanel() {
    panel.hidden = true;
    if (focusedOpener) {
      focusedOpener.setAttribute("aria-expanded", "false");
      focusedOpener.focus({ preventScroll: true });
    }
  }

  for (const opener of openers) {
    opener.hidden = false;
    opener.setAttribute("aria-expanded", "false");
    opener.addEventListener("click", () => {
      focusedOpener = opener;
      opener.setAttribute("aria-expanded", "true");
      checkbox.checked = choice()?.analytics === true;
      panel.hidden = false;
      sync();
      panel.querySelector("h2").focus({ preventScroll: true });
    });
  }

  panel.querySelector("[data-cookie-close]").addEventListener("click", () => { closePanel(); sync(); });
  panel.addEventListener("keydown", (event) => {
    if (event.key === "Escape") { closePanel(); sync(); }
  });
  for (const button of document.querySelectorAll("[data-consent]")) {
    button.addEventListener("click", () => {
      const analytics = button.dataset.consent === "save" ? checkbox.checked : button.dataset.consent === "accept";
      const persisted = save(analytics);
      if (!panel.hidden) closePanel();
      if (!analytics) stopAnalytics(persisted);
      if (!reloading) sync();
    });
  }

  window.addEventListener("stamm:age-confirmed", sync);
  window.addEventListener("storage", (event) => {
    if (event.key !== key && event.key !== null) return;
    memoryChoice = undefined;
    try { sessionStorage.removeItem(key); } catch { /* Optional fallback. */ }
    sync();
  });
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) memoryChoice = undefined;
    sync();
  });
  window.addEventListener("hashchange", sync);
  window.addEventListener("resize", updateOffset);
  if (footer) {
    window.addEventListener("scroll", updateOffset, { passive: true });
    new ResizeObserver(updateOffset).observe(footer);
  }
  sync();
})();
