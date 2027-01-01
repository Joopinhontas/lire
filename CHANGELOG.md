# Changelog

All notable changes to Lire. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow [SemVer](https://semver.org/).

## [3.8.1] - 2027-01-01

Written by @nicodarge (#43, #44).

### Fixed
- **A small disk that is almost empty is no longer reported as full.** The free space Lire asks for is now capped by the size of the disk: a warning under 5 GB or 20 % of the disk, whichever is smaller (or under 5 %, as before), an error under 1 GB or 5 %, whichever is smaller. Nothing changes for a disk of 25 GB or more.
- System > Tasks gives its name to the task that looks for new books by the authors you follow, instead of `ops.task.authors`.

## [3.8.0] - 2026-12-31

### Added
- **Lire tells its admins when a new version is out.** A count on Settings, then a card in System > Status: what changed since your version, the command to copy and a button to back up first. Connections can pick the event "New version of Lire", off by default. GitHub is read once a day, the request says nothing about your server, and Settings > System > General (or `UPDATE_CHECK=false`) stops it. Lire never updates itself.
- The guide has a section on [updating](docs/guide.md#updating), and on going back.

## [3.7.0] - 2026-12-31

Written by @nicodarge (#40).

### Added
- **Lire tells when a finished download is not filed.** A copy or a packing that fails, a library that is not mounted, files Lire cannot see: only Activity said so. It is now a health problem, shown in System > Status and sent to your connections, then once more when it is over. Files that may still come are given the hours of "Stuck after" first. Downloads held back by the same problem share one message.
- **Lire's tags can stay out of qBittorrent.** With the new setting of a qBittorrent client, a torrent only shows the tag `lire` and yours; the series, the language and what is already imported stay in Lire's database, as for the other clients. Turning it on moves the tags already there, turning it off puts them back. Off by default.

### Fixed
- With completed folders, a volume no longer keeps the name of its release when the download client, or a proxy in front of it, lists a tag a moment after it was set. A rename that failed for a reason that may pass is tried again for about three days.
- **The number of a title no longer becomes a volume.** "Naruto - Le 7e Hokage" was renamed to volume 7, in place of the real one, and "Fairy Tail S T01" was taken for volume 1 of Fairy Tail. Files already renamed keep the name they got.
- **A "Hors-série" without a number is a special**, renamed "SP01" like "HS" and "Artbook".
- **An archive split in several files stays whole**: it keeps its names and its folder. Only its ".rar" was renamed and moved.
- **"T01T02" is volumes 1 and 2**, not volume 1. It is now named "Tome 01-02".
- **The cover beside a book no longer becomes the volume.** Ten pictures or fewer beside the book of the same volume are its covers.
- **Pages of an artbook, a "Hors-série" or a spin-off no longer take the number of a volume.** "Gunnm Artbook 3" in loose images made "Gunnm T03.cbz", and the real volume 3 was then never packed. When the name proves it, such pages now make "Gunnm SP03 - Artbook.cbz". A folder of pages without any number ("Pluto Artbook") is still not packed. An artbook already named "T03" stays: delete it, and the next start of Lire packs both, if the download is still there. The first start after this update looks at the downloads already filed: it can add such specials, and volumes whose packing had failed or was switched off.
- **A volume made of loose images that you delete or rename stays so.** Every restart packed it again. One deleted before this update comes back once more, at the first start.
- **A copy cut short by a crash no longer stops the renaming of its series for ever.** Lire removes its own unfinished copies after a day. Among the "x.part" files of earlier versions, it deletes an empty one, whoever made it (.cbz, .cbr, .cb7, .zip, .rar, .7z, .pdf, .epub); one named like a volume that begins with a page "0001"; and one that is the start of the finished file beside it. Any other ".part" is left alone, and still holds back its series.
- **An audiobook cut short by a crash no longer keeps its place on the disk**: its unfinished copy is removed after a week.
- **A disk that fails for a moment no longer doubles a volume**, nor writes over a file. Lire tries that download again at the next pass. A copy that Lire cannot tell from a book it cannot read (same size, or a size it cannot get) is not filed, if that book's name gives its volume; if it gives none, that copy waits a day (not at all when Lire has no right to read the book). A folder of the series that a disk error hides is waited for a day too, and named: then Lire goes on without it, and what it holds can be placed a second time. That day is one of failed tries, never more than seven hours apart. A folder Lire has no right to read is ignored at once.
- **Pages are packed after a disk error.** They stayed loose until Lire restarted. What can be packed is filed, and the rest is tried again by itself; on a full disk the whole download waits, as before.
- **One file that cannot be read no longer holds back the volumes beside it.** With a completed folder, the other books are filed, renamed and shown at once. The download itself, its loose pages included, waits and says why until everything can be read: a damaged book of the library has to be repaired or deleted. Nothing is filed while a file is still to come. An audiobook, ebooks, an archive in several files and a download that replaces a volume stay whole; for ebooks or a replacement, what could already be copied keeps the release's names, without a scan, until then. If you delete a book filed beside a download still held, it comes back after a restart of Lire.

## [3.6.0] - 2026-12-30

### Added
- **Downloads kept apart from the library.** A torrent client can now have, for each shelf, a folder where Lire finds its finished files: a seedbox synchronised home, or downloads and library kept apart as Sonarr does. Lire waits until every file is there, adds them to the series folder with a hard link or a copy, and never touches the originals. Off by default. By @nicodarge (#34).

### Changed
- **A series is not deleted while files are being moved or copied.** Lire refuses until they are done, since the end of the move could bring its folder back. In the same way, tidying, manual imports and other deletions are refused while a series is being deleted, and automatic imports wait.
- The folded sections of the settings show an arrow, as everywhere else.

## [3.5.0] - 2026-12-29

### Added
- **AniList: Lire can now send your reading.** Get a code on AniList, paste it once on the My AniList page, and each manga moves forward in your list when you finish a volume. Never backwards, and only for series Lire is sure of.
- **From one series to the next.** Manga pages now end with the series of the same universe (prequel, sequel, spin-off...) and what their readers recommend on AniList, each saying whether it is in the library, followed or requested.
- **Volumes on paper.** Tick the volumes you own in the "..." menu of a manga or a comic. Lire skips them for you unless you ask for the digital version too, and My paper collection lists what is left to buy.

### Changed
- The download button of a series says how many volumes it brings.
- Import my library moved from the account menu to the "..." menu of the library, next to the paper collection.

## [3.4.1] - 2026-12-29

### Fixed
- A download that something else files into the library (a client on another machine, whose finished books a script copies into the folder of their series) is announced again. Since 3.4.0 it stayed in the queue as "a folder Lire cannot see". Lire now also looks for the book in the folder of its series, and tells you once the whole file is there. Reported by @nicodarge (#33).

## [3.4.0] - 2026-12-28

A release about trust. @nicodarge kept finding real bugs, so the whole of Lire was tested on purpose: thousands of made-up release names, damaged files, full disks, readers and download clients that stop answering. What came out is fixed here, each with its test. The covers of trends and the clients that give no hash come from @nicodarge (#29, #30, #31).

### Added
- **A way back to Lire while you read.** The button was hidden as long as a book was open. It now shows for a few seconds when the book opens, then each time you tap the middle of the page, above the bars of Komga or Kavita. Nothing to change in your proxy.
- **A reader for books.** With both Kavita and Komga, Settings > Media can open the books in one of them and leave the rest where it is: Kavita has more text settings, Komga is made for comics. The library, "Continue", the progress and the figures follow.
- "To check" on releases Lire is not sure about: shown, never taken by itself.
- Settings > Test and System > Health say what is really wrong: a sign-in page instead of the service, a key without the rights, a library with another name or path, a shelf that looks empty because its disk is not mounted, a proxy missing from `TRUSTED_PROXIES`.

### Changed
- "Search now" and approvals run in the background: you can leave the page, nothing is sent twice, and the result comes back to you.
- The library shows every series, page after page, and opens again where you left it.
- Error messages give the reason in words ("too many requests", "the connection was cut") instead of a code.
- More result pages are read from the indexers, and Lire says when a list was cut.

### Fixed
- **What you own.**
  - A disk that is not mounted, or a reader that answers nothing, no longer makes Lire believe the shelf is empty and download it all again.
  - Books filed by another program (`Title (2025)`, Calibre folders, `Last, First`, series folders, single files, linked folders) count as owned.
  - One folder that cannot be read no longer stops the others.
- **Deleting and tidying never touch the wrong file.**
  - Deleting a series no longer removes another one that shares its folder, nor follows a link out of the library.
  - Replacing volumes in the manual import can shift or swap them without hiding a good file, and puts everything back if it fails.
  - Tidy leaves artbooks, guides, spin-offs and system files alone, never gives two books the same name and keeps audiobooks whole.
  - A disk that fills up is retried, and half a file never stays behind.
- **Manga and comics.**
  - Better volume numbers. Light novels, samples and single issues are no longer taken for volumes, special editions (Master, VIZBIG, Colossal) are kept apart, and marks of another language are read.
  - Titles with "&", "œ", "ß" or curly quotes are found.
  - A new volume is no longer missed when you already own the ones before.
- **Books.**
  - The first book of a series no longer receives another book, or a pack.
  - Titles that contain "French", "Sample" or "Complete" are found again, and so are authors written in another alphabet.
  - Unabridged French audiobooks are no longer mistaken for box sets.
- **Magazines.**
  - Another title that starts with the same words is no longer taken.
  - A December-January issue no longer stops the following months, and more ways to write a date are read.
  - An empty file is not an issue you own.
- **Lists.**
  - Ranges such as `T01-T12`, a "volumes owned" column, files saved by Excel and other alphabets are read. One odd line no longer blocks the whole list.
  - Thousands of issues can be edited at once, where Lire answered "Error 422".
  - The follow of an author is changed only by whoever made it, a trusted member or an administrator.
- **Download clients.**
  - Downloads whose indexer gives no hash, and hybrid torrents, are followed to the end (#30, by @nicodarge).
  - One client that stops no longer blocks the others.
  - Fixes for SABnzbd (finished and failed jobs, titles with a slash), rTorrent (new series, seeding files), Deluge ("Move completed to") and NZBGet (titles dropped without a word).
  - A finished download whose files are not where the client says is no longer announced as arrived: the queue says so.
- **Kavita, Komga and Audiobookshelf.**
  - Volumes such as 12.5 no longer count as others, and "Continue" opens the first volume you have not finished.
  - Removing a member also removes their Kavita account, or says where one remains.
  - Accounts and covers work with Kavita 0.8.9, new libraries with Kavita 0.9.2, and a novel can be opened from the start in Komga.
- Building the covers of the trends page stays within the 256 MB of the container (#31, by @nicodarge).

## [3.3.0] - 2026-12-28

### Changed
- **A shelf looks like one collection.** Spines used to be strips cut out of the covers, with letters and faces cut anywhere. Each one is now drawn the same way: a plain colour taken from its cover, a small picture of it, the title and the number always at the same place and always readable. Missing volumes keep the same layout, dashed.
- **The printed spines, when your files have them.** Some volumes come with the scan of their whole jacket (back, spine and front on one picture). Lire finds it by itself, the first time a series is opened, and shows the real spines. All the volumes of the series need theirs, otherwise the whole shelf keeps the drawn ones. CBZ files only, nothing to set, and your files are only read.

## [3.2.0] - 2026-12-28

### Added
- **The interface in German, Spanish, Italian and Portuguese**, next to French and English: a list in the account menu and on the sign-in page replaces the FR/EN button, and the default is in Settings > Interface. Messages and notifications follow. These four were machine translated and not yet read by native speakers: corrections are welcome (#5).
- **A pack of books is shared out.** When a release holds several books of a series, whatever its name says, each file goes to the folder of its own book. Those books show as on their way as soon as the file list is known, are not searched again, and whoever wanted them is told. The download keeps its files and goes on seeding. Only sure matches move, a book that already has its file keeps it, and the rest stays for the manual import (#22).

### Fixed
- **"Rename and tidy volumes on import" renamed every book of a pack after book 1** when the pack has one folder per book. Only the book named like the work is renamed now, the others keep their names (#22).
- A second tidy of a folder that still holds the rest of a pack no longer takes that rest for a double of the book.

## [3.1.2] - 2026-12-28

Three reports and three fixes by @nicodarge.

### Added
- **The number of files in one download is a setting**: `GRAB_MAX`, or Settings > Download > Queue and stalls. 60 by default, 400 at most (#18, #19).

### Fixed
- Downloading a series of more than 60 separate files answered "Error 422" without a reason, and "Get everything" dropped the files after the 60th without a word. Lire now says what the limit is and how many files are left (#18, #19).
- **A book marked "SWEDiSH" was offered as the English one.** A release marked with a language Lire has no shelf for is no longer taken automatically, for books, audiobooks, manga and comics; it can still be forced in the interactive search (#20, #21).
- **A pack named "5 Book Series" was taken for book 1.** Automatic searches leave it, and the page of a book shows the file named like it instead of the first one of the folder (#22, #23).

## [3.1.1] - 2026-12-27

### Fixed
- **Komga: a novel (an EPUB made of text) opens again from its page.** Lire said "Komga is not answering", because Komga refuses a page number for these books. It now opens them where Komga left them; "from the start" and the page slider have no effect on them. Found and fixed by @nicodarge (#15, #16).
- After files were renamed, one such novel in progress no longer keeps the reading progress of the other series from being put back.

## [3.1.0] - 2026-12-24

Magazines, done properly.

### Added
- **Trending magazines.** Search > Magazines opens on what is being shared now, among the titles on sale at the newsagent's: covers, latest issue, and a filter by shelf (computing and games, science, news...). Built the first time the tab is opened, then twice a day while somebody uses it.
- **Real covers** of the latest issue: trends, search results, followed magazines and magazine pages. They come from the public lists of journaux.fr (French titles) and newsstand.co.uk (English titles), and are kept by Lire.
- **Weeklies.** A magazine that comes out several times a month is filed by day, `Title #261217 (2026-12-17).pdf`. Its four issues of a month were one and the same before. A weekly already followed changes by itself; its files stay.
- **Press categories are found by themselves.** Many indexers keep magazines in a category of their own that Lire never asked for. It now reads their categories from Prowlarr once a day. A list set by hand in Settings still wins.
- Two magazines of the same name in two languages are shown as two magazines, the one whose issues are found first.

### Changed
- A magazine nobody shares says so, and one whose sources went quiet gives its last issue instead of promising the next one.
- Free magazines are folded at the bottom of the tab.

### Fixed
- Magazines > Search opened the manga search.
- Issues named `12 (313) 2026` (month, number, year) are read as issue 313 of December.
- An issue in English was taken for a French one when only its month told them apart (`March 2026`).

## [3.0.3] - 2026-12-23

### Fixed
- **A book that had arrived stayed "being indexed" for ever.** Kavita names the author's folder where Lire waited for the book's (`<Author>/<Title>`). Lire now looks at the exact folder, and stops waiting after two hours whatever happens. The message shows the title instead of the folder.
- **Deleting a book aimed at the folder of its author** when read from Kavita: refused as soon as the author had a second book, and an audiobook or a book not indexed yet in that folder would have gone with it. Only the book's own folder is deleted now, and the author's when it is left empty.
- Reading progress in a book is put back after its file is renamed, as it already was for manga and comics.
- Audiobooks are no longer announced as being imported into Kavita or Komga, which never list them.

## [3.0.2] - 2026-12-23

### Fixed
- **Opening a long series could get you locked out of your own server.** The shelf of 3.0.0 asked for one picture per volume, each at its own address. Behind CrowdSec, more than 40 different addresses in a burst count as a robot (`http-crawl-non_statics`) and the visitor is banned for hours, from every site of the server. The spines of a series now come together, one picture for 60 volumes, and covers keep their id in the query (`/api/cover/series?id=...`), so a page of covers is no longer mistaken for a crawl. The old addresses still answer. If you added an exception for Lire, you can remove it.
- **A connection that hangs no longer leaves a page loading for ever.** After 10 seconds of silence Lire asks the server for a sign of life; without one, the page says so and loads again by itself when the server is back. Slow searches are not cut short.
- Without a connection, starting Lire says that the server does not answer instead of showing the sign-in form, and the copy kept on the device opens after 6 seconds instead of minutes.
- **Volumes shipped as folders of chapters** (`Volume 70/Chapter 758/01.jpg`) are packed into one CBZ per volume. They were left as loose images, so the volume was missing from the readers.

## [3.0.1] - 2026-12-23

### Fixed
- **Kavita**: when the Kavita session had expired, opening a book from Lire went through Kavita's sign-in and ended on its home page. People who sign in with the shared provider now land on the volume they picked. People who sign in to Kavita with a password are never sent to the provider.
- **Komga**: after a sign-in, Komga goes to the book straight away. A new script, `reader-next.js`, does it at the top of Komga's page, before Komga loads its own 4 MB; the overlay still does it for proxies without the new line.
- The files the proxy injects into the readers' pages (`kavita-overlay.js`, `kavita-overlay.css`, `reader-next.js`) are served with `Cache-Control: no-cache` and left out of Lire's offline cache, so a browser never keeps an old copy any more.

### Changed
- Proxy example in the guide: the overlay is `?v=2`, `/komga/` gets the `<head>` line, and both locations compress the readers' scripts again (`gzip_types`), about four times smaller.

## [3.0.0] - 2026-12-23

A new interface. Everything Lire did is still there, at the same addresses, in fewer places.

### Added
- **The library is a shelf.** What you are reading stands on it as a real book, in volume: its spine, its thickness, its cover, and a bookmark where you stopped. Swipe or use the arrows to take another one, open it to resume. The cover in front lights the room.
- **One shelf per series** (`#/etagere/<id>`): every volume side by side by its spine, the ones you have read, the ones on their way filling up as they download, and the gaps. The page that finds volumes shows the same shelf, so what you own, what will be downloaded and what is missing are seen at once.
- Downloads are covers that fill from the bottom as they arrive, for everyone.
- Covers of single volumes, and spines cut from them, served by Lire.

### Changed
- **Four entries instead of eleven**: Library, Search, Activity, Settings (three for members). On phones, a bar with the same four.
- **Activity** starts with what needs you: requests to approve, then downloads, then the volumes nobody has found yet. Calendar and History are one tap away; blocklist, manual import, missing volumes and requests are behind the "..." button. Everything a download can do is in its own menu.
- **Settings** are six groups: Libraries, Search, Downloads, Notifications, Accounts, System. What people change comes first; addresses, keys, folders and categories are folded. The save button shows only when there is something to save.
- Approval of members' requests is switched on the Accounts page.
- Series page: one button next to the volume. It follows you when you scroll down to the sources.
- Filters of the library fit in one search field and one button.

### Fixed
- A download that is finished but waiting for the library to be scanned no longer looks stuck at 100 %.
- A series that is not in the library yet shows its cover while it downloads.

## [2.8.0] - 2026-12-23

### Added
- **Import my library** (account menu): bring what you already have, from another tool or from your own disk.
  - **My files** (admins): drop files or whole folders from the browser. Lire works out series and volumes from the files themselves (ComicInfo, EPUB), their names and their folders, shows the result, and files them in one click. An upload that was cut resumes where it stopped. What you already own is set apart, never replaced.
  - **My list** (everyone): an export from Goodreads, MyAnimeList, Babelio or Calibre, a spreadsheet, or titles typed one per line. Lire follows each series after the last volume you have, so nothing is downloaded twice. Members' choices wait for approval.
- Tasks: "Imported lists" in System > Tasks.

## [2.7.0] - 2026-12-23

### Added
- "Get everything" can be asked while the search is still running: Lire picks the best sources once every indexer has answered, then downloads them, even if you have left the page. Members' requests still wait for approval.

### Changed
- A manga or comics page opens at once and fills in while the indexers answer. Each indexer is asked on its own, so a slow one no longer holds the others back. The number of requests they receive does not change.
- Opening a series again after a while shows its last sources while Lire refreshes them, and keeps them when the indexers are down.
- Two people opening the same series share one search.
- Downloads of many volumes start faster: their links are read four at a time instead of one by one.
- A finished download reaches the library sooner: the importer looks every 8 seconds while something is on the way, instead of every 45.
- Search: going back or deleting a letter shows known results at once, and the page no longer blinks when they have not changed.
- Series page: more than five chosen sources are folded into one line.

### Fixed
- Phone: the size of a source sits next to its volume instead of on a line of its own.

## [2.6.3] - 2026-12-23

### Fixed
- Books and magazines with Kavita 0.9.2: Lire can create their libraries again. This Kavita refuses a new library without a metadata provider, so every first book or magazine download failed.
- When a reader refuses to create a library, the message gives its reason instead of saying the folder is not mounted.

## [2.6.2] - 2026-12-13

### Changed
- Lire is now free software under the GNU Affero General Public License v3.0 (AGPL-3.0). Use it, change it and share it for any purpose; a modified version you distribute or run as a network service must publish its source under the same license. Versions up to 2.6.1 were released under the PolyForm Noncommercial License 1.0.0.

### Added
- A "Source code" link in the account menu, for every user.

## [2.6.1] - 2026-12-13

### Fixed
- English shows percentages as "92%" (French keeps "92 %" with a no-break space and its decimal comma).
- Calendar: chips read "Vol. 70" in English, and a narrow day cuts the title, never the volume or issue number; "expected" gets its own line.
- iPhone: the card of a followed free magazine no longer overlaps the next one; state tags ("Following", "Already here", "Downloading") keep their tag shape.
- iPhone: the Search kind tabs scroll with a fade instead of running off screen, and the search placeholder is shorter.
- History: the Event and Account filter lists are as wide as their longest choice.
- Continue cards: long titles keep clear of the remove button, and an audiobook's time left stays on one line.

## [2.6.0] - 2026-12-12

Lire now follows books, audiobooks and magazines next to manga and comics: one search, one library, the same downloads and readers.

### Added
- **Books**: a Books tab in Search and Library. Type a title or an author: Lire shows the works (Open Library, Google Books) and their editions in your language, one book page per work with its series, original title and one tile per format. Wanted books are searched every day and fetched as soon as a release appears.
- **Follow an author**: new books from today on are fetched automatically, ebooks by default; audiobooks are one tick away. Books you already own are left alone.
- **Free books**: public domain ebooks from Project Gutenberg (found through Gutendex) come straight from the source, no indexer needed.
- **Audiobooks with Audiobookshelf**: an Audiobook tile on each book page (Get, then Listen), narrator and length from Audible through your Audiobookshelf, "Continue" mixing reading and listening. Settings > Media gets the Audiobookshelf connection (address, API key, Test, advanced options folded). Without Audiobookshelf, no audio option shows.
- **Audiobook import**: a single m4b, a folder of MP3 or CD folders are flattened into the work folder (through the download client for files it still seeds), then scanned and matched in Audiobookshelf. Ebook and audiobook of one work share one folder, so Audiobookshelf shows them as one item.
- **Free audiobooks** from LibriVox, downloaded track by track into your library.
- Single sign-on reaches Audiobookshelf: people get their Audiobookshelf account under the email the provider vouches for, and System warns when Audiobookshelf does not match accounts by email.
- **Magazines**: follow a magazine by its name. Lire finds its record (Wikidata and your indexers), lists its issues, announces the next expected issue and files each one under a name Kavita and Komga read (`Title #130 (2026-03).pdf`, or `#202603` for dated magazines). Hors-série issues are their own series, with their own page and their own "Get the back issues" button.
- **Free magazines**: Paged Out!, PoC||GTFO and Phrack (converted to EPUB) come straight from their publishers, back issues included. An admin can add more by their feed address.
- Calendar: expected issues show with a clock, a dotted outline and the word "expected", and "late" once the date has passed.
- Manual import recognises magazine issues and hors-série by name.
- New variables in `lire.env.example`: `BOOKS_SAVE_ROOT`, `KAVITA_BOOKS_ROOT`, `KAVITA_BOOKS_LIBRARY`, `KOMGA_BOOKS_ROOT`, `KOMGA_BOOKS_LIBRARY`, `MAGAZINES_SAVE_ROOT`, `KAVITA_MAGAZINES_ROOT`, `KAVITA_MAGAZINES_LIBRARY`, `KOMGA_MAGAZINES_ROOT`, `KOMGA_MAGAZINES_LIBRARY`, `ABS_URL`, `ABS_API_KEY`, `ABS_LIBRARY`, `ABS_BOOKS_ROOT`, `ABS_PUBLIC_URL`, `AUDIOBOOK_CATEGORIES`, `AUDIOBOOK_SEARCH_CATEGORIES`. New optional mounts in `docker-compose.yml`: `/library/books` and `/library/magazines` (plus their `-lang` siblings).

### Changed
- Every kind (manga, comics, books, audiobooks, magazines) now goes through one registry, so Series, Missing, Activity, Calendar, approvals and notifications name each item the right way ("#141", "12/2026", "Hors-série 24", a book title) instead of "Vol. 3".
- Library headers and reading stats speak of books or issues on their tabs.
- On phones, the kind tabs scroll instead of running under the Manage button, and long titles are hyphenated instead of split anywhere.

### Security
- Direct downloads (free books, audiobooks and magazines) resolve each host once, refuse private and loopback addresses at every redirect and connect to the address that was checked, with a size cap, an extension allowlist and atomic writes.

## [2.5.0] - 2026-12-12

Komga joins Kavita, any download client joins qBittorrent, notifications leave Lire, and files Lire could not place can be imported by hand.

### Added
- **Komga support** with the same features as Kavita: library and owned volumes, scans, covers (AniList artwork pushed as the series poster), reading progress, "Continue reading" and the next volume, open a volume at a page, mark as unread, progress kept across a tidy, stats and year in review, one library per language, and twin accounts created, reset and removed from the Accounts page.
- **"Read in: Kavita | Komga"** in the account menu when both readers are set up: every link, resume point, progress, stat and year in review follows each person's choice. **Settings > Media** gets the default reader and the Komga connection (address, API key or administrator email and password, write-only secrets, a test button), plus Komga folders and library names when they differ from Kavita's.
- **Single sign-on reaches Komga**: with Komga served under `/komga` on Lire's domain and the same OpenID Connect provider, one sign-in opens a Lire session and a Komga session (and Kavita's), and a Komga session that has expired is renewed silently when a book is opened from Lire. People signing in for the first time get their Komga account under the email the provider vouches for, so Komga links them by email.
- New variables in `lire.env.example`: `KOMGA_URL`, `KOMGA_API_KEY`, `KOMGA_USER`, `KOMGA_PASSWORD`, `KOMGA_PUBLIC_URL`, `KOMGA_MANGA_ROOT`, `KOMGA_COMICS_ROOT`, `KOMGA_LIBRARY`, `KOMGA_COMICS_LIBRARY`, `DEFAULT_READER`. `KAVITA_URL` can now be left empty to run with Komga only.
- **Download clients**: besides qBittorrent, Lire drives Transmission, Deluge, rTorrent/ruTorrent, SABnzbd and NZBGet, as many as you like. Settings > Download adds, tests, enables, orders and removes them, and each client says what it cannot do.
- **Usenet**: NZB results from Prowlarr go to SABnzbd or NZBGet. Lire moves the finished job into the series folder without overwriting anything; seeder rules do not apply to it.
- **Notifications outside Lire** (Settings > Notifications): Discord, Telegram, ntfy, Gotify, Pushover, Slack, SMTP e-mail and a JSON webhook, with the events chosen per connection, a Test button, pause, background sending with 3 tries and a warning in System > Events.
- **"My notifications"**: each reader can get their own news (request accepted or refused, volumes arrived) on their ntfy topic or Discord webhook; the admin picks the ntfy server and can switch the option off.
- `health_issue` and `health_restored` events, with a new "Health watch" task.
- **Manual import** (Activity > Manual import): files Lire could not place, or any folder of a shelf, with Lire's guess (series, volume or special, shelf), editable one by one or in bulk. Moves keep seeding, never overwrite (`+2`) or delete (`.replaced`), keep reading progress, and the series chosen for a release name is remembered.
- Settings > Lists explains step by step how to get a free Google Books key and tests it against Google (exact refusal reason, key never shown back). Saving a key refreshes release dates right away, and the calendar tells admins when no key is set.

### Changed
- Interface texts name the reader each person reads in (or both readers, for what reaches both) instead of always saying Kavita.
- The database gains three account columns (reader choice, Komga key, the email confirmed by the provider), added in place on first start.
- Upgrade: a 2.4 database adopts its qBittorrent (`QBIT_*` variables) as the first download client; empty fields keep following those variables. `QBIT_URL` is now optional.
- Activity only offers the actions a download's client can do, and the System page probes every enabled client.
- The "Events" group of Settings > Notifications is now called "Admins' bell".
- The year in review is offered on the Library in December only, instead of all year.
- Komga accounts follow the provider email only when the provider marks it verified (`email_verified`); otherwise the twin account uses the Lire address. Removing a person removes only the Komga account Lire made for them. Password accounts from before 2.5.0 get their Komga twin at their next sign-in.

## [2.4.2] - 2026-12-12

### Fixed
- After tidying the library, each renamed series reads its volumes again once Kavita has rescanned it, instead of keeping the count it read during the rename ("2 of 27 known" for a complete series) until the next refresh hours later.
- When Kavita merges or drops series (after a tidy, or when files leave), Series follows: a series listed from the library goes with its Kavita series, and one someone follows is linked again to the series that holds its folder, instead of staying as an empty duplicate.

## [2.4.1] - 2026-12-12

### Fixed
- Reading progress saved before tidying is put back on books Kavita listed as loose chapters ("Series - 01 - Title") and reads as numbered volumes once renamed; progress already waiting is restored on the next pass.
- The interface string check of the test suite runs on Node 24.

## [2.4.0] - 2026-12-12

Lire becomes a Sonarr and Radarr for manga and comics: series are monitored volume by volume, missing volumes are searched until they are found, and everything Lire does is visible and adjustable from the app.

### Added
- **Series**: every series of the library is listed with its volumes (downloaded, downloading, missing, not out yet, not monitored), as posters or as a table, with filters and bulk editing. Monitoring is set per series and per volume, and new volumes can be monitored automatically.
- **Wanted**: missing volumes and volumes below the cutoff of their quality profile, with "Search all". Lire searches them on a schedule and reads the indexers' latest releases (RSS sync) in between.
- **Calendar**: release dates of the volumes to come, by month or as an agenda (Google Books, with an optional `GOOGLE_BOOKS_API_KEY`).
- **Activity**: the download queue (pause, resume, recheck, priority, remove with or without the files), the history of every grab, import, upgrade, rename and failure, and the blocklist.
- **Interactive search**: every release found for a series, with what Lire read in its name and why it was kept or rejected, and a manual grab.
- **Quality profiles**: preferred formats, cutoff and upgrades, digital release or scan, minimum seeders and size limits per volume. Release profiles require, ignore or prefer terms. An upgrade keeps the old file aside until the better one is in the library.
- **Import and renaming**: finished downloads are packed, renamed into clean series folders (when "Rename and tidy volumes on import" is on), scanned by Kavita and recorded in the history. The tidy plan for the existing library can be reviewed before anything moves.
- **Settings** in the app: media management, profiles, indexers, download client, lists, notifications, general and interface. Values from `lire.env` remain the defaults; a change applies without a restart, and secrets are never sent back to the browser.
- **System**: status and health checks, background tasks (run on demand), database backups and restore, events, the log, and an API key (`X-Api-Key`) for the documented endpoints.
- **Notifications**: a bell with what happened to your requests (imported, approved, refused with the reason) and, for admins, grabs, upgrades, failures and new requests, each of which can be switched off.
- **AniList lists**: a reader links a public AniList user name; series they are reading or planning are offered, or requested automatically when the sync is on.
- **Year in review**: pages, volumes, series, genres and the busiest month of a reader's year, from their own reading progress.
- English release names are understood (`v01`, `c001`, `(Digital)`, `3-in-1`), and untagged English releases are recognised as English.
- An Unraid template (`templates/lire.xml`) and setup notes for Unraid, TrueNAS SCALE and Synology, contributed by @ryansant1503-hash in #8.
- New variables in `lire.env.example`: `WANTED_SEARCH_HOURS`, `WANTED_SEARCH_MAX`, `RSS_SYNC_MINUTES`, `GOOGLE_BOOKS_API_KEY`, `MEMBER_APPROVAL`, `LOG_LEVEL`.

### Changed
- Navigation: admins get Series, Calendar, Activity, Wanted, Settings and System next to Library and Search (a sidebar on desktop and iPad, a tab bar with "More" on phones). Members keep a short one: Library, Search, Requests and the bell.
- "Follow new volumes" on a series page now monitors the series: it appears in Series, its missing volumes in Wanted. Follows made with earlier versions are converted on first start.
- `FOLLOW_INTERVAL_HOURS` now sets how often linked AniList lists are read; followed series are searched by the Wanted schedule instead.
- A volume count is shown only when it is proven for the language you read: "12 of 12" for a finished series, "70 of 78 known" while the total of the French edition is not known, and books without a number (one-shots, guides, albums named without one) are counted apart.
- The "Tidy" switch moved to Settings > Media ("Rename and tidy volumes on import").
- Static files are served as version 19; the installed app updates itself on next launch.

### Fixed
- A release named `[T01.T08]` is read as volumes 1 to 8, not as volumes 1 and 8; `Tome #05` is read as volume 5 and a trailing `[V2]` as a reupload, not as volume 2.
- The tidy plan finds the series name after a collection prefix and drops the volume title: `100% Marvel - Punisher - 01 - Title.cbr` becomes `Punisher T01.cbr`.
- Tab strips with more than four entries wrap instead of scrolling out of sight, and the library no longer shows a Wanted link to members who cannot open it.
- Books that Kavita files as chapters ("Tome #01", "Series - 03 - Title") count as owned volumes instead of leaving a series at "0 of 0".
- A guide, art book or novel is no longer attached to the series it is about, and the volume count of a homonym from another year is ignored.
- Volumes are learned from a release name only when several releases agree, so one badly named release no longer invents missing volumes.
- Reading progress on a special or a book without a number follows the file through a rename.
- A member who becomes trusted has their waiting AniList requests followed up; an untrusted member's follow never downloads on its own.
- A refused request tells the member the reason; a stalled download rings admins only when nothing could replace it.
- A database from 2.3.0 is upgraded in place on first start, and restoring an older backup brings it up to date.

## [2.3.0] - 2026-12-11

### Added
- Member requests: with `MEMBER_APPROVAL` on (the default), a member's download becomes a request that an admin approves or refuses (with an optional reason) from the new Approbations page, reached from the account menu. Trusted members skip the queue. Automatic follow is for trusted members only, and a follow owned by an untrusted member lists new volumes for review instead of fetching them.
- Library filters (Tout, Non lus, En cours, Terminés, Ajoutés récemment) and a title filter, kept in the address.
- Reading card on the library: the series furthest along, volumes read this month, pages read and series finished.
- "Reprendre" shows the next volume to open when one is finished, and offers to complete the missing volumes.
- Stuck sources on the Downloads page for admins, with a "Remplacer la source" button that uses the watchdog's own logic.
- Installable app: shortcuts to Search and Downloads, a maskable icon, an offline banner and a one-time install hint on iPad and iPhone.
- "Lier mon compte SSO" in the account menu: single sign-on attaches to an existing account only when its owner asks.

### Changed
- New interface: design tokens, a bottom tab bar on phones, an account menu, live download progress, icon and word status everywhere, and an error block with "Réessayer" naming the service that does not answer.
- The series shelf keeps rows of equal length and the cover glow fades out smoothly; "Disponible en" shows the series language again.
- The watchdog never deletes anything: a stalled download is paused and tagged `lire-stalled`, and its release is set aside for `BLACKLIST_DAYS` (14). New settings `STALL_HOURS` (6) and `STALL_METADATA_HOURS` (1).
- A service that does not answer returns HTTP 502 with `{"detail", "error"}` (`qbittorrent_down`, `prowlarr_down`, `kavita_down`, `anilist_down`, `search_down`, `upstream_down`); partial source searches are flagged on the series page.
- Background loops restart after any failure and `/healthz` answers 503 when one stops beating.

### Security
- API keys stay out of logs and URLs (Kavita key sent in a header), single sign-on links by subject claim, logout revokes the session, forwarded protocol trusted only from `TRUSTED_PROXIES`, database file created with mode 0600, Pillow 13.

## [2.2.1] - 2026-10-01

### Fixed
- "Continue reading" reopened volume 1 at page 0 for readers who started a series at a later volume: Lire now resumes the chapter read most recently (or the next one when it is finished) instead of Kavita's first unfinished chapter.

## [2.2.0] - 2026-10-01

### Added
- Accounts page creates the friend's Pocket ID account too (same email as Kavita, marked verified) and shows a one-time enrolment link to send; a "Sign-in link" button issues a new one for any account; deleting an account removes it at the provider.
- One sign-in for everything: after single sign-on Lire goes through Kavita's own sign-in (silent with a fresh provider session) and comes back, so the reader opens straight to the right volume.

## [2.1.0] - 2026-10-01

### Added
- Single sign-on with any OpenID Connect provider (authorization code with PKCE): a "Sign in with …" button above the password form, accounts created on first sign-in, password accounts kept.
- Reading progress linked automatically for single sign-on users: when Kavita shares Lire's domain, the page hands Lire the reader's own Kavita key once, and Lire checks that the key belongs to that reader.

## [2.0.0] - 2026-10-01

First public release.

### Library and reading
- Library home with a "Continue reading" row (Kavita's On Deck, per account) that opens the reader at your page; a series can be removed from it, which marks it unread for that reader only.
- Detail sheet with synopsis in your language, reading progress, and a volume and page picker that opens Kavita's reader exactly there.
- Accounts for friends, each with a twin Kavita account.
- French and English interface; synopses from MangaDex and AniList, with optional translation by a local LLM (Ollama).

### Finding and fetching
- Series search across AniList, Kitsu (typo recovery) and MangaDex; trending and all-time favourite manga, plus curated comics essentials and the latest comics releases on your indexers.
- Parser for manga and comics release names: volume ranges, packs, lists, counts, editions, formats and languages, with explicit reasons for every release left out.
- Weighted set cover planner choosing the fewest, healthiest releases for every missing volume, shown as a shelf of owned, on the way, planned, missing and unavailable volumes.
- Release language per series (French, English, Japanese, Spanish, Italian, German), remembered per reader, each language in its own Kavita library created on first use.
- Followed series: checked on a schedule, new volumes after the last one owned are fetched automatically; volumes only found inside mostly-owned packs are left for review.
- Watchdog replacing stalled downloads with the best available alternative.
- Releases made of loose images are packed into one CBZ per volume, and Lire's Kavita libraries skip loose images so a series never appears twice.

### Operations
- Installable PWA designed for tablets; hardened container (read-only, no capabilities, unprivileged); multi-arch image on GHCR, started and checked in CI before every release.

[2.2.1]: https://github.com/Joopinhontas/lire/releases/tag/v2.2.1
[2.2.0]: https://github.com/Joopinhontas/lire/releases/tag/v2.2.0
[2.1.0]: https://github.com/Joopinhontas/lire/releases/tag/v2.1.0
[2.0.0]: https://github.com/Joopinhontas/lire/releases/tag/v2.0.0
