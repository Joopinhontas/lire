"""The newsagents' lists (newsstand.py): titles, covers, press categories and trends. Made-up titles, no network."""
import asyncio
import io
from datetime import date
from types import SimpleNamespace

import pytest
from PIL import Image
from test_magazines import mags, raw  # noqa: F401  (fixture)
from test_monitor import CSRF, as_user, lire  # noqa: F401  (fixture)

FR = "https://www.journaux.fr/produits/presse"


def run(coro):
    return asyncio.run(coro)


def fr_url(section, name, number, day, img):
    return (f"<url><loc>{FR}/{section}/{name.replace(' ', '-')}-{number}/</loc><image:image><image:loc>https://images."
            f"journaux.fr/articles/1000x1000/{img}.jpg</image:loc><image:title>Couverture du magazine {name} du {day}"
            "</image:title></image:image></url>")


FR_XML = "<urlset>" + "".join([
    fr_url("Informatique-3", "Byte Notes", 11, "2026-12-01", "L11"),
    fr_url("Informatique-3", "Kernel Magazine", 12, "2026-12-01", "L12"),
    fr_url("Informatique-3", "Kernel Magazine Hors-Série", 13, "2026-12-09", "L13H"),
    fr_url("Actualité-2", "Le Petit Hebdo", 14, "2026-12-17", "L14")]) + "</urlset>"
EN_XML = "".join(f"<loc>https://www.newsstand.co.uk/{p}-magazine-subscription.aspx</loc>" for p in (
    "543-linux-magazines/21-subscribe-to-kernel-magazine", "242-sport-magazines/22-subscribe-to-wheel-weekly",
    "123-french-magazines/23-subscribe-to-atelier-idees"))


@pytest.fixture()
def stand(mags, monkeypatch):  # noqa: F811
    main, monitor, magazines, *_ = mags
    import newsstand
    asked = []

    async def text(url, limit):
        asked.append(url)
        if url in newsstand.SITEMAPS.values():
            return FR_XML if "journaux" in url else EN_XML
        return ('<img src="/issueimages/140x195/700.jpg" alt="Kernel Magazine Issue NO 311">'
                '<img src="/issueimages/140x195/702.jpg" alt="Kernel Magazine Issue NO 313">'
                '<img src="/issueimages/140x195/999.jpg" alt="Other Order Online">')
    monkeypatch.setattr(newsstand, "fetch_text", text)
    newsstand.asked = asked
    return main, monitor, magazines, newsstand


def test_the_lists_give_titles_shelves_and_languages(stand):
    *_, newsstand = stand
    fr = {e["title"]: e for e in newsstand.parse_fr(FR_XML)}
    assert fr["Byte Notes"]["id"] == "fr-11" and fr["Byte Notes"]["shelf"] == "tech" and fr["Byte Notes"]["img"] == "L11"
    en = {e["id"]: e for e in newsstand.parse_en(EN_XML)}
    assert en["en-21"]["title"] == "Kernel Magazine" and "lang" not in en["en-21"] and en["en-23"]["lang"] == "fr"


def test_a_magazine_gets_the_cover_of_its_own_language(stand):
    *_, newsstand = stand

    async def both():
        return (await newsstand.lookup(["Kernel Magazine"], "fr"), await newsstand.lookup(["Kernel Magazine"], "en"),
                await newsstand.lookup(["Nobody Sells This"], "fr"))
    fr, en, none = run(both())
    assert fr["id"] == "fr-12" and en["id"] == "en-21" and none is None  # never the hors-série's
    assert newsstand.cover_url(fr) == "/api/magazines/cover?id=fr-12&v=L12"


def test_two_magazines_of_one_name_are_both_offered(stand):
    *_, newsstand = stand
    got = run(newsstand.suggest("kernel"))
    assert {(e["id"], e["lang"]) for e in got} == {("fr-12", "fr"), ("en-21", "en")}


def test_the_edition_whose_issues_are_found_comes_first_and_a_nameless_one_never(stand, monkeypatch):
    main, _, magazines, _ = stand
    import wikidata

    async def issues(terms):
        return [raw("Kernel Magazine Issue 312 November 2026"), raw("Kernel Magazine 12 (313) 2026")]

    async def search(name, lang="fr", limit=10):
        return [{"ref": "Q9", "title": "", "publisher": None, "cadence_days": None, "issn": [], "lang": "es"}]
    monkeypatch.setattr(magazines, "indexer_search", issues)
    monkeypatch.setattr(wikidata, "search", search)
    got = as_user(main, "admin").get("/api/magazines/search", params={"q": "Kernel Magazine", "lang": "fr"}).json()
    assert [c["lang"] for c in got["candidates"]] == ["en", "fr"]
    assert all(c["cover"].startswith("/api/magazines/cover?id=") for c in got["candidates"])
    assert got["summary"]["count"] == 2 and got["summary"]["lang"] == "en"


def test_the_cover_route_keeps_a_webp_and_ignores_strange_ids(stand, monkeypatch):
    main, *_, newsstand = stand
    fetched = []

    async def picture(url, hosts, limit=0):
        fetched.append(url)
        out = io.BytesIO()
        Image.new("RGB", (600, 800), "navy").save(out, "JPEG")
        return out.getvalue()
    monkeypatch.setattr(newsstand.feeds, "fetch_picture", picture)
    c = as_user(main, "admin")
    for _ in range(2):
        r = c.get("/api/magazines/cover", params={"id": "fr-11", "v": "L11"})
        assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    assert fetched == ["https://images.journaux.fr/articles/1000x1000/L11.jpg"]  # once
    assert c.get("/api/magazines/cover", params={"id": "en-21"}).status_code == 200
    assert fetched[-1].endswith("/original/702.jpg")  # the latest issue of that title
    for bad in ("fr-404", "../../etc", "x", ""):
        assert c.get("/api/magazines/cover", params={"id": bad}).status_code == 404


def test_press_categories_are_read_by_name(stand):
    *_, newsstand = stand

    def indexer(*cats, enable=True):
        return {"enable": enable, "capabilities": {"categories": [{"id": i, "name": n} for i, n in cats]}}
    got = newsstand.press_categories([
        indexer((7010, "Books/Mags"), (100200, "Presse"), (100201, "Romans")),
        indexer((7000, "Books"), (100300, "Ebooks")),  # none named after the press: its own book category
        indexer((100400, "Magazines"), enable=False)])
    assert {7010, 100200, 100300} <= got and not got & {100201, 7000, 100400}


def test_learned_categories_widen_the_search_unless_set_by_hand(stand):
    main, *_, newsstand = stand
    import parse
    newsstand._learned["ids"] = {100200}
    newsstand.widen({"indexers.magazine_categories"})
    assert 100200 in parse.MAGAZINE_SEARCH and 100200 not in parse.MAGAZINE_CATEGORIES


def test_trends_are_recent_shared_titles_on_sale(stand):
    *_, newsstand = stand
    fr = newsstand.build_index(newsstand.parse_fr(FR_XML))
    en = newsstand.build_index(newsstand.parse_en(EN_XML))
    got = newsstand.trends_of([
        raw("Byte Notes N°140 Décembre 2026 FRENCH PDF", 30), raw("Byte Notes N°139 Novembre 2026 FRENCH PDF", 90),
        raw("Kernel Magazine 12 (313) 2026", 5), raw("Le Petit Hebdo - 17 Décembre 2026", 7),
        raw("Wheel Weekly - March 2019", 99),  # an old one
        raw("Wheel Weekly - December 2026", 0),  # nobody shares it
        raw("Some Novel 2026 EPUB", 500)], fr, en, date(2026, 12, 20))
    assert [(t["id"], t["issue"]["n"], t["issue"]["date"]) for t in got] == [
        ("fr-11", 140, 202612), ("fr-14", None, 20261217), ("en-21", 313, 202612)]


def test_the_first_visit_says_the_trends_are_on_their_way_then_shows_them(stand, monkeypatch):
    main, *_, newsstand = stand

    async def found(term, cats):
        return [raw(f"Byte Notes N°140 {'Décembre'} {date.today().year} FRENCH PDF")] if not term else []

    async def no_picture(eid):
        return None
    monkeypatch.setattr(newsstand, "recent", lambda *a: True)
    monkeypatch.setattr(main.svc, "prowlarr_search", found)
    monkeypatch.setattr(newsstand, "cover_file", no_picture)

    admin = SimpleNamespace(state=SimpleNamespace(user={"id": 1, "role": "admin"}))

    async def visits():
        first = await main.magazines.home(admin)
        while newsstand.building():
            await asyncio.sleep(0.01)
        return first, await main.magazines.home(admin)
    first, then = run(visits())
    assert first["building"] is True and first["trends"] == []  # said before the work has even begun
    assert then["building"] is False and then["trends"][0]["title"] == "Byte Notes"
    assert then["trends"][0]["cover"].startswith("/api/magazines/cover?id=fr-11")


def test_a_followed_weekly_moves_from_months_to_days_without_its_back_catalogue(stand, monkeypatch):
    main, monitor, magazines, _ = stand

    async def issues(terms):
        return [raw(f"Byte Notes - {d} FRENCH PDF") for d in
                ("22 Janvier 2026", "29 Janvier 2026", "5 Février 2026", "12 Février 2026")]
    monkeypatch.setattr(magazines, "indexer_search", issues)
    admin = as_user(main, "admin")
    page = admin.get("/api/magazines/Q1", params={"q": "Byte Notes"}).json()
    assert page["card"]["numbering"] == "day" and page["summary"]["cadence_days"] == 7
    assert admin.post("/api/magazines/Q1/follow", json={"lang": "fr"}, headers=CSRF).status_code == 200
    s = monitor.series_rows("WHERE ref = 'Q1'")[0]
    import profiles
    prof, rps = profiles.profile(None, "magazine"), profiles.release_profiles(True)
    hits = monitor.rss_matches(s, [raw("Byte Notes - 19 Février 2026 FRENCH PDF"),
                                   raw("Byte Notes - 5 Février 2026 FRENCH PDF")], set(), 0, prof, rps)
    assert [new for _, new in hits] == [{20260219}]  # the next one, not last month's
