from __future__ import annotations

import json
import re
import sqlite3
from urllib.parse import urlsplit

FOOTER_FIELDS = {
    "legal_name": "Наименование юридического лица",
    "inn": "ИНН",
    "kpp": "КПП",
    "ogrn": "ОГРН",
    "address": "Юридический адрес",
    "email": "Контактный email",
    "phone": "Телефон",
    "copyright": "Текст copyright",
    "extra_text": "Дополнительный текст",
}
FOOTER_DEFAULTS = {
    **dict.fromkeys(FOOTER_FIELDS, ""),
    "copyright": "© {year} Stamm Brewing. Все права защищены.",
    "enabled": False,
    "show_age": False,
}
# Root segments owned by existing routes or infrastructure.
RESERVED_PATHS = {
    "/admin", "/api", "/account", "/static", "/media", "/healthz",
    "/encyclopedia", "/beer", "/business", "/contacts", "/visit", "/gallery", "/history",
}
BUILTIN_LINK_PATHS = {
    "/", "/beer", "/business", "/business/catalog", "/contacts", "/visit",
    "/gallery", "/history", "/business/", "/business/catalog/", "/account",
    "/account/login", "/account/register", "/account/password-reset",
}


def footer_settings(raw: str) -> dict:
    try:
        values = json.loads(raw)
    except json.JSONDecodeError:
        values = {}
    return {**FOOTER_DEFAULTS, **(values if isinstance(values, dict) else {})}


def save_footer(conn: sqlite3.Connection, form: dict[str, str]) -> None:
    values = {key: form.get(key, "").strip() for key in FOOTER_FIELDS}
    values.update(enabled=form.get("enabled") == "1", show_age=form.get("show_age") == "1")
    with conn:
        conn.execute(
            """
            INSERT INTO site_content_settings (key, value) VALUES ('public_footer_json', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP
            """,
            (json.dumps(values, ensure_ascii=False),),
        )


def public_pages(conn: sqlite3.Connection, include_hidden: bool = False) -> list[dict]:
    where = "" if include_hidden else "WHERE is_published = 1"
    return [dict(row) for row in conn.execute(f"SELECT * FROM public_pages {where} ORDER BY id")]


def save_public_page(conn: sqlite3.Connection, form: dict[str, str]) -> None:
    title = form.get("title", "").strip()
    if not title:
        raise ValueError("Введите название страницы.")
    values = (
        title,
        form.get("body", "").strip(),
        form.get("is_published") == "1",
        form.get("show_in_menu") == "1",
        form.get("allow_indexing") == "1",
    )
    with conn:
        if page_id := form.get("id"):
            cursor = conn.execute(
                """
                UPDATE public_pages SET title = ?, body = ?, is_published = ?,
                    show_in_menu = ?, allow_indexing = ? WHERE id = ?
                """,
                (*values, page_id),
            )
            if not cursor.rowcount:
                raise ValueError("Страница не найдена.")
            return
        path = form.get("path", "").strip()
        if not re.fullmatch(r"/[a-z0-9]+(?:-[a-z0-9]+)*", path) or path in RESERVED_PATHS:
            raise ValueError("Укажите свободный URL вида /legal-info.")
        cursor = conn.execute(
            """
            INSERT INTO public_pages (path, title, body, is_published, show_in_menu, allow_indexing)
            VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(path) DO NOTHING
            """,
            (path, *values),
        )
        if not cursor.rowcount:
            raise ValueError("Этот URL уже используется.")


def link_url(value: str, site_url: str, allowed_paths: set[str]) -> str | None:
    if not value or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        return None
    try:
        url = urlsplit(value)
        host = url.hostname
        site_host = urlsplit(site_url).hostname
        url.port  # Validate the optional port.
    except ValueError:
        return None
    if value.startswith("/") and not value.startswith("//"):
        return value if url.path in allowed_paths else None
    if url.scheme not in {"http", "https"} or not host or url.username is not None:
        return None
    if host.rstrip(".").removeprefix("www.") in {
        "stammbeer.ru", (site_host or "").rstrip(".").removeprefix("www."),
    }:
        return value if (url.path or "/") in allowed_paths else None
    return value


def footer_links(conn: sqlite3.Connection) -> list[dict]:
    return [dict(row) for row in conn.execute("SELECT * FROM public_footer_links ORDER BY sort_order, id")]


def visible_footer_links(links: list[dict], pages: list[dict], site_url: str) -> list[dict]:
    published = {entry["id"]: entry["path"] for entry in pages}
    allowed_paths = BUILTIN_LINK_PATHS | set(published.values())
    result = []
    for link in links:
        if not link["is_visible"]:
            continue
        if link["page_id"] is not None:
            href = published.get(link["page_id"])
        else:
            href = link_url(link["url"], site_url, allowed_paths)
        if href:
            result.append({**link, "href": href})
    return result


def save_footer_link(conn: sqlite3.Connection, form: dict[str, str], site_url: str) -> None:
    label = form.get("label", "").strip()
    page_id = form.get("page_id") or None
    url = form.get("url", "").strip() or None
    if not label or bool(page_id) == bool(url):
        raise ValueError("Введите название и выберите страницу или укажите URL.")
    pages = public_pages(conn, include_hidden=True)
    if page_id and not any(str(entry["id"]) == page_id for entry in pages):
        raise ValueError("Страница не найдена.")
    if url and not link_url(url, site_url, BUILTIN_LINK_PATHS | {entry["path"] for entry in pages}):
        raise ValueError("Укажите адрес существующей страницы сайта либо полный URL с http:// или https://.")
    try:
        order = int(form.get("sort_order", "100"))
        if not -(2**31) <= order < 2**31:
            raise ValueError
    except ValueError:
        raise ValueError("Введите целое число в поле порядка.") from None
    values = (label, page_id, url, order, form.get("is_visible") == "1", form.get("is_social") == "1")
    with conn:
        if link_id := form.get("id"):
            cursor = conn.execute(
                """
                UPDATE public_footer_links SET label = ?, page_id = ?, url = ?, sort_order = ?,
                    is_visible = ?, is_social = ? WHERE id = ?
                """,
                (*values, link_id),
            )
            if not cursor.rowcount:
                raise ValueError("Ссылка не найдена.")
        else:
            conn.execute(
                """
                INSERT INTO public_footer_links (label, page_id, url, sort_order, is_visible, is_social)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                values,
            )
