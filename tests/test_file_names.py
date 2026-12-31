"""What a file of a series folder is, from its name: a volume, a special, or something Lire leaves alone. A wrong answer
renames an artbook to volume 1, hides a volume behind it, or packs nothing because a guide holds the number."""
import zipfile
from pathlib import PurePosixPath

import pytest
from pack import files_under, hidden, pack_images
from tidy import classify, folder_reader, is_numbered_special, plan_folder, volumes_held

S = "Hana Saga"


def moves(plan):
    return {m["from"]: m["to"] for m in plan["moves"]}


@pytest.mark.parametrize("stem,volume", [
    ("Hana Saga T01", 1), ("Hana.Saga.T01.FRENCH.CBZ-x", 1), ("Hana Saga Tome 1 - Le Guide du voyageur", 1),
    ("Hana Saga 05 - Roman d'hiver", 5), ("Hana Saga T01 + bonus", 1), ("Hana Saga Edition Originale Tome 1", 1),
    ("Hana Saga Perfect Edition T01", 1), ("Hana Saga 3-in-1 T02", 2), ("Hana Saga v01 (3-in-1)", 1),
    ("Hana Saga 2024 T03", 3), ("Hana Saga #04", 4), ("Hana Saga n\u00b04", 4), ("[Team] Hana Saga - 03", 3),
    ("100% Kumo - Hana Saga - 01 - Un titre", 1), ("T01", 1), ("012", 12), ("hs_t05", 5), ("Hana Saga T01+2", 1)])
def test_a_volume_is_read(stem, volume):
    if stem != "hs_t05":  # 'hs' says hors-série
        assert classify(stem, S) == ("T", volume)
    else:
        assert classify(stem, S) is None


@pytest.mark.parametrize("stem", [
    "Hana Saga - Artbook 1", "Hana Saga T01 (Artbook)", "Hana Saga - Guide officiel 3", "Hana Saga Fanbook 2",
    "Hana Saga HS01", "Hana Saga HS 3", "Hana Saga Hors-s\u00e9rie 2", "Hana Saga Roman T02"])
def test_the_number_of_a_special_is_no_volume(stem):
    assert classify(stem, S) is None and is_numbered_special(stem, S) and not volumes_held(stem, S)


@pytest.mark.parametrize("stem", ["Hana Saga Z T01", "Hana Saga Super 05", "Shin Hana Saga T01", "Hana Saga 2 T01",
                                  "Hana Saga T12.5", "Hana Saga Chapitre 12", "Hana Saga T01-T10",
                                  "Hana Saga T01T02", "T01T02"])
def test_spin_offs_halves_chapters_and_ranges_are_left_alone(stem):
    assert classify(stem, S) is None


@pytest.mark.parametrize("stem", ["Hana Saga - Le 7e Hokage", "Hana Saga - Le 7\u00e8me Hokage", "Hana Saga - Les 3 ninjas",
                                  "Hana.Saga.Les.3.ninjas", "Hana Saga 7e Hokage", "Hana Saga - The 3rd Kind", "Le 7e Hokage"])
def test_the_number_of_a_title_is_no_volume(stem):
    assert classify(stem, S) is None and not volumes_held(stem, S)


@pytest.mark.parametrize("stem,volume", [
    ("Hana Saga 5e tome", 5), ("Hana Saga - 5\u00e8me volume", 5), ("Hana Saga T05 2e \u00e9dition", 5), ("Hana Saga 05 Le combat", 5),
    ("Hana Saga, Les 12 - Fleur", 12), ("Hana Saga l'int\u00e9grale 05", 5), ("Hana Saga Collector's Edition T01", 1),
    ("Hana Saga's T01", 1), ("Hana Saga 5e", 5), ("Hana Saga 5e \u00e9dition", 5), ("Hana Saga 05d", 5)])
def test_a_number_beside_such_words_is_still_a_volume(stem, volume):
    assert classify(stem, S) == ("T", volume)


def test_a_series_whose_name_ends_with_a_lone_s_is_another_one():
    assert classify("Hana Saga S T01", S) is None and volumes_held("Hana Saga S T01-T03", S) == set()
    assert classify("Hana Saga S T01", "Hana Saga S") == ("T", 1)
    files = ["R/Hana Saga S T01.cbz", "R/Hana Saga T01.cbz", "Hana Saga S/T02.cbz", "S/T03.cbz"]
    assert moves(plan_folder(S, files)) == {"R/Hana Saga T01.cbz": "Hana Saga T01.cbz", "S/T03.cbz": "Hana Saga T03.cbz"}


def test_specials_without_a_number_and_other_titles_of_the_series():
    assert classify("Hana Saga - Artbook", S) == ("SP", None) == classify("Hana Saga SP01+2", S)
    assert classify("Kaiju No. 8 - Le Guide", "Kaiju No. 8") == ("SP", None)
    assert classify("Flower Tale T02", S, ("Flower Tale",)) == ("T", 2)
    assert classify("Flower Tale Z T02", S, ("Flower Tale",)) is None


@pytest.mark.parametrize("stem", ["Hana Saga Hors-S\u00e9rie", "Hana Saga Hors Serie", "Hana.Saga.Hors.S\u00e9rie.FRENCH.CBZ",
                                  "Hana Saga - Hors-s\u00e9ries", "Hana Saga HS - Le d\u00e9but", "Hana Saga Hors-s\u00e9rie - Le d\u00e9but"])
def test_a_hors_serie_without_a_number_is_a_special(stem):
    assert classify(stem, S) == ("SP", None)
    assert moves(plan_folder(S, [f"R/{stem}.cbz"])) == {f"R/{stem}.cbz": "Hana Saga SP01.cbz"}


def test_hors_alone_is_a_word_of_a_title():
    assert classify("Hana Saga - Hors du temps", S) is None


def test_the_volumes_an_archive_stands_for():
    assert volumes_held("Hana Saga T01-T03", S) == volumes_held("Hana Saga T01T03", S) == {1, 2, 3} and volumes_held("Hana Saga T04", S) == {4}
    for stem in ("Hana Saga T01-T10 (extraits)", "Hana Saga T12.5", "Hana Saga - Artbook Tome 5", "Hana Saga Z T01-T03"):
        assert volumes_held(stem, S) == set(), stem


def test_the_real_volumes_get_their_names_beside_an_artbook_and_a_spin_off():
    files = ["P/Hana Saga - Artbook 1.cbz", "P/Hana Saga - Guide 3.cbz", "P/Hana.Saga.T01.cbz", "P/Hana Saga Z T01.cbz"]
    plan = plan_folder(S, files)
    assert moves(plan) == {"P/Hana.Saga.T01.cbz": "Hana Saga T01.cbz"}
    assert sorted(plan["unmapped"]) == sorted(set(files) - {"P/Hana.Saga.T01.cbz"})


def test_a_bare_number_is_what_its_folder_says():
    left = ["Chapitre 012/012.cbz", "Tome 01/01.cbz", "Tome 01/02.cbz", "Tome 02/01.cbz", "Artbooks/T07.cbz",
            "Hana Saga Z/T08.cbz", "Bonus/T10.cbz"]
    assert moves(plan_folder(S, left)) == {}
    assert moves(plan_folder(S, ["R/Tome 05/05.cbz", "Hana Saga T01-T03/02.cbz", "Hana.Saga.FRENCH-x/T09.cbz",
                                 "Hana Saga T11-T12 + bonus/11.cbz"])) == {
        "R/Tome 05/05.cbz": "Hana Saga T05.cbz", "Hana Saga T01-T03/02.cbz": "Hana Saga T02.cbz",
        "Hana.Saga.FRENCH-x/T09.cbz": "Hana Saga T09.cbz", "Hana Saga T11-T12 + bonus/11.cbz": "Hana Saga T11.cbz"}


def test_a_title_lire_does_not_know_never_takes_the_name_of_an_owned_volume():
    assert moves(plan_folder(S, ["x/Fleur T05.cbz", "Hana Saga T04.cbz"])) == {"x/Fleur T05.cbz": "Hana Saga T05.cbz"}
    assert moves(plan_folder(S, ["x/Fleur T04.cbz", "Hana Saga T04.cbz"])) == {}
    assert moves(plan_folder(S, ["x/Fleur T04.cbz", "x/Kumo T05.cbz"])) == {}
    assert moves(plan_folder(S, ["x/Fleur T04.cbz", "Hana Saga T04.cbz"], names=["Fleur"])) == {
        "x/Fleur T04.cbz": "Hana Saga T04+2.cbz"}


def test_an_archive_in_several_files_stays_whole():
    sets = ["R/Hana Saga T01.rar", "R/Hana Saga T01.r00", "R/Hana Saga T01.r01", "Hana.Saga.T02.part1.rar", "Hana.Saga.T02.part2.rar",
            "R/Hana Saga T03.PART01.RAR", "R/Hana Saga T04.zip", "R/Hana Saga T04.z01"]
    alone = ["R/Hana Saga T05.rar", "R/Hana Saga T06.zip", "R/Hana Saga T07 part1.cbz"]
    plan = plan_folder(S, [*sets, *alone])
    assert moves(plan) == {"R/Hana Saga T05.rar": "Hana Saga T05.rar", "R/Hana Saga T06.zip": "Hana Saga T06.zip",
                           "R/Hana Saga T07 part1.cbz": "Hana Saga T07.cbz"}
    assert set(plan["unmapped"]) == {f for f in sets if f.lower().endswith((".rar", ".zip"))}


def test_hidden_and_system_files_are_not_tidied():
    files = ["._Hana.Saga.T01.cbz", ".stversions/Hana Saga T02.cbz", "@eaDir/Hana.Saga.T03.cbz", "Hana.Saga.T01.cbz"]
    assert moves(plan_folder(S, files)) == {"Hana.Saga.T01.cbz": "Hana Saga T01.cbz"}
    assert hidden("#recycle/x") and hidden("a/.x") and not hidden("#Hana/T01.cbz")


# ---------- Books ----------

def test_books_of_several_titles_never_share_a_name():
    from book_tidy import plan_book
    folder = "Maeve Calloway/The Lantern Road"
    for files in (["A Crown of Reeds/A Crown of Reeds.epub", "The Salt Gate/The Salt Gate.epub"],
                  ["01 Glass.epub", "02 Ember.epub"],
                  ["a/The Lantern Road 1 - Reeds.epub", "b/The Lantern Road 2 - Gate.epub"]):
        plan = plan_book(folder, files)
        assert plan["moves"] == [] and plan["unmapped"] == files
    plan = plan_book(folder, ["a/The.Lantern.Road.epub", "b/The Lantern Road 2 - Gate.epub"])  # the work's own book is
    assert moves(plan) == {"a/The.Lantern.Road.epub": "The Lantern Road.epub"}
    plan = plan_book(folder, ["The Lantern Road.epub", "b/Calloway - The Lantern Road (2019).epub"])  # a real second copy
    assert moves(plan) == {"b/Calloway - The Lantern Road (2019).epub": "The Lantern Road+2.epub"}


@pytest.mark.parametrize("dirs,lifted", [
    (("Disc 1 of 3", "Disc 2 of 3"), True), (("CD 01 - Debut", "CD 02 - Milieu"), True), (("Chapitre 1", "Chapitre 2"), True),
    (("Livre 1/CD1", "Livre 1/CD2", "Livre 2/CD1"), True), (("Debut", "Suite"), False)])
def test_an_audiobook_in_several_folders_is_never_split(dirs, lifted):
    from book_tidy import plan_book
    folder = "Claire Vautrin/La Maison des Brumes"
    files = [f"Release-x/{d}/{n:02d}.mp3" for i, d in enumerate(dirs) for n in range(1, 3 + i)]
    plan = plan_book(folder, files)
    assert moves(plan) == ({f: f.split("/", 1)[1] for f in files} if lifted else {})
    after = [moves(plan).get(f, f) for f in files]
    assert plan_book(folder, after)["moves"] == []  # and stays that way


# ---------- Images packed ----------

@pytest.mark.parametrize("beside,made", [
    ("Hana Saga T12.5.cbz", True), ("Hana Saga - Artbook Tome 5.pdf", True), ("Hana Saga T01-T10 (extraits).cbz", True),
    ("Hana Saga T01-T10.cbz", False), ("Hana Saga T05.cbr", False)])
def test_images_are_packed_unless_an_archive_holds_the_volume(tmp_path, beside, made):
    folder = tmp_path / S
    (folder / "Tome 5").mkdir(parents=True)
    (folder / "Tome 5" / "1.jpg").write_bytes(b"page")
    (folder / beside).write_bytes(b"there")
    assert pack_images(folder / "Tome 5", folder, S, lambda stem: volumes_held(stem, S)) == (["Hana Saga T05.cbz"] if made else [])
    assert (folder / beside).read_bytes() == b"there"


def packed(folder, series, *dirs, names=(), others=()):
    """{CBZ made: the folder its pages come from}; one page per folder, which says it."""
    for d in dirs:
        (folder / "R" / d).mkdir(parents=True)
        (folder / "R" / d / "1.jpg").write_text(d)
    made = pack_images(folder / "R", folder, series, lambda stem: volumes_held(stem, series), folder_reader(series, names, others))
    return {name: zipfile.ZipFile(folder / name).read("0001.jpg").decode() for name in made}


# Ordinary volumes: a word Lire does not know proves nothing.
@pytest.mark.parametrize("folder", [
    "Hana Saga Volumen 05", "Hana Saga Libro 5", "Hana Saga Book 05", "Hana Saga TPB 05", "Hana Saga Deel 5", "Hana Saga Cilt 05",
    "Hana Saga Parte 05", "Hana Saga Volume Unico 05", "Hana Saga New Edition 05", "Hana Saga Black Edition T05", "Hana Saga Star 05",
    "Hana Saga Full Color 05", "Hana Saga \u00c9dition Limit\u00e9e T05", "Hana Saga HD 05", "Hana Saga - Urasaka - 05", "Hana Saga Last Order T05",
    "Flower Tale 05", "Hana Saga T05 - Le Guide", "Hana Saga Tome 05 (\u00c9dition sp\u00e9ciale)", "\u00c9dition sp\u00e9ciale Hana Saga 05",
    "Hana Saga T05 + artbook", "Hana Saga T05 (artbook inclus)", "Hana Saga HS Team T05", "Hana Saga s T05", "Hana Saga's T05",
    "Hana Saga 5e partie", "Hana Saga La 5 parte", "Hana Saga \u00c9dition Sp\u00e9ciale/Tome 5", "Hana Saga (Hors-s\u00e9ries inclus)/Tome 5",
    "Hana Saga 1-41 FR (art book inclus)/Tome 05", "Hana Saga T01-T10 + HS/05", "Hana Saga Int\u00e9grale et artbook/Tome 5",
    "Hana Saga Guide Edition/Tome 5", "Hana Saga Anthologie/Tome 5", "Hana Saga Roman graphique/Tome 5", "Hana Saga Season 2/Tome 5",
    "Hana Saga avec artbook T01-T10/Hana Saga T05", "Hana Saga T01-T10 artbook/Tome 5", "5", "Tome 5"])
def test_pages_are_the_volume_their_number_says(tmp_path, folder):
    assert packed(tmp_path, S, folder) == {"Hana Saga T05.cbz": folder}


SIDE = {  # what proves that a number is no volume
    "Hana Saga Artbook 3": "SP03 - Artbook", "Hors-s\u00e9rie 4": "SP04 - Hors-s\u00e9rie", "Hana Saga HS 5": "SP05 - HS",
    "Hana.Saga.Art.Book.T06.FR": "SP06 - Art Book FR", "Hana Saga - Artbook - Fleurs T07": "SP07 - Artbook - Fleurs",
    "Hana Saga Guide officiel 8": "SP08 - Guide officiel", "Hana Saga Fuera de serie 9": "SP09 - Fuera de serie",
    "Hana Saga Libro de arte 10": "SP10 - Libro de arte", "Hana Saga Fuori serie 11": "SP11 - Fuori serie",
    "Hana Saga Libro d'illustrazioni 12": "SP12 - Libro d'illustrazioni", "Hana Saga Artbuch 13": "SP13 - Artbuch",
    "Hana Saga Sonderband 14": "SP14 - Sonderband", "Hana Saga Gashuu 15": "SP15 - Gashuu", "Artbooks/Tome 16": "SP16 - Artbooks",
    "Hana Saga - Hors-s\u00e9ries/Hana Saga T17": "SP17 - Hors-s\u00e9ries", "Le 18e Hokage": "SP18 - Le 18e Hokage",
    "Hana Saga S T19": "SP19 - S", "Hana Saga S/Tome 20": "SP20 - S", "Hana Saga Z T21": "SP21 - Z", "Hana Saga Z/Tome 22": "SP22 - Z",
    "Kumo T23": "SP23 - Kumo"}


def test_pages_proven_to_be_no_volume_are_packed_as_specials(tmp_path):
    """The number of an artbook would hide the real volume, but no reader lists loose pages."""
    reads = folder_reader(S, (), ["Hana Saga Z", "Kumo"])
    made = packed(tmp_path, S, *SIDE, "Tome 3", others=["Hana Saga Z", "Kumo"])
    assert made == {"Hana Saga T03.cbz": "Tome 3", **{f"Hana Saga {name}.cbz": pages for pages, name in SIDE.items()}}
    assert moves(plan_folder(S, list(made))) == {}  # tidy leaves them
    assert all(volumes_held(name[:-4], S) == ({3} if name.endswith("T03.cbz") else set()) for name in made)
    (tmp_path / "Hana Saga SP21 - Z.cbz").rename(tmp_path / "Mon Z.cbz")
    assert pack_images(tmp_path / "R", tmp_path, S, lambda stem: volumes_held(stem, S), reads) == []


def test_a_title_that_comes_with_the_volumes_of_the_series_is_another_one(tmp_path):
    assert packed(tmp_path, S, "Hana Saga Last Order T05", "Hana Saga Last Order T06", "Hana Saga T05", "Kumo/Tome 5", "Fleur T07") == {
        "Hana Saga T05.cbz": "Hana Saga T05", "Hana Saga SP05 - Last Order.cbz": "Hana Saga Last Order T05",
        "Hana Saga SP06 - Last Order.cbz": "Hana Saga Last Order T06", "Hana Saga SP05 - Kumo.cbz": "Kumo/Tome 5",
        "Hana Saga T07.cbz": "Fleur T07"}


def test_the_folder_of_the_download_may_name_an_artbook_among_its_volumes(tmp_path):
    made = packed(tmp_path, S, "Hana Saga T05")
    assert set(made) == {"Hana Saga T05.cbz"}
    for folder in ("Hana Saga - Guide (T01-T10)", "Hana Saga + Guide (T01-T10)", "Hana Saga T01-T10 + Artbook"):
        assert folder_reader(S)(PurePosixPath(folder, "Hana Saga T05"), 5)[0] is False
    for folder in ("Hana Saga Artbooks", "Hana Saga - Artbook", "Hana Saga HS", "Hana Saga Hors-s\u00e9rie", "Artbooks",
                   "Hana Saga - Guides", "Hana Saga Fanbooks"):
        for home in ("Tome 5", "T05", "05", "Hana Saga T05"):
            assert folder_reader(S)(PurePosixPath(folder, home), 5)[0] is True
            assert folder_reader(S)(PurePosixPath("R", folder, home), 5)[0] is True
    assert folder_reader(S)(PurePosixPath("Hana Saga Artbook 5"), 5)[0] is True


@pytest.mark.parametrize("series,words", [
    ("Hana Saga " + "monogatari " * 10, "secrets of the world " * 12), ("Hana Saga " + "\u82b1" * 60, "\u79d8\u5bc6" * 60),
    ("Hana Saga " + "x" * 215, "secrets " * 20), ("Hana Saga", "secrets (" + "of the world " * 20 + ")")])
def test_the_name_of_a_special_fits_the_disk(tmp_path, series, words):
    """Whole, with what Lire may add to it, and cut between two characters."""
    series = series.strip()
    name = folder_reader(series)(PurePosixPath("R", f"Artbook {words} 3"), 3)[2]
    assert name.startswith(f"{series} SP03") and not name.endswith("(") and name.count("(") == name.count(")")
    assert len(f"{name}+999.cbz.99.replaced".encode()) <= 255 and "\ufffd" not in name
    folder = f"Artbook {words}".encode()[:180].decode(errors="ignore") + " 3"
    [made] = packed(tmp_path / series, series, folder)
    assert made.startswith(f"{series} SP03")


@pytest.mark.parametrize("text,whole", [
    ("Guide (", "Guide "), ("Guide (a [b) c", "Guide "), ("a) b", "a b"), ("(a) [b]", "(a) [b]"), ("a (b) (c", "a (b) ")])
def test_a_name_that_is_cut_keeps_no_bracket_open(text, whole):
    from tidy import paired
    assert paired(text) == whole



def test_two_folders_of_one_name_are_both_packed(tmp_path):
    made = packed(tmp_path, S, "A/Hana Saga Artbook 5", "B/Hana Saga Artbook 5")
    assert set(made) == {"Hana Saga SP05 - Artbook.cbz", "Hana Saga SP05 - Artbook+2.cbz"}


def test_pages_of_two_volumes_are_both(tmp_path):
    made = packed(tmp_path, S, "Hana Saga T01T02", "Hana Saga T04T06T09")
    assert set(made) == {"Hana Saga Tome 01-02.cbz", "Hana Saga T04T06T09.cbz"}
    assert volumes_held("Hana Saga Tome 01-02", S) == {1, 2} and volumes_held("Hana Saga T04T06T09", S) == {4, 6, 9}
    assert moves(plan_folder(S, list(made))) == {}


def test_a_folder_of_volume_0_gives_way_to_the_numbers_inside(tmp_path):
    for folder in ("Hana Saga T00/08", "Hana Saga T00/T09"):
        (tmp_path / "R" / folder).mkdir(parents=True)
        (tmp_path / "R" / folder / "1.jpg").write_text(folder)
    (tmp_path / S).mkdir()
    assert pack_images(tmp_path / "R", tmp_path / S, S) == ["Hana Saga T08.cbz", "Hana Saga T09.cbz"]


def test_two_volumes_in_one_file_are_named_after_both():
    files = ["P/Hana.Saga.T01T02.FR.cbz", "P/T03T04.cbz", "Hana Saga Z T05T06.cbz", "P/Hana Saga T07T09T11.cbz"]
    plan = moves(plan_folder(S, files))
    assert plan == {files[0]: "Hana Saga Tome 01-02.cbz", files[1]: "Hana Saga Tome 03-04.cbz", files[3]: "Hana Saga T07T09T11.cbz"}
    assert moves(plan_folder(S, [*plan.values(), files[2]])) == {}


@pytest.mark.parametrize("book,picture,pages,made", [
    ("scan.cbz", "Covers/{}.jpg", 1, False), ("Hana Saga T05.mobi", "{}.jpg", 1, False), ("CBZ/scan.cbz", "Covers/{}.jpg", 10, False),
    ("scan.cbz", "JPG/{}.jpg", 11, True), ("Hana Saga T05.mobi", "{}.jpg", 11, True), ("Bonus/bonus.cbz", "{}.jpg", 11, True),
    ("._scan.cbz", "JPG/{}.jpg", 1, True), ("note.txt", "{}.jpg", 1, True), ("../Tome 05.mobi", "{}.jpg", 1, False),
    ("../Tome 05.mobi", "{}.jpg", 11, True), ("../Hana Saga T05.cbz", "../Covers T05/{}.jpg", 1, False),
    ("../Hana Saga T05.azw3", "../Hana Saga T05 cover/{}.jpg", 1, False), ("../Hana Saga T06.mobi", "{}.jpg", 1, True),
    ("../../Hana Saga SP05 - Artbook.cbz", "{}.jpg", 1, True), ("../Hana Saga SP05.cbz", "{}.jpg", 1, True)])
def test_the_covers_beside_a_book_are_no_volume(tmp_path, book, picture, pages, made):
    raw = tmp_path / S / "R" / "Tome 05"
    raw.mkdir(parents=True)
    for rel in (book, *(picture.format(n) for n in range(pages))):
        (raw / rel).parent.mkdir(parents=True, exist_ok=True)
        (raw / rel).write_bytes(b"x")
    out = tmp_path / "out"
    out.mkdir()
    assert pack_images(raw.parent, out, S, None, folder_reader(S)) == (["Hana Saga T05.cbz"] if made else [])


def test_the_number_of_the_series_is_no_volume_of_pages(tmp_path):
    assert packed(tmp_path, "Station 21", "Station 21 - Artbook", "Station 21", "Station 21 T05") == {
        "Station 21 Tome 05.cbz": "Station 21 T05", "Station 21 SP21 - Artbook.cbz": "Station 21 - Artbook",
        "Station 21 SP21.cbz": "Station 21"}


def test_every_file_of_a_folder_is_listed_once(tmp_path):
    for rel in ("b/2.cbz", "a.cbz", "b/c/3.cbz"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(b"x")
    (tmp_path / "loop").symlink_to(tmp_path)
    (tmp_path / "dead.cbz").symlink_to("nowhere")
    (tmp_path / "0.cbz").symlink_to("0.cbz")
    (tmp_path / "link.cbz").symlink_to("a.cbz")
    assert files_under(tmp_path) == ["a.cbz", "b/2.cbz", "b/c/3.cbz", "link.cbz"] and files_under(tmp_path / "no") == []
