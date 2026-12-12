<div align="center">

# Lire.

**Sonarr and Radarr, for manga and comics.**

Lire is a self-hosted series manager built around volumes instead of episodes. Add a series once: Lire monitors it volume by volume, understands the release names returned by the indexers you configure in Prowlarr, grabs the smallest set of downloads that covers what is missing, keeps searching until every volume is there, and files the result straight into [Kavita](https://www.kavitareader.com/) or [Komga](https://komga.org/) (or both), where you read it.

[![CI](https://github.com/Joopinhontas/lire/actions/workflows/ci.yml/badge.svg)](https://github.com/Joopinhontas/lire/actions/workflows/ci.yml)
[![License: PolyForm Noncommercial](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-c43c1e)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Joopinhontas/lire?color=1f1f1f)](https://github.com/Joopinhontas/lire/releases)
[![Image](https://img.shields.io/badge/ghcr.io-amd64%20%C2%B7%20arm64-1f1f1f?logo=docker&logoColor=white)](https://github.com/Joopinhontas/lire/pkgs/container/lire)
![Python 3.12](https://img.shields.io/badge/python-3.12-1f1f1f)
![No build step](https://img.shields.io/badge/frontend-vanilla%20JS%2C%20no%20build-1f1f1f)

**English** · [Français](README.fr.md)

<img src="docs/screenshots/en-series.jpg" alt="Lire series page: Berserk with its 43 volumes on the shelf" width="900">

</div>

---

## Why

Sonarr and Radarr made films and TV boring in the best way: ask once, it shows up. Books never got that, and manga is worse. A manga release is named something like `Berserk (01-41+) (Miura) [Digital]`, packs overlap single volumes, editions (Perfect, Deluxe, Colossale…) mix with the regular run, and no *arr understands any of it. So you end up reading release names by hand, volume by volume.

Lire does that reading for you, then does what an *arr does: it watches your series, knows which volumes are missing, searches for them on a schedule, upgrades files when a better format shows up and tells you what it did. It is built for people who self-host their library and want the whole series, not a list of search results.

## What it does

### Monitor

- **Series, volume by volume.** Every series of your library is listed with its volumes: downloaded, downloading, missing, not out yet, not monitored. Monitor a whole series, some volumes, or only the ones to come; edit several series at once.
- **Wanted.** Missing volumes, and volumes below the cutoff of their quality profile, in one list. Lire searches them on a schedule and reads the indexers' latest releases in between (RSS sync), until it finds them.
- **Calendar.** Release dates of the volumes to come, by month or as an agenda.
- **Quality profiles.** Preferred formats, a cutoff and upgrades, digital release or scan, minimum seeders and size limits per volume. Release profiles require, ignore or prefer terms.
- **Honest counts.** "12 of 12" only when the total is proven for the language you read; "70 of 78 known" otherwise. Books without a number (one-shots, guides) are counted apart, and a guide is never mistaken for the series it is about.

### Find and fetch

- **Finds the series, whatever you type.** AniList for the canonical record, Kitsu to recover from typos, MangaDex for French titles and French synopses.
- **Understands release names.** A tested parser turns titles into volume sets (`T01-T41`, `(01-41+)`, `Tome 12 + 3HS`, `v01-v12`, lists, counts), spots editions, and leaves out chapters, art books, other languages and unreadable formats, telling you why.
- **Plans the cheapest complete download.** A weighted set cover picks the fewest, healthiest releases (official digital editions and CBZ first) that cover every volume you do not own yet.
- **Interactive search.** Every release found for a series, what Lire read in its name, why it was kept or rejected, and a manual grab when you know better.
- **Never leaves a download stuck.** A watchdog replaces downloads that have not moved for hours with the best available release covering the same volumes. It never deletes anything: the stalled download is paused in qBittorrent, tagged `lire-stalled`, and its release is blocklisted for a while.
- **Pick the language of your volumes.** Each series shows what exists ("Available in FR 43 · EN 41 · JP 12"); your choice is remembered. Every language gets its own folder and its own library in the reader, created automatically, so editions never mix.
- **Comics and BD too.** Same flow for comics and Franco-Belgian albums.

### Import and keep tidy

- **One import pipeline.** A finished download is packed (loose images become one CBZ per volume), renamed into a clean series folder when "Rename and tidy volumes on import" is on, scanned by Kavita or Komga, and recorded in the history.
- **Upgrades without loss.** The file an upgrade replaces is set aside until the better one is in the library.
- **Tidy the existing library.** Lire proposes a plan (what moves where) that you review before anything is touched.
- **Activity.** The queue (pause, resume, recheck, priority, remove), the history of every grab, import, upgrade, rename and failure, and the blocklist.

### Read

- **Shows the answer as a shelf.** Owned, on the way, planned, missing and dead volumes read at a glance, before any text.
- **Picks up where you left off.** The library opens on a "Continue reading" row (per account): one tap and the reader (Kavita or Komga) opens at your page. The detail sheet lists every volume: pick one, slide to a page, and the reader opens right there.
- **Kavita, Komga or both.** With both set up, each person picks where they read from the account menu ("Read in: Kavita | Komga"); links, resume points, progress, stats and the year in review follow that choice.
- **Helps you find the next one.** Trending and all-time favourite manga from AniList, and for comics a curated list of essentials plus the latest releases on your indexers.
- **AniList lists.** A reader links a public AniList user name: what they are reading or planning is offered, or requested automatically.
- **Year in review.** Pages, volumes, series, genres and the busiest month of a reader's year.

### Share and run

- **Accounts for friends, with requests.** The admin creates accounts in one tap (each gets a twin account in Kavita and in Komga). A member's download is a request an admin approves or refuses; trusted members skip the queue. Members see a short interface: Library, Search, Requests and a notification bell.
- **Notifications.** What happened to your requests; for admins, grabs, upgrades, failures and new requests, each of which can be switched off.
- **Settings in the app.** Media management, profiles, indexers, download client, lists, notifications, general, interface. `lire.env` gives the defaults; changes apply without a restart and secrets never go back to the browser.
- **System.** Status and health checks, background tasks you can run on demand, database backups and restore, events, the log, and an API key for scripts.
- **French and English interface**, switchable at any time. Synopses come in your language: French from MangaDex, English from AniList, and an optional local LLM (Ollama) translates the rest.
- **Made for the couch.** An installable PWA designed on an iPad: a sidebar on iPad and desktop, a tab bar on phones, 44 px touch targets, keyboard support, reduced motion, WCAG AA contrast on a dark surface, and no state told by colour alone.

## Screenshots

Every screenshot uses made-up data.

| | |
| --- | --- |
| <img src="docs/screenshots/en-monitor.jpg" alt="Series: posters with what is owned and what is missing" width="440"> | <img src="docs/screenshots/en-volumes.jpg" alt="A series volume by volume" width="440"> |
| <img src="docs/screenshots/en-wanted.jpg" alt="Wanted: missing volumes" width="440"> | <img src="docs/screenshots/en-calendar.jpg" alt="Calendar of the volumes to come" width="440"> |
| <img src="docs/screenshots/en-activity.jpg" alt="Activity: queue and history" width="440"> | <img src="docs/screenshots/en-settings.jpg" alt="Settings" width="440"> |

<table>
  <tr>
    <td><img src="docs/screenshots/en-search.jpg" alt="Search" width="440"></td>
    <td><img src="docs/screenshots/en-library.jpg" alt="Library" width="440"></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/screenshots/en-details.jpg" alt="Series details with reading progress" width="440"></td>
  </tr>
</table>

## How it works

```mermaid
flowchart LR
  U[You] -->|"Berserk"| L(Lire)
  L -->|titles, synopsis| M[AniList · Kitsu · MangaDex]
  L -->|search every alias| P[Prowlarr]
  P --> T[(Your indexers)]
  L -->|parse, plan, add| Q[qBittorrent]
  Q -->|files per series| D[(Library folder)]
  L -->|scan, covers, progress| K[Kavita and/or Komga]
  K --> D
  U -->|read| K
```

1. **Resolve** the series and gather every alias (French, English, romaji, synonyms).
2. **Search** Prowlarr with the best few aliases in parallel and merge the results.
3. **Parse** each release (`app/parse.py`): series match, edition, format, language, volumes.
4. **Plan** (`app/plan.py`): weighted greedy cover of the missing volumes, then prune redundant picks; implausible volume numbers are capped against the known count.
5. **Grab**: downloads go to qBittorrent with a per-series save path and tags, and the watchdog swaps stalled ones.
6. **Import** (`app/importer.py`): pack, rename, set the replaced file aside, ask Kavita and/or Komga to scan, write the history, notify.
7. **Monitor** (`app/monitor.py`): refresh each series (files, metadata, release dates), search what is wanted on a schedule, read the indexers' latest releases in between.

## Requirements

| Piece | Role |
| --- | --- |
| Docker + Compose | Runs Lire |
| [Prowlarr](https://prowlarr.com/) | Searches the indexers you configure |
| [qBittorrent](https://www.qbittorrent.org/) | Download client, Web UI enabled |
| [Kavita](https://www.kavitareader.com/) 0.8+ and/or [Komga](https://komga.org/) 1.x | Library and reader: one library for manga, optionally one for comics |
| [Ollama](https://ollama.com/) (optional) | Translates synopses that exist in only one language |
| Google Books API key (optional) | Release dates for the calendar: requests without a key are refused. The key is free: in the [Google Cloud console](https://console.cloud.google.com/) create a project, enable "Books API" (APIs & Services > Library), then Credentials > Create credentials > API key, restricted to the Books API. Paste it in Settings > Lists and press "Test the key" |

qBittorrent, the reader(s) and Lire must see the same folders: qBittorrent writes to them, Kavita and Komga read them, Lire mounts them to delete series cleanly.

## Quick start

```bash
git clone https://github.com/Joopinhontas/lire.git
cd lire
cp lire.env.example lire.env && chmod 600 lire.env
# fill in LIRE_PASSWORD, SESSION_SECRET, the Prowlarr / qBittorrent / Kavita URLs and keys
echo "MANGA_DIR=/srv/media/manga"   >> .env    # host folders shared with qBittorrent and Kavita
echo "COMICS_DIR=/srv/media/comics" >> .env
docker compose up -d
```

The prebuilt image runs on amd64 and arm64 (Raspberry Pi, most NAS). Pin a version with `LIRE_VERSION=1.0.0` in `.env`, or build from source with `docker compose up -d --build`.

Open `http://localhost:8160` and sign in as `admin` with `LIRE_PASSWORD`. On first start Lire lists the series already in your Kavita libraries under **Series**, unmonitored: nothing is searched or downloaded until you monitor a series or ask for one. Upgrading from 2.3 needs nothing: the database is migrated on first start and your followed series become monitored series.

To reach it from elsewhere, set `LIRE_BIND=0.0.0.0:8160` in `.env` and put it behind your HTTPS reverse proxy (Lire sets its own CSP and security headers; let the proxy add HSTS).

### Configuration

Connections and secrets live in `lire.env`; [`lire.env.example`](lire.env.example) documents each variable. Most of them only set a default: **Settings** in the app shows every option, where its value comes from, and saves changes without a restart. The ones people usually touch:

| Variable | Default | Meaning |
| --- | --- | --- |
| `KAVITA_LIBRARY` / `KAVITA_COMICS_LIBRARY` | `Mangas` / `Comics & BD` | Kavita library names |
| `MANGA_SAVE_ROOT` / `COMICS_SAVE_ROOT` | `/data/manga` / `/data/comics` | Save folders as qBittorrent sees them |
| `KAVITA_MANGA_ROOT` / `KAVITA_COMICS_ROOT` | `/manga` / `/comics` | The same folders as Kavita sees them |
| `PROWLARR_CATEGORIES` | `7000` | Categories searched |
| `MANGA_CATEGORIES` / `COMICS_CATEGORIES` | `7030` | Categories a release must carry to count (your indexer's own ids if it has dedicated ones) |
| `KAVITA_PUBLIC_URL` | `KAVITA_URL` | Address readers open |
| `KOMGA_URL` / `KOMGA_API_KEY` | empty | Komga, instead of Kavita or next to it (see below) |
| `DEFAULT_READER` | `kavita` | Reader of the accounts that have not picked one |
| `OLLAMA_URL` | empty | Enables synopsis translation |
| `MEMBER_APPROVAL` | `true` | Members' downloads wait for an admin's approval |
| `WANTED_SEARCH_HOURS` / `WANTED_SEARCH_MAX` | `24` / `3` | Hours between two automatic searches of a series, and series searched per pass |
| `RSS_SYNC_MINUTES` | `30` | Minutes between two reads of the indexers' latest releases |
| `GOOGLE_BOOKS_API_KEY` | empty | Release dates for the calendar |
| `FOLLOW_INTERVAL_HOURS` | `12` | Hours between two reads of the AniList lists linked by readers |
| `STALL_HOURS` / `BLACKLIST_DAYS` | `6` / `14` | When a download counts as stalled, and how long its release stays blocklisted |
| `LOG_LEVEL` | `INFO` | Level of the log shown in System |

### Download clients

qBittorrent stays the default, and Lire can drive any number of clients side by side: **Settings > Download > Download clients** adds, tests, enables, orders and removes them. Each one has its address, login, a category and a save folder per shelf (as that client sees them; empty fields use the defaults of the page and of Media management) and a priority: a release goes to the first enabled client of its protocol. Passwords and API keys are write-only.

| Client | Protocol | What it cannot do |
| --- | --- | --- |
| qBittorrent | torrent | Everything works, as before |
| Transmission | torrent | Renames only within the same folder: a file that would leave it keeps its name; no tags of its own (Lire keeps them) |
| Deluge (Web UI) | torrent | No tags of its own: Lire keeps them |
| rTorrent / ruTorrent (XML-RPC, `/RPC2`) | torrent | No rename, no move, no queue order, never deletes files |
| SABnzbd | usenet | No recheck; Lire renames on disk, nothing seeds |
| NZBGet | usenet | No recheck, never deletes files |

The page lists the same limits per client, and Activity only offers the actions a download's client can do. Usenet results show up in searches once a usenet client is enabled; seeders and minimum-seeder rules do not apply to them. In the usenet client, point each category to a subfolder of its shelf (for example `/data/manga/.usenet`): when a job is done Lire moves it into the series folder, never overwriting anything. A database from 2.4 keeps working: its `QBIT_*` settings become the first client, and a qBittorrent client whose address, login or password is left empty keeps following them. SABnzbd checks host names: add the name Lire uses to reach it to its `host_whitelist`.

### AniList

Nothing to configure: a reader opens **My AniList** in the account menu and gives a public AniList user name. Lire shows what they are reading or planning that is not in the library yet, and can request it automatically (for members, through the approval queue).

### Manual import

When Lire cannot read a file name (no volume number, chapters, a release folder at the root of a shelf), the file stays where it is and shows up in **Activity > Manual import** (also in the navigation, and linked from the tidy plan). Each file comes with Lire's guess: series, volume or special, shelf, edition. Correct it (a series Lire knows, one found on AniList, or a new folder), check the name it will get and what is in the way, then import one file or a whole selection; for a selection the volume numbers are read from each name. A name already taken gives a `+2` duplicate; a volume already owned is only replaced when you tick it, and the old file is set aside with the `.replaced` suffix, never deleted. Files a torrent holds move through qBittorrent so they keep seeding (a move out of the torrent's folder is refused). Reading progress is kept, Kavita rescans, the history records the import, and the series chosen for a release name is remembered for the next one. **Browse a folder** lists every book of any folder of your shelves, and nothing outside them.

### API key

**Settings > General** creates an API key. Sent in the `X-Api-Key` header, it opens a documented subset of the API (series, wanted, calendar, queue, history, system status) to your scripts and dashboards; the list of endpoints is shown next to the key. The key is stored hashed and can be revoked at any time.

### Notifications (Discord, Telegram, ntfy, email...)

**Settings > Notifications** holds the connections, like Sonarr's Connect: Discord, Telegram, ntfy, Gotify, Pushover, Slack, email (SMTP) and a generic webhook. Each one picks its events (grabbed, imported, upgraded, renamed, download stuck, source set aside, series deleted, download removed, request created, approved or refused, health problem and its end) and has a **Test** button. Messages are short, in the interface language set in Settings (French by default), with the series, the volumes and a link to Lire when `PUBLIC_URL` is set. They leave in the background: a 10 s timeout, three tries (15 s then 90 s apart) when the service does not answer, then a warning in **System > Events**; an import never waits for them. Secrets (tokens, webhook addresses, SMTP password) are write-only.

A reader may also get their own news (request approved or refused, requested volumes arrived) on their own ntfy topic or Discord webhook, from **My notifications** in the account menu. The ntfy server is the one set in Settings (`READER_NTFY_SERVER`, https://ntfy.sh by default) and this option can be switched off.

The generic webhook receives a JSON `POST` (with `Authorization: Bearer <token>` when a token is set):

```json
{"app": "lire", "version": "2.6.0", "event": "grabbed", "title": "Download started",
 "message": "Berserk, volumes 7-9\nBerserk T07-09 [CBZ]", "url": "https://lire.example.org/#/activite",
 "at": "2026-12-12T09:49:04Z", "series": "Berserk", "volumes": "7-9", "release": "Berserk T07-09 [CBZ]",
 "details": {"kind": "manga", "lang": "fr"}}
```

`event` is one of `grabbed`, `imported`, `upgraded`, `renamed`, `failed`, `blocklisted`, `deleted`, `removed`, `request_created`, `request_approved`, `request_refused`, `health_issue`, `health_restored` or `test`; `url` is `null` without `PUBLIC_URL`.

### More than one language

French is the default, but a series can be fetched in English, Japanese (raw), Spanish, Italian or German too. Lire reads language tags in release titles; for indexers whose releases carry no tag, declare their language with `INDEXER_LANGS=5:en` (Prowlarr indexer ids) or `CATEGORY_LANGS` (category ids). Non-default languages go to `manga-lang/<code>` next to your manga folder: mount it in Kavita (and Komga) as `/manga-lang` (and `comics-lang` as `/comics-lang`) and Lire creates "Mangas EN", "Mangas JP"… in each reader on first use and opens them to every account.

### Komga (instead of Kavita, or next to it)

Lire drives [Komga](https://komga.org/) like Kavita: library and owned volumes, scans, covers (AniList artwork pushed as the series poster), reading progress, "Continue reading", mark as unread, progress kept across a tidy, stats and year in review, twin accounts from the Accounts page, and one library per language. Set `KOMGA_URL` (with `/komga` if Komga runs with `SERVER_SERVLET_CONTEXT_PATH=/komga`) and either `KOMGA_API_KEY` (an API key of a Komga administrator) or `KOMGA_USER` / `KOMGA_PASSWORD`; everything is also in **Settings > Media**, with a test button.

- **Both readers at once**: they index the same folders. Each person switches from the account menu; `DEFAULT_READER` (or Settings) is the reader of everyone who has not chosen. Ownership (what Lire counts as downloaded) is read from Kavita when it is set up, from Komga otherwise; scans, new libraries, covers and accounts reach both.
- **Different paths or names**: `KOMGA_MANGA_ROOT`, `KOMGA_COMICS_ROOT`, `KOMGA_LIBRARY` and `KOMGA_COMICS_LIBRARY` default to the Kavita values.
- **Differences**: Komga scans a whole library, not one folder, so an import rescans the library that holds it. Komga never reads loose images, so there is nothing to switch off there (Lire still packs them into CBZ). Lire does not use Kavita's reading profiles, so there is nothing to port; Komga keeps its own reading direction per series. Komga only lets an account create its own API keys: Lire creates each twin with a password, mints the key with it, and for an account that already existed in Komga it takes the key from that person's Komga session the first time they open Lire with Komga signed in.

### Kavita or Komga inside Lire (optional, nice on iPad)

If Kavita runs with the base URL `/kavita/` (Komga with `SERVER_SERVLET_CONTEXT_PATH=/komga`) and your proxy serves it under Lire's own host, set `PUBLIC_URL` and Lire opens the reader in the same installed app instead of a new tab:

```nginx
location /kavita/ {
    proxy_pass http://kavita:5000;
    proxy_set_header Host $host;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
}

location /komga/ {
    proxy_pass http://komga:25600;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_http_version 1.1;
    proxy_buffering off;                       # Komga's live updates (server-sent events)
    # Optional, for both locations: a "back to Lire" button on the reader's pages. It also finishes Lire's
    # single sign-on into Komga (see below), so keep it on /komga/ when you use SSO.
    proxy_set_header Accept-Encoding "";
    sub_filter_once on;
    sub_filter '</body>' '<a id="lire-back" href="/" aria-label="Back to Lire">Lire</a><link rel="stylesheet" href="/static/kavita-overlay.css?v=1"><script src="/static/kavita-overlay.js?v=1" defer></script></body>';
}
```

Give Komga `SERVER_FORWARD_HEADERS_STRATEGY=framework` so it builds its sign-in addresses with the public host and scheme.

### Single sign-on

Lire and Kavita can share one login through any OpenID Connect provider (Pocket ID with passkeys works well for a home server):

1. In the provider, create two clients: Lire, with the callback `<PUBLIC_URL>/api/auth/oidc/callback`, and Kavita, with `<Kavita URL>/signin-oidc`.
2. Set `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` and `OIDC_NAME` in `lire.env`.
3. Enable OpenID Connect in Kavita (Admin settings), with the same provider; Kavita links existing accounts by email, so give each person the same email in both.

Password accounts keep working. People known to the provider get a Lire account on their first sign-in. With Pocket ID and `POCKET_ID_API_KEY`, the Accounts page also creates each friend's sign-in account and hands you a one-time enrolment link to send them, and signing in to Lire signs in to Kavita in the same step. When Kavita is served under Lire's domain, Lire links each reader's progress automatically the first time they open Kavita.

**Komga** joins the same sign-in when it is served under Lire's domain (`/komga/` above, with the overlay lines):

1. In the provider, create a third client, Komga, with the callback `<PUBLIC_URL>/komga/login/oauth2/code/pocketid` (the last part is the registration id below). In Pocket ID, turn on "Skip consent" for the Lire and Komga clients (otherwise each person confirms "Sign in to Komga?" once).
2. Give Komga the provider (Spring Boot settings, as environment variables):
   ```
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_PROVIDER=pocketid
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_CLIENT_ID=<client id>
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_CLIENT_SECRET=<client secret>
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_CLIENT_NAME=Pocket ID
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_SCOPE=openid,email,profile
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_AUTHORIZATION_GRANT_TYPE=authorization_code
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_REDIRECT_URI={baseUrl}/{action}/oauth2/code/{registrationId}
   SPRING_SECURITY_OAUTH2_CLIENT_PROVIDER_POCKETID_ISSUER_URI=<OIDC_ISSUER>
   SPRING_SECURITY_OAUTH2_CLIENT_PROVIDER_POCKETID_USER_NAME_ATTRIBUTE=sub
   ```
3. Nothing to set in Lire: it sees the provider in Komga and chains the sign-ins.

One click on the sign-in button then opens a Lire session and a Komga session (and Kavita's, when it is set up too): Lire signs in, sends the browser through Komga's own sign-in (silent, the provider session is fresh), and Komga's page sends it back to Lire. Komga finds people by their verified email, the way Kavita does: Lire creates each Komga twin under the email the provider gives (`<name>@lire.invalid` for accounts made from the Accounts page), so leave Komga's `KOMGA_OAUTH2_ACCOUNT_CREATION` off. When the Komga session has expired, opening a book from Lire signs in again the same way and lands on the book.

### On an iPad

Open Lire in Safari, tap Share, then **Add to Home Screen**. It runs full screen like an app, and Kavita or Komga opens inside it when the location above is set.

### On a NAS (Unraid, TrueNAS SCALE, Synology)

The image is built for amd64 and arm64. Whatever the NAS, the one rule is that qBittorrent, Kavita and Lire see the same manga and comics folders: `MANGA_SAVE_ROOT` and `COMICS_SAVE_ROOT` are those folders as qBittorrent sees them, `KAVITA_MANGA_ROOT` and `KAVITA_COMICS_ROOT` as Kavita sees them, and Lire mounts them at `/library/manga` and `/library/comics` (plus `/library/manga-lang` and `/library/comics-lang` for other languages). Keep `/state` on persistent storage.

- **Unraid**: copy [`templates/lire.xml`](templates/lire.xml) to `/boot/config/plugins/dockerMan/templates-user/`, then pick it in Docker > Add Container. It sets the mounts, the hardened container options and every variable, secrets masked.
- **TrueNAS SCALE**: install `ghcr.io/joopinhontas/lire:latest` as a custom app, with host paths for `/state` and the library folders, and the variables of `lire.env.example`.
- **Synology Container Manager**: create a project from the `docker-compose.yml` of this repository, with `MANGA_DIR` and `COMICS_DIR` set to your folders and your `lire.env` next to it.

## Security

- Sessions: HMAC signed `__Host-` cookie, `HttpOnly`, `SameSite=Lax`, revoked on password reset.
- Passwords hashed with scrypt; login throttled per IP and per username, with constant time checks.
- CSRF header on every write, admin only routes, per user rate limits on searches.
- Secrets saved from Settings are write-only, and API keys of other services stay out of logs and URLs.
- Strict CSP, COOP, CORP, `Permissions-Policy`, `no-referrer`.
- Container: read-only root, every capability dropped, `no-new-privileges`, unprivileged user, pinned and audited dependencies.

Found a vulnerability? Open a private [security advisory](https://github.com/Joopinhontas/lire/security/advisories/new) rather than an issue.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt pytest
pytest -q
```

The test suite runs on realistic release names (`tests/fixtures`). When a title is parsed wrong, add it to `tests/test_parse.py` first, then fix the parser. The frontend is plain ES modules in `app/static`, no build step; interface strings live in `app/static/i18n.js` and the two dictionaries it merges, and must exist in both languages (`node tests/i18n_parity.mjs`, run by the tests). Design principles are in [`docs/DESIGN.md`](docs/DESIGN.md).

## Roadmap

What comes next is tracked in [issues](https://github.com/Joopinhontas/lire/issues): more English release fixtures, more interface languages, other download clients, and metadata pushed into Kavita. Ideas and questions are welcome in [Discussions](https://github.com/Joopinhontas/lire/discussions).

If Lire saves you an evening of sorting volumes by hand, a star helps other readers find it.

## Responsible use

Lire is a library manager. It hosts no content, ships with no indexer and points to no source: it only talks to the services you configure yourself. You are responsible for using it with sources and content you have the right to access under the laws that apply to you. Please support the authors and publishers whose work you enjoy, and buy the books you love.

## License

[PolyForm Noncommercial 1.0.0](LICENSE). Free to use, study, modify and share for any noncommercial purpose: personal use, hobby projects, research, education, charities, public institutions. Selling it, hosting it as a paid service or using it inside a commercial product requires a separate license: open an issue to ask.

This is a source-available license, not an OSI-approved open source one. That is deliberate: the project stays a gift to readers rather than raw material for someone else's paid service.
