import json
from pathlib import Path

from parse import Release, alias_tokens, analyse  # noqa: E402
from plan import build_plan, default_variant, plausible_cap  # noqa: E402

FIX = Path(__file__).parent / "fixtures"


def load(name, aliases):
    return [analyse(r, [alias_tokens(a) for a in aliases]) for r in json.load(open(FIX / f"{name}.json"))]


def titles(plan):
    return [r.title for r, _ in plan.picks]


def test_berserk_pack_plus_last_two_volumes():
    plan = build_plan(load("Berserk", ["Berserk"]), "Standard")
    assert titles(plan) == [
        "Berserk (01-41+) (Miura) (2004) [Digital-1920]",
        "Berserk - T42 [CBZ] Fr",
        "Berserk - T43 [Fan] [CBZ] [FR]",
    ]
    assert plan.covered == set(range(1, 44)) and not plan.missing


def test_owned_volumes_are_not_downloaded_again():
    plan = build_plan(load("Berserk", ["Berserk"]), "Standard", owned=set(range(1, 42)))
    assert titles(plan) == ["Berserk - T42 [CBZ] Fr", "Berserk - T43 [Fan] [CBZ] [FR]"]


def test_isolated_high_numbers_are_ignored_without_known_count():
    plan = build_plan(load("Solo_Leveling", ["Solo Leveling"]), "Standard")
    assert max(plan.covered) == 15 and not plan.missing


def test_official_pack_beats_fan_integral():
    plan = build_plan(load("Attaque_des_Titans", ["L'attaque des titans", "Shingeki no Kyojin"]), "Standard",
                      known_volumes=34, status="FINISHED")
    assert any("Ebooks Officiels" in t for t in titles(plan))
    assert set(range(1, 35)) <= plan.covered


def test_default_variant_prefers_standard_and_colour_is_separate():
    releases = load("Naruto", ["Naruto"])
    assert default_variant(releases) == "Standard"
    colour = build_plan(releases, "Couleur")
    assert all(r.variant == "Couleur" for r, _ in colour.picks)


def test_every_fixture_produces_a_plan_without_rejected_releases():
    for f in FIX.glob("*.json"):
        releases = load(f.stem, [f.stem.replace("_", " ")])
        plan = build_plan(releases, default_variant(releases))
        assert all(r.reject is None and r.seeders > 0 for r, _ in plan.picks), f.stem


def pack(first, last, title=None):
    volumes = set(range(first, last + 1))
    return Release(title=title or f"T{first}-T{last}", seeders=5, size=1, info_hash=f"{first}-{last}", indexer_id=1, categories=set(), volumes=volumes)


def test_a_gap_filled_by_owned_volumes_hides_nothing():
    old, new = pack(1, 5), pack(30, 30)
    assert build_plan([old, new], "Standard", owned=set(range(1, 30))).covered == {30}
    assert build_plan([old, new], "Standard", owned=set(range(1, 6)), known=set(range(1, 31))).covered == {30}
    assert build_plan([old, new], "Standard", owned=set(range(1, 6))).covered == set()  # nothing between: a bad number
    assert plausible_cap(None, None, {1, 2, 40}) == plausible_cap(None, None, {1, 2, 40}, {1, 2, 3}) - 1 == 2
    assert plausible_cap(None, None, {30}, {1, 2}) is None  # owned volumes never lower the limit
