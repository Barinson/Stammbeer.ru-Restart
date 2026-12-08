"""Browser regression checks using a local app and an intercepted Metrika script."""

import os
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from app.config import Settings
from app.main import StammApp
from app.modules.account.service import CUSTOMER_SESSION_COOKIE, create_customer_session
from app.modules.auth.service import SESSION_COOKIE, create_session
from app.modules.content.footer import public_pages, save_footer, save_public_page
from app.modules.content.service import save_public_content

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None


CHROMIUM = shutil.which("chromium")
KEY = "stamm_cookie_consent"
AGE = "stamm_age_confirmed_session"
METRIKA_HOSTS = {"mc.yandex.ru", "mc.yandex.com"}
TAG_FIXTURE = """
window.ym = (id, method, ...options) => {
  (window.metrikaCalls ||= []).push([id, method, ...options]);
  if (method === "init") {
    for (const name of ["_ym_d", "_ym_isad", "_ym_uid", "_ym_visorc"]) {
      document.cookie = name + "=demo; Path=/";
    }
    try {
      localStorage.setItem("_ym110732851_lsid", "demo");
      localStorage.setItem("_ym110732851:0_reqNum", "1");
    } catch {}
    sessionStorage.setItem("_ym110732851:0_reqNum", "1");
    sessionStorage.setItem("_ym_retryReqs", "demo");
  }
  if (method === "hit") {
    fetch("https://mc.yandex.ru/watch/" + id, {mode: "no-cors"});
  }
  if (method === "destruct") {
    sessionStorage.setItem("fixtureDestruct", String(id));
  }
};
"""


@unittest.skipUnless(sync_playwright and CHROMIUM, "Requires optional Playwright and local Chromium")
class CookieConsentBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.app = StammApp(Settings(
            "Stamm test", "test", "127.0.0.1", 0, str(Path(directory.name) / "site.sqlite"),
            "test-secret", "admin@example.test", "local-test", "https://example.test",
        ))
        conn = cls.app.conn
        cls.addClassCleanup(conn.close)
        for entry in public_pages(conn, True):
            save_public_page(conn, {"id": entry["id"], "title": entry["title"], "is_published": "1"})
        account = conn.execute(
            """INSERT INTO customer_accounts (email, password_hash, inn, counterparty_id, counterparty_href,
                counterparty_name) VALUES ('customer@example.test', 'fixture', '1234567890', 'test',
                'https://example.test/customer/test', 'Тестовый аккаунт')"""
        ).lastrowid
        cls.customer_session = create_customer_session(conn, account)
        admin_id = conn.execute("SELECT id FROM users WHERE email = 'admin@example.test'").fetchone()["id"]
        cls.admin_session = create_session(conn, admin_id)
        server = ThreadingHTTPServer(("127.0.0.1", 0), cls.app.handler_class())
        cls.addClassCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.shutdown)
        cls.base = f"http://127.0.0.1:{server.server_port}"
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch(executable_path=CHROMIUM, args=["--no-sandbox"])
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        save_footer(self.app.conn, {"enabled": "1"})
        save_public_content(self.app.conn, {
            "site_cookie_notice_enabled": "1", "site_cookie_consent_version": "2",
            "site_yandex_metrika_enabled": "1", "site_yandex_webvisor_enabled": "0",
            "site_cookie_consent_days": "180",
        })
        self.requests = []
        self.errors = []

    def tab(self, **kwargs):
        context = self.browser.new_context(**kwargs)
        self.addCleanup(context.close)
        page = context.new_page()
        self.watch(page)
        return context, page

    def watch(self, page):
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.on("request", lambda request: self.requests.append(request.url))
        page.route("**/*", self.route)

    def route(self, route):
        url = urlsplit(route.request.url)
        if url.hostname == "127.0.0.1" and url.path == "/favicon.ico":
            route.fulfill(status=204, body="")
        elif url.hostname == "127.0.0.1":
            route.continue_()
        elif url.hostname in METRIKA_HOSTS and url.path.endswith("/tag.js"):
            route.fulfill(content_type="text/javascript", body=TAG_FIXTURE)
        else:
            route.fulfill(status=200, body="")

    def navigate(self, page, path="/"):
        return page.goto(self.base + path, wait_until="load")

    def metrika(self):
        return [url for url in self.requests if urlsplit(url).hostname in METRIKA_HOSTS]

    def count_tags(self):
        return sum("/metrika/tag.js?" in url for url in self.metrika())

    def assert_clean(self, context, page):
        self.assertFalse(any(cookie["name"].startswith("_ym") for cookie in context.cookies()))
        self.assertEqual(page.evaluate("""() => [...Object.keys(localStorage), ...Object.keys(sessionStorage)]
            .filter(key => key.startsWith('_ym'))"""), [])

    def confirm_age(self, page):
        page.locator("#ageGateConfirm").click()
        expect(page.locator("#cookieNotice")).to_be_visible()

    def accept(self, page):
        page.locator('#cookieNotice [data-consent="accept"]').click()
        page.wait_for_function("() => (window.metrikaCalls || []).some(call => call[1] === 'hit')")

    def open_settings(self, page):
        page.locator("[data-cookie-settings]").click()
        expect(page.locator("#cookiePreferences")).to_be_visible()

    def test_a_b_c_i_age_old_notice_and_persistent_denial(self):
        context, page = self.tab()
        context.add_init_script("""localStorage.setItem('stamm_cookie_notice_version', '1');
            localStorage.setItem('stamm_cookie_notice_accepted', 'yes');""")
        self.navigate(page)
        expect(page.locator("#ageGate")).to_be_visible()
        expect(page.locator("#cookieNotice")).to_be_hidden()
        self.assert_clean(context, page)
        self.assertFalse(self.metrika())
        self.confirm_age(page)
        self.navigate(page, "/beer")
        expect(page.locator("#cookieNotice")).to_be_visible()
        self.assertFalse(self.metrika())
        self.assert_clean(context, page)
        context.add_cookies([
            {"name": "_ym_visorc", "value": "legacy", "domain": "127.0.0.1", "path": "/account"},
            {"name": "necessary", "value": "keep", "url": self.base},
        ])
        page.evaluate("localStorage.setItem('_ym_d', 'legacy'); sessionStorage.setItem('cart', 'keep');")
        page.locator('#cookieNotice [data-consent="reject"]').click()
        expect(page.locator("#cookieNotice")).to_be_hidden()
        self.navigate(page, "/gallery")
        expect(page.locator("#cookieNotice")).to_be_hidden()
        self.assertFalse(page.evaluate(f"JSON.parse(localStorage.getItem('{KEY}')).analytics"))
        self.assertEqual(page.evaluate("sessionStorage.getItem('cart')"), "keep")
        self.assertEqual(page.evaluate(f"sessionStorage.getItem('{AGE}')"), "yes")
        self.assertTrue(any(c["name"] == "necessary" for c in context.cookies()))
        self.assert_clean(context, page)
        self.assertFalse(self.metrika())
        self.assertEqual(self.errors, [])

    def test_d_e_f_grant_revoke_reload_and_reaccept(self):
        context, page = self.tab()
        self.navigate(page)
        self.confirm_age(page)
        self.accept(page)
        self.assertEqual(self.count_tags(), 1)
        self.assertEqual(page.evaluate("window.metrikaCalls.map(call => call[1])"), ["init", "hit"])
        self.assertEqual(page.evaluate("window.metrikaCalls[0][0]"), 110732851)
        self.assertFalse(page.evaluate("window.metrikaCalls[0][2].webvisor"))
        self.assertTrue(any(c["name"] == "_ym_uid" for c in context.cookies()))

        self.open_settings(page)
        page.locator("#cookieAnalytics").uncheck()
        with page.expect_navigation(wait_until="load"):
            page.locator('[data-consent="save"]').click()
        self.assertEqual(page.evaluate("sessionStorage.getItem('fixtureDestruct')"), "110732851")
        self.assert_clean(context, page)
        self.assertFalse(page.evaluate(f"JSON.parse(localStorage.getItem('{KEY}')).analytics"))
        self.assertEqual(self.count_tags(), 1)
        self.open_settings(page)
        page.locator('#cookiePreferences [data-consent="accept"]').click()
        page.wait_for_function("() => (window.metrikaCalls || []).some(call => call[1] === 'hit')")
        self.assertEqual(self.count_tags(), 2)
        self.navigate(page, "/beer")
        self.assertEqual(self.count_tags(), 3)
        self.assertEqual(page.evaluate("window.metrikaCalls.length"), 2)
        self.assertEqual(self.errors, [])

    def test_g_direct_and_link_navigation_excluded_even_with_consent(self):
        context, page = self.tab()
        self.navigate(page)
        self.confirm_age(page)
        self.accept(page)
        self.requests.clear()
        page.locator('a[href="/account"]').first.click()
        page.wait_for_load_state("load")
        self.assertTrue(page.url.endswith("/account/login"))
        for path in ("/account/register", "/account/login", "/account/password-reset",
                     "/account/password-reset/confirm?token=private", "/account/verify-email?token=private",
                     "/business", "/business/catalog", "/privacy-policy", "/cookies", "/?email=private"):
            self.navigate(page, path)
            self.assertFalse(self.metrika(), path)
        context.add_cookies([
            {"name": CUSTOMER_SESSION_COOKIE, "value": self.customer_session, "url": self.base},
            {"name": SESSION_COOKIE, "value": self.admin_session, "url": self.base},
        ])
        for path in ("/account", "/admin", "/admin/profile", "/admin/footer", "/admin/login"):
            self.navigate(page, path)
            self.assertNotIn("metrika/tag.js", page.content())
            self.assertFalse(self.metrika(), path)
        self.assertEqual(self.errors, [])

    def test_h_noscript_and_disabled_banner(self):
        context, page = self.tab(java_script_enabled=False)
        self.navigate(page)
        self.assertFalse(self.metrika())
        self.assertFalse(any(c["name"].startswith("_ym") for c in context.cookies()))
        self.assertNotIn("/watch/110732851", page.content())

        save_footer(self.app.conn, {"enabled": "0"})
        save_public_content(self.app.conn, {"site_cookie_notice_enabled": "0"})
        _, page = self.tab()
        self.navigate(page)
        page.locator("#ageGateConfirm").click()
        expect(page.locator("#cookieNotice")).to_be_hidden()
        self.assertFalse(self.metrika())
        self.open_settings(page)
        page.locator('#cookiePreferences [data-consent="reject"]').click()
        self.assertFalse(self.metrika())

    def test_stored_grant_still_requires_age_and_current_version(self):
        _, page = self.tab()
        page.add_init_script(f"""localStorage.setItem('{KEY}', JSON.stringify({{
          version: '2', analytics: true, updatedAt: new Date().toISOString(),
          consentId: '44fa664f-ac86-44d1-80f3-0cc388a98c19', eventId: 'f632efea-65df-4718-b79f-c64f8ab411df'
        }}));""")
        self.navigate(page)
        self.assertFalse(self.metrika())
        page.locator("#ageGateConfirm").click()
        page.wait_for_function("() => (window.metrikaCalls || []).some(call => call[1] === 'hit')")
        self.assertEqual(self.count_tags(), 1)
        save_public_content(self.app.conn, {"site_cookie_consent_version": "3"})
        self.navigate(page)
        expect(page.locator("#cookieNotice")).to_be_visible()
        self.assertEqual(self.count_tags(), 1)

    def test_revocation_from_another_tab(self):
        context, page = self.tab()
        self.navigate(page)
        self.confirm_age(page)
        self.accept(page)
        other = context.new_page()
        self.watch(other)
        self.navigate(other, "/beer")
        other.locator("#ageGateConfirm").click()
        other.wait_for_function("() => (window.metrikaCalls || []).some(call => call[1] === 'hit')")
        self.assertEqual(self.count_tags(), 2)
        self.open_settings(other)
        with page.expect_navigation(wait_until="load"), other.expect_navigation(wait_until="load"):
            other.locator('#cookiePreferences [data-consent="reject"]').click()
        self.assertEqual(self.count_tags(), 2)
        self.assertEqual(page.evaluate("sessionStorage.getItem('fixtureDestruct')"), "110732851")
        self.assertEqual(other.evaluate("sessionStorage.getItem('fixtureDestruct')"), "110732851")
        self.assert_clean(context, page)
        self.assertFalse(page.evaluate(f"JSON.parse(localStorage.getItem('{KEY}')).analytics"))
        self.assertEqual(self.errors, [])

    def test_unavailable_local_storage_fails_closed_until_user_accepts(self):
        _, page = self.tab()
        page.add_init_script("""Object.defineProperty(window, 'localStorage', {
          get() { throw new DOMException('Storage blocked', 'SecurityError'); }
        });""")
        self.navigate(page)
        self.confirm_age(page)
        self.assertFalse(self.metrika())
        self.accept(page)
        self.assertEqual(self.count_tags(), 1)
        self.assertTrue(page.evaluate(f"JSON.parse(sessionStorage.getItem('{KEY}')).analytics"))
        self.assertEqual(self.errors, [])

    def test_journal_history_and_no_analytics_recreation_after_revoke(self):
        context, page = self.tab()
        context.add_cookies([{"name": "mdd", "value": "do-not-classify-by-name", "url": self.base}])
        self.navigate(page)
        self.confirm_age(page)
        page.evaluate("localStorage.setItem('shopping-preference', 'keep');")
        self.accept(page)
        grant = page.evaluate(f"JSON.parse(localStorage.getItem('{KEY}'))")
        self.assertIs(grant["analytics"], True)
        self.assertEqual(page.evaluate("localStorage.getItem('_ym110732851:0_reqNum')"), "1")
        self.assertEqual(page.evaluate("sessionStorage.getItem('_ym110732851:0_reqNum')"), "1")
        self.open_settings(page)
        page.locator("#cookieAnalytics").uncheck()
        with page.expect_navigation(wait_until="load"):
            page.locator('#cookiePreferences [data-consent="save"]').click()
        page.wait_for_function("() => !Object.keys(localStorage).some(key => key.startsWith('stamm_cookie_consent_pending:'))")
        refusal = page.evaluate(f"JSON.parse(localStorage.getItem('{KEY}'))")
        self.assertIs(refusal["analytics"], False)
        self.assertEqual(refusal["consentId"], grant["consentId"])
        self.assert_clean(context, page)
        wait_ms = int(os.getenv("STAMM_CONSENT_REVOKE_WAIT_MS", "0"))
        if wait_ms:
            page.wait_for_timeout(wait_ms)
        self.assert_clean(context, page)
        self.navigate(page)
        self.assertEqual(self.count_tags(), 1)
        self.assertEqual(page.evaluate("localStorage.getItem('shopping-preference')"), "keep")
        self.assertEqual(page.evaluate(f"sessionStorage.getItem('{AGE}')"), "yes")
        self.assertTrue(any(c["name"] == "mdd" for c in context.cookies()))

        context.add_cookies([{"name": CUSTOMER_SESSION_COOKIE, "value": self.customer_session, "url": self.base}])
        self.assertEqual(self.navigate(page, "/account").status, 200)
        expect(page.get_by_text("customer@example.test", exact=False).first).to_be_visible()
        self.assertEqual(self.navigate(page, "/beer").status, 200)
        self.assertEqual(self.count_tags(), 1)
        self.open_settings(page)
        page.locator("#cookieAnalytics").check()
        page.locator('#cookiePreferences [data-consent="save"]').click()
        page.wait_for_function("() => (window.metrikaCalls || []).some(call => call[1] === 'hit')")
        history = self.app.conn.execute(
            "SELECT event_type, analytics, version FROM cookie_consent_events WHERE consent_id = ? ORDER BY rowid",
            (grant["consentId"],),
        ).fetchall()
        self.assertEqual([tuple(row) for row in history], [("grant", 1, "2"), ("revoke", 0, "2"), ("change", 1, "2")])
        self.assertEqual(self.errors, [])

    def test_expired_consent_cleans_identifiers_and_requests_new_choice(self):
        save_public_content(self.app.conn, {"site_cookie_consent_days": "1"})
        context, page = self.tab()
        self.navigate(page)
        self.confirm_age(page)
        self.accept(page)
        page.evaluate("""() => {
            const record = JSON.parse(localStorage.getItem('stamm_cookie_consent'));
            record.updatedAt = new Date(Date.now() - 86401000).toISOString();
            localStorage.setItem('stamm_cookie_consent', JSON.stringify(record));
        }""")
        self.navigate(page, "/beer")
        expect(page.locator("#cookieNotice")).to_be_visible()
        self.assert_clean(context, page)
        self.assertEqual(self.count_tags(), 1)
        self.assertEqual(self.errors, [])

    def test_backend_failure_blocks_grant_but_does_not_prevent_revocation(self):
        context, page = self.tab()
        self.navigate(page)
        self.confirm_age(page)
        endpoint = "**/api/public/cookie-consent"
        outage = lambda route: route.fulfill(status=503, body="Unavailable")
        page.route(endpoint, outage)
        page.locator('#cookieNotice [data-consent="accept"]').click()
        expect(page.locator("#cookieConsentError")).to_be_visible()
        self.assertFalse(self.metrika())
        page.unroute(endpoint, outage)
        self.accept(page)

        page.route(endpoint, outage)
        self.open_settings(page)
        with page.expect_navigation(wait_until="load"):
            page.locator('#cookiePreferences [data-consent="reject"]').click()
        self.assert_clean(context, page)
        self.assertEqual(self.count_tags(), 1)
        denial = page.evaluate(f"JSON.parse(localStorage.getItem('{KEY}'))")
        self.assertIs(denial["analytics"], False)
        page.unroute(endpoint, outage)
        with page.expect_response(lambda response: response.url.endswith("/api/public/cookie-consent") and response.ok):
            self.navigate(page)
        self.assertFalse(page.evaluate("Object.keys(localStorage).some(key => key.startsWith('stamm_cookie_consent_pending:'))"))
        self.assertEqual(self.count_tags(), 1)

    def test_external_map_only_embeds_after_consent(self):
        _, page = self.tab()
        self.navigate(page, "/contacts")
        self.confirm_age(page)
        self.assertFalse(any(urlsplit(url).hostname == "yandex.ru" for url in self.requests))
        expect(page.locator(".map-external-link")).to_be_visible()
        self.assertIsNone(page.locator("[data-consent-map]").get_attribute("src"))
        self.accept(page)
        expect(page.locator(".map-external-link")).to_be_hidden()
        page.locator("[data-consent-map]").scroll_into_view_if_needed()
        page.wait_for_function("() => document.querySelector('[data-consent-map]').src.includes('yandex.ru')")
        self.open_settings(page)
        with page.expect_navigation(wait_until="load"):
            page.locator('#cookiePreferences [data-consent="reject"]').click()
        expect(page.locator(".map-external-link")).to_be_visible()
        self.assertIsNone(page.locator("[data-consent-map]").get_attribute("src"))

    def test_unpersisted_grant_cannot_load_analytics(self):
        context, page = self.tab()
        context.add_init_script("""for (const name of ['localStorage', 'sessionStorage']) {
          Object.defineProperty(window, name, {
            get() { throw new DOMException('Storage blocked', 'SecurityError'); }
          });
        }""")
        self.navigate(page)
        self.confirm_age(page)
        page.locator('#cookieNotice [data-consent="accept"]').click()
        expect(page.locator("#cookieNotice")).to_be_visible()
        self.assertFalse(self.metrika())
        page.locator('#cookieNotice [data-consent="reject"]').click()
        expect(page.locator("#cookieNotice")).to_be_hidden()
        self.assertFalse(self.metrika())
        self.assertEqual(self.errors, [])

    def test_unknown_or_corrupted_consent_never_loads_analytics(self):
        for value in (None, "", "null", "false", '"false"', "{broken",
                      '{"version":"2","analytics":"false","updatedAt":"2026-01-01T00:00:00.000Z"}',
                      '{"version":"1","analytics":true,"updatedAt":"2026-01-01T00:00:00.000Z"}',
                      '{"version":"2","analytics":true,"updatedAt":"1"}'):
            with self.subTest(value=value):
                context, page = self.tab()
                self.navigate(page)
                if value is not None:
                    page.evaluate("([key, value]) => localStorage.setItem(key, value)", [KEY, value])
                self.confirm_age(page)
                self.assertFalse(self.metrika())
                self.assert_clean(context, page)
        self.assertEqual(self.errors, [])

    def test_no_consent_does_not_scrub_old_tracking_data(self):
        context, page = self.tab()
        context.add_cookies([{"name": "_ym_d", "value": "legacy", "url": self.base}])
        context.add_init_script("if (!sessionStorage.getItem('seeded')) { "
                                "localStorage.setItem('_ym110732851_lsid', 'legacy'); "
                                "localStorage.setItem('_ym110732851:0_reqNum', '1'); "
                                "sessionStorage.setItem('_ym110732851:0_reqNum', '1'); "
                                "sessionStorage.setItem('seeded', '1'); }")
        self.navigate(page)
        self.confirm_age(page)
        self.assertTrue(any(c["name"] == "_ym_d" for c in context.cookies()))
        self.assertEqual(page.evaluate("localStorage.getItem('_ym110732851_lsid')"), "legacy")
        self.assertFalse(self.metrika())
        page.locator('#cookieNotice [data-consent="reject"]').click()
        self.assert_clean(context, page)
        other = context.new_page()
        self.watch(other)
        self.navigate(other, "/gallery")
        other.locator("#ageGateConfirm").click()
        expect(other.locator("#cookieNotice")).to_be_hidden()
        self.assertFalse(self.metrika())

    def test_revocation_while_tag_is_in_flight(self):
        context, page = self.tab()
        late_requests = []
        page.route("https://mc.yandex.ru/metrika/tag.js?*", lambda route: late_requests.append(route))
        self.navigate(page)
        self.confirm_age(page)
        with page.expect_request(lambda request: "/metrika/tag.js?" in request.url):
            page.locator('#cookieNotice [data-consent="accept"]').click()
        self.open_settings(page)
        with page.expect_navigation(wait_until="load"):
            page.locator('#cookiePreferences [data-consent="reject"]').click()
        self.assertEqual(len(late_requests), 1)
        late_requests[0].fulfill(content_type="text/javascript", body=TAG_FIXTURE)
        self.assertEqual(self.count_tags(), 1)
        self.assertFalse(any("/watch/" in url for url in self.metrika()))
        self.assert_clean(context, page)
        self.assertEqual(self.errors, [])

    def test_settings_links_require_a_published_cms_page(self):
        conn = self.app.conn
        save_public_page(conn, {"path": "/web-analytics-consent", "title": "Согласие на веб-аналитику"})
        context, page = self.tab()
        self.navigate(page)
        self.confirm_age(page)
        self.open_settings(page)
        panel = page.locator("#cookiePreferences")
        expect(panel.locator('a[href="/cookies"]')).to_have_count(1)
        expect(panel.locator('a[href="/privacy-policy"]')).to_have_count(1)
        expect(panel.locator('a[href="/web-analytics-consent"]')).to_have_count(0)
        expect(panel.get_by_text("Разрешая аналитические cookie", exact=False)).to_be_visible()
        expect(panel.locator("#cookieAnalytics")).not_to_be_checked()
        panel.locator("#cookieAnalytics").check()
        panel.get_by_role("button", name="Закрыть настройки").click()
        expect(panel).to_be_hidden()
        self.assertIsNone(page.evaluate(f"localStorage.getItem('{KEY}')"))
        self.assertFalse(self.metrika())
        self.assert_clean(context, page)
        self.open_settings(page)
        expect(panel.locator("#cookieAnalytics")).not_to_be_checked()

        entry = next(entry for entry in public_pages(conn, True) if entry["path"] == "/web-analytics-consent")
        save_public_page(conn, {"id": entry["id"], "title": entry["title"], "is_published": "1"})
        self.navigate(page)
        self.open_settings(page)
        expect(panel.get_by_role("link", name="согласие на обработку персональных данных для веб-аналитики")).to_have_attribute("href", "/web-analytics-consent")

    def test_mobile_controls_and_optional_screenshots(self):
        directory = os.getenv("STAMM_CONSENT_SCREENSHOTS")
        sizes = [(1920, 1080), (1440, 900), (1280, 800), (1024, 768),
                 (768, 900), (390, 844), (375, 812), (320, 640)]
        for width, height in sizes:
            with self.subTest(width=width, height=height):
                _, page = self.tab(viewport={"width": width, "height": height})
                self.navigate(page, "/visit")
                self.confirm_age(page)
                notice = page.locator("#cookieNotice")
                self.assertTrue(notice.evaluate("(el) => el.scrollWidth <= el.clientWidth"))
                for button in notice.get_by_role("button").all():
                    expect(button).to_be_in_viewport()
                size = "desktop" if width == 1440 else "mobile" if width == 390 else None
                if directory and size:
                    page.screenshot(path=Path(directory) / f"cookie-banner-{size}.png")
                self.open_settings(page)
                panel = page.locator("#cookiePreferences")
                self.assertTrue(panel.evaluate("(el) => el.scrollWidth <= el.clientWidth"))
                for button in panel.get_by_role("button").all():
                    button.scroll_into_view_if_needed()
                    expect(button).to_be_in_viewport()
                columns = panel.locator(".cookie-categories > div").all()
                first, second = [column.bounding_box() for column in columns]
                if width > 800:
                    self.assertAlmostEqual(first["y"], second["y"], delta=1)
                    self.assertGreater(second["x"], first["x"])
                else:
                    self.assertGreater(second["y"], first["y"])
                if directory and size:
                    page.screenshot(path=Path(directory) / f"cookie-settings-{size}.png")
                page.keyboard.press("Escape")
                expect(panel).to_be_hidden()
                self.assertFalse(self.metrika())
        self.assertEqual(self.errors, [])
