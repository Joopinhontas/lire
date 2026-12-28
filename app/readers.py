"""The readers Lire drives: Kavita, Komga, or both at once on the same folders.

Both clients answer the same calls with the same shapes (services.Kavita, komga.Komga): library and series listing,
volumes with the reader's progress, reading position, scans, covers, accounts. Callers pick one here:

- `for_user(user)`: the reader a person reads in (their choice in the account menu, else the default of Settings);
  every "open", resume point, progress, stat and year in review follows it;
- `index()`: the reader whose listing says what Lire owns (monitored series, tidy, the downloads still being
  indexed). Kavita when it is configured, Komga otherwise: ownership is the same files either way;
- `configured()`: every reader, for what must reach all of them (scans, new language libraries, covers, twin
  accounts, progress kept across a tidy)."""
import re
from urllib.parse import quote

import kinds
import komga as komga_module
import services as svc
import settings as conf
import upstream

NAMES = ("kavita", "komga")
komga_module.komga.client.event_hooks = upstream.API_HOOKS


def get(name):
    return komga_module.komga if name == "komga" else svc.kavita


def folder_of(rd, sh, series) -> str:
    """Folder of a series inside its shelf: 'Berserk', or '<Author>/<Title>' for a book. Kavita's folderPath stops at
    the first folder of the library (the author's, shared by all their books); lowestFolderPath goes down to the
    files. Komga only has folderPath, always the exact one."""
    path = series.get("folderPath") or ""
    if kinds.get(sh["kind"]).depth > 1:
        path = series.get("lowestFolderPath") or path
    return path.removeprefix(rd.root(sh).rstrip("/") + "/").strip("/")


def configured():
    return [r for r in (svc.kavita, komga_module.komga) if r.configured]


def names():
    return [r.name for r in configured()]


def index():
    found = configured()
    return found[0] if found else svc.kavita


def default_name():
    """The reader of accounts that never chose: Settings > Media management, if that reader is set up."""
    wanted = conf.get("media.default_reader")
    return wanted if wanted in names() else index().name


def resolve(choice):
    return choice if choice in names() else default_name()


def for_user(user):
    return get(user["reader"]) if user else index()


def cover_url(s):
    """Lire's own cover URL for a series of either reader (the reader is part of the URL: ids can collide)."""
    extra = "&r=komga" if s.get("reader") == "komga" else ""
    return f"/api/cover/series?id={s['id']}&v={quote(s.get('coverImage') or 'none')}{extra}"


def volume_cover_url(v, reader):
    """Lire's own cover URL for one volume; its last change is its version."""
    extra = "&r=komga" if reader == "komga" else ""
    stamp = v.get("lastModifiedUtc") or v.get("lastModified") or v.get("createdUtc") or "1"
    return f"/api/cover/volume?id={v['id']}&v={quote(str(stamp))}{extra}"


def cover_reader(value):
    return komga_module.komga if value == "komga" else svc.kavita


def cover_file_prefix(reader):
    return "komga-" if reader.name == "komga" else ""


def safe_id(value):
    return bool(re.fullmatch(r"[A-Za-z0-9]{1,40}", str(value)))
