from hashlib import sha256
from html import escape
from pathlib import Path
import re

from app.modules.content.service import CONSENT_DEFAULTS

CONSENT_SCRIPT = Path(__file__).resolve().parents[2] / "static" / "cookie-consent.js"
CONSENT_SCRIPT_VERSION = sha256(CONSENT_SCRIPT.read_bytes()).hexdigest()[:16]

# Only pages with editorial content, without login, order or personal data forms.
ANALYTICS_PAGES = {
    "home": "/", "beer": "/beer", "gallery": "/gallery", "contacts": "/contacts", "visit": "/visit",
}

COOKIE_SETTINGS_BUTTON = (
    '<button type="button" class="cookie-settings-link" data-cookie-settings '
    'aria-controls="cookiePreferences" hidden>Настройки cookie</button>'
)


def analytics_path(page_key: str, path: str) -> str:
    return path if ANALYTICS_PAGES.get(page_key) == path else ""


def cookie_consent_markup(content: dict, allowed_path: str, has_footer: bool) -> str:
    site = content.get("site") or {}
    settings = {**CONSENT_DEFAULTS, **site}
    version = settings["site_cookie_consent_version"]
    if not re.fullmatch(r"[a-zA-Z0-9._-]{1,32}", version):
        version = CONSENT_DEFAULTS["site_cookie_consent_version"]
    counter = str(site.get("site_yandex_metrika_id", "")).strip()
    if not (allowed_path and settings["site_yandex_metrika_enabled"] == "1"
            and re.fullmatch(r"[1-9][0-9]{0,14}", counter)):
        counter = ""
    policy_href = content.get("cookie_policy_href")
    policy_link = f'<a href="{escape(policy_href)}">Подробнее об использовании cookie</a>' if policy_href else ""
    accept = escape(settings["site_cookie_accept_label"])
    reject = escape(settings["site_cookie_reject_label"])
    fallback = "" if has_footer else f'<div class="cookie-settings-fallback">{COOKIE_SETTINGS_BUTTON}</div>'
    notice_enabled = "1" if settings["site_cookie_notice_enabled"] == "1" and allowed_path else "0"
    webvisor = "1" if settings["site_yandex_webvisor_enabled"] == "1" else "0"
    return f"""
  {fallback}
  <section class="cookie-notice" id="cookieNotice" aria-label="Использование cookie" hidden
    data-version="{escape(version)}" data-counter="{counter}" data-page="{escape(allowed_path)}"
    data-notice="{notice_enabled}" data-webvisor="{webvisor}">
    <div><p>{escape(settings["site_cookie_notice_text"])}</p>{policy_link}</div>
    <div class="cookie-actions">
      <button type="button" data-consent="accept">{accept}</button>
      <button type="button" data-consent="reject">{reject}</button>
    </div>
  </section>
  <section class="cookie-notice" id="cookiePreferences" aria-labelledby="cookiePreferencesTitle" hidden>
    <div class="cookie-preferences-main">
      <h2 id="cookiePreferencesTitle" tabindex="-1">Настройки cookie</h2>
      <button type="button" class="cookie-close" data-cookie-close aria-label="Закрыть настройки">×</button>
      <p><strong>Необходимые cookie</strong> · всегда активны</p>
      <p>Используются для работы сайта.</p>
      <label class="cookie-toggle"><input type="checkbox" id="cookieAnalytics"> Разрешить аналитические cookie</label>
      {policy_link}
    </div>
    <div class="cookie-actions">
      <button type="button" data-consent="save">Сохранить настройки</button>
      <button type="button" data-consent="accept">{accept}</button>
      <button type="button" data-consent="reject">{reject}</button>
    </div>
  </section>
  <script defer src="/static/cookie-consent.js?v={CONSENT_SCRIPT_VERSION}"></script>"""
