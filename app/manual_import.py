"""Manual import, Sonarr style: the files Lire could not place by itself, assigned by an admin.

Lire leaves a file where it is when tidy cannot read its volume (tidy.classify gives None, the plan calls it
'unmapped'), and a file lying loose at the root of a shelf belongs to no series folder at all. This page lists both,
and every book of any folder of a shelf the admin browses to, with Lire's best guess for each: series, volume or
special, shelf, edition. The admin corrects what needs it and applies; the moves go through tidy's own code:
- a file a torrent holds moves through qBittorrent (renameFile), so seeding goes on; a move that would take it out
  of the torrent's save path is refused, never done behind qBittorrent's back;
- the clean name is pack.volume_name, or tidy's '<Series> SP01' for a special; a name already taken gives '+2',
  nothing is ever overwritten;
- a volume already owned is only replaced when the admin asks, and the old file is set aside ('.replaced'), never
  deleted, once the new one is there; a step that fails puts the old file back under its name;
- a batch is planned as a whole: volumes shifted by one or swapped are moved, not replaced by one another;
- reading progress is saved before (tidy.snapshot) and put back once Kavita has rescanned (tidy.restore_pass).
Every path comes in as (shelf, path relative to the shelf root) and is resolved inside that root: '..', absolute
paths and links leading out are refused. Each choice is remembered (import_rules) by the file name without its
volume numbers, so the next release named the same way gets the same series as its first guess."""
import asyncio
import os
import re
import time
from pathlib import Path, PurePosixPath

import httpx
from fastapi import APIRouter, HTTPException, Request
from i18n import tr
from pack import ARCHIVES, files_under, hidden, volume_name, volume_of
from parse import LANG_TAGS, LANG_WORDS, LANGS, NOISE, STOP_TOKENS, VARIANTS, _strip_meta, alias_tokens, fmt_volumes, \
    match_series, parse_volumes, tokens
from pydantic import BaseModel, Field

import book_tidy
import events
import kinds
import monitor
import readers
import tidy

router = APIRouter()
MAX_ITEMS = 500  # files listed at once
MAX_APPLY = 200  # files imported in one go
BAD_FOLDER = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
DEPOT, SUFFIX = ".lire-depot", ".depot"  # files sent from the browser wait there under that suffix (uploads.py)
BOOK_FILES = {f".{x}" for x in book_tidy.pb.EBOOK_FORMATS}  # a books shelf also takes mobi and azw3


def is_books(kind) -> bool:
    """Books: '<Author>/<Title>' folders and one file per work named after it (book_tidy.py)."""
    return kinds.get(kind).folder == kinds.AUTHOR_TITLE


def files_of(sh) -> set:
    return ARCHIVES | BOOK_FILES if is_books(sh["kind"]) else ARCHIVES


def core():
    import main
    return main


def natural(name: str) -> list:
    """Sort key: 'T2' before 'T10'."""
    return [(0, int(x), "") if x.isdigit() else (1, 0, x.lower()) for x in re.split(r"(\d+)", name) if x]


def is_deposited(rel: str) -> bool:
    return PurePosixPath(rel).parts[:1] == (DEPOT,)


def plain(path):
    """A file path without the suffix it wears in the depot: its own name, format included."""
    return path.with_name(path.name[: -len(SUFFIX)]) if path.name.endswith(SUFFIX) and len(path.name) > len(SUFFIX) else path


# ---------- Paths: always inside a shelf ----------

def root_id(sh) -> str:
    return f"{sh['kind']}:{sh['lang']}"


def shelf_of(root: str):
    m = core()
    kind, _, lang = (root or "").partition(":")
    if kind not in kinds.homes() or lang not in LANGS:
        raise HTTPException(400, tr("path_refused"))
    return m.shelf(kind, lang)


def inside(sh, rel: str) -> Path:
    """`rel` under the shelf root, as Lire names it (no link resolved, so qBittorrent's paths match); refused when
    it is absolute, climbs with '..', or leads out of the root through a link."""
    rel = rel or ""
    if "\x00" in rel or "\\" in rel or rel.startswith("/") or len(rel) > 1000:
        raise HTTPException(400, tr("path_refused"))
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise HTTPException(400, tr("path_refused"))
    root = sh["local"]
    path = root.joinpath(*parts)
    try:
        real_root, real = root.resolve(), path.resolve()
    except (OSError, RuntimeError) as exc:
        raise HTTPException(400, tr("path_refused")) from exc
    if real != real_root and real_root not in real.parents:
        raise HTTPException(400, tr("path_refused"))
    return path


def reachable(sh, rel) -> bool:
    """False for a file behind a link that leads out of the shelf: Lire never moves it, and it hides no other."""
    try:
        return bool(inside(sh, rel))
    except HTTPException:
        return False


def clean_folder(name: str, depth: int = 1) -> str:
    """A series folder name typed by the admin: one level (up to three for a book: '<Author>/<Title>'), no hidden
    or special name."""
    if depth > 1 and "/" in (name or ""):
        parts = [p for p in name.split("/") if p.strip(" .")]
        if not 1 < len(parts) <= depth:
            raise HTTPException(400, tr("mi_bad_folder"))
        return "/".join(clean_folder(p) for p in parts)
    name = re.sub(r"\s+", " ", name or "").strip(" .")
    if not name or BAD_FOLDER.search(name) or name in (".", "..") or len(name) > 120:
        raise HTTPException(400, tr("mi_bad_folder"))
    return name


# ---------- Guessing ----------

def release_key(name: str) -> str:
    """A file or folder name without its volume numbers, language and format words: what stays the same from one
    release of a series to the next. Empty when nothing is left."""
    path = PurePosixPath(name)
    stem = path.stem if path.suffix.lower() in ARCHIVES else name
    words = [t for t in tokens(_strip_meta(stem)) if not any(c.isdigit() for c in t)
             and t not in STOP_TOKENS and t not in NOISE and len(t) > 1]
    return " ".join(words)[:200]


def title_guess(stem: str) -> str:
    """The words before the first volume marker or number: a starting point for a search."""
    text = re.sub(r"[._]+", " ", _strip_meta(stem))
    cut = re.search(r"(?i)\b(?:t|tomes?|vol(?:ume)?s?|v)\s*\.?\s*\d|\b(?:chap\w*|ch)\b|\b\d{1,4}\b|[\[(]", text)
    words = re.sub(r"\s+", " ", text[:cut.start()] if cut else text).strip(" -_.,#").split(" ")
    while len(words) > 1 and (not tokens(words[-1]) or all(t in NOISE for t in tokens(words[-1]))):
        words.pop()  # 'Integrale', 'FR', a lone dash: words of the release, not of the title
    return " ".join(words).strip(" -_.,#")[:120]


def release_like(folder: str) -> bool:
    """A folder named like a release ('Kumo.no.Hana.Pack.FR-Fake'), not like a series: a torrent saved at the
    root of the shelf."""
    return " " not in folder and bool(re.search(r"[._]", folder))


def lang_hint(name: str):
    """A language the file name states explicitly, or None."""
    toks = set(tokens(name))
    found = {lang for lang, words in LANG_WORDS.items() if toks & words}
    found |= {lang for lang, rx in LANG_TAGS.items() if rx.search(name)}
    return next(iter(found)) if len(found) == 1 else None


def names_of(s) -> list[str]:
    return [n for n in [s.get("folder"), s.get("title"), *(s.get("names") or [])] if n]


def volume_guess(stem: str, names) -> tuple[int | None, bool]:
    """(volume, special) read from a file name once the series name is taken off; (None, False) when unclear."""
    if parse_volumes(stem)[1]:  # chapters only: no volume number to guess, the admin decides
        return None, False
    for name in names:
        kind = tidy.classify(stem, name)
        if kind:
            return (kind[1], False) if kind[0] == "T" else (None, True)
    if any(tidy.is_numbered_special(stem, name) for name in names):  # 'Artbook 2' is not volume 2
        return None, True
    rest = tidy.strip_series(stem, names[0]) if names else stem
    vols, chapters, _ = parse_volumes(rest)
    if len(vols) == 1 and not chapters:
        return next(iter(vols)), False
    v = volume_of(rest) if not vols else None
    return (v, False) if v and v >= 1 else (None, False)


def rules() -> dict:
    with core().db() as con:
        rows = con.execute("SELECT key, kind, lang, series_id, anilist_id, folder, title FROM import_rules").fetchall()
    return {r[0]: dict(zip(("key", "kind", "lang", "series_id", "anilist_id", "folder", "title"), r)) for r in rows}


GUESSERS: dict = {}  # kind -> fn(stem, series or None, title, shelf, all series) -> (number or None, series found)


def guess(sh, rel: str, series, known_rules, deposited=False, works=None) -> dict:
    """Lire's best guess for one file, as an editable choice, and where it comes from. `deposited`: a file sent from
    the browser, `rel` being the folder uploads.py found for it: that name is trusted, dots included. `works`: the book
    folders of the shelf, when many files are guessed at once."""
    path = PurePosixPath(rel)
    top = path.parts[0] if len(path.parts) > 1 else None
    if is_books(sh["kind"]) and deposited:
        top = "/".join(path.parts[:-1]) or None
    elif is_books(sh["kind"]):  # a book's folder is '<Author>/<Title>' (or a series' '<NN> - <Title>' in it)
        top = next((f for f in (book_folders(sh) if works is None else works) if rel.startswith(f + "/")), None) or (
            "/".join(path.parts[:2]) if len(path.parts) > 2 else None)
    same = [s for s in series if s["kind"] == sh["kind"] and s["lang"] == sh["lang"]]
    target, why, found = None, None, None
    rule = known_rules.get(release_key(path.name)) or (
        known_rules.get(release_key(path.parent.name)) if len(path.parts) > 2 else None)
    if rule:
        found = next((s for s in series if s["id"] == rule["series_id"]), None)
        target = {"series_id": found["id"]} if found else {"folder": rule["folder"], "kind": rule["kind"],
                                                             "lang": rule["lang"]}
        why = "remembered"
    if target is None and top:
        found = next((s for s in same if s["folder"] == top), None)
        if found:
            target, why = {"series_id": found["id"]}, "folder"
    if target is None:
        for s in same + [s for s in series if s not in same]:
            aliases = [a for a in (alias_tokens(n) for n in names_of(s)) if a]
            if aliases and (match_series(path.stem, aliases)[0]
                            or (deposited and top and alias_tokens(top.split("/")[-1]) in aliases)):
                found, target, why = s, {"series_id": s["id"]}, "name"
                break
    if target is None and top and (deposited or not release_like(top.split("/")[-1])):
        target, why = {"folder": top, "kind": sh["kind"], "lang": sh["lang"]}, "folder"
    title = (found or {}).get("title") or (target or {}).get("folder") or title_guess(path.stem)
    names = names_of(found) if found else [n for n in [(target or {}).get("folder"), title] if n]
    volume, special = (1, False) if is_books(sh["kind"]) else volume_guess(path.stem, names)
    kind = (found or {}).get("kind") or (target or {}).get("kind") or sh["kind"]
    if kind in GUESSERS:  # hook: a kind with its own issue numbers reads them its way (magazines, 2.6.0)
        volume, mine = GUESSERS[kind](path.stem, found, title, sh, series)
        special = False
        if mine and not found:
            found, target, why, title = mine, {"series_id": mine["id"]}, "name", mine["title"] or title
    variant = "Standard"
    if found:
        aliases = [a for a in (alias_tokens(n) for n in names_of(found)) if a]
        variant = match_series(path.stem, aliases)[1] if aliases else variant
    else:
        variant = next((VARIANTS[t] for t in tokens(path.stem) if t in VARIANTS), variant)
    return {"target": target, "volume": volume, "special": special, "replace": False, "why": why,
            "title": title, "variant": variant, "lang_hint": lang_hint(path.name)}


# ---------- Planning: where each file goes ----------

class Target(BaseModel):
    series_id: int | None = None
    anilist_id: int | None = None
    title: str = Field(default="", max_length=200)
    folder: str = Field(default="", max_length=200)
    kind: str = Field(default="", max_length=10)
    lang: str = Field(default="", max_length=5)


class Choice(BaseModel):
    root: str = Field(max_length=20)
    path: str = Field(max_length=1000)
    target: Target | None = None
    volume: int | None = Field(default=None, ge=0, le=99_999_999)  # a magazine issue may be dated: 202603, 20261217
    special: bool = False
    replace: bool = False


async def resolve_target(t: Target, sh, cache) -> dict:
    """{kind, lang, folder, title, series_id, ref, card} of a choice's series."""
    m = core()
    key = (t.series_id, t.anilist_id, t.folder, t.kind, t.lang)
    if key in cache:
        return cache[key]
    if t.series_id:
        s = monitor.one_series(t.series_id)
        folder = s["folder"]
        if not folder:
            try:
                folder = (await monitor.metadata(s))[2]
            except (httpx.HTTPError, KeyError, ValueError):
                folder = m.svc.folder_name({"id": s["ref"], "english": s["title"] or s["ref"]}, [])
        out = {"kind": s["kind"], "lang": s["lang"], "folder": clean_folder(folder, 3 if is_books(s["kind"]) else 1),
               "title": s["title"] or folder,
               "series_id": s["id"], "ref": s["ref"], "card": None}
    elif t.anilist_id:
        lang = t.lang if t.lang in LANGS else sh["lang"]
        rows = monitor.series_rows("WHERE kind = 'manga' AND ref = ? AND lang = ?", (str(t.anilist_id), lang))
        if rows and rows[0]["folder"]:
            s = rows[0]
            out = {"kind": "manga", "lang": lang, "folder": s["folder"], "title": s["title"] or s["folder"],
                   "series_id": s["id"], "ref": s["ref"], "card": None}
        else:
            try:
                card = await m.svc.series_card(t.anilist_id)
            except httpx.HTTPError as exc:
                raise m.ServiceDown("anilist_down", exc) from exc
            fr, _ = await m.svc.french_titles(card)  # its folder depends on it: no import on a guess
            folder = m.svc.folder_name(card, fr if lang == "fr" else [])
            title = fr[0] if fr and lang == "fr" else card.get("title") or folder
            out = {"kind": "manga", "lang": lang, "folder": clean_folder(folder), "title": title,
                   "series_id": rows[0]["id"] if rows else None, "ref": str(t.anilist_id), "card": card}
    else:
        kind = t.kind if t.kind in kinds.enabled() else sh["kind"]
        lang = t.lang if t.lang in LANGS else sh["lang"]
        folder = clean_folder(t.folder, 3 if is_books(kind) else 1)
        rows = monitor.series_rows("WHERE kind = ? AND lang = ? AND folder = ?", (kind, lang, folder))
        out = {"kind": kind, "lang": lang, "folder": folder, "title": rows[0]["title"] if rows else folder,
               "series_id": rows[0]["id"] if rows else None, "ref": rows[0]["ref"] if rows else None, "card": None}
    cache[key] = out
    return out


def folder_files(folder_dir: Path) -> list[str]:
    return files_under(folder_dir)


def replaced_by(choice, owned, folder_dir, leaving) -> list[str]:
    """The files a choice replaces: those of its volume, less the ones the batch itself moves to another name."""
    return [f for f in owned if folder_dir / f not in leaving] if choice.replace else owned


def sp_numbers(folder: str, names) -> set:
    rx = re.compile(re.escape(folder) + r" SP(\d{2,3})(?:\+\d+)?$")
    return {int(mt.group(1)) for n in names if "/" not in n and (mt := rx.match(PurePosixPath(n).stem))}


PLANNERS: dict = {}  # kind -> fn(plan, choice, src, target, shelf, files, taken_here, held), set by magazines.py


async def plan(choices, held, busy) -> list[dict]:
    """One plan per choice, in order, made for the batch as a whole: a file that leaves its name to another one of the
    batch (T01 to T02 to T03, or two volumes swapped) is moved, not replaced. One that turns out to stay is not leaving:
    the plan is made again without it."""
    cache, files_cache = {}, {}
    leaving = {inside(shelf_of(c.root), c.path) for c in choices} if any(c.replace for c in choices) else set()
    while True:
        out = await plan_once(choices, held, busy, leaving, cache, files_cache)
        staying = {inside(shelf_of(p["root"]), p["path"]) for p in out if p["blocked"] or p["clean"]} & leaving
        if not staying:
            return out
        leaving -= staying


async def plan_once(choices, held, busy, leaving, cache, files_cache) -> list[dict]:
    """The names given inside the batch count as taken, as in tidy.plan_folder."""
    given, out, classed = {}, [], {}
    for c in choices:
        src_sh = shelf_of(c.root)
        src = inside(src_sh, c.path)
        file = plain(src) if is_deposited(c.path) else src
        p = {"root": c.root, "path": c.path, "name": file.name, "to": None, "target_root": None, "folder": None,
             "title": None, "volume": None, "special": False, "replace": False, "warnings": [], "owned": [],
             "blocked": None, "clean": False, "torrent": src in held}
        out.append(p)
        if not src.is_file() or file.suffix.lower() not in files_of(src_sh) | ARCHIVES:
            p["blocked"] = "not_book"
            continue
        if src in busy or src.name.lower().endswith(tidy.PARTIAL):
            p["blocked"] = "busy"
            continue
        if c.target is None:
            p["blocked"] = "no_series"
            continue
        try:
            t = await resolve_target(c.target, src_sh, cache)
        except HTTPException as exc:
            p["blocked"] = "no_series" if exc.status_code == 404 else "bad_folder" if exc.status_code == 400 else "anilist_down"
            continue
        sh = core().shelf(t["kind"], t["lang"])
        folder, ext = t["folder"], file.suffix.lower()
        folder_dir = sh["local"] / folder
        if (root_id(sh), folder) not in files_cache:
            files_cache[(root_id(sh), folder)] = await asyncio.to_thread(folder_files, folder_dir)
        files = files_cache[(root_id(sh), folder)]
        taken_here = given.setdefault((root_id(sh), folder), set())
        p.update(target_root=root_id(sh), folder=folder, title=t["title"], series_id=t["series_id"])
        if root_id(sh) != c.root:
            p["warnings"].append("other_shelf")
        if ext not in (BOOK_FILES if is_books(t["kind"]) else ARCHIVES):  # an azw3 into a manga folder, a cbz to books
            p["blocked"] = "not_book"
            continue
        if is_books(t["kind"]):  # one file per work, named after its folder; a second one gets '+2'
            here = src.relative_to(folder_dir).as_posix() if folder_dir in src.parents else None
            owned = sorted(f for f in files if "/" not in f and book_tidy.is_book(f) and f != here)
            p.update(volume=1, special=False, owned=replaced_by(c, owned, folder_dir, leaving))
            if c.replace:
                p["replace"] = bool(p["owned"])
            elif owned:
                p["warnings"].append("owned")
            name = f"{folder.split('/')[-1]}{ext}"
            taken = (set(files) - (set(owned) if c.replace else set())) | taken_here
            stem = name[: -len(ext)]
            for n in range(1, 1000):
                target = name if n == 1 else f"{stem}+{n}{ext}"
                if target == here:
                    p["clean"] = True
                    break
                if target not in taken:
                    break
            if n > 1:
                p["warnings"].append("duplicate")
            taken_here.add(target)
            p["to"] = f"{folder}/{target}"
            hit = held.get(src)
            if hit and not p["clean"]:
                try:
                    (sh["local"] / folder / target).relative_to(hit[2])
                except ValueError:
                    p["blocked"] = "torrent_elsewhere"
            continue
        if t["kind"] in PLANNERS:  # hook: a kind with its own file names (magazines, 2.6.0)
            PLANNERS[t["kind"]](p, c, src, t, sh, files, taken_here, held)
            p["owned"] = replaced_by(c, p["owned"], folder_dir, leaving)
            p["replace"] = p["replace"] and bool(p["owned"])
            continue
        volume, special = c.volume or None, c.special
        if not volume and not special:
            volume, special = volume_guess(file.stem, [folder, t["title"]])
        if not volume and not special:
            p["blocked"] = "no_volume"
            continue
        p.update(volume=volume, special=special)
        here = src.relative_to(folder_dir).as_posix() if folder_dir in src.parents else None
        if (root_id(sh), folder) not in classed:
            classed[(root_id(sh), folder)] = {f: tidy.classify(PurePosixPath(f).stem, folder) for f in files
                                              if PurePosixPath(f).suffix.lower() in ARCHIVES and not hidden(f)}
        classified, owned = classed[(root_id(sh), folder)], []
        if special:
            mine = sp_numbers(folder, [here]) if here else set()  # already a numbered special here: it keeps it
            used = sp_numbers(folder, files) | sp_numbers(folder, taken_here)
            number = next(iter(mine)) if mine else next(n for n in range(1, 1000) if n not in used)
            name = f"{folder} SP{number:02d}{ext}"
        else:
            width = 3 if volume >= 100 or any(k and k[1] and k[1] >= 100 for k in classified.values()) else 2
            name = volume_name(folder, volume, ext, width)
            owned = sorted(f for f, k in classified.items() if k == ("T", volume) and f != here)
            p["owned"] = replaced_by(c, owned, folder_dir, leaving)
            if c.replace:
                p["replace"] = bool(p["owned"])
            elif owned:
                p["warnings"].append("owned")
        freed = set(owned) if c.replace else set()
        taken = (set(files) - freed) | taken_here
        stem = name[: -len(ext)]
        for n in range(1, 1000):
            target = name if n == 1 else f"{stem}+{n}{ext}"
            if target == here:
                p["clean"] = True
                break
            if target not in taken:
                break
        if n > 1:
            p["warnings"].append("duplicate")
        taken_here.add(target)
        p["to"] = f"{folder}/{target}"
        dst = sh["local"] / folder / target
        hit = held.get(src)
        if hit and not p["clean"]:
            try:
                dst.relative_to(hit[2])
            except ValueError:
                p["blocked"] = "torrent_elsewhere"
    return out


# ---------- Listing ----------

async def torrent_state():
    """(held, busy, qBittorrent reachable)."""
    try:
        held, busy = await tidy.torrent_files()
        return held, busy, True
    except httpx.HTTPError:
        return {}, set(), False


def pending(held) -> list[tuple]:
    """(shelf, path, source) of every book tidy cannot place: unmapped files of the series folders (from a download
    when a torrent holds them) and books lying loose at the root of a shelf."""
    out, titles = [], tidy.other_titles()
    for sh in core().shelves():
        root = sh["local"]
        if not root.is_dir():
            continue
        if is_books(sh["kind"]):
            out += pending_books(sh, held)
            continue
        for entry in sorted(root.iterdir()):
            if hidden(entry.name):
                continue
            if entry.is_file() and entry.suffix.lower() in ARCHIVES:
                out.append((sh, entry.name, "loose"))
            elif entry.is_dir():
                files = files_under(entry)
                names = titles.get((sh["kind"], sh["lang"], entry.name), ())
                for rel in tidy.plan_folder(entry.name, files, names=names)["unmapped"]:
                    out.append((sh, f"{entry.name}/{rel}", "download" if entry / rel in held else "unmapped"))
            if len(out) >= MAX_ITEMS:
                return out
    return out


def book_folders(sh) -> list[str]:
    import books
    return [f for f in books.work_folders(sh["local"]) if not hidden(f)]


def pending_books(sh, held) -> list[tuple]:
    """A books shelf: book files lying at its root or in an author's folder, and what book_tidy leaves unmapped."""
    root, out = sh["local"], []
    for p in sorted(root.iterdir()):
        if p.suffix.lower() in BOOK_FILES and not hidden(p.name) and p.is_file():
            out.append((sh, p.name, "loose"))
        elif p.is_dir() and not hidden(p.name):
            out += [(sh, f"{p.name}/{f.name}", "loose") for f in sorted(p.iterdir())
                    if f.suffix.lower() in BOOK_FILES and not hidden(f.name) and f.is_file()]
    for folder in book_folders(sh):
        work = root / folder
        files = files_under(work)
        for rel in book_tidy.plan_book(folder, files)["unmapped"]:
            out.append((sh, f"{folder}/{rel}", "download" if work / rel in held else "unmapped"))
    return out[:MAX_ITEMS]


def browse(sh, rel) -> tuple[list, list]:
    """Sub-folders of a folder, and every book under it (as many as MAX_ITEMS); at the shelf root only the books
    lying directly in it, not the whole library."""
    folder = inside(sh, rel)
    if not folder.is_dir():
        raise HTTPException(404, tr("path_refused"))
    dirs = sorted(d.name for d in folder.iterdir() if d.is_dir() and not d.name.startswith("."))
    books = []
    for p in sorted(folder.rglob("*") if folder != sh["local"] else folder.iterdir()):
        if p.suffix.lower() in files_of(sh) and not hidden(p.relative_to(folder)) and p.is_file():
            books.append(p.relative_to(sh["local"]).as_posix())
            if len(books) >= MAX_ITEMS:
                break
    return dirs, books


def series_brief(s) -> dict:
    return {"id": s["id"], "title": s["title"] or s["ref"], "kind": s["kind"], "lang": s["lang"], "folder": s["folder"],
            "cover": monitor.cover_of(s), "ref": s["ref"]}


async def described(found, guesses, held, busy) -> list[dict]:
    """The files found, each with its guess and the plan that guess gives."""
    choices = [Choice(root=root_id(sh), path=rel, target=Target(**g["target"]) if g["target"] else None,
                      volume=g["volume"], special=g["special"]) for (sh, rel, _), g in zip(found, guesses)]
    items = []
    for (sh, rel, source), g, p in zip(found, guesses, await plan(choices, held, busy)):
        full = sh["local"] / rel
        items.append({"root": root_id(sh), "path": rel, "name": p["name"], "source": source,
                      "size": full.stat().st_size if full.is_file() else 0, "torrent": full in held,
                      "guess": g, "plan": p})
    return items


@router.get("/api/admin/manual-import")
async def listing(root: str = "", path: str = ""):
    """Books waiting for a decision (no root given) or every book of one folder, each with Lire's guess and the
    plan that guess gives. Nothing moves."""
    m = core()
    held, busy, qbit = await torrent_state()

    def look():  # a big library takes seconds to walk: never on the event loop, the whole app would wait
        if root:
            sh = shelf_of(root)
            dirs, books = browse(sh, path)
            found = [(sh, rel, "browse") for rel in books]
        else:
            dirs, found = [], pending(held)
        found = [f for f in found if reachable(f[0], f[1])]
        series, known, works = monitor.series_rows(), rules(), {}
        for sh in {root_id(sh): sh for sh, _, _ in found}.values():
            works[root_id(sh)] = book_folders(sh) if is_books(sh["kind"]) else None
        return dirs, found, [guess(sh, rel, series, known, works=works[root_id(sh)]) for sh, rel, _ in found]
    dirs, found, guesses = await asyncio.to_thread(look)
    items = await described(found, guesses, held, busy)
    if not root:  # files sent from the browser that still wait: nothing named them, or they are owned already
        import uploads
        items = [*(await uploads.waiting())["items"], *items]
    shelves = [{"id": root_id(sh), "kind": sh["kind"], "lang": sh["lang"], "library": sh["library"],
                "exists": sh["local"].is_dir()} for sh in m.shelves()]
    return {"qbit": qbit, "running": tidy.state["running"], "root": root, "path": path.strip("/"), "dirs": dirs,
            "items": items, "shelves": shelves, "truncated": len(found) >= MAX_ITEMS}


@router.get("/api/admin/manual-import/series")
async def find_series(q: str = ""):
    """Series Lire knows whose title, names or folder hold the words typed."""
    words = tokens(q)
    out = []
    for s in monitor.series_rows("ORDER BY title COLLATE NOCASE"):
        text = " ".join(tokens(" ".join(names_of(s) + [s["ref"] or ""])))
        if all(w in text for w in words):
            out.append(series_brief(s))
        if len(out) >= 30:
            break
    return {"series": out}


class Batch(BaseModel):
    items: list[Choice] = Field(max_length=MAX_ITEMS)
    remember: bool = True


@router.post("/api/admin/manual-import/plan")
async def preview(body: Batch):
    """The plan of the choices as the admin edits them: target names, warnings, what blocks. Nothing moves."""
    held, busy, _ = await torrent_state()
    return {"items": await plan(body.items, held, busy)}


# ---------- Applying ----------

def remember(choice: Choice, p, t):
    """The series chosen for this name, for the next file named the same way."""
    keys = {release_key(p["name"])}
    parent = PurePosixPath(choice.path).parent
    if len(parent.parts) > 1:  # a release folder inside a series folder names the release too
        keys.add(release_key(parent.name))
    anilist = kinds.get(t["kind"]).source == kinds.ANILIST and str(t["ref"] or "").isdigit()
    rows = [(k, t["kind"], t["lang"], t["series_id"], int(t["ref"]) if anilist else None, t["folder"], t["title"],
             time.time()) for k in keys if k]
    with core().db() as con:
        con.executemany("INSERT OR REPLACE INTO import_rules (key, kind, lang, series_id, anilist_id, folder, title, "
                        "created_at) VALUES (?,?,?,?,?,?,?,?)", rows)


def known_series(t, user_id):
    """The series row of a target: created (unmonitored) for a series picked on AniList, folder filled in."""
    with core().db() as con:
        if t["series_id"]:
            con.execute("UPDATE series_monitor SET folder = ? WHERE id = ? AND folder IS NULL", (t["folder"], t["series_id"]))
            return t["series_id"]
        if t["ref"] and t["card"] is not None:
            card = t["card"]
            return con.execute("INSERT OR IGNORE INTO series_monitor (kind, ref, lang, title, cover, query, monitored, "
                               "folder, user_id, added_at) VALUES ('manga',?,?,?,?,?,0,?,?,?)",
                               (t["ref"], t["lang"], t["title"], card.get("cover"), t["title"], t["folder"], user_id,
                                time.time())).lastrowid
    return None


def prune_dirs(path: Path, root: Path):
    """Remove the folders a move left empty, up to the shelf root (never the root itself)."""
    for d in path.parents:
        if d == root or root not in d.parents:
            return
        try:
            d.rmdir()  # only an empty folder goes
        except OSError:
            return


async def scan(sh, folder):
    m = core()
    for rd in readers.configured() or [readers.index()]:
        try:
            if (sh["local"] / folder).is_dir():
                await rd.scan_folder(f"{rd.root(sh)}/{folder}")
            else:
                await rd.scan_library(rd.lib_name(sh))
        except httpx.HTTPError as exc:
            m.log.warning("manual import %s: %s scan: %s", folder, rd.name, exc)


async def shift(src: Path, dst: Path, held) -> str | None:
    """One file from one place to another, through its download client when one holds it."""
    base = Path(os.path.commonpath([src.parent, dst.parent]))
    return await tidy.move(base, {"from": src.relative_to(base).as_posix(), "to": dst.relative_to(base).as_posix()}, held)


async def undo(steps, held):
    """Put back what a stopped replacement moved, the last step first."""
    for src, dst in reversed(steps):
        if why := await shift(dst, src, held):
            core().log.error("manual import: %s could not go back to %s (%s)", dst, src, why)
    steps.clear()


def waiting_name(dst: Path) -> Path:
    """A free name beside a taken one ('x+2.cbz'): a file that has to wait for its name stays a book of its folder."""
    return next(p for n in range(2, 1000) if not os.path.lexists(p := dst.with_name(f"{dst.stem}+{n}{dst.suffix}")))


async def place(src: Path, dst: Path, owned, held, filed) -> tuple[str | None, list]:
    """File one book: (None when done, else why not; the steps made). The files it replaces are set aside once it lies
    beside them, and are back under their names if anything fails. `filed`: what this batch filed, never set aside."""
    steps = []
    try:
        old = [p for p in owned if p not in filed and os.path.lexists(p)]
        if os.path.lexists(dst) and dst not in old:
            return "exists", steps
        first = waiting_name(dst) if dst in old else dst
        if why := await shift(src, first, held):
            return why, steps
        steps.append((src, first))
        for path in old:
            aside = await tidy.set_aside(path, held)
            if aside is None:
                await undo(steps, held)
                return "replace_failed", steps
            steps.append((path, aside))
        if first != dst:
            if why := await shift(first, dst, held):
                await undo(steps, held)
                return why, steps
            steps.append((first, dst))
        return None, steps
    except BaseException:
        await undo(steps, held)
        raise


async def file_batch(todo, held) -> tuple[list, int]:
    """Every (source, destination, files replaced) of a batch, each once the file in its way has left: a chain
    (T01 to T02 to T03) is filed from its end; in a ring (two volumes swapped) one file waits beside its name, and all
    go back if one cannot move. Returns why each was not filed (None when it was) and how many files were replaced."""
    reasons, filed, replaced, at = [None] * len(todo), set(), 0, {}
    for i, (src, _, _) in enumerate(todo):
        at.setdefault(src, i)

    async def one(i, src=None):
        nonlocal replaced
        source, dst, owned = todo[i]
        why, steps = await place(src or source, dst, owned, held, filed)
        reasons[i] = why
        if not why:
            filed.add(dst)
            replaced += sum(1 for _, new in steps if new.name.endswith(tidy.REPLACED))
        return steps
    seen = set()
    for i in range(len(todo)):
        chain = []
        while i is not None and i not in seen:
            seen.add(i)
            chain.append(i)
            i = at.get(todo[i][1])
        if not chain or i != chain[0]:
            for j in reversed(chain):
                await one(j)
            continue
        src, dst, _ = todo[chain[0]]
        beside, steps = waiting_name(dst), []
        try:
            if why := await shift(src, beside, held):
                for j in chain:
                    reasons[j] = why
                continue
            steps.append((src, beside))
            for j in [*reversed(chain[1:]), chain[0]]:
                steps += await one(j, beside if j == chain[0] else None)
                if reasons[j]:
                    why = reasons[j]
                    break
        except BaseException:
            await undo(steps, held)
            raise
        if why:
            replaced -= sum(1 for _, new in steps if new.name.endswith(tidy.REPLACED))
            await undo(steps, held)
            for j in chain:
                reasons[j] = why
                filed.discard(todo[j][1])
    return reasons, replaced


async def run(choices, plans, held, user, keep_rules):
    """Apply the plans: progress saved first, then the files of the whole batch, then each series folder is announced."""
    m = core()
    report = {"moved": 0, "replaced": 0, "skipped": [], "folders": []}
    groups: dict[tuple, list] = {}
    for c, p in zip(choices, plans):
        if p["blocked"]:
            report["skipped"].append({"path": p["path"], "reason": p["blocked"]})
        elif p["clean"]:
            report["skipped"].append({"path": p["path"], "reason": "clean"})
        else:
            groups.setdefault((p["target_root"], p["folder"]), []).append((c, p))
    cache, sources = {}, {}
    for (troot, folder), todo in list(groups.items()):
        sources[(troot, folder)] = {(c.root, PurePosixPath(c.path).parts[0]) for c, _ in todo
                                    if len(PurePosixPath(c.path).parts) > 1 and not is_deposited(c.path)}
        try:  # progress of the series these files go to, and of the series folders they leave
            await tidy.snapshot(shelf_of(troot), folder,
                                [{"from": p["name"], "to": PurePosixPath(p["to"]).name} for _, p in todo])
            for sroot, sfolder in sources[(troot, folder)] - {(troot, folder)}:
                await tidy.snapshot(shelf_of(sroot), sfolder)
        except httpx.HTTPError as exc:  # without a snapshot a merge could lose progress: leave these alone
            m.log.warning("manual import %s: no progress snapshot (%s)", folder, exc)
            report["skipped"] += [{"path": p["path"], "reason": "no_snapshot"} for _, p in todo]
            del groups[(troot, folder)]
    batch = [(key, c, p) for key, todo in groups.items() for c, p in todo]
    moves = []
    for (troot, folder), c, p in batch:
        shelf = shelf_of(troot)["local"]
        moves.append((inside(shelf_of(c.root), c.path), shelf / p["to"],
                      [shelf / folder / old for old in p["owned"]] if p["replace"] else []))
    reasons, report["replaced"] = await file_batch(moves, held)
    filed = {}
    for (key, c, p), (src, _, _), why in zip(batch, moves, reasons):
        if why:
            report["skipped"].append({"path": p["path"], "reason": why})
            continue
        prune_dirs(src, shelf_of(c.root)["local"])
        filed.setdefault(key, []).append((c, p))
        m.log.info("manual import by %s: %s -> %s", user["username"], c.path, p["to"])
    for (troot, folder), done in filed.items():
        sh = shelf_of(troot)
        replaced = len({old for _, p in done if p["replace"] for old in p["owned"]})
        t = await resolve_target(done[0][0].target, sh, cache)
        sid = known_series(t, user["id"])
        if keep_rules:
            for c, p in done:
                remember(c, p, {**t, "series_id": sid or t["series_id"]})
        volumes = {p["volume"] for _, p in done if p["volume"]}
        specials = sum(1 for _, p in done if p["special"])
        events.emit("imported", series=t["title"], volumes=fmt_volumes(volumes) if volumes else None,
                    release=done[0][1]["name"] if len(done) == 1 else None, kind=t["kind"], lang=t["lang"],
                    ref=t["ref"], user_id=user["id"], manual=True, specials=specials, replaced=replaced,
                    files=[[c.path, p["to"]] for c, p in done][:50])
        try:  # the first file of a shelf (a language, the books): its library may not exist yet
            await m.ensure_library(sh)
        except httpx.HTTPError as exc:
            m.log.warning("manual import %s: library: %s", folder, exc)
        await scan(sh, folder)
        for sroot, sfolder in sources[(troot, folder)] - {(troot, folder)}:
            await scan(shelf_of(sroot), sfolder)
        monitor.refresh_soon(t["kind"], t["lang"], folder)
        report["moved"] += len(done)
        report["folders"].append({"root": troot, "folder": folder, "title": t["title"], "moved": len(done)})
    return report


@router.post("/api/admin/manual-import")
async def apply(body: Batch, request: Request):
    """Import the files as chosen. The plan is made again here: the browser's target names are never trusted."""
    if tidy.state["running"]:
        raise HTTPException(409, tr("tidy_running"))
    if len(body.items) > MAX_APPLY:
        raise HTTPException(400, tr("mi_too_many", n=MAX_APPLY))

    async def job():  # planned once nothing else moves files
        held, busy, qbit = await torrent_state()
        sent = all(is_deposited(c.path) and not c.replace for c in body.items)  # no torrent holds a file sent here
        if not qbit and not sent:  # without the torrent list a file a torrent holds would move behind qBittorrent's back
            raise HTTPException(503, tr("mi_qbit_down"))
        plans = await plan(body.items, held, busy)
        return await run(body.items, plans, held, request.state.user, body.remember)
    return await tidy.guarded(job())
