from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from PIL import Image

ROOT = "/encyclopedia"
ADMIN = "/admin/encyclopedia"
DEFAULT_NAME = "Энциклопедия пива"
SETTINGS_KEY = "beer_encyclopedia_json"
SETTINGS_FIELDS = {
    "name": "Название раздела", "menu_label": "Название пункта основного меню",
    "heading": "Заголовок главной страницы", "intro": "Вступительное описание",
    "seo_title": "SEO Title", "seo_description": "SEO Description",
}
SETTINGS_FLAGS = {
    "enabled": "Раздел энциклопедии включён",
    "in_menu": "Отображать энциклопедию в основном меню",
    "show_archive": "Отображать архивные сорта",
}
STYLE_FIELDS = {
    "description": "Описание стиля", "seo_title": "SEO Title", "seo_description": "SEO Description",
}
BEER_FIELDS = {
    "summary": "Краткое описание", "description": "Полное описание",
    "abv": "Крепость ABV", "ibu": "Горечь IBU", "og": "Начальная плотность OG",
    "ingredients": "Состав", "hops": "Сорта хмеля", "malt": "Солод",
    "flavor": "Вкусовой профиль", "temperature": "Температура подачи",
    "extra": "Дополнительная информация", "untappd": "Ссылка на Untappd",
    "seo_title": "SEO Title", "seo_description": "SEO Description",
}
STYLE_FLAGS = {"published": "Опубликована", "listed": "Отображать в энциклопедии"}
BEER_FLAGS = {
    "published": "Карточка опубликована", "listed": "Отображать в списках энциклопедии",
    "archived": "Архивный сорт", "recommended": "Рекомендованный сорт",
    "allow_indexing": "Разрешить индексацию",
}
SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
MEDIA = re.compile(r"/media/encyclopedia-[a-f0-9]{10}\.(?:jpg|jpeg|png|webp)")
TRANSLIT = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                    "a b v g d e yo zh z i y k l m n o p r s t u f kh ts ch sh shch - y - e yu ya".split()))
ORDERS = {"manual": "По заданному порядку", "name": "По названию", "newest": "Сначала новые"}
SORTS = {
    "manual": lambda item: (item["sort_order"], item["name"].casefold(), item["id"]),
    "name": lambda item: (item["name"].casefold(), item["id"]),
    "newest": lambda item: -item["id"],
}


def beer_path(slug: str) -> str:
    return f"{ROOT}/beer/{slug}"


def style_path(slug: str) -> str:
    return f"{ROOT}/style/{slug}"


def text(form: dict, key: str) -> str:
    return str(form.get(key) or "").strip()


def fields(form: dict, labels: dict) -> dict:
    return {key: text(form, key) for key in labels}


def flags(form: dict, labels: dict) -> dict:
    return {key: form.get(key) == "1" for key in labels}


def slug_for(value: str) -> str:
    transliterated = "".join(TRANSLIT.get(char, char) for char in value.casefold())
    ascii_value = unicodedata.normalize("NFKD", transliterated).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_value).strip("-")[:80].rstrip("-")


def sort_order(value: str) -> int:
    if not value:
        return 0
    if not re.fullmatch(r"-?\d{1,9}", value):
        raise ValueError("Укажите целое число в поле порядка отображения.")
    return int(value)


def stored_settings(raw: str | None) -> dict:
    try:
        values = json.loads(raw) if raw else {}
    except (ValueError, TypeError):
        return {}
    return values if isinstance(values, dict) else {}


def menu_item(raw: str | None) -> dict | None:
    options = stored_settings(raw)
    if options.get("enabled") and options.get("in_menu"):
        return {"key": "encyclopedia", "href": ROOT, "label": options.get("menu_label") or DEFAULT_NAME}
    return None


def site_settings(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT value FROM site_content_settings WHERE key = ?", (SETTINGS_KEY,)).fetchone()
    return {
        **dict.fromkeys(SETTINGS_FIELDS, ""), **dict.fromkeys(SETTINGS_FLAGS, False),
        "name": DEFAULT_NAME, "menu_label": DEFAULT_NAME, "heading": DEFAULT_NAME,
        "show_archive": True, "category_order": "manual", "beer_order": "manual", "image": "",
        **stored_settings(row[0] if row else None),
    }


def save_settings(conn: sqlite3.Connection, form: dict) -> None:
    data = fields(form, SETTINGS_FIELDS) | flags(form, SETTINGS_FLAGS)
    for key in ("name", "menu_label", "heading"):
        data[key] = data[key] or DEFAULT_NAME
    for key in ("category_order", "beer_order"):
        value = text(form, key)
        data[key] = value if value in ORDERS else "manual"
    data["image"] = media(form, "image")
    conn.execute(
        """INSERT INTO site_content_settings (key, value) VALUES (?, ?)
           ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP""",
        (SETTINGS_KEY, json.dumps(data, ensure_ascii=False)),
    )


def unpack(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    data = dict(row)
    return json.loads(data.pop("details")) | data


def styles(conn: sqlite3.Connection) -> list[dict]:
    return [unpack(row) for row in conn.execute("SELECT * FROM encyclopedia_styles")]


def beers(conn: sqlite3.Connection, *, listing: bool = False) -> list[dict]:
    sql = """SELECT b.*, s.name AS category, s.slug AS category_slug
             FROM encyclopedia_beers b LEFT JOIN encyclopedia_styles s ON s.id = b.style_id"""
    if listing:
        sql += " WHERE b.published AND b.listed AND s.published AND s.listed"
    return [unpack(row) for row in conn.execute(sql)]


def visible_styles(conn: sqlite3.Connection, options: dict) -> list[dict]:
    return sorted(
        (style for style in styles(conn) if style["published"] and style["listed"]),
        key=SORTS[options["category_order"]],
    )


def by_id(conn: sqlite3.Connection, table: str, item_id: str | int) -> dict | None:
    return unpack(conn.execute(f"SELECT * FROM encyclopedia_{table} WHERE id = ?", (item_id,)).fetchone())


def published_beer(conn: sqlite3.Connection, slug: str) -> dict | None:
    return unpack(conn.execute(
        """SELECT b.* FROM encyclopedia_beer_urls u
           JOIN encyclopedia_beers b ON b.id = u.beer_id WHERE u.slug = ? AND b.published""",
        (slug,),
    ).fetchone())


def ever_published(conn: sqlite3.Connection, beer_id: int) -> bool:
    return conn.execute(
        "SELECT 1 FROM encyclopedia_beer_urls WHERE beer_id = ? LIMIT 1", (beer_id,),
    ).fetchone() is not None


def media(form: dict, key: str) -> str:
    value = "" if form.get(key + "_remove") == "1" else text(form, key)
    if value and (not MEDIA.fullmatch(value) or not (Path("var") / value.lstrip("/")).is_file()):
        raise ValueError("Изображение должно быть загружено через CMS.")
    return value


def validate_upload(upload: dict) -> None:
    suffix = Path(upload["filename"]).suffix.lower()
    formats = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
    if suffix not in formats or len(upload["content"]) > 8 * 1024 * 1024:
        raise ValueError("Загрузите JPG, PNG или WebP размером до 8 МБ.")
    try:
        for verify in (True, False):
            with Image.open(BytesIO(upload["content"]), formats=[formats[suffix]]) as image:
                if image.width * image.height > 25_000_000 or getattr(image, "is_animated", False):
                    raise ValueError("Изображение должно быть статическим и содержать не более 25 Мп.")
                if verify:
                    image.verify()
                else:
                    image.load()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Файл повреждён или его формат не соответствует расширению.") from exc


def untappd_url(value: str) -> str:
    if value:
        try:
            url = urlsplit(value)
            if (not re.search(r"[\s\\\x00-\x1f\x7f]", value) and url.scheme == "https"
                    and url.netloc in ("untappd.com", "www.untappd.com")
                    and re.fullmatch(r"/b/[^/]+/[0-9]+/?", url.path)):
                return value
        except ValueError:
            pass
        raise ValueError("Укажите HTTPS-ссылку на страницу сорта в Untappd.")
    return ""


def item_identity(form: dict, *, required_name: bool) -> tuple[str, str, int]:
    name = text(form, "name")
    slug = text(form, "slug") or slug_for(name)
    if required_name and not name:
        raise ValueError("Введите название.")
    if len(slug) > 80 or not re.fullmatch(SLUG, slug):
        raise ValueError("Для URL укажите до 80 строчных латинских букв, цифр и дефисов.")
    return name, slug, sort_order(text(form, "sort_order"))


def write_item(conn: sqlite3.Connection, table: str, item_id: int | None, data: dict) -> int:
    columns = ", ".join(data)
    if item_id is None:
        placeholders = ", ".join("?" for _ in data)
        return conn.execute(
            f"INSERT INTO encyclopedia_{table} ({columns}) VALUES ({placeholders})", tuple(data.values()),
        ).lastrowid
    assignments = ", ".join(f"{key} = ?" for key in data)
    conn.execute(f"UPDATE encyclopedia_{table} SET {assignments} WHERE id = ?", (*data.values(), item_id))
    return item_id


def save_style(conn: sqlite3.Connection, form: dict, item_id: int | None) -> int:
    name, slug, order = item_identity(form, required_name=True)
    if conn.execute("SELECT 1 FROM encyclopedia_styles WHERE slug = ? AND id IS NOT ?", (slug, item_id)).fetchone():
        raise ValueError("Этот URL категории уже используется.")
    details = fields(form, STYLE_FIELDS) | {"image": media(form, "image")}
    return write_item(conn, "styles", item_id, {
        "name": name, "slug": slug, "sort_order": order, "details": json.dumps(details, ensure_ascii=False),
        **flags(form, STYLE_FLAGS),
    })


def delete_style(conn: sqlite3.Connection, item_id: int) -> None:
    if conn.execute("SELECT 1 FROM encyclopedia_beers WHERE style_id = ?", (item_id,)).fetchone():
        raise ValueError("Категория содержит сорта. Сначала перенесите их в другую категорию.")
    conn.execute("DELETE FROM encyclopedia_styles WHERE id = ?", (item_id,))


def repeated(form: dict, prefix: str) -> list[dict]:
    indices = sorted({int(key.rsplit("_", 1)[1]) for key in form if re.fullmatch(prefix + r"_image_\d{1,5}", key)})
    if len(indices) > 40:
        raise ValueError("Допустимо до 40 элементов в каждом списке.")
    rows = []
    for index in indices:
        base = f"{prefix}_image_{index}"
        mapped = {"image": form.get(base), "image_remove": form.get(base + "_remove")}
        image = media(mapped, "image")
        name = text(form, f"{prefix}_name_{index}")
        description = text(form, f"{prefix}_description_{index}")
        if prefix == "pairing" and not name and (description or image):
            raise ValueError("Укажите название для каждого гастрономического сочетания.")
        if name or image:
            rows.append({"image": image, "name": name, "description": description,
                         "order": sort_order(text(form, f"{prefix}_order_{index}"))})
    return sorted(rows, key=lambda row: row["order"])


def save_beer(conn: sqlite3.Connection, form: dict, item_id: int | None) -> int:
    state = flags(form, BEER_FLAGS)
    old = by_id(conn, "beers", item_id) if item_id is not None else None
    if old and not text(form, "slug"):
        form = form | {"slug": old["slug"]}
    elif not state["published"] and not text(form, "name") and not text(form, "slug"):
        form = form | {"slug": "draft-" + uuid4().hex}
    name, slug, order = item_identity(form, required_name=state["published"])
    if old and slug != old["slug"] and ever_published(conn, item_id) and form.get("confirm_slug") != "1":
        raise ValueError("Подтвердите изменение постоянного URL.")
    if old and old["published"] and not state["published"] and form.get("confirm_unpublish") != "1":
        raise ValueError("Подтвердите снятие карточки с публикации.")
    if conn.execute("SELECT 1 FROM encyclopedia_beers WHERE slug = ? AND id IS NOT ?", (slug, item_id)).fetchone():
        raise ValueError("Этот URL уже используется другим сортом.")
    reserved = conn.execute("SELECT beer_id FROM encyclopedia_beer_urls WHERE slug = ?", (slug,)).fetchone()
    if reserved and (not old or slug != old["slug"] or reserved[0] != item_id):
        raise ValueError("Этот URL зарезервирован как ранее опубликованный адрес.")
    category = text(form, "style_id")
    style = by_id(conn, "styles", category) if category else None
    if category and not style:
        raise ValueError("Выберите существующую категорию стиля.")
    details = fields(form, BEER_FIELDS)
    details.update(image=media(form, "image"), social_image=media(form, "social_image"),
                   untappd=untappd_url(details["untappd"]),
                   gallery=repeated(form, "gallery"), pairing=repeated(form, "pairing"))
    if state["published"] and not (style and details["image"] and details["description"]):
        raise ValueError("Для публикации заполните категорию, основное изображение и полное описание.")
    item_id = write_item(conn, "beers", item_id, {
        "name": name, "slug": slug, "style_id": style["id"] if style else None,
        "exact_style": text(form, "exact_style"), "sort_order": order,
        "details": json.dumps(details, ensure_ascii=False), **state,
    })
    if state["published"]:
        conn.execute("INSERT OR IGNORE INTO encyclopedia_beer_urls (slug, beer_id) VALUES (?, ?)", (slug, item_id))
    return item_id


def duplicate_beer(conn: sqlite3.Connection, item: dict) -> int:
    details = {key: item[key] for key in (*BEER_FIELDS, "image", "social_image", "gallery", "pairing")}
    return write_item(conn, "beers", None, {
        "name": item["name"] + " (копия)", "slug": ("copy-" + uuid4().hex),
        "style_id": item["style_id"], "exact_style": item["exact_style"], "sort_order": item["sort_order"],
        "details": json.dumps(details, ensure_ascii=False), "published": False, "listed": True,
        "archived": False, "recommended": False, "allow_indexing": item["allow_indexing"],
    })


def sitemap_paths(conn: sqlite3.Connection) -> list[str]:
    options = site_settings(conn)
    paths = [
        beer_path(row["slug"]) for row in conn.execute(
            "SELECT slug FROM encyclopedia_beers WHERE published AND allow_indexing ORDER BY slug",
        )
    ]
    if options["enabled"]:
        paths += [ROOT, *(style_path(style["slug"]) for style in visible_styles(conn, options))]
    return paths
