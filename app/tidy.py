"""Library tidy: one folder per series, every volume directly in it under one clean name Kavita parses.

    One-Punch Man/One.Punch.Man.T26.cbz.FR-x/One.Punch.Man.T26.cbz.FR-x.cbz  ->  One-Punch Man/One-Punch Man T26.cbz

Names come from pack.volume_name (the Kavita regexes it relies on are cited there). On top of it:
- a special (guide, artbook...) becomes '<Series> SP01.<ext>': Kavita's SpecialMarkerRegex `SP\\d+` makes it a special,
  MangaSeriesRegex `(?<Series>.*)(\\b|_|-|\\s)(?:sp)\\d` gives the series, and BasicParser.Parse falls back to the
  series folder name (ParseFromFallbackFolders) for a special lying directly in it, so it stays in the same series;
- volume numbers take two digits, three once the series reaches volume 100;
- a second file for the same name is kept as '<name>+2.<ext>': no space after the number, so Kavita's chapter
  rules (which need a separator after a number) still see the same volume and no chapter.

Tidying runs in two ways, both through `run()`: on import for the series folder a download just landed in, when
Settings > Media management has renaming on (importer.py), and for the whole library when an admin applies the plan
they reviewed. It never starts on the whole library by itself.

Files a torrent holds move through qBittorrent (torrents/renameFile accepts a path outside the torrent's root folder
since 4.3 and removes the emptied folder), so seeding goes on; the others are renamed on disk. Nothing is ever deleted
or overwritten; only folders left empty by a move are removed (rmdir). Reading progress is saved per reader before
the move and put back once Kavita has rescanned (a renamed file keeps its chapter when its series and volume do not
change: ProcessSeries.UpdateChapters finds chapters by volume and range; series that merge lose it without this)."""
import asyncio
import errno
import json
import re
import shutil
import time
from pathlib import Path, PurePosixPath

import httpx
from fastapi import APIRouter, HTTPException, Request
from i18n import tr
from pack import ARCHIVES, volume_name, volume_of
from parse import EXTRAS, _strip_meta, alias_tokens, fold, parse_volumes, tokens
from pydantic import BaseModel, Field

import events
import kinds
import monitor
import settings as conf

router = APIRouter()
SPECIAL_WORDS = EXTRAS | {"hs", "special", "speciale", "speciaux"}
PARTIAL = (".!qb", ".part", ".parts")
RESTORE_TTL = 2 * 86400
REPLACED = ".replaced"  # suffix of a file an upgrade replaced: Kavita stops listing it, nothing is deleted
state = {"running": False, "last": None}


def core():
    import main
    return main


def registry():
    """readers.py, imported on use: the plan functions above stay importable without any service configured."""
    import readers
    return readers


# ---------- Plan (pure: file names in, moves out) ----------

def strip_series(stem: str, series: str) -> str:
    """The file name after the series name (so 'Kaiju No. 8' never reads as volume 8). The name is looked for
    anywhere, so a collection prefix ('100% Marvel - Punisher - 01 - Title') does not hide the volume number."""
    text = fold(_strip_meta(stem)).replace("#", " ")
    words = alias_tokens(series)
    name = r"[^a-z0-9]+".join(map(re.escape, words))
    match = re.search(r"(?<![a-z0-9])" + name + r"(?![a-z0-9])", text) if words else None
    return text[match.end():] if match else text


def classify(stem: str, series: str):
    """('T', volume) for one volume, ('SP', None) for a special, None for anything else (chapters, ranges...)."""
    rest = strip_series(stem, series)
    if re.fullmatch(r"[^a-z0-9]*sp\d{1,3}(?:\+\d+)?", rest):  # a special already named by Lire
        return "SP", None
    volume = volume_of(rest)
    if volume and volume >= 1:
        return "T", volume
    if not parse_volumes(rest)[0] and not parse_volumes(rest)[1] and set(tokens(rest)) & SPECIAL_WORDS:
        return "SP", None
    return None


def plan_folder(series: str, files, held=None) -> dict:
    """Moves that put every volume of one series folder directly in it under its clean name.

    `files` are every file of the folder, as paths relative to it; `held` maps those a torrent holds to its hash.
    Unchanged files are not listed; running the plan, then planning again, gives no move (idempotent)."""
    held = held or {}
    found, unmapped = [], []
    for rel in sorted(files):
        path = PurePosixPath(rel)
        if path.suffix.lower() not in ARCHIVES:
            continue
        kind = classify(path.stem, series)
        if kind is None:
            unmapped.append(rel)
        else:
            found.append((rel, kind[0], kind[1], path.suffix.lower()))
    width = 3 if any(v and v >= 100 for _, _, v, _ in found) else 2
    sp_re = re.compile(re.escape(series) + r" SP(\d{2,3})(?:\+\d+)?$")
    numbers = {}
    for rel, kind, _, _ in found:
        m = sp_re.match(PurePosixPath(rel).stem) if kind == "SP" and "/" not in rel else None
        if m:
            numbers[rel] = int(m.group(1))
    free = (n for n in range(1, 1000) if n not in numbers.values())
    for rel, kind, _, _ in found:
        if kind == "SP" and rel not in numbers:
            numbers[rel] = next(free)

    def base(item):
        rel, kind, volume, ext = item
        return volume_name(series, volume, ext, width) if kind == "T" else f"{series} SP{numbers[rel]:02d}{ext}"

    taken, given = set(files), set()
    moves, clean = [], 0
    for item in sorted(found, key=lambda it: (it[0] != base(it), it[0])):  # files already right keep their name
        name = base(item)
        stem, ext = name[: -len(item[3])], item[3]
        for n in range(1, 1000):
            target = name if n == 1 else f"{stem}+{n}{ext}"
            if target == item[0]:
                clean += 1
                break
            if target not in taken and target not in given:
                moves.append({"from": item[0], "to": target, "volume": item[2], "special": item[1] == "SP",
                              "duplicate": n > 1, "torrent": held.get(item[0])})
                break
        given.add(target)
    by_volume: dict[int, list] = {}
    for rel, kind, volume, _ in found:
        if kind == "T":
            by_volume.setdefault(volume, []).append(rel)
    moved = {m["from"] for m in moves}
    left = {str(PurePosixPath(f).parent) for f in files if f not in moved}
    dirs = sorted({str(p) for m in moves for p in PurePosixPath(m["from"]).parents if str(p) != "."}
                  - {str(p) for d in left for p in [PurePosixPath(d), *PurePosixPath(d).parents]},
                  key=lambda d: -d.count("/"))
    return {"folder": series, "moves": moves, "unmapped": unmapped, "clean": clean, "dirs": dirs,
            "duplicates": {v: rels for v, rels in sorted(by_volume.items()) if len(rels) > 1}}


# ---------- The library as it is ----------

def to_local(path):
    """Lire's path of a qBittorrent path on any shelf, or None."""
    path = (path or "").rstrip("/")
    for sh in core().shelves():
        root = sh["save"].rstrip("/")
        if path == root or path.startswith(root + "/"):
            return Path(str(sh["local"]) + path[len(root):])
    return None


async def torrent_files(only: Path | None = None):
    """{local file path: (hash, path inside the torrent, local save path)} and the paths still downloading."""
    m = core()
    held, busy = {}, set()
    for t in await m.svc.qbit.torrents():
        save = to_local(t.get("save_path"))
        if save is None or (only is not None and only != save and only not in save.parents and save not in only.parents):
            continue
        done = t.get("progress", 0) >= 1 and not str(t.get("state", "")).startswith(("moving", "checking"))
        for f in await m.svc.qbit.files(t["hash"]):
            path = save / f["name"]
            held[path] = (t["hash"], f["name"], save)
            if not done:
                busy.add(path)
    return held, busy


PLANNERS: dict = {}  # kind -> planner(sh, folder, files, held) for kinds named otherwise (magazines.tidy_plan)


def folder_plan(sh, folder: str, held, busy) -> dict:
    series_dir = sh["local"] / folder
    files = sorted(p.relative_to(series_dir).as_posix() for p in series_dir.rglob("*") if p.is_file())
    hashes = {rel: held[series_dir / rel][0] for rel in files if series_dir / rel in held}
    planner = PLANNERS.get(sh["kind"])
    if planner:  # a kind with its own file names (magazines, 2.6.0)
        plan = planner(sh, folder, files, hashes)
    elif kinds.get(sh["kind"]).folder == kinds.AUTHOR_TITLE:  # a book: one file per work (book_tidy.py)
        import book_tidy
        plan = book_tidy.plan_book(folder, files, hashes, book_tidy.formats_for(sh["kind"], sh["lang"], folder))
    else:
        plan = plan_folder(folder, files, hashes)
    plan.update(kind=sh["kind"], lang=sh["lang"], library=sh["library"],
                busy=any(series_dir / rel in busy or rel.lower().endswith(PARTIAL) for rel in files))
    return plan


async def library_plan():
    held, busy = await torrent_files()
    plans = []
    for sh in core().shelves():
        if sh["local"].is_dir():
            if kinds.get(sh["kind"]).folder == kinds.AUTHOR_TITLE:  # '<Author>/<Title>' work folders
                import books
                plans += [folder_plan(sh, f, held, busy) for f in books.work_folders(sh["local"])]
                continue
            for d in sorted(p for p in sh["local"].iterdir() if p.is_dir() and not p.name.startswith(".")):
                plans.append(folder_plan(sh, d.name, held, busy))
    return plans, held


# ---------- Apply ----------

def rename_on_disk(src: Path, dst: Path):
    """Rename a file no torrent holds. Across two mounts (a manual import to another language shelf) the file is
    copied under a '.part' name, put in place only if the name is still free, and the original removed last."""
    try:
        src.rename(dst)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        part = dst.with_name(dst.name + ".part")
        shutil.copy2(src, part)
        if dst.exists():
            part.unlink()
            raise FileExistsError(dst) from exc
        part.rename(dst)
        src.unlink()


async def move(series_dir: Path, mv, held) -> str | None:
    """One move; None when done, else why it was skipped. Never overwrites, never leaves `series_dir` (the series
    folder for tidy, the common folder of both ends for a manual import)."""
    m = core()
    src, dst = series_dir / mv["from"], series_dir / mv["to"]
    if not src.is_file():
        return "gone"
    if dst.exists():
        return "exists"
    hit = held.get(src)
    if hit is None:
        dst.parent.mkdir(parents=True, exist_ok=True)  # an audiobook's disc folder ('CD1/') lifted into its work
        rename_on_disk(src, dst)  # checked free just above
        return None
    info_hash, inside, save = hit
    try:
        target = dst.relative_to(save).as_posix()
    except ValueError:
        return "outside_torrent"
    try:
        await m.svc.qbit.rename_file(info_hash, inside, target)
    except (httpx.HTTPError, ValueError) as exc:
        m.log.warning("tidy: qbittorrent refused %s: %s", mv["from"], exc)
        return "refused"
    for _ in range(40):  # qBittorrent answers before the file has moved
        if dst.exists() and not src.exists():
            return None
        await asyncio.sleep(0.25)
    return "refused"


async def apply_plan(sh, plan, held) -> dict:
    series_dir = sh["local"] / plan["folder"]
    done, skipped = 0, []
    for mv in plan["moves"]:
        why = await move(series_dir, mv, held)
        if why:
            skipped.append({"from": mv["from"], "to": mv["to"], "reason": why})
        else:
            done += 1
    for d in plan["dirs"]:
        try:
            (series_dir / d).rmdir()  # only an empty folder goes
        except OSError:
            pass
    return {"folder": plan["folder"], "kind": sh["kind"], "lang": sh["lang"], "moved": done, "skipped": skipped}


# ---------- Reading progress across the move ----------

def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", fold(name or ""))


async def folder_series(sh, folder, rd=None):
    rd = rd or registry().index()
    lib = await rd.library(rd.lib_name(sh))
    if not lib:
        return None, []
    return lib, [s for s in await rd.recent_series(limit=2000, library_id=lib)
                 if f"{registry().folder_of(rd, sh, s)}/".startswith(f"{folder}/")]


def readers(rd=None):
    """(account id, key) of every account with a key in this reader (Kavita by default)."""
    m, column = core(), "komga_key" if rd is not None and rd.name == "komga" else "kavita_key"
    with m.db() as con:
        ids = [r[0] for r in con.execute("SELECT id FROM users")]
    return [(uid, u[column]) for uid in ids if (u := m.get_user_by_id(uid)) and u[column]]


def saved_key(rd, uid) -> str:
    """Key of one account's progress in the snapshot: the account id for Kavita (as before 2.5), 'komga:<id>'."""
    return f"komga:{uid}" if rd.name == "komga" else str(uid)


def from_saved_key(key: str):
    name, _, uid = key.rpartition(":")
    return registry().get(name or "kavita"), int(uid)


def chapter_key(v, ch, renames=None):
    """What identifies a chapter across a rename: its volume and chapter numbers, or, for specials and loose
    chapters (Kavita numbers them all alike), the name its file has once moved."""
    if 0 < (v.get("minNumber") or 0) < 100000:
        return f"{v.get('minNumber')}:{ch.get('minNumber')}"
    name = PurePosixPath(next((f.get("filePath") or "" for f in ch.get("files") or []), "")).name
    return f"f:{(renames or {}).get(name, name)}" if name else None


async def snapshot(sh, folder, moves=()) -> int:
    """Every person's progress in a series folder, in every reader (Kavita and Komga each keep their own), kept
    until the reader shows the series again. `moves` are the renames about to happen, so a special is found again
    under its new file name."""
    m = core()
    renames = {PurePosixPath(mv["from"]).name: PurePosixPath(mv["to"]).name for mv in moves}
    saved = {}
    for rd in registry().configured() or [registry().index()]:
        lib, series = await folder_series(sh, folder, rd)
        if lib and registry().misplaced(rd, sh):  # its series cannot be told from their paths: progress would be lost
            raise httpx.HTTPError(f"the {rd.label} library stands on another path than Settings say")
        for uid, key in readers(rd):
            for s in series:
                for v in await rd.volumes(s["id"], key):
                    for ch in v.get("chapters") or []:
                        if ch.get("pagesRead") and (ck := chapter_key(v, ch, renames)):
                            saved.setdefault(saved_key(rd, uid), {})[ck] = ch["pagesRead"]
    if saved:
        with m.db() as con:
            con.execute("INSERT INTO tidy_restore (kind, lang, folder, data, created_at) VALUES (?,?,?,?,?)",
                        (sh["kind"], sh["lang"], folder, json.dumps(saved), time.time()))
    return sum(len(v) for v in saved.values())


async def restore_pass():
    """Put saved progress back on the tidied series once each reader lists its volumes; a row ends when all is
    back."""
    m = core()
    with m.db() as con:
        rows = con.execute("SELECT id, kind, lang, folder, data, created_at FROM tidy_restore").fetchall()
    for rid, kind, lang, folder, data, created in rows:
        sh = m.shelf(kind, lang)
        saved, left, listed = json.loads(data), {}, {}
        for who, items in saved.items():
            rd, uid = from_saved_key(who)
            if rd.name not in listed:
                lib, series = await folder_series(sh, folder, rd) if rd.configured else (None, [])
                target = [s for s in series if norm(s["name"]) == norm(folder.split("/")[-1])] or (series if len(series) == 1 else [])
                listed[rd.name] = (lib, target, dict(readers(rd)))
            lib, target, keys = listed[rd.name]
            key = keys.get(uid)
            if not key or not target:
                if key:
                    left[who] = items
                continue
            s = target[0]
            found = {}
            for v in await rd.volumes(s["id"], key):
                for ch in v.get("chapters") or []:
                    # by file name too: a book Kavita filed as a loose chapter is a numbered volume once renamed
                    for ck in {chapter_key(v, ch), chapter_key({}, ch)} - {None}:
                        found.setdefault(ck, (v, ch))
            for ck, pages in items.items():
                if ck not in found:
                    left.setdefault(who, {})[ck] = pages
                    continue
                v, ch = found[ck]
                if (ch.get("pagesRead") or 0) < pages:
                    await rd.save_progress(key, s["id"], s.get("libraryId") or lib, v["id"], ch["id"], pages)
        with m.db() as con:
            if not left or time.time() - created > RESTORE_TTL:
                con.execute("DELETE FROM tidy_restore WHERE id = ?", (rid,))
                if left:
                    m.log.warning("tidy %s: progress of %d chapters not found again in the readers", folder,
                                  sum(len(v) for v in left.values()))
            else:
                con.execute("UPDATE tidy_restore SET data = ? WHERE id = ?", (json.dumps(left), rid))


# ---------- Runs ----------

async def run(plans, held, scan=True) -> dict:
    """Apply plans one series folder at a time: progress saved, files moved, the event recorded, and Kavita
    rescans the folder (unless the caller scans it itself: the import pipeline)."""
    m = core()
    report = {"at": time.time(), "folders": [], "moved": 0, "skipped": 0}
    for plan in plans:
        if plan["busy"] or not plan["moves"]:
            continue
        sh = m.shelf(plan["kind"], plan["lang"])
        try:
            await snapshot(sh, plan["folder"], plan["moves"])
        except httpx.HTTPError as exc:  # without a snapshot a merge could lose progress: leave this one alone
            m.log.warning("tidy %s: no progress snapshot (%s), skipped", plan["folder"], exc)
            continue
        res = await apply_plan(sh, plan, held)
        report["folders"].append(res)
        report["moved"] += res["moved"]
        report["skipped"] += len(res["skipped"])
        if res["moved"]:
            m.log.info("tidy %s: %d files renamed, %d skipped", plan["folder"], res["moved"], len(res["skipped"]))
            events.emit("renamed", series=plan["folder"], kind=plan["kind"], lang=plan["lang"], moved=res["moved"],
                        skipped=len(res["skipped"]))
            monitor.refresh_soon(plan["kind"], plan["lang"], plan["folder"])  # owned volumes read after the rescan
            if scan:
                for rd in registry().configured():
                    try:
                        await rd.scan_folder(f"{rd.root(sh)}/{plan['folder']}")
                    except httpx.HTTPError as exc:
                        m.log.warning("tidy %s: %s scan: %s", plan["folder"], rd.name, exc)
    state["last"] = report
    return report


async def tidy_folder(kind, lang, folder, scan=True):
    """One series folder, for the import pipeline. None when a run is already moving files."""
    m = core()
    sh = m.shelf(kind, lang)
    if not (sh["local"] / folder).is_dir() or state["running"]:
        return None
    held, busy = await torrent_files(sh["local"] / folder)
    return await guarded(run([folder_plan(sh, folder, held, busy)], held, scan))


async def set_aside(path: Path) -> bool:
    """Take a file out of Kavita's sight without deleting it: it gets the '.replaced' suffix, through qBittorrent
    when a torrent holds it (so it keeps seeding). True when it moved."""
    held, _ = await torrent_files(path.parent)
    return await move(path.parent, {"from": path.name, "to": path.name + REPLACED}, held) is None


async def guarded(job):
    state["running"] = True
    try:
        return await job
    finally:
        state["running"] = False


async def tidy_pass():
    """Supervised loop: reading progress waiting to be put back after a rename."""
    await restore_pass()


# ---------- Admin API ----------

def plan_view(p):
    return {k: p[k] for k in ("folder", "kind", "lang", "library", "busy", "clean", "unmapped", "dirs")} | {
        "moves": [{k: mv[k] for k in ("from", "to", "volume", "special", "duplicate")} | {"torrent": bool(mv["torrent"])}
                  for mv in p["moves"]],
        "duplicates": [{"volume": v, "files": f} for v, f in p["duplicates"].items()]}


@router.get("/api/admin/tidy")
async def tidy_plan():
    """Dry run: what tidying would do, series by series. Nothing moves."""
    plans, _ = await library_plan()
    with core().db() as con:
        restores = con.execute("SELECT COUNT(*) FROM tidy_restore").fetchone()[0]
    shown = [plan_view(p) for p in plans if p["moves"] or p["unmapped"] or p["duplicates"]]
    return {"auto": conf.get("media.rename"), "running": state["running"], "last": state["last"], "restores": restores,
            "series": len(plans), "plans": shown,
            "totals": {"moves": sum(len(p["moves"]) for p in plans),
                       "duplicates": sum(1 for p in plans for mv in p["moves"] if mv["duplicate"]),
                       "unmapped": sum(len(p["unmapped"]) for p in plans),
                       "busy": sum(1 for p in plans if p["busy"] and p["moves"])}}


class TidyRun(BaseModel):
    folders: list[str] = Field(default_factory=list, max_length=2000)


@router.post("/api/admin/tidy")
async def tidy_apply(body: TidyRun, request: Request):
    """Apply the plan (every series, or the folders listed) in the background; GET shows the report."""
    if state["running"]:
        raise HTTPException(409, tr("tidy_running"))
    plans, held = await library_plan()
    if body.folders:
        wanted = set(body.folders)
        plans = [p for p in plans if p["folder"] in wanted]
    state["running"] = True
    core().log.info("library tidy started by %s", request.state.user["username"])

    async def job():
        try:
            await run(plans, held)
        except Exception as exc:  # report it, never leave the flag up
            core().log.warning("tidy: %r", exc)
        finally:
            state["running"] = False

    asyncio.create_task(job())
    return {"started": True, "folders": sum(1 for p in plans if p["moves"] and not p["busy"])}
