import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from uuid import uuid4

from app.config import Settings
from app.main import StammApp
from app.modules.content.consent_journal import prune_events


class CookieConsentJournalTest(unittest.TestCase):
    def test_validation_duplicate_and_retention(self):
        with tempfile.TemporaryDirectory() as directory:
            app = StammApp(Settings("test", "test", "127.0.0.1", 0, str(Path(directory) / "db.sqlite"),
                                    "test-secret", "admin@example.test", "test", "https://example.test"))
            self.addCleanup(app.conn.close)
            server = ThreadingHTTPServer(("127.0.0.1", 0), app.handler_class())
            self.addCleanup(server.server_close)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            host = f"127.0.0.1:{server.server_port}"

            def post(payload, origin=f"http://{host}", content_type="application/json"):
                conn = http.client.HTTPConnection(host, timeout=5)
                try:
                    conn.request("POST", "/api/public/cookie-consent", json.dumps(payload),
                                 {"Origin": origin, "Content-Type": content_type})
                    response = conn.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    conn.close()

            event = {"eventId": str(uuid4()), "consentId": str(uuid4()), "version": "2",
                     "analytics": True, "type": "grant"}
            self.assertEqual(post(event, "https://other.example")[0], 403)
            self.assertEqual(post(event, content_type="text/plain")[0], 415)
            for invalid in ({"analytics": "true"}, {"version": "1"}, {"email": "not-allowed"},
                            {"eventId": "invalid"}, {"type": "revoke"}):
                self.assertEqual(post({**event, **invalid})[0], 400)
            self.assertEqual(post(event), (201, {"eventId": event["eventId"]}))
            self.assertEqual(post(event), (200, {"eventId": event["eventId"]}))
            self.assertEqual(post({**event, "consentId": str(uuid4())})[0], 409)
            self.assertEqual(app.conn.execute("SELECT COUNT(*) FROM cookie_consent_events").fetchone()[0], 1)
            app.conn.execute("UPDATE cookie_consent_events SET created_at='2000-01-01T00:00:00.000Z'")
            with app.conn:
                prune_events(app.conn, 30)
            self.assertEqual(app.conn.execute("SELECT COUNT(*) FROM cookie_consent_events").fetchone()[0], 0)
