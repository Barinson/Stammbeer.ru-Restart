from __future__ import annotations

from contextlib import closing, nullcontext
import json
import mimetypes
import os
import re
import sqlite3
import urllib.parse
import uuid
import email.utils
from datetime import timezone
from pathlib import Path
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from app.config import Settings, load_settings
from app.db.connection import connect
from app.db.migrations import run_migrations
from app.db.seed import seed_core
from app.integrations.moysklad.auto_sync import compact_auto_sync_history, start_auto_sync_worker
from app.integrations.moysklad.catalog_sync import run_manual_catalog_sync
from app.integrations.moysklad.settings_service import (
    get_settings,
    refresh_integration_references,
    save_settings,
    serialize_settings,
    test_saved_connection,
)
from app.modules.admin.content_views import footer_management_page, public_pages_management_page
from app.modules.admin.views import admin_catalog_page, b2b_orders_page, content_management_page, customer_accounts_page, dashboard, email_management_page, login_page, moysklad_settings_page, page, placeholder, profile_page
from app.modules.b2b.service import send_order_to_moysklad
from app.modules.catalog.service import admin_catalog_items, assign_product_beer_style, assign_product_container_type, beer_styles, business_min_order_amount_minor, public_catalog, publish_product, save_beer_style
from app.modules.account.service import (
    DiscountRefreshError,
    authenticate_customer,
    change_customer_password,
    create_customer_account_by_admin,
    create_customer_session,
    delete_customer_account,
    current_customer,
    customer_cookie_header,
    customer_session_from_cookie,
    destroy_customer_session,
    expired_customer_cookie_header,
    list_customer_accounts,
    list_customer_orders,
    refresh_customer_discount,
    register_customer,
    set_customer_account_status,
    utc_now_iso,
)
from app.modules.content.consent_journal import CONSENT_EVENT_PATH, positive_days, prune_events, record_event
from app.modules.content.footer import public_pages, save_footer, save_footer_link, save_public_page
from app.modules.content.service import ensure_public_content_defaults, get_public_site_content, save_public_content
from app.modules.encyclopedia import service as encyclopedia
from app.modules.encyclopedia.routes import admin_dispatch as encyclopedia_admin, public_get as encyclopedia_public
from app.modules.email.service import (
    email_logs,
    email_service_status,
    list_email_templates,
    reset_customer_password,
    save_email_settings,
    save_email_templates,
    send_email_confirmation,
    send_email_confirmation_for_customer,
    send_order_created,
    send_order_created_for_order,
    send_password_reset,
    send_password_reset_for_customer,
    send_test_email,
    test_email_connection,
    verify_customer_email,
)
from app.modules.public_views import (
    account_dashboard_page,
    account_login_page,
    account_message_page,
    account_register_page,
    business_guest_page,
    business_storefront_page,
    beer_page,
    cms_public_page,
    contacts_page,
    gallery_page,
    home_page,
    maintenance_page,
    password_reset_confirm_page,
    password_reset_request_page,
    public_placeholder_page,
)
from app.modules.auth.service import (
    authenticate,
    change_password,
    cookie_header,
    create_session,
    current_user,
    destroy_session,
    expired_cookie_header,
    require_permission,
    session_from_cookie,
)

BUSINESS_STOREFRONT_ROUTES = {"/business", "/business/catalog"}
BUSINESS_STOREFRONT_REDIRECTS = {"/business/": "/business", "/business/catalog/": "/business/catalog"}
PUBLIC_PLACEHOLDER_ROUTES = {
    "/visit": ("Посетить пивоварню", "visit"),
}
PUBLIC_CATALOG_API_ROUTE = "/api/public/business/catalog"
PUBLIC_ORDER_API_ROUTE = "/api/public/business/order"

INDEXABLE_PUBLIC_ROUTES = {
    "/": "Главная",
    "/beer": "Пиво",
    "/business": "Бизнес",
    "/contacts": "Контакты",
    "/visit": "Stammhaus",
    "/gallery": "Галерея",
}

def _site_base_url(content: dict[str, Any], settings: Settings) -> str:
    site = content.get("site") or {}
    return str(site.get("site_public_base_url") or settings.public_base_url).rstrip("/")

def robots_txt(content: dict[str, Any], settings: Settings) -> str:
    base_url = _site_base_url(content, settings)
    return "\n".join([
        "User-agent: *",
        "Allow: /",
        "Disallow: /admin",
        "Disallow: /api/",
        "Disallow: /account",
        f"Sitemap: {base_url}/sitemap.xml",
        "",
    ])

def sitemap_xml(content: dict[str, Any], settings: Settings, extra_paths: list[str] | None = None) -> str:
    base_url = _site_base_url(content, settings)
    paths = [
        *INDEXABLE_PUBLIC_ROUTES,
        *(extra_paths or []),
        *(entry["path"] for entry in content.get("pages", []) if entry["is_published"] and entry["allow_indexing"]),
    ]
    urls = "".join(
        f"  <url><loc>{base_url}{path}</loc><changefreq>weekly</changefreq><priority>{'1.0' if path == '/' else '0.8'}</priority></url>\n"
        for path in paths
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{urls}</urlset>"""


def parse_form(body: bytes) -> dict[str, Any]:
    parsed = urllib.parse.parse_qs(body.decode("utf-8"), keep_blank_values=True)
    return {key: values[-1] for key, values in parsed.items()}


class StammApp:
    def __init__(self, settings: Settings):
        self.settings = settings
        revision = os.getenv("STAMM_BUILD_REVISION", "")
        self.build_revision = revision if re.fullmatch(r"[a-f0-9]{7,40}", revision) else ""
        self.conn = connect(settings.sqlite_path)
        run_migrations(self.conn)
        seed_core(self.conn, settings.admin_email, settings.admin_password)
        ensure_public_content_defaults(self.conn)
        self.consent_retention_days = positive_days(os.getenv("COOKIE_CONSENT_LOG_RETENTION_DAYS", ""))
        with self.conn:
            prune_events(self.conn, self.consent_retention_days)
        self.auto_sync_thread = None
        if settings.env != "test":
            self.auto_sync_thread = start_auto_sync_worker(settings.sqlite_path, settings.admin_email, settings.admin_password)

    def handler_class(self):
        app = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                if app.settings.env != "test" and self.path.split("?", 1)[0] != CONSENT_EVENT_PATH:
                    super().log_message(format, *args)

            def send_html(self, html: str, status: HTTPStatus = HTTPStatus.OK, headers: dict[str, str] | None = None) -> None:
                payload = html.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                if app.build_revision:
                    self.send_header("X-Stamm-Revision", app.build_revision)
                if "Cache-Control" not in (headers or {}):
                    self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(payload)))
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(payload)

            def send_json(self, data: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
                payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def send_bytes(
                self,
                payload: bytes,
                content_type: str = "application/octet-stream",
                status: HTTPStatus = HTTPStatus.OK,
                headers: dict[str, str] | None = None,
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(payload)

            def send_media_file(self, media_path: Path) -> None:
                stat = media_path.stat()
                etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
                last_modified = email.utils.formatdate(stat.st_mtime, usegmt=True)
                cache_headers = {
                    "Cache-Control": "public, max-age=31536000, immutable",
                    "ETag": etag,
                    "Last-Modified": last_modified,
                }
                if_none_match = self.headers.get("If-None-Match", "")
                etags = {item.strip() for item in if_none_match.split(",") if item.strip()}
                if etag in etags or "*" in etags:
                    self.send_response(HTTPStatus.NOT_MODIFIED)
                    for key, value in cache_headers.items():
                        self.send_header(key, value)
                    self.end_headers()
                    return
                if_modified_since = self.headers.get("If-Modified-Since")
                if if_modified_since:
                    try:
                        modified_since = email.utils.parsedate_to_datetime(if_modified_since)
                        if modified_since.tzinfo is None:
                            modified_since = modified_since.replace(tzinfo=timezone.utc)
                        if int(modified_since.timestamp()) >= int(stat.st_mtime):
                            self.send_response(HTTPStatus.NOT_MODIFIED)
                            for key, value in cache_headers.items():
                                self.send_header(key, value)
                            self.end_headers()
                            return
                    except (TypeError, ValueError, OverflowError):
                        pass
                self.send_bytes(
                    media_path.read_bytes(),
                    mimetypes.guess_type(str(media_path))[0] or "application/octet-stream",
                    headers=cache_headers,
                )

            def favicon_media_path(self) -> Path | None:
                site = (get_public_site_content(app.conn).get("site") or {})
                favicon_url = str(site.get("site_favicon_url") or "").strip()
                if not favicon_url.startswith("/media/"):
                    return None
                media_root = Path("var/media").resolve()
                media_path = (Path("var/media") / favicon_url.removeprefix("/media/")).resolve()
                if media_path.exists() and media_path.is_file() and media_path.is_relative_to(media_root):
                    return media_path
                return None

            def redirect(self, location: str, headers: dict[str, str] | None = None) -> None:
                self.send_response(HTTPStatus.SEE_OTHER)
                self.send_header("Location", location)
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()

            def read_form(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0"))
                return parse_form(self.rfile.read(length))

            def read_json(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0:
                    return {}
                try:
                    payload = json.loads(self.rfile.read(length).decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    return {}
                return payload if isinstance(payload, dict) else {}

            def read_multipart_form(self) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
                content_type = self.headers.get("Content-Type", "")
                marker = "boundary="
                if marker not in content_type:
                    return self.read_form(), {}
                boundary = content_type.split(marker, 1)[1].strip().strip('"').encode("utf-8")
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                fields: dict[str, Any] = {}
                files: dict[str, dict[str, Any]] = {}
                for raw_part in body.split(b"--" + boundary):
                    raw_part = raw_part.strip(b"\r\n")
                    if not raw_part or raw_part == b"--" or b"\r\n\r\n" not in raw_part:
                        continue
                    header_bytes, value = raw_part.split(b"\r\n\r\n", 1)
                    headers = header_bytes.decode("utf-8", "ignore")
                    disposition = next((line for line in headers.split("\r\n") if line.lower().startswith("content-disposition")), "")
                    if 'name="' not in disposition:
                        continue
                    name = disposition.split('name="', 1)[1].split('"', 1)[0]
                    value = value.rstrip(b"\r\n")
                    if 'filename="' in disposition:
                        filename = disposition.split('filename="', 1)[1].split('"', 1)[0]
                        if filename and value:
                            files[name] = {"filename": filename, "content": value, "content_type": "application/octet-stream"}
                    else:
                        fields[name] = value.decode("utf-8", "ignore")
                return fields, files

            def save_uploaded_media(self, upload: dict[str, Any], prefix: str) -> str:
                media_dir = Path("var/media")
                media_dir.mkdir(parents=True, exist_ok=True)
                original = Path(str(upload["filename"])).name.replace(" ", "-")
                suffix = Path(original).suffix.lower() or ".bin"
                safe_name = f"{prefix}-{uuid.uuid4().hex[:10]}{suffix}"
                target = media_dir / safe_name
                target.write_bytes(upload["content"])
                return "/media/" + safe_name

            def admin_user(self) -> sqlite3.Row | None:
                return current_user(app.conn, self.headers.get("Cookie"))

            def require_admin(self) -> sqlite3.Row | None:
                user = self.admin_user()
                if user is None:
                    self.redirect("/admin/login")
                return user

            def public_content(self, *, shared_connection: bool = False) -> dict[str, Any]:
                # Page reads use their own connection. Legacy Business API handlers keep using
                # their existing connection for the maintenance check and the API transaction.
                connection = nullcontext(app.conn) if shared_connection else closing(connect(app.settings.sqlite_path))
                with connection as conn:
                    content = get_public_site_content(conn, initialize_defaults=shared_connection)
                    if current_customer(conn, self.headers.get("Cookie")) is not None:
                        content["viewer"] = {"is_customer": True}
                if item := encyclopedia.menu_item(content["site"].get(encyclopedia.SETTINGS_KEY)):
                    content["menu"].append(item)
                return content

            def maintenance_is_enabled(self, content: dict[str, Any]) -> bool:
                site = content.get("site") or {}
                return str(site.get("maintenance_enabled") or "0").strip().lower() not in {"0", "false", "off", "no", ""}

            def do_GET(self) -> None:  # noqa: N802
                path = urllib.parse.urlparse(self.path).path
                if path == "/healthz":
                    self.send_json({"ok": True, "app": app.settings.app_name})
                    return
                if path == "/robots.txt":
                    self.send_bytes(robots_txt(get_public_site_content(app.conn), app.settings).encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if path == "/sitemap.xml":
                    with closing(connect(app.settings.sqlite_path)) as conn:
                        xml = sitemap_xml(get_public_site_content(conn, initialize_defaults=False), app.settings, encyclopedia.sitemap_paths(conn))
                    self.send_bytes(xml.encode("utf-8"), "application/xml; charset=utf-8")
                    return
                if path in {"/favicon.ico", "/favicon.png", "/favicon.svg"}:
                    favicon_path = self.favicon_media_path()
                    if favicon_path is not None:
                        self.send_media_file(favicon_path)
                    else:
                        self.send_html(page("404", "<main class='login'><div class='card'>Favicon не найден.</div></main>"), HTTPStatus.NOT_FOUND)
                    return
                if path == "/static/cookie-consent.js":
                    script = Path(__file__).resolve().parent / "static" / "cookie-consent.js"
                    self.send_bytes(script.read_bytes(), "text/javascript; charset=utf-8", headers={"Cache-Control": "no-cache"})
                    return
                if path.startswith(("/media/", "/static/fonts/")):
                    if path.startswith("/media/"):
                        asset_root = Path("var/media").resolve()
                        asset_name = path.removeprefix("/media/")
                    else:
                        asset_root = Path(__file__).resolve().parent / "static" / "fonts"
                        asset_name = path.removeprefix("/static/fonts/")
                    asset_path = (asset_root / asset_name).resolve()
                    if asset_path.is_relative_to(asset_root) and asset_path.is_file():
                        self.send_media_file(asset_path)
                    else:
                        self.send_html(page("404", "<main class='login'><div class='card'>Файл не найден.</div></main>"), HTTPStatus.NOT_FOUND)
                    return
                public_content = self.public_content(shared_connection=path == PUBLIC_CATALOG_API_ROUTE)
                if not path.startswith("/admin") and self.maintenance_is_enabled(public_content):
                    self.send_html(maintenance_page(public_content), HTTPStatus.SERVICE_UNAVAILABLE)
                    return
                if path == encyclopedia.ROOT or path.startswith(encyclopedia.ROOT + "/"):
                    with closing(connect(app.settings.sqlite_path)) as conn:
                        encyclopedia_public(self, conn, path, public_content)
                    return
                if path == encyclopedia.ADMIN or path.startswith(encyclopedia.ADMIN + "/"):
                    encyclopedia_admin(self, app.settings, path, public_content)
                    return
                if path == "/":
                    self.send_html(home_page(public_content))
                    return
                if path == "/contacts":
                    self.send_html(contacts_page(public_content))
                    return
                if path == "/beer":
                    self.send_html(beer_page(public_content))
                    return
                if path == "/gallery":
                    self.send_html(gallery_page(public_content))
                    return
                if path == "/history":
                    self.redirect("/gallery")
                    return
                if path in PUBLIC_PLACEHOLDER_ROUTES:
                    title, active = PUBLIC_PLACEHOLDER_ROUTES[path]
                    self.send_html(public_placeholder_page(title, active, public_content))
                    return
                if path in BUSINESS_STOREFRONT_REDIRECTS:
                    self.redirect(BUSINESS_STOREFRONT_REDIRECTS[path])
                    return
                if path in BUSINESS_STOREFRONT_ROUTES:
                    customer = current_customer(app.conn, self.headers.get("Cookie"))
                    content = self.public_content()
                    if customer is None:
                        self.send_html(business_guest_page(content))
                        return
                    refresh_customer_discount(app.conn, customer)
                    content["viewer"] = {"is_customer": True}
                    self.send_html(business_storefront_page(content))
                    return
                if path == PUBLIC_CATALOG_API_ROUTE:
                    query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                    customer = current_customer(app.conn, self.headers.get("Cookie"))
                    if customer is None:
                        self.send_json({"ok": False, "error": "Чтобы стать нашим партнёром, напишите на marketing@stammbeer.ru"}, HTTPStatus.UNAUTHORIZED)
                        return
                    customer = refresh_customer_discount(app.conn, customer)
                    content = get_public_site_content(app.conn)
                    minimum_order_minor = business_min_order_amount_minor((content.get("business") or {}).get("business_min_order_amount_minor"))
                    catalog = public_catalog(
                        app.conn,
                        query.get("containerType", [None])[0],
                        customer["discount_percent"],
                        customer["price_type_href"],
                        customer["price_type_id"],
                        customer["price_type_name"],
                        minimum_order_minor,
                    )
                    self.send_json(catalog)
                    return
                if path == "/account/register":
                    self.send_html(account_register_page(public_content))
                    return
                if path == "/account/login":
                    self.send_html(account_login_page(public_content))
                    return
                if path == "/account/verify-email":
                    query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                    ok = verify_customer_email(app.conn, query.get("token", [""])[0])
                    self.send_html(
                        account_message_page(
                            "E-mail подтверждён" if ok else "Ссылка недействительна",
                            "Спасибо, e-mail личного кабинета подтверждён." if ok else "Ссылка подтверждения недействительна или устарела.",
                            public_content,
                            is_error=not ok,
                        ),
                        HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST,
                    )
                    return
                if path == "/account/password-reset":
                    self.send_html(password_reset_request_page(public_content))
                    return
                if path == "/account/password-reset/confirm":
                    query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                    self.send_html(password_reset_confirm_page(query.get("token", [""])[0], public_content))
                    return
                if path == "/account":
                    query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                    customer = current_customer(app.conn, self.headers.get("Cookie"))
                    if customer is None:
                        self.redirect("/account/login")
                        return
                    customer = refresh_customer_discount(app.conn, customer)
                    self.send_html(
                        account_dashboard_page(
                            customer,
                            {**public_content, "viewer": {"is_customer": True}},
                            list_customer_orders(app.conn, customer["id"]),
                            password_result=query.get("password_result", [None])[0],
                            password_error=query.get("password_error", [None])[0],
                        )
                    )
                    return
                if path == "/admin/login":
                    self.send_html(login_page())
                    return
                if path == "/admin/logout":
                    destroy_session(app.conn, session_from_cookie(self.headers.get("Cookie")))
                    self.redirect("/admin/login", {"Set-Cookie": expired_cookie_header()})
                    return
                if path.startswith("/admin"):
                    user = self.require_admin()
                    if user is None:
                        return
                    if path == "/admin":
                        stats = admin_stats(app.conn)
                        self.send_html(dashboard(user["email"], stats))
                        return
                    if path == "/admin/catalog":
                        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                        self.send_html(admin_catalog_page(user["email"], admin_catalog_items(app.conn), beer_styles(app.conn), result=query.get("result", [None])[0], error=query.get("error", [None])[0]))
                        return
                    if path == "/admin/moysklad":
                        if not require_permission(app.conn, user, "moysklad.read"):
                            self.send_html(page("Нет доступа", "<div class='card'>Недостаточно прав.</div>", user["email"]), HTTPStatus.FORBIDDEN)
                            return
                        settings = serialize_settings(get_settings(app.conn))
                        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                        self.send_html(moysklad_settings_page(user["email"], settings, result=query.get("result", [None])[0], error=query.get("error", [None])[0], auto_history=compact_auto_sync_history(app.conn)))
                        return
                    if path == "/admin/b2b-orders":
                        self.send_html(b2b_orders_page(user["email"], admin_b2b_orders(app.conn)))
                        return
                    if path in {"/admin/footer", "/admin/pages"}:
                        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                        result = query.get("result", [None])[0]
                        if path == "/admin/footer":
                            self.send_html(footer_management_page(user["email"], get_public_site_content(app.conn, include_hidden=True), result=result))
                        else:
                            self.send_html(public_pages_management_page(user["email"], public_pages(app.conn, include_hidden=True), edit=query.get("edit", [""])[0], result=result))
                        return
                    if path == "/admin/content":
                        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                        self.send_html(content_management_page(user["email"], get_public_site_content(app.conn, include_hidden=True), result=query.get("result", [None])[0], error=query.get("error", [None])[0]))
                        return
                    if path == "/admin/users":
                        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                        search_query = query.get("q", [""])[0]
                        self.send_html(
                            customer_accounts_page(
                                user["email"],
                                list_customer_accounts(app.conn, search_query),
                                query=search_query,
                                result=query.get("result", [None])[0],
                                error=query.get("error", [None])[0],
                            )
                        )
                        return
                    if path == "/admin/email":
                        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                        filters = {
                            "q": query.get("q", [""])[0],
                            "type": query.get("type", [""])[0],
                            "status": query.get("status", [""])[0],
                        }
                        self.send_html(
                            email_management_page(
                                user["email"],
                                email_service_status(app.conn, app.settings),
                                list_email_templates(app.conn),
                                email_logs(app.conn, filters["q"], filters["type"], filters["status"]),
                                filters=filters,
                                result=query.get("result", [None])[0],
                                error=query.get("error", [None])[0],
                            )
                        )
                        return
                    if path == "/admin/profile":
                        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                        self.send_html(profile_page(user["email"], result=query.get("result", [None])[0], error=query.get("error", [None])[0]))
                        return
                entry = next((entry for entry in public_content["pages"] if entry["path"] == path), None)
                if entry is not None:
                    self.send_html(cms_public_page(entry, public_content), headers={"Cache-Control": "no-store"})
                    return
                self.send_html(page("404", "<main class='login'><div class='card'>Страница не найдена.</div></main>"), HTTPStatus.NOT_FOUND)

            def record_cookie_consent(self) -> None:
                scheme = self.headers.get("X-Forwarded-Proto", "http")
                host = self.headers.get("Host")
                origin = self.headers.get("Origin")
                fetch_site = self.headers.get("Sec-Fetch-Site")
                if (scheme not in {"http", "https"} or not host or origin != f"{scheme}://{host}"
                        or fetch_site not in {None, "same-origin"}):
                    self.send_json({"ok": False}, HTTPStatus.FORBIDDEN)
                    return
                size = self.headers.get("Content-Length", "")
                if not re.fullmatch(r"[0-9]{1,4}", size) or not 1 <= int(size) <= 1024:
                    self.send_json({"ok": False}, HTTPStatus.BAD_REQUEST)
                    return
                if self.headers.get_content_type() != "application/json":
                    self.send_json({"ok": False}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
                    return
                data = self.read_json()
                try:
                    with closing(connect(app.settings.sqlite_path)) as conn:
                        status = record_event(conn, data, app.consent_retention_days)
                except sqlite3.Error:
                    self.send_json({"ok": False}, HTTPStatus.SERVICE_UNAVAILABLE)
                    return
                self.send_json({"eventId": data["eventId"]} if status < 300 else {"ok": False}, HTTPStatus(status))

            def do_POST(self) -> None:  # noqa: N802
                path = urllib.parse.urlparse(self.path).path
                if path == encyclopedia.ADMIN or path.startswith(encyclopedia.ADMIN + "/"):
                    encyclopedia_admin(self, app.settings, path, self.public_content(), post=True)
                    return
                if path == CONSENT_EVENT_PATH:
                    self.record_cookie_consent()
                    return
                if path == "/account/logout":
                    destroy_customer_session(app.conn, customer_session_from_cookie(self.headers.get("Cookie")))
                    self.redirect("/account/login", {"Set-Cookie": expired_customer_cookie_header()})
                    return
                if not path.startswith("/admin"):
                    content = self.public_content(shared_connection=path == PUBLIC_ORDER_API_ROUTE)
                    if self.maintenance_is_enabled(content):
                        self.send_html(maintenance_page(content), HTTPStatus.SERVICE_UNAVAILABLE)
                        return
                if path == PUBLIC_ORDER_API_ROUTE:
                    payload = self.read_json()
                    requested_items = payload.get("items") if isinstance(payload.get("items"), list) else []
                    order_comment = str(payload.get("comment") or "").strip()[:1000]
                    customer = current_customer(app.conn, self.headers.get("Cookie"))
                    if customer is None:
                        self.send_json({"ok": False, "error": "Для оформления B2B-заказа войдите в личный кабинет."}, HTTPStatus.UNAUTHORIZED)
                        return
                    if customer is not None:
                        customer = refresh_customer_discount(app.conn, customer)
                    content = get_public_site_content(app.conn)
                    minimum_order_minor = business_min_order_amount_minor((content.get("business") or {}).get("business_min_order_amount_minor"))
                    catalog = public_catalog(
                        app.conn,
                        None,
                        customer["discount_percent"],
                        customer["price_type_href"],
                        customer["price_type_id"],
                        customer["price_type_name"],
                        minimum_order_minor,
                    )
                    catalog_by_id = {str(item["productId"]): item for item in catalog["items"]}
                    order_items: list[dict[str, Any]] = []
                    total_minor = 0
                    for requested in requested_items:
                        if not isinstance(requested, dict):
                            continue
                        item = catalog_by_id.get(str(requested.get("productId")))
                        if item is None:
                            continue
                        try:
                            quantity = int(requested.get("quantity") or 0)
                        except (TypeError, ValueError):
                            quantity = 0
                        if quantity <= 0:
                            continue
                        step = int((item.get("orderRules") or {}).get("step") or 1)
                        if item.get("containerType") == "can" and quantity % 12 != 0:
                            self.send_json({"ok": False, "error": "Банки можно заказать только коробками по 12 штук."}, HTTPStatus.BAD_REQUEST)
                            return
                        if step > 1 and quantity % step != 0:
                            self.send_json({"ok": False, "error": f"Количество для «{item['name']}» должно быть кратно {step}."}, HTTPStatus.BAD_REQUEST)
                            return
                        try:
                            max_quantity = max(0, int(float((item.get("orderRules") or {}).get("maxQuantity") or (item.get("availability") or {}).get("quantity") or 0)))
                        except (TypeError, ValueError):
                            max_quantity = 0
                        if max_quantity <= 0 or quantity > max_quantity:
                            self.send_json(
                                {
                                    "ok": False,
                                    "error": f"Нельзя заказать больше доступного количества для «{item['name']}».",
                                    "availableQuantity": max_quantity,
                                },
                                HTTPStatus.BAD_REQUEST,
                            )
                            return
                        amount_minor = int((item.get("price") or {}).get("amountMinor") or 0)
                        line_total_minor = amount_minor * quantity
                        total_minor += line_total_minor
                        order_items.append({"item": item, "quantity": quantity, "lineTotalMinor": line_total_minor})
                    if not order_items:
                        self.send_json({"ok": False, "error": "Добавьте товары в корзину."}, HTTPStatus.BAD_REQUEST)
                        return
                    if total_minor < minimum_order_minor:
                        self.send_json(
                            {
                                "ok": False,
                                "error": f"Минимальная сумма заказа — {minimum_order_minor / 100:,.0f} ₽.".replace(",", " "),
                                "minimumOrder": catalog["meta"]["minimumOrder"],
                                "totalMinor": total_minor,
                            },
                            HTTPStatus.BAD_REQUEST,
                        )
                        return
                    order_number = "B2B-" + uuid.uuid4().hex[:10].upper()
                    customer_email = str(customer["email"])
                    company_name = str(customer["counterparty_name"])
                    inn = str(customer["inn"])
                    source = {
                        "customerPriceType": catalog["meta"]["customerPriceType"],
                        "customerDiscountPercent": catalog["meta"]["customerDiscountPercent"],
                        "minimumOrder": catalog["meta"]["minimumOrder"],
                    }
                    cursor = app.conn.execute(
                        """
                        INSERT INTO b2b_orders (
                            number, status, contact_name, company_name, inn, email, phone, city,
                            comment, total_minor, currency, source_json, customer_account_id, counterparty_href
                        ) VALUES (?, 'pending_moysklad', ?, ?, ?, ?, ?, ?, ?, ?, 'RUB', ?, ?, ?)
                        """,
                        (
                            order_number,
                            customer_email,
                            company_name,
                            inn,
                            customer_email,
                            "—",
                            "—",
                            order_comment,
                            total_minor,
                            json.dumps(source, ensure_ascii=False),
                            customer["id"],
                            customer["counterparty_href"],
                        ),
                    )
                    order_id = cursor.lastrowid
                    for entry in order_items:
                        item = entry["item"]
                        price = item.get("price") or {}
                        product_snapshot = {
                            "productId": item["productId"],
                            "name": item["name"],
                            "containerType": item["containerType"],
                            "appliedPriceType": catalog["meta"]["customerPriceType"],
                            "price": {
                                "amountMinor": price.get("amountMinor"),
                                "baseAmountMinor": price.get("baseAmountMinor"),
                                "pricingSource": price.get("pricingSource"),
                                "priceTypeName": price.get("priceTypeName"),
                            },
                        }
                        app.conn.execute(
                            """
                            INSERT INTO b2b_order_items (
                                order_id, product_id, variant_id, quantity, price_minor, line_total_minor,
                                product_snapshot_json, availability_snapshot_json
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                order_id,
                                item["productId"],
                                item.get("variantId"),
                                entry["quantity"],
                                price.get("amountMinor"),
                                entry["lineTotalMinor"],
                                json.dumps(product_snapshot, ensure_ascii=False),
                                json.dumps(item.get("availability") or {}, ensure_ascii=False),
                            ),
                        )
                    app.conn.commit()
                    try:
                        export_result = send_order_to_moysklad(app.conn, order_number, customer, order_items, order_comment)
                    except Exception as exc:
                        source["moyskladError"] = str(exc)
                        app.conn.execute(
                            """
                            UPDATE b2b_orders
                            SET status = 'moysklad_error', external_status = 'error', error_message = ?,
                                source_json = ?, updated_at = CURRENT_TIMESTAMP
                            WHERE id = ?
                            """,
                            (str(exc), json.dumps(source, ensure_ascii=False), order_id),
                        )
                        app.conn.commit()
                        self.send_json({"ok": False, "error": str(exc), "orderNumber": order_number}, HTTPStatus.BAD_GATEWAY)
                        return
                    source["moysklad"] = {
                        "store": export_result["store"],
                        "organization": export_result["organization"],
                        "payload": export_result["payload"],
                        "response": export_result["response"],
                    }
                    app.conn.execute(
                        """
                        UPDATE b2b_orders
                        SET status = 'sent_to_moysklad', external_status = 'created',
                            external_order_id = ?, external_order_href = ?, source_json = ?,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = ?
                        """,
                        (
                            export_result["externalOrderId"],
                            export_result["externalOrderHref"],
                            json.dumps(source, ensure_ascii=False),
                            order_id,
                        ),
                    )
                    app.conn.commit()
                    send_order_created(
                        app.conn,
                        app.settings,
                        customer,
                        order_number,
                        utc_now_iso(),
                        order_items,
                        total_minor,
                        order_comment,
                        export_result.get("externalOrderName"),
                    )
                    self.send_json(
                        {
                            "ok": True,
                            "orderNumber": order_number,
                            "totalMinor": total_minor,
                            "externalOrderId": export_result["externalOrderId"],
                            "externalOrderHref": export_result["externalOrderHref"],
                        }
                    )
                    return
                if path == "/account/register":
                    form = self.read_form()
                    result = register_customer(
                        app.conn,
                        form.get("inn", ""),
                        form.get("email", ""),
                        form.get("password", ""),
                        form.get("password_confirm", ""),
                    )
                    if not result.ok or result.account is None:
                        self.send_html(
                            account_register_page(
                                get_public_site_content(app.conn),
                                error=result.message,
                                values={"inn": form.get("inn", ""), "email": form.get("email", "")},
                            ),
                            HTTPStatus.BAD_REQUEST,
                        )
                        return
                    send_email_confirmation(app.conn, app.settings, result.account)
                    session_id = create_customer_session(app.conn, result.account["id"])
                    self.redirect("/account", {"Set-Cookie": customer_cookie_header(session_id)})
                    return
                if path == "/account/login":
                    form = self.read_form()
                    try:
                        customer = authenticate_customer(app.conn, form.get("email", ""), form.get("password", ""))
                    except DiscountRefreshError:
                        self.send_html(
                            account_login_page(
                                get_public_site_content(app.conn),
                                error="Не удалось обновить персональную скидку из МойСклад. Попробуйте войти позже.",
                                values={"email": form.get("email", "")},
                            ),
                            HTTPStatus.SERVICE_UNAVAILABLE,
                        )
                        return
                    if customer is None:
                        self.send_html(
                            account_login_page(
                                get_public_site_content(app.conn),
                                error="Неверный e-mail или пароль.",
                                values={"email": form.get("email", "")},
                            ),
                            HTTPStatus.UNAUTHORIZED,
                        )
                        return
                    session_id = create_customer_session(app.conn, customer["id"])
                    self.redirect("/account", {"Set-Cookie": customer_cookie_header(session_id)})
                    return
                if path == "/account/password-reset":
                    form = self.read_form()
                    send_password_reset(app.conn, app.settings, form.get("email", ""))
                    self.send_html(
                        password_reset_request_page(
                            get_public_site_content(app.conn),
                            message="Если аккаунт существует, на e-mail отправлена одноразовая ссылка для сброса пароля.",
                            values={"email": form.get("email", "")},
                        )
                    )
                    return
                if path == "/account/password-reset/confirm":
                    form = self.read_form()
                    ok, message = reset_customer_password(
                        app.conn,
                        form.get("token", ""),
                        form.get("password", ""),
                        form.get("password_confirm", ""),
                    )
                    if not ok:
                        self.send_html(
                            password_reset_confirm_page(form.get("token", ""), get_public_site_content(app.conn), error=message),
                            HTTPStatus.BAD_REQUEST,
                        )
                        return
                    self.send_html(account_message_page("Пароль обновлён", message, get_public_site_content(app.conn)))
                    return
                if path == "/account/password":
                    customer = current_customer(app.conn, self.headers.get("Cookie"))
                    if customer is None:
                        self.redirect("/account/login")
                        return
                    form = self.read_form()
                    ok, message = change_customer_password(
                        app.conn,
                        customer["id"],
                        form.get("current_password", ""),
                        form.get("new_password", ""),
                        form.get("new_password_confirm", ""),
                    )
                    target = "password_result" if ok else "password_error"
                    self.redirect(f"/account?{target}=" + urllib.parse.quote(message))
                    return
                if path == "/admin/login":
                    form = self.read_form()
                    user = authenticate(app.conn, form.get("email", ""), form.get("password", ""))
                    if user is None:
                        self.send_html(login_page("Неверный email или пароль"), HTTPStatus.UNAUTHORIZED)
                        return
                    session_id = create_session(app.conn, user["id"])
                    self.redirect("/admin", {"Set-Cookie": cookie_header(session_id)})
                    return
                if path in {"/admin/moysklad/save", "/admin/moysklad/test", "/admin/moysklad/sync-products"}:
                    user = self.require_admin()
                    if user is None:
                        return
                    permission = "moysklad.write_settings"
                    if not require_permission(app.conn, user, permission):
                        self.send_html(page("Нет доступа", "<div class='card'>Недостаточно прав.</div>", user["email"]), HTTPStatus.FORBIDDEN)
                        return
                    form = self.read_form()
                    data = {
                        "api_base_url": form.get("api_base_url"),
                        "token": form.get("token"),
                        "store_href": form.get("store_href"),
                        "source_product_folder_href": form.get("source_product_folder_href"),
                        "include_child_folders": "include_child_folders" in form,
                        "full_sync_interval_minutes": form.get("full_sync_interval_minutes"),
                        "stock_sync_interval_minutes": form.get("stock_sync_interval_minutes"),
                        "is_enabled": "is_enabled" in form,
                    }
                    save_settings(app.conn, data, user["id"])
                    if path == "/admin/moysklad/test":
                        result = test_saved_connection(app.conn)
                        if result.ok:
                            try:
                                counts = refresh_integration_references(app.conn)
                                message = f"{result.message}. Загружено складов: {counts['stores']}, папок: {counts['folders']}"
                                self.redirect("/admin/moysklad?result=" + urllib.parse.quote(message))
                            except Exception as exc:
                                message = f"{result.message}, но не удалось загрузить склады/папки: {exc}"
                                self.redirect("/admin/moysklad?error=" + urllib.parse.quote(message))
                        else:
                            self.redirect("/admin/moysklad?error=" + urllib.parse.quote(result.message))
                        return
                    if path == "/admin/moysklad/sync-products":
                        try:
                            result = run_manual_catalog_sync(app.conn, user["id"])
                            stats = result["stats"]
                            message = f"Sync завершён: найдено {stats['found']}, создано {stats['created']}, обновлено {stats['updated']}"
                            self.redirect("/admin/moysklad?result=" + urllib.parse.quote(message))
                        except Exception as exc:
                            self.redirect("/admin/moysklad?error=" + urllib.parse.quote(str(exc)))
                        return
                    self.redirect("/admin/moysklad?result=" + urllib.parse.quote("Настройки сохранены"))
                    return
                if path in {
                    "/admin/email/settings",
                    "/admin/email/test-connection",
                    "/admin/email/send-test",
                    "/admin/email/templates",
                    "/admin/email/manual-confirmation",
                    "/admin/email/manual-reset",
                    "/admin/email/manual-order-created",
                }:
                    user = self.require_admin()
                    if user is None:
                        return
                    try:
                        if path == "/admin/email/templates":
                            form, files = self.read_multipart_form()
                            for field, upload in files.items():
                                if field.startswith("image_file_"):
                                    message_type = field.removeprefix("image_file_")
                                    form[f"image_url_{message_type}"] = self.save_uploaded_media(upload, f"email-{message_type.replace('_', '-')}")
                                if field.startswith("background_image_file_"):
                                    message_type = field.removeprefix("background_image_file_")
                                    form[f"background_image_url_{message_type}"] = self.save_uploaded_media(upload, f"email-bg-{message_type.replace('_', '-')}")
                            save_email_templates(app.conn, form)
                            self.redirect("/admin/email?result=" + urllib.parse.quote("Типы писем сохранены."))
                            return
                        form = self.read_form()
                        if path == "/admin/email/settings":
                            save_email_settings(app.conn, form)
                            self.redirect("/admin/email?result=" + urllib.parse.quote("Настройки почты сохранены."))
                            return
                        if path == "/admin/email/test-connection":
                            result = test_email_connection(app.conn, app.settings)
                            target = "result" if result.ok else "error"
                            message = result.message + ((": " + result.details) if result.details else "")
                            self.redirect(f"/admin/email?{target}=" + urllib.parse.quote(message))
                            return
                        if path == "/admin/email/send-test":
                            result = send_test_email(app.conn, app.settings, form.get("to_email", ""), form.get("message_type", "test"))
                            target = "result" if result.ok else "error"
                            self.redirect(f"/admin/email?{target}=" + urllib.parse.quote(result.message))
                            return
                        if path == "/admin/email/manual-confirmation":
                            result = send_email_confirmation_for_customer(app.conn, app.settings, form.get("customer_ref", ""))
                            target = "result" if result.ok else "error"
                            self.redirect(f"/admin/email?{target}=" + urllib.parse.quote(result.message))
                            return
                        if path == "/admin/email/manual-reset":
                            result = send_password_reset_for_customer(app.conn, app.settings, form.get("customer_ref", ""))
                            target = "result" if result.ok else "error"
                            self.redirect(f"/admin/email?{target}=" + urllib.parse.quote(result.message))
                            return
                        if path == "/admin/email/manual-order-created":
                            result = send_order_created_for_order(app.conn, app.settings, int(form.get("order_id") or 0))
                            target = "result" if result.ok else "error"
                            self.redirect(f"/admin/email?{target}=" + urllib.parse.quote(result.message))
                            return
                    except Exception as exc:
                        self.redirect("/admin/email?error=" + urllib.parse.quote(str(exc)))
                        return
                if path == "/admin/users/create":
                    user = self.require_admin()
                    if user is None:
                        return
                    form = self.read_form()
                    result = create_customer_account_by_admin(app.conn, form.get("inn", ""), form.get("email", ""), form.get("temporary_password", ""))
                    target = "result" if result.ok else "error"
                    self.redirect(f"/admin/users?{target}=" + urllib.parse.quote(result.message))
                    return
                if path in {"/admin/users/status", "/admin/users/delete", "/admin/users/reset-password"}:
                    user = self.require_admin()
                    if user is None:
                        return
                    form = self.read_form()
                    try:
                        account_id = int(form.get("account_id") or 0)
                    except (TypeError, ValueError):
                        self.redirect("/admin/users?error=" + urllib.parse.quote("Некорректный пользователь."))
                        return
                    account = app.conn.execute("SELECT * FROM customer_accounts WHERE id = ?", (account_id,)).fetchone()
                    if account is None:
                        self.redirect("/admin/users?error=" + urllib.parse.quote("Пользователь не найден."))
                        return
                    if path == "/admin/users/status":
                        try:
                            status = form.get("status", "")
                            set_customer_account_status(app.conn, account_id, status)
                            message = "Пользователь активирован." if status == "active" else "Пользователь приостановлен."
                            self.redirect("/admin/users?result=" + urllib.parse.quote(message))
                        except Exception as exc:
                            self.redirect("/admin/users?error=" + urllib.parse.quote(str(exc)))
                        return
                    if path == "/admin/users/delete":
                        if form.get("confirm") != "yes":
                            self.redirect("/admin/users?error=" + urllib.parse.quote("Удаление требует подтверждения."))
                            return
                        delete_customer_account(app.conn, account_id)
                        self.redirect("/admin/users?result=" + urllib.parse.quote("Пользователь полностью удалён. Его e-mail и ИНН снова доступны для создания аккаунта."))
                        return
                    if path == "/admin/users/reset-password":
                        if account["status"] != "active":
                            self.redirect("/admin/users?error=" + urllib.parse.quote("Ссылку сброса можно отправить только активному пользователю."))
                            return
                        send_password_reset(app.conn, app.settings, account["email"])
                        self.redirect("/admin/users?result=" + urllib.parse.quote("Ссылка восстановления пароля отправлена пользователю."))
                        return
                if path in {"/admin/footer", "/admin/footer/link", "/admin/pages"}:
                    user = self.require_admin()
                    if user is None:
                        return
                    form = self.read_form()
                    try:
                        # Keep CMS writes isolated from other request transactions.
                        conn = connect(app.settings.sqlite_path)
                        try:
                            if path == "/admin/pages":
                                save_public_page(conn, form)
                            elif path == "/admin/footer/link":
                                content = get_public_site_content(conn, include_hidden=True)
                                save_footer_link(conn, form, _site_base_url(content, app.settings))
                            else:
                                save_footer(conn, form)
                        finally:
                            conn.close()
                    except ValueError as exc:
                        if path == "/admin/pages":
                            pages = public_pages(app.conn, include_hidden=True)
                            html = public_pages_management_page(user["email"], pages, edit=form.get("id") or "new", error=str(exc), form=form)
                        else:
                            html = footer_management_page(user["email"], get_public_site_content(app.conn, include_hidden=True), error=str(exc))
                        self.send_html(html, HTTPStatus.BAD_REQUEST)
                        return
                    target = "/admin/pages" if path == "/admin/pages" else "/admin/footer"
                    query = {"result": "Изменения сохранены"}
                    if path == "/admin/pages" and form.get("id"):
                        query["edit"] = form["id"]
                    self.redirect(target + "?" + urllib.parse.urlencode(query))
                    return
                if path == "/admin/content/save":
                    user = self.require_admin()
                    if user is None:
                        return
                    if not require_permission(app.conn, user, "content.write"):
                        self.send_html(page("Нет доступа", "<div class='card'>Недостаточно прав.</div>", user["email"]), HTTPStatus.FORBIDDEN)
                        return
                    form, files = self.read_multipart_form()
                    logo_file = files.get("home_logo_file")
                    if logo_file:
                        form["home_logo_url"] = self.save_uploaded_media(logo_file, "home-logo")
                    content_bg_file = files.get("home_content_bg_file")
                    if content_bg_file:
                        form["home_content_bg_url"] = self.save_uploaded_media(content_bg_file, "home-content-bg")
                    news_file = files.get("home_news_image_file")
                    if news_file:
                        form["home_news_image_url"] = self.save_uploaded_media(news_file, "home-news")
                    site_favicon_file = files.get("site_favicon_file")
                    if site_favicon_file:
                        form["site_favicon_url"] = self.save_uploaded_media(site_favicon_file, "favicon")
                    site_og_image_file = files.get("site_og_image_file")
                    if site_og_image_file:
                        form["site_og_image_url"] = self.save_uploaded_media(site_og_image_file, "og-image")
                    mobile_menu_icon_file = files.get("mobile_menu_icon_file")
                    if mobile_menu_icon_file:
                        form["mobile_menu_icon_url"] = self.save_uploaded_media(mobile_menu_icon_file, "mobile-menu")
                    maintenance_image_file = files.get("maintenance_image_file")
                    if maintenance_image_file:
                        form["maintenance_image_url"] = self.save_uploaded_media(maintenance_image_file, "maintenance")
                    beer_untappd_logo_file = files.get("beer_untappd_logo_file")
                    if beer_untappd_logo_file:
                        form["beer_untappd_logo_url"] = self.save_uploaded_media(beer_untappd_logo_file, "beer-untappd")
                    for field_name, upload in files.items():
                        if field_name.startswith("section_bg_") and field_name.endswith("_file"):
                            section = field_name.removeprefix("section_bg_").removesuffix("_file")
                            form[f"section_bg_{section}_url"] = self.save_uploaded_media(upload, f"section-bg-{section}")
                        if field_name.startswith("action_") and field_name.endswith("_icon_file"):
                            key = field_name.removeprefix("action_").removesuffix("_icon_file")
                            form[f"action_{key}_icon_url"] = self.save_uploaded_media(upload, f"nav-{key}")
                        if field_name.startswith("beer_partner_logo_file_"):
                            index = field_name.removeprefix("beer_partner_logo_file_")
                            form[f"beer_partner_logo_url_{index}"] = self.save_uploaded_media(upload, f"beer-partner-{index}")
                        if field_name.startswith("beer_product_image_file_"):
                            index = field_name.removeprefix("beer_product_image_file_")
                            form[f"beer_product_image_url_{index}"] = self.save_uploaded_media(upload, f"beer-product-{index}")
                        gallery_section_match = re.match(r"gallery_section_(\d+)_item_image_file_(\d+)$", field_name)
                        if gallery_section_match:
                            section_index, item_index = gallery_section_match.groups()
                            form[f"gallery_section_{section_index}_item_image_url_{item_index}"] = self.save_uploaded_media(upload, f"gallery-{section_index}-{item_index}")
                        if field_name.startswith("gallery_item_image_file_"):
                            index = field_name.removeprefix("gallery_item_image_file_")
                            form[f"gallery_item_image_url_{index}"] = self.save_uploaded_media(upload, f"gallery-{index}")
                    save_public_content(app.conn, form)
                    self.redirect("/admin/content?result=" + urllib.parse.quote("Контент сохранён"))
                    return
                if path == "/admin/catalog/publication":
                    user = self.require_admin()
                    if user is None:
                        return
                    form = self.read_form()
                    publish_product(app.conn, int(form.get("product_id", "0")), form.get("publish") == "1")
                    self.redirect("/admin/catalog?result=" + urllib.parse.quote("Статус публикации обновлён"))
                    return
                if path == "/admin/catalog/styles":
                    user = self.require_admin()
                    if user is None:
                        return
                    form = self.read_form()
                    try:
                        save_beer_style(app.conn, form.get("name", ""), form.get("sort_order", "100"), form.get("is_visible") == "1", form.get("style_id"))
                        self.redirect("/admin/catalog?result=" + urllib.parse.quote("Стиль пива сохранён"))
                    except Exception as exc:
                        self.redirect("/admin/catalog?error=" + urllib.parse.quote(str(exc)))
                    return
                if path == "/admin/catalog/style-assignment":
                    user = self.require_admin()
                    if user is None:
                        return
                    form = self.read_form()
                    try:
                        assign_product_beer_style(app.conn, int(form.get("product_id", "0")), form.get("beer_style_id"))
                        self.redirect("/admin/catalog?result=" + urllib.parse.quote("Стиль SKU обновлён"))
                    except Exception as exc:
                        self.redirect("/admin/catalog?error=" + urllib.parse.quote(str(exc)))
                    return
                if path == "/admin/catalog/container-assignment":
                    user = self.require_admin()
                    if user is None:
                        return
                    form = self.read_form()
                    try:
                        assign_product_container_type(app.conn, int(form.get("product_id", "0")), form.get("container_type"))
                        self.redirect("/admin/catalog?result=" + urllib.parse.quote("Тип тары SKU обновлён"))
                    except Exception as exc:
                        self.redirect("/admin/catalog?error=" + urllib.parse.quote(str(exc)))
                    return
                if path == "/admin/profile/password":
                    user = self.require_admin()
                    if user is None:
                        return
                    form = self.read_form()
                    new_password = form.get("new_password", "")
                    confirm = form.get("new_password_confirm", "")
                    if new_password != confirm:
                        self.redirect("/admin/profile?error=" + urllib.parse.quote("Новый пароль и подтверждение не совпадают"))
                        return
                    ok, message = change_password(app.conn, user["id"], form.get("current_password", ""), new_password)
                    query_key = "result" if ok else "error"
                    self.redirect(f"/admin/profile?{query_key}=" + urllib.parse.quote(message))
                    return
                self.send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)

        return Handler


def admin_b2b_orders(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, number, status, contact_name, company_name, inn, email, phone, city, comment,
               total_minor, currency, created_at, updated_at, customer_account_id, counterparty_href,
               external_order_id, external_order_href, external_status, error_message
        FROM b2b_orders
        ORDER BY datetime(created_at) DESC, id DESC
        """
    ).fetchall()
    orders: list[dict[str, Any]] = []
    for row in rows:
        order = dict(row)
        item_rows = conn.execute(
            """
            SELECT product_id, quantity, price_minor, line_total_minor, product_snapshot_json
            FROM b2b_order_items
            WHERE order_id = ?
            ORDER BY id ASC
            """,
            (row["id"],),
        ).fetchall()
        items: list[dict[str, Any]] = []
        for item in item_rows:
            try:
                snapshot = json.loads(item["product_snapshot_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                snapshot = {}
            item_name = snapshot.get("name") or (f"SKU #{item['product_id']}" if item["product_id"] else "Позиция заказа")
            items.append(
                {
                    "name": item_name,
                    "quantity": item["quantity"],
                    "price_minor": item["price_minor"],
                    "line_total_minor": item["line_total_minor"],
                }
            )
        order["items"] = items
        orders.append(order)
    return orders


def admin_stats(conn: sqlite3.Connection) -> dict[str, object]:
    return {
        "Опубликованные SKU": conn.execute("SELECT COUNT(*) FROM product_overrides WHERE is_published = 1").fetchone()[0],
        "Скрытые SKU": conn.execute("SELECT COUNT(*) FROM product_overrides WHERE is_published = 0").fetchone()[0],
        "Sync jobs": conn.execute("SELECT COUNT(*) FROM moysklad_sync_jobs").fetchone()[0],
        "B2B-заказы": conn.execute("SELECT COUNT(*) FROM b2b_orders").fetchone()[0],
        "Статус sync": "foundation ready",
    }


def main() -> None:
    settings = load_settings()
    app = StammApp(settings)
    server = ThreadingHTTPServer((settings.host, settings.port), app.handler_class())
    print(f"{settings.app_name} listening on http://{settings.host}:{settings.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
