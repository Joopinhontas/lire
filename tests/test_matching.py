"""A short title shared by several works must not pull in the wrong one, and a tome shipped as both CBZ and PDF
is fetched once."""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from parse import alias_tokens, analyse  # noqa: E402

from test_watchdog import app_module  # noqa: E402,F401  (fixture)

EDEN = {"id": 1, "english": "Eden: It's an Endless World!", "romaji": "EDEN: It's an Endless World!", "synonyms": [],
        "authors": ["Hiroki Endo"], "volumes": 18, "status": "FINISHED"}


def eden(title, query="Eden"):
    import services
    names = services.match_aliases(EDEN, [], query)
    loose = services.loose_aliases(EDEN, [], names)
    return analyse({"title": title, "seeders": 3, "size": 1, "categories": [7030]},
                   [alias_tokens(n) for n in names], loose=loose, authors={"hiroki", "endo"}, complete=18)


def test_short_title_with_another_album_title_is_rejected(app_module):  # noqa: F811
    assert eden("Eden - T01 - Le visage des sans-noms PDF CBZ").reject == "other_series"


# Real release names seen for this series, group and publisher names replaced by placeholders.
EDEN_REAL = [
    ("Eden.Its.An.Endless.World.Perfect.Edition.Hiroki.ENDO.[T01.T08].FR.[CBZ]-Group", "Perfect", None),
    ("Eden.It.s.An.Endless.World.Hiroki.Endo.[INTEGRALE].FR.[CBZ]-Group", "Standard", set(range(1, 19))),
    ("Eden It's an Endless World - Hiroki Endo - Intégrale 18 tomes FR - CBZ", "Standard", set(range(1, 19))),
    ("Eden It's an Endless World! intégrale", "Standard", set(range(1, 19))),
    ("Eden, It's An Endless World! Perfect Edition T01 à T07 - Hiroki Endo [Group] [CBZ] FR", "Perfect", set(range(1, 8))),
    ("Eden, It's an Endless World! - Perfect Edition - Volume 1 - Endo - Publisher - FR [CBZ] - Group", "Perfect", {1}),
]


@pytest.mark.parametrize("title,variant,volumes", EDEN_REAL)
def test_real_names_of_the_right_work_are_accepted(app_module, title, variant, volumes):  # noqa: F811
    r = eden(title)
    assert r.reject is None and r.variant == variant and not r.loose
    if volumes is not None:
        assert r.volumes == volumes


def test_editions_are_never_mixed(app_module):  # noqa: F811
    from plan import build_plan
    releases = [eden(t) for t, _, _ in EDEN_REAL]
    standard = build_plan(releases, "Standard")
    assert standard.covered == set(range(1, 19))
    assert all(r.variant == "Standard" for r, _ in standard.picks)
    assert all(r.variant == "Perfect" for r, _ in build_plan(releases, "Perfect").picks)


def test_full_title_release_is_accepted(app_module):  # noqa: F811
    # synthetic release name
    r = eden("Eden - It's an Endless World! - T01 a T18 [CBZ] FR")
    assert r.reject is None and r.volumes == set(range(1, 19)) and not r.loose


def test_short_title_alone_is_accepted_but_ranked_lower(app_module):  # noqa: F811
    loose, full = eden("Eden T05 [CBZ] FR"), eden("Eden - It's an Endless World! T05 [CBZ] FR")
    assert loose.reject is None and loose.loose and loose.volumes == {5}
    assert loose.quality < full.quality


def test_search_words_equal_to_a_title_stay_strict_aliases(app_module):  # noqa: F811
    import services
    names = services.match_aliases(EDEN, [], "eden it's an endless world")
    assert services.loose_aliases(EDEN, [], names) == {("eden",)}


def test_twin_documents(app_module):  # noqa: F811
    files = [{"index": 0, "name": "Eden/Eden - T01.cbz"}, {"index": 1, "name": "Eden/Eden - T01.pdf"},
             {"index": 2, "name": "Eden/Eden - T02.pdf"}, {"index": 3, "name": "Eden/Bonus.epub"},
             {"index": 4, "name": "Eden/Bonus.CBR"}]
    assert app_module.twin_documents(files) == [1, 3]


def test_pdf_copies_are_skipped_once(app_module, monkeypatch):  # noqa: F811
    main = app_module
    skipped, tagged = [], []

    async def files(h):
        return [{"index": 0, "name": "S/S T01.cbz"}, {"index": 1, "name": "S/S T01.pdf"}]

    async def skip(h, idx):
        skipped.append((h, idx))

    async def tags(hashes, tag):
        tagged.append((hashes, tag))

    monkeypatch.setattr(main.svc.qbit, "files", files)
    monkeypatch.setattr(main.svc.qbit, "skip_files", skip)
    monkeypatch.setattr(main.svc.qbit, "add_tags", tags)
    torrents = [{"hash": "A", "tags": "lire, lire-1", "progress": 0.1},
                {"hash": "B", "tags": "lire, lire-1, lire-picked", "progress": 0.1},
                {"hash": "C", "tags": "other", "progress": 0.1}]
    asyncio.run(main.skip_twin_documents(torrents))
    assert skipped == [("A", [1])] and tagged == [(["A"], "lire-picked")]
