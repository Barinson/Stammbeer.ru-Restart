import re
import sqlite3

DEFAULT_CONSENT_VERSION = "2"
DEFAULT_CONSENT_DAYS = 180
CONSENT_EVENT_PATH = "/api/public/cookie-consent"
UUID4 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")


def consent_version(value: str) -> str:
    return value if re.fullmatch(r"[a-zA-Z0-9._-]{1,32}", value) else DEFAULT_CONSENT_VERSION


def positive_days(value: str, default: int = 0) -> int:
    if re.fullmatch(r"[0-9]{1,4}", value) and int(value) > 0:
        return int(value)
    return default


def prune_events(conn: sqlite3.Connection, days: int) -> None:
    if days:
        conn.execute(
            "DELETE FROM cookie_consent_events WHERE created_at < strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)",
            (f"-{days} days",),
        )


def record_event(conn: sqlite3.Connection, payload: dict, retention_days: int) -> int:
    if payload.keys() != {"eventId", "consentId", "version", "analytics", "type"}:
        return 400
    event_id, consent_id = payload["eventId"], payload["consentId"]
    if not all(isinstance(value, str) and UUID4.fullmatch(value) for value in (event_id, consent_id)):
        return 400
    analytics, event_type = payload["analytics"], payload["type"]
    if type(analytics) is not bool or not isinstance(event_type, str):
        return 400
    if event_type not in {"grant", "refuse", "change", "revoke"}:
        return 400
    if (event_type == "grant" and not analytics) or (event_type in {"refuse", "revoke"} and analytics):
        return 400

    with conn:
        conn.execute("BEGIN IMMEDIATE")
        setting = conn.execute("SELECT value FROM site_content_settings WHERE key = 'site_cookie_consent_version'").fetchone()
        version = consent_version(setting["value"]) if setting else DEFAULT_CONSENT_VERSION
        if payload["version"] != version:
            return 400
        values = (consent_id, version, int(analytics), event_type)
        inserted = conn.execute(
            """INSERT INTO cookie_consent_events (event_id, consent_id, version, analytics, event_type)
               VALUES (?, ?, ?, ?, ?) ON CONFLICT(event_id) DO NOTHING""",
            (event_id, *values),
        )
        if not inserted.rowcount:
            existing = conn.execute(
                "SELECT consent_id, version, analytics, event_type FROM cookie_consent_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            return 200 if tuple(existing) == values else 409
        prune_events(conn, retention_days)
    return 201
