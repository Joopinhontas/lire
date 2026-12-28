"""The readers Lire drives: Kavita, Komga, or both at once on the same folders.

Both clients answer the same calls with the same shapes (services.Kavita, komga.Komga): library and series listing,
volumes with the reader's progress, reading position, scans, covers, accounts. Callers pick one here:

- `for_user(user)`: the reader a person reads in (their choice in the account menu, else the default of Settings);
- `for_kind(user, kind)`: the same for one kind: books can have a reader of their own (Settings > Media management).
  Every "open", resume point, progress, stat and year in review follows it;
- `by_id(user, series_id)`: the one of the two that gave this id;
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


def covers(root, path) -> bool:
    root, path = root.rstrip("/"), path.rstrip("/")
    return path == root or path.startswith(root + "/")


def holds(roots, folder) -> bool:
    """True when a library with these folders shows (some of) this one."""
    return any(covers(r, folder) or covers(folder, r) for r in roots if r)


def shelf_of(rd, folder):
    """The language shelf a folder, as this reader sees it, stands on; None when it is on none."""
    import main
    found = [sh for sh in main.shelves() if covers(rd.root(sh), folder)]
    return max(found, key=lambda sh: len(rd.root(sh)), default=None)


def misplaced(rd, sh) -> bool:
    """True when the library of this shelf, as last listed, stands on another folder than Settings say: Lire then
    cannot tell its files from their paths."""
    roots = [r for r in rd.roots.get(rd.lib_name(sh)) or [] if r]
    return bool(roots) and not holds(roots, rd.root(sh))


def named_otherwise(rd, sh):
    """(shelf, names) of the libraries that already show the folder of a shelf whose own library does not exist, None
    when there are none. The shelf is the default-language one for manga and comics: the others copy its library."""
    import main
    if kinds.get(sh["kind"]).library == kinds.TEMPLATE:
        sh = main.shelf(sh["kind"])
    if rd.lib_name(sh) in rd.roots:
        return None
    names = [name for name, roots in rd.roots.items() if any(covers(r, rd.root(sh)) for r in roots if r)]
    return (sh, names) if names else None


def library_problem(rd, sh, libraries):
    """(health code, params) when this reader shows nothing of what stands on a shelf, None when all is well.
    `libraries`: {name: folders} as the reader lists them."""
    name, root = rd.lib_name(sh), rd.root(sh)
    if name in libraries:
        roots = [r for r in libraries[name] if r]
        if roots and not holds(roots, root):
            return "library_root", {"library": name, "path": root, "found": ", ".join(roots)}
        return None
    if kinds.get(sh["kind"]).library != kinds.TEMPLATE:  # Lire makes it on first use
        return None
    near = {n: r for n, r in libraries.items() if holds(r, root)}
    if not near and not has_files(sh["local"]):  # nothing to show yet: made with the first download
        return None
    listed = ", ".join(f"{n} ({', '.join(r)})" for n, r in (near or libraries).items()) or "-"
    return "library_unnamed", {"library": name, "path": root, "found": listed}


def has_files(folder) -> bool:
    try:
        return any(not p.name.startswith((".", "@")) for p in folder.iterdir())
    except OSError:
        return False


def library_problems(rd, libraries) -> list:
    """library_problem of each kind, the default language first: the others follow from the same settings."""
    import main
    out = {}
    for sh in sorted(main.shelves(), key=lambda sh: sh["lang"] != main.DEFAULT_LANG):
        found = library_problem(rd, sh, libraries)
        if found and sh["kind"] not in out and (sh["lang"] == main.DEFAULT_LANG or found[0] == "library_root"):
            out[sh["kind"]] = found
    return list(out.values())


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


def for_kind(user, kind):
    """The reader this person opens a kind in. The one of Settings for books serves the people with an account there:
    the others keep reading everything in their own."""
    own = for_user(user)
    wanted = conf.get("media.book_reader") if kind == "book" and user else ""
    return get(wanted) if wanted in names() and key_of(user, get(wanted)) else own


def all_for(user):
    """[(reader, the enabled kinds this person reads there)], their own reader first."""
    own, found = for_user(user), {}
    for kind in kinds.enabled():
        found.setdefault(for_kind(user, kind).name, []).append(kind)
    return [(get(name), found[name]) for name in sorted(found, key=lambda name: name != own.name)]


def by_id(user, series_id):
    """The reader that gave a series id, among those this person reads in: Kavita counts, Komga draws 13 characters."""
    mine = [rd for rd, _ in all_for(user)]
    if len(mine) > 1:
        return svc.kavita if svc.kavita.valid_id(series_id) else komga_module.komga
    return mine[0]


def key_of(user, rd):
    """This person's key in a reader, None when their account there is not linked."""
    return user["reader_key"] if rd.name == user["reader"] else user.get(f"{rd.name}_key")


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
