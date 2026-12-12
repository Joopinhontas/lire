-- A Lire 2.5.0 database: the schema 2.5.0's db.migrate leaves (dumped from it), with rows a real install holds.
CREATE TABLE anilist_links (
    user_id INTEGER PRIMARY KEY, anilist_id INTEGER NOT NULL, username TEXT NOT NULL, lang TEXT NOT NULL,
    sync INTEGER NOT NULL DEFAULT 0, seen TEXT, pending TEXT, last_sync REAL NOT NULL DEFAULT 0,
    last_result TEXT, created_at REAL NOT NULL);
CREATE TABLE client_items (
    client_id INTEGER NOT NULL, remote_id TEXT NOT NULL, info_hash TEXT, category TEXT, tags TEXT, save_path TEXT,
    moved_to TEXT, added_at REAL, PRIMARY KEY (client_id, remote_id));
CREATE TABLE connections (
    id INTEGER PRIMARY KEY, user_id INTEGER, kind TEXT NOT NULL, name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1, events TEXT NOT NULL DEFAULT '[]', config TEXT NOT NULL DEFAULT '{}',
    lang TEXT, created_at REAL NOT NULL, last_at REAL, last_ok INTEGER, last_detail TEXT);
CREATE TABLE download_clients (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
    priority INTEGER NOT NULL DEFAULT 1, url TEXT, username TEXT, secret TEXT, manga_category TEXT,
    comics_category TEXT, manga_root TEXT, comics_root TEXT, created_at REAL);
CREATE TABLE failed (info_hash TEXT PRIMARY KEY, release TEXT, created_at REAL);
CREATE TABLE follows (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL, query TEXT, lang TEXT NOT NULL, variant TEXT,
    title TEXT, cover TEXT, baseline INTEGER NOT NULL DEFAULT 0, user_id INTEGER, created_at REAL,
    last_check REAL NOT NULL DEFAULT 0, last_result TEXT, UNIQUE(kind, ref, lang));
CREATE TABLE grabs (
    id INTEGER PRIMARY KEY, anilist_id INTEGER, series TEXT, folder TEXT, release TEXT,
    info_hash TEXT, volumes TEXT, created_at REAL, user_id INTEGER);
CREATE TABLE history (
    id INTEGER PRIMARY KEY, at REAL NOT NULL, event TEXT NOT NULL, kind TEXT, ref TEXT, lang TEXT,
    series TEXT, volumes TEXT, release TEXT, info_hash TEXT, user_id INTEGER, details TEXT);
CREATE TABLE ical_tokens (
    user_id INTEGER PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL, created_at REAL NOT NULL);
CREATE TABLE import_rules (
    key TEXT PRIMARY KEY, kind TEXT NOT NULL, lang TEXT NOT NULL, series_id INTEGER, anilist_id INTEGER,
    folder TEXT NOT NULL, title TEXT, created_at REAL NOT NULL);
CREATE TABLE notifications (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT,
    link TEXT, created_at REAL NOT NULL, read_at REAL);
CREATE TABLE quality_profiles (
    id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, formats TEXT NOT NULL, cutoff TEXT NOT NULL,
    upgrades INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT 'digital',
    min_seeders INTEGER NOT NULL DEFAULT 1, min_mb REAL NOT NULL DEFAULT 0, max_mb REAL NOT NULL DEFAULT 0);
CREATE TABLE release_dates (key TEXT PRIMARY KEY, data TEXT, fetched_at REAL NOT NULL);
CREATE TABLE release_profiles (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, required TEXT NOT NULL DEFAULT '[]',
    ignored TEXT NOT NULL DEFAULT '[]', preferred TEXT NOT NULL DEFAULT '[]', enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE requests (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, query TEXT,
    lang TEXT NOT NULL, title TEXT, cover TEXT, keys TEXT NOT NULL, volumes TEXT, size INTEGER,
    status TEXT NOT NULL DEFAULT 'pending', reason TEXT, created_at REAL NOT NULL, decided_at REAL,
    decided_by INTEGER, result TEXT);
CREATE TABLE series_monitor (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL, lang TEXT NOT NULL, title TEXT, cover TEXT,
    query TEXT, monitored INTEGER NOT NULL DEFAULT 0, monitor_new INTEGER NOT NULL DEFAULT 1, variant TEXT,
    profile_id INTEGER, folder TEXT, card TEXT, names TEXT, status TEXT, total INTEGER, kavita_id INTEGER,
    user_id INTEGER, added_at REAL, refreshed_at REAL NOT NULL DEFAULT 0, searched_at REAL NOT NULL DEFAULT 0,
    last_result TEXT, loose INTEGER NOT NULL DEFAULT 0, UNIQUE(kind, ref, lang));
CREATE TABLE series_volumes (
    series_id INTEGER NOT NULL, number INTEGER NOT NULL, monitored INTEGER NOT NULL DEFAULT 1,
    release_date TEXT, has_file INTEGER NOT NULL DEFAULT 0, file TEXT, fmt TEXT, source TEXT, grabbed_at REAL,
    PRIMARY KEY (series_id, number));
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL);
CREATE TABLE tidy_restore (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, lang TEXT NOT NULL, folder TEXT NOT NULL, data TEXT NOT NULL,
    created_at REAL NOT NULL);
CREATE TABLE translations (key TEXT PRIMARY KEY, text TEXT NOT NULL, created_at REAL);
CREATE TABLE upgrades (
    id INTEGER PRIMARY KEY, series_id INTEGER NOT NULL, number INTEGER NOT NULL, old_file TEXT, old_fmt TEXT,
    info_hash TEXT, release TEXT, status TEXT NOT NULL DEFAULT 'grabbed', created_at REAL, done_at REAL);
CREATE TABLE users (
    id INTEGER PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE NOT NULL, pw_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member', created_at REAL NOT NULL, session_version INTEGER NOT NULL DEFAULT 1, kavita_key TEXT, oidc_sub TEXT, trusted INTEGER NOT NULL DEFAULT 0, komga_key TEXT, reader TEXT, sso_email TEXT, komga_twin TEXT, sso_legacy INTEGER NOT NULL DEFAULT 0);
CREATE INDEX notifications_user ON notifications (user_id, id);
CREATE UNIQUE INDEX users_oidc_sub ON users (oidc_sub) WHERE oidc_sub IS NOT NULL;
CREATE INDEX history_at ON history (at);
INSERT INTO users (id, username, pw_hash, role, created_at, kavita_key, trusted, komga_key, reader, sso_email, sso_legacy) VALUES
    (1, 'admin', 'scrypt$00$00', 'admin', 1, 'k-admin', 0, NULL, 'kavita', NULL, 0),
    (2, 'ami', 'scrypt$00$00', 'member', 2, NULL, 1, 'km-ami', 'komga', 'ami@example.org', 1);
INSERT INTO quality_profiles (id, name, formats, cutoff, upgrades, source, min_seeders, min_mb, max_mb) VALUES
    (1, 'Standard', '["cbz", "cbr", "pdf", "epub"]', 'epub', 0, 'digital', 1, 0, 0),
    (2, 'Scans', '["cbz", "cbr"]', 'cbz', 1, 'scan', 2, 5, 400);
INSERT INTO series_monitor (id, kind, ref, lang, title, query, monitored, variant, profile_id, folder, card, names,
    status, total, kavita_id, user_id, added_at, refreshed_at, searched_at, loose) VALUES
    (1, 'manga', '30002', 'fr', 'Berserk', 'berserk', 1, 'Standard', 2, 'Berserk', '{"id": 30002}', '["Berserk"]',
     'RELEASING', NULL, 11, 2, 100, 200, 300, 0),
    (2, 'comics', 'blacksad', 'fr', 'Blacksad', '', 0, NULL, NULL, 'Blacksad', NULL, NULL, NULL, NULL, 12, 1, 150, 0, 0, 0);
INSERT INTO series_volumes (series_id, number, monitored, release_date, has_file, file, fmt, source, grabbed_at) VALUES
    (1, 1, 1, '1990-01-01', 1, 'Berserk T01.cbz', 'cbz', 'kavita', 110), (1, 42, 1, '2026-07-03', 0, NULL, NULL, NULL, NULL),
    (2, 1, 0, NULL, 1, 'Blacksad T01.cbz', 'cbz', 'kavita', NULL);
INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id) VALUES
    (30002, 'Berserk', 'Berserk', 'Berserk T01', 'aa', '1', 100, 2);
INSERT INTO history (at, event, kind, ref, lang, series, volumes, release, info_hash, user_id, details) VALUES
    (100, 'grabbed', 'manga', '30002', 'fr', 'Berserk', '1', 'Berserk T01', 'aa', 2, '{}');
INSERT INTO requests (user_id, kind, ref, lang, title, keys, created_at) VALUES (2, 'manga', '30002', 'fr', 'Berserk', '[]', 7);
INSERT INTO settings (key, value, updated_at) VALUES ('download.manga_category', '"mangas"', 5), ('media.rename', 'true', 5);
INSERT INTO download_clients (id, name, kind, enabled, priority, url, username, secret, manga_category,
    comics_category, manga_root, comics_root, created_at) VALUES
    (1, 'qBittorrent', 'qbittorrent', 1, 1, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 1),
    (2, 'Seedbox', 'transmission', 1, 2, 'http://tr:9091', 'u', 'tr-secret', 'manga-x', 'bd', '/dl/manga', NULL, 2);
INSERT INTO connections (user_id, kind, name, created_at) VALUES (NULL, 'ntfy', 'phone', 1);
INSERT INTO import_rules (key, kind, lang, folder, created_at) VALUES ('hana saga', 'manga', 'fr', 'Hana Saga', 1);
INSERT INTO release_dates (key, data, fetched_at) VALUES ('gb:fr:Standard:berserk', '{"42": "2026-07-03"}', 9);
