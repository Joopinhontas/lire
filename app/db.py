"""The database: one SQLite file, one schema, created and migrated in one place.

`connect()` is what every module uses (through main.db()). The first connection of a process to a state folder
brings the file up to date: missing tables and columns are added, nothing is ever dropped or rewritten, so running
it twice changes nothing and a database from any earlier version (2.3.0 to 2.5.x included) opens as is. Five data steps
run with it, each only once by construction: members from before single sign-on subjects may be claimed once, grabs
and set-aside releases from before the history become its first events, series followed before 2.4.0 become
monitored series, the qBittorrent of the QBIT_* settings becomes the first download client, and each kind of 2.6.0
(books, audiobooks, magazines) gets its quality profile."""
import json
import os
import sqlite3
import time
from pathlib import Path

import kinds
from profiles import DEFAULT_PROFILE, KIND_PROFILES

_ready: set[str] = set()

TABLES = """
CREATE TABLE IF NOT EXISTS grabs (
    id INTEGER PRIMARY KEY, anilist_id INTEGER, series TEXT, folder TEXT, release TEXT,
    info_hash TEXT, volumes TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE NOT NULL, pw_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member', created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS failed (info_hash TEXT PRIMARY KEY, release TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS translations (key TEXT PRIMARY KEY, text TEXT NOT NULL, created_at REAL);
CREATE TABLE IF NOT EXISTS follows (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL, query TEXT, lang TEXT NOT NULL, variant TEXT,
    title TEXT, cover TEXT, baseline INTEGER NOT NULL DEFAULT 0, user_id INTEGER, created_at REAL,
    last_check REAL NOT NULL DEFAULT 0, last_result TEXT, UNIQUE(kind, ref, lang));
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, query TEXT,
    lang TEXT NOT NULL, title TEXT, cover TEXT, keys TEXT NOT NULL, volumes TEXT, size INTEGER,
    status TEXT NOT NULL DEFAULT 'pending', reason TEXT, created_at REAL NOT NULL, decided_at REAL,
    decided_by INTEGER, result TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT,
    link TEXT, created_at REAL NOT NULL, read_at REAL);
CREATE INDEX IF NOT EXISTS notifications_user ON notifications (user_id, id);
CREATE TABLE IF NOT EXISTS tidy_restore (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, lang TEXT NOT NULL, folder TEXT NOT NULL, data TEXT NOT NULL,
    created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS anilist_links (
    user_id INTEGER PRIMARY KEY, anilist_id INTEGER NOT NULL, username TEXT NOT NULL, lang TEXT NOT NULL,
    sync INTEGER NOT NULL DEFAULT 0, seen TEXT, pending TEXT, last_sync REAL NOT NULL DEFAULT 0,
    last_result TEXT, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS series_monitor (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL, lang TEXT NOT NULL, title TEXT, cover TEXT,
    query TEXT, monitored INTEGER NOT NULL DEFAULT 0, monitor_new INTEGER NOT NULL DEFAULT 1, variant TEXT,
    profile_id INTEGER, folder TEXT, card TEXT, names TEXT, status TEXT, total INTEGER, kavita_id INTEGER,
    user_id INTEGER, added_at REAL, refreshed_at REAL NOT NULL DEFAULT 0, searched_at REAL NOT NULL DEFAULT 0,
    last_result TEXT, loose INTEGER NOT NULL DEFAULT 0, UNIQUE(kind, ref, lang));
CREATE TABLE IF NOT EXISTS series_volumes (
    series_id INTEGER NOT NULL, number INTEGER NOT NULL, monitored INTEGER NOT NULL DEFAULT 1,
    release_date TEXT, has_file INTEGER NOT NULL DEFAULT 0, file TEXT, fmt TEXT, source TEXT, grabbed_at REAL,
    PRIMARY KEY (series_id, number));
CREATE TABLE IF NOT EXISTS upgrades (
    id INTEGER PRIMARY KEY, series_id INTEGER NOT NULL, number INTEGER NOT NULL, old_file TEXT, old_fmt TEXT,
    info_hash TEXT, release TEXT, status TEXT NOT NULL DEFAULT 'grabbed', created_at REAL, done_at REAL);
CREATE TABLE IF NOT EXISTS quality_profiles (
    id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, formats TEXT NOT NULL, cutoff TEXT NOT NULL,
    upgrades INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT 'digital',
    min_seeders INTEGER NOT NULL DEFAULT 1, min_mb REAL NOT NULL DEFAULT 0, max_mb REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS release_profiles (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, required TEXT NOT NULL DEFAULT '[]',
    ignored TEXT NOT NULL DEFAULT '[]', preferred TEXT NOT NULL DEFAULT '[]', enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS release_dates (key TEXT PRIMARY KEY, data TEXT, fetched_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS ical_tokens (
    user_id INTEGER PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS connections (
    id INTEGER PRIMARY KEY, user_id INTEGER, kind TEXT NOT NULL, name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1, events TEXT NOT NULL DEFAULT '[]', config TEXT NOT NULL DEFAULT '{}',
    lang TEXT, created_at REAL NOT NULL, last_at REAL, last_ok INTEGER, last_detail TEXT);
CREATE TABLE IF NOT EXISTS import_rules (
    key TEXT PRIMARY KEY, kind TEXT NOT NULL, lang TEXT NOT NULL, series_id INTEGER, anilist_id INTEGER,
    folder TEXT NOT NULL, title TEXT, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS paper_series (
    user_id INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, lang TEXT NOT NULL, title TEXT, cover TEXT,
    query TEXT, variant TEXT, known INTEGER NOT NULL DEFAULT 0, digital INTEGER NOT NULL DEFAULT 0, updated_at REAL,
    PRIMARY KEY (user_id, kind, ref, lang));
CREATE TABLE IF NOT EXISTS paper_volumes (
    user_id INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, lang TEXT NOT NULL, number INTEGER NOT NULL,
    PRIMARY KEY (user_id, kind, ref, lang, number));
CREATE TABLE IF NOT EXISTS list_imports (user_id INTEGER PRIMARY KEY, data TEXT NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS client_items (
    client_id INTEGER NOT NULL, remote_id TEXT NOT NULL, info_hash TEXT, category TEXT, tags TEXT, save_path TEXT,
    moved_to TEXT, added_at REAL, PRIMARY KEY (client_id, remote_id));
CREATE TABLE IF NOT EXISTS author_follows (
    id INTEGER PRIMARY KEY, ref TEXT NOT NULL, name TEXT, photo TEXT, lang TEXT NOT NULL,
    ebook INTEGER NOT NULL DEFAULT 1, audiobook INTEGER NOT NULL DEFAULT 0, since TEXT NOT NULL,
    user_id INTEGER, created_at REAL NOT NULL, last_check REAL NOT NULL DEFAULT 0, last_result TEXT,
    UNIQUE(ref, lang));
CREATE TABLE IF NOT EXISTS feed_items (
    url TEXT PRIMARY KEY, series_id INTEGER, number INTEGER, status TEXT, size INTEGER, fetched_at REAL);
CREATE TABLE IF NOT EXISTS release_hashes (release_id TEXT PRIMARY KEY, info_hash TEXT NOT NULL, created_at REAL);
CREATE TABLE IF NOT EXISTS packed_pages (info_hash TEXT, folder TEXT, created_at REAL, PRIMARY KEY (info_hash, folder));
"""
# Download clients (dlclients.py). Empty url / username / secret of a qBittorrent client mean the QBIT_* settings,
# empty categories and folders mean Lire's own (Settings > Media management, Download clients).
CLIENTS = """
CREATE TABLE download_clients (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
    priority INTEGER NOT NULL DEFAULT 1, url TEXT, username TEXT, secret TEXT, manga_category TEXT,
    comics_category TEXT, manga_root TEXT, comics_root TEXT, created_at REAL);
"""
HISTORY = """
CREATE TABLE history (
    id INTEGER PRIMARY KEY, at REAL NOT NULL, event TEXT NOT NULL, kind TEXT, ref TEXT, lang TEXT,
    series TEXT, volumes TEXT, release TEXT, info_hash TEXT, user_id INTEGER, details TEXT);
CREATE INDEX history_at ON history (at);
INSERT INTO history (at, event, kind, ref, series, volumes, release, info_hash, user_id, details)
    SELECT created_at, 'grabbed', CASE WHEN anilist_id IS NULL THEN 'comics' ELSE 'manga' END,
           CAST(anilist_id AS TEXT), series, volumes, release, info_hash, user_id, '{"backfill": true}' FROM grabs;
INSERT INTO history (at, event, series, release, info_hash, details)
    SELECT f.created_at, 'blocklisted', (SELECT g.series FROM grabs g WHERE g.info_hash = f.info_hash
           ORDER BY g.id DESC LIMIT 1), f.release, f.info_hash, '{"backfill": true}' FROM failed f;
"""
# Columns added to tables that older databases already have.
COLUMNS = (("grabs", "user_id", "INTEGER"), ("grabs", "cover", "TEXT"), ("users", "session_version", "INTEGER NOT NULL DEFAULT 1"),
           ("users", "kavita_key", "TEXT"), ("users", "oidc_sub", "TEXT"),
           ("users", "trusted", "INTEGER NOT NULL DEFAULT 0"),
           ("series_monitor", "loose", "INTEGER NOT NULL DEFAULT 0"),  # databases of 2.4.0 development builds
           ("users", "komga_key", "TEXT"), ("users", "reader", "TEXT"),  # 2.5.0: Komga, the reader each person picks
           ("users", "sso_email", "TEXT"),
           ("users", "komga_twin", "TEXT"),  # the provider-email Komga account Lire made itself
           # 2.6.0: books, audiobooks and magazines
           ("series_monitor", "author_ref", "TEXT"),  # the followed author a book row came from
           ("users", "abs_id", "TEXT"),  # the Audiobookshelf account Lire made for this person
           ("quality_profiles", "kind", "TEXT"),  # the kind a profile Lire made belongs to (NULL: any)
           # 3.5.0: reading progress sent to AniList (anilist_progress.py)
           ("anilist_links", "code", "TEXT"), ("anilist_links", "code_ends", "REAL"),
           ("anilist_links", "send", "INTEGER NOT NULL DEFAULT 0"), ("anilist_links", "sent", "TEXT"),
           ("anilist_links", "send_result", "TEXT"))
# Download clients have a category and a save folder per kind (dlclients.SHELVES); the first two come with the
# table itself, the others are added here when the table is older than them.
CLIENT_COLUMNS = tuple((f"{k}_{c}", "TEXT") for k in kinds.NAMES for c in ("category", "root"))
# Where Lire finds the finished files of a client that does not save into the library (completed.py)
CLIENT_COLUMNS += tuple((f"{k}_completed", "TEXT") for k in kinds.NAMES)
CLIENT_COLUMNS += (("tags_in_lire", "INTEGER"),)  # qBittorrent only shows the tag 'lire' (dlclients)


def columns(con, table) -> set:
    return {row[1] for row in con.execute(f"PRAGMA table_info({table})")}


def adopt_follows(con) -> int:
    """Series followed before 2.4.0 become monitored series: owned volumes up to the follow's baseline are listed
    unmonitored (a follow never grabbed old gaps), everything after it is monitored. The follows stay untouched."""
    rows = con.execute("""SELECT f.kind, f.ref, f.query, f.lang, f.variant, f.title, f.cover, f.baseline, f.user_id,
                          f.created_at FROM follows f LEFT JOIN series_monitor s
                          ON s.kind = f.kind AND s.ref = f.ref AND s.lang = f.lang WHERE s.id IS NULL""").fetchall()
    for kind, ref, query, lang, variant, title, cover, baseline, uid, created in rows:
        sid = con.execute("INSERT INTO series_monitor (kind, ref, lang, title, cover, query, monitored, variant, "
                          "user_id, added_at) VALUES (?,?,?,?,?,?,1,?,?,?)",
                          (kind, ref, lang, title, cover, query, variant, uid, created or time.time())).lastrowid
        con.executemany("INSERT OR IGNORE INTO series_volumes (series_id, number, monitored) VALUES (?,?,0)",
                        [(sid, n) for n in range(1, min(baseline or 0, 400) + 1)])
    return len(rows)


def adopt_qbittorrent(con) -> int:
    """The qBittorrent of a 2.4 installation (QBIT_URL in the environment or saved in Settings) becomes the first
    download client. Its fields stay empty so it keeps following those settings."""
    saved = con.execute("SELECT 1 FROM settings WHERE key = 'download.qbit_url'").fetchone()
    if not (os.environ.get("QBIT_URL") or saved):
        return 0
    con.execute("INSERT INTO download_clients (name, kind, enabled, priority, created_at) VALUES (?,?,1,1,?)",
                ("qBittorrent", "qbittorrent", time.time()))
    return 1


def add_kind_profiles(con) -> list:
    """The quality profile of each kind that names one (profiles.KIND_PROFILES), once per kind: inserted when no
    profile has its name, then remembered in the settings, so one the admin deletes is not brought back."""
    row = con.execute("SELECT value FROM settings WHERE key = 'db.kind_profiles'").fetchone()
    before = json.loads(row[0]) if row else []
    done, added = list(before), []
    for kind, p in KIND_PROFILES.items():
        if kind in done:
            continue
        if not con.execute("SELECT 1 FROM quality_profiles WHERE name = ?", (p["name"],)).fetchone():
            con.execute("INSERT INTO quality_profiles (name, formats, cutoff, upgrades, source, min_seeders, min_mb, "
                        "max_mb, kind) VALUES (?,?,?,?,?,?,?,?,?)",
                        (p["name"], json.dumps(p["formats"]), p["cutoff"], int(p["upgrades"]), p["source"],
                         p["min_seeders"], p["min_mb"], p["max_mb"], kind))
            added.append(kind)
        done.append(kind)
    if done != before:
        con.execute("INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES ('db.kind_profiles', ?, ?)",
                    (json.dumps(done), time.time()))
    return added


def migrate(con):
    con.executescript(TABLES)
    for table, column, kind in COLUMNS:
        if column not in columns(con, table):
            con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    con.execute("CREATE INDEX IF NOT EXISTS series_monitor_author ON series_monitor (author_ref) "
                "WHERE author_ref IS NOT NULL")
    if "sso_legacy" not in columns(con, "users"):  # members from before subject linking may be claimed once
        con.execute("ALTER TABLE users ADD COLUMN sso_legacy INTEGER NOT NULL DEFAULT 0")
        con.execute("UPDATE users SET sso_legacy = 1 WHERE role != 'admin'")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_oidc_sub ON users (oidc_sub) WHERE oidc_sub IS NOT NULL")
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'history'").fetchone():
        con.executescript(HISTORY)
    if not con.execute("SELECT 1 FROM quality_profiles").fetchone():
        p = DEFAULT_PROFILE
        con.execute("INSERT INTO quality_profiles (name, formats, cutoff, upgrades, source, min_seeders, min_mb, max_mb) "
                    "VALUES (?,?,?,?,?,?,?,?)", (p["name"], json.dumps(p["formats"]), p["cutoff"], int(p["upgrades"]),
                                                 p["source"], p["min_seeders"], p["min_mb"], p["max_mb"]))
    add_kind_profiles(con)
    adopt_follows(con)
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'download_clients'").fetchone():
        con.executescript(CLIENTS)  # once: a client the admin removes later is not brought back
        adopt_qbittorrent(con)
    for column, kind in CLIENT_COLUMNS:
        if column not in columns(con, "download_clients"):
            con.execute(f"ALTER TABLE download_clients ADD COLUMN {column} {kind}")
    con.commit()


def connect(state_dir: Path):
    state_dir.mkdir(parents=True, exist_ok=True)
    path = state_dir / "lire.db"
    if not path.exists():  # password hashes and reader keys: owner only (journals inherit it)
        path.touch(mode=0o600)
    con = sqlite3.connect(path)
    if str(path) not in _ready:
        migrate(con)
        _ready.add(str(path))
    return con


def reset():
    """Forget which files are up to date (after a restore: the file may come from an older version)."""
    _ready.clear()
