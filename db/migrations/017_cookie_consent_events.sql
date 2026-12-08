CREATE TABLE cookie_consent_events (
    event_id TEXT PRIMARY KEY NOT NULL,
    consent_id TEXT NOT NULL,
    version TEXT NOT NULL,
    analytics INTEGER NOT NULL CHECK (analytics IN (0, 1)),
    event_type TEXT NOT NULL CHECK (event_type IN ('grant', 'refuse', 'change', 'revoke')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX cookie_consent_events_created_at ON cookie_consent_events (created_at);
CREATE INDEX cookie_consent_events_consent_id ON cookie_consent_events (consent_id);
