"""Packs of books: one release that holds several books of a series, each given to its own book.

    Maeve Calloway/The Lantern Road/01 - The Lantern Road/<release>/A Crown of Reeds.epub
        ->  Maeve Calloway/The Lantern Road/02 - A Crown of Reeds/02 - A Crown of Reeds.epub

A release is taken for one work, and its files land in that work's folder. Its name often hides that it is a pack
('The Lantern Road (Complete)'), its files never do: a release with several book names is one. Then

- as soon as the file list is known, the other books of the series it holds are tagged on the download (WITH_TAG), so
  they read as 'on their way' and the wanted search leaves them alone (coming, monitor.downloading_map);
- at the import, before anything is renamed, each file that names one other book of the series goes to that book's
  folder (share). It is a hard link, or a copy across two disks: the download keeps its own file and goes on seeding.
  That file gets the '.extra' suffix, like a format that is not kept, else the readers would list the book twice.

Only a sure match moves: one book of the series named, by one file, or by one plain file beside other editions. A file
in a folder of samples or guides is no book. A book that already has its file keeps it. Whatever is left stays where it
is, for the manual import. Nothing is deleted.

The import may find nothing to share: the library is filled by another program afterwards, or Lire cannot write to it.
A wanted book then counts as owned while its file sits in the folder of another book of its series (elsewhere), so it
is not downloaded again. Nothing is moved."""
import asyncio
import errno
import logging
import os
import shutil
from pathlib import Path, PurePosixPath

import httpx

import book_tidy
import events
import kinds
import openlibrary as ol
import parse_book as pb
import tidy

log = logging.getLogger("lire")
KIND = "book"
WITH_TAG = "lire-with-"  # + Open Library work: another book this download brings
PART_WORDS = pb.SAMPLE_WORDS | {"samples", "excerpts", "extract", "extracts", "previews", "teasers", "apercus",
                                "summary", "summaries", "guide", "guides"}  # a folder of these holds no whole book


def books_of(files) -> dict[str, list]:
    """{book name: its files} for the book files of a release; the formats of one book share its name."""
    out: dict[str, list] = {}
    for rel in sorted(files):
        if book_tidy.is_book(rel):
            out.setdefault(book_tidy.stem_of(rel), []).append(rel)
    return out


def named(text, works, series="") -> str | None:
    """The ref of the one work of a series a file name stands for, else None. `works`: {ref: parse_book.Work}."""
    name = next((a for a, _ in pb.title_aliases(pb.Work(titles=[(series, None)], authors=[]))), None)
    hits = {}
    for ref, work in works.items():
        alias, _, _ = pb.match_title(text, work)
        if alias and not pb.is_side_book(text, [t for t, _ in work.titles]) and not cut_to_series(alias, work, name) \
                and (alias != name or only_series_name(text, alias, work)):
            hits[ref] = alias
    # 'Reeds' inside 'A Crown of Reeds': the longer title says which book it is
    hits = {ref: a for ref, a in hits.items() if not any(len(b) > len(a) and pb._find(b, a) for b in hits.values())}
    return next(iter(hits)) if len(hits) == 1 else None


def cut_to_series(alias, work, name) -> bool:
    """'The Lantern Road' says the series, not the book 'The Lantern Road: Lost Letters'. A subtitle such as 'A Novel'
    tells no book apart."""
    full = [pb.title_aliases(pb.Work(titles=[t], authors=[]))[:1] for t in work.titles]
    return set(alias) <= set(name or ()) and all(set(a) - set(alias) - pb.NOISE - pb.STOP for f in full for a, _ in f)


def only_series_name(text, alias, work) -> bool:
    """A file that says the name of the series is the book of that name only when it says nothing else: 'The Lantern
    Road 2 - A Crown of Reeds' is another book, and so is 'The Lantern Road 3'."""
    authors = {t for a in work.authors for t in pb.words_of(a)}  # initials included
    rest = set(pb.words_of(text)) - set(alias) - authors - pb.NOISE - pb.STOP
    numbers = {int(w) for w in rest if w.isdigit() and len(w) < 4}
    return not {w for w in rest if not w.isdigit()} and numbers <= {pb._number(work.position)}


def given(files, works, own, series="", lang="") -> dict[str, list]:
    """{ref: files} of the other books of the series among a release's files. Two files for one book: the only sure one
    ('The Salt Gate' beside 'The Salt Gate - Shop Edition'), else neither."""
    groups = books_of(files)
    if len(groups) < 2:
        return {}
    known = {w for text in [series, *(t for work in works.values() for t, _ in work.titles)] for w in pb.words_of(text)}
    claims: dict[str, list] = {}
    for rels in groups.values():
        ref = named(PurePosixPath(rels[0]).stem, works, series)
        whole = [r for r in rels if not any(holds_parts(d, known) for d in PurePosixPath(r).parts[:-1])]
        if ref and ref != own and whole:
            claims.setdefault(ref, []).append(whole)
    out = {}
    for ref, found in claims.items():
        if len(found) > 1:
            top = os.path.commonpath([PurePosixPath(r).parent for rels in found for r in rels])
            found = [[r for r in rels if not mentions_parts(PurePosixPath(r).relative_to(top), works[ref], series)]
                     for rels in found]  # a sample is never the plain file
            found = [rels for rels in found if any(sure(r, works[ref], series, lang) for r in rels)]
        if len(found) == 1:
            out[ref] = found[0]
    return out


def holds_parts(name, known) -> bool:
    """A folder of samples or guides says nothing else but a title ('Samples', 'The Lantern Road Study Guides'). 'The Salt
    Gate (with bonus excerpt)' and 'Complete + Reading Guide' hold the books too. `known`: the words of the titles."""
    words = set(pb.words_of(name))
    rest = words - PART_WORDS - {"study", "reading"}
    if "+" in name or "&" in name or words & {"and", "et"}:  # something else comes with it, unless it is all samples
        rest -= {"and", "et"}
    else:
        rest -= known | pb.STOP | (pb.NOISE - {"complete", "complet", "edition", "editions"})
    return bool(words & PART_WORDS - known) and not rest


def mentions_parts(rel, work, series) -> bool:
    """A folder above the file says sample or guide outside the title and the series, whatever else it says. Stricter
    than holds_parts: a sample counted as the book would never be replaced."""
    titles = [pb.words_of(text) for text in (series, *(t for t, _ in work.titles))]
    titles = [tuple(t[1:] if t[:1] == ["the"] else t) for t in titles if set(t) - PART_WORDS - pb.STOP]
    for name in PurePosixPath(rel).parts[:-1]:
        words = pb.words_of(name)
        said = {i + n for title in titles for i in pb._find(words, title) for n in range(len(title))}
        if any(w in PART_WORDS for i, w in enumerate(words) if i not in said):
            return True
    return False


async def series_of(card, lang) -> tuple[dict, str]:
    """({ref: Work} of the series a card belongs to, the series' name); nothing for a book outside a series."""
    series = (card or {}).get("series")
    if not series:
        return {}, ""
    found = await ol.series_works(series["key"], lang) or []
    works = {w["ref"]: pb.Work(titles=[(w["title"], None), *([(w["edition_title"], lang)] if w.get("edition_title") else [])],
                               authors=[a["name"] for a in w["authors"]], position=(w.get("series") or {}).get("position"))
             for w in found if not pb.is_side_book(w["title"])}
    return works, series["name"]


def sure(rel, work, series, lang) -> bool:
    """A file is this book and nothing more: no word its name does not explain, no other number, no other language."""
    stem = PurePosixPath(rel).stem
    alias, _, _ = pb.match_title(stem, work)
    if not alias or not only_series_name(stem, [*alias, *pb.words_of(series)], work):
        return False
    named = pb.Work([*work.titles, (series, None)], work.authors)
    return all(lang in pb.langs_of(part, lang, None, (), named) for part in PurePosixPath(rel).parts)


async def elsewhere(s, card) -> Path | None:
    """The file of a book in the folder of another book of its series, where a pack left it; None when in doubt."""
    import books
    import owned
    if s["kind"] != KIND or not (card or {}).get("series"):
        return None
    kept = (books.volume_of(s) or {}).get("file")
    ref, lang, root = s["ref"], s["lang"], books.core().shelf(KIND, s["lang"])["local"]
    if kept and Path(kept).is_file() and not owned.in_own_folder(s, kept):
        return Path(kept)  # found before: a catalogue that is down must not make it wanted again
    try:
        works, series = await series_of(card, lang)
        for other, row in books.rows_by_ref([r for r in works if r != ref], lang).items() if ref in works else ():
            if not row["folder"] or row["folder"] == s["folder"]:
                continue
            work = root / row["folder"]
            files = [p.relative_to(work).as_posix() for p in books.book_files(work)]
            sent = given(files, works, other, series, lang).get(ref, [])
            rels = [r for r in sent if sure(r, works[ref], series, lang) and not mentions_parts(r, works[ref], series)]
            best = pb.best_format([PurePosixPath(r).name for r in rels], book_tidy.formats_for(KIND, lang, s["folder"]))
            if best:
                _, busy = await tidy.torrent_files(work)
                found = next(work / r for r in rels if PurePosixPath(r).name == best)
                if found not in busy:
                    return found
    except (httpx.HTTPError, RuntimeError, OSError) as exc:
        log.info("pack: %s not looked for in its series (%r)", s["title"], exc)
    return None


async def coming(tag, lang, files) -> list[str]:
    """Tags for the other books a download brings, from its file list."""
    import books
    kind, ref = kinds.parse_tag(tag)
    if kind != KIND or len(books_of(files)) < 2:
        return []
    works, series = await series_of(await books.card_for(ref, lang), lang)
    return [f"{WITH_TAG}{other}" for other in given(files, works, ref, series, lang)]


def brought(tags) -> list[str]:
    """The refs the tags of a download name as other books it brings."""
    return [t[len(WITH_TAG):] for t in tags if t.startswith(WITH_TAG)]


def place(src: Path, dst: Path, part: Path | None = None, still=None):
    """The same file under a second name; a copy where the disk cannot link. Never over another file. `part`: the
    temporary name of a copy tried again at each pass, so not begun when it cannot fit. `still`: see tidy.copy_whole."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        if src.is_symlink():  # a hard link would keep the way a relative link leads, wrong from another folder
            tidy.link_to_same(src, dst)
        else:
            os.link(src, dst)
    except FileExistsError:
        raise
    except OSError:
        if part and src.stat().st_size > shutil.disk_usage(dst.parent).free:
            raise OSError(errno.ENOSPC, "not enough space", str(dst)) from None
        tidy.copy_whole(src, dst, part, still)


async def share(sh, folder) -> list[str]:
    """Give the files of a pack that landed in a work folder to the other books of its series. Returns the folders
    that received one, for the readers to scan."""
    import books
    if sh["kind"] != KIND:
        return []
    work = sh["local"] / folder
    files = [p.relative_to(work).as_posix() for p in books.book_files(work, links=False)]  # they get renamed
    if len(books_of(files)) < 2:
        return []
    lang = sh["lang"]
    own = books.row_at(folder, lang)
    works, series = await series_of((own or {}).get("card"), lang)
    if not works:
        return []
    held, busy = await tidy.torrent_files(work)
    out = []
    ready = [f for f in files if work / f not in busy]
    for ref, rels in given(ready, works, own["ref"], series, lang).items():
        try:
            if target := await hand_over(sh, work, rels, ref, held):
                out.append(target)
        except (httpx.HTTPError, OSError) as exc:  # this book stays wanted, the others are still given
            log.warning("pack %s: %s not given to its book (%r)", folder, rels[0], exc)
    return out


async def hand_over(sh, work, rels, ref, held) -> str | None:
    """One book of a pack put in its own folder, in the best format there is; the pack's files are set aside."""
    import books
    import completed
    import owned
    lang = sh["lang"]
    card = await books.card_for(ref, lang)
    if not card:
        return None
    row = books.row_of(ref, lang)
    target = (row or {}).get("folder") or books.folder_for(card, lang)
    if books.disk_file(lang, target, KIND, owned.wanted({"lang": lang, "folder": target, "title": None}, card)):
        return None
    if await asyncio.to_thread(completed.holds, sh["local"] / target):
        return None
    formats = book_tidy.formats_for(KIND, lang, target)
    best = book_tidy.pick([PurePosixPath(r).name for r in rels], formats)
    keep = next(r for r in rels if PurePosixPath(r).name == best)
    await asyncio.to_thread(place, work / keep,
                            sh["local"] / target / f"{book_tidy.kinds_name(target)}.{book_tidy.ext_of(keep)}")
    row = books.ensure_row({"card": card, "names": [card["title"], *card["editions"].values()], "folders": {lang: target},
                            "kind": KIND}, lang, monitored=False)
    for rel in rels:
        if why := await tidy.move(work, {"from": rel, "to": rel + book_tidy.EXTRA}, held):
            log.info("pack: %s keeps its name (%s)", rel, why)
    log.info("pack: %s given to %s", keep, target)
    events.emit("imported", series=target, release=PurePosixPath(keep).name, kind=KIND, lang=lang)
    if row["monitored"] and row["user_id"]:
        events.tell("imported", row["title"], "", kinds.get(KIND).page(ref), users=[row["user_id"]])
    return target
