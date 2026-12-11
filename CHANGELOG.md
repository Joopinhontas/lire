# Changelog

All notable changes to Lire. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow [SemVer](https://semver.org/).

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
