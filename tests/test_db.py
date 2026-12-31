"""The schema and its migration: a database written by 2.3.0 must open, keep everything and gain the new tables."""
import sqlite3
from pathlib import Path

from conftest import fresh_app

# What 2.3.0 creates (main.db() and features.py of that version), with rows a real install would hold.
V230 = """
CREATE TABLE grabs (id INTEGER PRIMARY KEY, anilist_id INTEGER, series TEXT, folder TEXT, release TEXT,
    info_hash TEXT, volumes TEXT, created_at REAL, user_id INTEGER);
CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE NOT NULL, pw_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member', created_at REAL NOT NULL, session_version INTEGER NOT NULL DEFAULT 1,
    kavita_key TEXT, oidc_sub TEXT, sso_legacy INTEGER NOT NULL DEFAULT 0, trusted INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX users_oidc_sub ON users (oidc_sub) WHERE oidc_sub IS NOT NULL;
CREATE TABLE failed (info_hash TEXT PRIMARY KEY, release TEXT, created_at REAL);
CREATE TABLE translations (key TEXT PRIMARY KEY, text TEXT NOT NULL, created_at REAL);
CREATE TABLE follows (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL, query TEXT, lang TEXT NOT NULL,
    variant TEXT, title TEXT, cover TEXT, baseline INTEGER NOT NULL DEFAULT 0, user_id INTEGER, created_at REAL,
    last_check REAL NOT NULL DEFAULT 0, last_result TEXT, UNIQUE(kind, ref, lang));
CREATE TABLE requests (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL,
    query TEXT, lang TEXT NOT NULL, title TEXT, cover TEXT, keys TEXT NOT NULL, volumes TEXT, size INTEGER,
    status TEXT NOT NULL DEFAULT 'pending', reason TEXT, created_at REAL NOT NULL, decided_at REAL,
    decided_by INTEGER, result TEXT);
INSERT INTO users (username, pw_hash, role, created_at, sso_legacy, trusted) VALUES
    ('admin', 'scrypt$00$00', 'admin', 1, 0, 0), ('ami', 'scrypt$00$00', 'member', 2, 1, 1);
INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id) VALUES
    (30002, 'Berserk', 'Berserk', 'Berserk T01', 'aa', '1', 100, 2), (NULL, 'Blacksad', 'Blacksad', 'Blacksad T01', 'bb', '1', 150, 1);
INSERT INTO failed (info_hash, release, created_at) VALUES ('aa', 'Berserk T01', 200);
INSERT INTO follows (kind, ref, query, lang, variant, title, baseline, user_id, created_at) VALUES
    ('manga', '30002', 'berserk', 'fr', 'Perfect', 'Berserk', 3, 2, 5), ('comics', 'blacksad', '', 'fr', NULL, 'Blacksad', 0, 1, 6);
INSERT INTO requests (user_id, kind, ref, lang, title, keys, created_at) VALUES (2, 'manga', '30002', 'fr', 'Berserk', '[]', 7);
"""


def dump(con):
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
    return {t: con.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in tables}


def test_a_2_3_0_database_opens_keeps_everything_and_migrates_once(tmp_path, monkeypatch):
    old = sqlite3.connect(tmp_path / "lire.db")
    old.executescript(V230)
    before = dump(old)
    old.close()
    main = fresh_app(monkeypatch, tmp_path)
    import db
    import monitor
    with main.db() as con:
        after = dump(con)
    for table in before:  # nothing rewritten, nothing lost, no second admin (new columns only come after)
        assert [row[:len(old_row)] for row, old_row in zip(after[table], before[table])] == before[table], table
        assert len(after[table]) == len(before[table]), table
    assert [(h[2], h[6], h[10]) for h in after["history"]] == [
        ("grabbed", "Berserk", 2), ("grabbed", "Blacksad", 1), ("blocklisted", "Berserk", None)]
    series = {s["title"]: s for s in monitor.series_rows()}
    berserk, blacksad = series["Berserk"], series["Blacksad"]
    assert berserk["monitored"] and berserk["variant"] == "Perfect" and berserk["user_id"] == 2 and berserk["query"] == "berserk"
    assert [(v["number"], v["monitored"]) for v in monitor.volume_rows(berserk["id"])] == [(1, 0), (2, 0), (3, 0)]
    assert blacksad["kind"] == "comics" and blacksad["monitored"] and not monitor.volume_rows(blacksad["id"])
    assert [(p[1], p[-1]) for p in after["quality_profiles"]] == [  # Standard, then the 2.6 kinds' own
        ("Standard", None), ("Ebook", "book"), ("Audiobook", "audiobook"), ("Magazine", "magazine")]
    assert not after["notifications"] and after["connections"] == []

    db.reset()  # a second start (or a restore of the same file): nothing changes
    with main.db() as con:
        assert dump(con) == after
        assert db.adopt_follows(con) == 0


def test_restoring_an_older_backup_brings_it_up_to_date(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path / "state")
    import monitor
    import system
    backup = tmp_path / "lire-20260101-000000.db"
    old = sqlite3.connect(backup)
    old.executescript(V230)
    old.close()
    system.restore(backup)
    assert [s["title"] for s in monitor.series_rows("ORDER BY title")] == ["Berserk", "Blacksad"]  # tables are back
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 3


# The users table as 2.4.2 leaves it (columns in the order older versions added them).
V242_USERS = """
CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE NOT NULL, pw_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member', created_at REAL NOT NULL, session_version INTEGER NOT NULL DEFAULT 1,
    kavita_key TEXT, oidc_sub TEXT, trusted INTEGER NOT NULL DEFAULT 0, sso_legacy INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX users_oidc_sub ON users (oidc_sub) WHERE oidc_sub IS NOT NULL;
INSERT INTO users (username, pw_hash, role, created_at, kavita_key, trusted) VALUES
    ('admin', 'scrypt$00$00', 'admin', 1, NULL, 0), ('ami', 'scrypt$00$00', 'member', 2, 'k-ami', 1);
"""


def test_a_2_4_database_gains_the_reader_columns_in_place(tmp_path, monkeypatch):
    """2.5.0 adds each person's reader choice, their Komga key and the email their provider vouched for: a 2.4.x
    database opens as is, every account reads in the default reader, and a second start changes nothing."""
    old = sqlite3.connect(tmp_path / "lire.db")
    old.executescript(V242_USERS)
    before = dump(old)["users"]
    old.close()
    main = fresh_app(monkeypatch, tmp_path)
    import db
    with main.db() as con:
        cols = [row[1] for row in con.execute("PRAGMA table_info(users)")]
        rows = con.execute("SELECT * FROM users ORDER BY id").fetchall()
        assert [row[:10] for row in rows] == before  # nothing rewritten
        assert {"komga_key", "reader", "sso_email"} <= set(cols)
        assert con.execute("SELECT komga_key, reader, sso_email FROM users").fetchall() == [(None, None, None)] * 2
        after = dump(con)
    db.reset()
    with main.db() as con:
        assert dump(con) == after
    ami = main.get_user_by_id(2)
    assert ami["reader"] == "kavita" and ami["reader_key"] == "k-ami" and ami["komga_key"] is None


def test_a_2_4_2_database_gains_the_connections_table_in_place(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path)
    import db
    with main.db() as con:  # what 2.4.2 left: everything but the connections table
        con.execute("DROP TABLE connections")
        con.execute("INSERT INTO settings (key, value, updated_at) VALUES ('connect.grabbed', 'false', 0)")
        before = dump(con)
    db.reset()
    with main.db() as con:
        after = dump(con)
        assert after["connections"] == [] and {k: v for k, v in after.items() if k != "connections"} == before
        con.execute("INSERT INTO connections (kind, name, created_at) VALUES ('ntfy', 'phone', 1)")
        kept = dump(con)
    db.reset()  # a second start changes nothing
    with main.db() as con:
        assert dump(con) == kept
        assert [r[1] for r in con.execute("PRAGMA table_info(connections)")][:4] == ["id", "user_id", "kind", "name"]


def test_manual_import_rules_table_is_added_once(tmp_path, monkeypatch):
    old = sqlite3.connect(tmp_path / "lire.db")
    old.executescript(V230)
    old.close()
    main = fresh_app(monkeypatch, tmp_path)
    import db
    with main.db() as con:
        con.execute("INSERT INTO import_rules (key, kind, lang, folder, created_at) VALUES ('hana saga', 'manga', 'fr', "
                    "'Hana Saga', 1)")
    db.reset()
    with main.db() as con:  # a second start keeps the rule
        assert con.execute("SELECT key, folder FROM import_rules").fetchall() == [("hana saga", "Hana Saga")]
        cols = [r[1] for r in con.execute("PRAGMA table_info(import_rules)")]
    assert cols == ["key", "kind", "lang", "series_id", "anilist_id", "folder", "title", "created_at"]


def test_a_2_4_database_gets_its_qbittorrent_as_first_download_client_once(tmp_path, monkeypatch):
    old = sqlite3.connect(tmp_path / "lire.db")  # a 2.4 database: settings saved, no download client table
    old.executescript(V230 + "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL);"
                              "INSERT INTO settings (key, value) VALUES ('download.qbit_url', '\"http://qb:8080\"');")
    old.close()
    monkeypatch.delenv("QBIT_URL", raising=False)
    main = fresh_app(monkeypatch, tmp_path, QBIT_URL="")  # saved in Settings only: still adopted
    import db
    import dlclients
    with main.db() as con:
        rows = con.execute("SELECT name, kind, enabled, priority, url, secret, manga_root FROM download_clients").fetchall()
    assert rows == [("qBittorrent", "qbittorrent", 1, 1, None, None, None)]  # empty: follows the QBIT_* settings
    [cfg] = dlclients.apply()
    assert (cfg.url, cfg.username, cfg.secret, cfg.roots["manga"], cfg.categories["comics"]) == (
        "http://qb:8080", "u", "p", "/data/manga", "comics")
    with main.db() as con:
        con.execute("UPDATE download_clients SET enabled = 0")
        con.execute("DELETE FROM download_clients WHERE kind = 'qbittorrent'")
    db.reset()  # removed by the admin: a restart does not bring it back
    with main.db() as con:
        assert not con.execute("SELECT COUNT(*) FROM download_clients").fetchone()[0]


def test_a_new_installation_without_qbittorrent_starts_with_no_client(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path, QBIT_URL="")
    with main.db() as con:
        assert not con.execute("SELECT COUNT(*) FROM download_clients").fetchone()[0]
    assert main.svc.qbit.enabled() == [] and not main.svc.qbit.accepts("torrent")


V250 = (Path(__file__).parent / "fixtures" / "db-2.5.0.sql").read_text(encoding="utf-8")


def test_a_2_5_0_database_gains_the_2_6_schema_keeps_every_row_and_migrates_once(tmp_path, monkeypatch):
    """2.6.0 adds author follows, feed items, a book row's author, each person's Audiobookshelf account, a folder
    and category per new kind on every download client, and one quality profile per new kind."""
    old = sqlite3.connect(tmp_path / "lire.db")
    old.executescript(V250)
    before = dump(old)
    old.close()
    main = fresh_app(monkeypatch, tmp_path)
    import db
    with main.db() as con:
        after = dump(con)
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        indexes = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        series_cols = db.columns(con, "series_monitor")
        client_cols = [r[1] for r in con.execute("PRAGMA table_info(download_clients)")]
        user_cols = db.columns(con, "users")
    assert {"author_follows", "feed_items"} <= tables and after["author_follows"] == after["feed_items"] == []
    assert "author_ref" in series_cols and "series_monitor_author" in indexes and "abs_id" in user_cols
    assert client_cols[-12:] == ["book_category", "book_root", "audiobook_category", "audiobook_root",
                                 "magazine_category", "magazine_root", "manga_completed", "comics_completed",
                                 "book_completed", "audiobook_completed", "magazine_completed", "tags_in_lire"]
    marker = [r for r in after["settings"] if r[0] == "db.kind_profiles"]
    assert [r[1] for r in marker] == ['["book", "audiobook", "magazine"]']  # which kinds got their profile
    kept = {**after, "settings": [r for r in after["settings"] if r not in marker]}
    for table in before:  # every row kept as it was, new columns only after the old ones, all empty
        if table == "quality_profiles":
            continue
        assert [row[:len(old_row)] for row, old_row in zip(kept[table], before[table])] == before[table], table
        assert len(kept[table]) == len(before[table]), table
    assert [row[len(before["download_clients"][0]):] for row in after["download_clients"]] == [(None,) * 12] * 2
    assert [row[:-1] for row in after["quality_profiles"][:2]] == before["quality_profiles"]  # Standard, Scans
    assert [(p[0], p[1], p[-1]) for p in after["quality_profiles"]] == [
        (1, "Standard", None), (2, "Scans", None), (3, "Ebook", "book"), (4, "Audiobook", "audiobook"),
        (5, "Magazine", "magazine")]
    db.reset()  # a second start: nothing changes, not even a timestamp
    with main.db() as con:
        assert dump(con) == after
        assert db.add_kind_profiles(con) == []


def test_kind_profiles_are_added_once_and_never_over_a_profile_of_the_same_name(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path)
    import db
    import profiles
    with main.db() as con:  # an admin had made an "Ebook" profile of their own, and deletes the Magazine one
        con.execute("UPDATE quality_profiles SET name = 'Old Ebook' WHERE kind = 'book'")
        con.execute("DELETE FROM quality_profiles WHERE kind = 'magazine'")
        con.execute("DELETE FROM settings WHERE key = 'db.kind_profiles'")
        con.execute("INSERT INTO quality_profiles (name, formats, cutoff) VALUES ('Magazine', '[\"pdf\"]', 'pdf')")
    db.reset()
    with main.db() as con:
        rows = con.execute("SELECT name, kind FROM quality_profiles ORDER BY id").fetchall()
    # book and audiobook: re-added by name only if absent ("Ebook" is free again); Magazine: the admin's own kept
    assert rows == [("Standard", None), ("Old Ebook", "book"), ("Audiobook", "audiobook"), ("Magazine", None),
                    ("Ebook", "book")]
    with main.db() as con:
        con.execute("DELETE FROM quality_profiles WHERE name = 'Ebook'")
    db.reset()
    with main.db() as con:  # deleted after it was made: never brought back
        assert not con.execute("SELECT 1 FROM quality_profiles WHERE name = 'Ebook'").fetchone()
    assert [p["name"] for p in profiles.listed()] == ["Standard", "Old Ebook", "Magazine"]  # disabled kinds: hidden
