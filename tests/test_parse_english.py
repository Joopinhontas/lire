"""English release naming (issue #2).

SYNTHETIC FIXTURES: every release name below was written by hand to follow common English naming patterns.
None was copied from an indexer; "[Group]" and "(Group)" stand for any release group."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import parse  # noqa: E402
from parse import alias_tokens, analyse  # noqa: E402
from plan import build_plan  # noqa: E402

M = [7030]

# title, accepted, volumes (tuple = range, set = exact), variant, official
SYNTHETIC = [
    ("Berserk v01 (2019) (Digital) [Group]", True, (1, 1), "Standard", True),
    ("Berserk v01-v12 (2019-2021) (Digital) (Group)", True, (1, 12), "Standard", True),
    ("Berserk v01-12 (Digital) [Group]", True, (1, 12), "Standard", True),
    ("Berserk Vol. 03 (2020) (Digital) [Group]", True, (3, 3), "Standard", True),
    ("Berserk Volume 3 (Digital)", True, (3, 3), "Standard", True),
    ("Berserk Vols. 1-5 (Fan translation) [Group]", True, (1, 5), "Standard", False),
    ("[Group] Berserk - Volume 07 (2021) (Digital)", True, (7, 7), "Standard", True),
    ("Berserk (2019) v04 (Digital) [Group]", True, (4, 4), "Standard", True),
    ("Berserk v001 (2019) (Digital) [Group]", True, (1, 1), "Standard", True),
    ("Berserk v05 (Fan translation) [Group]", True, (5, 5), "Standard", False),
    ("Berserk v05 (Digital) (Fan Translation) [Group]", True, (5, 5), "Standard", False),
    ("Berserk v01-03 + c025-c030 (Digital) [Group]", True, (1, 3), "Standard", True),
    ("Berserk Omnibus v01-03 (2020) (Digital) [Group]", True, (1, 3), "Omnibus", True),
    ("Berserk 3-in-1 Edition v02 (2019) (Digital) [Group]", True, (2, 2), "Omnibus", True),
    ("Berserk 3-in-1 Vol. 1-4 [Group]", True, (1, 4), "Omnibus", False),
    ("Berserk Deluxe Edition v01 (2019) (Digital) [Group]", True, (1, 1), "Luxe", True),
    ("Berserk Collector's Edition v02 (2022) (Digital) [Group]", True, (2, 2), "Collector", True),
    ("Berserk c001-c050 (Digital) [Group]", False, None, None, None),
    ("Berserk Ch. 1-50 [Group]", False, None, None, None),
    ("Berserk 3-in-1 Edition (2019) (Digital)", False, None, None, None),
    ("Berserk of the Abyss v01 (2021) (Digital) [Group]", False, None, None, None),
    ("Berserk Artbook (2018) (Digital) [Group]", False, None, None, None),
]


def run(title, lang=None, indexer=None):
    return analyse({"title": title, "seeders": 5, "size": 1, "categories": M, "indexerId": indexer},
                   [alias_tokens("Berserk")], lang=lang)


@pytest.mark.parametrize("title,accepted,volumes,variant,official", SYNTHETIC)
def test_english_release_names(title, accepted, volumes, variant, official):
    r = run(title)
    assert (r.reject is None) == accepted, r.reject
    if not accepted:
        return
    expected = set(range(volumes[0], volumes[1] + 1)) if isinstance(volumes, tuple) else volumes
    assert r.volumes == expected
    assert r.variant == variant
    assert r.official == official
    assert r.langs == {"en"}  # English naming without a language tag: English


@pytest.mark.parametrize("title", [t for t, ok, *_ in SYNTHETIC if ok])
def test_english_names_stay_out_of_french_series(title):
    assert run(title, lang="fr").reject == "wrong_language"
    assert run(title, lang="en").reject is None


def test_plain_volume_word_is_not_a_language_hint():
    assert run("Berserk Volume 3 [Group]").langs == {parse.DEFAULT_LANG}


def test_indexer_language_wins_over_naming_style(monkeypatch):
    monkeypatch.setitem(parse.INDEXER_LANGS, 42, "fr")
    assert run("Berserk v01 (2019) (Digital) [Group]", indexer=42).langs == {"fr"}


def test_category_language_wins_over_naming_style(monkeypatch):
    monkeypatch.setitem(parse.CATEGORY_LANGS, 7030, "de")
    assert run("Berserk v01 (2019) (Digital) [Group]").langs == {"de"}


def test_omnibus_volumes_never_fill_regular_volumes():
    releases = [run(t) for t in ("Berserk Omnibus v01-03 (2020) (Digital) [Group]",
                                 "Berserk v01-v06 (2019) (Digital) [Group]")]
    plan = build_plan(releases, "Standard")
    assert [r.title for r, _ in plan.picks] == ["Berserk v01-v06 (2019) (Digital) [Group]"]
    assert build_plan(releases, "Omnibus").covered == {1, 2, 3}
