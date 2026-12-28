"""Reading folders Lire did not fill: another program does, sometimes hours later, on a disk that may be read-only,
half readable or not mounted at all. Nothing here writes."""
import logging
import os
from pathlib import Path

import kinds

log = logging.getLogger("lire")
SYSTEM_DIRS = {"lost+found", "@eadir", "#recycle", "@recycle", "#snapshot", "$recycle.bin", "system volume information"}
MEDIA = {f".{x}" for k in kinds.KINDS.values() for x in k.formats} | {  # what tells a shelf that is there from an
    ".kepub", ".azw", ".kf8", ".zip", ".rar", ".7z", ".cbt", ".jpg", ".jpeg", ".png", ".webp"}  # empty mount point
_told: set[str] = set()  # unreadable folders already logged


def ignored(name) -> bool:
    """Hidden folders and files (downloads under way, macOS '._' files) and what a NAS keeps for itself."""
    return name.startswith(".") or name.lower() in SYSTEM_DIRS


def listing(folder) -> list[os.DirEntry]:
    """The entries of a folder, without the ignored ones; nothing for a folder Lire may not read (logged once)."""
    try:
        with os.scandir(folder) as found:
            entries = [e for e in found if not ignored(e.name)]
    except OSError as exc:
        if str(folder) not in _told and not isinstance(exc, FileNotFoundError):
            _told.add(str(folder))
            log.warning("folder %s skipped: %s", folder, exc.strerror or exc.__class__.__name__)
        return []
    _told.discard(str(folder))
    return entries


def is_dir(entry) -> bool:
    try:
        return entry.is_dir()
    except OSError:
        return False


def folders(folder) -> list[str]:
    """Names of the folders in a folder, links to folders included."""
    return sorted(e.name for e in listing(folder) if is_dir(e))


def walk(top, links=True):
    """Paths of the files under a folder, relative to it, as text. Links to folders are followed after the real folders,
    each real folder once: a loop ends, and a link to a folder already read adds nothing."""
    base = os.path.realpath(top)
    seen, real, linked = set(), [("", base)], []
    while real or linked:
        rel, at = real.pop() if real else linked.pop(linked.index(min(linked)))
        if at in seen:
            continue
        seen.add(at)
        for e in listing(at):
            path = f"{rel}/{e.name}" if rel else e.name
            try:
                if e.is_dir(follow_symlinks=False):
                    real.append((path, f"{at}/{e.name}"))
                elif e.is_dir():
                    to = os.path.realpath(e.path)
                    if links and not f"{base}/".startswith(to.rstrip("/") + "/"):  # never back up to what holds `top`
                        linked.append((path, to))
                elif e.is_file():
                    yield path
            except OSError:
                continue


def holds_media(top) -> bool:
    """True when a shelf holds one file a reader could open. Raises OSError when it is absent or unreadable."""
    os.scandir(top).close()
    return any(os.path.splitext(path)[1].lower() in MEDIA for path in walk(top))


def maybe_there(path, root) -> bool:
    """True when nobody can tell whether a file Lire knew is gone: its folder refuses, or the disk behind a link on the
    way to it is not mounted."""
    try:
        os.stat(path)
        return False
    except (FileNotFoundError, NotADirectoryError):
        above = [p for p in Path(path).parents if Path(root) in p.parents]
        return any(p.is_symlink() and not p.exists() for p in above)
    except OSError:
        return True
