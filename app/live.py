"""Live search: a series page opens at once and fills in while the indexers answer.

A blocking load (main.load_series, still used by monitoring and every background job) waits for the slowest indexer
under every name of the series. Many indexers answer in a few hundred milliseconds; one that spaces its requests a few
seconds apart used to hold the whole page back. Here each indexer is asked on its own (services.prowlarr_stream) and
its releases join the page as they land.

One Job per series at a time: a second reader, a reload or a blocking load joins the search already running, so an
indexer is never asked twice. A page opened before keeps its previous releases until the new search ends (they stay
usable), and a failed refresh leaves them in place.

"Get everything" may be asked while the search runs (`want`): the best plan is picked once every indexer has answered,
through the same approval and grab path as a normal download, even when the reader has left the page.

A download of several ticked files goes the same way (`send`): reading their links may take minutes. Nothing of it is
kept across a restart."""
import asyncio
import logging
import time

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import events
import features
import kinds
import paper
from i18n import tr

log = logging.getLogger("lire")
router = APIRouter()
jobs: dict[object, "Job"] = {}
KEEP = 900  # seconds a finished job stays, for the page still reading it
WAIT = 20  # longest wait of one page request for news
SETTLE = 0.3  # answers landing close together make one update


def core():
    import main
    return main


class Job:
    """One running (or just finished) search. `entry` is what pages read; `rev` grows with everything they can see."""

    def __init__(self, key, entry):
        self.key, self.entry = key, entry
        self.rev = self.done = self.total = 0
        self.running, self.error, self.ended = True, "", 0.0
        self.why = ""  # the sentence that goes with `error`
        self.task = None
        self.news = asyncio.Event()
        self.wants: dict[tuple, asyncio.Task] = {}  # (user, language) -> its "get everything" or its download
        self.sending: dict[tuple, dict] = {}  # of those, the downloads: keys asked for, links read so far
        self.results: dict[tuple, dict] = {}

    def bump(self):
        self.rev += 1
        news, self.news = self.news, asyncio.Event()
        news.set()

    def state(self, who=None):
        sending = self.sending.get(who)
        return {"running": self.running, "done": self.done, "total": self.total, "rev": self.rev, "error": self.error,
                "why": self.why,
                "wanted": who in self.wants, "result": self.results.get(who),
                "sending": sending and {"done": sending["done"], "total": sending["total"]}}


def running(key):
    job = jobs.get(key)
    return job if job and job.running else None


def prune():
    now = time.time()
    for key in [k for k, j in jobs.items() if not j.running and not j.wants and now - j.ended > KEEP]:
        del jobs[key]


def start(entry, terms, analyse, categories=None, previous=None):
    """Search `terms` in the background into `entry` (a series entry without releases). `previous`: the entry shown
    until the search ends, when there is one."""
    prune()
    m, key = core(), kinds.get(entry["kind"]).cache_key(kinds.entry_ref(entry))
    job = Job(key, previous or entry)
    if old := jobs.get(key):  # what is still on its way stays on the page that reads the new search
        job.wants, job.sending = old.wants, old.sending
    if not previous:
        m.cache[key] = entry  # grabs from the page find their release while the search runs
    jobs[key] = job
    job.task = asyncio.create_task(fill(job, entry, terms, analyse, categories))
    return job


async def fill(job, entry, terms, analyse, categories):
    m, fresh = core(), job.entry is entry
    answered = failed = 0
    cut, last = False, None
    try:
        async for total, raws in m.svc.prowlarr_stream(terms, categories):
            job.total = total
            job.done += 1
            if isinstance(raws, Exception):
                failed, last = failed + 1, raws
                log.warning("live search: %s", raws.__class__.__name__)
            elif raws is not None:  # None: an indexer set aside, neither an answer nor a failure
                answered += 1
                cut |= getattr(raws, "cut", False)
                for raw in raws:
                    k = m.release_key(raw)
                    if k not in entry["by_key"]:
                        entry["by_key"][k] = analyse(raw)
                        entry["releases"].append(entry["by_key"][k])
            job.bump()
    except Exception as exc:  # noqa: BLE001  a bug here must show on the page, never leave it waiting
        log.warning("live search failed: %r", exc, exc_info=True)
        answered = 0
    entry.update(at=time.time(), partial=failed > 0, cut=cut)
    if answered:
        job.entry = m.cache[job.key] = entry
    else:
        job.error, job.why = "prowlarr_down", m.down_words("prowlarr_down", last)
        if fresh:
            m.cache.pop(job.key, None)
    job.running, job.ended = False, time.time()
    job.bump()


# ---------- What a page asks ----------

async def view(job, entry, variant, lang, user):
    m = core()
    out = await m.series_view(entry, variant, lang, user)
    if not job:  # no search, but a download from this page may still be on its way
        job = jobs.get(kinds.get(entry["kind"]).cache_key(kinds.entry_ref(entry)))
        job = job if job and job.wants else None
    out["search"] = job.state((user["id"], out["lang"])) if job else {"running": False, "done": 0, "total": 0, "rev": 0,
                                                                     "error": "", "why": "", "wanted": False, "result": None,
                                                                     "sending": None}
    if out["found"] and not (out["search"]["running"] or out["partial"] or out["reader_unknown"]):
        paper.note_length(user, out)
    return out


def find(kind, ref):
    """(job, entry) of a series page already opened; 409 asks the page to open it again."""
    if kind not in kinds.KINDS or not kinds.get(kind).enabled:
        raise HTTPException(404)
    key = kinds.get(kind).cache_key(ref)
    job = jobs.get(key)
    entry = job.entry if job else core().cache.get(key)
    if not entry:
        raise HTTPException(409, tr("reload_series"))
    return job, entry


@router.get("/api/live/{kind}/{ref}")
async def news(kind: str, ref: str, request: Request, since: int = -1, variant: str = "", rlang: str = ""):
    """The series page again, as soon as it differs from revision `since`. Never starts a search."""
    job, entry = find(kind, ref)
    if job and job.rev <= since and (job.running or job.wants):
        try:
            await asyncio.wait_for(asyncio.shield(asyncio.ensure_future(job.news.wait())), WAIT)
        except asyncio.TimeoutError:
            pass
        if job.running:
            await asyncio.sleep(SETTLE)
        entry = job.entry
    return await view(job, entry, variant, rlang, request.state.user)


class Want(BaseModel):
    lang: str = Field(default="", max_length=8)
    variant: str = Field(default="", max_length=80)
    skip: list[str] = Field(default_factory=list, max_length=400)  # releases the reader unticked
    extra: list[str] = Field(default_factory=list, max_length=400)  # and those they added themselves


@router.post("/api/live/{kind}/{ref}/want")
async def want(kind: str, ref: str, body: Want, request: Request):
    """Download the best plan of this series once its search has ended. Asking twice changes nothing."""
    job, _ = find(kind, ref)
    if not job or not job.running:
        raise HTTPException(409, tr("reload_series"))
    user, lang = request.state.user, core().pick_lang(body.lang)
    who = (user["id"], lang)
    if who in job.sending:  # not the plan asked for here: saying "wanted" would drop it
        raise HTTPException(409, tr("still_sending"))
    if who not in job.wants:
        job.results.pop(who, None)
        job.wants[who] = asyncio.create_task(fulfil(job, who, body, user, lang))
        job.bump()
    return {"wanted": True}


def nothing():
    return {"added": [], "skipped": [], "moved": 0, "errors": [], "folder": ""}


def subject(entry, lang):
    return entry["fr"][0] if entry["fr"] and lang == "fr" else entry["card"]["title"]


def link(entry):
    """The in-app route of the series page."""
    page = kinds.get(entry["kind"]).page(kinds.entry_ref(entry))
    if kinds.get(entry["kind"]).source == kinds.QUERY:
        page += "?" + str(httpx.QueryParams({"q": entry["card"]["title"]}))
    return page


def deliver(job, who, result):
    """The end of what was asked for in the background: the page that follows it reads `result`."""
    job = jobs.get(job.key, job)  # the page may have searched again meanwhile
    job.results[who] = result
    job.wants.pop(who, None)
    job.sending.pop(who, None)
    if not job.running:
        job.ended = time.time()  # kept KEEP seconds from now
    job.bump()


def on_the_way(entry, user, lang) -> set:
    """The keys this person's download of the series is still sending."""
    job = jobs.get(kinds.get(entry["kind"]).cache_key(kinds.entry_ref(entry)))
    sending = job and job.sending.get((user["id"], lang))
    return sending["keys"] if sending else set()


def send(entry, keys, user, lang):
    """The ticked files of a series page, sent as "get everything" is. The same selection asked twice is one
    download; another one waits for it."""
    prune()
    key, who = kinds.get(entry["kind"]).cache_key(kinds.entry_ref(entry)), (user["id"], lang)
    job = jobs.get(key)
    if not job:
        job = jobs[key] = Job(key, entry)
        job.running, job.ended = False, time.time()
    elif not job.running:
        job.entry = entry
    if who in job.wants:
        if who not in job.sending or not set(keys) <= job.sending[who]["keys"]:
            raise HTTPException(409, tr("still_sending"))
    else:
        job.results.pop(who, None)
        job.sending[who] = {"keys": set(keys), "done": 0, "total": len(set(keys))}
        job.wants[who] = asyncio.create_task(dispatch(job, who, entry, keys, user, lang))
        job.bump()
    return {"wanted": True}


async def dispatch(job, who, entry, keys, user, lang):
    m, result = core(), nothing()
    m.svc.patient.set(True)

    def read(done, total):
        job.sending[who].update(done=done, total=total)
        jobs.get(job.key, job).bump()
    try:
        result = await m.grab_entry(entry, keys, user["id"], lang, progress=read)
    except Exception as exc:  # noqa: BLE001
        log.warning("background grab of %s: %r", subject(entry, lang), exc)
        result["errors"].append({"title": subject(entry, lang), "error": reason(exc)})
    finally:
        if result["errors"]:  # the reader may have left: the reasons stay in their notifications
            events.tell("not_sent", subject(entry, lang), by_reason(result["errors"]), link(entry), users=[user["id"]])
        deliver(job, who, result)


def reason(exc):
    """What the request would have answered."""
    m = core()
    if isinstance(exc, HTTPException):
        return str(exc.detail)
    if isinstance(exc, m.ServiceDown):
        return exc.text
    if isinstance(exc, httpx.HTTPError):
        return m.upstream_words(exc)[1]
    return tr("live_failed")


def by_reason(errors):
    """"reason (count): file, file" for each reason: the count survives the length a notification keeps."""
    found = {}
    for e in errors:
        found.setdefault(e["error"], []).append(e.get("title"))
    return " · ".join(f"{why} ({len(files)})" + (f": {', '.join(filter(None, files))}" if any(files) else "")
                      for why, files in found.items())


async def fulfil(job, who, body, user, lang):
    m = core()
    m.svc.patient.set(True)
    await job.task
    result, title = nothing(), ""
    left = 0
    try:
        entry = job.entry
        title = subject(entry, lang)
        if job.error:
            raise HTTPException(502, job.why)
        page = await m.series_view(entry, body.variant, lang, user)
        if page["reader_unknown"]:  # what is owned already is not known: everything would be downloaded again
            raise HTTPException(502, page["reader_unknown"])
        free = [r["key"] for r in page["plan"]["picks"] if r["state"] == "available" and r["key"] not in body.skip]
        free += [r["key"] for r in page["others"] if r["state"] == "available" and r["key"] in body.extra]
        keys = list(dict.fromkeys(free))
        if not keys:
            raise HTTPException(409, tr("live_no_source"))
        asked, limit = len(keys), m.conf.get("download.grab_max")
        keys = keys[:limit]
        result = features.hold(entry, keys, user, lang) or await m.grab_entry(entry, keys, user["id"], lang)
        left = asked - limit
    except Exception as exc:  # noqa: BLE001
        log.warning("live grab of %s: %r", title, exc)
        result["errors"].append({"title": title, "error": reason(exc)})
    if result["errors"]:  # the reader may have left: the reasons stay in their notifications
        events.tell("not_sent", title, by_reason(result["errors"]), link(job.entry), users=[user["id"]])
    if left > 0:  # after the notification above: what was sent did not fail
        said = "files_left_request" if result.get("request") else "files_left"  # requested files stay ticked
        result["errors"].append({"title": title, "error": tr(said, left=left, asked=asked, limit=limit)})
    deliver(job, who, result)
