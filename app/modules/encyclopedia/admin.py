from __future__ import annotations

from html import escape

from app.modules.admin.views import page
from app.modules.encyclopedia import service
from app.modules.encyclopedia.public import image_tag, qr_panel, select

ADMIN = service.ADMIN
ADMIN_CSS = """
<style>
  .ency-admin-nav { display:flex; flex-wrap:wrap; gap: 12px 20px; margin-bottom: 18px; }
  .ency-admin { max-width:1100px; }
  .ency-admin .grid > * { min-width: 0; }
  .ency-admin textarea { min-height: 88px; }
  .ency-admin fieldset { border:1px solid rgba(16,88,89,.2); border-radius:10px; padding: 12px; margin: 12px 0; }
  .ency-admin img { max-width:100%; object-fit:contain; }
  .ency-admin .media-preview { display:block; max-width:160px; max-height:96px; margin:8px 0; }
  .ency-admin .ency-qr { display:flex; flex-wrap:wrap; gap:18px; align-items:center; }
  .ency-admin .ency-links { display:flex; flex-wrap:wrap; align-items:center; gap:12px; }
  .ency-admin .results { list-style:none; padding:0; }
  .ency-admin .results li { padding:12px 0; border-top: 1px solid rgba(16,88,89,.15); }
  .ency-admin .item-actions { display:flex; flex-wrap:wrap; gap:12px; align-items:center; }
  .ency-admin .submit { margin-top: 14px; }
  @media(max-width: 740px) {
    .shell { display:block; }
    .shell aside { padding:12px; }
    .shell aside h1 { margin:0; }
    .shell nav { display:flex; flex-wrap:wrap; }
    .shell nav a { padding:6px; margin:0 6px; }
    .shell main { padding:16px; }
    .ency-admin .grid { grid-template-columns: minmax(0,1fr); }
  }
</style>
"""


def input_field(name: str, label: str, value: object = "", *, kind: str = "text") -> str:
    escaped = escape(str(value if value is not None else ""))
    widget = (f'<textarea name="{name}">{escaped}</textarea>' if kind == "textarea" else
              f'<input type="{kind}" name="{name}" value="{escaped}">')
    return f"<label>{escape(label)}{widget}</label>"


def checkbox(name: str, label: str, checked: bool = False) -> str:
    return f'<label><input type="checkbox" name="{name}" value="1"{" checked" if checked else ""}> {escape(label)}</label>'


def text_fields(labels: dict, data: dict, multiline: tuple = ()) -> str:
    return "".join(input_field(key, label, data.get(key, ""), kind="textarea" if key in multiline else "text")
                   for key, label in labels.items())


def checkboxes(labels: dict, data: dict) -> str:
    return "".join(checkbox(key, label, bool(data.get(key))) for key, label in labels.items())


def media_field(name: str, label: str, value: str = "") -> str:
    value = value if service.MEDIA.fullmatch(value or "") else ""
    remove = checkbox(name + "_remove", "Удалить изображение") if value else ""
    return f"""
      {image_tag(value, css="media-preview")}
      <input type="hidden" name="{name}" value="{escape(value)}">
      <label>{escape(label)}<input type="file" name="{name}_file" accept="image/jpeg,image/png,image/webp"></label>{remove}
    """


def token_input(token: str) -> str:
    return f'<input type="hidden" name="csrf" value="{token}">'


def save_form(action: str, token: str, body: str) -> str:
    return f"""<form class="card" method="post" action="{action}" enctype="multipart/form-data">
      {token_input(token)}{body}<button class="submit">Сохранить</button>
    </form>"""


def action_form(action: str, token: str, label: str) -> str:
    return f'<form method="post" action="{action}">{token_input(token)}<button class="secondary">{label}</button></form>'


def shell(email: str, title: str, body: str, *, error: str = "", saved: bool = False) -> str:
    navigation = f"""<div class="ency-admin-nav" role="navigation" aria-label="Энциклопедия">
      <a href="{ADMIN}/settings">Настройки раздела</a>
      <a href="{ADMIN}/beers">Все сорта пива</a>
      <a href="{ADMIN}/styles">Категории и стили</a>
      <a href="{ADMIN}/beers?archive=1">Архивные сорта</a>
    </div>"""
    notice = f'<p class="error" role="alert">{escape(error)}</p>' if error else '<p class="success">Изменения сохранены.</p>' if saved else ""
    return page(title, f'{ADMIN_CSS}<div class="ency-admin">{navigation}{notice}{body}</div>', email)


def settings_form(values: dict, token: str) -> str:
    body = f"""<div class="grid">{text_fields(service.SETTINGS_FIELDS, values, ("intro", "seo_description"))}</div>
      {media_field("image", "Баннер раздела", values.get("image", ""))}
      {checkboxes(service.SETTINGS_FLAGS, values)}
      <div class="grid">
        {select("category_order", "Порядок категорий", service.ORDERS, values.get("category_order", "manual"))}
        {select("beer_order", "Порядок сортов", service.ORDERS, values.get("beer_order", "manual"))}
      </div>
      <p class="muted">Опубликованные страницы сортов доступны по прямым ссылкам при выключении раздела или скрытии пункта меню.</p>"""
    return save_form(ADMIN + "/settings", token, body)


def style_list(styles: list[dict]) -> str:
    rows = "".join(
        f'<li><a href="{ADMIN}/styles/{item["id"]}">{escape(item["name"])}</a>'
        f' · {item["sort_order"]} · {"В энциклопедии" if item["published"] and item["listed"] else "Скрыта"}</li>'
        for item in sorted(styles, key=service.SORTS["manual"])
    )
    return f'<a class="button" href="{ADMIN}/styles/new">Создать категорию</a><ul class="card results">{rows or "<li>Категорий пока нет.</li>"}</ul>'


def identity(values: dict) -> str:
    return f"""<div class="grid">
      {input_field("name", "Название", values.get("name"))}
      {input_field("slug", "Постоянный slug", values.get("slug"))}
      {input_field("sort_order", "Порядок отображения", values.get("sort_order", 0), kind="number")}
    </div><p class="muted">Новый slug можно оставить пустым и проверить предложенный адрес после сохранения.</p>"""


def style_form(values: dict, token: str, item_id: int | None) -> str:
    action = f"{ADMIN}/styles/{item_id or 'new'}"
    body = f"""{identity(values)}
      {text_fields(service.STYLE_FIELDS, values, ("description", "seo_description"))}
      {media_field("image", "Основное изображение", values.get("image", ""))}
      {checkboxes(service.STYLE_FLAGS, values)}"""
    delete = action_form(action + "/delete", token, "Удалить категорию") if item_id else ""
    return save_form(action, token, body) + delete


def beer_list(beers: list[dict], styles: list[dict], query: dict, token: str, *, writable: bool) -> str:
    name = query.get("q", "")
    sort = query.get("sort", "manual")
    style = query.get("style_id", "")
    published = query.get("published", "")
    archived = query.get("archive", "")
    rows = [
        item for item in beers if name.casefold() in item["name"].casefold()
        and (not style or str(item["style_id"]) == style)
        and (not published or str(item["published"]) == published)
        and (not archived or str(item["archived"]) == archived)
    ]
    rows.sort(key=service.SORTS.get(sort, service.SORTS["manual"]))
    results = []
    for item in rows:
        href = f'{ADMIN}/beers/{item["id"]}'
        label = "Опубликован" if item["published"] else "Черновик"
        if item["archived"]:
            label += " · Архивный"
        if not item["listed"]:
            label += " · Скрыт из списков"
        duplicate = action_form(href + "/duplicate", token, "Дублировать") if writable else ""
        results.append(f"""<li><strong>{escape(item["name"] or "Черновик")}</strong>
          <p class="muted">{escape(item["category"] or "Без категории")} · {label}</p>
          <div class="item-actions"><a href="{href}">Карточка CMS</a><a href="{href}/preview">Предпросмотр</a>{duplicate}</div>
        </li>""")
    new = f'<a class="button" href="{ADMIN}/beers/new">Создать сорт</a>' if writable else ""
    return f"""{new}
        <form class="card" action="{ADMIN}/beers"><div class="grid">
          {input_field("q", "Название сорта", name, kind="search")}
          {select("style_id", "Категория", {"": "Все"} | {entry["id"]: entry["name"] for entry in styles}, style)}
          {select("published", "Публикация", {"": "Все", "1": "Опубликованные", "0": "Черновики"}, published)}
          {select("archive", "Архив", {"": "Все", "1": "Архивные", "0": "Актуальные"}, archived)}
          {select("sort", "Сортировка", service.ORDERS, sort)}
        </div><button class="submit">Применить</button></form>
        <ul class="card results">{"".join(results) or "<li>Сорта не найдены.</li>"}</ul>"""


def repeat_row(prefix: str, index: int | str, item: dict) -> str:
    labels = prefix == "pairing"
    heading = "Сочетание" if labels else "Фотография"
    content = (input_field(f"{prefix}_name_{index}", "Блюдо или категория еды", item.get("name"))
               + input_field(f"{prefix}_description_{index}", "Описание сочетания", item.get("description"), kind="textarea")
               if labels else "")
    return f"""<fieldset><legend>{heading}</legend>{content}
      {media_field(f"{prefix}_image_{index}", "Изображение", item.get("image", ""))}
      {input_field(f"{prefix}_order_{index}", "Порядок отображения", item.get("order", 0), kind="number")}
      <button type="button" class="secondary" data-remove>Удалить элемент</button>
    </fieldset>"""


def repeat_fields(prefix: str, heading: str, button: str, entries: list[dict]) -> str:
    rows = "".join(repeat_row(prefix, i, item) for i, item in enumerate(entries))
    return f"""<h3>{heading}</h3>
      <div data-repeat data-next="{len(entries)}">
        <div data-rows>{rows}</div>
        <template>{repeat_row(prefix, "__INDEX__", {})}</template>
        <button type="button" class="secondary" data-add>{button}</button>
      </div>"""


REPEAT_SCRIPT = """
<script>
  document.querySelectorAll("[data-repeat]").forEach(group => {
    const rows = group.querySelector("[data-rows]");
    const template = group.querySelector("template");
    group.addEventListener("click", event => {
      if (event.target.matches("[data-remove]")) event.target.closest("fieldset").remove();
      if (event.target.matches("[data-add]") && rows.children.length < 40) {
        rows.insertAdjacentHTML("beforeend", template.innerHTML.replaceAll("__INDEX__", group.dataset.next));
        group.dataset.next = Number(group.dataset.next) + 1;
        rows.lastElementChild.querySelector("input:not([type=hidden])").focus();
      }
    });
  });
</script>"""


def beer_form(values: dict, persisted: dict | None, styles: list[dict], content: dict,
              token: str, has_public_url: bool) -> str:
    item_id = persisted["id"] if persisted else None
    action = f"{ADMIN}/beers/{item_id or 'new'}"
    preview = f'<p><a href="{action}/preview">Предпросмотр сохранённой карточки</a></p>' if item_id else ""
    warnings = ""
    if has_public_url:
        warnings += checkbox("confirm_slug", "Подтверждаю изменение URL. Старый адрес останется зарезервирован, а опубликованная карточка будет доступна через перенаправление.")
    if persisted and persisted["published"]:
        warnings += checkbox("confirm_unpublish", "Подтверждаю снятие с публикации. Ранее напечатанные QR-коды перестанут открывать карточку.")
    details = service.BEER_FIELDS
    body = f"""{identity(values)}
      <div class="grid">
        {select("style_id", "Категория стиля", {"": "Выберите категорию"} | {entry["id"]: entry["name"] for entry in styles}, str(values.get("style_id") or ""))}
        {input_field("exact_style", "Точный стиль", values.get("exact_style"))}
      </div>
      {text_fields({key: details[key] for key in ("summary", "description")}, values, ("summary", "description"))}
      {media_field("image", "Основное изображение", values.get("image", ""))}
      {repeat_fields("gallery", "Дополнительные фотографии", "Добавить фотографию", values.get("gallery", []))}
      <h3>Характеристики</h3>
      <div class="grid">{text_fields({key: details[key] for key in ("abv", "ibu", "og", "ingredients", "hops", "malt", "flavor", "temperature")}, values)}</div>
      {repeat_fields("pairing", "Фудпейринг", "Добавить сочетание", values.get("pairing", []))}
      {input_field("untappd", details["untappd"], values.get("untappd"), kind="url")}
      {input_field("extra", details["extra"], values.get("extra"), kind="textarea")}
      <h3>Публикация и видимость</h3>
      <p class="muted">Для публикации заполните название, slug, категорию, основное изображение и полное описание.</p>
      {checkboxes(service.BEER_FLAGS, values)}{warnings}
      <h3>SEO</h3>
      {text_fields({key: details[key] for key in ("seo_title", "seo_description")}, values, ("seo_description",))}
      {media_field("social_image", "Изображение для социальных сетей", values.get("social_image", ""))}"""
    qr = qr_panel(content, persisted, admin=True) if persisted and persisted["published"] else ""
    return preview + save_form(action, token, body) + qr + REPEAT_SCRIPT


def submitted_values(form: dict, kind: str) -> dict:
    values = form.copy()
    flags = {"settings": service.SETTINGS_FLAGS, "styles": service.STYLE_FLAGS, "beers": service.BEER_FLAGS}
    values.update(service.flags(form, flags[kind]))
    for prefix in ("gallery", "pairing"):
        values[prefix] = [{
            "image": form[key], "name": form.get(f"{prefix}_name_{i}", ""),
            "description": form.get(f"{prefix}_description_{i}", ""), "order": form.get(f"{prefix}_order_{i}", ""),
        } for key in form if (i := key.removeprefix(prefix + "_image_")).isdigit()]
    return values
