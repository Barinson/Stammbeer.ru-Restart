from __future__ import annotations

from html import escape

from app.modules.admin.views import page
from app.modules.content.footer import FOOTER_FIELDS


def _check(name: str, label: str, checked: bool = False) -> str:
    return f'<label><input type="checkbox" name="{name}" value="1"{" checked" if checked else ""}> {label}</label>'


def _notice(result: str | None, error: str | None) -> str:
    if error:
        return f'<p class="error" role="alert">{escape(error)}</p>'
    return f'<p class="success" role="status">{escape(result)}</p>' if result else ""


def _footer_link_form(item: dict, pages: list[dict]) -> str:
    options = ['<option value="">Не выбрана</option>']
    for entry in pages:
        selected = " selected" if entry["id"] == item.get("page_id") else ""
        state = "" if entry["is_published"] else " (черновик)"
        caption = escape(f'{entry["title"]} · {entry["path"]}{state}')
        options.append(f'<option value="{entry["id"]}"{selected}>{caption}</option>')
    return f"""
    <form class="card" method="post" action="/admin/footer/link">
      <input type="hidden" name="id" value="{item.get("id", "")}">
      <div class="grid">
        <label>Название <input name="label" value="{escape(item.get("label") or "")}" required></label>
        <label>Страница CMS <select name="page_id">{"".join(options)}</select></label>
        <label>Или URL <input name="url" value="{escape(item.get("url") or "")}" placeholder="/contacts или https://…"></label>
        <label>Порядок <input type="number" step="1" name="sort_order" value="{item.get("sort_order", 100)}" required></label>
      </div>
      {_check("is_visible", "Отображать в футере", item.get("is_visible", True))}
      {_check("is_social", "Ссылка на соцсеть", item.get("is_social", False))}
      <button type="submit">{"Сохранить ссылку" if item.get("id") else "Добавить ссылку"}</button>
    </form>"""


def footer_management_page(user_email: str, content: dict, result: str | None = None, error: str | None = None) -> str:
    settings = content["footer"]
    fields = []
    for key, label in FOOTER_FIELDS.items():
        value = escape(str(settings[key]))
        if key == "extra_text":
            control = f'<textarea name="{key}" rows="3">{value}</textarea>'
        else:
            input_type = {"email": "email", "phone": "tel"}.get(key, "text")
            control = f'<input type="{input_type}" name="{key}" value="{value}">'
        fields.append(f'<label>{label} {control}</label>')
    return page(
        "Подвал сайта / Footer",
        f"""
        {_notice(result, error)}
        <form class="card" method="post" action="/admin/footer">
          {_check("enabled", "Отображать подвал сайта", settings["enabled"])}
          <div class="grid">{"".join(fields)}</div>
          <p class="muted">В тексте copyright используйте <code>{{year}}</code> для текущего года.</p>
          {_check("show_age", "Отображать маркировку 18+", settings["show_age"])}
          <button type="submit">Сохранить настройки</button>
        </form>
        <h3>Ссылки футера</h3>
        <p class="muted">Меньшие числа выводятся первыми. Ссылки на черновики появляются только после публикации.</p>
        {"".join(_footer_link_form(link, content["pages"]) for link in content["footer_links"])}
        <h3>Новая ссылка</h3>
        {_footer_link_form({}, content["pages"])}
        """,
        user_email,
    )


def public_pages_management_page(
    user_email: str, pages: list[dict], edit: str = "", result: str | None = None, error: str | None = None,
    form: dict | None = None,
) -> str:
    editor = ""
    if edit:
        entry = {} if edit == "new" else next((item for item in pages if str(item["id"]) == edit), None)
        if entry is None:
            error = "Страница не найдена."
        else:
            values = form if form is not None else entry
            allow_indexing = bool(entry.get("allow_indexing", True)) if form is None else form.get("allow_indexing") == "1"
            path_input = (
                f'<p><code>{escape(entry["path"])}</code></p>' if entry else
                f'<label>URL <input name="path" value="{escape(values.get("path", ""))}" placeholder="/legal-info" required></label>'
            )
            editor = f"""
            <form class="card" method="post" action="/admin/pages">
              <h3>{"Редактирование страницы" if entry else "Новая страница"}</h3>
              <input type="hidden" name="id" value="{entry.get("id", "")}">
              {path_input}
              <label>Название <input name="title" value="{escape(values.get("title", ""))}" required></label>
              <label>Текст страницы <textarea name="body" rows="10">{escape(values.get("body", ""))}</textarea></label>
              {_check("is_published", "Страница опубликована", bool(values.get("is_published")))}
              {_check("show_in_menu", "Отображать в основном меню", bool(values.get("show_in_menu")))}
              {_check("allow_indexing", "Разрешить индексацию поисковыми системами", allow_indexing)}
              <button type="submit">Сохранить страницу</button>
              <a href="/admin/pages">К списку</a>
            </form>"""
    rows = "".join(
        f'''<li><a href="/admin/pages?edit={entry["id"]}">{escape(entry["title"])}</a>
        <code>{escape(entry["path"])}</code> · {"Опубликована" if entry["is_published"] else "Черновик"}</li>'''
        for entry in pages
    )
    return page(
        "Страницы сайта",
        f"""
        {_notice(result, error)}
        <section class="card">
          <a class="button" href="/admin/pages?edit=new">Создать страницу</a>
          <ul>{rows}</ul>
          <p class="muted">Для добавления ссылки на страницу откройте <a href="/admin/footer">Подвал сайта / Footer</a>.</p>
        </section>
        {editor}
        """,
        user_email,
    )
