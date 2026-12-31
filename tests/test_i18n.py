import asyncio
from pathlib import Path


def test_language_pick_and_messages(app_module):  # noqa: F811
    import i18n
    assert i18n.pick("en") == "en"
    assert i18n.pick("en-GB,en;q=0.9,fr;q=0.8") == "en"
    assert i18n.pick("de-DE,de;q=0.9") == "de" and i18n.pick("pt-BR") == "pt"
    assert i18n.pick("nl-NL,nl;q=0.9") == "fr"
    assert i18n.pick(None) == "fr"
    token = i18n.lang.set("en")
    try:
        assert i18n.tr("user_exists", name="lucas") == '"lucas" already exists.'
    finally:
        i18n.lang.reset(token)
    assert i18n.tr("user_exists", name="lucas") == "« lucas » existe déjà."
    for key, entry in i18n.MESSAGES.items():
        assert set(entry) == {"fr", "en"}, key


def test_every_language_has_every_server_message_and_notification(app_module):  # noqa: F811
    """app/locales/<code>.json against the French texts of i18n.py and connect.py: same keys, same {placeholders}."""
    import re

    import connect
    import i18n

    def holes(text):
        return sorted(set(re.findall(r"\{\w+\}", str(text))))
    wanted = {"messages": {k: e["fr"] for k, e in i18n.MESSAGES.items()}, "notifications": connect.TEXT["fr"]}
    assert set(i18n.OTHERS) == set(i18n.LANGS) - {"fr", "en"}
    for code, words in i18n.OTHERS.items():
        for part, texts in wanted.items():
            assert set(words[part]) == set(texts), (code, part)
            for key, text in texts.items():
                assert type(words[part][key]) is type(text) and holes(words[part][key]) == holes(text), (code, key)
    token = i18n.lang.set("es")
    try:
        assert "lucas" in i18n.tr("user_exists", name="lucas") and i18n.tr("admin_only") != i18n.MESSAGES["admin_only"]["en"]
    finally:
        i18n.lang.reset(token)
    low = {"code": "disk_low", "params": {"path": "/x", "free": 1.5e9}}
    assert "1,5" in connect.health_text("de", low) and "1.5" in connect.health_text("en", low)


def test_every_task_has_a_name(app_module):  # noqa: F811
    """System > Tasks builds these keys from the plan, which i18n_parity.mjs cannot see."""
    static = Path(__file__).parent.parent / "app" / "static"
    words = "".join(p.read_text(encoding="utf-8") for p in static.glob("*i18n.js"))
    assert [name for name in app_module.LOOP_PLAN if f'"ops.task.{name}":' not in words] == []


def test_a_synopsis_in_another_language_starts_from_english(app_module, monkeypatch):  # noqa: F811
    main = app_module
    monkeypatch.setattr(main.svc, "OLLAMA_URL", "")
    info = {"synopsis": "Un voyage.", "synopsis_lang": "fr", "synopsis_en": "A journey."}
    assert main.localized_synopsis(info, "fr") == ("Un voyage.", "fr", False)
    assert main.localized_synopsis(info, "en") == main.localized_synopsis(info, "it") == ("A journey.", "en", False)


def test_finished_download_waits_for_kavita(app_module, monkeypatch):  # noqa: F811
    main = app_module
    torrents = [
        {"hash": "a", "name": "Akira T01-T06", "category": "manga", "save_path": "/data/manga/Akira", "tags": "lire, lire-1",
         "progress": 1, "state": "stalledUP", "size": 10, "dlspeed": 0, "added_on": 2},
        {"hash": "b", "name": "Berserk T01", "category": "manga", "save_path": "/data/manga/Berserk",
         "progress": 1, "state": "stalledUP", "size": 10, "dlspeed": 0, "added_on": 1},
        {"hash": "d", "name": "Monster T01", "category": "manga", "save_path": "/data/manga/Monster",
         "progress": 1, "state": "stalledUP", "size": 10, "dlspeed": 0, "added_on": 1},
        {"hash": "c", "name": "Kingdom T01-T70", "category": "manga", "save_path": "/data/manga/Kingdom",
         "progress": 0.4, "state": "stalledDL", "size": 10, "dlspeed": 0, "added_on": 3},
    ]

    async def fake_torrents(**params):
        return torrents

    async def fake_shelved(kind, lang="fr"):
        return {"Berserk"}

    monkeypatch.setattr(main.svc.qbit, "torrents", fake_torrents)
    monkeypatch.setattr(main, "shelved_folders", fake_shelved)
    groups = {g["folder"]: g for g in asyncio.run(main.downloads())["groups"]}
    assert groups["Akira"]["status"] == "importing"
    assert groups["Berserk"]["status"] == "done"
    assert groups["Monster"]["status"] == "done"  # started outside Lire: it will never be announced as indexed
    assert groups["Kingdom"]["status"] == "waiting"
    assert groups["Kingdom"]["items"][0]["state"] == "waiting"


def test_language_shelves(app_module):  # noqa: F811
    main = app_module
    fr = main.shelf("manga", "fr")
    en = main.shelf("manga", "en")
    jp = main.shelf("comics", "ja")
    assert fr["save"] == "/data/manga" and fr["library"] == "Mangas"
    assert en["save"] == "/data/manga-lang/en" and en["kavita"] == "/manga-lang/en" and en["library"] == "Mangas EN"
    assert jp["save"] == "/data/comics-lang/ja" and jp["library"] == "Comics & BD JP"
    t = {"category": "manga", "tags": "lire, lire-30002, lire-lang-en", "save_path": "/data/manga-lang/en/Berserk"}
    assert main.torrent_lang(t) == "en" and main.series_folder(t) == "Berserk"
    untagged = {"category": "manga", "tags": "lire", "save_path": "/data/manga-lang/ja/Berserk"}
    assert main.torrent_lang(untagged) == "ja"
    assert main.torrent_lang({"category": "manga", "tags": "", "save_path": "/data/manga/Berserk"}) == "fr"


def test_latest_release_titles(app_module):  # noqa: F811
    news_title = app_module.svc.news_title
    assert news_title("DC.Le.Batman.Qui.Rit.T1.Scott.Snyder.2020.FR.[CBZ]-NOTAG") == "DC Le Batman Qui Rit"
    assert news_title("Comics.Parade.Aredit.[INTEGRALE].Collectif.1985.FR.[CBR]-Anacho") == "Comics Parade Aredit Collectif"
    assert news_title("Blacksad - Tome 07 - Alors, tout tombe [CBZ] FR") == "Blacksad"
    assert all(p["cover"] and p["query"] for p in app_module.svc.COMICS_PICKS)


def test_interface_strings_exist_in_every_language():
    """Runs tests/i18n_parity.mjs: same keys and placeholders in every language, every key the pages name exists."""
    import shutil
    import subprocess
    from pathlib import Path

    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    run = subprocess.run([node, str(Path(__file__).with_name("i18n_parity.mjs"))], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr


def test_numbers_read_as_each_language_writes_them():
    """Runs tests/ui_format.mjs: "92 %" in French and "92%" in English, "T70" and "Vol. 70" on the calendar."""
    import shutil
    import subprocess
    from pathlib import Path

    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    run = subprocess.run([node, str(Path(__file__).with_name("ui_format.mjs"))], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr


def test_static_files_share_one_cache_version_and_the_shell_lists_them():
    import re
    from pathlib import Path
    static = Path(__file__).resolve().parents[1] / "app" / "static"
    sources = {p.name: p.read_text(encoding="utf-8") for p in static.iterdir() if p.suffix in (".js", ".html")}
    versions = {v for src in sources.values() for v in re.findall(r"\?v=(\d+)", src)}
    assert len(versions) == 1, versions
    version = versions.pop()
    assert f'const VERSION = "lire-{version}";' in sources["sw.js"]
    imported = {m for name, src in sources.items() if name != "sw.js"
                for m in re.findall(r'^import .* from "\./([\w-]+\.js)\?v=', src, flags=re.M)}
    missing = [m for m in sorted(imported) if f'"/static/{m}?v={version}"' not in sources["sw.js"]]
    assert not missing, missing


def test_no_local_variable_hides_an_imported_module():
    """`const shelf = …` in a function that also calls the shelf module is an error only seen when it runs: the
    sign-in page stayed black that way."""
    import re
    from pathlib import Path
    hidden = []
    for path in sorted((Path(__file__).resolve().parents[1] / "app" / "static").glob("*.js")):
        src = path.read_text(encoding="utf-8")
        modules = set(re.findall(r"^import \* as (\w+) from", src, re.M))
        hidden += [f"{path.name}: {name}" for name in re.findall(r"\b(?:const|let|var|function) (\w+)", src) if name in modules]
    assert not hidden, hidden


def test_changelog_opens_on_the_running_version():
    import re
    root = Path(__file__).resolve().parent.parent
    version = re.search(r'^VERSION = "([^"]+)"', (root / "app" / "system.py").read_text(), re.M).group(1)
    assert re.search(r"^## \[([^\]]+)\]", (root / "CHANGELOG.md").read_text(), re.M).group(1) == version


def test_files_injected_into_the_readers_pages_never_stay_stale(app_module):  # noqa: F811
    """The proxy's `?v=` rarely follows Lire's versions: a year in the browser cache kept a script without the way
    back to the book. Checked again on every load (ETag), and left out of the offline cache."""
    from fastapi.testclient import TestClient
    c = TestClient(app_module.app)
    for name in ("kavita-overlay.js", "kavita-overlay.css", "reader-next.js"):
        r = c.get(f"/static/{name}?v=2")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache" and r.headers["etag"], name
        assert c.get(f"/static/{name}?v=2", headers={"If-None-Match": r.headers["etag"]}).status_code == 304, name
    assert "immutable" in c.get("/static/app.js?v=1").headers["cache-control"]
    sw = (Path(__file__).resolve().parents[1] / "app" / "static" / "sw.js").read_text()
    assert all(f'"{path}"' in sw for path in app_module.PROXY_INJECTED)


def test_a_spreadsheet_with_the_columns_the_help_names_is_read_in_every_language(app_module):  # noqa: F811
    """The help of "Bring my library" names the columns of a CSV: the importer knows them under those names."""
    import re

    import list_import
    known = {c: field for field, names in list_import.COLUMNS.items() for c in names}
    static = Path(__file__).resolve().parents[1] / "app" / "static"
    for code in ("de", "es", "it", "pt"):
        text = re.search(r'"imp\.where\.sheet": "([^"]+)"', (static / f"lang-{code}.js").read_text(encoding="utf-8")).group(1)
        fields = {known[w] for w in (list_import.words(x) for x in re.findall(r"[^\W\d_]+", text)) if w in known}
        assert {"title", "author", "volume", "status"} <= fields, (code, text)
