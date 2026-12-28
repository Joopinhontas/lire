"""What the readers' listings say is owned, and where a person picks up: names, decimals, dates."""
import pytest
from conftest import ENV
from test_resume import vol


@pytest.fixture()
def svc(monkeypatch):
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    import services
    return services


def komga_owned(svc, folder, name, albums=False):
    import komga
    book = {"id": "b", "url": f"/x/{folder}/{name}", "name": name, "media": {"pagesCount": 5, "status": "READY"}}
    return svc.owned_numbers(komga.volumes_of([book], folder), albums)


@pytest.mark.parametrize("name,owned", [
    ("Iron Fox v12.5 (2020) (Digital) (Zed).cbz", set()),  # a side volume: neither 12 nor 5
    ("Iron Fox Vol. 3.5.cbz", set()),
    ("Iron Fox v07 100 Demons.cbz", {7}),  # a number of the title
    ("Iron Fox v07 8 Lanterns.cbz", {7}),
    ("Iron Fox Vol. 7 100 Demons.cbz", {7}),
    ("Iron Fox v07 - 2 Brothers.cbz", {7}),
    ("Iron Fox v01, v05.cbz", {1, 5}),  # two volumes, not five
    ("Iron Fox T01 & T03.cbz", {1, 3}),
    ("Iron Fox v01 & v02.cbz", {1, 2}),
    ("Iron Fox v01-v03 (2019).cbz", {1, 2, 3}),
    ("Iron Fox T01-03 (Omnibus) (2019).cbz", {1, 2, 3}),
    ("Iron_Fox_T01_02_03.cbz", {1, 2, 3}),
    ("Iron Fox v07 (2019) (Digital) (Zed).cbz", {7}),
    ("Iron Fox Vol.07.cbz", {7}),
    ("Iron Fox Vol. 07 Ch. 034.cbz", {7}),
    ("Iron Fox c034 (2019).cbz", set()),
])
def test_komga_counts_the_volumes_a_name_states_and_no_other(svc, name, owned):
    assert komga_owned(svc, "Iron Fox", name) == owned


@pytest.mark.parametrize("name,owned", [
    ("Star Saga 054 (2018) (Digital).cbz", {54}), ("Star Saga #054.cbz", {54}), ("Star.Saga.054.2018.cbz", {54}),
    ("Star Saga 012.1 (2013).cbz", set()), ("Star Saga #12.1.cbz", set()),
    ("Star Saga Annual 01 (2013).cbz", set()), ("Star Saga Annual 2013.cbz", set()),
    ("Star Saga v03 - The Annual Ball.cbz", {3}), ("Star Saga - 03 - The Long Way.cbz", {3})])
def test_komga_reads_the_issue_of_a_comic(svc, name, owned):
    assert komga_owned(svc, "Star Saga", name, albums=True) == owned


def kavita_volume(lo, hi=None, path="/x/Iron Fox/a.cbz", **chapter):
    return {"id": 1, "minNumber": lo, "maxNumber": lo if hi is None else hi,
            "chapters": [{"id": 1, "minNumber": -100000, "files": [{"filePath": path}], **chapter}]}


def test_a_half_volume_of_kavita_is_not_the_whole_one(svc):
    volumes = [kavita_volume(11), kavita_volume(12.5, path="/x/Iron Fox/Iron Fox v12.5.cbz"), kavita_volume(14, 16)]
    files, loose = svc.volume_files(volumes)
    assert set(files) == {11, 14, 15, 16} and loose == 1
    assert svc.owned_numbers([kavita_volume(12), kavita_volume(12.5)]) == {12}


def test_the_stats_do_not_take_a_half_volume_for_the_whole_one(svc):
    import features
    import wrapped
    rows = features.volume_rows([{**kavita_volume(12.5), "pages": 9, "pagesRead": 0},
                                 {**kavita_volume(12), "pages": 9, "pagesRead": 9}])
    assert [r["number"] for r in rows] == [12, 12.5]
    assert wrapped.numbered({"minNumber": 12.5}) == 12.5 and wrapped.numbered({"minNumber": 12}) == 12


def test_a_weekly_past_999_keeps_its_order_in_komga(svc):
    import komga
    names = ["Brass Weekly #3904 (2026-11)", "Brass Weekly #3905 (2026-12)", "Brass Weekly #3906 (2027-01)",
             "Brass Weekly #261217 (2026-12-17)"]
    books = [{"id": n, "url": f"/magazines/Brass Weekly/{n}.pdf", "name": n, "media": {"pagesCount": 3}} for n in names]
    loose = komga.volumes_of(books, "Brass Weekly")
    assert len(loose) == 1
    assert sorted(c["minNumber"] for c in loose[0]["chapters"]) == [3904, 3905, 3906, 261217]


# ---------- Where to pick up ----------

DONE = "2026-10-01T10:00:00"


def at(point):
    return point["volume"], point["page"]


def test_volumes_marked_read_together_do_not_reopen_one_of_them(svc):
    """Marked read at once: the same second for all, whatever the order the reader wrote them in."""
    done = [vol(n, n, 200, when=DONE) for n in range(1, 7)]
    assert at(svc.resume_point([*done, vol(7, 7, 0), vol(8, 8, 0)])) == (7, 0)
    back = [vol(n, n, 200, when=f"2026-10-01T10:00:{10 - n:02d}") for n in range(1, 7)]
    assert at(svc.resume_point([*back, vol(7, 7, 0)])) == (7, 0)


def test_a_volume_skipped_before_the_last_one_read_is_offered_once_the_rest_is_read(svc):
    assert at(svc.resume_point([vol(1, 1, 0), vol(2, 2, 200, when=DONE), vol(3, 3, 200, when=DONE)])) == (1, 0)
    assert at(svc.resume_point([vol(1, 1, 0), vol(2, 2, 200, when=DONE), vol(3, 3, 0)])) == (3, 0)


def test_reading_a_finished_series_again_goes_on_from_there(svc):
    old = [vol(n, n, 200, when=DONE) for n in range(1, 4)]
    again = [vol(1, 1, 30, when="2026-12-01T10:00:00"), *old[1:]]
    assert at(svc.resume_point(again)) == (1, 30)
    again = [vol(1, 1, 200, when="2026-12-01T10:00:00"), *old[1:]]
    assert svc.resume_point(again)["volume"] == 2


def test_a_volume_the_reader_has_not_analysed_is_not_read(svc):
    assert at(svc.resume_point([vol(1, 1, 200, when=DONE), vol(2, 2, 0, pages=0), vol(3, 3, 0)])) == (2, 0)


def test_the_stats_pick_the_later_of_two_volumes_read_at_the_same_second(svc):
    import features
    state = features.series_state({}, [{**vol(n, n, 200, when=DONE), "id": n} for n in range(1, 4)] +
                                  [{**vol(4, 4, 0), "id": 4}])
    assert state["current"]["number"] == 3 and state["next"]["number"] == 4
