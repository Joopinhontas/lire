"""Connections: notifications that leave Lire, Sonarr style (Discord, Telegram, ntfy, Gotify, Pushover, Slack, email
and a generic JSON webhook).

events.emit() and events.tell() hand every event to `publish()`. Each enabled connection that picked the event gets
a short message (title, series and volumes, a link to Lire when PUBLIC_URL is set) in its language. One background
thread sends them: a timeout per try, three tries with a growing pause for network errors, HTTP 429 and 5xx, and a
warning in System > Events when the last try fails. Nothing here ever raises into the action that caused the event.

Admins manage the connections of the whole server (Settings > Notifications). Each reader may add their own ntfy
topic or Discord webhook for their own news (a request approved, refused, a requested volume imported): the ntfy
server is the one the admin chose and a Discord address must be a Discord webhook, so a reader cannot make Lire call
an arbitrary address. Secrets are write-only: the browser only learns whether one is set.

The health watch (a background loop) turns new problems of System > Health into `health_issue` events once they are
seen twice in a row, and their end into `health_restored`."""
import heapq
import html
import itertools
import json
import logging
import os
import re
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import i18n
import settings as conf
from i18n import tr

router = APIRouter()
log = logging.getLogger("lire")


def core():
    import main
    return main


# ---------- Providers ----------

# field: (type, required, secret, default, options)   types: url, str, int (options: (min, max)), choice, chat, topic,
# email, emails, discord (a Discord webhook address for readers, any address for admins)
PROVIDERS = {
    "discord": {"webhook": ("discord", True, True, "", None), "username": ("str", False, False, "Lire", None)},
    "telegram": {"bot_token": ("str", True, True, "", None), "chat_id": ("chat", True, False, "", None),
                 "server": ("url", False, False, "https://api.telegram.org", None)},
    "ntfy": {"server": ("url", False, False, "https://ntfy.sh", None), "topic": ("topic", True, False, "", None),
             "token": ("str", False, True, "", None), "priority": ("int", False, False, 3, (1, 5))},
    "gotify": {"server": ("url", True, False, "", None), "token": ("str", True, True, "", None),
               "priority": ("int", False, False, 5, (0, 10))},
    "pushover": {"user_key": ("str", True, True, "", None), "app_token": ("str", True, True, "", None),
                 "device": ("str", False, False, "", None)},
    "slack": {"webhook": ("url", True, True, "", None)},
    "email": {"host": ("str", True, False, "", None), "port": ("int", False, False, 587, (1, 65535)),
              "security": ("choice", False, False, "starttls", ("starttls", "ssl", "none")),
              "username": ("str", False, False, "", None), "password": ("str", False, True, "", None),
              "sender": ("email", True, False, "", None), "to": ("emails", True, False, "", None)},
    "webhook": {"url": ("url", True, False, "", None), "token": ("str", False, True, "", None)},
}
READER_PROVIDERS = {"ntfy": ("topic", "token"), "discord": ("webhook",)}  # the ntfy server is the admin's choice
READER_MAX = 3
PUSHOVER_URL = "https://api.pushover.net/1/messages.json"

EVENTS = (*conf.EVENTS, "request_created", "health_issue", "health_restored", "book_announced",
          "update_available")  # what a connection can pick
READER_EVENTS = ("imported", "request_approved", "request_refused", "book_announced")
DEFAULT_EVENTS = ("grabbed", "imported", "upgraded", "failed", "request_created", "health_issue", "health_restored")

DISCORD_RE = re.compile(r"^https://(?:\w+\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+$")
EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


def clean_value(ftype, raw, options):
    """Typed value of one provider field; ValueError when it does not fit."""
    if ftype == "int":
        value = int(raw)
        if not options[0] <= value <= options[1]:
            raise ValueError
        return value
    value = str(raw).strip()
    if len(value) > 500 or any(c in value for c in "\r\n"):
        raise ValueError
    if not value:
        return value
    if ftype == "url" and not re.match(r"^https?://[^\s/]+", value):
        raise ValueError
    if ftype == "discord" and not DISCORD_RE.match(value):
        raise ValueError
    if ftype == "chat" and not re.fullmatch(r"-?\d{1,20}|@\w{4,64}", value):
        raise ValueError
    if ftype == "topic" and not re.fullmatch(r"[\w-]{1,64}", value):
        raise ValueError
    if ftype == "email" and not EMAIL_RE.match(value):
        raise ValueError
    if ftype == "emails":
        parts = [p.strip() for p in value.replace(";", ",").split(",") if p.strip()]
        if not parts or len(parts) > 20 or not all(EMAIL_RE.match(p) for p in parts):
            raise ValueError
        return ", ".join(parts)
    if ftype == "choice" and value not in options:
        raise ValueError
    return value.rstrip("/") if ftype == "url" else value


def clean_config(kind, raw: dict, old: dict, reader=False) -> dict:
    """The stored configuration of a connection from what the page sent. A secret sent empty keeps its value.
    Raises ValueError naming the first field that does not fit."""
    spec = PROVIDERS[kind]
    names = READER_PROVIDERS[kind] if reader else spec
    out = {}
    for name in names:
        ftype, required, secret, default, options = spec[name]
        if ftype == "discord" and not reader:  # an admin may point it at a Discord-compatible relay
            ftype = "url"
        value = raw.get(name)
        if value is None or (secret and value == ""):
            value = old.get(name, "" if secret else default)
        try:
            value = clean_value(ftype, value, options)
        except (TypeError, ValueError) as exc:
            raise ValueError(name) from exc
        if required and value in ("", None):
            raise ValueError(name)
        out[name] = value
    return out


def secret_names(kind) -> set:
    return {name for name, f in PROVIDERS[kind].items() if f[2]}


def secret_values() -> list:
    """Every stored connection secret, for the log filter (main.redact)."""
    out = []
    try:
        with core().db() as con:
            for kind, config in con.execute("SELECT kind, config FROM connections"):
                cfg = json.loads(config or "{}")
                out += [str(cfg[n]) for n in secret_names(kind) if kind in PROVIDERS and cfg.get(n)]
    except Exception as exc:  # noqa: BLE001
        log.debug("connection secrets: %r", exc)
    return out


# ---------- Messages ----------

TEXT = {
    "fr": {"grabbed": "Téléchargement lancé", "imported": "Ajouté à la bibliothèque", "upgraded": "Tome amélioré",
           "renamed": "Fichiers renommés", "failed": "Téléchargement bloqué", "blocklisted": "Source mise de côté",
           "deleted": "Série supprimée", "removed": "Téléchargement retiré", "request_created": "Nouvelle demande",
           "book_announced": "Nouveau livre d'un auteur suivi",
           "request_approved": "Demande acceptée", "request_refused": "Demande refusée",
           "health_issue": "Problème détecté", "health_restored": "Problème résolu",
           "update_available": "Nouvelle version de Lire",
           "update_text": "Lire {version} est disponible (version installée : {installed}).", "test": "Test de Lire",
           "test_body": "Si tu lis ceci, la connexion « {name} » fonctionne.",
           "solved": "Résolu : {text}", "volume": "tome {v}", "volumes": "tomes {v}", "by": "demandée par {member}", "reason": "Raison : {reason}",
           "files": {"one": "{n} fichier renommé", "other": "{n} fichiers renommés"}, "stalled": "bloqué depuis {h} h",
           "service_down": "{service} ne répond pas ({err}).", "key_refused": "{service} refuse la clé d'API.",
           "not_admin": "{service} : le compte de Lire n'est pas administrateur.",
           "library_unnamed": "{service} n'a pas de bibliothèque « {library} ». Trouvé : {found}.",
           "library_root": "La bibliothèque « {library} » de {service} est sur {found}, pas sur {path}.",
           "member_unlinked": "{service} n'accepte plus le compte de : {names}.",
           "prowlarr_issue": "Prowlarr : {message}", "loop_dead": "La tâche « {task} » s'est arrêtée.",
           "loop_stalled": "La tâche « {task} » ne termine plus ses passages.",
           "disk_low": "Peu d'espace libre sur {path} ({free} Go).",
           "not_filed": "Téléchargement terminé mais pas rangé : {name}.",
           "not_filed_unseen_folder": "Lire ne voit pas les fichiers dans {path}.",
           "not_filed_shared_folder": "Le dossier {path} contient d'autres téléchargements : range les fichiers avec l'import manuel.",
           "not_filed_not_moved": "Lire n'a pas pu déplacer les fichiers depuis {path} (droits ou place sur le disque ?).",
           "not_filed_not_copied": "Lire n'a pas pu copier les fichiers depuis {path} (droits, place ou erreur du disque ?).",
           "not_filed_unread": "Lire n'arrive pas à lire {path} dans la bibliothèque : ce téléchargement y est peut-être déjà. Un livre illisible est à réparer ou à supprimer, un dossier est ignoré après un jour d'essais en échec.",
           "not_filed_leads_out": "Un des fichiers mène hors de {path}.",
           "not_filed_unseen_shelf": "Le dossier de la bibliothèque {path} n'est pas monté dans Lire.",
           "not_filed_not_packed": "Les pages n'ont pas pu être réunies en volumes dans {path} (droits, place ou erreur du disque ?).",
           "not_filed_not_arrived": "Il manque des fichiers dans {path} et rien n'y est arrivé depuis {hours} h.",
           "library_missing": "Dossier de bibliothèque introuvable : {path}",
           "shelf_lost": "Le dossier {path} est absent, illisible ou vide : ce que Lire y connaît compte toujours comme possédé, rien n'est cherché pour ce rayon.",
           "reader_empty": "{reader} ne liste plus le contenu de {path} : ce que Lire y connaît compte toujours comme possédé, rien n'est cherché pour ce rayon.",
           "backup_old": "Aucune sauvegarde de la base depuis plus de {hours} h.",
           "tags_left": "{client} n'a pas laissé Lire déplacer ses étiquettes : {err}",
           "proxy_untrusted": "Reverse proxy non déclaré : {address}. Tous les lecteurs partagent son adresse.",
           "downloads": "Le client de téléchargement"},
    "en": {"grabbed": "Download started", "imported": "Added to the library", "upgraded": "Volume upgraded",
           "renamed": "Files renamed", "failed": "Download stuck", "blocklisted": "Source set aside",
           "deleted": "Series deleted", "removed": "Download removed", "request_created": "New request",
           "book_announced": "New book by a followed author",
           "request_approved": "Request approved", "request_refused": "Request refused",
           "health_issue": "Problem found", "health_restored": "Problem solved",
           "update_available": "New version of Lire",
           "update_text": "Lire {version} is available (installed: {installed}).", "test": "Lire test",
           "test_body": "If you can read this, the \"{name}\" connection works.",
           "solved": "Solved: {text}", "volume": "volume {v}", "volumes": "volumes {v}", "by": "requested by {member}", "reason": "Reason: {reason}",
           "files": {"one": "{n} file renamed", "other": "{n} files renamed"}, "stalled": "stuck for {h} h",
           "service_down": "{service} is not answering ({err}).", "key_refused": "{service} refuses the API key.",
           "not_admin": "{service}: Lire's account is not an administrator.",
           "library_unnamed": "{service} has no library named \"{library}\". Found: {found}.",
           "library_root": "The \"{library}\" library of {service} is on {found}, not on {path}.",
           "member_unlinked": "{service} no longer accepts the account of: {names}.",
           "prowlarr_issue": "Prowlarr: {message}", "loop_dead": "The \"{task}\" task stopped.",
           "loop_stalled": "The \"{task}\" task has not finished a pass for too long.",
           "disk_low": "Little free space on {path} ({free} GB).",
           "not_filed": "Finished but not filed: {name}.",
           "not_filed_unseen_folder": "Lire does not see the files in {path}.",
           "not_filed_shared_folder": "The folder {path} holds other downloads too: sort the files with the manual import.",
           "not_filed_not_moved": "Lire could not move the files out of {path} (permissions or disk space?).",
           "not_filed_not_copied": "Lire could not copy the files from {path} (permissions, disk space or a disk error?).",
           "not_filed_unread": "Lire cannot read {path} in the library: this download may already be there. A book that cannot be read has to be repaired or deleted, a folder is ignored after a day of failed tries.",
           "not_filed_leads_out": "One of the files leads out of {path}.",
           "not_filed_unseen_shelf": "The library folder {path} is not mounted in Lire.",
           "not_filed_not_packed": "The pages could not be packed into volumes in {path} (permissions, disk space or a disk error?).",
           "not_filed_not_arrived": "Files are missing in {path} and nothing has come in for {hours} h.",
           "library_missing": "Library folder not found: {path}",
           "shelf_lost": "The folder {path} is missing, unreadable or empty: what Lire knows there still counts as owned, nothing is searched for this shelf.",
           "reader_empty": "{reader} no longer lists the content of {path}: what Lire knows there still counts as owned, nothing is searched for this shelf.",
           "backup_old": "No database backup for more than {hours} h.",
           "tags_left": "{client} did not let Lire move its tags: {err}",
           "proxy_untrusted": "Reverse proxy not declared: {address}. All readers share its address.",
           "downloads": "The download client"},
}
TEXT |= {code: {**TEXT["en"], **words["notifications"]} for code, words in i18n.OTHERS.items()}
NAMES = {"discord": "Discord", "telegram": "Telegram", "ntfy": "ntfy", "gotify": "Gotify", "pushover": "Pushover",
         "slack": "Slack", "email": "Email", "webhook": "Webhook"}  # a connection saved without a name
SERVICES = {"prowlarr": "Prowlarr", "qbittorrent": "qBittorrent", "kavita": "Kavita", "komga": "Komga",
            "downloads": {code: words["downloads"] for code, words in TEXT.items()}}
DEFAULT_LINK = {"grabbed": "#/activite", "failed": "#/activite", "removed": "#/activite",
                "blocklisted": "#/activite/liste-noire", "request_created": "#/approbations",
                "health_issue": "#/systeme", "health_restored": "#/systeme", "update_available": "#/systeme"}


def server_lang() -> str:
    try:
        chosen = conf.get("ui.language")
    except Exception:  # noqa: BLE001
        chosen = ""
    return chosen if chosen in i18n.LANGS else "fr"


def say(lang, key, **params):
    text = TEXT.get(lang, TEXT["fr"])[key]
    if isinstance(text, dict):
        text = text["one" if params.get("n") == 1 else "other"]
    return text.format(**params)


def health_text(lang, item: dict, solved=False) -> str:
    params = dict(item.get("params") or {})
    name = SERVICES.get(params.get("service"), params.get("service", ""))
    params["service"] = name.get(lang, name["en"]) if isinstance(name, dict) else name
    if "free" in params:
        params["free"] = f"{(params['free'] or 0) / 1e9:.1f}".replace(".", "." if lang == "en" else ",")
    if lang != "en" and "reason" in params:  # "0,5 h"
        params["hours"] = params["hours"].replace(".", ",")
    try:
        text = say(lang, item["code"], **params)
        return text if solved or "reason" not in params else f"{text} {say(lang, f'{item['code']}_{params['reason']}', **params)}"
    except (KeyError, IndexError):
        return item.get("code", "")


def message(event, lang, *, series=None, volumes=None, release=None, link="", reader=False, details=None) -> dict:
    """Title, text and link of one event, in `lang`. The text is short: the series and its volumes, then one line of
    context when there is one (who asked, why it was refused, the release)."""
    details = details or {}
    lines = []
    if event == "test":
        lines.append(say(lang, "test_body", name=details.get("name", "")))
    elif event == "update_available":
        lines.append(say(lang, "update_text", version=details.get("version", ""), installed=details.get("installed", "")))
    elif event.startswith("health_"):
        text = health_text(lang, details.get("health") or {}, solved=event == "health_restored")
        lines.append(say(lang, "solved", text=text) if event == "health_restored" else text)
    else:
        head = series or release or ""
        vols = str(volumes or "").strip()
        if vols:
            many = any(c in vols for c in ",-")
            head = f"{head}, {say(lang, 'volumes' if many else 'volume', v=vols)}" if head else vols
        if event == "renamed" and details.get("moved"):
            head = f"{head} : {say(lang, 'files', n=details['moved'])}" if lang == "fr" else \
                f"{head}: {say(lang, 'files', n=details['moved'])}"
        lines.append(head)
        if event in ("request_created", "request_approved", "request_refused") and details.get("member") and not reader:
            lines.append(say(lang, "by", member=details["member"]))
        if details.get("reason") and event == "request_refused":
            lines.append(say(lang, "reason", reason=details["reason"]))
        elif event == "failed" and details.get("hours"):
            hours = str(details["hours"])
            lines.append(say(lang, "stalled", h=hours if lang == "en" else hours.replace(".", ",")))
        if release and release != head and event in ("grabbed", "failed", "blocklisted", "imported", "removed"):
            lines.append(release)
    base = (getattr(core().svc, "PUBLIC_URL", "") or "").rstrip("/")
    link = link or DEFAULT_LINK.get(event, "#/activite/historique")
    url = f"{base}/{link}" if base and link.startswith("#/") else ""
    return {"event": event, "lang": lang, "title": say(lang, event), "text": "\n".join(x for x in lines if x)[:1000], "url": url,
            "series": series, "volumes": volumes, "release": release, "details": details}


# ---------- Sending ----------

TIMEOUT = 10
TRIES = 3
BACKOFF = (15, 90)  # seconds before the second and the third try
MAX_QUEUE = 500
TRANSPORT = None  # tests hand an httpx.MockTransport here
SMTP, SMTP_SSL = smtplib.SMTP, smtplib.SMTP_SSL


class Failed(Exception):
    def __init__(self, detail, retry):
        super().__init__(detail)
        self.detail, self.retry = detail, retry


def check(r: httpx.Response):
    if r.is_success:
        return f"HTTP {r.status_code}"
    reason = ""
    try:
        body = r.json()
        if isinstance(body, dict):
            reason = str(body.get("description") or body.get("errorDescription") or body.get("error")
                         or body.get("message") or "")[:120]
    except ValueError:
        pass
    retry = r.status_code == 429 or r.status_code >= 500
    raise Failed(f"HTTP {r.status_code}{f' {reason}' if reason else ''}", retry)


def webhook_payload(msg) -> dict:
    """The JSON a generic webhook receives (documented in the README)."""
    import system
    return {"app": "lire", "version": system.VERSION, "event": msg["event"], "title": msg["title"],
            "message": msg["text"], "url": msg["url"] or None,
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "series": msg["series"],
            "volumes": msg["volumes"], "release": msg["release"],
            "details": {k: v for k, v in msg["details"].items() if isinstance(v, (str, int, float, bool, dict, list))
                        or v is None}}


def send_http(client: httpx.Client, kind, cfg, msg):
    title, text, url = msg["title"], msg["text"], msg["url"]
    if kind == "discord":
        embed = {"title": title, "description": text[:4000], "color": 0xE8590C,
                 "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if url:
            embed["url"] = url
        return check(client.post(cfg["webhook"], json={"username": cfg.get("username") or "Lire",
                                                       "embeds": [embed], "allowed_mentions": {"parse": []}}))
    if kind == "telegram":
        body = f"<b>{html.escape(title)}</b>\n{html.escape(text)}"
        if url:
            body += f'\n<a href="{html.escape(url, quote=True)}">Lire</a>'
        server = cfg.get("server") or "https://api.telegram.org"
        return check(client.post(f"{server}/bot{cfg['bot_token']}/sendMessage",
                                 json={"chat_id": cfg["chat_id"], "text": body, "parse_mode": "HTML",
                                       "disable_web_page_preview": True}))
    if kind == "ntfy":
        payload = {"topic": cfg["topic"], "title": title, "message": text or title,
                   "priority": int(cfg.get("priority") or 3), "tags": ["books"]}
        if url:
            payload["click"] = url
        headers = {"Authorization": f"Bearer {cfg['token']}"} if cfg.get("token") else {}
        return check(client.post(f"{cfg.get('server') or 'https://ntfy.sh'}/", json=payload, headers=headers))
    if kind == "gotify":
        payload = {"title": title, "message": text or title, "priority": int(cfg.get("priority") or 5)}
        if url:
            payload["extras"] = {"client::notification": {"click": {"url": url}}}
        return check(client.post(f"{cfg['server']}/message", json=payload, headers={"X-Gotify-Key": cfg["token"]}))
    if kind == "pushover":
        data = {"token": cfg["app_token"], "user": cfg["user_key"], "title": title, "message": text or title}
        if cfg.get("device"):
            data["device"] = cfg["device"]
        if url:
            data.update(url=url, url_title="Lire")
        return check(client.post(PUSHOVER_URL, data=data))
    if kind == "slack":
        esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
        body = f"*{esc(title)}*\n{esc(text)}" + (f"\n<{url}|Lire>" if url else "")
        return check(client.post(cfg["webhook"], json={"text": body}))
    if kind == "webhook":
        headers = {"Authorization": f"Bearer {cfg['token']}"} if cfg.get("token") else {}
        return check(client.post(cfg["url"], json=webhook_payload(msg), headers=headers))
    raise Failed("unknown_kind", False)


def send_email(cfg, msg):
    mail = EmailMessage()
    mail["Subject"] = f"Lire : {msg['title']}" if msg.get("lang") == "fr" else f"Lire: {msg['title']}"
    mail["From"], mail["To"] = cfg["sender"], cfg["to"]
    mail.set_content(msg["text"] + (f"\n\n{msg['url']}" if msg["url"] else "") + "\n")
    port, security = int(cfg.get("port") or 587), cfg.get("security") or "starttls"
    try:
        if security == "ssl":
            server = SMTP_SSL(cfg["host"], port, timeout=TIMEOUT, context=ssl.create_default_context())
        else:
            server = SMTP(cfg["host"], port, timeout=TIMEOUT)
        with server:
            if security == "starttls":
                server.starttls(context=ssl.create_default_context())
            if cfg.get("username"):
                server.login(cfg["username"], cfg.get("password") or "")
            server.send_message(mail)
    except smtplib.SMTPAuthenticationError as exc:
        raise Failed(f"SMTP {exc.smtp_code} authentication refused", False) from exc
    except smtplib.SMTPRecipientsRefused as exc:
        raise Failed("SMTP recipients refused", False) from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise Failed(exc.__class__.__name__, True) from exc
    except UnicodeEncodeError as exc:
        raise Failed("SMTP login or address holds characters the server cannot take", False) from exc
    return "SMTP OK"


def attempt(kind, cfg, msg) -> str:
    """One try. Returns a short detail ("HTTP 200") or raises Failed (with whether another try makes sense)."""
    if kind == "email":
        return send_email(cfg, msg)
    try:
        with httpx.Client(timeout=TIMEOUT, transport=TRANSPORT, follow_redirects=False,
                          headers={"User-Agent": "Lire notifications"}) as client:
            return send_http(client, kind, cfg, msg)
    except httpx.HTTPError as exc:  # never the exception text: it quotes the address, which may hold a token
        raise Failed(exc.__class__.__name__, True) from exc
    except UnicodeEncodeError as exc:  # a token with accents cannot go in a header: no retry will help
        raise Failed("a token or key holds characters a header cannot carry", False) from exc


_jobs: list = []
_seq = itertools.count()
_cv = threading.Condition()
_state = {"thread": None, "busy": 0}


def enqueue(job: dict):
    with _cv:
        if len(_jobs) >= MAX_QUEUE:
            log.warning("notification %s to %s dropped: too many messages waiting", job["msg"]["event"], job["name"])
            return
        heapq.heappush(_jobs, (time.time(), next(_seq), job))
        if not (_state["thread"] and _state["thread"].is_alive()):
            _state["thread"] = threading.Thread(target=worker, name="lire-notify", daemon=True)
            _state["thread"].start()
        _cv.notify_all()


def worker():
    while True:
        with _cv:
            while not _jobs or _jobs[0][0] > time.time():
                _cv.wait(None if not _jobs else max(0.01, _jobs[0][0] - time.time()))
            job = heapq.heappop(_jobs)[2]
            _state["busy"] += 1
        try:
            deliver(job)
        except Exception as exc:  # noqa: BLE001  the thread must outlive any bug
            log.warning("notification worker: %r", exc)
        finally:
            with _cv:
                _state["busy"] -= 1
                _cv.notify_all()


def deliver(job):
    job["tries"] += 1
    try:
        detail = attempt(job["kind"], job["config"], job["msg"])
    except Failed as exc:
        if exc.retry and job["tries"] < TRIES:
            pause = BACKOFF[min(job["tries"] - 1, len(BACKOFF) - 1)]
            log.info("notification %s to %s: %s, try %d again in %ss", job["msg"]["event"], job["name"], exc.detail,
                     job["tries"] + 1, pause)
            with _cv:
                heapq.heappush(_jobs, (time.time() + pause, next(_seq), job))
                _cv.notify_all()
            return
        log.warning("notification %s to %s (%s) failed after %d %s: %s", job["msg"]["event"], job["name"],
                    job["kind"], job["tries"], "try" if job["tries"] == 1 else "tries", exc.detail)
        record(job["id"], False, exc.detail)
        return
    record(job["id"], True, detail)


def record(cid, ok, detail):
    try:
        with core().db() as con:
            con.execute("UPDATE connections SET last_at = ?, last_ok = ?, last_detail = ? WHERE id = ?",
                        (time.time(), int(ok), detail[:200], cid))
    except Exception as exc:  # noqa: BLE001
        log.debug("connection %s: %r", cid, exc)


def wait_idle(timeout=10.0) -> bool:
    """Until nothing waits or is being sent (tests, shutdown). Pending retries count as waiting."""
    end = time.time() + timeout
    with _cv:
        while _jobs or _state["busy"]:
            left = end - time.time()
            if left <= 0:
                return False
            _cv.wait(left)
    return True


# ---------- Routing ----------

def readers_allowed() -> bool:
    try:
        return bool(conf.get("connect.readers"))
    except Exception:  # noqa: BLE001
        return False


def rows(where="", params=()):
    with core().db() as con:
        cur = con.execute("SELECT c.id, c.user_id, c.kind, c.name, c.enabled, c.events, c.config, c.lang, c.created_at, "
                          "c.last_at, c.last_ok, c.last_detail FROM connections c LEFT JOIN users u ON u.id = c.user_id "
                          f"WHERE (c.user_id IS NULL OR u.id IS NOT NULL) {where} ORDER BY c.id", params)
        names = [d[0] for d in cur.description]
        out = [dict(zip(names, r)) for r in cur.fetchall()]
    for r in out:
        r["events"], r["config"], r["enabled"] = json.loads(r["events"] or "[]"), json.loads(r["config"] or "{}"), \
            bool(r["enabled"])
    return out


def wanted(*events) -> bool:
    """Whether an enabled server connection picked one of these events."""
    try:
        return any(e in r["events"] for r in rows("AND c.enabled = 1 AND c.user_id IS NULL") for e in events)
    except Exception:  # noqa: BLE001
        return False


def publish(event, *, series=None, volumes=None, release=None, link="", users=(), admins=True, **details):
    """Queue the messages of one event: the server connections that picked it (when `admins`), and the readers'
    own connections for `users` (their own news only). Never raises."""
    try:
        ids = {u for u in users if u}
        if not admins and not ids:
            return 0
        if ids and not readers_allowed():
            ids = set()
        queued = 0
        for r in rows("AND c.enabled = 1"):
            mine = r["user_id"] is not None
            if event not in r["events"] or (mine and (r["user_id"] not in ids or event not in READER_EVENTS)) \
                    or (not mine and not admins):
                continue
            cfg = dict(r["config"])
            if mine and r["kind"] == "ntfy":
                cfg["server"] = conf.get("connect.reader_ntfy_server")
            msg = message(event, r["lang"] or server_lang(), series=series, volumes=volumes, release=release,
                          link=link, reader=mine, details=details)
            enqueue({"id": r["id"], "name": r["name"], "kind": r["kind"], "config": cfg, "msg": msg, "tries": 0})
            queued += 1
        return queued
    except Exception as exc:  # noqa: BLE001
        log.warning("notification %s: %r", event, exc)
        return 0


def from_tell(kind, title, body, link, users, admins):
    """events.tell() news: (title, body) mean the series and its volumes, except for a refusal (body: the reason)
    and a new request (body: who asked). History events reach the server connections through emit() already."""
    extra = {"reason": body} if kind == "request_refused" else {"member": body} if kind == "request_created" else {}
    volumes = None if extra else body
    return publish(kind, series=title, volumes=volumes, link=link, users=users,
                   admins=admins and kind not in conf.EVENTS, **extra)


# ---------- Health watch ----------

_streak: dict = {}
_gone: dict = {}  # notified problems seen fixed, by passes in a row


def health_key(item) -> str:
    p = item.get("params") or {}
    return f"{item['code']}:{p.get('hash') or p.get('service') or p.get('task') or p.get('path') or p.get('address') or p.get('message') or p.get('client') or ''}"


TOGETHER = 3600  # seconds between two messages about downloads that are not filed: those in between are told as one
_told_at: dict[tuple, float] = {}


def as_one(items: list) -> dict:
    """One item for the downloads a same problem holds back: fifty of them are one message."""
    if len(items) == 1:
        return items[0]
    names, paths = [i["params"]["name"] for i in items], [i["params"]["path"] for i in items]
    more = f" (+{len(names) - 5})" if len(names) > 5 else ""
    path = os.path.commonpath(paths) if all(p.startswith("/") for p in paths) else paths[0]
    return {**items[0], "params": {**items[0]["params"], "name": ", ".join(n[:100] for n in names[:5]) + more, "path": path,
                                   "names": names}}


def tell(event, items: dict) -> list:
    """Publish these {key: item}; returns the keys told. A download that is not filed goes with the others of its reason,
    the first at once, the next ones when the last message is TOGETHER old."""
    groups: dict[tuple, dict] = {}
    for key, item in items.items():
        reason = item["params"].get("reason") if event == "health_issue" else ""
        groups.setdefault((event, reason) if item["code"] == "not_filed" else (key,), {})[key] = item
    done = []
    for group, found in groups.items():
        if len(group) == 2:
            if 0 <= time.time() - _told_at.get(group, 0) < TOGETHER:
                continue
            _told_at[group] = time.time()
        publish(event, link="#/activite" if len(group) == 2 else "#/systeme", health=as_one(list(found.values())))
        done += found
    return done


async def health_pass():
    """New problems of System > Health become `health_issue` once seen twice in a row (a single failed probe is not
    news); a notified problem that is gone becomes `health_restored`. What was notified survives a restart."""
    if not wanted("health_issue", "health_restored"):
        _streak.clear()
        _gone.clear()
        if conf.get_raw("connect.health_told", {}):  # picked again later: no stale "restored" for old news
            conf.put_raw("connect.health_told", None)
        return
    import system
    health = await system.health(fresh=True)
    current = {health_key(i): i for i in health["items"]}
    for key in list(_streak):
        if key not in current:
            del _streak[key]
    for key in current:
        _streak[key] = _streak.get(key, 0) + 1
    told = dict(conf.get_raw("connect.health_told", {}))
    for key in tell("health_issue", {k: i for k, i in current.items() if _streak[k] >= 2 and k not in told}):
        told[key] = current[key]
    for key in list(_gone):
        if key in current:
            del _gone[key]
    for key in [k for k in told if k not in current and told[k]["code"] not in health.get("unsure", ())]:
        _gone[key] = _gone.get(key, 0) + 1
    # back for two passes in a row, like an issue needs two bad ones: no flapping
    for key in tell("health_restored", {k: told[k] for k, n in _gone.items() if n >= 2 and k in told}):
        del _gone[key], told[key]
    conf.put_raw("connect.health_told", told or None)


LOOP_PLAN = {"health_watch": (health_pass, 300, 1800, 180)}


# ---------- API ----------

def view(r) -> dict:
    """What the page sees: every value but the secrets, which only say whether they are set."""
    kind, cfg = r["kind"], r["config"]
    hidden = secret_names(kind) if kind in PROVIDERS else set()
    return {"id": r["id"], "kind": kind, "name": r["name"], "enabled": r["enabled"], "events": r["events"],
            "config": {k: v for k, v in cfg.items() if k not in hidden},
            "secrets": {k: bool(cfg.get(k)) for k in hidden if k in cfg},
            "last": {"at": r["last_at"], "ok": None if r["last_ok"] is None else bool(r["last_ok"]),
                     "detail": r["last_detail"]}}


def providers_view(reader=False) -> dict:
    out = {}
    for kind, spec in PROVIDERS.items():
        if reader and kind not in READER_PROVIDERS:
            continue
        names = READER_PROVIDERS[kind] if reader else spec
        out[kind] = [{"name": n, "type": spec[n][0], "required": spec[n][1], "secret": spec[n][2],
                      "default": spec[n][3], "options": spec[n][4]} for n in names]
    return out


class Body(BaseModel):
    kind: str = Field(max_length=20)
    name: str = Field(default="", max_length=60)
    enabled: bool = True
    events: list[str] = Field(default_factory=list, max_length=40)
    config: dict[str, object] = Field(default_factory=dict, max_length=20)
    id: int | None = None  # a test of a saved connection whose secrets were left blank


def owned(cid, uid):
    found = rows("AND c.id = ? AND " + ("c.user_id IS NULL" if uid is None else "c.user_id = ?"),
                 (cid,) if uid is None else (cid, uid))
    if not found:
        raise HTTPException(404)
    return found[0]


def validate(body: Body, uid, old=None):
    reader = uid is not None
    kinds = READER_PROVIDERS if reader else PROVIDERS
    if body.kind not in kinds or (old and old["kind"] != body.kind):
        raise HTTPException(400, tr("bad_setting", field="kind"))
    allowed = READER_EVENTS if reader else EVENTS
    events = [e for e in dict.fromkeys(body.events) if e in allowed]
    try:
        config = clean_config(body.kind, body.config, old["config"] if old else {}, reader)
    except ValueError as exc:
        raise HTTPException(400, tr("bad_setting", field=str(exc))) from exc
    name = body.name.strip() or NAMES[body.kind]
    return name, events, config


def list_for(uid):
    return [view(r) for r in rows("AND c.user_id IS NULL" if uid is None else "AND c.user_id = ?",
                                  () if uid is None else (uid,))]


def create(body: Body, uid):
    if uid is not None:
        if not readers_allowed():
            raise HTTPException(403, tr("readers_connections_off"))
        if len(list_for(uid)) >= READER_MAX:
            raise HTTPException(400, tr("too_many_connections", n=READER_MAX))
    name, events, config = validate(body, uid)
    with core().db() as con:
        cid = con.execute("INSERT INTO connections (user_id, kind, name, enabled, events, config, lang, created_at) "
                          "VALUES (?,?,?,?,?,?,?,?)", (uid, body.kind, name, int(body.enabled), json.dumps(events),
                                                       json.dumps(config), i18n.lang.get() if uid else None,
                                                       time.time())).lastrowid
    conf.apply()  # the log filter learns the new secrets
    log.info("connection %s (%s) added%s", name, body.kind, "" if uid is None else f" by reader {uid}")
    return view(owned(cid, uid))


def update(cid, body: Body, uid):
    if uid is not None and not readers_allowed():
        raise HTTPException(403, tr("readers_connections_off"))
    old = owned(cid, uid)
    name, events, config = validate(body, uid, old)
    with core().db() as con:
        con.execute("UPDATE connections SET name = ?, enabled = ?, events = ?, config = ?, lang = COALESCE(?, lang) "
                    "WHERE id = ?", (name, int(body.enabled), json.dumps(events), json.dumps(config),
                                     i18n.lang.get() if uid else None, cid))
    conf.apply()
    log.info("connection %s (%s) changed", name, body.kind)
    return view(owned(cid, uid))


def remove(cid, uid):
    old = owned(cid, uid)
    with core().db() as con:
        con.execute("DELETE FROM connections WHERE id = ?", (cid,))
    conf.apply()
    log.info("connection %s (%s) removed", old["name"], old["kind"])
    return {"ok": True}


async def test(body: Body, uid):
    """Send a test message with the values of the form (blank secrets: those saved), once, and say how it went."""
    import asyncio
    old = owned(body.id, uid) if body.id else None
    name, _, config = validate(body, uid, old)
    if uid is not None and body.kind == "ntfy":
        config["server"] = conf.get("connect.reader_ntfy_server")
    lang = i18n.lang.get() if uid is not None else server_lang()
    msg = message("test", lang, link="#/", details={"name": name})
    try:
        detail = await asyncio.to_thread(attempt, body.kind, config, msg)
    except Failed as exc:
        log.info("connection test %s (%s): %s", name, body.kind, exc.detail)
        return {"ok": False, "detail": exc.detail}
    return {"ok": True, "detail": detail}


@router.get("/api/admin/connections")
async def admin_list():
    return {"items": list_for(None), "providers": providers_view(), "events": EVENTS, "defaults": DEFAULT_EVENTS}


@router.post("/api/admin/connections")
async def admin_create(body: Body):
    return create(body, None)


@router.post("/api/admin/connections/test")
async def admin_test(body: Body):
    return await test(body, None)


@router.put("/api/admin/connections/{cid}")
async def admin_update(cid: int, body: Body):
    return update(cid, body, None)


@router.delete("/api/admin/connections/{cid}")
async def admin_remove(cid: int):
    return remove(cid, None)


@router.get("/api/me/connections")
async def my_list(request: Request):
    return {"items": list_for(request.state.user["id"]), "providers": providers_view(reader=True),
            "events": READER_EVENTS, "defaults": READER_EVENTS, "allowed": readers_allowed(),
            "ntfy_server": conf.get("connect.reader_ntfy_server"), "max": READER_MAX}


@router.post("/api/me/connections")
async def my_create(body: Body, request: Request):
    return create(body, request.state.user["id"])


@router.post("/api/me/connections/test")
async def my_test(body: Body, request: Request):
    if not readers_allowed():
        raise HTTPException(403, tr("readers_connections_off"))
    return await test(body, request.state.user["id"])


@router.put("/api/me/connections/{cid}")
async def my_update(cid: int, body: Body, request: Request):
    return update(cid, body, request.state.user["id"])


@router.delete("/api/me/connections/{cid}")
async def my_remove(cid: int, request: Request):
    return remove(cid, request.state.user["id"])
