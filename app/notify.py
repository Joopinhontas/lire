"""In-app notifications: a small inbox per account, nothing leaves Lire (no push, no mail).

Events are written by the code that knows about them (scanner, follows, requests, watchdog) through `notify()` and
`notify_admins()`; the page polls the unread count. Rows older than KEEP_DAYS are pruned when new ones arrive."""
import time

from fastapi import APIRouter, HTTPException, Request

router = APIRouter()
KEEP_DAYS = 90
PAGE = 20


def core():
    import main
    return main


def notify(user_id, kind: str, title: str, body: str = "", link: str = ""):
    """One notification for one account. `link` is an in-app route ('#/...') or empty."""
    if not user_id:
        return
    with core().db() as con:
        con.execute("DELETE FROM notifications WHERE created_at < ?", (time.time() - KEEP_DAYS * 86400,))
        con.execute("INSERT INTO notifications (user_id, kind, title, body, link, created_at) VALUES (?,?,?,?,?,?)",
                    (user_id, kind, title[:200], body[:400], link if link.startswith("#/") else "", time.time()))


def notify_admins(kind: str, title: str, body: str = "", link: str = ""):
    with core().db() as con:
        admins = [r[0] for r in con.execute("SELECT id FROM users WHERE role = 'admin'")]
    for uid in admins:
        notify(uid, kind, title, body, link)


def unread(user_id) -> int:
    with core().db() as con:
        return con.execute("SELECT COUNT(*) FROM notifications WHERE user_id = ? AND read_at IS NULL",
                           (user_id,)).fetchone()[0]


COLS = ("id", "kind", "title", "body", "link", "created_at", "read_at")


@router.get("/api/notifications")
async def list_notifications(request: Request, before: int = 0, limit: int = PAGE):
    """Newest first, `limit` at a time; `before` is the last id already shown."""
    uid, limit = request.state.user["id"], max(1, min(limit, 50))
    with core().db() as con:
        rows = con.execute(f"SELECT {', '.join(COLS)} FROM notifications WHERE user_id = ? AND (? = 0 OR id < ?) "
                           "ORDER BY id DESC LIMIT ?", (uid, before, before, limit + 1)).fetchall()
    return {"items": [dict(zip(COLS, r)) for r in rows[:limit]], "more": len(rows) > limit, "unread": unread(uid)}


@router.get("/api/notifications/unread")
async def unread_count(request: Request):
    return {"unread": unread(request.state.user["id"])}


@router.post("/api/notifications/{nid}/read")
async def mark_read(nid: int, request: Request):
    uid = request.state.user["id"]
    with core().db() as con:
        changed = con.execute("UPDATE notifications SET read_at = COALESCE(read_at, ?) WHERE id = ? AND user_id = ?",
                              (time.time(), nid, uid)).rowcount
    if not changed:
        raise HTTPException(404)
    return {"unread": unread(uid)}


@router.post("/api/notifications/read-all")
async def mark_all_read(request: Request):
    uid = request.state.user["id"]
    with core().db() as con:
        con.execute("UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL", (time.time(), uid))
    return {"unread": 0}
