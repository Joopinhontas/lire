<div align="center">

# Lire.

**Sonarr et Radarr, pour les mangas et la BD.**

Lire est un gestionnaire de séries auto-hébergé, pensé pour des tomes plutôt que des épisodes. Ajoute une série une fois : Lire la suit tome par tome, comprend les noms de sorties renvoyés par les indexeurs que tu configures dans Prowlarr, récupère le plus petit ensemble de téléchargements qui couvre ce qui manque, cherche jusqu'à ce que chaque tome soit là, et range le tout directement dans [Kavita](https://www.kavitareader.com/) ou [Komga](https://komga.org/) (ou les deux), où tu le lis.

[![CI](https://github.com/Joopinhontas/lire/actions/workflows/ci.yml/badge.svg)](https://github.com/Joopinhontas/lire/actions/workflows/ci.yml)
[![Licence : PolyForm Noncommercial](https://img.shields.io/badge/licence-PolyForm%20Noncommercial%201.0.0-c43c1e)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Joopinhontas/lire?color=1f1f1f)](https://github.com/Joopinhontas/lire/releases)
[![Image](https://img.shields.io/badge/ghcr.io-amd64%20%C2%B7%20arm64-1f1f1f?logo=docker&logoColor=white)](https://github.com/Joopinhontas/lire/pkgs/container/lire)
![Python 3.12](https://img.shields.io/badge/python-3.12-1f1f1f)
![Sans build](https://img.shields.io/badge/front-JS%20natif%2C%20sans%20build-1f1f1f)

[English](README.md) · **Français**

<img src="docs/screenshots/fr-series.jpg" alt="Page série de Lire : Berserk et ses 43 tomes sur l'étagère" width="900">

</div>

---

## Pourquoi

Sonarr et Radarr ont rendu les films et les séries ennuyeux, au meilleur sens du terme : on demande une fois, ça arrive. Les livres n'ont jamais eu ça, et pour les mangas c'est pire. Une sortie manga s'appelle par exemple `Berserk (01-41+) (Miura) [Digital]`, les packs chevauchent les tomes à l'unité, les éditions (Perfect, Deluxe, Colossale…) se mélangent à l'édition normale, et aucun *arr n'y comprend rien. On finit par trier des noms de sorties à la main, tome par tome.

Lire fait cette lecture à ta place, puis fait ce que fait un *arr : il surveille tes séries, sait quels tomes manquent, les cherche à intervalle régulier, remplace un fichier quand un meilleur format apparaît et te dit ce qu'il a fait. Il est pensé pour celles et ceux qui hébergent leur bibliothèque et veulent la série complète, pas une liste de résultats.

## Ce que ça fait

### Suivre

- **Les séries, tome par tome.** Chaque série de ta bibliothèque est listée avec ses tomes : en bibliothèque, en téléchargement, manquant, pas encore sorti, non suivi. Suis une série entière, certains tomes ou seulement ceux à venir ; modifie plusieurs séries d'un coup.
- **Manquants.** Les tomes manquants et ceux sous le seuil de leur profil de qualité, dans une seule liste. Lire les cherche à intervalle régulier et lit entre-temps les dernières sorties des indexeurs (synchro RSS), jusqu'à les trouver.
- **Calendrier.** Les dates de sortie des tomes à venir, par mois ou en agenda.
- **Profils de qualité.** Formats préférés, seuil et améliorations, sortie numérique ou scan, sources minimales et limites de taille par tome. Les profils de sortie exigent, ignorent ou préfèrent des termes.
- **Des décomptes honnêtes.** « 12 sur 12 » seulement quand le total est prouvé pour la langue que tu lis ; « 70 sur 78 connus » sinon. Les livres sans numéro (one-shots, guides) sont comptés à part, et un guide n'est jamais pris pour la série dont il parle.

### Trouver et récupérer

- **Trouve la série, quoi que tu tapes.** AniList pour la fiche de référence, Kitsu pour rattraper les fautes de frappe, MangaDex pour les titres et les résumés en français.
- **Comprend les noms de sorties.** Un parseur testé transforme les titres en ensembles de tomes (`T01-T41`, `(01-41+)`, `Tome 12 + 3HS`, `v01-v12`, listes, décomptes), repère les éditions et écarte chapitres, artbooks, autres langues et formats illisibles, en expliquant pourquoi.
- **Planifie le téléchargement complet le moins cher.** Une couverture d'ensemble pondérée choisit le moins de téléchargements possible, les plus sains (éditions numériques officielles et CBZ d'abord), pour couvrir chaque tome qui te manque.
- **Recherche interactive.** Toutes les sorties trouvées pour une série, ce que Lire a lu dans leur nom, pourquoi elles sont gardées ou écartées, et un ajout à la main quand tu sais mieux.
- **Ne laisse jamais un téléchargement bloqué.** Un chien de garde remplace les téléchargements qui n'avancent plus depuis des heures par la meilleure sortie disponible couvrant les mêmes tomes. Il ne supprime jamais rien : le téléchargement bloqué est mis en pause dans qBittorrent, avec le tag `lire-stalled`, et sa sortie part un temps en liste noire.
- **Choisis la langue de tes tomes.** Chaque série affiche ce qui existe (« Disponible en FR 43 · EN 41 · JP 12 ») ; ton choix est mémorisé. Chaque langue a son dossier et sa propre bibliothèque dans la liseuse, créée automatiquement, pour que les éditions ne se mélangent jamais.
- **Comics et BD aussi.** Même parcours pour les comics et la BD franco-belge.

### Importer et ranger

- **Un seul circuit d'import.** Un téléchargement terminé est emballé (les images en vrac deviennent un CBZ par tome), renommé dans un dossier de série propre quand « Renommer et ranger les tomes à l'import » est activé, indexé par Kavita ou Komga, et inscrit dans l'historique.
- **Des améliorations sans perte.** Le fichier qu'une amélioration remplace est mis de côté tant que le meilleur n'est pas en bibliothèque.
- **Ranger la bibliothèque existante.** Lire propose un plan (ce qui va où) que tu relis avant que quoi que ce soit ne bouge.
- **Activité.** La file d'attente (pause, reprise, vérification, priorité, retrait), l'historique de chaque ajout, import, amélioration, renommage et échec, et la liste noire.

### Lire

- **Répond par une étagère.** Tomes déjà là, en route, prévus, introuvables ou sans source se lisent d'un coup d'œil, avant tout texte.
- **Kavita, Komga ou les deux.** Quand les deux sont configurés, chacun choisit où il lit depuis le menu de son compte (« Lire dans : Kavita | Komga ») ; liens, reprise, progression, statistiques et bilan de l'année suivent ce choix.
- **Reprend là où tu t'es arrêté.** La bibliothèque s'ouvre sur une rangée « Reprendre » (par compte) : un geste et la liseuse (Kavita ou Komga) s'ouvre à ta page. La fiche liste tous les tomes : choisis-en un, glisse jusqu'à la page voulue, le lecteur s'ouvre pile là.
- **T'aide à trouver la suivante.** Les tendances et les incontournables manga d'AniList, et côté BD une sélection d'incontournables plus les dernières sorties de tes indexeurs.
- **Listes AniList.** Un lecteur relie un nom d'utilisateur AniList public : ce qu'il lit ou prévoit de lire lui est proposé, ou demandé automatiquement.
- **Bilan de l'année.** Pages, tomes, séries, genres et mois le plus chargé de l'année d'un lecteur.

### Partager et administrer

- **Des comptes pour les amis, avec demandes.** L'administrateur crée un compte en un geste (chacun reçoit un compte jumeau dans Kavita et dans Komga). Le téléchargement d'un membre est une demande qu'un admin approuve ou refuse ; les membres de confiance passent directement. Les membres voient une interface courte : Bibliothèque, Chercher, Demandes et une cloche de notifications.
- **Notifications.** Ce qu'il advient de tes demandes ; pour les admins, ajouts, améliorations, échecs et nouvelles demandes, chacun pouvant être coupé.
- **Les réglages dans l'appli.** Médias, profils, indexeurs, téléchargement, listes, notifications, général, interface. `lire.env` donne les valeurs par défaut ; un changement s'applique sans redémarrage et les secrets ne repartent jamais vers le navigateur.
- **Système.** État et contrôles de santé, tâches de fond à lancer à la demande, sauvegardes de la base et restauration, événements, journal, et une clé d'API pour tes scripts.
- **Interface en français et en anglais**, modifiable à tout moment. Les résumés suivent ta langue : français depuis MangaDex, anglais depuis AniList, et un LLM local optionnel (Ollama) traduit le reste.
- **Pensé pour le canapé.** Une PWA installable conçue sur iPad : barre latérale sur iPad et ordinateur, barre d'onglets sur téléphone, cibles tactiles de 44 px, clavier, mouvements réduits, contraste WCAG AA sur fond sombre, et aucun état dit par la seule couleur.

## Captures d'écran

Toutes les captures utilisent des données inventées.

| | |
| --- | --- |
| <img src="docs/screenshots/fr-monitor.jpg" alt="Séries : affiches avec ce qui est là et ce qui manque" width="440"> | <img src="docs/screenshots/fr-volumes.jpg" alt="Une série tome par tome" width="440"> |
| <img src="docs/screenshots/fr-wanted.jpg" alt="Manquants : les tomes à trouver" width="440"> | <img src="docs/screenshots/fr-calendar.jpg" alt="Calendrier des tomes à venir" width="440"> |
| <img src="docs/screenshots/fr-activity.jpg" alt="Activité : file d'attente et historique" width="440"> | <img src="docs/screenshots/fr-settings.jpg" alt="Réglages" width="440"> |

<table>
  <tr>
    <td><img src="docs/screenshots/fr-search.jpg" alt="Recherche" width="440"></td>
    <td><img src="docs/screenshots/fr-library.jpg" alt="Bibliothèque" width="440"></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/screenshots/fr-details.jpg" alt="Fiche série avec progression de lecture" width="440"></td>
  </tr>
</table>

## Comment ça marche

```mermaid
flowchart LR
  U[Toi] -->|"Berserk"| L(Lire)
  L -->|titres, résumé| M[AniList · Kitsu · MangaDex]
  L -->|cherche chaque alias| P[Prowlarr]
  P --> T[(Tes indexeurs)]
  L -->|analyse, plan, ajout| Q[qBittorrent]
  Q -->|un dossier par série| D[(Dossier bibliothèque)]
  L -->|scan, couvertures, progression| K[Kavita et/ou Komga]
  K --> D
  U -->|lit| K
```

1. **Résoudre** la série et rassembler tous ses alias (français, anglais, romaji, synonymes).
2. **Chercher** dans Prowlarr avec les meilleurs alias en parallèle et fusionner les résultats.
3. **Analyser** chaque sortie (`app/parse.py`) : série, édition, format, langue, tomes.
4. **Planifier** (`app/plan.py`) : couverture gloutonne pondérée des tomes manquants, puis élagage des choix redondants ; les numéros de tomes invraisemblables sont plafonnés d'après le nombre connu.
5. **Lancer** : les téléchargements partent dans qBittorrent avec un dossier par série et des tags, et le chien de garde remplace ceux qui bloquent.
6. **Importer** (`app/importer.py`) : emballer, renommer, mettre de côté le fichier remplacé, demander le scan à Kavita et/ou Komga, écrire l'historique, notifier.
7. **Suivre** (`app/monitor.py`) : rafraîchir chaque série (fichiers, métadonnées, dates de sortie), chercher ce qui manque à intervalle régulier, lire entre-temps les dernières sorties des indexeurs.

## Prérequis

| Brique | Rôle |
| --- | --- |
| Docker + Compose | Fait tourner Lire |
| [Prowlarr](https://prowlarr.com/) | Interroge les indexeurs que tu configures |
| [qBittorrent](https://www.qbittorrent.org/) | Client de téléchargement, interface web activée |
| [Kavita](https://www.kavitareader.com/) 0.8+ et/ou [Komga](https://komga.org/) 1.x | Bibliothèque et liseuse : une bibliothèque mangas, une comics en option |
| [Ollama](https://ollama.com/) (optionnel) | Traduit les résumés disponibles dans une seule langue |
| Clé d'API Google Books (optionnelle) | Dates de sortie du calendrier : sans clé, les requêtes sont refusées. La clé est gratuite : dans la [console Google Cloud](https://console.cloud.google.com/), crée un projet, active « Books API » (API et services > Bibliothèque), puis Identifiants > Créer des identifiants > Clé API, restreinte à la Books API. Colle-la dans Réglages > Listes et appuie sur « Tester la clé » |

qBittorrent, la ou les liseuses et Lire doivent voir les mêmes dossiers : qBittorrent y écrit, Kavita et Komga les lisent, Lire les monte pour supprimer proprement une série.

## Démarrage rapide

```bash
git clone https://github.com/Joopinhontas/lire.git
cd lire
cp lire.env.example lire.env && chmod 600 lire.env
# renseigne LIRE_PASSWORD, SESSION_SECRET, les URL et clés de Prowlarr / qBittorrent / Kavita
echo "MANGA_DIR=/srv/media/manga"   >> .env    # dossiers de l'hôte partagés avec qBittorrent et Kavita
echo "COMICS_DIR=/srv/media/comics" >> .env
docker compose up -d
```

L'image prête à l'emploi tourne sur amd64 et arm64 (Raspberry Pi, la plupart des NAS). Fige une version avec `LIRE_VERSION=1.0.0` dans `.env`, ou construis depuis les sources avec `docker compose up -d --build`.

Ouvre `http://localhost:8160` et connecte-toi en `admin` avec `LIRE_PASSWORD`. Au premier démarrage, Lire liste dans **Séries** celles qui sont déjà dans tes bibliothèques Kavita, non suivies : rien n'est cherché ni téléchargé tant que tu ne suis pas une série ou n'en demandes pas une. Venir de la 2.3 ne demande rien : la base est migrée au premier démarrage et tes séries suivies restent suivies.

Pour y accéder d'ailleurs, mets `LIRE_BIND=0.0.0.0:8160` dans `.env` et place Lire derrière ton reverse proxy HTTPS (Lire pose lui-même sa CSP et ses en-têtes de sécurité ; laisse le proxy ajouter HSTS).

### Configuration

Connexions et secrets vivent dans `lire.env` ; [`lire.env.example`](lire.env.example) documente chaque variable. La plupart ne donnent qu'une valeur par défaut : les **Réglages** de l'appli montrent chaque option, d'où vient sa valeur, et enregistrent un changement sans redémarrage. Les plus utiles :

| Variable | Défaut | Sens |
| --- | --- | --- |
| `KAVITA_LIBRARY` / `KAVITA_COMICS_LIBRARY` | `Mangas` / `Comics & BD` | Noms des bibliothèques Kavita |
| `MANGA_SAVE_ROOT` / `COMICS_SAVE_ROOT` | `/data/manga` / `/data/comics` | Dossiers de destination vus par qBittorrent |
| `KAVITA_MANGA_ROOT` / `KAVITA_COMICS_ROOT` | `/manga` / `/comics` | Les mêmes dossiers vus par Kavita |
| `KOMGA_URL` / `KOMGA_API_KEY` | vide | Komga, à la place de Kavita ou à côté (voir plus bas) |
| `DEFAULT_READER` | `kavita` | Liseuse des comptes qui n'en ont pas choisi |
| `PROWLARR_CATEGORIES` | `7000` | Catégories interrogées |
| `MANGA_CATEGORIES` / `COMICS_CATEGORIES` | `7030` | Catégories qu'une sortie doit porter pour compter (les ids propres à ton indexeur s'il en a) |
| `KAVITA_PUBLIC_URL` | `KAVITA_URL` | Adresse ouverte par les lecteurs |
| `OLLAMA_URL` | vide | Active la traduction des résumés |
| `MEMBER_APPROVAL` | `true` | Les téléchargements des membres attendent l'accord d'un admin |
| `WANTED_SEARCH_HOURS` / `WANTED_SEARCH_MAX` | `24` / `3` | Heures entre deux recherches automatiques d'une série, et séries cherchées par passe |
| `RSS_SYNC_MINUTES` | `30` | Minutes entre deux lectures des dernières sorties des indexeurs |
| `GOOGLE_BOOKS_API_KEY` | vide | Dates de sortie du calendrier |
| `FOLLOW_INTERVAL_HOURS` | `12` | Heures entre deux lectures des listes AniList reliées par les lecteurs |
| `STALL_HOURS` / `BLACKLIST_DAYS` | `6` / `14` | Quand un téléchargement est jugé bloqué, et combien de temps sa sortie reste en liste noire |
| `LOG_LEVEL` | `INFO` | Niveau du journal affiché dans Système |

### Clients de téléchargement

qBittorrent reste le client par défaut, et Lire peut en piloter autant que voulu côte à côte : **Réglages > Téléchargement > Clients de téléchargement** les ajoute, les teste, les active, les ordonne et les retire. Chacun a son adresse, ses identifiants, une catégorie et un dossier par rayon (tels que ce client les voit ; vides, ce sont ceux de la page et de Gestion des médias) et une priorité : une sortie part au premier client actif de son protocole. Mots de passe et clés d'API sont en écriture seule.

| Client | Protocole | Ce qu'il ne sait pas faire |
| --- | --- | --- |
| qBittorrent | torrent | Tout marche, comme avant |
| Transmission | torrent | Renomme seulement dans le même dossier : un fichier qui en sortirait garde son nom ; pas d'étiquettes (Lire les garde) |
| Deluge (Web UI) | torrent | Pas d'étiquettes : Lire les garde lui-même |
| rTorrent / ruTorrent (XML-RPC, `/RPC2`) | torrent | Ni renommage, ni déplacement, ni ordre de file, ne supprime jamais les fichiers |
| SABnzbd | usenet | Pas de revérification ; Lire renomme sur le disque, rien n'est partagé |
| NZBGet | usenet | Pas de revérification, ne supprime jamais les fichiers |

La page affiche ces limites pour chaque client, et Activité ne propose que les actions que le client d'un téléchargement sait faire. Les résultats usenet apparaissent dans les recherches dès qu'un client usenet est actif ; le nombre de sources et son minimum ne les concernent pas. Dans le client usenet, range chaque catégorie dans un sous-dossier de son rayon (par exemple `/data/manga/.usenet`) : à la fin d'un téléchargement, Lire le déplace dans le dossier de la série, sans jamais rien écraser. Une base 2.4 continue de marcher : ses réglages `QBIT_*` deviennent le premier client, et un client qBittorrent dont l'adresse, l'identifiant ou le mot de passe reste vide continue de les suivre. SABnzbd vérifie les noms d'hôte : ajoute celui par lequel Lire le joint à son `host_whitelist`.

### AniList

Rien à configurer : un lecteur ouvre **Ma liste AniList** dans le menu du compte et donne un nom d'utilisateur AniList public. Lire montre ce qu'il lit ou prévoit de lire et qui n'est pas encore en bibliothèque, et peut le demander automatiquement (pour les membres, en passant par les approbations).

### Import manuel

Quand Lire ne sait pas lire un nom de fichier (pas de numéro de tome, des chapitres, un dossier de sortie à la racine d'une étagère), le fichier reste où il est et apparaît dans **Activité > Import manuel** (aussi dans la navigation, et en lien depuis le plan de rangement). Chaque fichier arrive avec la proposition de Lire : série, tome ou hors-série, étagère, édition. Corrige-la (une série que Lire connaît, une trouvée sur AniList, ou un nouveau dossier), vérifie le nom qu'il recevra et ce qui gêne, puis importe un fichier ou toute une sélection ; pour une sélection, les numéros de tome sont lus dans chaque nom. Un nom déjà pris donne un doublon `+2` ; un tome déjà présent n'est remplacé que si tu le coches, et l'ancien fichier est mis de côté avec le suffixe `.replaced`, jamais supprimé. Les fichiers qu'un torrent partage bougent via qBittorrent et continuent d'être partagés (un déplacement hors du dossier du torrent est refusé). La progression de lecture est gardée, Kavita relit la série, l'historique note l'import, et la série choisie pour un nom de sortie est retenue pour la suivante. **Parcourir un dossier** liste tous les livres de n'importe quel dossier de tes étagères, et rien en dehors.

### Clé d'API

**Réglages > Général** crée une clé d'API. Envoyée dans l'en-tête `X-Api-Key`, elle ouvre une partie documentée de l'API (séries, manquants, calendrier, file d'attente, historique, état du système) à tes scripts et tableaux de bord ; la liste des points d'accès est affichée à côté de la clé. Seule son empreinte est conservée et elle se révoque à tout moment.

### Notifications (Discord, Telegram, ntfy, e-mail...)

**Réglages > Notifications** regroupe les connexions, comme le Connect de Sonarr : Discord, Telegram, ntfy, Gotify, Pushover, Slack, e-mail (SMTP) et un webhook générique. Chacune choisit ses événements (téléchargement lancé, importé, amélioré, renommé, téléchargement bloqué, source mise de côté, série supprimée, téléchargement retiré, demande créée, acceptée ou refusée, problème de santé et sa fin) et a un bouton **Tester**. Les messages sont courts, dans la langue d'interface réglée (français par défaut), avec la série, les tomes et un lien vers Lire quand `PUBLIC_URL` est renseignée. Ils partent en arrière-plan : délai de 10 s, trois essais (à 15 s puis 90 s d'écart) si le service ne répond pas, puis un avertissement dans **Système > Événements** ; un import ne les attend jamais. Les secrets (jetons, adresses de webhook, mot de passe SMTP) sont en écriture seule.

Un lecteur peut aussi recevoir ses propres nouvelles (demande acceptée ou refusée, tomes demandés arrivés) sur son sujet ntfy ou son webhook Discord, depuis **Mes notifications** dans le menu du compte. Le serveur ntfy est celui des réglages (`READER_NTFY_SERVER`, https://ntfy.sh par défaut) et l'option peut être coupée.

Le webhook générique reçoit un JSON en `POST` (avec `Authorization: Bearer <jeton>` si un jeton est renseigné) :

```json
{"app": "lire", "version": "2.4.2", "event": "grabbed", "title": "Téléchargement lancé",
 "message": "Berserk, tomes 7-9\nBerserk T07-09 [CBZ]", "url": "https://lire.example.org/#/activite",
 "at": "2026-12-12T09:49:04Z", "series": "Berserk", "volumes": "7-9", "release": "Berserk T07-09 [CBZ]",
 "details": {"kind": "manga", "lang": "fr"}}
```

`event` vaut `grabbed`, `imported`, `upgraded`, `renamed`, `failed`, `blocklisted`, `deleted`, `removed`, `request_created`, `request_approved`, `request_refused`, `health_issue`, `health_restored` ou `test` ; `url` vaut `null` sans `PUBLIC_URL`.

### Plusieurs langues

Le français est la langue par défaut, mais une série peut aussi être récupérée en anglais, japonais (raw), espagnol, italien ou allemand. Lire lit les tags de langue dans les titres ; pour les indexeurs dont les sorties n'en ont pas, déclare leur langue avec `INDEXER_LANGS=5:en` (ids d'indexeurs Prowlarr) ou `CATEGORY_LANGS` (ids de catégories). Les autres langues vont dans `manga-lang/<code>` à côté de ton dossier manga : monte-le dans Kavita (et Komga) en `/manga-lang` (et `comics-lang` en `/comics-lang`), Lire crée « Mangas EN », « Mangas JP »… dans chaque liseuse à la première utilisation et les ouvre à tous les comptes.

### Komga (à la place de Kavita, ou à côté)

Lire pilote [Komga](https://komga.org/) comme Kavita : bibliothèque et tomes possédés, scans, couvertures (l'illustration AniList poussée comme affiche de la série), progression de lecture, « Reprendre », marquer comme non lu, progression gardée après un rangement, statistiques et bilan de l'année, comptes jumeaux depuis la page Comptes, et une bibliothèque par langue. Renseigne `KOMGA_URL` (avec `/komga` si Komga tourne avec `SERVER_SERVLET_CONTEXT_PATH=/komga`) et soit `KOMGA_API_KEY` (une clé d'API d'un administrateur Komga), soit `KOMGA_USER` / `KOMGA_PASSWORD` ; tout se règle aussi dans **Réglages > Médias**, avec un bouton de test.

- **Les deux liseuses à la fois** : elles indexent les mêmes dossiers. Chacun bascule depuis le menu de son compte ; `DEFAULT_READER` (ou les Réglages) fixe la liseuse de ceux qui n'ont pas choisi. Ce que Lire compte comme téléchargé se lit dans Kavita quand il est configuré, sinon dans Komga ; scans, nouvelles bibliothèques, couvertures et comptes vont dans les deux.
- **Chemins ou noms différents** : `KOMGA_MANGA_ROOT`, `KOMGA_COMICS_ROOT`, `KOMGA_LIBRARY` et `KOMGA_COMICS_LIBRARY` reprennent par défaut les valeurs de Kavita.
- **Différences** : Komga scanne une bibliothèque entière, pas un dossier, donc un import rescanne la bibliothèque qui le contient. Komga ne lit jamais les images en vrac, il n'y a donc rien à désactiver (Lire les emballe toujours en CBZ). Lire n'utilise pas les profils de lecture de Kavita, il n'y a donc rien à reporter ; Komga garde son propre sens de lecture par série. Komga ne laisse un compte créer que ses propres clés d'API : Lire crée chaque jumeau avec un mot de passe et en tire la clé, et pour un compte qui existait déjà dans Komga il prend la clé dans la session Komga de la personne, la première fois qu'elle ouvre Lire avec Komga connecté.

### Kavita ou Komga dans Lire (optionnel, idéal sur iPad)

Si Kavita tourne avec l'URL de base `/kavita/` (Komga avec `SERVER_SERVLET_CONTEXT_PATH=/komga`) et que ton proxy le sert sous le domaine de Lire, renseigne `PUBLIC_URL` : Lire ouvre alors le lecteur dans la même app installée au lieu d'un nouvel onglet.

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
    proxy_buffering off;                       # mises à jour en direct de Komga (server-sent events)
    # Optionnel, pour les deux locations : un bouton « revenir à Lire » sur les pages de la liseuse. Il termine
    # aussi la connexion unique de Lire vers Komga (voir plus bas) : garde-le sur /komga/ si tu utilises le SSO.
    proxy_set_header Accept-Encoding "";
    sub_filter_once on;
    sub_filter '</body>' '<a id="lire-back" href="/" aria-label="Revenir à Lire">Lire</a><link rel="stylesheet" href="/static/kavita-overlay.css?v=1"><script src="/static/kavita-overlay.js?v=1" defer></script></body>';
}
```

Donne à Komga `SERVER_FORWARD_HEADERS_STRATEGY=framework` pour qu'il construise ses adresses de connexion avec l'hôte et le schéma publics.

### Connexion unique (SSO)

Lire et Kavita peuvent partager une seule connexion via n'importe quel fournisseur OpenID Connect (Pocket ID avec passkeys convient très bien à un serveur maison) :

1. Dans le fournisseur, crée deux clients : Lire, avec l'URL de retour `<PUBLIC_URL>/api/auth/oidc/callback`, et Kavita, avec `<URL de Kavita>/signin-oidc`.
2. Renseigne `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` et `OIDC_NAME` dans `lire.env`.
3. Active OpenID Connect dans Kavita (paramètres admin) avec le même fournisseur ; Kavita rattache les comptes existants par e-mail, donc donne à chacun la même adresse des deux côtés.

Les comptes à mot de passe continuent de fonctionner. Une personne connue du fournisseur obtient un compte Lire à sa première connexion. Avec Pocket ID et `POCKET_ID_API_KEY`, la page Comptes crée aussi le compte de connexion de chaque ami et te donne un lien d'enrôlement à usage unique à lui envoyer, et se connecter à Lire connecte à Kavita dans la même étape. Quand Kavita est servi sous le domaine de Lire, Lire relie la progression de lecture de chacun automatiquement à la première ouverture de Kavita.

**Komga** rejoint la même connexion quand il est servi sous le domaine de Lire (`/komga/` ci-dessus, avec les lignes du bouton) :

1. Dans le fournisseur, crée un troisième client, Komga, avec l'URL de retour `<PUBLIC_URL>/komga/login/oauth2/code/pocketid` (la dernière partie est l'identifiant d'enregistrement ci-dessous). Dans Pocket ID, active « Skip consent » sur les clients Lire et Komga (sinon chacun confirme une fois « Se connecter à Komga ? »).
2. Donne le fournisseur à Komga (réglages Spring Boot, en variables d'environnement) :
   ```
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_PROVIDER=pocketid
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_CLIENT_ID=<id du client>
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_CLIENT_SECRET=<secret du client>
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_CLIENT_NAME=Pocket ID
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_SCOPE=openid,email,profile
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_AUTHORIZATION_GRANT_TYPE=authorization_code
   SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_POCKETID_REDIRECT_URI={baseUrl}/{action}/oauth2/code/{registrationId}
   SPRING_SECURITY_OAUTH2_CLIENT_PROVIDER_POCKETID_ISSUER_URI=<OIDC_ISSUER>
   SPRING_SECURITY_OAUTH2_CLIENT_PROVIDER_POCKETID_USER_NAME_ATTRIBUTE=sub
   ```
3. Rien à régler dans Lire : il voit le fournisseur dans Komga et enchaîne les connexions.

Un clic sur le bouton de connexion ouvre alors une session Lire et une session Komga (et celle de Kavita, s'il est aussi configuré) : Lire connecte la personne, fait passer le navigateur par la connexion de Komga (silencieuse, la session du fournisseur est toute fraîche), et la page de Komga le renvoie vers Lire. Komga retrouve les gens par leur e-mail vérifié, comme Kavita : Lire crée chaque jumeau Komga sous l'e-mail donné par le fournisseur (`<nom>@lire.invalid` pour les comptes créés depuis la page Comptes), laisse donc `KOMGA_OAUTH2_ACCOUNT_CREATION` désactivé dans Komga. Quand la session Komga a expiré, ouvrir un tome depuis Lire reconnecte de la même façon et arrive sur le tome.

### Sur iPad

Ouvre Lire dans Safari, touche Partager puis **Sur l'écran d'accueil**. L'app tourne en plein écran, et Kavita ou Komga s'ouvre dedans quand la location ci-dessus est en place.

### Sur un NAS (Unraid, TrueNAS SCALE, Synology)

L'image est construite pour amd64 et arm64. Quel que soit le NAS, la seule règle est que qBittorrent, Kavita et Lire voient les mêmes dossiers de mangas et de BD : `MANGA_SAVE_ROOT` et `COMICS_SAVE_ROOT` sont ces dossiers vus par qBittorrent, `KAVITA_MANGA_ROOT` et `KAVITA_COMICS_ROOT` vus par Kavita, et Lire les monte en `/library/manga` et `/library/comics` (plus `/library/manga-lang` et `/library/comics-lang` pour les autres langues). Garde `/state` sur un stockage persistant.

- **Unraid** : copie [`templates/lire.xml`](templates/lire.xml) dans `/boot/config/plugins/dockerMan/templates-user/`, puis choisis-le dans Docker > Add Container. Il règle les montages, les options de durcissement du conteneur et toutes les variables, secrets masqués.
- **TrueNAS SCALE** : installe `ghcr.io/joopinhontas/lire:latest` en application personnalisée, avec des chemins hôte pour `/state` et les dossiers de la bibliothèque, et les variables de `lire.env.example`.
- **Synology Container Manager** : crée un projet à partir du `docker-compose.yml` de ce dépôt, avec `MANGA_DIR` et `COMICS_DIR` pointés sur tes dossiers et ton `lire.env` à côté.

## Sécurité

- Sessions : cookie `__Host-` signé HMAC, `HttpOnly`, `SameSite=Lax`, révoqué à chaque changement de mot de passe.
- Mots de passe hachés en scrypt ; connexion limitée par IP et par identifiant, comparaisons à temps constant.
- En-tête anti-CSRF sur toute écriture, routes réservées à l'admin, limites de débit par compte sur les recherches.
- Les secrets saisis dans les Réglages sont en écriture seule, et les clés d'API des autres services restent hors des journaux et des URL.
- CSP stricte, COOP, CORP, `Permissions-Policy`, `no-referrer`.
- Conteneur : racine en lecture seule, toutes les capabilities retirées, `no-new-privileges`, utilisateur non privilégié, dépendances figées et auditées.

Une faille ? Ouvre une [alerte de sécurité privée](https://github.com/Joopinhontas/lire/security/advisories/new) plutôt qu'une issue.

## Développement

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt pytest
pytest -q
```

Les tests tournent sur des noms de sorties réalistes (`tests/fixtures`). Quand un titre est mal compris, ajoute-le d'abord dans `tests/test_parse.py`, puis corrige le parseur. Le front est en modules ES natifs dans `app/static`, sans build ; les textes de l'interface vivent dans `app/static/i18n.js` et les deux dictionnaires qu'il fusionne, et doivent exister (`node tests/i18n_parity.mjs`, lancé par les tests) dans les deux langues. Les principes de design sont dans [`docs/DESIGN.md`](docs/DESIGN.md).

## Feuille de route

La suite se suit dans les [issues](https://github.com/Joopinhontas/lire/issues) : davantage de fixtures de sorties anglaises, d'autres langues pour l'interface, autres clients de téléchargement, et métadonnées poussées dans Kavita. Idées et questions sont les bienvenues dans les [Discussions](https://github.com/Joopinhontas/lire/discussions).

Si Lire t'épargne une soirée à trier des tomes à la main, une étoile aide d'autres lecteurs à le trouver.

## Usage responsable

Lire est un gestionnaire de bibliothèque. Il n'héberge aucun contenu, n'embarque aucun indexeur et ne pointe vers aucune source : il ne parle qu'aux services que tu configures toi-même. Tu es responsable de l'utiliser avec des sources et des contenus auxquels tu as le droit d'accéder selon les lois qui s'appliquent à toi. Soutiens les auteurs et les éditeurs que tu aimes, et achète les livres que tu aimes.

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE). Libre d'utiliser, d'étudier, de modifier et de partager pour tout usage non commercial : usage personnel, projets perso, recherche, enseignement, associations, institutions publiques. Le vendre, le proposer en service payant ou l'intégrer à un produit commercial demande une licence à part : ouvre une issue pour en parler.

C'est une licence « source disponible », pas une licence open source approuvée par l'OSI. C'est voulu : le projet reste un cadeau fait aux lecteurs, pas une matière première pour le service payant de quelqu'un d'autre.
