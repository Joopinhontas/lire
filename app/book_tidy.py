"""Tidy for books: one file per work, named after its folder, directly in it.

    Claire Vautrin/La Maison des Brumes/Vautrin.Maison.Brumes.FRENCH.EPUB-x/Maison.Brumes.epub
        ->  Claire Vautrin/La Maison des Brumes/La Maison des Brumes.epub

A release often carries one book in several formats (epub, mobi, azw3, pdf). The quality profile's best one is
kept (its order of formats); the other formats of the same book are never fetched when the download client lets
Lire choose files (extra_formats, at the start of the download), and when they are there anyway they are set
aside with an '.extra' suffix: a reader would list them as more books. Nothing is deleted.

A file of the same format found again (a second release of the same work) becomes '<Title>+2.epub', like a second
manga volume. Book files with another name in the same release folder (a collection) are left where they are and
listed as unmapped. The plan has the shape of tidy.plan_folder's, so tidy.run and the admin's tidy page apply it.

Audiobooks share the work folder (one folder per work: Audiobookshelf shows the ebook and the audiobook as one
item). Their release folder is flattened: its audio files are lifted into the work folder, keeping their track names
and their disc folders, the way Audiobookshelf reads a book ('CD1/', 'Disc 2/'):

    Jules Verne/Le Tour du monde/Verne.Tour.Monde.FRENCH.MP3-x/01 - Chapitre 1.mp3
        ->  Jules Verne/Le Tour du monde/01 - Chapitre 1.mp3
    Jules Verne/Le Tour du monde/Verne.Tour.Monde.M4B-x/Tour.Monde.m4b  ->  Jules Verne/Le Tour du monde/Le Tour du monde.m4b

A single audio file is named after the work, like an ebook. Once the work folder holds an audiobook, another
release's audio is left in its own folder and listed as a duplicate: two sets of tracks in one folder would play as
one book. An ebook that comes inside an audiobook release is the work's ebook when it has none yet, else set aside
('.extra'). Files a download client holds are moved through it (tidy.move), so seeding goes on."""
import re
from pathlib import PurePosixPath

import parse_book as pb

EXTRA = ".extra"
IGNORED = (".!qb", ".part", ".parts", ".replaced", EXTRA)
DISC_DIR = re.compile(r"^(?:cd|dis[ck]|disque|part|partie)[\s._-]*\d{1,3}$", re.I)  # 'CD1', 'Disc 2', 'Disque 03'


def ext_of(name: str) -> str:
    return PurePosixPath(name).suffix.lower().lstrip(".")


def is_book(name: str) -> bool:
    return ext_of(name) in pb.EBOOK_FORMATS and not name.lower().endswith(IGNORED)


def is_audio(name: str) -> bool:
    return ext_of(name) in pb.AUDIO_FORMATS and not name.lower().endswith(IGNORED)


def release_of(rel: str) -> str:
    """The release folder an audio file came in, relative to the work folder ('' for the work folder itself): its
    folder, without a trailing disc folder ('R/CD1/01.mp3' is in 'R', 'CD2/01.mp3' in '')."""
    parts = PurePosixPath(rel).parts[:-1]
    if parts and DISC_DIR.match(parts[-1]):
        parts = parts[:-1]
    return "/".join(parts)


def stem_of(name: str) -> str:
    """The name without its book extensions ('x.kepub.epub' and 'x.epub' are one book)."""
    stem = PurePosixPath(name).name
    while ext_of(stem) in pb.EBOOK_FORMATS:
        stem = stem[: -len(PurePosixPath(stem).suffix)]
    return stem.lower()


def pick(names, formats) -> str | None:
    """The file to keep among the formats of one book: the profile's order, then any book format."""
    return pb.best_format(names, formats) or pb.best_format(names, pb.EBOOK_ORDER)


def plan_book(folder: str, files, held=None, formats=pb.EBOOK_ORDER) -> dict:
    """Moves that leave one file per work in its folder, named '<last folder name>.<ext>'.

    `files` are every file of the work folder, relative to it; `held` maps those a torrent holds to its hash."""
    held = held or {}
    name = kinds_name(folder)
    ebook_formats = [f for f in formats if f in pb.EBOOK_ORDER] or list(pb.EBOOK_ORDER)
    audio_formats = [f for f in formats if f in pb.AUDIO_ORDER] + [f for f in pb.AUDIO_ORDER if f not in formats]
    releases: dict[str, list] = {}
    for rel in sorted(files):
        if is_audio(rel):
            releases.setdefault(release_of(rel), []).append(rel)
    audio_dirs = {r for r in releases if r}  # an ebook inside one of these came with an audiobook
    by_book: dict[tuple, list] = {}
    for rel in sorted(files):
        if is_book(rel):
            path = PurePosixPath(rel)
            by_book.setdefault((str(path.parent), stem_of(rel)), []).append(rel)
    keepers, extras, unmapped = [], [], []
    by_dir: dict[str, list] = {}
    for (parent, _), rels in by_book.items():
        by_dir.setdefault(parent, []).append(rels)
    for parent, groups in by_dir.items():
        if len(groups) > 1 and parent != ".":  # several books in one release folder: keep the one named like the
            chosen = main_book(groups, name, formats)  # work, leave the others (a collection is left whole)
            unmapped += [r for rels in groups if rels is not chosen for r in rels]
            groups = [chosen] if chosen else []
        for rels in groups:
            best = pick([PurePosixPath(r).name for r in rels], ebook_formats)
            keep = next(r for r in rels if PurePosixPath(r).name == best)
            keepers.append(keep)
            extras += [r for r in rels if r != keep]
    companions = [r for r in keepers if inside(r, audio_dirs)]
    if companions and len(keepers) > len(companions):  # the work has its ebook: the audiobook's copy is set aside
        keepers = [r for r in keepers if r not in companions]
        extras += companions
    elif len(companions) > 1:
        keepers = [r for r in keepers if r not in companions[1:]]
        extras += companions[1:]
    target_re = re.compile(re.escape(name) + r"(?:\+\d+)?\.[a-z0-9]+$")
    keepers.sort(key=lambda r: ("/" in r or not target_re.match(r), r))  # a file already in place keeps its name
    taken, given = set(files), set()
    moves, clean = [], 0
    audio_moves, audio_clean, duplicates = plan_audio(name, releases, held, taken, given, audio_formats)
    moves += audio_moves
    clean += audio_clean
    for rel in keepers:
        ext = ext_of(rel)
        for n in range(1, 1000):
            target = f"{name}.{ext}" if n == 1 else f"{name}+{n}.{ext}"
            if target == rel:
                clean += 1
                break
            if target not in taken and target not in given:
                moves.append({"from": rel, "to": target, "volume": 1, "special": False, "duplicate": n > 1,
                              "torrent": held.get(rel)})
                break
        given.add(target)
    for rel in extras:
        if rel + EXTRA not in taken:
            moves.append({"from": rel, "to": rel + EXTRA, "volume": 1, "special": False, "duplicate": False,
                          "extra": True, "torrent": held.get(rel)})
    moved = {m["from"] for m in moves if not m.get("extra")}
    left = {str(PurePosixPath(f).parent) for f in files if f not in moved}
    dirs = sorted({str(p) for m in moves if not m.get("extra") for p in PurePosixPath(m["from"]).parents if str(p) != "."}
                  - {str(p) for d in left for p in [PurePosixPath(d), *PurePosixPath(d).parents]},
                  key=lambda d: -d.count("/"))
    doubles = (keepers if len(keepers) > 1 else []) + duplicates
    return {"folder": folder, "moves": moves, "unmapped": unmapped, "clean": clean, "dirs": dirs,
            "duplicates": {1: doubles} if doubles else {}}


def inside(rel: str, dirs) -> bool:
    return any(rel.startswith(d + "/") for d in dirs)


def plan_audio(name, releases, held, taken, given, formats) -> tuple[list, int, list]:
    """(moves, files already in place, release folders left as duplicates) for the audio files of a work folder.
    `releases` maps each release folder ('' for the work folder) to its audio files; `taken` and `given` are the
    names the folder holds and the ones this plan already gives (updated here)."""
    if not releases:
        return [], 0, []
    if "" in releases:  # the work folder already holds an audiobook: it stays, every other release is a duplicate
        chosen = ""
    else:  # the best format first ('m4b' before 'mp3'), then the release with the most tracks
        def rank(r):
            best = pb.best_format([PurePosixPath(f).name for f in releases[r]], formats)
            fmt = ext_of(best) if best else ""
            return (formats.index(pb.AUDIO_FORMATS[fmt]) if fmt in pb.AUDIO_FORMATS and pb.AUDIO_FORMATS[fmt] in formats
                    else len(formats), -len(releases[r]), r)
        chosen = min(releases, key=rank)
    tracks = releases[chosen]
    moves, clean = [], 0
    single = len(tracks) == 1 and PurePosixPath(tracks[0]).parent.as_posix() in ("." if not chosen else chosen,)
    for rel in tracks:
        if single:
            target = f"{name}.{ext_of(rel)}"  # one file: named after the work, like an ebook
        else:
            target = rel[len(chosen) + 1:] if chosen else rel  # tracks keep their names and disc folders
        if target == rel:
            clean += 1
            continue
        if target in taken or target in given:  # never over another file: this one stays where it is
            continue
        moves.append({"from": rel, "to": target, "volume": 1, "special": False, "duplicate": False,
                      "audio": True, "torrent": held.get(rel)})
        given.add(target)
    return moves, clean, sorted(r for r in releases if r != chosen)


def main_book(groups, name, formats):
    """The book of a release folder holding several: the one whose file name shares the most words with the work,
    else, between two, the one in the best format; None for a collection nothing singles out."""
    from parse import tokens
    wanted = set(tokens(re.sub(r"^\d{1,3} - ", "", name)))
    scores = [len(set(tokens(PurePosixPath(rels[0]).stem)) & wanted) for rels in groups]
    top = max(scores)
    if top and scores.count(top) == 1:
        return groups[scores.index(top)]
    if len(groups) == 2:
        best = pick([PurePosixPath(r).name for rels in groups for r in rels], formats)
        return next(rels for rels in groups if any(PurePosixPath(r).name == best for r in rels))
    return None


def kinds_name(folder: str) -> str:
    """The file name of a work: its folder's last part ('La Maison des Brumes', '02 - Le Fleuve noir')."""
    return folder.rstrip("/").split("/")[-1]


def extra_formats(files, formats=pb.EBOOK_ORDER) -> list[int]:
    """Indexes of a download's files that are other formats of a book it also has in a better one (same folder,
    same name): left out of the download."""
    groups: dict[tuple, list] = {}
    for i, f in enumerate(files):
        if is_book(f["name"]):
            path = PurePosixPath(f["name"])
            groups.setdefault((str(path.parent), stem_of(f["name"])), []).append((f.get("index", i), f["name"]))
    out = []
    for items in groups.values():
        if len(items) < 2:
            continue
        best = pick([PurePosixPath(n).name for _, n in items], formats)
        out += [i for i, n in items if PurePosixPath(n).name != best]
    return out


def formats_for(kind, lang, folder) -> list:
    """The formats a work's quality profile accepts, best first."""
    import main
    import profiles
    with main.db() as con:
        row = con.execute("SELECT profile_id FROM series_monitor WHERE kind = ? AND lang = ? AND folder = ?",
                          (kind, lang, folder)).fetchone()
    return list(profiles.profile(row[0] if row else None, kind)["formats"])
