from hashlib import sha256
from html import escape
from pathlib import Path
import re

from app.modules.content.consent_journal import DEFAULT_CONSENT_DAYS, consent_version, positive_days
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


def _legal_link(href: str | None, label: str) -> str:
    return f'<a href="{escape(href)}">{label}</a>' if href else ""


def cookie_consent_markup(content: dict, allowed_path: str, has_footer: bool) -> str:
    site = content.get("site") or {}
    settings = {**CONSENT_DEFAULTS, **site}
    version = consent_version(settings["site_cookie_consent_version"])
    days = positive_days(settings["site_cookie_consent_days"], DEFAULT_CONSENT_DAYS)
    counter = str(site.get("site_yandex_metrika_id", "")).strip()
    if not (allowed_path and settings["site_yandex_metrika_enabled"] == "1"
            and re.fullmatch(r"[1-9][0-9]{0,14}", counter)):
        counter = ""
    policy_href = content.get("cookie_policy_href")
    policy_link = _legal_link(policy_href, "Подробнее об использовании cookie")
    legal_links = (
        _legal_link(policy_href, "Политика использования файлов cookie")
        + _legal_link(content.get("cookie_privacy_href"), "Политика обработки персональных данных")
    )
    legal_nav = f'<nav class="cookie-legal" aria-label="Документы о cookie">{legal_links}</nav>' if legal_links else ""
    consent_text = "согласие на обработку персональных данных для веб-аналитики"
    consent_label = _legal_link(content.get("cookie_analytics_consent_href"), consent_text) or consent_text
    accept = escape(settings["site_cookie_accept_label"])
    reject = escape(settings["site_cookie_reject_label"])
    fallback = "" if has_footer else f'<div class="cookie-settings-fallback">{COOKIE_SETTINGS_BUTTON}</div>'
    notice_enabled = "1" if settings["site_cookie_notice_enabled"] == "1" and allowed_path else "0"
    webvisor = "1" if settings["site_yandex_webvisor_enabled"] == "1" else "0"
    return f"""
  {fallback}
  <section class="cookie-notice" id="cookieNotice" aria-label="Использование cookie" hidden
    data-version="{escape(version)}" data-days="{days}" data-counter="{counter}" data-page="{escape(allowed_path)}"
    data-notice="{notice_enabled}" data-webvisor="{webvisor}">
    <div><p>{escape(settings["site_cookie_notice_text"])}</p>{policy_link}</div>
    <p id="cookieConsentError" role="status" hidden>Не удалось сохранить разрешение на аналитику. Повторите попытку.</p>
    <div class="cookie-actions">
      <button type="button" data-consent="accept">{accept}</button>
      <button type="button" data-consent="reject">{reject}</button>
    </div>
  </section>
  <section class="cookie-notice cookie-preferences" id="cookiePreferences" aria-labelledby="cookiePreferencesTitle" hidden>
    <div class="cookie-preferences-head">
      <h2 id="cookiePreferencesTitle" tabindex="-1">Настройки cookie</h2>
      <button type="button" class="cookie-close" data-cookie-close aria-label="Закрыть настройки">×</button>
      <p>Мы используем необходимые файлы cookie для работы сайта, а с вашего согласия — аналитические cookie для изучения посещаемости и улучшения сайта.</p>
    </div>
    <div class="cookie-categories">
      <div>
        <h3>Необходимые cookie <span>· всегда активны</span></h3>
        <p>Обеспечивают работу сайта, сохранение настроек и авторизацию пользователей.</p>
      </div>
      <div>
        <label class="cookie-toggle"><input type="checkbox" id="cookieAnalytics"> Разрешить аналитические cookie</label>
        <p>Используются сервисом Яндекс Метрика для анализа посещаемости и действий пользователей на сайте.</p>
        <p class="cookie-note">Разрешая аналитические cookie, вы даёте {consent_label}.</p>
      </div>
    </div>
    <p id="cookiePreferencesError" class="cookie-note" role="status" hidden>Не удалось сохранить разрешение на аналитику. Повторите попытку.</p>
    <div class="cookie-actions">
      <button type="button" data-consent="save">Сохранить настройки</button>
      <button type="button" data-consent="accept">{accept}</button>
      <button type="button" data-consent="reject">{reject}</button>
    </div>
    <div class="cookie-preferences-foot">
      {legal_nav}
      <p class="cookie-note">Вы можете изменить свой выбор в любое время в разделе „Настройки cookie“ в нижней части сайта.</p>
    </div>
  </section>
  <script defer src="/static/cookie-consent.js?v={CONSENT_SCRIPT_VERSION}"></script>"""
