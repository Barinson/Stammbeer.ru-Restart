from __future__ import annotations

import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

from app.config import Settings
from app.main import StammApp
from app.modules.auth.service import cookie_header, create_session
from app.modules.content.footer import public_pages
from app.modules.content.service import get_public_site_content


class FooterAndPagesTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = StammApp(Settings(
            "Stamm test", "test", "127.0.0.1", 0, str(Path(directory.name) / "site.sqlite"),
            "test-secret", "admin@example.test", "local-test", "https://example.test",
        ))
        self.addCleanup(self.app.conn.close)
        user_id = self.app.conn.execute("SELECT id FROM users WHERE email = ?", ("admin@example.test",)).fetchone()["id"]
        self.cookie = cookie_header(create_session(self.app.conn, user_id)).split(";", 1)[0]
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.app.handler_class())
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def request(self, path, form=None, admin=False):
        headers = {"Cookie": self.cookie} if admin else {}
        method = "GET" if form is None else "POST"
        if form is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            conn.request(method, path, urlencode(form) if form is not None else None, headers)
            response = conn.getresponse()
            return response.status, response.read().decode()
        finally:
            conn.close()

    def post(self, route, **form):
        status, _ = self.request(route, form, admin=True)
        self.assertEqual(status, 303)

    def test_footer_visibility_fields_and_sorting(self):
        self.assertNotIn('<footer class="site-footer">', self.request("/")[1])
        self.assertEqual(self.request("/admin/footer", {"enabled": "1"})[0], 303)
        self.assertNotIn('<footer class="site-footer">', self.request("/")[1])
        settings = {"legal_name": "Тест <ООО>", "copyright": "© {year}", "show_age": "1"}
        self.post("/admin/footer", enabled="1", **settings)
        self.post("/admin/footer/link", label="Третья", url="/gallery", sort_order="30", is_visible="1")
        self.post("/admin/footer/link", label="Первая", url="/beer", sort_order="-5", is_visible="1")
        self.post("/admin/footer/link", label="Скрытая", url="/contacts", sort_order="0")
        self.assertEqual(self.request("/admin/footer/link", {"label": "Неверная", "url": "javascript:alert(1)"}, admin=True)[0], 400)
        for path in ("/", "/beer", "/business", "/gallery", "/contacts", "/account/login", "/account/register"):
            with self.subTest(path=path):
                status, html = self.request(path)
                self.assertEqual(status, 200)
                footer = html.split('<footer class="site-footer">')[1].split("</footer>")[0]
                self.assertIn("Тест &lt;ООО&gt;", footer)
                self.assertNotIn("ИНН", footer)
                self.assertIn("18+", footer)
                self.assertRegex(footer, r"© \d{4}")
                self.assertLess(footer.index("Первая"), footer.index("Третья"))
                self.assertNotIn("Скрытая", footer)
        self.assertNotIn('<footer class="site-footer">', self.request("/admin/footer", admin=True)[1])
        self.post("/admin/footer", **settings)
        self.assertNotIn('<footer class="site-footer">', self.request("/")[1])
        self.post("/admin/footer", enabled="1", **settings)
        self.assertIn("Тест &lt;ООО&gt;", self.request("/")[1])

    def test_publication_navigation_sitemap_and_cookie_target(self):
        pages = public_pages(self.app.conn, include_hidden=True)
        self.assertEqual({entry["path"] for entry in pages}, {"/cookies", "/privacy-policy"})
        for entry in pages:
            self.assertFalse(entry["is_published"] or entry["show_in_menu"] or entry["body"])
            self.assertEqual(self.request(entry["path"])[0], 404)
            self.assertNotIn(entry["path"], self.request("/sitemap.xml")[1])
        self.assertIsNone(get_public_site_content(self.app.conn)["cookie_policy_href"])

        self.post("/admin/pages", path="/legal-test", title="Тестовая страница", body="Текст <строки>", is_published="1")
        pages = {entry["path"]: entry for entry in public_pages(self.app.conn, include_hidden=True)}
        entry = pages["/legal-test"]
        self.post("/admin/footer", enabled="1")
        self.post("/admin/footer/link", label="Служебная ссылка", page_id=entry["id"], sort_order=0, is_visible="1")
        self.post("/admin/footer/link", label="URL страницы", url="https://stammbeer.ru/legal-test?q=1", is_visible="1")
        html = self.request("/")[1]
        self.assertEqual(html.count('href="/legal-test"'), 1)
        self.assertIn("URL страницы", html)
        self.assertNotIn('href="/privacy-policy"', html)
        self.assertNotIn('href="/cookies"', html)
        self.assertIn("noindex,follow", self.request("/legal-test")[1])
        self.assertIn("Текст &lt;строки&gt;", self.request("/legal-test")[1])
        self.assertNotIn("/legal-test", self.request("/sitemap.xml")[1])

        self.post("/admin/pages", id=entry["id"], title=entry["title"], show_in_menu="1", is_published="1", allow_indexing="1")
        self.assertEqual(self.request("/")[1].count('href="/legal-test"'), 3)
        self.assertIn("/legal-test", self.request("/sitemap.xml")[1])

        self.post("/admin/pages", id=entry["id"], title=entry["title"], show_in_menu="1", allow_indexing="1")
        self.assertEqual(self.request("/legal-test")[0], 404)
        self.assertNotIn("/legal-test", self.request("/")[1])
        self.assertNotIn("/legal-test", self.request("/sitemap.xml")[1])

        cookie = pages["/cookies"]
        self.post("/admin/pages", id=cookie["id"], title=cookie["title"], is_published="1", allow_indexing="1")
        self.assertEqual(get_public_site_content(self.app.conn)["cookie_policy_href"], "/cookies")
        self.assertEqual(self.request("/cookies")[0], 200)
        html = self.request("/")[1]
        notice = html.split('id="cookieNotice"', 1)[1].split("</section>", 1)[0]
        self.assertIn('href="/cookies"', notice)
        self.assertEqual(html.count('href="/cookies"'), 3)
        self.post("/admin/pages", id=cookie["id"], title=cookie["title"])
        self.assertIsNone(get_public_site_content(self.app.conn)["cookie_policy_href"])
        self.assertEqual(self.request("/cookies")[0], 404)
        self.assertNotIn('href="/cookies"', self.request("/")[1])

    def test_reserved_and_duplicate_page_routes(self):
        for path in ("/beer", "/admin", "/account/register", "/privacy-policy"):
            with self.subTest(path=path):
                self.assertEqual(self.request("/admin/pages", {"path": path, "title": "Дубликат"}, admin=True)[0], 400)
        self.assertEqual(self.request("/beer")[0], 200)
