"""Encyclopedia regressions against the real HTTP and SQLite entry points."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from PIL import Image

from app.config import Settings
from app.main import StammApp
from app.modules.auth.service import cookie_header, create_session
from app.modules.content.service import save_public_content
from app.modules.encyclopedia import service


class BeerEncyclopediaTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.media = root / "media"
        self.media.mkdir()

        def isolated_path(path):
            path = Path(path)
            if path.parts[0] == "var":
                return root.joinpath(*path.parts[1:])
            return path

        for name in ("app.main.Path", "app.modules.encyclopedia.service.Path", "app.modules.encyclopedia.routes.Path"):
            patcher = patch(name, isolated_path)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.app = StammApp(Settings(
            "Stamm test", "test", "127.0.0.1", 0, str(root / "site.sqlite"),
            "test-secret", "admin@example.test", "local-test", "http://localhost:3000",
        ))
        self.addCleanup(self.app.conn.close)
        user_id = self.app.conn.execute("SELECT id FROM users WHERE email = 'admin@example.test'").fetchone()[0]
        self.cookie = cookie_header(create_session(self.app.conn, user_id)).split(";", 1)[0]
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.app.handler_class())
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        _, _, body = self.request(service.ADMIN + "/settings", admin=True)
        self.csrf = re.search(rb'name="csrf" value="([^"]+)"', body)[1].decode()

    def request(self, path, form=None, *, admin=False, upload=None):
        headers = {"Cookie": self.cookie} if admin else {}
        method = "GET" if form is None else "POST"
        body = None
        if upload:
            boundary = "StammTestBoundary"
            headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
            body = b"".join(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                for key, value in form.items()
            )
            for field, (filename, payload) in upload.items():
                body += (f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; '
                         f'filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
                body += payload + b"\r\n"
            body += f"--{boundary}--\r\n".encode()
        elif form is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            body = urlencode(form)
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            conn.request(method, path, body, headers)
            response = conn.getresponse()
            return response.status, response.headers, response.read()
        finally:
            conn.close()

    def post(self, path, values, *, upload=None, status=303):
        response = self.request(service.ADMIN + path, {"csrf": self.csrf, **values}, admin=True, upload=upload)
        self.assertEqual(response[0], status, response[2].decode()[:2000])
        return response

    def html(self, path, status=200, *, admin=False):
        actual, _, body = self.request(path, admin=admin)
        self.assertEqual(actual, status)
        return body.decode()

    def style(self, name, order="0", slug=""):
        _, headers, _ = self.post("/styles/new", {
            "name": name, "slug": slug, "published": "1", "listed": "1", "sort_order": order,
        })
        return headers["Location"].split("?")[0].rsplit("/", 1)[1]

    def draft(self, style):
        photo = BytesIO()
        Image.new("RGB", (10, 20), (20, 85, 90)).save(photo, "PNG")
        form = {
            "name": "Тестовый Alpha", "style_id": style, "exact_style": "Test IPA",
            "description": "Описание <script>опасный HTML</script>", "abv": "5%",
            "listed": "1", "allow_indexing": "1", "untappd": "https://untappd.com/b/test/123",
            "gallery_image_0": "", "gallery_order_0": "4",
            "pairing_image_0": "", "pairing_name_0": "Тестовое сочетание",
            "pairing_description_0": "Проверка описания", "pairing_order_0": "8",
        }
        _, headers, _ = self.post("/beers/new", form, upload={
            "image_file": ("image.png", photo.getvalue()),
            "gallery_image_0_file": ("image.png", photo.getvalue()),
        })
        edit = headers["Location"].split("?")[0]
        beer_id = edit.rsplit("/", 1)[1]
        item = service.by_id(self.app.conn, "beers", beer_id)
        form.update(
            slug=item["slug"], image=item["image"], gallery_image_0=item["gallery"][0]["image"],
        )
        return beer_id, edit, form

    def assert_qr_downloads(self, path):
        status, headers, body = self.request(path + "/qr.png?download=1")
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        with Image.open(BytesIO(body)) as image:
            self.assertEqual(image.size, (1024, 1024))
            self.assertEqual(image.getpixel((0, 0)), 255)

        status, headers, body = self.request(path + "/qr.svg?download=1")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "image/svg+xml")
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertIn(b'fill="#fff"', body)
        self.assertIn(b'fill="#000"', body)

    def test_publication_links_search_archive_and_qr(self):
        root = service.ROOT
        self.html(root, 404)
        self.assertNotIn(f'href="{root}"', self.html("/"))
        self.post("/settings", {"enabled": "1", "heading": "Библиотека", "show_archive": "1"})
        category = self.style("Первый стиль", "30")
        second = self.style("Второй стиль", "-10")
        self.assertLess(self.html(root).index("Второй стиль"), self.html(root).index("Первый стиль"))
        self.post(f"/styles/{category}", {
            "name": "Первый стиль", "slug": "pervyy-stil", "published": "1", "listed": "1",
            "sort_order": "-20",
        })
        self.assertLess(self.html(root).index("Первый стиль"), self.html(root).index("Второй стиль"))

        beer_id, edit, form = self.draft(category)
        edit_route = f"/beers/{beer_id}"
        path = service.beer_path(form["slug"])
        self.html(path, 404)
        self.assertNotIn(path, self.html("/sitemap.xml"))
        self.assertEqual(self.request(edit + "/preview")[0], 303)
        preview = self.html(edit + "/preview", admin=True)
        self.assertIn("noindex,nofollow", preview)
        self.assertIn("Тестовое сочетание", preview)
        self.assertIn("&lt;script&gt;опасный HTML&lt;/script&gt;", preview)

        self.post(edit_route, {**form, "image": "", "published": "1"}, status=400)
        form["published"] = "1"
        self.post(edit_route, form)
        self.assertIn(path, self.html("/sitemap.xml"))
        html = self.html(path)
        self.assertIn(f'https://stammbeer.ru{path}', html)
        self.assertIn("Тестовое сочетание", html)
        self.assertIn("5%", html)
        self.assertIn("Скачать SVG", self.html(edit, admin=True))
        self.assertIn("Тестовый Alpha", self.html(root + "?" + urlencode({"q": "ТОВЫЙ al"})))
        self.assertIn("Тестовый Alpha", self.html(service.style_path("pervyy-stil")))
        all_styles = self.html(root)
        self.assertNotIn("<select", all_styles)
        self.assertIn('href="/encyclopedia" aria-current="page">Все</a>', all_styles)
        self.assertIn('<h2 class="ency-group-title">Первый стиль</h2>', all_styles)
        self.assertNotIn('<h2 class="ency-group-title">Второй стиль</h2>', all_styles)
        category_page = self.html(service.style_path("pervyy-stil") + "?q=ALPHA")
        self.assertIn('aria-current="page">Первый стиль</a>', category_page)
        self.assertIn("Тестовый Alpha", category_page)
        self.assertNotIn("Тестовый Alpha", self.html(service.style_path("vtoroy-stil") + "?q=ALPHA"))
        _, _, initial_png = self.request(path + "/qr.png")

        form.update(name="Переименованный Alpha", style_id=second)
        self.post(edit_route, form)
        self.assertIn("Переименованный Alpha", self.html(path))
        self.assertNotIn("Переименованный Alpha", self.html(service.style_path("pervyy-stil")))
        self.assertIn("Переименованный Alpha", self.html(service.style_path("vtoroy-stil")))
        self.post(f"/styles/{second}/delete", {}, status=400)
        self.post(f"/styles/{second}", {
            "name": "Второй стиль", "slug": "vtoroy-stil", "published": "1",
        })
        self.html(service.style_path("vtoroy-stil"), 404)
        self.html(path)
        self.post(f"/styles/{second}", {
            "name": "Второй стиль", "slug": "vtoroy-stil", "published": "1", "listed": "1",
        })

        form["archived"] = "1"
        self.post(edit_route, form)
        self.assertIn("Архивный сорт", self.html(path))
        self.assertIn("Переименованный Alpha", self.html(root + "?status=archive"))
        self.assertIn("Переименованный Alpha", self.html(root + "?status=current"))
        self.post("/settings", {"enabled": "1", "in_menu": "1", "heading": "Библиотека"})
        self.assertIn(f'href="{root}"', self.html("/"))
        self.assertNotIn("Переименованный Alpha", self.html(root))
        self.post("/settings", {"enabled": "", "in_menu": "1", "heading": "Библиотека"})
        self.html(root, 404)
        self.assertNotIn(f'href="{root}"', self.html("/"))
        self.html(path)
        self.assertEqual(initial_png, self.request(path + "/qr.png")[2])
        self.post("/settings", {"enabled": "1", "heading": "Библиотека", "show_archive": "1"})
        self.assertIn("Библиотека", self.html(root))
        self.assertNotIn(f'href="{root}"', self.html("/"))
        self.html(path)

        self.post(edit_route, {**form, "slug": "new-qr-address"}, status=400)
        form.update(slug="new-qr-address", confirm_slug="1", listed="", allow_indexing="")
        self.post(edit_route, form)
        new_path = service.beer_path("new-qr-address")
        status, headers, _ = self.request(path)
        self.assertEqual((status, headers["Location"]), (301, new_path))
        self.assertIn("noindex,follow", self.html(new_path))
        self.assertNotIn("Переименованный Alpha", self.html(root + "?status=archive"))
        self.assertNotIn(new_path, self.html("/sitemap.xml"))
        self.post("/beers/new", {"name": "Other", "slug": path.rsplit("/", 1)[1]}, status=400)
        self.post(edit_route, {**form, "published": ""}, status=400)
        self.post(edit_route, {**form, "published": "", "confirm_unpublish": "1"})
        self.html(path, 404)
        self.html(new_path, 404)
        self.post(edit_route, form)

        _, headers, _ = self.post(edit_route + "/duplicate", {})
        duplicate_id = headers["Location"].split("?")[0].rsplit("/", 1)[1]
        duplicate = service.by_id(self.app.conn, "beers", duplicate_id)
        self.assertFalse(duplicate["published"])
        self.assertEqual(duplicate["image"], form["image"])
        self.assertNotEqual(duplicate["slug"], form["slug"])
        self.assert_qr_downloads(new_path)

    def test_public_navigation_does_not_commit_concurrent_cms_write(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'
        (self.media / "favicon.svg").write_bytes(svg)
        save_public_content(self.app.conn, {"site_favicon_url": "/media/favicon.svg"})
        routes = {
            "/business": 200, "/contacts": 200, "/beer": 200, "/favicon.svg": 200,
            "/robots.txt": 200, "/api/public/business/catalog": 401,
        }
        self.app.conn.execute("BEGIN IMMEDIATE")
        try:
            with ThreadPoolExecutor(max_workers=6) as pool:
                status = list(pool.map(lambda path: self.request(path)[0], routes))
            self.assertEqual(status, list(routes.values()))
            self.assertTrue(self.app.conn.in_transaction)
        finally:
            self.app.conn.rollback()

    def test_security_and_invalid_qr_origins(self):
        self.html(service.ADMIN + "/settings/new", 404, admin=True)
        self.assertEqual(self.request(service.ADMIN + "/settings", {"csrf": "invalid"}, admin=True)[0], 403)
        self.assertEqual(self.request(service.ADMIN + "/styles/new", {"csrf": self.csrf})[0], 303)
        category = self.style("Тест")
        self.post("/beers/new", {"name": "Неверная загрузка"}, upload={
            "image_file": ("broken.png", b"<svg></svg>"),
        }, status=400)
        self.assertEqual(list(self.media.iterdir()), [])
        beer_id, _, form = self.draft(category)
        self.post(f"/beers/{beer_id}", {**form, "untappd": "https://untappd.com.evil.test/b/test/1"}, status=400)
        self.post(f"/beers/{beer_id}", {**form, "published": "1"})
        path = service.beer_path(form["slug"])
        save_public_content(self.app.conn, {"site_public_base_url": "https://localhost"})
        self.html(path)
        self.html(path + "/qr.svg", 404)

    def test_decoded_qr_uses_configured_domain(self):
        try:
            import zxingcpp
        except ImportError:
            self.skipTest("Install zxing-cpp to run the QR decoder")
        style = self.style("QR Test")
        beer_id, _, form = self.draft(style)
        self.post(f"/beers/{beer_id}", {**form, "published": "1"})
        path = service.beer_path(form["slug"])
        status, _, png = self.request(path + "/qr.png")
        self.assertEqual(status, 200)
        with Image.open(BytesIO(png)) as image:
            decoded = zxingcpp.read_barcode(image.convert("RGB"))
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded.text, "https://stammbeer.ru" + path)
