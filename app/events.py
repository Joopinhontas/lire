"""Events: the one place where something that happened becomes history and notifications.

Every module calls `emit()` when a release is grabbed, imported, renamed, upgraded, fails, is set aside or removed,
and when a request is made, approved or refused. emit() writes the event to the history (Activity > History) and
puts a notification in the inbox of the readers it concerns; admins get it too when the caller asks and the event is
switched on in Settings > Notifications. `tell()` is the notification half alone, for news that is no history event
(a summary of what an automatic search grabbed, a new request). Both hand the event to connect.py too, which sends
it to the connections (Discord, ntfy, email...) that picked it, in the background.

Neither ever raises: the history and the bell must not break the action they describe."""
import json
import logging
import time

import connect
import notify
import settings as conf

log = logging.getLogger("lire")


def core():
    import main
    return main


def tell(kind: str, title: str, body: str = "", link: str = "", *, users=(), admins=False):
    """A notification of `kind` for `users` (ids; None is skipped) and, when asked and switched on, the admins."""
    try:
        ids = {uid for uid in users if uid}
        if admins and (f"connect.{kind}" not in conf.FIELDS or conf.get(f"connect.{kind}")):
            with core().db() as con:
                ids |= {row[0] for row in con.execute("SELECT id FROM users WHERE role = 'admin'")}
        for uid in sorted(ids):
            notify.notify(uid, kind, title or "", body or "", link)
    except Exception as exc:  # noqa: BLE001
        log.warning("notification %s: %r", kind, exc)
    connect.from_tell(kind, title, body, link, users, admins)


def emit(event: str, *, users=(), admins=False, link="", series=None, volumes=None, release=None, info_hash=None,
         user_id=None, kind=None, ref=None, lang=None, **details):
    """One event: a history row, then the notifications (title: the series, body: its volumes).
    Returns the history id, or None when it could not be written."""
    row_id = None
    try:
        row = {"at": time.time(), "event": event, "kind": kind, "ref": None if ref is None else str(ref), "lang": lang,
               "series": series, "volumes": volumes, "release": release,
               "info_hash": (info_hash or "").lower() or None, "user_id": user_id,
               "details": json.dumps(details) if details else None}
        with core().db() as con:
            row_id = con.execute(f"INSERT INTO history ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                                 tuple(row.values())).lastrowid
    except Exception as exc:  # noqa: BLE001
        log.warning("history %s: %r", event, exc)
    connect.publish(event, series=series, volumes=volumes, release=release, link=link, kind=kind, lang=lang,
                    **details)
    if users or admins:
        import kinds
        body = kinds.volumes_text(kind, volumes, ref, lang) if volumes else ""  # '#130' for a magazine
        tell(event, series or release or "", body, link, users=users, admins=admins)
    return row_id
