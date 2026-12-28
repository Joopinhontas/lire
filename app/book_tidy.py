"""Tidy for books: one file per work, named after its folder, directly in it.

    Claire Vautrin/La Maison des Brumes/Vautrin.Maison.Brumes.FRENCH.EPUB-x/Maison.Brumes.epub
        ->  Claire Vautrin/La Maison des Brumes/La Maison des Brumes.epub

A release often carries one book in several formats (epub, mobi, azw3, pdf). The quality profile's best one is
kept (its order of formats); the other formats of the same book are never fetched when the download client lets
Lire choose files (extra_formats, at the start of the download), and when they are there anyway they are set
aside with an '.extra' suffix: a reader would list them as more books. Nothing is deleted.

A file of the same format found again (a second release of the same work) becomes '<Title>+2.epub', like a second
manga volume. A release that holds several books, in one folder or in a folder each, is a pack: the one named like
the work is kept, the others are left where they are and listed as unmapped (book_packs.py gives them to their own
books before that, when it knows them). The plan has the shape of tidy.plan_folder's, so tidy.run and the admin's tidy page apply it.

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
from pack import hidden
from parse import tokens

EXTRA = ".extra"
IGNORED = (".!qb", ".part", ".parts", ".replaced", EXTRA)
# 'CD1', 'Disque 03', 'Disc 1 of 3', 'CD 01 - Debut', 'Chapitre 1', 'Livre 2'
_PART = r"cd|dis[ck]|disque|parte?|partie|teil|chap(?:itre|ter)?"
_NUMBERED = r"[\s._-]*\d{1,3}(?:[^\w].*)?$"
DISC_DIR = re.compile(rf"^(?:{_PART}|livre|book|tome|vol(?:ume)?){_NUMBERED}", re.I)
PART_DIR = re.compile(rf"^(?:{_PART}){_NUMBERED}", re.I)  # without 'Tome 2': that may well be another book of the series


def ext_of(name: str) -> str:
    return PurePosixPath(name).suffix.lower().lstrip(".")


def is_book(name: str) -> bool:
    return ext_of(name) in pb.EBOOK_FORMATS and not name.lower().endswith(IGNORED) and not hidden(name)


def is_audio(name: str) -> bool:
    return ext_of(name) in pb.AUDIO_FORMATS and not name.lower().endswith(IGNORED) and not hidden(name)


def release_of(rel: str) -> str:
    """The release folder an audio file came in, relative to the work folder ('' for the work folder itself): the
    first folder of its path, unless that is a disc's ('R/CD1/01.mp3' is in 'R', 'CD2/01.mp3' in '')."""
    parts = PurePosixPath(rel).parts[:-1]
    return "" if not parts or DISC_DIR.match(parts[0]) else parts[0]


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
    by_release: dict[tuple, dict] = {}  # one release: what one download holds, else one folder of the work's
    came_with = {rel.split("/")[0]: h for rel, h in held.items() if "/" in rel}
    for rel in sorted(files):
        if is_book(rel):
            top = rel.split("/")[0] if "/" in rel else ""
            download = held.get(rel) or came_with.get(top)
            by_release.setdefault(("held", download) if download else ("dir", top), {}).setdefault(
                stem_of(rel), []).append(rel)
    keepers, extras, unmapped = [], [], []
    for release, books in by_release.items():
        groups = list(books.values())
        if len(groups) > 1 and release != ("dir", ""):  # several books in one release: keep the one named like the
            chosen = main_book(groups, folder, formats)  # work, leave the others (a collection is left whole)
            unmapped += [r for rels in groups if rels is not chosen for r in rels]
            groups = [chosen] if chosen else []
        for rels in groups:
            best = pick([PurePosixPath(r).name for r in rels], ebook_formats)
            keep = next(r for r in rels if PurePosixPath(r).name == best)
            keepers.append(keep)
            extras += [r for r in rels if r != keep]
    alike = [r for r in keepers if shared_words(r, name)]
    if alike:  # one file says the work's title: another that shares no word with it is another book, not a double
        unmapped += [r for r in keepers if r not in alike and not inside(r, audio_dirs)]
        keepers = [r for r in keepers if r in alike or inside(r, audio_dirs)]
    told = {r: odd_words(r, folder) for r in keepers if not inside(r, audio_dirs)}
    if len(set(told.values())) > 1:  # several titles, never one name: the work's own book is kept, else none is
        unmapped += [r for r in told if told[r] or not shared_words(r, name)]
        keepers = [r for r in keepers if r not in unmapped]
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
    others = sorted(r for r in releases if r != chosen)
    parts = {PurePosixPath(r).parts[1] for r in tracks if chosen and r.count("/") > 1}
    single = len(tracks) == 1 and (chosen or "/" not in tracks[0])
    if not single and any(not DISC_DIR.match(p) for p in parts):  # folders that name no disc: once lifted they would
        return [], 0, others  # read as several releases, so the book stays whole where it is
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
    return moves, clean, others


def title_words(name) -> set:
    """The words of a work's name that say something ('02 - La Maison des Brumes': maison, brumes)."""
    words = set(tokens(re.sub(r"^\d{1,3} - ", "", name)))
    return words - pb.STOP or words


def shared_words(rel, name) -> int:
    return len(set(tokens(PurePosixPath(rel).stem)) & title_words(name))


def odd_words(rel, folder) -> frozenset:
    """What a file name says besides the work, its author and the words of a release: another title, another number."""
    name = kinds_name(folder)
    position = re.match(r"^0*(\d{1,3}) - ", name)
    known = set(tokens(name)) | pb.STOP | pb.NOISE | set(tokens(folder.split("/")[0]))
    words = set(tokens(re.sub(r"\+\d+$", "", stem_of(rel)))) - known  # 'Title+2': the name Lire gives a second copy
    return frozenset(w for w in words if not (w.isdigit() and (len(w) == 4 or position and int(w) == int(position[1]))))


def says_work(rel, folder) -> bool:
    """A file name that says the whole title of the work and nothing else."""
    return title_words(kinds_name(folder)) <= set(tokens(stem_of(rel))) and not odd_words(rel, folder)


def main_book(groups, folder, formats):
    """The book of a release holding several: the one whose file name shares the most words with the work and adds
    the fewest others ('The Lantern Road 2 - A Crown of Reeds' is not 'The Lantern Road'), then the one with its
    number in the series; else, between two of different formats, the best one; None when nothing singles one out."""
    name = kinds_name(folder)
    wanted, position = title_words(name), re.match(r"^(\d{1,3}) - ", name)
    known = wanted | pb.STOP | pb.NOISE | set(tokens(folder.split("/")[0]))

    def score(rels):
        words = set(tokens(PurePosixPath(rels[0]).stem))
        numbers = {int(w) for w in words if w.isdigit()}
        return (len(words & wanted), -len({w for w in words - known if not w.isdigit()}),
                bool(position and int(position[1]) in numbers))
    scores = [score(rels) for rels in groups]
    top = max(scores)
    tied = [rels for rels, s in zip(groups, scores) if s == top]
    same = top[0] == len(wanted) and not top[1] and not any(
        w.isdigit() for rels in tied for w in tokens(PurePosixPath(rels[0]).stem))  # two copies of the work itself
    if top[0] and (len(tied) == 1 or same):
        return tied[0]
    kinds_held = [{pb.EBOOK_FORMATS.get(ext_of(r)) for r in rels} for rels in groups]
    if len(groups) == 2 and kinds_held[0] != kinds_held[1]:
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
