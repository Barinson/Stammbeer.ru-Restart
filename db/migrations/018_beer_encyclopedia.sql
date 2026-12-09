BEGIN;

CREATE TABLE IF NOT EXISTS encyclopedia_styles (
    id INTEGER PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    details TEXT NOT NULL,
    published INTEGER NOT NULL,
    listed INTEGER NOT NULL,
    sort_order INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS encyclopedia_beers (
    id INTEGER PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    style_id INTEGER REFERENCES encyclopedia_styles(id) ON DELETE RESTRICT,
    exact_style TEXT NOT NULL,
    details TEXT NOT NULL,
    published INTEGER NOT NULL,
    listed INTEGER NOT NULL,
    archived INTEGER NOT NULL,
    recommended INTEGER NOT NULL,
    allow_indexing INTEGER NOT NULL,
    sort_order INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS encyclopedia_beers_style ON encyclopedia_beers(style_id);

-- Only published addresses enter the registry. Historical addresses remain reserved.
CREATE TABLE IF NOT EXISTS encyclopedia_beer_urls (
    slug TEXT PRIMARY KEY NOT NULL,
    beer_id INTEGER NOT NULL REFERENCES encyclopedia_beers(id) ON DELETE RESTRICT
);

COMMIT;
