from __future__ import annotations

from html import escape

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
.ency-categories, .ency-filters, .ency-links { display: flex; flex-wrap: wrap; align-items: end; gap: 12px; }
.ency-categories { margin: 22px 0; }
.ency-categories a { padding: 6px 12px; border: 1px solid rgba(246,241,227,.32); border-radius: 20px; }
.ency-filters { margin: 26px 0; }
.ency-filters label { display: grid; gap: 5px; max-width: 100%; }
.ency-inner input, .ency-inner select, .ency-inner button {
  max-width: 100%; min-height: 42px; border-radius: 8px; border: 1px solid transparent;
  background: var(--foam,#F6F1E3); color: #172625; font: inherit; padding: 6px 12px;
}
.ency-inner button { background: var(--golden-malt); cursor: pointer; }
.ency-grid { display:grid; grid-template-columns: repeat(auto-fill,minmax(min(220px,100%),1fr)); gap: clamp(16px,3vw,34px); }
.ency-card { display: block; max-width: 320px; text-decoration: none; }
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


def catalog(content: dict, options: dict, categories: list[dict], beers: list[dict],
            query: dict, category: dict | None = None) -> str:
    path = service.style_path(category["slug"]) if category else service.ROOT
    info = category or options
    title = category["name"] if category else options["heading"]
    name = query.get("q", "").strip()
    selected_category = category["slug"] if category else query.get("category", "")
    exact_styles = sorted({
        item["exact_style"] for item in beers if item["exact_style"]
        and (not selected_category or item["category_slug"] == selected_category)
    }, key=str.casefold)
    exact_style = query.get("style", "")
    status = query.get("status", "all") if options["show_archive"] else "current"

    def card(item: dict) -> str:
        caption = item["exact_style"] or item["category"]
        return f"""<a class="ency-card" href="{service.beer_path(item['slug'])}">
          {image_tag(item['image'], lazy=True)}
          <strong>{escape(item['name'])}</strong><span>{escape(caption)}</span>
        </a>"""

    matching = [
        item for item in beers
        if name.casefold() in item["name"].casefold()
        and (not selected_category or item["category_slug"] == selected_category)
        and (not exact_style or item["exact_style"] == exact_style)
        and (status != "current" or not item["archived"])
        and (status != "archive" or item["archived"])
    ]
    matching.sort(key=service.SORTS[options["beer_order"]])
    filters = ""
    if not category and categories:
        filters += select("category", "Категория", {"": "Все категории"} | {
            row["slug"]: row["name"] for row in categories
        }, selected_category)
    if exact_styles or exact_style:
        filters += select("style", "Точный стиль", {"": "Все стили"} | {
            key: key for key in exact_styles
        }, exact_style)
    if options["show_archive"]:
        filters += select("status", "Сорта", {"all": "Все", "current": "Актуальные", "archive": "Архивные"}, status)
    navigation = (f'<a class="ency-back" href="{service.ROOT}">← {escape(options["name"])}</a>' if category else
                  '<div class="ency-categories">' + "".join(
                      f'<a href="{service.style_path(row["slug"])}">{escape(row["name"])}</a>' for row in categories
                  ) + '</div>' if categories else "")
    grid = "".join(card(item) for item in matching)
    intro = info.get("description", "") if category else options["intro"]
    body = f"""{navigation if category else ""}
      <h1>{escape(title)}</h1>{paragraph(intro)}
      {image_tag(info.get("image", ""), css="ency-hero-image")}
      {navigation if not category else ""}
      <form class="ency-filters" action="{path}">
        <label>Название сорта<input type="search" name="q" value="{escape(name)}" maxlength="120"></label>
        {filters}<button>Найти</button>
      </form>
      {f'<div class="ency-grid">{grid}</div>' if grid else '<p>Сорта не найдены.</p>'}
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
