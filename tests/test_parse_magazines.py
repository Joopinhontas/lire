"""Magazine release names, issue keys, cadence and file names (parse_mag.py). Every title here is made up."""
import re

import parse_mag as pm

MAG = 7010


def raw(title, seeders=5, size=50_000_000, h=None, cats=(MAG,)):
    return {"title": title, "seeders": seeders, "size": size, "infoHash": h or format(abs(hash(title)), "040x")[:40],
            "categories": [{"id": c} for c in cats], "indexerId": 1}


ALIAS = [["byte", "notes"]]


def keys_of(title, numbering=None, known=None, hs=False, siblings=()):
    r = pm.analyse(raw(title), ALIAS, siblings, hs=hs, numbering=numbering, known=known)
    return r.reject, r.volumes


# ---------- Issue forms ----------

def test_numbered_forms_in_french_and_english():
    for title in ("Byte Notes N°130 Mars 2026 FRENCH PDF", "Byte Notes No 130", "Byte.Notes.#130.PDF",
                  "Byte Notes Issue 130 (2026)", "Byte Notes Numéro 130", "Byte Notes n130", "Byte Notes - 130 - 2026"):
        reject, vols = keys_of(title, pm.NUMBER)
        assert (reject, vols) == (None, {130}), title


def test_volume_and_number_make_one_key():
    assert pm.issue_of("Vol 42 No 3").numbers == {4203}
    assert pm.issue_of("vol.7 n12").numbers == {712}


def test_dated_forms_give_the_cover_month():
    cases = {"Mars-Avril 2026": 202603, "March/April 2026": 202603, "2026-03": 202603, "03.2026": 202603,
             "Spring 2026": 202603, "Printemps 2026": 202603, "Été 2026": 202606, "Winter 2025": 202512,
             "Septembre 2026": 202609, "Dec 2025": 202512}
    for text, month in cases.items():
        assert pm.issue_of(text).months[:1] == [month], text


def test_hors_serie_forms_go_to_their_own_track():
    for title in ("Byte Notes HS 25", "Byte Notes Hors-Série 25", "Byte Notes Hors Serie N°25", "Byte Notes Special 25",
                  "Byte Notes HS n°25 2026"):
        assert keys_of(title, pm.NUMBER) == ("other_track", set()), title
        assert keys_of(title, pm.NUMBER, hs=True) == (None, {25}), title


def test_packs_of_numbers_and_whole_years():
    assert keys_of("Byte Notes N°120 à 130", pm.NUMBER)[1] == set(range(120, 131))
    assert keys_of("Byte Notes #120-#125 PDF", pm.NUMBER)[1] == set(range(120, 126))
    known = {201 + i: 202501 + i for i in range(12)}
    for title in ("Byte Notes 2025 complete", "Byte Notes Collection 2025", "Byte Notes Année 2025"):
        r = pm.analyse(raw(title), ALIAS, numbering=pm.NUMBER, known=known)
        assert r.issue.pack and r.volumes == set(known), title
    r = pm.analyse(raw("Byte Notes Annee 2025"), ALIAS, numbering=pm.DATE)
    assert r.volumes == {202500 + m for m in range(1, 13)}


def test_a_dated_release_of_a_numbered_magazine_maps_through_known_months():
    reject, vols = keys_of("Byte Notes Mars 2026", pm.NUMBER, known={130: 202603, 129: 202601})
    assert (reject, vols) == (None, {130})
    assert keys_of("Byte Notes Mars 2026", pm.DATE) == (None, {202603})


def test_sibling_titles_never_match():
    siblings = [["byte", "notes", "pro"], ["mega", "byte", "notes"]]
    assert keys_of("Byte Notes Pro N°12", pm.NUMBER, siblings=siblings)[0] == "other_title"
    assert keys_of("Mega Byte Notes N°250", pm.NUMBER, siblings=siblings)[0] == "other_title"
    assert keys_of("Byte Notes N°12", pm.NUMBER, siblings=siblings) == (None, {12})
    assert keys_of("Kilo Bits N°12", pm.NUMBER)[0] is not None  # another magazine altogether


def test_an_unknown_longer_title_never_matches():
    assert keys_of("Byte Notes Pro N°12 2026 FRENCH PDF", pm.NUMBER)[0] == "other_title"
    assert keys_of("Byte Notes N°12 FRENCH PDF", pm.NUMBER) == (None, {12})
    assert keys_of("Byte Notes Magazine N°12", pm.NUMBER) == (None, {12})
    assert keys_of("Byte Notes Hors-Série N°25", pm.NUMBER, hs=True) == (None, {25})
    assert keys_of("Byte Notes Mars 2026", pm.DATE) == (None, {202603})


def test_wrong_category_and_unreadable_formats_are_rejected():
    assert pm.analyse(raw("Byte Notes N°1", cats=(7020,)), ALIAS).reject == "wrong_category"
    assert pm.analyse(raw("Byte Notes N°1 MP3"), ALIAS, numbering=pm.NUMBER).reject == "unreadable_format"
    assert pm.analyse(raw("Byte Notes N°1 EPUB PDF"), ALIAS, numbering=pm.NUMBER).fmt == "pdf"


# ---------- What a magazine looks like ----------

def releases(titles):
    return [pm.analyse(raw(t), ALIAS) for t in titles]


def test_numbering_is_inferred_from_sixty_percent_of_single_issues():
    numbered = releases([f"Byte Notes N°{n} {m} 2026" for n, m in ((130, "Mars"), (131, "Mai"), (132, "Juillet"))]
                        + ["Byte Notes Septembre 2026"])
    assert pm.infer(numbered)["numbering"] == pm.NUMBER
    dated = releases(["Byte Notes Mars 2026", "Byte Notes Avril 2026", "Byte Notes N°3", "Byte Notes Mai 2026"])
    assert pm.infer(dated)["numbering"] == pm.DATE


def test_cadence_is_the_median_gap_snapped_and_wikidata_wins():
    rs = releases([f"Byte Notes N°{100 + i} {m} 2026 FRENCH" for i, m in enumerate(
        ("Janvier", "Mars", "Mai", "Juillet", "Septembre"))])
    info = pm.infer(rs)
    assert info["cadence_days"] == 61 and info["cadence_source"] == "issues" and info["lang"] == "fr"
    assert pm.infer(rs, wikidata_cadence=30)["cadence_days"] == 30
    assert pm.snap(33) == 30 and pm.snap(100) == 91 and pm.snap(9) == 7 and pm.snap(170) == 182
    monthly = {202601 + i: pm.first_day(202601 + i) for i in range(6)}
    assert pm.cadence(monthly, pm.DATE) == 30
    gaps = {10: "2026-01-01", 12: "2026-03-01"}  # one missing issue between: per issue, a month
    assert pm.cadence(gaps, pm.NUMBER) == 30
    holes = {k: pm.first_day(k) for k in (202401, 202407, 202501, 202507, 202610, 202611, 202612)}
    assert pm.cadence(holes, pm.DATE) == 30  # old issues nobody shares any more do not slow it down


def test_the_hors_serie_track_is_noticed():
    rs = releases(["Byte Notes N°130", "Byte Notes HS 25", "Byte Notes N°131"])
    assert pm.infer(rs)["hs"]


def test_summary_line_parts():
    s = pm.summary({92: "2020-01-01", 140: "2026-03-01", 100: None}, pm.NUMBER, 61, "fr")
    assert s == {"count": 3, "first": 92, "last": 140, "cadence_days": 61, "lang": "fr", "numbering": pm.NUMBER}


def test_next_issue_is_expected_then_missing_half_a_cadence_later():
    nxt = pm.next_issue({130: "2026-03-01", 129: "2026-01-01"}, pm.NUMBER, 61)
    assert nxt == {"key": 131, "date": "2026-05-01", "missing_from": "2026-05-31"}
    dated = pm.next_issue({202603: "2026-03-01"}, pm.DATE, 30)
    assert dated["key"] == 202604 and dated["date"] == "2026-03-31"  # the month after the last one
    assert pm.next_issue({}, pm.NUMBER, 30) is None and pm.next_issue({1: "2026-01-01"}, pm.NUMBER, None) is None


# ---------- File names the readers read right ----------

# Kavita's comic parser (Kavita.Services/Scanner/Parser.cs, December 2026), the series and issue rules in their
# order, up to the '#' rules our names rely on. C# named groups become Python ones; matching ignores case like
# Kavita's MatchOptions. The Thai, Russian and CJK rules cannot match a Latin name and are left out.
COMIC_SERIES = [
    r"(?P<Series>.+?)\s?(\b|_|-)\s?((vol|tome|t)\.?)(?P<Volume>\d+(-\d+)?)",
    r"(?P<Series>.+?)(\b|_)((vol|tome|t)\.?)(\s|_)(?P<Volume>\d+(-\d+)?)",
    r"^(?P<Series>.+?\S\.\d) (?P<Chapter>\d+)",
    r"^(?P<Volume>\d+)\s(-\s|_)(?P<Series>.*(\d{4})?)( |_)(\(|\d+)",
    r"^(?P<Volume>\d+)\s(?:-\s)(?P<Series>.*) (\d+)?",
    r"(?P<Series>.*(\d{4})?)( |_)(?:\((?P<Volume>\d+) of \d+)",
    r"^(?P<Series>.+?)(?: |_|-)(v|t)\d+",
    r"^(?P<Series>.+?)(?: |_)c(hapter) \d+",
    r"^(?P<Series>.+?)(?: |_)i(ssue) #-?\d+",
    r"^(?P<Series>.+?)(\s|_|-)(?:Ep\.?)(\s|_|-)+\d+",
    r"^(?P<Series>.+?)Vol\.?\s?#?(?:\d+)",
    r"^(?P<Series>.*)(?: |_)#-?\d+",
]
COMIC_CHAPTER = [
    r"(?P<Series>.*(\d{4})?)( |_)(?:\((?P<Chapter>\d+) of \d+)",
    r"(?P<Series>.+?)(?<!#-)(?P<Chapter>\d+)(\s|_|-)?\(of",
    r"^(?P<Series>.+?\S\.\d) (?P<Chapter>\d+)",
    r"^(?P<Series>.+?)(?: |_)v(?P<Volume>\d+)(?: |_)(c? ?)(?P<Chapter>(\d+(\.\d)?)-?(\d+(\.\d)?)?)(c? ?)",
    r"^(?P<Series>.+?)(?:\s|_)#(?P<Chapter>-?\d+)",
]
COMIC_VOLUME = [
    r"^(?P<Series>.+?)(?: |_)(t|v)(?P<Volume>\d+)",
    r"^(?P<Series>.+?)(?:\s|_)(v|vol|volume|tome|t)\.?(\s|_)?(?P<Volume>\d+)",
]
SPECIAL_MARKER = r"SP\d+"


def kavita(stem):
    """(series, chapter, volume found, special) as Kavita's comic rules read a file name without extension."""
    series = chapter = None
    for rule in COMIC_SERIES:
        m = re.search(rule, stem, re.I)
        if m and m.group("Series"):
            series = re.sub(r"\s*\([^()]*\)", "", m.group("Series")).strip(" _-.")
            break
    for rule in COMIC_CHAPTER:
        m = re.search(rule, stem, re.I)
        if m and m.group("Chapter"):
            chapter = m.group("Chapter")
            break
    volume = any(re.search(rule, stem, re.I) for rule in COMIC_VOLUME)
    return series, chapter, volume, bool(re.search(SPECIAL_MARKER, stem, re.I))


TITLES = ["Byte Notes", "Packet Review", "Paged Thoughts!", "Kilo-Bits", "The Stack", "Vortex Weekly",
          "Tiny Terminal", "Data & Signal"]


def test_lire_names_read_as_series_and_issue_in_kavita():
    for title in TITLES:
        for hs in (False, True):
            series = pm.track_title(title, hs, "fr")
            for key, digits, day in ((7, 3, "2026-03-01"), (130, 3, None), (1042, 4, "2026-11-01"), (202603, 6, None)):
                name = pm.file_name(series, key, digits, ".pdf", day)
                assert name.endswith(".pdf") and "/" not in name
                got_series, chapter, volume, special = kavita(name[:-4])
                assert got_series == series, name
                assert int(chapter) == key, name
                assert not volume and not special, name
                assert pm.parse_name(name[:-4]) == (series, key), name


def test_names_sort_in_issue_order_with_one_width_per_series():
    keys = [1, 9, 10, 99, 100, 101, 998]
    digits = pm.width(keys)
    names = [pm.file_name("Byte Notes", k, digits, ".pdf") for k in keys]
    assert sorted(names) == names and digits == 3
    assert pm.width([5, 1000]) == 4 and pm.width([202603]) == 6 and pm.width([]) == 3
    dated = [pm.file_name("Byte Notes", k, 6, ".pdf") for k in (202511, 202512, 202601)]
    assert sorted(dated) == dated and dated[0] == "Byte Notes #202511 (2025-11).pdf"
    assert pm.file_name("Byte Notes", 130, 3, ".cbz", "2026-03-14") == "Byte Notes #130 (2026-03).cbz"


def test_issue_labels():
    assert pm.issue_label(pm.NUMBER, 130) == {"kind": "number", "n": 130}
    assert pm.issue_label(pm.DATE, 202603) == {"kind": "date", "n": 202603, "year": 2026, "month": 3}
    assert pm.track_title("Byte Notes", True, "en") == "Byte Notes Special"


# ---------- Weeklies: issues by day ----------

def test_a_full_date_gives_the_day_of_the_issue():
    cases = {"17 Décembre 2026": 20261217, "du 17 au 23 Décembre 2026": 20261217, "December 17, 2026": 20261217,
             "17-12-2026": 20261217, "28 Novembre au 4 Décembre 2026": 20261128, "2026-12-17": 20261217}
    for text, day in cases.items():
        assert list(pm.issue_of(f"Byte Notes - {text}").days) == [day], text


def test_a_number_before_a_month_is_the_issue_not_a_day():
    issue = pm.issue_of("N°12 Décembre 2026")
    assert issue.numbers == {12} and not issue.days


def test_month_then_number_in_parentheses():
    issue = pm.issue_of("12 (313) 2026")
    assert issue.numbers == {313} and list(issue.months) == [202612]


def test_a_weekly_is_numbered_by_day_and_keeps_every_issue_of_a_month():
    titles = [f"Byte Notes - {d} Décembre 2026" for d in (3, 10, 17)] + ["Byte Notes - 26 Novembre 2026"]
    info = pm.infer([pm.analyse(raw(t), ALIAS, ()) for t in titles])
    assert info["numbering"] == pm.DAY and info["cadence_days"] == 7
    assert keys_of(titles[2], pm.DAY) == (None, {20261217})


def test_day_issues_are_named_so_both_readers_keep_them_apart_and_read_back():
    name = pm.file_name("Byte Notes", 20261217, 3, ".pdf")
    assert name == "Byte Notes #261217 (2026-12-17).pdf"
    assert pm.parse_name(name.removesuffix(".pdf")) == ("Byte Notes", 20261217)


def test_the_next_weekly_is_expected_a_week_later():
    nxt = pm.next_issue({20261210: "2026-12-10", 20261217: "2026-12-17"}, pm.DAY, 7)
    assert nxt["key"] == 20261224 and nxt["date"] == "2026-12-24"


# ---------- Which edition ----------

def test_the_language_comes_from_the_tag_then_the_month_and_else_fits_both():
    langs = {"Byte Notes N°130 Mars 2026": {"fr"}, "Byte Notes Issue 130 March 2026": {"en"},
             "Byte Notes December 2026 [Pdf] Italian": {"it"}, "Byte Notes 12 (313) 2026": {"fr", "en"}}
    for title, want in langs.items():
        assert pm.analyse(raw(title), ALIAS, ()).langs == want, title
    assert pm.said_langs(["byte", "notes", "usa", "octobre", "fr"]) == {"fr"} and pm.said_langs(["usa"]) == {"en"}


# ---------- Another title, or ours ----------

def test_a_word_anywhere_before_the_issue_makes_another_title():
    for title in ("Byte Notes et Jardin N°12", "Byte Notes à Table N°12", "Byte Notes and Garden - Issue 5",
                  "Byte Notes Magazine Junior N°12", "Byte Notes Magazine Junior - Mars 2026", "Byte Notes Collection Jardin N°12",
                  "Byte Notes The Garden Edition - March 2026", "Byte Notes Complete Manual - Issue 5", "Byte Notes 3D N°12",
                  "Byte Notes Dimanche N°12", "Byte Notes Mer N°12", "Byte Notes du Jardin N°12"):
        for numbering in (pm.NUMBER, pm.DATE):
            assert keys_of(title, numbering)[0] == "other_title", title


def test_what_a_release_writes_around_the_issue_stays_ours():
    for title in ("Byte Notes Magazine N°12", "Byte Notes France N°12 Mars 2026", "Byte Notes N°12 Cuisine et Jardin Mars 2026",
                  "Byte Notes Magazine French PDF N°12", "Byte Notes Numéro Double N°12", "Byte Notes Revue Numéro 12",
                  "Byte Notes - Mars 2026 - N°12 - Spring Garden", "Byte Notes The Magazine Issue 12", "Byte Notes 12 Jardin 2026"):
        assert keys_of(title, pm.NUMBER) == (None, {12}), title
    for title in ("Byte Notes - Mars 2026", "Byte.Notes.2026-03.FRENCH.PDF", "Byte Notes USA - March 2026",
                  "Byte Notes UK March 2026", "Byte Notes (US) - March 2026", "Byte Notes Magazine Mars 2026 Jardin"):
        assert keys_of(title, pm.DATE) == (None, {202603}), title
    for title in ("Byte Notes Hors-Série N°4", "Byte Notes Hors-Série Cuisine N°4", "Byte Notes Magazine HS 4 Jardin"):
        assert keys_of(title, pm.NUMBER, hs=True) == (None, {4}), title
    siblings = [["byte", "notes", "hors", "serie", "cuisine"]]
    assert keys_of("Byte Notes Hors-Série Cuisine N°4", pm.NUMBER, hs=True, siblings=siblings)[0] == "other_title"
    assert keys_of("Byte Notes Australia - March 2026", pm.DATE)[0] == "other_title"  # another edition


# ---------- Dates ----------

def test_a_double_issue_is_its_first_month_in_the_right_year():
    cases = {"Décembre-Janvier 2026": 202512, "December/January 2026": 202512, "Dec-Jan 2026": 202512,
             "Décembre 2025-Janvier 2026": 202512, "December 2025 - January 2026": 202512, "Nov-Dec-Jan 2026": 202511,
             "Juillet-Août 2026": 202607, "Juillet.Aout.2026": 202607, "July & August 2026": 202607,
             "Janvier/Février/Mars 2026": 202601, "January to March 2026": 202601, "Janvier à Mars 2026": 202601,
             "2026 March": 202603, "2026, Mars": 202603, "2026 03": 202603, "2026 12": 202612, "Décembre 2026": 202612}
    for text, month in cases.items():
        assert keys_of(f"Byte Notes - {text} PDF", pm.DATE) == (None, {month}), text
    assert keys_of("Byte Notes 2025 10 recettes", pm.DATE)[0] == "no_volumes"


def test_january_to_december_is_the_whole_year():
    for text in ("January-December 2025", "Janvier à Décembre 2025", "Jan-Dec 2025", "2025 (Complete)"):
        assert keys_of(f"Byte Notes - {text}", pm.DATE) == (None, {202500 + m for m in range(1, 13)}), text


def test_a_year_after_the_number_is_not_the_end_of_a_pack():
    for title in ("Byte Notes N°130 - 2026", "Byte Notes Issue 130 - 2026", "Byte Notes - No.130 - 2026 PDF",
                  "Byte Notes N°130-2026", "Byte Notes Number 130"):
        assert keys_of(title, pm.NUMBER) == (None, {130}), title
    assert keys_of("Byte Notes N°1990 - 2026", pm.NUMBER) == (None, {1990})
    assert keys_of("Byte Notes N°1990-1995", pm.NUMBER) == (None, set(range(1990, 1996)))
    assert keys_of("Byte Notes N°120 - 130", pm.NUMBER) == (None, set(range(120, 131)))
    assert pm.issue_of("Volume 42, Number 3, March 2026").numbers == pm.issue_of("v42n03").numbers == {4203}


def test_days_written_with_their_weekday_or_across_two_months():
    cases = {"du 30 mars au 5 avril 2026": 20260330, "Samedi 14 mars 2026": 20260314, "Sat 14 March 2026": 20260314,
             "Saturday, March 14, 2026": 20260314, "March 28 - April 3, 2026": 20260328, "20260314": 20260314,
             "December 28 - January 3, 2026": 20251228, "March 14-20, 2026": 20260314}
    for text, day in cases.items():
        assert keys_of(f"Byte Notes {text}", pm.DAY) == (None, {day}), text


def test_long_names_are_read_quickly():
    import time
    start = time.perf_counter()
    for piece in ("mars ", "mars - ", " ", "2026 mars ", "14 mars ", "n° 1 - ", "v1 "):
        pm.issue_of("n°12 " + piece * 400)
    assert time.perf_counter() - start < 2


# ---------- Several issues in one ----------

def test_the_numbers_of_a_double_issue_are_all_read():
    for text in ("N°130-131", "N°130 & 131", "N°130/131", "N°130_131", "N130.131", "N°130 et 131", "N°130 + 131", "130-131",
                 "Issue 130 and 131", "N°130 & N°131", "N°130-131 Juillet-Août 2026", "N°130/131 Jardin"):
        assert keys_of(f"Byte Notes {text}", pm.NUMBER) == (None, {130, 131}), text
    assert keys_of("Byte Notes Issues 120, 121, 122 PDF", pm.NUMBER)[1] == {120, 121, 122}
    assert keys_of("Byte Notes HS 25-26", pm.NUMBER, hs=True)[1] == {25, 26}
    assert pm.issue_of("Vol 42 No 3-4").numbers == {4203, 4204}
    assert pm.issue_of("N°130-131").double and not pm.issue_of("N°130-132").double


def test_a_number_that_is_not_the_next_issue_is_left_alone():
    for text in ("#130-2026", "N°130 - 2026", "N°130, 2026", "N°130 & 7 jeux", "N°130, 131 recettes", "N°130 131 idées",
                 "N°130 14 mars 2026", "N°130 Mars 2026 131 pages"):
        assert keys_of(f"Byte Notes {text}", pm.NUMBER) == (None, {130}), text
    assert keys_of("Byte Notes N°2025, 2026", pm.NUMBER)[1] == {2025}
    assert keys_of("Byte Notes N°12 13 Décembre 2026", pm.NUMBER)[1] == {12}
    assert keys_of("Byte Notes Spécial 6-7 ans", pm.NUMBER, hs=True)[1] == {6}


def test_a_file_with_two_issues_keeps_both_numbers_in_its_name():
    name = pm.file_name("Byte Notes", 9, 3, ".pdf", "2026-07-01", 10)
    assert name == "Byte Notes #009-010 (2026-07).pdf" and kavita(name[:-4])[:2] == ("Byte Notes", "009")
    assert pm.parse_names(name[:-4]) == ("Byte Notes", (9, 10)) and pm.parse_name(name[:-4]) == ("Byte Notes", 9)
    assert pm.parse_names("Byte Notes #009-010 (2026-07)+2") == ("Byte Notes", (9, 10))
    assert pm.parse_names("Byte Notes #130-2026") is None and pm.parse_names("Byte Notes #130-12") is None
    dated = pm.known_dates(releases(["Byte Notes N°130-131 Juillet-Août 2026"]), pm.NUMBER)
    assert dated == {130: 202607, 131: 202607}
