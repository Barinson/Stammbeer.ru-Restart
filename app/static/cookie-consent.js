(() => {
  "use strict";

  const notice = document.getElementById("cookieNotice");
  if (!notice) return;
  const panel = document.getElementById("cookiePreferences");
  const checkbox = document.getElementById("cookieAnalytics");
  const openers = document.querySelectorAll("[data-cookie-settings]");
  const map = document.querySelector("[data-consent-map]");
  const footer = document.querySelector(".site-footer");
  const { version, counter, page, webvisor, days } = notice.dataset;
  const lifetime = Number(days) * 86400000;
  const noticeError = document.getElementById("cookieConsentError");
  const panelError = document.getElementById("cookiePreferencesError");
  const pendingPrefix = "stamm_cookie_consent_pending:";
  const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
  const key = "stamm_cookie_consent";
  const ageKey = "stamm_age_confirmed_session";
  let memoryChoice;
  let tag;
  let started = false;
  let reloading = false;
  let focusedOpener;
  let expiryTimer;
  let decision = 0;
  let submittingGrant = false;
  let rejectedChoice;
  const pending = new Map();
  let draining;

  function storedChoice(storageName) {
    try {
      const record = JSON.parse(window[storageName].getItem(key));
      const timestamp = typeof record?.updatedAt === "string" ? Date.parse(record.updatedAt) : NaN;
      return typeof record?.version === "string" && typeof record.analytics === "boolean"
        && Number.isFinite(timestamp) && new Date(timestamp).toISOString() === record.updatedAt
        ? record : null;
    } catch {
      return null;
    }
  }

  function savedChoice() {
    return memoryChoice ?? storedChoice("sessionStorage") ?? storedChoice("localStorage");
  }

  function choice() {
    const record = savedChoice();
    if (!record || record.version !== version) return null;
    const age = Date.now() - Date.parse(record.updatedAt);
    if (age < 0 || age >= lifetime) return null;
    if (record.analytics && !(uuidPattern.test(record.consentId) && uuidPattern.test(record.eventId))) return null;
    return record;
  }

  function save(record) {
    const { analytics } = record;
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

  function newId() {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
    return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
  }

  async function sendEvent(event) {
    const response = await fetch("/api/public/cookie-consent", {
      method: "POST",
      credentials: "omit",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(event),
      keepalive: true,
      signal: AbortSignal.timeout(8000),
    });
    if (response.ok && (await response.json()).eventId === event.eventId) return true;
    if (response.status === 400 || response.status === 409) return false;
    throw new Error("Cookie consent journal unavailable");
  }

  function forgetPending(id) {
    pending.delete(id);
    for (const storageName of ["localStorage", "sessionStorage"]) {
      try { window[storageName].removeItem(pendingPrefix + id); } catch { /* Optional retry. */ }
    }
  }

  function restorePending() {
    for (const storageName of ["localStorage", "sessionStorage"]) {
      try {
        const storage = window[storageName];
        for (const item of Object.keys(storage)) {
          if (!item.startsWith(pendingPrefix)) continue;
          try {
            const event = JSON.parse(storage.getItem(item));
            if (event?.analytics === false && item === pendingPrefix + event.eventId && uuidPattern.test(event.eventId)) {
              pending.set(event.eventId, event);
            }
          } catch { /* Ignore malformed retry records. */ }
        }
      } catch { /* Storage can be disabled. */ }
    }
  }

  function flushPending() {
    if (!draining) {
      draining = (async () => {
        for (const event of pending.values()) {
          await sendEvent(event);
          forgetPending(event.eventId);
        }
      })().then(() => true, () => false).finally(() => { draining = undefined; });
    }
    return draining;
  }

  function queueRefusal(event) {
    pending.set(event.eventId, event);
    for (const storageName of ["localStorage", "sessionStorage"]) {
      try {
        window[storageName].setItem(pendingPrefix + event.eventId, JSON.stringify(event));
        break;
      } catch { /* Retain the refusal in memory if both stores are blocked. */ }
    }
    void flushPending();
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
    const counterStorage = /^_ym\d+:\d+_[\w-]+$/;
    for (const storageName of ["localStorage", "sessionStorage"]) {
      try {
        const storage = window[storageName];
        for (let index = storage.length - 1; index >= 0; index--) {
          const name = storage.key(index);
          if (isMetrika(name) || counterStorage.test(name)) storage.removeItem(name);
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
    const stored = savedChoice();
    const current = choice();
    window.clearTimeout(expiryTimer);
    if (current) {
      const remaining = Date.parse(current.updatedAt) + lifetime - Date.now();
      expiryTimer = window.setTimeout(sync, Math.min(2147483647, Math.max(1, remaining)));
    }
    if (analyticsAllowed()) {
      startAnalytics();
      if (map && !map.hasAttribute("src")) {
        map.src = map.dataset.consentMap;
        map.hidden = false;
      }
    } else if (tag || map?.hasAttribute("src")) {
      stopAnalytics(true);
    } else if (stored && (current?.analytics === false || !current)) {
      const marker = stored.updatedAt + ":" + stored.analytics;
      if (rejectedChoice !== marker) cleanupAnalytics();
      rejectedChoice = marker;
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
    button.addEventListener("click", async () => {
      const action = button.dataset.consent;
      const analytics = action === "save" ? checkbox.checked : action === "accept";
      if (analytics && submittingGrant) return;
      const previous = savedChoice();
      const consentId = uuidPattern.test(previous?.consentId) ? previous.consentId : newId();
      const type = !analytics && previous?.analytics === true ? "revoke"
        : action === "save" ? "change" : analytics ? "grant" : "refuse";
      const event = { eventId: newId(), consentId, version, analytics, type };
      const record = { version, analytics, updatedAt: new Date().toISOString(), consentId, eventId: event.eventId };
      const currentDecision = ++decision;
      noticeError.hidden = panelError.hidden = true;
      const journalError = panel.hidden ? noticeError : panelError;
      if (!analytics) {
        const persisted = save(record);
        if (!panel.hidden) closePanel();
        queueRefusal(event);
        stopAnalytics(persisted);
        if (!reloading) sync();
        return;
      }
      submittingGrant = true;
      try {
        restorePending();
        if (!(await flushPending()) || currentDecision !== decision) return;
        const recorded = await sendEvent(event);
        if (currentDecision !== decision) return;
        if (!recorded || !save(record)) {
          journalError.hidden = false;
          return;
        }
        if (!panel.hidden) closePanel();
        sync();
      } catch {
        if (currentDecision === decision) journalError.hidden = false;
      } finally {
        submittingGrant = false;
        if (currentDecision === decision && !choice()?.analytics) journalError.hidden = false;
      }
    });
  }

  window.addEventListener("stamm:age-confirmed", sync);
  window.addEventListener("storage", (event) => {
    if (event.key !== key && event.key !== null) return;
    decision++;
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
  restorePending();
  void flushPending();
  window.addEventListener("online", () => { void flushPending(); });
  sync();
})();
