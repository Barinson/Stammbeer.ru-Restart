BEGIN;

CREATE TABLE public_pages (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    is_published INTEGER NOT NULL DEFAULT 0 CHECK (is_published IN (0, 1)),
    show_in_menu INTEGER NOT NULL DEFAULT 0 CHECK (show_in_menu IN (0, 1)),
    allow_indexing INTEGER NOT NULL DEFAULT 1 CHECK (allow_indexing IN (0, 1))
);

CREATE TABLE public_footer_links (
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL,
    page_id INTEGER REFERENCES public_pages(id) ON DELETE CASCADE,
    url TEXT,
    sort_order INTEGER NOT NULL DEFAULT 100,
    is_visible INTEGER NOT NULL DEFAULT 1 CHECK (is_visible IN (0, 1)),
    is_social INTEGER NOT NULL DEFAULT 0 CHECK (is_social IN (0, 1)),
    CHECK ((page_id IS NULL) <> (url IS NULL))
);

INSERT INTO public_pages (path, title) VALUES
    ('/privacy-policy', 'Политика конфиденциальности'),
    ('/cookies', 'Использование файлов cookie');

INSERT INTO public_footer_links (label, page_id, sort_order)
SELECT title, id, CASE path WHEN '/privacy-policy' THEN 10 ELSE 20 END FROM public_pages;
