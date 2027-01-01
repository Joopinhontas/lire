# Lire guide

[Back to the README](../README.md) · **English** · [Français](guide.fr.md)

Everything to set up and run Lire, one topic per section. New here? Start with the [quick start](../README.md#quick-start).

**Contents**

- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Configuration](#configuration)
- [Download clients](#download-clients)
- [Books and audiobooks](#books-and-audiobooks)
- [Magazines](#magazines)
- [More than one language](#more-than-one-language)
- [Komga (instead of Kavita, or next to it)](#komga-instead-of-kavita-or-next-to-it)
- [Kavita or Komga inside Lire (optional, nice on iPad)](#kavita-or-komga-inside-lire-optional-nice-on-ipad)
- [Single sign-on](#single-sign-on)
- [Notifications (Discord, Telegram, ntfy, email...)](#notifications-discord-telegram-ntfy-email)
- [Import my library](#import-my-library)
- [Manual import](#manual-import)
- [Volumes on paper](#volumes-on-paper)
- [AniList](#anilist)
- [API key](#api-key)
- [On an iPad](#on-an-ipad)
- [On a NAS (Unraid, TrueNAS SCALE, Synology)](#on-a-nas-unraid-truenas-scale-synology)
- [Updating](#updating)
- [Security](#security)
- [Development](#development)

---

## How it works

```mermaid
flowchart LR
  U[You] -->|"Berserk, Dumas, Phrack"| L(Lire)
  L -->|records, synopsis| M[AniList · MangaDex · Open Library · Wikidata]
  L -->|search every alias| P[Prowlarr]
  P --> T[(Your indexers)]
  L -->|parse, plan, add| Q[Download client]
  L -->|free books and magazines| F[Gutenberg · LibriVox · publishers]
  Q -->|files per series or work| D[(Library folders)]
  F --> D
  L -->|scan, covers, progress| K[Kavita · Komga · Audiobookshelf]
  K --> D
  U -->|read or listen| K
```

1. **Resolve** the series and gather every alias (French, English, romaji, synonyms).
2. **Search** Prowlarr with the best few aliases in parallel and merge the results.
3. **Parse** each release (`app/parse.py`): series match, edition, format, language, volumes. An automatic search leaves out what is not the volume you want: an edition with its own numbering (Perfect, Master, VIZBIG...), a light novel, a sample, a language you did not ask for, or a single comic issue ("Title 002 (2019)", "Title #2"). The interactive search still lists them, with the reason.
4. **Plan** (`app/plan.py`): weighted greedy cover of the missing volumes, then prune redundant picks; implausible volume numbers are capped against the known count.
5. **Grab**: downloads go to qBittorrent with a per-series save path and tags, and the watchdog swaps stalled ones.
6. **Import** (`app/importer.py`): pack, rename, set the replaced file aside, ask Kavita and/or Komga to scan, write the history, notify.
7. **Monitor** (`app/monitor.py`): refresh each series (files, metadata, release dates), search what is wanted on a schedule, read the indexers' latest releases in between.

**From one series to the next.** At the end of a manga series page, *In the same universe* shows its prequels, sequels, side stories and spin-offs, and *You might like* what its readers recommend on AniList. Each one says whether it is in the library, followed or requested. AniList's answer is kept for a week.

**When a service does not answer.** Lire says which one and why (not answering, too many requests, access refused, a sign-in page instead of the service). While Kavita or Komga does not say what it holds, a series page shows the volumes last known, chooses nothing for you and downloads nothing: a silent reader never counts as an empty library. An indexer that answers "too many requests" to a download link is asked again a little later, up to three times, in background downloads. When an indexer gives only its first results, the page says that the list may be cut short: Lire reads the next pages of the indexers that have pages (up to 500 results per search).

## Requirements

| Piece | Role |
| --- | --- |
| Docker + Compose | Runs Lire |
| [Prowlarr](https://prowlarr.com/) | Searches the indexers you configure |
| [qBittorrent](https://www.qbittorrent.org/) (or Transmission, Deluge, rTorrent, SABnzbd, NZBGet) | Download client, Web UI enabled |
| [Kavita](https://www.kavitareader.com/) 0.8+ and/or [Komga](https://komga.org/) 1.x | Library and reader: one library per kind (manga, comics, books, magazines) and per language, created by Lire |
| [Audiobookshelf](https://www.audiobookshelf.org/) 2.26+ (optional) | Audiobooks: library, matching (Audible data) and listening. Without it, no audio option shows |
| [Ollama](https://ollama.com/) (optional) | Translates synopses that exist in only one language |
| Google Books API key (optional) | Release dates for the calendar: requests without a key are refused. The key is free: in the [Google Cloud console](https://console.cloud.google.com/) create a project, enable "Books API" (APIs & Services > Library), then Credentials > Create credentials > API key, restricted to the Books API. Paste it in Settings > Lists and press "Test the key" |

qBittorrent, the reader(s) and Lire must see the same folders: qBittorrent writes to them, Kavita and Komga read them, Lire mounts them to delete series cleanly. The one exception is a torrent client with [a folder of finished downloads](#a-client-on-another-machine-or-downloads-kept-apart).

Lire needs an administrator's key or account in each reader. It creates a library with the first download that needs it, once the folder is mounted, and finds libraries by their name. It never changes, renames or moves a library you made: when yours has another name or stands on another path than Settings say, **System** and the **Test** button say which one, and what to correct.

Removing a member from Lire also removes the accounts Lire created for them in the readers. An account that existed before is never touched: Lire tells you where one is left, so you can remove it there.

## Configuration

Connections and secrets live in `lire.env`; [`lire.env.example`](../lire.env.example) documents each variable. Most of them only set a default: **Settings** in the app shows every option, where its value comes from, and saves changes without a restart. The ones people usually touch:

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
| `BOOK_READER` | empty | Reader of the books for everyone, `kavita` or `komga`; empty: the same as everything else |
| `OLLAMA_URL` | empty | Enables synopsis translation |
| `MEMBER_APPROVAL` | `true` | Members' downloads wait for an admin's approval |
| `WANTED_SEARCH_HOURS` / `WANTED_SEARCH_MAX` | `24` / `3` | Hours between two automatic searches of a series, and series searched per pass |
| `RSS_SYNC_MINUTES` | `30` | Minutes between two reads of the indexers' latest releases |
| `GOOGLE_BOOKS_API_KEY` | empty | Release dates for the calendar |
| `FOLLOW_INTERVAL_HOURS` | `12` | Hours between two reads of the AniList lists linked by readers |
| `ANILIST_CLIENT_ID` | Lire's own | AniList application through which readers [send their progress](#anilist); the id is public. To offer no sending at all, empty the field in **Settings > Libraries > Lists** |
| `GRAB_MAX` | `60` | Most files one download may ask for (1 to 400). Reading their links takes as long as the indexer's rate limit needs (100 files, one every 4 s: about 7 minutes). **Download** of several files on a series page, approving a member's request and **Search missing** go on in the background and the page can be left: the result, with the reason of each file that could not be sent, comes on the page or in the notifications. A restart of Lire drops what it had not sent yet; a request being approved then goes back to pending |
| `STALL_HOURS` / `BLACKLIST_DAYS` | `6` / `14` | When a download counts as stalled, and how long its release stays blocklisted |
| `UPDATE_CHECK` | `true` | Tell admins when [a new version](#updating) is out |
| `LOG_LEVEL` | `INFO` | Level of the log shown in System |

## Download clients

qBittorrent stays the default, and Lire can drive any number of clients side by side: **Settings > Downloads > Download clients** adds, tests, enables, orders and removes them. Each one has its address, login, a category and a save folder per shelf (as that client sees them; empty fields use the defaults of the page and of Media management) and a priority: a release goes to the first enabled client of its protocol that answers. A client that stops answering only holds back its own downloads: they stay in the list as Lire last saw them, marked as such, and the other clients go on. Passwords and API keys are write-only.

| Client | Protocol | What it cannot do |
| --- | --- | --- |
| qBittorrent | torrent | Everything works, as before; its tags [can be kept by Lire](#lires-tags-in-qbittorrent) |
| Transmission | torrent | Renames only within the same folder: a file that would leave it keeps its name; no tags of its own (Lire keeps them) |
| Deluge (Web UI) | torrent | No tags of its own: Lire keeps them |
| rTorrent / ruTorrent (XML-RPC, `/RPC2`) | torrent | No rename, no move, no queue order, never deletes files |
| SABnzbd | usenet | No recheck; Lire renames on disk, nothing seeds |
| NZBGet | usenet | No recheck, never deletes files |

The page lists the same limits per client, and Activity only offers the actions a download's client can do. Usenet results show up in searches once a usenet client is enabled; seeders and minimum-seeder rules do not apply to them. In the usenet client, point each category to a subfolder of its shelf (for example `/data/manga/.usenet`): when a job is done Lire moves it into the series folder, never overwriting anything; a job it cannot move (a folder Lire does not see, no permission) shows the reason in Activity. A database from 2.4 keeps working: its `QBIT_*` settings become the first client, and a qBittorrent client whose address, login or password is left empty keeps following them. SABnzbd checks host names: add the name Lire uses to reach it to its `host_whitelist`.

### Lire's tags in qBittorrent

Lire writes what it knows of a torrent as tags: `lire`, the series (`lire-105398`), the language, `lire-picked`, `lire-scanned`... **Keep Lire's tags out of qBittorrent**, in the settings of a qBittorrent client, leaves only `lire` there and keeps the rest in Lire's database, as for the clients without tags. Off by default.

- Turning it on copies the tags into the database, checks them there, takes them off the torrents, then, about two minutes later, deletes those names if no torrent carries them any more. Tags that are not shaped like Lire's are never touched, those of **Tags added to every download** included. One of yours with that shape (`lire-2025`) is taken for Lire's on a torrent that carries `lire`, and only there. Turning it off writes them back.
- Cut short, or refused by the client, nothing is lost: Lire goes on with what it knows, tries again every hour, and System > Status says so. A proxy that filters the client has to allow `torrents/addTags`, `torrents/removeTags`, `torrents/tags` and `torrents/deleteTags`.
- `lire` stays because it says that a torrent is Lire's: put it on a torrent to hand it over, take it off to take the torrent back.
- The other tags can no longer be read or corrected in qBittorrent. If the database is lost, only `lire` is left. If it is restored from a backup, everything Lire recorded after that backup is gone: torrents added since show only `lire`, and volumes imported since are imported again. A backup made before the setting was turned on holds none of the tags: after restoring it, every torrent, old ones included, is left with `lire` alone. For these torrents Lire no longer knows the series, the language, or that they were already imported. It then takes the finished ones for new: they are announced again, a file you renamed gets Lire's name back, and with a folder of finished downloads a volume you deleted comes back. Back the database up often, or leave this off.
- Removing the client from Lire forgets its tags too, and an older version of Lire does not know the setting: turn it off first, and wait until the tags are back. A script that saves the client through the API without `tags_in_lire` turns it off too, and the tags are written back.

### A client on another machine, or downloads kept apart

By default a client saves straight into the library. When it cannot (a seedbox whose finished files are synchronised home) or should not (downloads and library kept apart, as Sonarr and Radarr do), open **Folders of finished downloads** in the settings of a torrent client and give, for each shelf, the folder where **Lire** finds the finished files. It is the same place as the save folder of that shelf, seen from Lire: `/downloads/manga/Berserk` on the client is `/completed/manga/Berserk` in Lire. Other languages use the sibling folder, as in the library (`/completed/manga-lang/en`). Mount it in Lire, read-only if you like (hard links need the library and this folder under one mount, writable); a folder inside the library is refused. **Test** says when Lire cannot see it.

- Once a torrent is finished, Lire waits until each of its files is there at the size the client gives. Until then Activity shows "Waiting for the files". A synchronisation that leaves files out (`.nfo`...) keeps it waiting: skip those files in the client, or synchronise them too. It should write under a temporary name until a file is whole, as rsync and Syncthing do.
- The files then go into the series folder, by a hard link when both folders are under one mount of Lire's container, by a copy otherwise (the stock compose file mounts each shelf on its own, so it copies). A hard link also needs a disk that knows them, and files Lire's user owns or may write. While a large copy runs, renaming and uploads wait, and a series cannot be deleted. Nothing is overwritten, and the originals are never renamed, moved or deleted: seeding goes on untouched.
- Renaming, upgrades and packs then work on the library's files only. A volume you rename or delete there does not come back.
- Deleting a series in Lire or removing a download takes its torrents out of the client but leaves their files in the client's folder.
- Turned on for a client that already saved into the library, it leaves the torrents Lire already imported as they were: let the downloads under way be imported before you set it. A torrent added there by hand cannot be told from one kept apart: move it to another folder first, or its library file keeps its name for as long as the torrent is in the client.
- **Torrents imported earlier from the copy of a script** count as saved into the library too: deleting their series, or removing them with their files, still deletes the client's files, as before. To keep those, take the torrent out of the client yourself first, without its files.
- Shelves that share a save folder, as books and audiobooks do by default, share the completed folder set for one of them.
- Once the folder is emptied again, the files of the torrents Lire placed or grabbed with it are still left alone. A cross-seed of one is too, as long as that one stays in the client. A torrent added by hand and never picked in Lire is not: it counts again as saved into the library.
- A torrent added by hand is imported once its release is picked, by you or by the search of a monitored series. It has to be saved in its series folder on the client, with the shelf's category: nothing is downloaded again. Saved elsewhere, or without that category on a client that has them, it stays out and Lire says why when you pick it: on a client with this folder set, Lire moves no torrent of that shelf, nor one that has no category and is outside all its save folders. Until you put it right, the volume counts as missing. As long as Lire has not taken it, a library file with the very same name and folder keeps its name.
- Filled by mistake for a client that does save into the library, it keeps its downloads waiting. Empty it: they are imported from the library, under the names the client gave them.
- Empty, the default, changes nothing.

## Books and audiobooks

Books work like series, with one book per page. **Search > Books** finds works and authors (Open Library first, Google Books when Open Library has nothing), with the editions that exist in your language. A book page shows one tile per format: **Ebook**, and **Audiobook** once Audiobookshelf is set up. Each tile says where the book stands in words and with an icon: in your library, wanted, not out yet, no edition in your language.

- **Want a book**: Lire searches for it every day and grabs it as soon as a release shows up, like a missing volume. A release that may be another book (two titles in its name, an author the catalogue only writes in another alphabet) is never taken on its own: the book page lists it with the tag "To check".
- **Follow an author**: books published from today on are fetched automatically. Ebooks only by default; tick Audiobook in the same sheet to get both. Books you already have are left alone. An author is followed once per language for the whole server: whoever followed them first, a trusted account or an admin can change or stop it, the others see that it is followed.
- **Free books**: public domain ebooks from Project Gutenberg (found through Gutendex) and audiobooks from LibriVox are downloaded straight from them, no indexer needed.
- **One folder per work**: `<Author>/<Title>/`, for the ebook and the audiobook alike, so Audiobookshelf shows both as one item. "Rename and tidy volumes on import" applies to books too.
- **A pack is shared out**: when one release holds several books of a series, each file goes to the folder of its own book, and those books are not searched again. The download keeps its files and goes on seeding; the ones given away get the `.extra` suffix there, so your reader does not list them twice. Only sure matches move; the rest waits in [Manual import](#manual-import). When another program fills the library after the import, or Lire cannot write to it, a book whose file sits in the folder of another book of its series counts as in your library: it is not moved, and not downloaded again.
- **Books another program files** count as in your library whatever the folder is called, as long as the title and the author are both there: `Title (2025)`, Calibre's `Title (12)`, `Last, First/Title`, `Author/Series/Title`, or a single file such as `Author - Title.epub`. Folders that are links are followed. When Lire is not sure (another number, another author, an extract, two books that could claim the file), the book stays wanted. Reading them never changes a file.

Mount the books folder in Lire at `/library/books` (and `/library/books-lang` for other languages), in qBittorrent and in Kavita/Komga, the same way as manga: the commented lines of `docker-compose.yml` show how. Lire creates a **Books** library in Kavita (type Book) and in Komga on first use. Categories: `BOOK_CATEGORIES` (`7000,7020`) and `AUDIOBOOK_CATEGORIES` (`3030`).

**Audiobookshelf.** In **Settings > Libraries > Media**, give its address and an API key (Audiobookshelf 2.26 or later: Settings > API Keys), then press **Test**. Lire creates an Audiobooks library on the books folder (`ABS_BOOKS_ROOT` when Audiobookshelf sees it under another path), set to audiobooks only so ebook folders stay out of it. An Audiobooks library that is already there is used as it is. After an import, Lire flattens what came in (a single m4b, a folder of MP3, CD1/CD2 folders) into the work folder, moving files that still seed through the download client, then asks Audiobookshelf to scan and match the book against Audible. The book page then shows the narrator and the length, and a **Listen** button that opens the book in Audiobookshelf (`ABS_PUBLIC_URL` when browsers reach it at another address). "Continue" on the library mixes what you read and what you listen to.

## Magazines

**Search > Magazines** takes a magazine's name. Lire finds its record (Wikidata and your indexers in parallel), tells you in one line what it found ("21 issues, from #118 to #140, about every two months, in French") and how often it comes out, and you press **Follow**. New issues arrive on their own; **Get the back issues** fetches the old ones, with their count and size shown first.

- **Numbered or dated**: each issue is filed as `Title #130 (2026-03).pdf`, `Title #202603.pdf` for a magazine numbered by date, or `Title #261217 (2026-12-17).pdf` for a weekly, names that Kavita and Komga sort correctly. A double issue goes by its first month: December-January 2026 is `#202512`. One file that holds several numbers keeps them all, `Title #130-131 (2026-07).pdf`, and each of them counts as owned.
- **Trends**: before you type anything, the tab shows the magazines being shared now, by shelf. Covers are those of the latest issue on sale, from the public lists of journaux.fr and newsstand.co.uk.
- **Hors-série** (specials) are their own series, with their own page and their own button, so they never mix with the regular run.
- **Calendar**: the next issue appears on its expected date with a clock, a dotted outline and the word "expected", then "late" once the date has passed.
- **Free magazines**: Paged Out!, PoC||GTFO and Phrack (converted to EPUB) come straight from their publishers, back issues included. An admin can add any other free magazine by the address of its feed; Lire checks it every 12 hours.

Mount the magazines folder at `/library/magazines` (and `/library/magazines-lang`), in qBittorrent and in the readers. Lire creates a **Magazines** library (type Comic in Kavita), one per language. Category: `MAGAZINE_CATEGORIES` (`7010`), plus the press categories of your indexers, read from Prowlarr once a day; a list set in Settings replaces them.

**Magazines shown one by one in Kavita, under odd names?** Kavita was naming them after the title written inside each PDF. The Magazines libraries Lire creates now have this switched off; Lire does not change one that already exists, because Kavita then renames its series and may forget how far each reader was. To do it yourself: in Kavita, open the settings of the Magazines library, turn off "Enable Metadata", save, then scan the library with "force". Leave it on for the Books library: Kavita reads the author and the series of an EPUB there (a PDF book with a wrong title inside is better corrected in Kavita, on its series).

## More than one language

The interface speaks French, English, German, Spanish, Italian and Portuguese: each person picks theirs in the account menu or on the sign-in page, and **Settings > Interface** holds the default. That choice is separate from the language of the books, below.

French is the default, but a series can be fetched in English, Japanese (raw), Spanish, Italian or German too. Lire reads language tags in release titles; for indexers whose releases carry no tag, declare their language with `INDEXER_LANGS=5:en` (Prowlarr indexer ids) or `CATEGORY_LANGS` (category ids). Except for magazines, a release marked with another language's name ("Dutch", "Swedish"...) is never taken automatically, whatever these settings say: force it from the interactive search. Non-default languages go to `manga-lang/<code>` next to your manga folder: mount it in Kavita (and Komga) as `/manga-lang` (and `comics-lang` as `/comics-lang`) and Lire creates "Mangas EN", "Mangas JP"… in each reader on first use and opens them to every account.

## Komga (instead of Kavita, or next to it)

Lire drives [Komga](https://komga.org/) like Kavita: library and owned volumes, scans, covers (AniList artwork pushed as the series poster), reading progress, "Continue reading", mark as unread, progress kept across a tidy, stats and year in review, twin accounts from Settings > Accounts, and one library per language. Set `KOMGA_URL` (with `/komga` if Komga runs with `SERVER_SERVLET_CONTEXT_PATH=/komga`) and either `KOMGA_API_KEY` (an API key of a Komga administrator) or `KOMGA_USER` / `KOMGA_PASSWORD`; everything is also in **Settings > Media**, with a test button.

- **Both readers at once**: they index the same folders. Each person switches from the account menu; `DEFAULT_READER` (or Settings) is the reader of everyone who has not chosen. Books can have their own: `BOOK_READER`, or Settings > Media > Reader for books (Kavita has more text settings, Komga is made for comics). Ownership (what Lire counts as downloaded) is read from Kavita when it is set up, from Komga otherwise; scans, new libraries, covers and accounts reach both.
- **Different paths or names**: `KOMGA_MANGA_ROOT`, `KOMGA_COMICS_ROOT`, `KOMGA_LIBRARY` and `KOMGA_COMICS_LIBRARY` default to the Kavita values.
- **Differences**: Komga scans a whole library, not one folder, so an import rescans the library that holds it. Komga never reads loose images, so there is nothing to switch off there (Lire still packs them into CBZ). Lire does not use Kavita's reading profiles, so there is nothing to port; Komga keeps its own reading direction per series. Komga only lets an account create its own API keys: Lire creates each twin with a password, mints the key with it, and for an account that already existed in Komga it takes the key from that person's Komga session the first time they open Lire with Komga signed in.

## Kavita or Komga inside Lire (optional, nice on iPad)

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
    sub_filter '<head>' '<head><script src="/static/reader-next.js?v=2"></script>';    # /komga/ only: straight to the book after a sign-in
    sub_filter '</body>' '<a id="lire-back" href="/" aria-label="Back to Lire">Lire</a><link rel="stylesheet" href="/static/kavita-overlay.css?v=2"><script src="/static/kavita-overlay.js?v=2" defer></script></body>';
    # sub_filter needs the pages uncompressed from the reader: compress them again on the way out (the readers'
    # scripts are about four times smaller). Server-sent events and images stay as they are.
    gzip on;
    gzip_proxied any;
    gzip_min_length 1024;
    gzip_comp_level 5;
    gzip_vary on;
    gzip_types text/css text/javascript application/javascript application/json application/manifest+json image/svg+xml font/ttf;
}
```

While a book is open, the button shows for a few seconds, then each time you tap the middle of the page (with the reader's own bars), so it never covers the text.

Lire serves these three files with `Cache-Control: no-cache`, so a browser checks them again on every page and never keeps an old copy, whatever the `?v=` in your proxy.

Give Komga `SERVER_FORWARD_HEADERS_STRATEGY=framework` so it builds its sign-in addresses with the public host and scheme.

## Single sign-on

Lire and Kavita can share one login through any OpenID Connect provider (Pocket ID with passkeys works well for a home server):

1. In the provider, create two clients: Lire, with the callback `<PUBLIC_URL>/api/auth/oidc/callback`, and Kavita, with `<Kavita URL>/signin-oidc`.
2. Set `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` and `OIDC_NAME` in `lire.env`.
3. Enable OpenID Connect in Kavita (Admin settings), with the same provider; Kavita links existing accounts by email, so give each person the same email in both.

Password accounts keep working. People known to the provider get a Lire account on their first sign-in. With Pocket ID and `POCKET_ID_API_KEY`, **Settings > Accounts** also creates each friend's sign-in account and hands you a one-time enrolment link to send them, and signing in to Lire signs in to Kavita in the same step. When Kavita is served under Lire's domain, Lire links each reader's progress automatically the first time they open Kavita. When someone's Kavita session has expired, opening a book from Lire signs them in again through the provider and lands on that book (people who sign in to Kavita with a password are left alone).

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

One click on the sign-in button then opens a Lire session and a Komga session (and Kavita's, when it is set up too): Lire signs in, sends the browser through Komga's own sign-in (silent, the provider session is fresh), and Komga's page sends it back to Lire. Komga finds people by their verified email, the way Kavita does: Lire creates each Komga twin under the email the provider gives (`<name>@lire.invalid` for accounts made from Settings > Accounts), so leave Komga's `KOMGA_OAUTH2_ACCOUNT_CREATION` off. When the Komga session has expired, opening a book from Lire signs in again the same way and lands on the book.

**Audiobookshelf** joins the same sign-in: in Audiobookshelf (Settings > Authentication), enable OpenID Connect with the same provider, match existing users by email and leave auto-registration off. Lire creates each person's Audiobookshelf account under the email the provider vouches for, and System warns when Audiobookshelf does not match accounts by email.

## Notifications (Discord, Telegram, ntfy, email...)

**Settings > Notifications** holds the connections, like Sonarr's Connect: Discord, Telegram, ntfy, Gotify, Pushover, Slack, email (SMTP) and a generic webhook. Each one picks its events (grabbed, imported, upgraded, renamed, download stuck, source set aside, series deleted, download removed, request created, approved or refused, health problem and its end, new version of Lire) and has a **Test** button. Messages are short, in the interface language set in Settings (French by default), with the series, the volumes and a link to Lire when `PUBLIC_URL` is set. They leave in the background: a 10 s timeout, three tries (15 s then 90 s apart) when the service does not answer, then a warning in **System > Events**; an import never waits for them. Secrets (tokens, webhook addresses, SMTP password) are write-only.

**A finished download that is not filed** is a health problem, shown in **System > Status** and sent like the others: Lire cannot copy its files (permissions, full disk, disk error) or pack its pages, the library folder is not mounted, or the client saves outside the folders Lire looks in. Files that Lire looks for and does not see may still come, by a script or a synchronisation: they are told only after the hours of **Stuck after** (Settings > Downloads, 6 by default). Those hours count from the first time Lire looks for the files, not from the end of the download; a completed folder that is not mounted waits for them too. With a completed folder, they start again each time something changes in its folders. A slow transfer is not a problem, since something keeps arriving; a synchronisation that runs once a night needs a longer delay. A copy that Lire cannot tell from a book of the library it cannot read (same size, or a size it cannot get) is not filed if that book's name gives its volume: repair or delete that book. If the name gives none, the copy waits a day (not at all when Lire has no right to read the book). A folder of the series that a disk error hides is waited for a day too. That day is one of failed tries, never more than seven hours apart. A problem is told once it has been there for two checks in a row, five minutes apart, and again when it is over. Downloads held back by the same problem share one message, and later ones wait up to an hour to share the next. A torrent Lire did not start is never mentioned.

A reader may also get their own news (request approved or refused, requested volumes arrived) on their own ntfy topic or Discord webhook, from **My notifications** in the account menu. The ntfy server is the one set in Settings (`READER_NTFY_SERVER`, https://ntfy.sh by default) and this option can be switched off.

The generic webhook receives a JSON `POST` (with `Authorization: Bearer <token>` when a token is set):

```json
{"app": "lire", "version": "3.8.1", "event": "grabbed", "title": "Download started",
 "message": "Berserk, volumes 7-9\nBerserk T07-09 [CBZ]", "url": "https://lire.example.org/#/activite",
 "at": "2026-12-12T09:49:04Z", "series": "Berserk", "volumes": "7-9", "release": "Berserk T07-09 [CBZ]",
 "details": {"kind": "manga", "lang": "fr"}}
```

`event` is one of `grabbed`, `imported`, `upgraded`, `renamed`, `failed`, `blocklisted`, `deleted`, `removed`, `request_created`, `request_approved`, `request_refused`, `health_issue`, `health_restored`, `update_available` or `test`; `url` is `null` without `PUBLIC_URL`.

## Import my library

**Library > "..." > Import my library** is for people who already have books, or a list of them, somewhere else.

**Already in Kavita or Komga?** Nothing to do: Lire takes over the libraries it is connected to by itself.

**If the disk goes away.** When a library folder is suddenly missing, unreadable or empty, or when your reader stops listing it, Lire does not take your books for deleted: they still count as owned, nothing is searched or downloaded for that shelf, and **System > Status** says so. Mount the disk again and everything resumes on its own. If you really emptied the shelf, press **This shelf is empty** there: its files then count as missing.

**My files** (admins). Drop files or folders, or pick them. Lire accepts the formats of each shelf (CBZ, CBR, CB7, PDF, EPUB and so on; no audiobooks and no loose images). It reads the series and volume from the file itself when it says so (ComicInfo.xml, EPUB), else from its name and folders, Calibre's included. Nothing enters the library before you press **File**: check the list first, and use **Correct** to fix a guess in manual import. A file you already own is set apart and never replaces yours. Files travel in pieces of 8 MB at most: after a cut, or if you closed the page, drop the same files again and the upload resumes. Until they are filed, they wait in a hidden `.lire-depot` folder of the shelf, under a `.depot` suffix so that no reader lists them. Lire always leaves 1 GB free on the disk. If a reverse proxy in front of Lire limits request sizes, Lire goes down to 256 KB pieces by itself.

**My list** (everyone). Give an export (Goodreads, MyAnimeList, Babelio, Calibre), any CSV with a title column, or titles typed one per line (`One Piece T01-T12`). Say whether the list is what you have or what you want to read. Lire looks each title up, then you choose:
- a series you have up to volume 12 is followed from volume 13;
- a book to read is looked for;
- a book or a finished series you already have is left alone: there is nothing to download;
- a title that only looks like yours is never ticked for you.

When a table has both the length of a series and the volumes you own, the volumes you own count. A list holds up to 3000 titles; the page says how many lines were left out beyond that. AniList accounts have their own page, [without a file](#anilist). A member's choices become requests, 20 at a time.

## Manual import

When Lire cannot read a file name (no volume number, chapters, a numbered artbook or guide, a spin-off, a release folder at the root of a shelf), the file stays where it is and shows up in **Activity > "..." > Manual import** (also linked from the tidy plan). Each file comes with Lire's guess: series, volume or special (issue or hors-série for a magazine), shelf, edition. Correct it (a series Lire knows, one found on AniList, or a new folder), check the name it will get and what is in the way, then import one file or a whole selection; for a selection the volume numbers are read from each name. A name already taken gives a `+2` duplicate; a volume already owned is only replaced when you tick it, and the old file is set aside with the `.replaced` suffix, never deleted. A selection is filed as a whole: volumes shifted by one or swapped only change names, and if a file cannot move the old one goes back in place. Files a torrent holds move through qBittorrent so they keep seeding (a move out of the torrent's folder is refused). Reading progress is kept, Kavita rescans, the history records the import, and the series chosen for a release name is remembered for the next one. **Browse a folder** lists every book of any folder of your shelves, and nothing outside them.

## Volumes on paper

You already have part of a series on your bookshelf? On the page of a manga or a comic, open **"..." > Your volumes on paper** and tick the ones you own (**From volume 1 to** ticks a whole run). The marks are yours alone: they change nothing for the other people of your server.

By default Lire does not download those volumes for you: the plan of the series page leaves them out, and so do the automatic searches of a series you follow, better versions included. Tick **Download their digital version too** if you want the files as well. Unticking a volume makes it wanted again, a volume you pick by hand is always downloaded, and a pack that also holds the volumes you own still comes whole. A volume can be on paper and in the library at once.

**Library > "..." > My paper collection** lists your series with the volumes you own and the numbers left to buy. That list relies on the volumes Lire knows: for a finished manga whose translation is behind, it may name volumes that are not out in your language yet.

## AniList

Nothing to configure: a reader opens **My AniList** in the account menu and links their account with the code AniList gives. Lire shows what they are reading or planning that is not in the library yet, and can request it automatically (for members, through the approval queue).

It works the other way round too: each manga moves forward in the reader's AniList list when they finish a volume.

1. **Get my code on AniList** opens AniList, which asks for the agreement and shows a code.
2. Paste the code into Lire.

**Without a code: only see my public list** takes a user name: Lire then reads a public list and sends nothing.

- Only what is finished from then on is sent. A button sends what was already read, when AniList is behind.
- Lire sends the highest finished volume, never a lower number than AniList has. Series paused, dropped or being reread on AniList keep that status, and completed ones are left alone. A series is marked as completed once its last volume is finished and AniList says it has ended.
- Manga only: comics, novels and magazines are not sent. A series whose AniList entry Lire is not sure of is listed on the page and nothing is sent for it.
- A finished volume goes out within about ten minutes.
- The code gives access to the AniList account: Lire keeps it in its database, never shows it again, and erases it when the account is unlinked. AniList makes it last one year; Lire then says so in the notifications, and a new code picks up where the old one stopped.

## API key

**Settings > System > General** creates an API key. Sent in the `X-Api-Key` header, it opens a documented subset of the API (series, wanted, calendar, queue, history, system status) to your scripts and dashboards; the list of endpoints is shown next to the key. The key is stored hashed and can be revoked at any time.

## On an iPad

Open Lire in Safari, tap Share, then **Add to Home Screen**. It runs full screen like an app, and Kavita or Komga opens inside it when the location above is set.

## On a NAS (Unraid, TrueNAS SCALE, Synology)

The image is built for amd64 and arm64. Whatever the NAS, the one rule, unless the client has [a folder of finished downloads](#a-client-on-another-machine-or-downloads-kept-apart), is that qBittorrent, Kavita and Lire see the same manga and comics folders: `MANGA_SAVE_ROOT` and `COMICS_SAVE_ROOT` are those folders as qBittorrent sees them, `KAVITA_MANGA_ROOT` and `KAVITA_COMICS_ROOT` as Kavita sees them, and Lire mounts them at `/library/manga` and `/library/comics` (plus `/library/manga-lang` and `/library/comics-lang` for other languages). Keep `/state` on persistent storage.

Books and magazines follow the same rule: `BOOKS_SAVE_ROOT` and `MAGAZINES_SAVE_ROOT` as qBittorrent sees them, `KAVITA_BOOKS_ROOT` and `KAVITA_MAGAZINES_ROOT` as Kavita sees them, `/library/books` and `/library/magazines` in Lire.

- **Unraid**: copy [`templates/lire.xml`](../templates/lire.xml) to `/boot/config/plugins/dockerMan/templates-user/`, then pick it in Docker > Add Container. It sets the mounts, the hardened container options and every variable, secrets masked.
- **TrueNAS SCALE**: install `ghcr.io/joopinhontas/lire:latest` as a custom app, with host paths for `/state` and the library folders, and the variables of `lire.env.example`.
- **Synology Container Manager**: create a project from the `docker-compose.yml` of this repository, with `MANGA_DIR` and `COMICS_DIR` set to your folders and your `lire.env` next to it.

## Updating

**Lire tells its admins when a new version is out.** A count appears on **Settings**, and **System > Status** shows what changed since your version, with the command to copy. A connection can also pick the event *New version of Lire* (Settings > Notifications). Once a day Lire reads the list of releases on GitHub; the request says nothing about your server, not even its version. To stop it, use **Settings > System > General**, or `UPDATE_CHECK=false`. A version is told an hour after its release, once its image is ready.

Lire never updates itself: to replace its own container it would need the Docker socket, which means the keys of the whole machine.

1. **Back up**: the button on the notice, or **System > Backups**. A backup is also made every day by default, in `data/backups`.
2. **Update**, in Lire's folder:

   ```bash
   docker compose pull lire && docker compose up -d lire
   ```

   The database is updated by itself at the start. If you set `LIRE_VERSION` in `.env`, change it first. If you build the image yourself, use `git pull && docker compose up -d --build` instead.
3. **Reload the page** if it was open.

- **Unraid**: Docker > Check for Updates, then *apply update* on Lire. **TrueNAS SCALE** and **Synology Container Manager**: pull the image again from their interface, then recreate the container with the same settings.
- **Automatically**: Watchtower and similar tools work with Lire. Read the release notes from time to time all the same.
- **From 3.7.0 or earlier**: those versions do not have the notice, so this update has to be done by hand once.

**Going back.** Set the former version in `.env` (`LIRE_VERSION=3.7.0`), run the same command, then restore the backup made before the update in **System > Backups**. What was done since that backup is lost in Lire; your files are not touched.

## Security

- Sessions: HMAC signed `__Host-` cookie, `HttpOnly`, `SameSite=Lax`, revoked on password reset.
- Passwords hashed with scrypt; login throttled per IP and per username, with constant time checks. Eight tries in ten minutes from one address lock that address out for a while.
- Behind a reverse proxy, that address comes from its `X-Real-IP` header, which Lire only reads from the proxies in `TRUSTED_PROXIES` (default: this machine and the Docker networks, `127.0.0.0/8,172.16.0.0/12`). **When your proxy runs on another machine, add its address** (for example `TRUSTED_PROXIES=127.0.0.0/8,172.16.0.0/12,10.0.0.5/32`) and restart Lire. Otherwise all your readers share the proxy's address, and one person's wrong passwords lock everybody out: **System > Health** warns about it and gives the address. Never put a whole network of readers there: anyone in it could then write the address they like.
- CSRF header on every write, admin only routes, per user rate limits on searches.
- Secrets saved from Settings are write-only, and API keys of other services stay out of logs and URLs.
- Strict CSP, COOP, CORP, `Permissions-Policy`, `no-referrer`.
- Container: read-only root, every capability dropped, `no-new-privileges`, unprivileged user, pinned and audited dependencies.

Found a vulnerability? Open a private [security advisory](https://github.com/Joopinhontas/lire/security/advisories/new) rather than an issue.

**CrowdSec, fail2ban or another security tool in front of Lire.** Since 3.0.2 a page of covers or a long series no longer looks like a crawl. If Lire says "The server is not answering" while the server is fine, check first that the address is not banned (`cscli decisions list`), then lift it (`cscli decisions delete --ip <address>`).

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt pytest
pytest -q
```

The test suite runs on realistic release names (`tests/fixtures`). When a title is parsed wrong, add it to `tests/test_parse.py` first, then fix the parser. The frontend is plain ES modules in `app/static`, no build step; interface strings live in `app/static/i18n.js` and the two dictionaries it merges, and must exist in both languages (`node tests/i18n_parity.mjs`, run by the tests). Design principles are in [`docs/DESIGN.md`](DESIGN.md).
