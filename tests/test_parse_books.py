"""Book releases (app/parse_book.py) on made-up works and release names, French and English: title in order,
short titles anchored on the author's surname, formats, languages, and every refusal code."""
import pytest

import parse_book as pb
from parse_book import Work

MAISON = Work(titles=[("La Maison des Brumes", "fr"), ("The House of Mists", "en")], authors=["Claire Vautrin"])
SEL = Work(titles=[("Sel", "fr"), ("Salt", "en")], authors=["Jules Marchand"])
FLEUVE = Work(titles=[("Le Fleuve noir", "fr"), ("The Black River", "en")], authors=["Paul Ravel"], position="2",
              others=("La Tour de sel", "La Nuit du fleuve noir"))
GLASS = Work(titles=[("Glass", "en"), ("Verre", "fr")], authors=["Nora Quill"], others=("Glass Harbor",))
PORT = Work(titles=[("Le Dernier Port", "fr")], authors=["Hugo Ferrand"])
CENDRES = Work(titles=[("Cendres", "fr"), ("Ashes", "en")], authors=["Léa Moreau"])
ORCHARD = Work(titles=[("The Orchard Keeper's Daughter", "en"), ("La Fille du gardien du verger", "fr")],
               authors=["Maeve Calloway"])
NUIT = Work(titles=[("Nuit", "fr"), ("Night", "en")], authors=["Sami Haddad"], others=("Nuit blanche",))
ATLAS = Work(titles=[("Atlas des villes oubliées: Carnets", None)], authors=["Irène Dumas-Lacroix"])
CODE = Work(titles=[("Le Code des marées", "fr"), ("The Tide Code", "en")], authors=["J.R. Halden"])
WORKS = {"maison": MAISON, "sel": SEL, "fleuve": FLEUVE, "glass": GLASS, "port": PORT, "cendres": CENDRES,
         "orchard": ORCHARD, "nuit": NUIT, "atlas": ATLAS, "code": CODE}

# (release name, work, shelf language or None, expected refusal or None)
CASES = [
    # the title, in order, in many shapes
    ("Claire Vautrin - La Maison des Brumes (2024) [EPUB]", "maison", "fr", None),
    ("La Maison des Brumes - Claire Vautrin.epub", "maison", "fr", None),
    ("La.Maison.des.Brumes.Claire.Vautrin.FRENCH.EPUB-NOGRP", "maison", "fr", None),
    ("Vautrin, Claire - La maison des brumes [epub]", "maison", "fr", None),
    ("La Maison des Brumes de Claire Vautrin (Retail) epub", "maison", "fr", None),
    ("[EPUB] La Maison des Brumes - Claire Vautrin", "maison", "fr", None),
    ("Claire Vautrin La Maison des Brumes 2024 ebook FR", "maison", "fr", None),
    ("Maison des Brumes (La) - Claire Vautrin [PDF]", "maison", "fr", None),
    ("Claire Vautrin - The House of Mists (2025) [EPUB]", "maison", "en", None),
    ("The House of Mists by Claire Vautrin epub", "maison", "en", None),
    ("House.of.Mists.Claire.Vautrin.2025.RETAIL.EPUB", "maison", "en", None),
    ("Claire Vautrin - The House of Mists [azw3]", "maison", "en", None),
    ("Claire Vautrin - The House of Mists [mobi]", "maison", "en", None),
    ("Claire Vautrin - La Maison des Brumes [epub, mobi, azw3]", "maison", "fr", None),
    ("Claire Vautrin - La Maison", "maison", "fr", "other_title"),
    ("Claire Vautrin - Les Brumes", "maison", "fr", "other_title"),
    ("Claire Vautrin - La Maison des Brumes du Nord [epub]", "maison", "fr", "other_title"),
    ("Claire Vautrin - Retour à la Maison des Brumes [epub]", "maison", "fr", "other_title"),
    ("Claire Vautrin - Brumes des Maisons [epub]", "maison", "fr", "other_title"),
    ("Le Jardin des Brumes - Claire Vautrin epub", "maison", "fr", "other_title"),
    ("Marc Dupuis - La Maison des Brumes [epub]", "maison", "fr", "wrong_author"),
    ("La Maison des Brumes by Robert Allen [epub]", "maison", "en", "wrong_author"),
    ("La Maison des Brumes - Claire Vautrin (2024) [EPUB] ENGLISH", "maison", "fr", "wrong_language"),
    ("Claire Vautrin - The House of Mists [EPUB]", "maison", "fr", "wrong_language"),
    ("Claire Vautrin - La Maison des Brumes [EPUB]", "maison", "en", "wrong_language"),
    ("Claire Vautrin - The House of Mists [EPUB] FRENCH", "maison", "fr", None),
    ("Claire Vautrin - La Maison des Brumes (extrait) [epub]", "maison", "fr", "sample"),
    ("Claire Vautrin - The House of Mists SAMPLE epub", "maison", "en", "sample"),
    ("Claire Vautrin - The House of Mists (preview chapters) epub", "maison", "en", "sample"),
    ("Claire Vautrin - La Maison des Brumes [MP3]", "maison", "fr", "wrong_medium"),
    ("Claire Vautrin - La Maison des Brumes (Livre audio) lu par Anne Roy", "maison", "fr", "wrong_medium"),
    ("Claire Vautrin - The House of Mists [M4B] Unabridged", "maison", "en", "wrong_medium"),
    ("Claire Vautrin - The House of Mists Audiobook 64kbps", "maison", "en", "wrong_medium"),
    ("La Maison des Brumes - BD - Claire Vautrin [CBZ]", "maison", "fr", "wrong_medium"),
    ("La Maison des Brumes (roman graphique) Claire Vautrin", "maison", "fr", "wrong_medium"),
    ("The House of Mists - Graphic Novel - Claire Vautrin", "maison", "en", "wrong_medium"),
    ("The House of Mists Manga Claire Vautrin", "maison", "en", "wrong_medium"),
    ("Claire Vautrin - La Maison des Brumes (2024) [EPUB]", "maison", None, None),
    # short titles need the author's surname
    ("Jules Marchand - Sel (2023) [EPUB]", "sel", "fr", None),
    ("Sel - Jules Marchand epub", "sel", "fr", None),
    ("Marchand, Jules - Sel.epub", "sel", "fr", None),
    ("Sel.Marchand.2023.FRENCH.EPUB", "sel", "fr", None),
    ("Sel [EPUB]", "sel", "fr", "wrong_author"),
    ("Sel (2023) FRENCH epub", "sel", "fr", "wrong_author"),
    ("Anna Berg - Sel [EPUB]", "sel", "fr", "wrong_author"),
    ("Sel - Anna Berg [EPUB]", "sel", "fr", "wrong_author"),
    ("Jules Marchand - Salt [EPUB]", "sel", "en", None),
    ("Salt by Jules Marchand epub", "sel", "en", None),
    ("Salt [EPUB]", "sel", "en", "wrong_author"),
    ("Salt - Kevin Doyle [epub]", "sel", "en", "wrong_author"),
    ("Jules Marchand - Sel de mer [EPUB]", "sel", "fr", "other_title"),
    ("Jules Marchand - Le Sel et la Cendre [EPUB]", "sel", "fr", "other_title"),
    ("Jules Marchand - Sel (Integrale) [EPUB]", "sel", "fr", None),
    ("Jules Marchand - Sel [MP3]", "sel", "fr", "wrong_medium"),
    ("Jules Marchand - Sel extrait epub", "sel", "fr", "sample"),
    ("Jules Marchand - Salt [EPUB]", "sel", "fr", "wrong_language"),
    ("Nora Quill - Glass (2022) [EPUB]", "glass", "en", None),
    ("Glass by Nora Quill [retail epub]", "glass", "en", None),
    ("Glass [EPUB]", "glass", "en", "wrong_author"),
    ("Nora Quill - Glass Harbor [EPUB]", "glass", "en", "other_title"),
    ("Nora.Quill.Glass.Harbor.EPUB", "glass", "en", "other_title"),
    ("Nora Quill - Glass Houses [EPUB]", "glass", "en", "other_title"),
    ("Glass - Dan Wright - 2019 epub", "glass", "en", "wrong_author"),
    ("Nora Quill - Verre [EPUB]", "glass", "fr", None),
    ("Nora Quill - Verre [EPUB]", "glass", "en", "wrong_language"),
    ("Verre - Nora Quill FRENCH epub", "glass", "fr", None),
    ("Sami Haddad - Nuit [EPUB]", "nuit", "fr", None),
    ("Nuit - Sami Haddad (2021) epub", "nuit", "fr", None),
    ("Sami Haddad - Nuit blanche [EPUB]", "nuit", "fr", "other_title"),
    ("Nuit [EPUB]", "nuit", "fr", "wrong_author"),
    ("Sami Haddad - Night [EPUB]", "nuit", "en", None),
    ("Night - Sami Haddad [mobi]", "nuit", "en", None),
    ("Sami Haddad - Night Shift [EPUB]", "nuit", "en", "other_title"),
    ("Léa Moreau - Cendres [EPUB]", "cendres", "fr", None),
    ("Lea Moreau - Cendres (2020) epub", "cendres", "fr", None),
    ("Cendres - Moreau Léa - epub", "cendres", "fr", None),
    ("Cendres [EPUB]", "cendres", "fr", "wrong_author"),
    ("Cendres - Victor Lenoir [epub]", "cendres", "fr", "wrong_author"),
    ("Léa Moreau - Cendres et Poussière [EPUB]", "cendres", "fr", "other_title"),
    ("Lea Moreau - Ashes [EPUB]", "cendres", "en", None),
    ("Ashes by Lea Moreau epub", "cendres", "en", None),
    ("Ashes of Empire - Lea Moreau epub", "cendres", "en", "other_title"),
    ("Le Dernier Port - Hugo Ferrand [EPUB]", "port", "fr", None),
    ("Hugo Ferrand - Le Dernier Port (2019) [PDF]", "port", "fr", None),
    ("Dernier Port (Le) - Ferrand Hugo epub", "port", "fr", None),
    ("Le Dernier Port [EPUB]", "port", "fr", None),
    ("Dernier.Port.FRENCH.EPUB", "port", "fr", None),
    ("Le Dernier Port de Lune - Hugo Ferrand epub", "port", "fr", "other_title"),
    ("Le Dernier Portrait - Hugo Ferrand epub", "port", "fr", "other_title"),
    ("Le Dernier Port - Hugo Ferrand [MOBI]", "port", "fr", None),
    ("Le Dernier Port - Hugo Ferrand (Coffret 3 romans) epub", "port", "fr", None),
    # a series: the number counts, other books of the series are other titles
    ("Paul Ravel - Les Veilleurs T02 - Le Fleuve noir [EPUB]", "fleuve", "fr", None),
    ("Paul Ravel - Les Veilleurs, Tome 2 : Le Fleuve noir [epub]", "fleuve", "fr", None),
    ("Le Fleuve noir (Les Veilleurs 2) - Paul Ravel epub", "fleuve", "fr", None),
    ("Paul Ravel - Le Fleuve noir [EPUB]", "fleuve", "fr", None),
    ("Paul Ravel - Les Veilleurs T03 - Le Fleuve noir [EPUB]", "fleuve", "fr", "other_title"),
    ("Paul Ravel - Les Veilleurs T01 - La Tour de sel [EPUB]", "fleuve", "fr", "other_title"),
    ("Paul Ravel - La Nuit du fleuve noir [EPUB]", "fleuve", "fr", "other_title"),
    ("Paul Ravel - Les Veilleurs - Tomes 1 a 3 [EPUB]", "fleuve", "fr", "other_title"),
    ("Paul Ravel - Les Veilleurs Integrale T01-T03 (La Tour de sel, Le Fleuve noir, Le Dernier Veilleur) [EPUB]",
     "fleuve", "fr", None),
    ("Paul Ravel - The Black River (The Watchers Book 2) [EPUB]", "fleuve", "en", None),
    ("The Black River by Paul Ravel epub", "fleuve", "en", None),
    ("Paul Ravel - The Black River (The Watchers Book 3) [EPUB]", "fleuve", "en", "other_title"),
    ("Paul Ravel - The Black Riverside [EPUB]", "fleuve", "en", "other_title"),
    ("Maeve Calloway - The Orchard Keeper's Daughter (2023) [EPUB]", "orchard", "en", None),
    ("The Orchard Keepers Daughter - Maeve Calloway epub", "orchard", "en", None),
    ("The.Orchard.Keepers.Daughter.2023.RETAIL.EPUB-GRP", "orchard", "en", None),
    ("Orchard Keeper's Daughter, The - Calloway, Maeve [mobi]", "orchard", "en", None),
    ("Maeve Calloway - La Fille du gardien du verger [EPUB]", "orchard", "fr", None),
    ("La Fille du gardien du verger - Maeve Calloway FRENCH epub", "orchard", "fr", None),
    ("The Orchard Keeper - Maeve Calloway [EPUB]", "orchard", "en", "other_title"),
    ("The Orchard Keeper's Daughter - Summary and Analysis [EPUB]", "orchard", "en", "other_title"),
    ("Fiche de lecture - La Fille du gardien du verger [EPUB]", "orchard", "fr", "other_title"),
    ("Maeve Calloway - The Orchard Keeper's Daughter: A Novel [EPUB]", "orchard", "en", None),
    ("Claire Vautrin - The House of Mists (Revised Edition) [EPUB]", "maison", "en", None),
    ("Nora Quill - Glass (The Harbor Series 1) [EPUB]", "glass", "en", None),
    ("The Orchard Keeper's Daughter - John Miller [EPUB]", "orchard", "en", "wrong_author"),
    ("Maeve Calloway - The Orchard Keeper's Daughter [MP3] Narrated by Ann Ruiz", "orchard", "en", "wrong_medium"),
    ("Maeve Calloway - The Orchard Keeper's Daughter [EPUB] GERMAN", "orchard", "en", "wrong_language"),
    ("Maeve Calloway - The Orchard Keeper's Daughter (Excerpt) [EPUB]", "orchard", "en", "sample"),
    ("Irène Dumas-Lacroix - Atlas des villes oubliées [EPUB]", "atlas", "fr", None),
    ("Atlas des villes oubliées - Carnets - Irene Dumas-Lacroix epub", "atlas", "fr", None),
    ("Atlas.des.villes.oubliees.Dumas-Lacroix.EPUB", "atlas", "fr", None),
    ("Atlas des villes - Irene Dumas-Lacroix epub", "atlas", "fr", "other_title"),
    ("J.R. Halden - Le Code des marées [EPUB]", "code", "fr", None),
    ("Halden, J.R. - Le Code des marees epub", "code", "fr", None),
    ("Le Code des marées - J. R. Halden [PDF]", "code", "fr", None),
    ("J.R. Halden - The Tide Code [EPUB]", "code", "en", None),
    ("The Tide Code by J.R. Halden (Retail) epub", "code", "en", None),
    ("The Tide Code - Peter Long [epub]", "code", "en", "wrong_author"),
    ("J.R. Halden - Le Code des marées [CBR]", "code", "fr", "wrong_medium"),
    ("J.R. Halden - Le Code des marées (lu par Marc Petit) [MP3]", "code", "fr", "wrong_medium"),
]


def check(name, key, lang, expected):
    raw = {"title": name, "seeders": 5, "size": 2 * 2**20, "infoHash": "ab" * 20, "categories": [{"id": 7000}]}
    return pb.analyse(raw, WORKS[key], lang=lang)


@pytest.mark.parametrize(("name", "key", "lang", "expected"), CASES, ids=[c[0][:60] for c in CASES])
def test_release_names(name, key, lang, expected):
    r = check(name, key, lang, expected)
    assert r.reject == expected, (r.reject, r.langs)
    if expected is None:
        assert r.volumes == {1} and r.variant == "Standard"


def test_enough_fixtures_in_both_languages():
    assert len(CASES) >= 130
    assert sum(1 for c in CASES if c[2] == "en") >= 35 and sum(1 for c in CASES if c[2] == "fr") >= 70


def raw(title, size=2 * 2**20, cats=(7000,), seeders=5):
    return {"title": title, "seeders": seeders, "size": size, "infoHash": "cd" * 20, "categories": [{"id": c} for c in cats]}


def test_formats_retail_and_the_best_of_a_multi_format_release():
    r = pb.analyse(raw("Claire Vautrin - La Maison des Brumes [mobi, azw3, epub, pdf] Retail"), MAISON, lang="fr")
    assert r.formats == {"mobi", "azw3", "epub", "pdf"} and r.fmt == "epub" and r.retail and r.official
    r = pb.analyse(raw("Claire Vautrin - La Maison des Brumes [kepub]"), MAISON, lang="fr")
    assert r.fmt == "epub" and not r.retail
    assert pb.analyse(raw("Claire Vautrin - La Maison des Brumes [azw]"), MAISON).fmt == "azw3"
    assert pb.analyse(raw("Claire Vautrin - La Maison des Brumes"), MAISON).fmt is None


def test_collections_are_flagged_not_refused():
    for name, work in (("Jules Marchand - Sel (Integrale) [EPUB]", SEL),
                       ("Le Dernier Port - Hugo Ferrand (Coffret 3 romans) epub", PORT),
                       ("Paul Ravel - Les Veilleurs Integrale T01-T03 (La Tour de sel, Le Fleuve noir) [EPUB]", FLEUVE),
                       ("Claire Vautrin - La Maison des Brumes + 4 romans (Collection) epub", MAISON),
                       ("Claire Vautrin - La Maison des Brumes - Box Set [EPUB]", MAISON),
                       ("The House of Mists - 5 Book Series - Claire Vautrin [epub]", MAISON),
                       ("Claire Vautrin - The House of Mists eBook - 5 Book Series", MAISON),
                       ("Claire Vautrin - The House of Mists (7-Book Bundle) [EPUB]", MAISON),
                       ("Claire Vautrin - The House of Mists - 7 ebooks", MAISON)):
        r = pb.analyse(raw(name), work)
        assert r.reject is None and r.collection, (name, r.reject)
    assert not pb.analyse(raw("Claire Vautrin - La Maison des Brumes [EPUB]"), MAISON).collection
    for name in ("Paul Ravel - The Black River (Book 2) eBooks", "Paul Ravel - Le Fleuve noir Tome 2 ebooks",
                 "Paul.Ravel.The.Black.River.Vol.2.eBooks-GRP", "Paul Ravel - The Black River (Book 2) Book Series"):
        r = pb.analyse(raw(name), FLEUVE)  # the number of the book, not a count
        assert r.reject is None and not r.collection, (name, r.reject)


def test_language_comes_from_tags_then_from_the_title_matched_then_defaults():
    assert pb.analyse(raw("Claire Vautrin - The House of Mists [EPUB]"), MAISON).langs == {"en"}
    assert pb.analyse(raw("Claire Vautrin - La Maison des Brumes [EPUB]"), MAISON).langs == {"fr"}
    assert pb.analyse(raw("Claire Vautrin - The House of Mists [EPUB] FRENCH"), MAISON).langs == {"fr"}
    same = Work(titles=[("Dune Rouge", "fr"), ("Dune Rouge", "en")], authors=["Ana Lys"])
    assert pb.analyse(raw("Ana Lys - Dune Rouge [EPUB]"), same).langs == {"fr"}  # RELEASE_LANG decides
    assert pb.analyse(raw("Ana Lys - Dune Rouge [EPUB] ENG"), same).langs == {"en"}


def test_a_language_without_a_shelf_is_on_none():
    lantern = Work(titles=[("The Danish Lantern", "en")], authors=["Aino Finnish"])
    lessons = Work(titles=[("Finnish Lessons", "en")], authors=["Aino Finnish"])
    winter = Work(titles=[("Russian Winter: A Novel", "en")], authors=["Nora Quill"])
    for name, work, langs in (
            ("Claire.Vautrin.The.House.of.Mists.2025.SWEDiSH.RETAiL.ePub.eBook-GRP", MAISON, set()),
            ("Claire Vautrin - The House of Mists [Swedish] [EPUB]", MAISON, set()),
            ("Claire Vautrin - The House of Mists (Polish Edition).epub", MAISON, set()),
            ("Claire Vautrin - The House of Mists \u2013 Danish (epub)", MAISON, set()),
            ("Claire.Vautrin.The.House.of.Mists.EPUB.SWEDiSH-GRP", MAISON, set()),
            ("The.House.of.Mists.Claire.Vautrin.SWEDiSH.EPUB-GRP", MAISON, set()),
            ("Claire Vautrin - The House of Mists [Brazilian Portuguese] [EPUB]", MAISON, set()),
            ("Claire Vautrin - The House of Mists [Dutch, Flemish] [EPUB]", MAISON, set()),
            ("Claire Vautrin - The House of Mists - A Novel SWEDiSH ePub", MAISON, set()),
            ("Claire Vautrin - The House of Mists (Russian Novel) [EPUB]", MAISON, {"en"}),
            ("Aino.Finnish.The.Danish.Lantern.2024.DANiSH.ePub-GRP", lantern, set()),
            ("Aino Finnish - The Danish Lantern (2024) [EPUB]", lantern, {"en"}),
            ("Aino Finnish - Finnish Lessons [EPUB]", lessons, {"en"}),
            ("Finnish, Aino - Finnish Lessons [EPUB]", lessons, {"en"}),
            ("Nora Quill - Russian Winter (Russian Winter) [EPUB]", winter, {"en"}),
            ("Nora Quill - [Russian Winter] - Russian Winter (retail).epub", winter, {"en"}),
            ("Vautrin, Claire; Czech, Brian - The House of Mists [EPUB]", MAISON, {"en"}),
            ("Claire Vautrin - The House of Mists [EPUB]-Greek", MAISON, {"en"}),
            ("Claire Vautrin - The House of Mists: A Swedish Mystery [EPUB]", MAISON, {"en"}),
            ("Claire Vautrin - The House of Mists (Greek Islands, 2) [EPUB]", MAISON, {"en"})):
        assert pb.analyse(raw(name), work).langs == langs, name
        assert pb.analyse(raw(name), work, lang="en").reject == (None if langs else "wrong_language"), name


def test_category_size_and_seeders():
    assert pb.analyse(raw("Claire Vautrin - La Maison des Brumes [EPUB]", cats=(7030,)), MAISON).reject == "wrong_category"
    assert pb.analyse(raw("Claire Vautrin - La Maison des Brumes [EPUB]", cats=(7020,)), MAISON).reject is None
    assert pb.analyse(raw("Claire Vautrin - La Maison des Brumes [EPUB]", size=4000), MAISON).reject == "sample"
    r = pb.analyse(raw("Claire Vautrin - La Maison des Brumes [EPUB]", seeders=0), MAISON)
    assert r.reject is None and not r.alive


def test_audiobook_medium():
    r = pb.analyse(raw("Claire Vautrin - La Maison des Brumes [M4B] 128kbps lu par Anne Roy", cats=(3030,)), MAISON,
                   categories={3030}, medium=pb.AUDIO)
    assert r.reject is None and r.fmt == "m4b" and r.bitrate == 128
    r = pb.analyse(raw("Claire Vautrin - The House of Mists [MP3] Abridged", cats=(3030,)), MAISON, categories={3030},
                   medium=pb.AUDIO)
    assert r.reject == "abridged"
    r = pb.analyse(raw("Claire Vautrin - The House of Mists [EPUB]", cats=(3030,)), MAISON, categories={3030},
                   medium=pb.AUDIO)
    assert r.reject == "wrong_medium"


def test_audiobook_discs_bitrates_and_folders():
    def audio(title):
        return pb.analyse(raw(title, size=300 * 2**20, cats=(3030,)), MAISON, categories={3030}, medium=pb.AUDIO)
    r = audio("Claire Vautrin - La Maison des Brumes - Livre audio 2CD [MP3 64k]")
    assert r.reject is None and r.fmt == "mp3" and r.bitrate == 64 and r.discs == 2
    r = audio("Claire Vautrin - La Maison des Brumes (CD1 CD2 CD3) mp3")
    assert r.reject is None and r.discs == 3
    r = audio("Claire Vautrin - La Maison des Brumes [M4B a 125 kb/s] Unabridged")
    assert r.reject is None and r.fmt == "m4b" and r.bitrate == 125 and not r.abridged
    r = audio("Claire Vautrin - La Maison des Brumes Disque 1 flac")
    assert r.reject is None and r.fmt == "flac" and r.discs == 1
    ebook = pb.analyse(raw("Claire Vautrin - La Maison des Brumes 2CD [MP3]"), MAISON, lang="fr")
    assert ebook.reject == "wrong_medium"  # the ebook search never takes an audiobook


def test_side_books_of_an_author():
    for title in ("The Orchard Keeper's Daughter: Summary and Study Guide", "Les Veilleurs - Coffret 3 tomes",
                  "Study guide to Glass", "Fiche de lecture : Le Dernier Port", "Collected Stories Box Set",
                  "Nora Quill: The Complete Novels", "Glass, Books 1-3"):
        assert pb.is_side_book(title), title
    for title in ("The Orchard Keeper's Daughter", "Le Fleuve noir", "Notes from the Lighthouse"):
        assert not pb.is_side_book(title, own_titles=[title]), title
    assert not pb.is_side_book("La Nuit du fleuve noir")


def test_best_format_of_a_book_folder():
    names = ["Sel.mobi", "Sel.pdf", "Sel.epub", "cover.jpg"]
    assert pb.best_format(names, ["epub", "azw3", "pdf"]) == "Sel.epub"
    assert pb.best_format(["Sel.mobi", "Sel.pdf"], ["epub", "azw3", "pdf"]) == "Sel.pdf"
    assert pb.best_format(["Sel.mobi"], ["epub"]) is None
