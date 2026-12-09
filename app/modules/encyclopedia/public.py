from __future__ import annotations

from html import escape
from urllib.parse import urlencode

from app.modules.encyclopedia import service
from app.modules.encyclopedia.qr import permanent_url, public_origin
from app.modules.public_views import (
    BASE_CSS, menu_mobile_offset_px, menu_offset_px, public_nav, public_page_end,
    section_background_style, seo_head, typography_style,
)

CSS = """
.ency-page {
  min-height: 65vh; padding: 0 clamp(16px,5vw,72px) 64px; overflow-wrap: anywhere;
  background: linear-gradient(180deg,rgba(16,88,89,.84),rgba(11,63,64,.92)),
              var(--section-bg,linear-gradient(135deg,var(--noble-hop),var(--deep-hop))) center / cover fixed;
}
.ency-inner { max-width: 1160px; margin-inline: auto; }
.ency-inner h1 { font-size: clamp(32px,6vw,62px); line-height: 1.05; margin: 0 0 18px; color: var(--golden-malt); }
.ency-inner h2 { font-size: clamp(22px,4vw,32px); line-height: 1.2; color: var(--golden-malt); }
.ency-inner a { color: inherit; text-underline-offset: .2em; }
.ency-inner a:hover { color: var(--golden-malt); }
.ency-inner p { line-height: 1.55; }
.ency-back { display: inline-block; margin-bottom: 20px; }
.ency-text { white-space: pre-wrap; max-width: 72ch; }
.ency-hero-image { width: 100%; max-height: 340px; object-fit: contain; object-position: left center; margin: 16px 0; }
.ency-links { display: flex; flex-wrap: wrap; align-items: end; gap: 12px; }
.ency-categories { display: flex; flex-wrap: wrap; gap: 10px; margin: 16px 0 12px; }
.ency-inner .ency-filter {
  max-width: 100%; border: 1px solid rgba(199,177,102,.34); background: rgba(11,63,64,.55);
  color: var(--foam); padding: 9px 15px; border-radius: 999px; font: inherit;
  font-weight: 600; cursor: pointer; text-decoration: none; overflow-wrap: anywhere;
}
.ency-inner .ency-filter:hover { border-color: var(--golden-malt); }
.ency-inner .ency-filter[aria-current="page"], .ency-inner button.ency-filter {
  background: var(--golden-malt); color: var(--ink); border-color: var(--golden-malt);
}
.ency-filter:focus-visible, .ency-search input:focus-visible {
  outline: 2px solid var(--foam); outline-offset: 3px;
}
.ency-search { display: flex; align-items: center; gap: 10px; width: min(100%, 440px); margin: 0 0 18px; }
.ency-search label { flex: 1; min-width: 0; position: relative; }
.ency-search svg { position: absolute; inset: 50% auto auto 13px; transform: translateY(-50%); pointer-events: none; }
.ency-search input {
  width: 100%; min-height: 42px; padding: 8px 12px 8px 36px; border: 1px solid rgba(199,177,102,.34);
  border-radius: 999px; background: rgba(11,63,64,.55); color: var(--foam); font: inherit;
  color-scheme: dark;
}
.ency-search input::placeholder { color: rgba(246,241,227,.8); }
.ency-inner .ency-group-title {
  margin: 4px 0 10px; font-size: var(--stamm-section-title-font-size,18px);
  text-transform: uppercase; letter-spacing: .08em;
}
.ency-group + .ency-group { margin-top: clamp(20px,4vw,36px); }
.ency-inner .ency-copy {
  max-width: 100%; min-height: 42px; border-radius: 8px; border: 1px solid transparent;
  background: var(--golden-malt); color: #172625; font: inherit; padding: 6px 12px; cursor: pointer;
}
@media (max-width: 720px) {
  .ency-categories, .ency-search { gap: 8px; }
  .ency-search { width: 100%; }
  .ency-search.is-live button { display: none; }
  .ency-inner .ency-filter { padding: 8px 12px; font-size: 13px; }
  .ency-inner .ency-group-title { font-size: 15px; letter-spacing: .07em; }
}
.ency-grid { display:grid; grid-template-columns: repeat(auto-fill,minmax(min(220px,100%),1fr)); gap: clamp(16px,3vw,34px); }
.ency-catalog-grid {
  --catalog-gap: clamp(16px, 3vw, 34px);
  --card-min: 190px;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, var(--card-min)), 1fr));
  gap: var(--catalog-gap);
}
.ency-card { display: block; min-width: 0; overflow-wrap: anywhere; text-decoration: none; }
@media (max-width: 600px) {
  .ency-catalog-grid { --card-min: max(128px, calc((100% - var(--catalog-gap)) / 2)); }
}
.ency-card img { width: 100%; aspect-ratio: 1; object-fit: contain; display:block; margin-bottom: 8px; }
.ency-card strong, .ency-card span { display:block; }
.ency-card strong { font-size: 1.2rem; }
.ency-detail { display: grid; grid-template-columns: minmax(0,1.05fr) minmax(0,1fr); gap: 18px clamp(22px,5vw,64px); align-items: start; grid-template-rows: auto 1fr; }
.ency-heading { grid-column: 2; grid-row: 1; }
.ency-heading h1 { margin-bottom: 0; }
.ency-main-image { grid-column: 1; grid-row: 1 / span 2; width: 100%; max-height: 535px; object-fit: contain; }
.ency-main-info { grid-column: 2; grid-row: 2; }
.ency-stats { display: flex; gap: 12px 28px; flex-wrap: wrap; }
.ency-stats dt, .ency-specs dt { font-weight: 700; }
.ency-stats dd, .ency-specs dd { margin: 0; white-space: pre-wrap; }
.ency-specs > div { margin-bottom: 12px; }
.ency-section { margin-top: clamp(28px,5vw,56px); }
.ency-gallery img, .ency-pairing img { width: 100%; max-height: 280px; object-fit: contain; object-position: left; }
.ency-pairing article { max-width: 320px; }
.ency-untappd { display: inline-block; margin-top: 12px; }
.ency-untappd--mobile { display:none; }
.ency-untappd img { display: block; max-width: 104px; max-height: 42px; object-fit: contain; }
.ency-qr { display: flex; flex-wrap: wrap; gap: 18px; align-items: center; }
.ency-qr img { width: 132px; height: 132px; background: white; }
.ency-qr p { margin: 0 0 10px; }
@media (max-width: 700px) {
  .ency-grid { grid-template-columns: repeat(auto-fill,minmax(min(136px,100%),1fr)); }
  .ency-detail { display: flex; flex-direction: column; }
  .ency-main-image { max-height: 340px; }
  .ency-untappd { display:none; }
  .ency-untappd--mobile { display:inline-block; }
}
"""


def shell(content: dict, path: str, title: str, body: str, *, description: str = "",
          image: str = "", index: bool = True, preview: bool = False) -> str:
    head_content = content | {"site": content["site"] | ({"site_og_image_url": image} if image else {})}
    style = section_background_style(content, "beer")
    offset = menu_offset_px(content, "beer")
    mobile = menu_mobile_offset_px(content, "beer")
    if preview:
        nav = '<a class="ency-back" href="/admin/encyclopedia">← Административная панель</a><p>Предпросмотр сохранённой карточки</p>'
        end = "</body></html>"
    else:
        nav = public_nav("encyclopedia", content)
        end = public_page_end(content, page_key="encyclopedia", path=path)
    return f"""<!doctype html>
<html lang="ru"><head>
{seo_head(head_content, "encyclopedia", path, title=title, description=description, robots="index,follow" if index else "noindex,nofollow" if preview else "noindex,follow")}
<style>{BASE_CSS}{typography_style(content)}{CSS}</style>
</head><body style="--menu-offset:{offset};--menu-mobile-offset:{mobile};{style}">
{"" if preview else nav}
<main class="ency-page"><div class="ency-inner">{nav if preview else ""}{body}</div></main>
{end}"""


def image_tag(url: str, *, css: str = "", alt: str = "", lazy: bool = False) -> str:
    if not url:
        return ""
    return f'<img class="{escape(css)}" src="{escape(url)}" alt="{escape(alt)}"{" loading=lazy" if lazy else ""}>'


def paragraph(value: str) -> str:
    return f'<p class="ency-text">{escape(value)}</p>' if value else ""


def select(name: str, label: str, options: dict, selected: str) -> str:
    choices = "".join(
        f'<option value="{escape(str(value))}"{" selected" if str(value) == selected else ""}>{escape(str(caption))}</option>'
        for value, caption in options.items()
    )
    return f'<label>{escape(label)}<select name="{name}">{choices}</select></label>'


CATALOG_SEARCH = """
<script>
  (() => {
    const form = document.querySelector(".ency-search");
    const field = form.elements.q;
    const results = document.querySelector("#ency-results");
    const tabs = document.querySelectorAll(".ency-categories a");
    let timer;
    let pending;
    form.classList.add("is-live");
    field.addEventListener("input", () => {
      clearTimeout(timer);
      pending?.abort();
      const query = field.value.trim();
      function searchUrl(target) {
        const url = new URL(target);
        if (query) url.searchParams.set("q", query);
        else url.searchParams.delete("q");
        return url;
      }
      tabs.forEach(tab => { tab.href = searchUrl(tab.href); });
      timer = setTimeout(async () => {
        pending = new AbortController();
        const {signal} = pending;
        try {
          const response = await fetch(searchUrl(form.action), {signal});
          if (signal.aborted) return;
          if (!response.ok) throw new Error("Search request failed");
          const page = new DOMParser().parseFromString(await response.text(), "text/html");
          const updated = page.querySelector("#ency-results");
          if (!updated) throw new Error("Search results unavailable");
          if (!signal.aborted) results.replaceChildren(...updated.childNodes);
        } catch {
          if (!signal.aborted) form.classList.remove("is-live");
        }
      }, 250);
    });
  })();
</script>
"""


def catalog(content: dict, options: dict, categories: list[dict], beers: list[dict],
            query: dict, category: dict | None = None) -> str:
    path = service.style_path(category["slug"]) if category else service.ROOT
    info = category or options
    title = category["name"] if category else options["heading"]
    name = query.get("q", "").strip()
    selected_category = category["slug"] if category else query.get("category", "")
    if not any(row["slug"] == selected_category for row in categories):
        selected_category = ""
    search_path = service.style_path(selected_category) if selected_category else service.ROOT
    query_suffix = "?" + urlencode({"q": name}) if name else ""

    def tab(slug: str, label: str) -> str:
        target = service.style_path(slug) if slug else service.ROOT
        current = ' aria-current="page"' if slug == selected_category else ""
        return f'<a class="ency-filter" href="{escape(target + query_suffix)}"{current}>{escape(label)}</a>'

    def card(item: dict) -> str:
        caption = item["exact_style"] or item["category"]
        return f"""<a class="ency-card" href="{service.beer_path(item['slug'])}">
          {image_tag(item['image'], lazy=True)}
          <strong>{escape(item['name'])}</strong><span>{escape(caption)}</span>
        </a>"""

    groups: dict[str, list[str]] = {}
    search = name.casefold()
    for item in sorted(beers, key=service.SORTS[options["beer_order"]]):
        slug = item["category_slug"]
        if (not selected_category or slug == selected_category) and search in item["name"].casefold():
            groups.setdefault(slug, []).append(card(item))

    results = []
    for row in categories:
        cards = groups.get(row["slug"])
        if cards:
            heading = "" if selected_category else f'<h2 class="ency-group-title">{escape(row["name"])}</h2>'
            results.append(f'<section class="ency-group">{heading}<div class="ency-catalog-grid">{"".join(cards)}</div></section>')

    tabs = tab("", "Все") + "".join(tab(row["slug"], row["name"]) for row in categories)
    intro = info.get("description", "") if category else options["intro"]
    body = f"""<h1>{escape(title)}</h1>{paragraph(intro)}
      {image_tag(info.get("image", ""), css="ency-hero-image")}
      <nav class="ency-categories" aria-label="Категории пива">{tabs}</nav>
      <form class="ency-search" action="{search_path}" role="search">
        <label>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
               stroke-width="2" stroke-linecap="round" aria-hidden="true">
            <circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/>
          </svg>
          <input type="search" name="q" value="{escape(name)}" maxlength="120"
                 aria-label="Поиск по названию пива" placeholder="Поиск по названию пива">
        </label>
        <button class="ency-filter" type="submit">Найти</button>
      </form>
      <div id="ency-results" aria-live="polite">{"".join(results) or "<p>Сорта не найдены.</p>"}</div>
      {CATALOG_SEARCH}
    """
    return shell(content, path, info.get("seo_title") or title, body,
                 description=info.get("seo_description") or intro, image=info.get("image", ""),
                 index=not any(query.get(key) for key in ("q", "category", "style", "status")))


def qr_panel(content: dict, item: dict, *, admin: bool = False) -> str:
    url = permanent_url(content, item["slug"])
    if not url:
        return "<p>Укажите публичный HTTPS-домен в настройках сайта для генерации QR-кода.</p>" if admin else ""
    endpoint = service.beer_path(item["slug"]) + "/qr"
    return f"""
    <section class="ency-section" aria-label="QR-код этого сорта">
      <h2>QR-код этого сорта</h2>
      <div class="ency-qr">
        <img src="{endpoint}.svg" width="132" height="132" alt="QR-код этого сорта">
        <div>
          {f'<p><a href="{escape(url)}">{escape(url)}</a></p>' if admin else '<p>Скачайте QR-код для размещения в печатном меню или пивной карте.</p>'}
          <div class="ency-links">
            <a href="{endpoint}.png?download=1" download>Скачать PNG</a>
            <a href="{endpoint}.svg?download=1" download>Скачать SVG</a>
            <button type="button" class="ency-copy" data-url="{escape(url)}">Копировать ссылку</button>
            <output class="ency-copy-status" aria-live="polite"></output>
          </div>
        </div>
      </div>
    </section>
    <script>
      document.querySelectorAll(".ency-copy").forEach(button => {{
        button.addEventListener("click", async () => {{
          const output = button.nextElementSibling;
          try {{
            await navigator.clipboard.writeText(button.dataset.url);
            output.textContent = "Ссылка скопирована";
          }} catch {{
            const input = document.createElement("input");
            input.readOnly = true;
            input.value = button.dataset.url;
            input.setAttribute("aria-label", "Постоянный URL");
            output.replaceChildren(input);
            input.focus();
            input.select();
          }}
        }});
      }});
    </script>"""


def beer(content: dict, options: dict, item: dict, category: dict | None, *, preview: bool = False) -> str:
    name = item["name"] or "Черновик сорта"
    path = service.beer_path(item["slug"])
    exact = item["exact_style"] or (category or {}).get("name", "")
    stats = "".join(
        f"<div><dt>{label}</dt><dd>{escape(item[key])}</dd></div>"
        for key, label in (("abv", "ABV"), ("ibu", "IBU"), ("og", "OG")) if item.get(key)
    )
    specifications = "".join(
        f"<div><dt>{service.BEER_FIELDS[key]}</dt><dd>{escape(item[key])}</dd></div>"
        for key in ("ingredients", "hops", "malt", "flavor", "temperature") if item.get(key)
    )
    pairing = "".join(
        f"""<article>{image_tag(entry['image'], lazy=True)}<h3>{escape(entry['name'])}</h3>
        {paragraph(entry['description'])}</article>""" for entry in item.get("pairing", [])
    )
    gallery = "".join(image_tag(entry["image"], alt=name, lazy=True) for entry in item.get("gallery", []))
    logo = str((content.get("beer") or {}).get("beer_untappd_logo_url") or "")
    origin = public_origin(content)
    if origin and logo.startswith(origin + "/media/"):
        logo = logo.removeprefix(origin)
    local_logo = logo.startswith("/media/")
    untappd = (f'<a class="ency-untappd" href="{escape(item["untappd"])}" target="_blank" rel="noopener noreferrer">'
               f'{image_tag(logo, alt="Untappd")}</a>' if item.get("untappd") and local_logo else "")
    back = ""
    if options["enabled"] and not preview:
        visible = category and category["published"] and category["listed"]
        target = service.style_path(category["slug"]) if visible else service.ROOT
        label = category["name"] if visible else options["name"]
        back = f'<a class="ency-back" href="{target}">← {escape(label)}</a>'
    stats_block = f'<dl class="ency-stats">{stats}</dl>' if stats else ""
    description = item.get("description", "")
    body = f"""{back}
      <article>
        <div class="ency-detail">
          <div class="ency-heading"><h1>{escape(name)}</h1></div>
          {image_tag(item.get("image", ""), css="ency-main-image", alt=name)}
          <div class="ency-main-info">
            {f'<p>{escape(exact)}</p>' if exact else ""}
            {"<p>Архивный сорт</p>" if item["archived"] else ""}
            {stats_block}{paragraph(item.get("summary", ""))}{untappd}
          </div>
        </div>
        {f'<section class="ency-section"><h2>О сорте</h2>{paragraph(description)}</section>' if description else ""}
        {f'<section class="ency-section"><h2>Фудпейринг</h2><div class="ency-grid ency-pairing">{pairing}</div></section>' if pairing else ""}
        {untappd.replace("ency-untappd", "ency-untappd ency-untappd--mobile", 1)}
        {f'<section class="ency-section"><h2>Характеристики</h2><dl class="ency-specs">{specifications}</dl>{paragraph(item.get("extra", ""))}</section>' if specifications or item.get("extra") else ""}
        {f'<section class="ency-section"><h2>Фотографии</h2><div class="ency-grid ency-gallery">{gallery}</div></section>' if gallery else ""}
      </article>
      {qr_panel(content, item) if not preview else ""}
    """
    return shell(content, path, item.get("seo_title") or f"{name} · Stamm Brewing", body,
                 description=item.get("seo_description") or item.get("summary") or description[:160],
                 image=item.get("social_image") or item.get("image", ""),
                 index=bool(item["allow_indexing"]) and not preview, preview=preview)
