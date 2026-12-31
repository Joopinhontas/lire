<div align="center">

<img src="docs/banner-en.jpg" alt="Lire. Type a name, get the whole shelf: manga, comics, books, audiobooks and magazines." width="100%">

**The missing \*arr for everything you read.**

[![CI](https://github.com/Joopinhontas/lire/actions/workflows/ci.yml/badge.svg)](https://github.com/Joopinhontas/lire/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Joopinhontas/lire?color=1f1f1f)](https://github.com/Joopinhontas/lire/releases)
[![Image](https://img.shields.io/badge/ghcr.io-amd64%20%C2%B7%20arm64-1f1f1f?logo=docker&logoColor=white)](https://github.com/Joopinhontas/lire/pkgs/container/lire)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-c43c1e)](LICENSE)

**English** · [Français](README.fr.md) · [Guide](docs/guide.md)

</div>

Sonarr and Radarr made films and TV boring in the best way: ask once, it shows up. Reading never got that. Manga releases are named `Berserk (01-41+) (Miura) [Digital]`, books come in five formats, magazines in numbered issues and specials, and no \*arr understands any of it.

**Lire does.** Type a name, and Lire finds the work, reads the release names your indexers return, grabs the fewest downloads that cover what is missing, keeps looking until the shelf is full, and files everything into [Kavita](https://www.kavitareader.com/), [Komga](https://komga.org/) or [Audiobookshelf](https://www.audiobookshelf.org/), where you read and listen.

## One app, five shelves

<table>
<tr>
<td align="center" width="20%"><img src="docs/kinds/kind-manga.svg" width="40" alt=""><br><b>Manga</b><br><sub>volume by volume, every edition sorted out</sub></td>
<td align="center" width="20%"><img src="docs/kinds/kind-comics.svg" width="40" alt=""><br><b>Comics & BD</b><br><sub>albums and trades, same flow</sub></td>
<td align="center" width="20%"><img src="docs/kinds/kind-book.svg" width="40" alt=""><br><b>Books</b><br><sub>follow an author, get the new ones</sub></td>
<td align="center" width="20%"><img src="docs/kinds/kind-audio.svg" width="40" alt=""><br><b>Audiobooks</b><br><sub>narrator, length, one tap to listen</sub></td>
<td align="center" width="20%"><img src="docs/kinds/kind-mag.svg" width="40" alt=""><br><b>Magazines</b><br><sub>every issue, the next one announced</sub></td>
</tr>
</table>

<p align="center">
<img src="docs/screenshots/en-library.jpg" alt="The library: Vinland Saga standing on the shelf as a book in volume, the other series beside it, and the covers below" width="49%">
<img src="docs/screenshots/en-series.jpg" alt="A manga series: 24 spines on the shelf, volume 25 filling up as it downloads, the missing ones as gaps" width="49%">
</p>

## Why it feels different

<table>
<tr>
<td width="33%" valign="top">

### It reads release names

A tested parser turns `T01-T41`, `(01-41+)`, `Tome 12 + 3HS` or `v01-v12` into volume sets, spots editions, and leaves out chapters, art books and the wrong language. It always tells you why.

</td>
<td width="33%" valign="top">

### It plans the download

A weighted set cover picks the fewest and healthiest releases that fill your gaps. Official digital editions and CBZ come first. A watchdog replaces anything stuck.

</td>
<td width="33%" valign="top">

### It shows the shelf

Your books stand on it in volume, cut from their own covers. On the way, they fill up; missing, they leave a gap. You see it before you read a word. Every state has a shape and a label, so nothing depends on colour alone.

</td>
</tr>
</table>

## What's inside

| | |
| --- | --- |
| **Bring** | What you already have: drop files or folders from the browser, or a list from Goodreads, MyAnimeList, Babelio, Calibre or a spreadsheet, and Lire follows each series after your last volume |
| **Watch** | Followed series, missing volumes, a calendar of what is to come, quality profiles, upgrades, honest counts ("70 of 78 known") |
| **Find** | AniList, MangaDex, Open Library, Google Books and Wikidata for the records; Prowlarr for the releases, shown as each indexer answers; free classics from Project Gutenberg and LibriVox; free magazines from their publishers |
| **Fetch** | qBittorrent, Transmission, Deluge, rTorrent, SABnzbd and NZBGet, side by side, even on another machine such as a seedbox |
| **File** | One folder per series or work, names your reader sorts right, one library per language, nothing ever overwritten or deleted |
| **Read** | "Continue" picks up where you left off in Kavita, Komga or Audiobookshelf, at the right page or minute |
| **Share** | Accounts for friends with requests and approvals, single sign-on, notifications to Discord, Telegram, ntfy, email and more |
| **Run** | Settings in the app, health checks, backups, an API key, six interface languages, a PWA made for the iPad |

## A look around

<p align="center">
<img src="docs/screenshots/en-activity.jpg" alt="Activity: downloads as covers that fill from the bottom" width="49%">
<img src="docs/screenshots/en-search.jpg" alt="Search: covers found for a title" width="49%">
</p>
<p align="center">
<img src="docs/screenshots/en-book.jpg" alt="A book page: Around the World in Eighty Days, with an Ebook tile and an Audiobook tile with a Listen button" width="49%">
<img src="docs/screenshots/en-magazine.jpg" alt="A magazine page: issues by year, owned ones ticked, the next issue expected with a clock" width="49%">
</p>
<p align="center">
<img src="docs/screenshots/en-phone-library.jpg" alt="The library on iPhone" width="24%">
<img src="docs/screenshots/en-phone-series.jpg" alt="A series on iPhone" width="24%">
<img src="docs/screenshots/en-phone-activity.jpg" alt="Downloads on iPhone" width="24%">
<img src="docs/screenshots/en-phone-book.jpg" alt="A book page on iPhone" width="24%">
</p>

<p align="center"><sub>Every screenshot uses made-up data.</sub></p>

## Quick start

You need Docker, [Prowlarr](https://prowlarr.com/), a download client and a reader ([Kavita](https://www.kavitareader.com/) 0.8+ or [Komga](https://komga.org/) 1.x). [Audiobookshelf](https://www.audiobookshelf.org/) is optional, for audiobooks.

```bash
git clone https://github.com/Joopinhontas/lire.git && cd lire
cp lire.env.example lire.env && chmod 600 lire.env
# fill in LIRE_PASSWORD, SESSION_SECRET, the Prowlarr / qBittorrent / Kavita URLs and keys
echo "MANGA_DIR=/srv/media/manga"   >> .env    # host folders shared with qBittorrent and Kavita
echo "COMICS_DIR=/srv/media/comics" >> .env
docker compose up -d
```

Open `http://localhost:8160` and sign in as `admin` with `LIRE_PASSWORD`. Lire lists the series already in your library, unmonitored: nothing is downloaded until you ask. Coming from another tool? [Import my library](docs/guide.md#import-my-library), in the "..." menu of the library, takes your files or your list. The image runs on amd64 and arm64 (Raspberry Pi, most NAS).

## Go further

The [guide](docs/guide.md) covers everything else, one topic per section:

| Set up | Connect | Run |
| --- | --- | --- |
| [Requirements](docs/guide.md#requirements) | [Download clients](docs/guide.md#download-clients) | [On an iPad](docs/guide.md#on-an-ipad) |
| [Configuration](docs/guide.md#configuration) | [Komga](docs/guide.md#komga-instead-of-kavita-or-next-to-it) | [On a NAS](docs/guide.md#on-a-nas-unraid-truenas-scale-synology) |
| [Books and audiobooks](docs/guide.md#books-and-audiobooks) | [Reader inside Lire](docs/guide.md#kavita-or-komga-inside-lire-optional-nice-on-ipad) | [Import my library](docs/guide.md#import-my-library) |
| [Magazines](docs/guide.md#magazines) | [Single sign-on](docs/guide.md#single-sign-on) | [API key](docs/guide.md#api-key) |
| [More than one language](docs/guide.md#more-than-one-language) | [Notifications](docs/guide.md#notifications-discord-telegram-ntfy-email) | [Updating](docs/guide.md#updating) |
| [How it works](docs/guide.md#how-it-works) | [AniList](docs/guide.md#anilist) | [Security](docs/guide.md#security) · [Development](docs/guide.md#development) |

What changed lately is in the [changelog](CHANGELOG.md). Found a vulnerability? Open a private [security advisory](https://github.com/Joopinhontas/lire/security/advisories/new) rather than an issue. Ideas and questions are welcome in [Discussions](https://github.com/Joopinhontas/lire/discussions).

If Lire saves you an evening of sorting volumes by hand, a star helps other readers find it.

## Responsible use

Lire is a library manager. It hosts no content, ships with no indexer and points to no source: it only talks to the services you configure yourself. You are responsible for using it with sources and content you have the right to access under the laws that apply to you. Please support the authors and publishers whose work you enjoy, and buy the books you love.

## License

[GNU Affero General Public License v3.0](LICENSE). Lire is free software: use it, study it, change it and share it, for any purpose. If you distribute a modified version, or run one as a service that other people use over a network, you must publish its source code under the same license.

Versions up to 2.6.1 were released under the PolyForm Noncommercial License 1.0.0.

Copyright (C) 2026 Joopinhontas and contributors (https://github.com/Joopinhontas/lire)
