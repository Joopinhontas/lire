<div align="center">

<img src="docs/banner-fr.jpg" alt="Lire. Tape un nom, récupère toute l'étagère : mangas, BD, romans, livres audio et magazines." width="100%">

**Le \*arr qui manquait pour tout ce que tu lis.**

[![CI](https://github.com/Joopinhontas/lire/actions/workflows/ci.yml/badge.svg)](https://github.com/Joopinhontas/lire/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Joopinhontas/lire?color=1f1f1f)](https://github.com/Joopinhontas/lire/releases)
[![Image](https://img.shields.io/badge/ghcr.io-amd64%20%C2%B7%20arm64-1f1f1f?logo=docker&logoColor=white)](https://github.com/Joopinhontas/lire/pkgs/container/lire)
[![Licence : AGPL-3.0](https://img.shields.io/badge/licence-AGPL--3.0-c43c1e)](LICENSE)

[English](README.md) · **Français** · [Guide](docs/guide.fr.md)

</div>

Sonarr et Radarr ont rendu les films et les séries ennuyeux, au meilleur sens du terme : on demande une fois, ça arrive. La lecture n'a jamais eu ça. Une sortie manga s'appelle `Berserk (01-41+) (Miura) [Digital]`, un livre existe en cinq formats, un magazine en numéros et en hors-série, et aucun \*arr n'y comprend rien.

**Lire, si.** Tape un nom : Lire trouve l'œuvre, lit les noms de sorties renvoyés par tes indexeurs, récupère le moins de téléchargements possible pour couvrir ce qui manque, continue de chercher jusqu'à ce que l'étagère soit pleine, et range tout dans [Kavita](https://www.kavitareader.com/), [Komga](https://komga.org/) ou [Audiobookshelf](https://www.audiobookshelf.org/), où tu lis et tu écoutes.

## Une app, cinq étagères

<table>
<tr>
<td align="center" width="20%"><img src="docs/kinds/kind-manga.svg" width="40" alt=""><br><b>Mangas</b><br><sub>tome par tome, chaque édition à sa place</sub></td>
<td align="center" width="20%"><img src="docs/kinds/kind-comics.svg" width="40" alt=""><br><b>Comics et BD</b><br><sub>albums et recueils, même logique</sub></td>
<td align="center" width="20%"><img src="docs/kinds/kind-book.svg" width="40" alt=""><br><b>Romans</b><br><sub>suis un auteur, reçois ses nouveautés</sub></td>
<td align="center" width="20%"><img src="docs/kinds/kind-audio.svg" width="40" alt=""><br><b>Livres audio</b><br><sub>narrateur, durée, un geste pour écouter</sub></td>
<td align="center" width="20%"><img src="docs/kinds/kind-mag.svg" width="40" alt=""><br><b>Magazines</b><br><sub>chaque numéro, le prochain annoncé</sub></td>
</tr>
</table>

<p align="center">
<img src="docs/screenshots/fr-library.jpg" alt="La bibliothèque : Vinland Saga posé sur l'étagère comme un vrai livre, les autres séries à côté, et les couvertures dessous" width="49%">
<img src="docs/screenshots/fr-series.jpg" alt="Une série manga : 24 dos sur l'étagère, le tome 25 qui se remplit en se téléchargeant, les manquants en creux" width="49%">
</p>

## Ce qui change tout

<table>
<tr>
<td width="33%" valign="top">

### Il lit les noms de sorties

Un parseur testé transforme `T01-T41`, `(01-41+)`, `Tome 12 + 3HS` ou `v01-v12` en ensembles de tomes, repère les éditions, et écarte les chapitres, les artbooks et la mauvaise langue. Il te dit toujours pourquoi.

</td>
<td width="33%" valign="top">

### Il planifie le téléchargement

Une couverture d'ensemble pondérée choisit les sorties les moins nombreuses et les plus saines pour combler tes trous. Éditions numériques officielles et CBZ d'abord. Un chien de garde remplace ce qui bloque.

</td>
<td width="33%" valign="top">

### Il montre l'étagère

Tes livres y sont en volume, taillés dans leurs propres couvertures. En route, ils se remplissent ; manquants, ils laissent un creux. Tu le vois avant de lire un mot. Chaque état a sa forme et son libellé, rien ne repose sur la couleur seule.

</td>
</tr>
</table>

## Ce qu'il y a dedans

| | |
| --- | --- |
| **Apporter** | Ce que tu as déjà : dépose des fichiers ou des dossiers depuis le navigateur, ou une liste venue de Goodreads, MyAnimeList, Babelio, Calibre ou d'un tableur, et Lire suit chaque série après ton dernier tome |
| **Suivre** | Séries suivies, tomes manquants, calendrier des sorties à venir, profils de qualité, remplacements, comptes honnêtes (« 70 sur 78 connus ») |
| **Trouver** | AniList, MangaDex, Open Library, Google Books et Wikidata pour les fiches ; Prowlarr pour les sorties, affichées dès que chaque indexeur répond ; classiques gratuits de Project Gutenberg et LibriVox ; magazines gratuits chez leurs éditeurs |
| **Récupérer** | qBittorrent, Transmission, Deluge, rTorrent, SABnzbd et NZBGet, côte à côte, même sur une autre machine comme une seedbox |
| **Ranger** | Un dossier par série ou par œuvre, des noms que ta liseuse trie bien, une bibliothèque par langue, rien n'est jamais écrasé ni supprimé |
| **Lire** | « Reprendre » repart où tu t'es arrêté dans Kavita, Komga ou Audiobookshelf, à la bonne page ou à la bonne minute |
| **Partager** | Comptes pour les amis avec demandes et validations, connexion unique, notifications vers Discord, Telegram, ntfy, e-mail et plus |
| **Administrer** | Réglages dans l'app, contrôles de santé, sauvegardes, une clé d'API, interface en six langues, une PWA pensée pour l'iPad |

## Un tour d'horizon

<p align="center">
<img src="docs/screenshots/fr-activity.jpg" alt="Activité : les téléchargements sont des couvertures qui se remplissent par le bas" width="49%">
<img src="docs/screenshots/fr-search.jpg" alt="Chercher : les couvertures trouvées pour un titre" width="49%">
</p>
<p align="center">
<img src="docs/screenshots/fr-book.jpg" alt="La page d'un livre : Le Tour du monde en quatre-vingts jours, avec une tuile Livre numérique et une tuile Livre audio avec un bouton Écouter" width="49%">
<img src="docs/screenshots/fr-magazine.jpg" alt="La page d'un magazine : les numéros par année, ceux qu'on a cochés, le prochain attendu avec une horloge" width="49%">
</p>
<p align="center">
<img src="docs/screenshots/fr-phone-library.jpg" alt="La bibliothèque sur iPhone" width="24%">
<img src="docs/screenshots/fr-phone-series.jpg" alt="Une série sur iPhone" width="24%">
<img src="docs/screenshots/fr-phone-activity.jpg" alt="Les téléchargements sur iPhone" width="24%">
<img src="docs/screenshots/fr-phone-book.jpg" alt="La page d'un livre sur iPhone" width="24%">
</p>

<p align="center"><sub>Toutes les captures utilisent des données inventées.</sub></p>

## Démarrage rapide

Il te faut Docker, [Prowlarr](https://prowlarr.com/), un client de téléchargement et une liseuse ([Kavita](https://www.kavitareader.com/) 0.8+ ou [Komga](https://komga.org/) 1.x). [Audiobookshelf](https://www.audiobookshelf.org/) est optionnel, pour les livres audio.

```bash
git clone https://github.com/Joopinhontas/lire.git && cd lire
cp lire.env.example lire.env && chmod 600 lire.env
# renseigne LIRE_PASSWORD, SESSION_SECRET, les URL et clés de Prowlarr / qBittorrent / Kavita
echo "MANGA_DIR=/srv/media/manga"   >> .env    # dossiers de l'hôte partagés avec qBittorrent et Kavita
echo "COMICS_DIR=/srv/media/comics" >> .env
docker compose up -d
```

Ouvre `http://localhost:8160` et connecte-toi en `admin` avec `LIRE_PASSWORD`. Lire liste les séries déjà dans ta bibliothèque, sans les suivre : rien n'est téléchargé tant que tu ne le demandes pas. Tu viens d'un autre outil ? [Importer ma bibliothèque](docs/guide.fr.md#importer-ma-bibliothèque), dans le menu « ... » de la bibliothèque, prend tes fichiers ou ta liste. L'image tourne sur amd64 et arm64 (Raspberry Pi, la plupart des NAS).

## Aller plus loin

Le [guide](docs/guide.fr.md) couvre tout le reste, un sujet par section :

| Installer | Brancher | Faire tourner |
| --- | --- | --- |
| [Prérequis](docs/guide.fr.md#prérequis) | [Clients de téléchargement](docs/guide.fr.md#clients-de-téléchargement) | [Sur iPad](docs/guide.fr.md#sur-ipad) |
| [Configuration](docs/guide.fr.md#configuration) | [Komga](docs/guide.fr.md#komga-à-la-place-de-kavita-ou-à-côté) | [Sur un NAS](docs/guide.fr.md#sur-un-nas-unraid-truenas-scale-synology) |
| [Livres et livres audio](docs/guide.fr.md#livres-et-livres-audio) | [La liseuse dans Lire](docs/guide.fr.md#kavita-ou-komga-dans-lire-optionnel-idéal-sur-ipad) | [Importer ma bibliothèque](docs/guide.fr.md#importer-ma-bibliothèque) |
| [Magazines](docs/guide.fr.md#magazines) | [Connexion unique](docs/guide.fr.md#connexion-unique-sso) | [Clé d'API](docs/guide.fr.md#clé-dapi) |
| [Plusieurs langues](docs/guide.fr.md#plusieurs-langues) | [Notifications](docs/guide.fr.md#notifications-discord-telegram-ntfy-e-mail) | [Mettre à jour](docs/guide.fr.md#mettre-à-jour) |
| [Comment ça marche](docs/guide.fr.md#comment-ça-marche) | [AniList](docs/guide.fr.md#anilist) | [Sécurité](docs/guide.fr.md#sécurité) · [Développement](docs/guide.fr.md#développement) |

Les nouveautés récentes sont dans le [changelog](CHANGELOG.md). Une faille ? Ouvre une [alerte de sécurité privée](https://github.com/Joopinhontas/lire/security/advisories/new) plutôt qu'une issue. Idées et questions sont les bienvenues dans les [Discussions](https://github.com/Joopinhontas/lire/discussions).

Si Lire t'épargne une soirée à trier des tomes à la main, une étoile aide d'autres lecteurs à le trouver.

## Usage responsable

Lire est un gestionnaire de bibliothèque. Il n'héberge aucun contenu, n'embarque aucun indexeur et ne pointe vers aucune source : il ne parle qu'aux services que tu configures toi-même. Tu es responsable de l'utiliser avec des sources et des contenus auxquels tu as le droit d'accéder selon les lois qui s'appliquent à toi. Soutiens les auteurs et les éditeurs que tu aimes, et achète les livres que tu aimes.

## Licence

[GNU Affero General Public License v3.0](LICENSE). Lire est un logiciel libre : tu peux l'utiliser, l'étudier, le modifier et le partager, pour tout usage. Si tu distribues une version modifiée, ou si tu la fais tourner comme un service utilisé par d'autres personnes en réseau, tu dois publier son code source sous la même licence.

Les versions jusqu'à la 2.6.1 ont été publiées sous la PolyForm Noncommercial License 1.0.0.

Copyright (C) 2026 Joopinhontas et les contributeurs (https://github.com/Joopinhontas/lire)
