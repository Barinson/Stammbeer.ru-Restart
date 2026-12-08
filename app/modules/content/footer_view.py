from datetime import datetime
from html import escape

from app.modules.content.consent_view import COOKIE_SETTINGS_BUTTON
from app.timezone import MOSCOW_TZ

FOOTER_CSS = """
    body:has(> .site-footer) { min-height:100vh; min-height:100dvh; display:flex; flex-direction:column; }
    body:has(> .site-footer) > :is(.account-shell, .business-guest, .contacts-page, .beer-page, .maintenance-shell) { min-height:0; flex:1 0 auto; }
    .site-footer { margin-top:auto; position:relative; background:var(--deep-hop); color:var(--foam);
      border-top:1px solid rgba(199,177,102,.2); padding:22px min(6vw,72px); font-size:.875rem; line-height:1.45; overflow-wrap:anywhere; }
    .site-footer__inner { max-width:1200px; margin-inline:auto; }
    .site-footer__grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr)); gap:14px 28px; }
    .site-footer__block { min-width:0; display:grid; align-content:start; gap:4px; }
    .site-footer__brand { color:var(--golden-malt); font-weight:700; }
    .site-footer__text { white-space:pre-line; }
    .site-footer__copyright { margin:12px 0 0; color:var(--muted); font-size:.8125rem; }
    .site-footer a:hover { color:var(--golden-malt); }
    @media (max-width:620px) {
      .site-footer { padding:18px 16px; }
      .site-footer__grid { grid-template-columns:minmax(0,1fr); gap:12px; }
    }
"""


def public_footer(content: dict) -> str:
    settings = content.get("footer") or {}
    if not settings.get("enabled"):
        return ""

    details = []
    for key, label in (("legal_name", ""), ("inn", "ИНН "), ("kpp", "КПП "), ("ogrn", "ОГРН "), ("address", "")):
        if value := settings.get(key):
            details.append(f'<div class="site-footer__text">{label}{escape(value)}</div>')

    information = [COOKIE_SETTINGS_BUTTON]
    contacts = []
    for key, scheme in (("email", "mailto"), ("phone", "tel")):
        if value := settings.get(key):
            target = "".join(value.split()) if key == "phone" else value
            contacts.append(f'<div><a href="{scheme}:{escape(target)}">{escape(value)}</a></div>')
    for item in content.get("footer_links", []):
        target = contacts if item["is_social"] else information
        target.append(f'<div><a href="{escape(item["href"])}">{escape(item["label"])}</a></div>')
    if text := settings.get("extra_text"):
        contacts.append(f'<div class="site-footer__text">{escape(text)}</div>')
    if settings.get("show_age"):
        contacts.append("<div>18+</div>")

    information_html = (
        f'<nav class="site-footer__block" aria-label="Информация">{"".join(information)}</nav>' if information else ""
    )
    contacts_html = f'<div class="site-footer__block">{"".join(contacts)}</div>' if contacts else ""
    copyright_html = ""
    if copyright_text := settings.get("copyright"):
        year = str(datetime.now(MOSCOW_TZ).year)
        copyright_html = f'<p class="site-footer__copyright site-footer__text">{escape(copyright_text.replace("{year}", year))}</p>'
    return f"""
  <footer class="site-footer">
    <div class="site-footer__inner">
      <div class="site-footer__grid">
        <div class="site-footer__block">
          <div class="site-footer__brand">Stamm Brewing</div>
          {"".join(details)}
        </div>
        {information_html}
        {contacts_html}
      </div>
      {copyright_html}
    </div>
  </footer>"""
