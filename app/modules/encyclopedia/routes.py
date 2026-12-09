from __future__ import annotations

import hmac
import re
from contextlib import closing
from email import policy
from email.parser import BytesParser
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from app.db.connection import connect
from app.modules.auth.service import require_permission, session_from_cookie
from app.modules.encyclopedia import admin, public, service
from app.modules.encyclopedia.qr import generate, permanent_url

ADMIN_ROUTE = re.compile(r"/admin/encyclopedia/(settings|styles|beers)(?:/(new|[1-9][0-9]{0,17})(?:/(preview|duplicate|delete))?)?")
BEER_ROUTE = re.compile(rf"{service.ROOT}/beer/({service.SLUG})(?:/qr\.(svg|png))?")
STYLE_ROUTE = re.compile(rf"{service.ROOT}/style/({service.SLUG})")
UPLOAD_FIELD = re.compile(r"(image|social_image|(?:gallery|pairing)_image_\d{1,5})_file")
PRIVATE = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"}


def query_for(handler) -> dict:
    return dict(parse_qsl(urlsplit(handler.path).query, keep_blank_values=True))


def public_get(handler, conn, path: str, content: dict) -> None:
    options = service.site_settings(conn)
    if match := BEER_ROUTE.fullmatch(path):
        slug, extension = match.groups()
        item = service.published_beer(conn, slug)
        if item:
            if slug != item["slug"]:
                target = service.beer_path(item["slug"])
                if extension:
                    target += "/qr." + extension
                    if query_for(handler).get("download") == "1":
                        target += "?download=1"
                handler.send_bytes(b"", status=HTTPStatus.MOVED_PERMANENTLY,
                                   headers={"Location": target, "Cache-Control": "no-cache"})
                return
            if not extension:
                category = service.by_id(conn, "styles", item["style_id"])
                handler.send_html(public.beer(content, options, item, category))
                return
            url = permanent_url(content, slug)
            if url:
                mime = "image/png" if extension == "png" else "image/svg+xml"
                headers = {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex"}
                if query_for(handler).get("download") == "1":
                    headers["Content-Disposition"] = f'attachment; filename="{slug}-qr.{extension}"'
                handler.send_bytes(generate(url, extension), mime, headers=headers)
                return
    if options["enabled"]:
        styles = service.visible_styles(conn, options)
        match = STYLE_ROUTE.fullmatch(path)
        category = next((entry for entry in styles if match and entry["slug"] == match[1]), None)
        if path == service.ROOT or category:
            items = service.beers(conn, listing=True)
            if not options["show_archive"]:
                items = [item for item in items if not item["archived"]]
            handler.send_html(public.catalog(content, options, styles, items, query_for(handler), category))
            return
    handler.send_html(public.shell(content, path, "Страница не найдена",
                                    "<h1>Страница не найдена</h1>", index=False), HTTPStatus.NOT_FOUND)


def render_admin(conn, match, email: str, content: dict, query: dict, token: str,
                 *, writable: bool, form: dict | None = None, error: str = "") -> str | None:
    kind, identifier, action = match.groups()
    if action or (kind == "settings" and identifier is not None):
        return None
    item_id = int(identifier) if identifier and identifier.isdigit() else None
    persisted = service.by_id(conn, kind, item_id) if item_id is not None and kind != "settings" else None
    if item_id is not None and persisted is None:
        return None
    submitted = admin.submitted_values(form, kind) if form is not None else None
    if kind == "settings" and identifier is None:
        title = "Настройки энциклопедии"
        body = admin.settings_form(submitted if submitted is not None else service.site_settings(conn), token)
    elif kind == "styles" and identifier is None:
        title = "Категории и стили"
        body = admin.style_list(service.styles(conn))
    elif kind == "styles":
        title = "Категория стиля"
        default = persisted or {"listed": True}
        body = admin.style_form(submitted if submitted is not None else default, token, item_id)
    elif kind == "beers" and identifier is None:
        title = "Архивные сорта" if query.get("archive") == "1" else "Все сорта пива"
        body = admin.beer_list(service.beers(conn), service.styles(conn), query, token, writable=writable)
    elif kind == "beers":
        title = "Карточка сорта"
        default = persisted or {"listed": True, "allow_indexing": True}
        body = admin.beer_form(submitted if submitted is not None else default, persisted, service.styles(conn),
                               content, token, item_id is not None and service.ever_published(conn, item_id))
    return admin.shell(email, title, body, error=error, saved=query.get("saved") == "1")


def read_form(handler) -> tuple[dict, dict]:
    size = handler.headers.get("Content-Length", "")
    if not re.fullmatch(r"[0-9]{1,9}", size) or not 1 <= int(size) <= 64 * 1024 * 1024:
        raise ValueError("Размер формы должен быть не более 64 МБ.")
    content_type = handler.headers.get_content_type()
    if content_type == "application/x-www-form-urlencoded":
        return handler.read_form(), {}
    if content_type != "multipart/form-data":
        raise ValueError("Неподдерживаемый тип формы.")
    mime = handler.headers["Content-Type"]
    body = handler.rfile.read(int(size))
    message = BytesParser(policy=policy.default).parsebytes(
        b"Content-Type: " + mime.encode("ascii") + b"\r\n\r\n" + body,
    )
    if not message.is_multipart() or message.defects:
        raise ValueError("Не удалось прочитать форму.")
    fields, files = {}, {}
    for part in message.iter_parts():
        key = part.get_param("name", header="content-disposition")
        if not key:
            continue
        data = part.get_payload(decode=True)
        filename = part.get_filename()
        if data and filename:
            if not UPLOAD_FIELD.fullmatch(key):
                raise ValueError("Неизвестное поле загрузки.")
            files[key] = {"filename": filename, "content": data}
        elif filename is None and data is not None:
            fields[key] = data.decode("utf-8")
    return fields, files


def store_uploads(handler, form: dict, files: dict, created: list[Path], kind: str) -> dict:
    result = form.copy()
    for key, upload in files.items():
        if kind != "beers" and key != "image_file":
            raise ValueError("Неизвестное поле загрузки.")
        service.validate_upload(upload)
    for key, upload in files.items():
        media_key = key.removesuffix("_file")
        result[media_key] = handler.save_uploaded_media(upload, "encyclopedia")
        result.pop(media_key + "_remove", None)
        created.append(Path("var") / result[media_key].lstrip("/"))
    return result


def admin_dispatch(handler, settings, path: str, content: dict, *, post: bool = False) -> None:
    user = handler.require_admin()
    if user is None:
        return
    with closing(connect(settings.sqlite_path)) as conn:
        admin_request(handler, conn, settings.session_secret, user, path, content, post=post)


def admin_request(handler, conn, secret: str, user, path: str, content: dict, *, post: bool) -> None:
    email = user["email"]

    def respond(title: str, message: str, status: HTTPStatus) -> None:
        handler.send_html(admin.shell(email, title, "", error=message), status, PRIVATE)

    writable = require_permission(conn, user, "content.write") and require_permission(conn, user, "content.publish")
    if not require_permission(conn, user, "content.read") or (post and not writable):
        respond("Нет доступа", "Недостаточно прав.", HTTPStatus.FORBIDDEN)
        return
    if path == service.ADMIN and not post:
        handler.redirect(service.ADMIN + "/beers")
        return
    match = ADMIN_ROUTE.fullmatch(path)
    if not match:
        respond("Страница не найдена", "Страница не найдена.", HTTPStatus.NOT_FOUND)
        return
    session = session_from_cookie(handler.headers.get("Cookie")) or ""
    token = hmac.new(secret.encode(), ("encyclopedia:" + session).encode(), "sha256").hexdigest()
    kind, identifier, action = match.groups()
    item_id = int(identifier) if identifier and identifier.isdigit() else None
    if not post:
        if action == "preview" and kind == "beers" and item_id is not None:
            item = service.by_id(conn, "beers", item_id)
            if item:
                category = service.by_id(conn, "styles", item["style_id"])
                html = public.beer(content, service.site_settings(conn), item, category, preview=True)
                handler.send_html(html, headers=PRIVATE)
                return
        html = render_admin(conn, match, email, content, query_for(handler), token, writable=writable)
        if html is not None:
            handler.send_html(html, headers=PRIVATE)
            return
        respond("Страница не найдена", "Страница не найдена.", HTTPStatus.NOT_FOUND)
        return
    valid = (
        (kind == "settings" and identifier is None and action is None)
        or (kind in ("styles", "beers") and identifier and action is None)
        or (kind, action) in (("beers", "duplicate"), ("styles", "delete")) and item_id is not None
    )
    if not valid:
        respond("Страница не найдена", "Страница не найдена.", HTTPStatus.NOT_FOUND)
        return
    form = None
    created: list[Path] = []
    committed = False
    try:
        form, files = read_form(handler)
        given = form.get("csrf", "")
        if not given.isascii() or not hmac.compare_digest(token, given):
            respond("Нет доступа", "Обновите страницу и повторно отправьте форму.", HTTPStatus.FORBIDDEN)
            return
        updated = store_uploads(handler, form, files, created, kind)
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            persisted = service.by_id(conn, kind, item_id) if item_id is not None else None
            if item_id is not None and persisted is None:
                raise ValueError("Запись не найдена.")
            if kind == "settings":
                service.save_settings(conn, updated)
            elif action == "delete":
                service.delete_style(conn, item_id)
                item_id = None
            elif action == "duplicate":
                item_id = service.duplicate_beer(conn, persisted)
            elif kind == "styles":
                item_id = service.save_style(conn, updated, item_id)
            else:
                item_id = service.save_beer(conn, updated, item_id)
        committed = True
    except ValueError as exc:
        edit_path = path.removesuffix("/delete").removesuffix("/duplicate")
        edit_match = ADMIN_ROUTE.fullmatch(edit_path)
        message = str(exc)
        if created:
            message += " Выберите новые файлы повторно."
        html = render_admin(conn, edit_match, email, content, {}, token,
                            writable=writable, form=form if not action else None, error=message)
        handler.send_html(html or admin.shell(email, "Энциклопедия пива", "", error=message),
                          HTTPStatus.BAD_REQUEST, PRIVATE)
        return
    finally:
        if not committed:
            for file in created:
                file.unlink(missing_ok=True)
    suffix = f"/{item_id}" if item_id is not None else ""
    handler.redirect(f"{service.ADMIN}/{kind}{suffix}?saved=1")
