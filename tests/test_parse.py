
import pytest
from parse import alias_tokens, analyse  # noqa: E402

M = [7030]

CASES = [
    # title, aliases, accepted, volumes (None = don't check), variant
    ("Berserk (01-41+) (Miura) (2004) [Digital-1920]", ["Berserk"], True, (1, 41), "Standard"),
    ("Berserk - T42 [CBZ] Fr", ["Berserk"], True, (42, 42), "Standard"),
    ("Berserk - T43 [Fan] [CBZ] [FR]", ["Berserk"], True, (43, 43), "Standard"),
    ("Berserk of Gluttony Tome 1-12 [CBZ FR] [ebook officiel]", ["Berserk"], False, None, None),
    ("Berserk T01 à T41 Kentaro Miura [MOBI] Fr", ["Berserk"], False, None, None),
    ("Berserk Art Book Character Edition - 2013 [CBR] JP", ["Berserk"], False, None, None),
    ("Berserk v39 (2018) (Digital) (danke-Empire) [CBZ - Anglais]", ["Berserk"], False, None, None),
    ("One Piece - Édition Originale - Tome 99 : Luffy au chapeau de paille [CBZ][1600x2500]", ["One Piece"], True, (99, 99), "Standard"),
    ("[Compressé] One Piece en couleurs - T001-104 CBZ [Team Chromatique]", ["One Piece"], True, (1, 104), "Couleur"),
    ("One Piece (T114) (ODA) (2026) [Digital-1920] - [CBR/FR]", ["One Piece"], True, (114, 114), "Standard"),
    ("One Piece (01-100+3HS) (Oda) (2000) [Digital-1920] [CBZ]", ["One Piece"], True, (1, 100), "Standard"),
    ("One piece edition originale - Chapitres 1111 à 1137 [CBZ] Fr", ["One Piece"], False, None, None),
    ("One Piece HS - Sanji's Food Wars! (Shokugeki no Sanji) - [Fan] [CBZ] [FR]", ["One Piece"], False, None, None),
    ("Sousou no Frieren T01 à 6 +Ch.65 à 79 [Kanehito - Tsukasa] [Fan KSS]", ["Frieren", "Sousou no Frieren"], True, (1, 6), "Standard"),
    ("Frieren - Tomes 1 et 2 - Yamada et Abe - Ki-oon - FR [CBZ PDF]", ["Frieren"], True, (1, 2), "Standard"),
    ("CHAINSAW MAN | T0ME 2 | FR | PDF | FAN", ["Chainsaw Man"], True, (2, 2), "Standard"),
    ("CHAINSAW MAN INTEGRAL VOL.1-11 (EBOOK OFFICIEL - EPUB) FR", ["Chainsaw Man"], True, (1, 11), "Standard"),
    ("Kingdom Vol 01-66 [CBZ] EN (KojoZero Scans)", ["Kingdom"], False, None, None),
    ("Kingdom.of.Quartz.T01.Bomhat.2026.CBZ.FR", ["Kingdom"], False, None, None),
    ("DC.Kingdom.Come.Mark.Waid.2023.FR.[CBZ]", ["Kingdom"], False, None, None),
    ("Kingdom.T73.Yasuhisa.Hara.2026.CBZ.FR", ["Kingdom"], True, (73, 73), "Standard"),
    ("Kingdom T01 à 12 (Hara) (2018) [Digital-1920] [Manga FR]", ["Kingdom"], True, (1, 12), "Standard"),
    ("L'attaque des titans (Shingeki No Kyojin) [Integrale T00-34] [FAN] [FR] [CBZ]", ["L'attaque des titans"], True, (0, 34), "Standard"),
    ("[FR] [CBZ] [CORRECTION] L'ATTAQUE DES TITANS T34 / SHINGEKI NO KYOJIN", ["L'attaque des titans"], True, (34, 34), "Standard"),
    ("[CBZ] [FR] [EBOOK OFFICIEL] L'attaque des Titans 28 & 29", ["L'attaque des titans"], True, {28, 29}, "Standard"),
    ("L'Attaque des Titans edition colossale T06 07 et 09 [HAJIME ISAYAMA] ebook officiel .cbr", ["L'attaque des titans"], True, {6, 7, 9}, "Colossale"),
    ("HAJIME ISAYAMA : Attaque des titans edition colossale T05 CBR ebook officiel", ["L'attaque des titans"], True, (5, 5), "Colossale"),
    ("L'Attaque des Titans Before the Fall  T01 a T09 [eBooks officiels FR][PDF] et [CBR]", ["L'attaque des titans"], False, None, None),
    ("Attaque.des.Titans.(L').Junior.High.School.-.T01>11.(11/11).(Manga).Cbr", ["L'attaque des titans"], False, None, None),
    ("[FR] [EBOOK OFFICIEL] L'attaque des titans BONUS  Inside + Outside + Anthologie + Answers CBZ", ["L'attaque des titans"], False, None, None),
    ("Hajime Isayama : L'Attaque des Titans (SHINGEKI NO KYOJIN) T27 (NON OFFICIEL) [PDF]", ["L'attaque des titans"], True, (27, 27), "Standard"),
    ("Naruto - T01 à T72 Intégrale + Gaiden [CBZ]  Fr", ["Naruto"], True, (1, 72), "Standard"),
    ("Naruto - Édition Hokage (05-09+) (Kishimoto) (2022) [Digital-2367] [CBZ}", ["Naruto"], True, (5, 9), "Hokage"),
    ("Naruto [en couleurs] - Version Ultime T01 - T72 - Français - CBZ [Chromatique]", ["Naruto"], True, (1, 72), "Couleur"),
    ("Boruto - Naruto Next Generations T01 à T11 [Ebooks Officiels] [CBZ FR]", ["Naruto"], False, None, None),
    ("Naruto - Sasuke Retsuden T01 & T02 [CBZ] Fr", ["Naruto"], False, None, None),
    ("Naruto.Roman.Tomes.01.02.03.05.06.11.FRENCH.HYBRiD.iNTERNAL.eBook (Pdf K.Masashi)", ["Naruto"], False, None, None),
    ("Hunter X Hunter 25 à 36 [FR] [CBZ] [Ebook Officiel] [Partie 2]", ["Hunter x Hunter"], True, (25, 36), "Standard"),
    ("Hunter X Hunter - T01-T37 (Yoshihiro Togashi) [Kana] [Officiel-1920] CBZ", ["Hunter x Hunter"], True, (1, 37), "Standard"),
    ("City Hunter - Édition de luxe T01 à T20 [Ebooks Officiels] [CBZ FR]", ["Hunter x Hunter"], False, None, None),
    ("Dragon Ball Super T01 à T24 [CBZ] FR", ["Dragon Ball"], False, None, None),
    ("Dragon Ball - Édition double (01-21) (Toriyama) (2001) [Digital-1920]", ["Dragon Ball"], True, (1, 21), "Double"),
    ("Dragon.Ball.Perfect.Edition.T01.à.T34.FRENCH.HYBRiD.eBook", ["Dragon Ball"], True, (1, 34), "Perfect"),
    ("Solo Leveling Chap 0 à 200 [CBZ] Fr", ["Solo Leveling"], False, None, None),
    ("Solo Leveling - Chap 0 à 179 - T00 à T15 (Repack) [CBZ] Fr", ["Solo Leveling"], True, (0, 15), "Standard"),
    ("Solo Leveling : Ragnarok - Chp 000-047 FR [JPG]", ["Solo Leveling"], False, None, None),
    ("Kenshin le vagabond - Tomes 01 à 28 + Artbook", ["Vagabond"], False, None, None),
    ("Le vagabond des limbes (T01 a T31+02HS) FR CBZ", ["Vagabond"], False, None, None),
    ("Vagabond - Tome 01 à 38 - FR - CBZ (HQ)", ["Vagabond"], True, (1, 38), "Standard"),
    ("Vagabond [T01.T08] FR CBZ", ["Vagabond"], True, (1, 8), None),  # a bracketed pair is a range
    ("Vagabond.T01.T02.T03.FR.CBZ", ["Vagabond"], True, (1, 3), None),  # dots between words are still a list
    ("Vagabond.T05.FRENCH.CBZ", ["Vagabond"], True, {5}, None),
    ("Vagabond - Tome #05 - [V2] FR CBZ", ["Vagabond"], True, {5}, None),  # "#" before the number, "[V2]" = reupload
]


@pytest.mark.parametrize("title,aliases,accepted,volumes,variant", CASES)
def test_release_parsing(title, aliases, accepted, volumes, variant):
    r = analyse({"title": title, "seeders": 3, "size": 1, "categories": M}, [alias_tokens(a) for a in aliases])
    assert (r.reject is None) == accepted, r.reject
    if volumes is not None:
        expected = set(range(volumes[0], volumes[1] + 1)) if isinstance(volumes, tuple) else volumes
        assert r.volumes == expected
    if variant is not None:
        assert r.variant == variant


def test_non_official_flag():
    r = analyse({"title": "L'Attaque des Titans T27 (NON OFFICIEL) [PDF]", "seeders": 1, "categories": M},
                [alias_tokens("L'attaque des titans")])
    assert not r.official


def test_books_category_excluded_in_manga_mode():
    r = analyse({"title": "Berserk T01 [CBZ]", "seeders": 1, "categories": [7020]}, [alias_tokens("Berserk")])
    assert r.reject == "wrong_category"


LANG_CASES = [
    ("Berserk v01-41 (2003-2017) (Digital) (danke-Empire)", "Berserk", 99, [7030], {"en"}, set(range(1, 42))),
    ("Vinland Saga Vol. 1-13 (Omnibus) [English] (Digital)", "Vinland Saga", None, [7030], {"en"}, set(range(1, 14))),
    ("One Piece Tomo 01-100 [ESP] [CBZ]", "One Piece", None, [7030], {"es"}, set(range(1, 101))),
    ("Berserk Band 1-41 [GER] [CBR]", "Berserk", None, [7030], {"de"}, set(range(1, 42))),
    ("Berserk Vol.1-41 [JP] [Raw]", "Berserk", None, [7030], {"ja"}, set(range(1, 42))),
    ("Berserk - Tome 01 à 41 [CBZ]", "Berserk", 99, [7030], {"en"}, set(range(1, 42))),
    ("Berserk - Tome 01 à 41 [CBZ]", "Berserk", None, [7030], {"fr"}, set(range(1, 42))),
]


@pytest.mark.parametrize("title,alias,indexer,cats,langs,volumes", LANG_CASES)
def test_release_language(title, alias, indexer, cats, langs, volumes, monkeypatch):
    import parse
    monkeypatch.setitem(parse.INDEXER_LANGS, 99, "en")
    r = analyse({"title": title, "seeders": 3, "size": 1, "categories": cats, "indexerId": indexer},
                [alias_tokens(alias)], lang=None)
    assert r.reject is None, r.reject
    assert r.langs == langs
    assert r.volumes == volumes
    other = "fr" if "fr" not in langs else "en"
    assert analyse({"title": title, "seeders": 3, "categories": cats, "indexerId": indexer},
                   [alias_tokens(alias)], lang=other).reject == "wrong_language"


@pytest.mark.parametrize("mark", [
    "[Swedish]", "SWEDiSH", "(Polish Edition)", "DUTCH [CBZ]", "[CBZ] [Portuguese]", "- Danish", "\u2013 Danish", "SWEDiSH-GRP",
    "[Brazilian Portuguese]", "[Simplified Chinese]", "[Traditional Chinese]", "[Chinese Simplified]", "[Dutch Flemish]",
    "[Norwegian Bokm\u00e5l]", "(Russian Language)", "[Dutch, Flemish]",
    "[Portuguese-BR]", "(Swedish, 2019)", "[Language: Swedish]", "- A Novel SWEDiSH [CBZ]"])
def test_a_language_without_a_shelf_is_no_default(mark):
    r = analyse({"title": f"Berserk T01 {mark}", "seeders": 3, "categories": [7030]}, [alias_tokens("Berserk")], lang=None)
    assert r.reject is None and r.langs == set()
    for lang in ("fr", "en"):
        assert analyse(r.raw, [alias_tokens("Berserk")], lang=lang).reject == "wrong_language"


@pytest.mark.parametrize("title,series", [
    ("The Danish Girl T01 [CBZ]", "The Danish Girl"),
    ("Thai Spice T01 - Thai Spice [CBZ]", "Thai Spice"),  # the title twice
    ("Polish T01 - Polish [CBZ]", "Polish"),
    ("Night Shift T01 - A Greek Myth Retold [CBZ]", "Night Shift"),
    ("Night Shift T01 (Swedish Crime 2) [CBZ]", "Night Shift"),
    ("Night Shift T01, translated from the Danish [CBZ]", "Night Shift"),
    ("Night Shift T01 - Dutch Chinese Cooking [CBZ]", "Night Shift"),
    ("Night Shift T01 - Greek-Fire", "Night Shift"),
    ("Night Shift T01 [CBZ]-Magyar", "Night Shift"),  # a release group
    ("Night Shift T01 (Russian Novel) [CBZ]", "Night Shift"),
    ("Night Shift T01 [Maeve Calloway, Brian Czech] [CBZ]", "Night Shift"),
])
def test_a_language_word_that_is_no_mark(title, series):
    aliases = [alias_tokens(series), alias_tokens("\u6771\u4eac")]  # a title in Japanese has no token
    r = analyse({"title": title, "seeders": 3, "categories": [7030]}, aliases, lang=None)
    assert r.reject is None and r.langs == {"fr"}


def test_a_mark_of_a_shelf_wins_over_another_language():
    r = analyse({"title": "Berserk T01 [Swedish] [ENG]", "seeders": 3, "categories": [7030]}, [alias_tokens("Berserk")], lang="en")
    assert r.reject is None and r.langs == {"en"}


def test_english_chapters_are_not_volumes():
    r = analyse({"title": "Berserk c001-c380 (Digital) [EN]", "seeders": 3, "categories": [7030]},
                [alias_tokens("Berserk")], lang="en")
    assert r.reject == "chapters_only"


# ---------- Hard names (all made up) ----------

def read(title, series="Iron Petals", lang=None, **known):
    series = [series] if isinstance(series, str) else series
    return analyse({"title": title, "seeders": 3, "size": 1, "categories": M}, [alias_tokens(a) for a in series], lang=lang, **known)


@pytest.mark.parametrize("title,series", [
    ("L'\u00c9cho des lames T01 [CBZ] FR", "L\u2019\u00c9cho des lames"), ("L\u2019\u00c9cho des lames T01 [CBZ] FR", "L'\u00c9cho des lames"),
    ("Le Coeur de fer T01 [CBZ] FR", "Le C\u0153ur de fer"), ("Smorrebrod T01 [CBZ] FR", "Sm\u00f8rrebr\u00f8d"),
    ("Grosse Strasse Band 1 German", "Gro\u00dfe Stra\u00dfe"), ("Fuer.immer.Rot.Band.01.German.CBZ", "F\u00fcr immer Rot"),
    ("Spy x Petal T01 [CBZ] FR", "SPY\u00d7PETAL"), ("Dont Fall T01 [CBZ] FR", "Don\u2019t Fall"),
    ("Salt and Iron T01 [CBZ] FR", "Salt & Iron"), ("Salt & Iron 01 [CBZ] FR", "Salt and Iron"), ("Sel et Fer T01 [CBZ] FR", "Sel & Fer")])
def test_typographic_letters_and_signs(title, series):
    r = read(title, series)
    assert r.reject is None and r.volumes == {1}


def test_an_and_still_makes_another_title():
    assert read("Salt and Iron T01 [CBZ] FR", "Salt").reject == read("Salt & Iron T01 [CBZ] FR", "Salt").reject == "other_series"
    assert read("Fuer immer Rot T01 [CBZ] FR", "F\u00fcr immer Rot").reject == "other_title"  # not a German name


@pytest.mark.parametrize("title,volumes", [
    ("Iron Petals T01\u2013T12 [CBZ] FR", range(1, 13)), ("Iron Petals Vol. 1\u201312 [CBZ] FR", range(1, 13)),
    ("Iron Petals - Tome 2 - 48 heures [CBR] FR", {2}), ("Iron Petals T02 - 48h [CBR] FR", {2}), ("Iron Petals - 02 - 48 heures [CBR] FR", {2}),
    ("Iron.Petals.T02.48.heures.FRENCH.CBR", {2}), ("Iron Petals T1 - 12 FR CBZ", range(1, 13)),
    ("Iron Petals T1 - 12 [CBZ] FR", range(1, 13)), ("Iron Petals T01 - T12 Le Pack [CBZ] FR", range(1, 13)),
    ("Iron Petals T06 07 et 09 [CBZ] FR", {6, 7, 9}),
    ("Iron Petals T05 v2 [CBZ] FR", {5}), ("Iron Petals v05v2 [CBZ] FR", {5}), ("Iron Petals T05-08 v2 [CBZ] FR", range(5, 9)),
    ("Iron Petals v1 v2 v3 [CBZ] FR", {1, 2, 3}), ("Iron Petals v01, v02 [CBZ] FR", {1, 2}),
    ("Iron Petals v03 300dpi [CBZ] FR", {3}),
    ("Iron Petals 03 v2 [CBZ] FR", {3}), ("Iron Petals 03 (2019) v2 [CBZ] FR", {3}), ("Iron Petals T03 - Le Retour v2 [CBZ] FR", {3}), ("Iron Petals T1 \u00e0 v5 [CBZ] FR", range(1, 6)), ("Iron Petals T03 1.2 Go [CBZ] FR", {3}), ("Iron Petals T01-T12.5 [CBZ] FR", range(1, 13)),
    ("Iron Petals Band 1 bis 12 German CBZ", range(1, 13)), ("Iron Petals Bd. 01-12 German CBZ", range(1, 13)),
    ("Iron.Petals.Bd.03.German.CBZ", {3}), ("Iron Petals Tomo 1 al 12 [ESP] CBZ", range(1, 13)),
    ("Iron Petals N\u00ba 3 [ESP] CBZ", {3}), ("Iron Petals N\u00b03 [CBZ] FR", {3}), ("Iron Petals Volumi 1-12 [ITA] CBR", range(1, 13)),
    ("Iron Petals (12 volumes) [CBZ] FR", range(1, 13)), ("BD - Iron Petals - T03 FR CBR", {3})])
def test_volume_numbers(title, volumes):
    r = read(title)
    assert r.reject is None and r.volumes == set(volumes) and r.variant == "Standard"


@pytest.mark.parametrize("title", ["Iron Petals - Tome 12.5 [CBZ] FR", "Iron Petals v12.5 (Digital)", "Iron.Petals.T12.5.FRENCH.CBZ",
                                   "Iron Petals 12.5 [CBZ] FR"])
def test_half_a_volume_is_no_volume(title):
    assert read(title).reject == "no_volumes"


@pytest.mark.parametrize("title,series,ok", [
    ("Iron Petals 100 Years Later T01 [CBZ] FR", "Iron Petals", False), ("Iron Petals 2 v01 (2022) (Digital)", "Iron Petals", False),
    ("Iron Petals Part 2 v01 (Digital)", "Iron Petals", False), ("Yokai No. 8 T03 [CBZ] FR", "Yokai", False),
    ("Yokai N\u00b08 T03 [CBZ] FR", "Yokai N\u00b08", True), ("Station 9 T03 [CBZ] FR", "Station 9", True),
    ("Seven Doors 12 T03 [CBZ] FR", "Seven Doors 12", True), ("Seven Doors 12 T03 [CBZ] FR", "Seven Doors", False),
    ("Seven Doors 03 [CBZ] FR", "Seven Doors", True), ("Iron.Petals.2019.v03.Digital", "Iron Petals", True),
    ("Iron Petals 72 tomes T03 [CBZ] FR", "Iron Petals", True), ("Iron Petals 01-34 (T01 \u00e0 T34) FR", "Iron Petals", True),
    ("Iron Petals 03 - Le Retour v2 [CBZ] FR", "Iron Petals", True), ("Iron Petals 3-in-1 Edition v03 (Digital)", "Iron Petals", True)])
def test_a_number_after_the_name_may_start_another_title(title, series, ok):
    r = read(title, series)
    assert (r.reject is None and 3 in r.volumes) if ok else r.reject == "other_series"


@pytest.mark.parametrize("title,series,ok", [
    ("Iron Petals S T01 [CBZ] FR", "Iron Petals", False), ("Iron.Petals.S.T01.FRENCH.CBZ", "Iron Petals", False),
    ("Iron Petals S T01 [CBZ] FR", "Iron Petals S", True), ("Iron Petals Collector's Edition T01 [CBZ] FR", "Iron Petals", True),
    ("Iron Petals's T01 [CBZ] FR", "Iron Petals", True), ("Iron Petals\u00b4s T01 [CBZ] FR", "Iron Petals", True),
    ("Iron Petals`s T01 [CBZ] FR", "Iron Petals", True), ("Iron.Petals.s.T01.FR.CBZ", "Iron Petals", True), ("Yokai's Garden T01 [CBZ] FR", "Yokai's Garden", True)])
def test_a_lone_s_after_the_name_makes_another_title(title, series, ok):
    r = read(title, series)
    assert (r.reject is None and r.volumes == {1}) if ok else r.reject == "other_series"


@pytest.mark.parametrize("title,volumes", [
    ("Iron Petals T01T02 [CBZ] FR", {1, 2}), ("Iron.Petals.T01T03.FRENCH.CBZ", {1, 2, 3}), ("Iron Petals [T09T10T11] FR", {9, 10, 11}),
    ("Iron Petals T01T03T05 [CBZ] FR", {1, 3, 5}),
    ("Iron Petals T05v2 [CBZ] FR", {5}), ("Iron Petals T01 T02 [CBZ] FR", {1, 2})])
def test_volumes_glued_together_are_all_read(title, volumes):
    r = read(title)
    assert r.reject is None and r.volumes == volumes


def test_a_series_named_with_a_number_is_not_the_shorter_one():
    from parse import match_series
    assert not match_series("Yokai No. 8", [["yokai"]])[0]  # a library series, not a release


@pytest.mark.parametrize("title", [
    "Iron Petals T01-T03 [Light Novel] [EPUB] FR", "Iron Petals v03 [LN] [EPUB] English", "Iron Petals (Light Novel) v01-12 [EPUB]",
    "Iron Petals T01 (Roman) [EPUB] FR", "Iron Petals T01-T03 Roman FR EPUB", "Iron Petals [Novel] Vol. 1-3 English EPUB"])
def test_a_light_novel_is_not_the_manga(title):
    assert read(title).reject == "spin_off"


@pytest.mark.parametrize("title,series", [
    ("Iron Petals v01 (Graphic Novel) (Digital)", "Iron Petals"), ("Iron Petals T01 (Roman graphique) [CBR] FR", "Iron Petals"),
    ("Iron Petals T01 - Le Roman de la pluie [CBR] FR", "Iron Petals"), ("Iron Petals T01 (Roman Osgood) [CBR] FR", "Iron Petals"),
    ("Roman Garden T01 [CBZ] FR", "Roman Garden"), ("The Sample Room T01 [CBZ] FR", "The Sample Room")])
def test_words_that_only_look_like_a_novel_or_a_sample(title, series):
    r = read(title, series)
    assert r.reject is None and r.volumes == {1}


def test_a_sample_is_refused():
    assert read("Iron Petals v01 (Preview) (Digital)").reject == read("Iron Petals T01 - Extrait [PDF] FR").reject == "sample"


@pytest.mark.parametrize("title,variant", [
    ("Iron Petals v01-05 (VIZBIG Edition) (Digital)", "VIZBIG"), ("Iron Petals v01 (Master Edition) (Digital)", "Master"),
    ("Iron Petals Master Edition v01 (Digital)", "Master"), ("Iron Petals v01 (Colossal Edition) (Digital)", "Colossale"),
    ("Iron Petals v01 (Complete Edition) (Digital)", "Complete"), ("Iron Petals v01 (10th Anniversary Edition) (Digital)", "Anniversary"),
    ("Iron Petals Band 1 (Massiv) German CBZ", "Massiv"),
    ("Iron Petals T01-T12 \u00c9dition Compl\u00e8te [CBZ] FR", "Standard"), ("Iron Petals T01 (Digital Edition) FR", "Standard"),
    ("Iron Petals Complete v01-12 (Digital)", "Standard"), ("Iron Petals T01 - Le Master Noir [CBR] FR", "Standard")])
def test_editions(title, variant):
    r = read(title)
    assert r.reject is None and r.variant == variant


def test_an_edition_word_of_the_title_is_no_edition():
    assert read("Perfect Garden T01 [CBZ] FR", "Perfect Garden").variant == "Standard"
    assert read("Perfect Garden Perfect Edition T01 [CBZ] FR", "Perfect Garden").variant == "Perfect"
    both = ["Iron Petals", "Iron Petals Full Color"]  # one entry for two editions: the word tells them apart
    assert read("Iron Petals Full Color T01 [CBZ] FR", both).variant == "Couleur" and read("Iron Petals T01 [CBZ] FR", both).variant == "Standard"


@pytest.mark.parametrize("title", [
    "Night Harbor 002 (2019) (Digital)", "Night Harbor 001-012 (2019-2020) (Digital)", "Night Harbor #2 (2019) (Digital)",
    "Night Harbor No. 2 (2019) (Digital)", "Night Harbor v2 001 (2021) (Digital)", "Night Harbor Vol. 2 #3 (2019) (Digital)",
    "Night Harbor 112 [English] CBR"])
def test_single_issues_are_not_volumes(title):
    r = read(title, "Night Harbor")
    assert r.reject == "single_issue" and not r.volumes


@pytest.mark.parametrize("title", [
    "Night Harbor v02 (2019) (Digital)", "Night Harbor Vol. 2 (2019) (Digital)", "Night Harbor v002 (2019) (Digital)",
    "Night Harbor v02 300dpi (Digital)", "Night Harbor 02 (2019) (Digital)", "Night Harbor - 02 - Le Phare [CBR] FR",
    "Night Harbor 02 - Le Phare [CBR] FR", "Night Harbor 002 - Le Phare [CBR] FR", "Night Harbor #02 [CBR] FR"])
def test_albums_and_collected_volumes_are_volumes(title):  # "02 (2019) (Digital)" cannot be told: taken, as before
    r = read(title, "Night Harbor")
    assert r.reject is None and r.volumes == {2}


def test_the_author_before_the_title():
    authors = {"naoko", "urasaka"}
    assert read("Naoko Urasaka - Iron Petals T01-T12 [CBZ] FR", authors=authors).volumes == set(range(1, 13))
    assert read("N. Urasaka - Iron Petals T01 [CBZ] FR", authors=authors).volumes == {1}
    assert read("Dawn Lanterns - Iron Petals T01 [CBZ] FR", authors=authors).reject == "other_series"
    assert read("Naoko Urasaka - Iron Petals T01 [CBZ] FR").reject == "other_series"  # an unknown author: maybe a title


@pytest.mark.parametrize("mark", [
    "[PT-BR]", "[PTBR]", "[pt]", "[NL]", "[PL]", "NL [CBZ]", "- PL - [CBZ]", "[Svensk]", "PERSiAN", "[Tagalog]", "[Bahasa Indonesia]",
    "[N\u00e9erlandais]", "[Polnisch]", "[NO]", "[CBZ PL]"])
def test_more_languages_without_a_shelf(mark):
    assert read(f"Iron Petals T01 {mark}").langs == set()


@pytest.mark.parametrize("mark,lang", [
    ("[FRA]", "fr"), ("[FRE]", "fr"), ("[Franz\u00f6sisch]", "fr"), ("[Franc\u00e9s]", "fr"), ("[Englisch]", "en"), ("[en]", "en"),
    ("[Italien]", "it"), ("[it]", "it"), ("[Espagnol]", "es"), ("[Espa\u00f1ol Latino]", "es"), ("[LATAM]", "es")])
def test_marks_of_a_shelf(mark, lang):
    assert read(f"Iron Petals T01 {mark} [CBZ]").langs == {lang}


@pytest.mark.parametrize("title", [
    "Iron Petals T01 - Un jardin italien [CBZ]", "Iron Petals T01 - K.O. [CBZ]", "Iron Petals T01 (1 de 3) [CBZ]", "Iron Petals T01 PT 2 [CBZ]",
    "Iron Petals T01 it is no more [CBZ]", "Iron Petals [No. 1] [CBZ]", "Iron Petals T01 - Le Vent se l\u00e8ve et tombe [CBZ]",
    "IRON PETALS T01 - LE TEMPS DE L'OMBRE [CBZ]", "IRON PETALS T01 - PL ET NL [CBZ]"])
def test_short_words_that_are_no_mark(title):
    assert read(title).langs == {"fr"}


@pytest.mark.parametrize("title,series,lang", [
    ("LES LARMES DE DIEU T01-T44 CBZ", "Les Larmes de Dieu", "fr"), ("LES LARMES DE DIEU T01 EN CBZ", "Les Larmes de Dieu", "en"),
    ("LES LARMES DE DIEU T01 [DE]", "Les Larmes de Dieu", "de"), ("EN T01 [CBZ]", "En", "fr"), ("En T01 [EN] [CBZ]", "En", "en"),
    ("Raw Courage T01 [CBZ]", "Raw Courage", "fr"), ("Raw Courage T01 [RAW]", "Raw Courage", "ja"),
    ("The English Club T01 [CBZ]", "The English Club", "fr"), ("The English Club T01 [English]", "The English Club", "en")])
def test_language_words_of_a_title(title, series, lang):
    r = read(title, series)
    assert r.reject is None and r.langs == {lang}


def test_an_and_in_a_book_or_a_magazine():
    import parse_book
    import parse_mag
    book = parse_book.Work([("Salt & Iron", None), ("Salt & Iron", "en")], ["Pim Norwood"])
    raw = {"title": "Pim Norwood - Salt and Iron [EPUB]", "size": 2**21, "categories": [7020]}
    assert parse_book.analyse(raw, book).reject is None
    assert parse_book.analyse({**raw, "title": "Pim Norwood - Salt and Iron [Italien] [EPUB]"}, book).langs == {"it"}
    salt = parse_book.Work([("Salt", None), ("Salt", "en")], ["Pim Norwood"])
    assert parse_book.analyse(raw, salt).reject == "other_title"
    assert parse_mag.match_title("Byte and Notes N\u00b012", [alias_tokens("Byte & Notes")])[0]
