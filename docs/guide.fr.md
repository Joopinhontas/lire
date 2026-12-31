# Guide de Lire

[Retour au README](../README.fr.md) · [English](guide.md) · **Français**

Tout pour installer et faire tourner Lire, un sujet par section. Tu découvres ? Commence par le [démarrage rapide](../README.fr.md#démarrage-rapide).

**Sommaire**

- [Comment ça marche](#comment-ça-marche)
- [Prérequis](#prérequis)
- [Configuration](#configuration)
- [Clients de téléchargement](#clients-de-téléchargement)
- [Livres et livres audio](#livres-et-livres-audio)
- [Magazines](#magazines)
- [Plusieurs langues](#plusieurs-langues)
- [Komga (à la place de Kavita, ou à côté)](#komga-à-la-place-de-kavita-ou-à-côté)
- [Kavita ou Komga dans Lire (optionnel, idéal sur iPad)](#kavita-ou-komga-dans-lire-optionnel-idéal-sur-ipad)
- [Connexion unique (SSO)](#connexion-unique-sso)
- [Notifications (Discord, Telegram, ntfy, e-mail...)](#notifications-discord-telegram-ntfy-e-mail)
- [Importer ma bibliothèque](#importer-ma-bibliothèque)
- [Import manuel](#import-manuel)
- [Tomes en papier](#tomes-en-papier)
- [AniList](#anilist)
- [Clé d'API](#clé-dapi)
- [Sur iPad](#sur-ipad)
- [Sur un NAS (Unraid, TrueNAS SCALE, Synology)](#sur-un-nas-unraid-truenas-scale-synology)
- [Mettre à jour](#mettre-à-jour)
- [Sécurité](#sécurité)
- [Développement](#développement)

---

## Comment ça marche

```mermaid
flowchart LR
  U[Toi] -->|"Berserk, Dumas, Phrack"| L(Lire)
  L -->|fiches, résumés| M[AniList · MangaDex · Open Library · Wikidata]
  L -->|cherche chaque alias| P[Prowlarr]
  P --> T[(Tes indexeurs)]
  L -->|analyse, plan, ajout| Q[Client de téléchargement]
  L -->|livres et magazines gratuits| F[Gutenberg · LibriVox · éditeurs]
  Q -->|fichiers par série ou œuvre| D[(Dossiers de la bibliothèque)]
  F --> D
  L -->|scan, couvertures, progression| K[Kavita · Komga · Audiobookshelf]
  K --> D
  U -->|lit ou écoute| K
```

1. **Résoudre** la série et rassembler tous ses alias (français, anglais, romaji, synonymes).
2. **Chercher** dans Prowlarr avec les meilleurs alias en parallèle et fusionner les résultats.
3. **Analyser** chaque sortie (`app/parse.py`) : série, édition, format, langue, tomes. Une recherche automatique écarte ce qui n'est pas le tome voulu : une édition qui a sa propre numérotation (Perfect, Master, VIZBIG...), un light novel, un extrait, une langue non demandée, ou un numéro de comics isolé (« Titre 002 (2019) », « Titre #2 »). La recherche interactive les montre quand même, avec la raison.
4. **Planifier** (`app/plan.py`) : couverture gloutonne pondérée des tomes manquants, puis élagage des choix redondants ; les numéros de tomes invraisemblables sont plafonnés d'après le nombre connu.
5. **Lancer** : les téléchargements partent dans qBittorrent avec un dossier par série et des tags, et le chien de garde remplace ceux qui bloquent.
6. **Importer** (`app/importer.py`) : emballer, renommer, mettre de côté le fichier remplacé, demander le scan à Kavita et/ou Komga, écrire l'historique, notifier.
7. **Suivre** (`app/monitor.py`) : rafraîchir chaque série (fichiers, métadonnées, dates de sortie), chercher ce qui manque à intervalle régulier, lire entre-temps les dernières sorties des indexeurs.

**D'une série à l'autre.** En bas de la fiche d'un manga, *Dans le même univers* montre ses préquelles, ses suites, ses histoires parallèles et ses spin-offs, et *Tu pourrais aimer* ce que ses lecteurs recommandent sur AniList. Chaque série dit si elle est dans la bibliothèque, suivie ou demandée. La réponse d'AniList est gardée une semaine.

**Quand un service ne répond pas.** Lire dit lequel et pourquoi (pas de réponse, trop de demandes, accès refusé, une page de connexion à la place du service). Tant que Kavita ou Komga ne dit pas ce qu'il contient, une fiche montre les derniers tomes connus, ne choisit rien pour toi et ne télécharge rien : une liseuse muette ne compte jamais comme une bibliothèque vide. Un indexeur qui répond « trop de demandes » pour un lien de téléchargement est redemandé un peu plus tard, jusqu'à trois fois, dans les téléchargements en arrière-plan. Quand un indexeur ne donne que ses premiers résultats, la page dit que la liste est peut-être coupée : Lire lit les pages suivantes des indexeurs qui en ont (jusqu'à 500 résultats par recherche).

## Prérequis

| Brique | Rôle |
| --- | --- |
| Docker + Compose | Fait tourner Lire |
| [Prowlarr](https://prowlarr.com/) | Interroge les indexeurs que tu configures |
| [qBittorrent](https://www.qbittorrent.org/) (ou Transmission, Deluge, rTorrent, SABnzbd, NZBGet) | Client de téléchargement, interface web activée |
| [Kavita](https://www.kavitareader.com/) 0.8+ et/ou [Komga](https://komga.org/) 1.x | Bibliothèque et liseuse : une bibliothèque par type (mangas, BD, livres, magazines) et par langue, créée par Lire |
| [Audiobookshelf](https://www.audiobookshelf.org/) 2.26+ (optionnel) | Livres audio : bibliothèque, association (données Audible) et écoute. Sans lui, aucune option audio n'apparaît |
| [Ollama](https://ollama.com/) (optionnel) | Traduit les résumés disponibles dans une seule langue |
| Clé d'API Google Books (optionnelle) | Dates de sortie du calendrier : sans clé, les requêtes sont refusées. La clé est gratuite : dans la [console Google Cloud](https://console.cloud.google.com/), crée un projet, active « Books API » (API et services > Bibliothèque), puis Identifiants > Créer des identifiants > Clé API, restreinte à la Books API. Colle-la dans Réglages > Listes et appuie sur « Tester la clé » |

qBittorrent, la ou les liseuses et Lire doivent voir les mêmes dossiers : qBittorrent y écrit, Kavita et Komga les lisent, Lire les monte pour supprimer proprement une série. Seule exception : un client torrent qui a [un dossier des téléchargements terminés](#un-client-sur-une-autre-machine-ou-des-téléchargements-à-part).

Lire a besoin d'une clé ou d'un compte administrateur dans chaque liseuse. Il crée une bibliothèque au premier téléchargement qui en a besoin, une fois le dossier monté, et retrouve les bibliothèques par leur nom. Il ne modifie, ne renomme et ne déplace jamais une bibliothèque que tu as faite : quand la tienne porte un autre nom ou est sur un autre chemin que dans les Réglages, **Système** et le bouton **Tester** disent laquelle, et quoi corriger.

Supprimer un membre de Lire supprime aussi les comptes que Lire lui a créés dans les liseuses. Un compte qui existait avant n'est jamais touché : Lire te dit où il en reste un, pour que tu le supprimes là-bas.

## Configuration

Connexions et secrets vivent dans `lire.env` ; [`lire.env.example`](../lire.env.example) documente chaque variable. La plupart ne donnent qu'une valeur par défaut : les **Réglages** de l'appli montrent chaque option, d'où vient sa valeur, et enregistrent un changement sans redémarrage. Les plus utiles :

| Variable | Défaut | Sens |
| --- | --- | --- |
| `KAVITA_LIBRARY` / `KAVITA_COMICS_LIBRARY` | `Mangas` / `Comics & BD` | Noms des bibliothèques Kavita |
| `MANGA_SAVE_ROOT` / `COMICS_SAVE_ROOT` | `/data/manga` / `/data/comics` | Dossiers de destination vus par qBittorrent |
| `KAVITA_MANGA_ROOT` / `KAVITA_COMICS_ROOT` | `/manga` / `/comics` | Les mêmes dossiers vus par Kavita |
| `KOMGA_URL` / `KOMGA_API_KEY` | vide | Komga, à la place de Kavita ou à côté (voir plus bas) |
| `DEFAULT_READER` | `kavita` | Liseuse des comptes qui n'en ont pas choisi |
| `BOOK_READER` | vide | Liseuse des livres pour tout le monde, `kavita` ou `komga` ; vide : la même que pour le reste |
| `PROWLARR_CATEGORIES` | `7000` | Catégories interrogées |
| `MANGA_CATEGORIES` / `COMICS_CATEGORIES` | `7030` | Catégories qu'une sortie doit porter pour compter (les ids propres à ton indexeur s'il en a) |
| `KAVITA_PUBLIC_URL` | `KAVITA_URL` | Adresse ouverte par les lecteurs |
| `OLLAMA_URL` | vide | Active la traduction des résumés |
| `MEMBER_APPROVAL` | `true` | Les téléchargements des membres attendent l'accord d'un admin |
| `WANTED_SEARCH_HOURS` / `WANTED_SEARCH_MAX` | `24` / `3` | Heures entre deux recherches automatiques d'une série, et séries cherchées par passe |
| `RSS_SYNC_MINUTES` | `30` | Minutes entre deux lectures des dernières sorties des indexeurs |
| `GOOGLE_BOOKS_API_KEY` | vide | Dates de sortie du calendrier |
| `FOLLOW_INTERVAL_HOURS` | `12` | Heures entre deux lectures des listes AniList reliées par les lecteurs |
| `ANILIST_CLIENT_ID` | celle de Lire | Application AniList par laquelle les lecteurs [envoient leur progression](#anilist) ; l'identifiant est public. Pour ne pas proposer l'envoi, vide le champ dans **Réglages > Bibliothèques > Listes** |
| `GRAB_MAX` | `60` | Nombre de fichiers qu'un téléchargement peut demander, au plus (1 à 400). Lire leurs liens prend le temps que la limite de débit de l'indexeur impose (100 fichiers, un toutes les 4 s : environ 7 minutes). **Télécharger** plusieurs fichiers depuis une fiche, approuver la demande d'un membre et **Chercher les manquants** se poursuivent en arrière-plan et la page peut être quittée : le résultat, avec la raison de chaque fichier qui n'est pas parti, arrive sur la page ou dans les notifications. Un redémarrage de Lire abandonne ce qui n'était pas encore envoyé ; une demande en cours d'approbation repasse alors en attente |
| `STALL_HOURS` / `BLACKLIST_DAYS` | `6` / `14` | Quand un téléchargement est jugé bloqué, et combien de temps sa sortie reste en liste noire |
| `UPDATE_CHECK` | `true` | Prévenir les administrateurs quand [une nouvelle version](#mettre-à-jour) sort |
| `LOG_LEVEL` | `INFO` | Niveau du journal affiché dans Système |

## Clients de téléchargement

qBittorrent reste le client par défaut, et Lire peut en piloter autant que voulu côte à côte : **Réglages > Téléchargement > Clients de téléchargement** les ajoute, les teste, les active, les ordonne et les retire. Chacun a son adresse, ses identifiants, une catégorie et un dossier par rayon (tels que ce client les voit ; vides, ce sont ceux de la page et de Gestion des médias) et une priorité : une sortie part au premier client actif de son protocole qui répond. Un client qui ne répond plus ne retient que ses propres téléchargements : ils restent dans la liste tels que Lire les a vus en dernier, signalés comme tels, et les autres clients continuent. Mots de passe et clés d'API sont en écriture seule.

| Client | Protocole | Ce qu'il ne sait pas faire |
| --- | --- | --- |
| qBittorrent | torrent | Tout marche, comme avant ; ses étiquettes [peuvent être gardées par Lire](#les-étiquettes-de-lire-dans-qbittorrent) |
| Transmission | torrent | Renomme seulement dans le même dossier : un fichier qui en sortirait garde son nom ; pas d'étiquettes (Lire les garde) |
| Deluge (Web UI) | torrent | Pas d'étiquettes : Lire les garde lui-même |
| rTorrent / ruTorrent (XML-RPC, `/RPC2`) | torrent | Ni renommage, ni déplacement, ni ordre de file, ne supprime jamais les fichiers |
| SABnzbd | usenet | Pas de revérification ; Lire renomme sur le disque, rien n'est partagé |
| NZBGet | usenet | Pas de revérification, ne supprime jamais les fichiers |

La page affiche ces limites pour chaque client, et Activité ne propose que les actions que le client d'un téléchargement sait faire. Les résultats usenet apparaissent dans les recherches dès qu'un client usenet est actif ; le nombre de sources et son minimum ne les concernent pas. Dans le client usenet, range chaque catégorie dans un sous-dossier de son rayon (par exemple `/data/manga/.usenet`) : à la fin d'un téléchargement, Lire le déplace dans le dossier de la série, sans jamais rien écraser ; s'il ne peut pas (dossier que Lire ne voit pas, droits), Activité dit pourquoi. Une base 2.4 continue de marcher : ses réglages `QBIT_*` deviennent le premier client, et un client qBittorrent dont l'adresse, l'identifiant ou le mot de passe reste vide continue de les suivre. SABnzbd vérifie les noms d'hôte : ajoute celui par lequel Lire le joint à son `host_whitelist`.

### Les étiquettes de Lire dans qBittorrent

Lire écrit ce qu'il sait d'un torrent sous forme d'étiquettes : `lire`, la série (`lire-105398`), la langue, `lire-picked`, `lire-scanned`... **Garder les étiquettes de Lire hors de qBittorrent**, dans les réglages d'un client qBittorrent, n'y laisse que `lire` et garde le reste dans la base de Lire, comme pour les clients sans étiquettes. Désactivé par défaut.

- L'activer copie les étiquettes dans la base, les y vérifie, les retire des torrents, puis, environ deux minutes plus tard, supprime ces noms si plus aucun torrent ne les porte. Les étiquettes qui n'ont pas la forme de celles de Lire ne sont jamais touchées, celles de **Étiquettes ajoutées à chaque téléchargement** comprises. Une des tiennes qui a cette forme (`lire-2025`) est prise pour une de Lire sur un torrent qui porte `lire`, et seulement là. Le désactiver les réécrit.
- Interrompu, ou refusé par le client, rien n'est perdu : Lire continue avec ce qu'il sait, réessaie toutes les heures, et Système > État le dit. Un proxy qui filtre le client doit laisser passer `torrents/addTags`, `torrents/removeTags`, `torrents/tags` et `torrents/deleteTags`.
- `lire` reste, car elle dit qu'un torrent est à Lire : pose-la sur un torrent pour le lui confier, retire-la pour le reprendre.
- Les autres étiquettes ne se lisent plus et ne se corrigent plus dans qBittorrent. Si la base est perdue, il ne reste que `lire`. Si elle est restaurée d'une sauvegarde, tout ce que Lire a noté après cette sauvegarde a disparu : les torrents ajoutés depuis n'ont plus que `lire`, et les tomes importés depuis sont importés de nouveau. Une sauvegarde faite avant d'activer ce réglage ne contient aucune étiquette : après l'avoir restaurée, tous les torrents, anciens compris, n'ont plus que `lire`. Pour ces torrents, Lire ne sait plus la série, la langue, ni qu'ils étaient déjà importés. Il prend alors ceux qui sont terminés pour des nouveaux : ils sont annoncés de nouveau, un fichier que tu as renommé reprend le nom de Lire, et avec un dossier des téléchargements terminés un tome que tu as supprimé revient. Sauvegarde souvent la base, ou laisse ce réglage désactivé.
- Retirer le client de Lire oublie aussi ses étiquettes, et une version plus ancienne de Lire ne connaît pas ce réglage : désactive-le d'abord, et attends que les étiquettes soient revenues. Un script qui enregistre le client par l'API sans `tags_in_lire` le désactive aussi, et les étiquettes sont réécrites.

### Un client sur une autre machine, ou des téléchargements à part

Par défaut, un client enregistre directement dans la bibliothèque. S'il ne le peut pas (une seedbox dont les fichiers terminés sont synchronisés à la maison) ou ne le doit pas (téléchargements et bibliothèque séparés, comme avec Sonarr et Radarr), ouvre **Dossiers des téléchargements terminés** dans les réglages d'un client torrent et donne, pour chaque rayon, le dossier où **Lire** trouve les fichiers terminés. C'est le dossier de ce rayon, vu par Lire : `/downloads/manga/Berserk` chez le client est `/completed/manga/Berserk` dans Lire. Les autres langues prennent le dossier voisin, comme dans la bibliothèque (`/completed/manga-lang/en`). Monte-le dans Lire, en lecture seule si tu veux (les liens physiques demandent que la bibliothèque et ce dossier soient sous un même montage, en écriture) ; un dossier situé dans la bibliothèque est refusé. **Tester** dit quand Lire ne le voit pas.

- Quand un torrent est terminé, Lire attend que chacun de ses fichiers soit là, à la taille que donne le client. D'ici là, Activité affiche « En attente des fichiers ». Une synchronisation qui laisse des fichiers de côté (`.nfo`...) le fait attendre : ignore ces fichiers dans le client, ou synchronise-les aussi. Elle doit écrire sous un nom temporaire tant qu'un fichier n'est pas entier, comme le font rsync et Syncthing.
- Les fichiers vont ensuite dans le dossier de la série, par un lien physique quand les deux dossiers sont sous un même montage du conteneur de Lire, par une copie sinon (le fichier compose fourni monte chaque rayon à part, donc il copie). Un lien physique demande aussi un disque qui les connaît, et des fichiers que l'utilisateur de Lire possède ou peut modifier. Pendant une grosse copie, le renommage et les envois de fichiers attendent, et une série ne peut pas être supprimée. Rien n'est écrasé, et les originaux ne sont jamais renommés, déplacés ni supprimés : le partage continue sans être touché.
- Le renommage, les améliorations et les packs ne portent ensuite que sur les fichiers de la bibliothèque. Un tome que tu y renommes ou supprimes ne revient pas.
- Supprimer une série ou retirer un téléchargement dans Lire retire ses torrents du client, mais laisse leurs fichiers dans le dossier du client.
- Activé sur un client qui enregistrait déjà dans la bibliothèque, il laisse tels quels les torrents que Lire a déjà importés : attends que les téléchargements en cours soient importés avant de le remplir. Un torrent ajouté là à la main ne se distingue pas d'un téléchargement à part : déplace-le d'abord dans un autre dossier, sinon son fichier de la bibliothèque garde son nom tant que le torrent est dans le client.
- **Les torrents importés plus tôt depuis la copie d'un script** comptent aussi comme enregistrés dans la bibliothèque : supprimer leur série, ou les retirer avec leurs fichiers, efface toujours les fichiers du client, comme avant. Pour les garder, retire d'abord toi-même le torrent du client, sans ses fichiers.
- Les rayons qui partagent un dossier, comme les livres et les livres audio par défaut, partagent aussi le dossier des téléchargements terminés donné pour l'un d'eux.
- Si tu vides ce réglage plus tard, les fichiers des torrents que Lire a pris ou importés avec lui restent intacts. Ceux d'un cross-seed aussi, tant que l'original reste dans le client. Pas ceux d'un torrent ajouté à la main et jamais choisi dans Lire : il compte de nouveau comme enregistré dans la bibliothèque.
- Un torrent ajouté à la main est importé une fois sa sortie choisie, par toi ou par la recherche d'une série surveillée. Il doit être enregistré dans le dossier de sa série chez le client, avec la catégorie du rayon : rien n'est téléchargé à nouveau. Enregistré ailleurs, ou sans cette catégorie sur un client qui en a, il reste de côté et Lire dit pourquoi quand tu le choisis : sur un client où ce dossier est rempli, Lire ne déplace aucun torrent de ce rayon, ni un torrent sans catégorie enregistré hors de tous ses dossiers. Tant que ce n'est pas corrigé, le tome compte comme manquant. Tant que Lire ne l'a pas repris, un fichier de la bibliothèque qui a exactement le même nom et le même dossier garde son nom.
- Rempli par erreur pour un client qui enregistre bien dans la bibliothèque, il fait attendre ses téléchargements. Vide-le : ils sont importés depuis la bibliothèque, sous les noms que le client leur a donnés.
- Vide, comme par défaut, rien ne change.

## Livres et livres audio

Les livres marchent comme les séries, avec un livre par page. **Chercher > Livres** trouve les œuvres et les auteurs (Open Library d'abord, Google Books quand Open Library n'a rien), avec les éditions qui existent dans ta langue. La page d'un livre montre une tuile par format : **Livre numérique**, et **Livre audio** dès qu'Audiobookshelf est configuré. Chaque tuile dit où en est le livre, en mots et avec une icône : dans ta bibliothèque, recherché, pas encore sorti, pas d'édition dans ta langue.

- **Demander un livre** : Lire le cherche chaque jour et le récupère dès qu'une sortie apparaît, comme un tome manquant. Une sortie qui est peut-être un autre livre (deux titres dans son nom, un auteur que le catalogue n'écrit que dans un autre alphabet) n'est jamais prise toute seule : la page du livre la montre avec l'étiquette « À vérifier ».
- **Suivre un auteur** : les livres publiés à partir d'aujourd'hui sont récupérés tout seuls. Livres numériques seulement par défaut ; coche Livre audio dans la même fenêtre pour avoir les deux. Les livres que tu as déjà ne sont pas touchés. Un auteur est suivi une seule fois par langue pour tout le serveur : la personne qui l'a suivi en premier, un compte de confiance ou un administrateur peut changer ou arrêter ce suivi, les autres voient qu'il est suivi.
- **Livres gratuits** : les livres du domaine public de Project Gutenberg (trouvés via Gutendex) et les livres audio de LibriVox sont téléchargés directement chez eux, sans indexeur.
- **Un dossier par œuvre** : `<Auteur>/<Titre>/`, pour le livre numérique comme pour le livre audio, pour qu'Audiobookshelf les montre comme un seul élément. « Renommer et ranger les tomes à l'import » s'applique aussi aux livres.
- **Un pack est réparti** : quand une sortie contient plusieurs livres d'une série, chaque fichier va dans le dossier de son livre, et ces livres ne sont plus cherchés. Le téléchargement garde ses fichiers et continue de partager ; ceux qui ont été donnés y prennent le suffixe `.extra`, pour que ta liseuse ne les montre pas deux fois. Seules les correspondances sûres bougent ; le reste attend dans l'[import manuel](#import-manuel). Quand un autre programme remplit la bibliothèque après l'import, ou que Lire ne peut pas y écrire, un livre dont le fichier est dans le dossier d'un autre livre de sa série compte comme présent : il n'est ni déplacé, ni téléchargé une seconde fois.
- **Les livres rangés par un autre programme** comptent comme possédés quel que soit le nom du dossier, tant que le titre et l'auteur y sont : `Titre (2025)`, `Titre (12)` de Calibre, `Nom, Prénom/Titre`, `Auteur/Série/Titre`, ou un simple fichier comme `Auteur - Titre.epub`. Les dossiers qui sont des liens sont suivis. Si Lire n'est pas sûr (un autre numéro, un autre auteur, un extrait, deux livres qui pourraient réclamer le fichier), le livre reste voulu. Cette lecture ne modifie jamais un fichier.

Monte le dossier des livres dans Lire en `/library/books` (et `/library/books-lang` pour les autres langues), dans qBittorrent et dans Kavita/Komga, comme pour les mangas : les lignes commentées de `docker-compose.yml` montrent comment. Lire crée une bibliothèque **Books** dans Kavita (type Book) et dans Komga au premier usage. Catégories : `BOOK_CATEGORIES` (`7000,7020`) et `AUDIOBOOK_CATEGORIES` (`3030`).

**Audiobookshelf.** Dans **Réglages > Bibliothèques > Médias**, donne son adresse et une clé d'API (Audiobookshelf 2.26 ou plus : Settings > API Keys), puis appuie sur **Tester**. Lire crée une bibliothèque Audiobooks sur le dossier des livres (`ABS_BOOKS_ROOT` quand Audiobookshelf le voit sous un autre chemin), réglée sur les livres audio seulement pour que les dossiers de livres numériques restent dehors. Une bibliothèque Audiobooks déjà présente est utilisée telle quelle. Après un import, Lire remonte ce qui est arrivé (un m4b seul, un dossier de MP3, des dossiers CD1/CD2) dans le dossier de l'œuvre, en passant par le client de téléchargement pour les fichiers encore en partage, puis demande à Audiobookshelf de scanner et d'associer le livre aux données Audible. La page du livre montre alors le narrateur, la durée et un bouton **Écouter** qui ouvre le livre dans Audiobookshelf (`ABS_PUBLIC_URL` quand les navigateurs l'atteignent à une autre adresse). « Reprendre » dans la bibliothèque mêle ce que tu lis et ce que tu écoutes.

## Magazines

**Chercher > Magazines** prend le nom d'un magazine. Lire trouve sa fiche (Wikidata et tes indexeurs en parallèle), te dit en une ligne ce qu'il a trouvé (« 21 numéros, du n°118 au n°140, environ tous les deux mois, en français ») et à quel rythme il sort, et tu appuies sur **Suivre**. Les nouveaux numéros arrivent tout seuls ; **Récupérer les anciens** va chercher les précédents, avec leur nombre et leur taille affichés avant.

- **Numérotés ou datés** : chaque numéro est rangé en `Titre #130 (2026-03).pdf`, `Titre #202603.pdf` pour un magazine numéroté par date, ou `Titre #261217 (2026-12-17).pdf` pour un hebdomadaire, des noms que Kavita et Komga trient correctement. Un numéro double porte son premier mois : décembre-janvier 2026 devient `#202512`. Un fichier qui contient plusieurs numéros les garde tous, `Titre #130-131 (2026-07).pdf`, et chacun compte comme possédé.
- **Tendances** : avant même de taper un nom, l'onglet montre les magazines partagés en ce moment, par rayon. Les couvertures sont celles du dernier numéro en vente, d'après les listes publiques de journaux.fr et newsstand.co.uk.
- **Les hors-série** sont une série à part, avec leur page et leur bouton, pour ne jamais se mélanger aux numéros normaux.
- **Calendrier** : le prochain numéro apparaît à sa date attendue avec une horloge, un contour en pointillé et le mot « attendu », puis « en retard » une fois la date passée.
- **Magazines gratuits** : Paged Out!, PoC||GTFO et Phrack (converti en EPUB) arrivent directement depuis leurs éditeurs, anciens numéros compris. Un admin peut ajouter n'importe quel autre magazine gratuit par l'adresse de son flux ; Lire le consulte toutes les 12 heures.

Monte le dossier des magazines en `/library/magazines` (et `/library/magazines-lang`), dans qBittorrent et dans les liseuses. Lire crée une bibliothèque **Magazines** (type Comic dans Kavita), une par langue. Catégorie : `MAGAZINE_CATEGORIES` (`7010`), plus les catégories presse de tes indexeurs, lues dans Prowlarr une fois par jour ; une liste réglée à la main dans Réglages les remplace.

**Des magazines affichés un par un dans Kavita, sous des noms étranges ?** Kavita les nommait d'après le titre écrit dans chaque PDF. Les bibliothèques Magazines que Lire crée ont maintenant cette option désactivée ; Lire ne modifie pas celles qui existent déjà, car Kavita renomme alors les séries et peut oublier où en est chaque lecteur. Pour le faire toi-même : dans Kavita, ouvre les réglages de la bibliothèque Magazines, désactive « Enable Metadata », enregistre, puis lance un scan forcé de la bibliothèque. Laisse l'option active pour la bibliothèque Books : Kavita y lit l'auteur et la série d'un EPUB (un livre en PDF au mauvais titre se corrige mieux dans Kavita, sur sa série).

## Plusieurs langues

L'interface existe en français, anglais, allemand, espagnol, italien et portugais : chacun choisit la sienne dans le menu du compte ou sur la page de connexion, et **Réglages > Interface** contient celle par défaut. Ce choix est indépendant de la langue des livres, ci-dessous.

Le français est la langue par défaut, mais une série peut aussi être récupérée en anglais, japonais (raw), espagnol, italien ou allemand. Lire lit les tags de langue dans les titres ; pour les indexeurs dont les sorties n'en ont pas, déclare leur langue avec `INDEXER_LANGS=5:en` (ids d'indexeurs Prowlarr) ou `CATEGORY_LANGS` (ids de catégories). Sauf pour les magazines, une sortie marquée du nom d'une autre langue (« Dutch », « Swedish »...) n'est jamais prise automatiquement, quoi que disent ces réglages : force-la depuis la recherche interactive. Les autres langues vont dans `manga-lang/<code>` à côté de ton dossier manga : monte-le dans Kavita (et Komga) en `/manga-lang` (et `comics-lang` en `/comics-lang`), Lire crée « Mangas EN », « Mangas JP »… dans chaque liseuse à la première utilisation et les ouvre à tous les comptes.

## Komga (à la place de Kavita, ou à côté)

Lire pilote [Komga](https://komga.org/) comme Kavita : bibliothèque et tomes possédés, scans, couvertures (l'illustration AniList poussée comme affiche de la série), progression de lecture, « Reprendre », marquer comme non lu, progression gardée après un rangement, statistiques et bilan de l'année, comptes jumeaux depuis la page Comptes, et une bibliothèque par langue. Renseigne `KOMGA_URL` (avec `/komga` si Komga tourne avec `SERVER_SERVLET_CONTEXT_PATH=/komga`) et soit `KOMGA_API_KEY` (une clé d'API d'un administrateur Komga), soit `KOMGA_USER` / `KOMGA_PASSWORD` ; tout se règle aussi dans **Réglages > Médias**, avec un bouton de test.

- **Les deux liseuses à la fois** : elles indexent les mêmes dossiers. Chacun bascule depuis le menu de son compte ; `DEFAULT_READER` (ou les Réglages) fixe la liseuse de ceux qui n'ont pas choisi. Les livres peuvent avoir la leur : `BOOK_READER`, ou Réglages > Médias > Liseuse des livres (Kavita a plus de réglages de texte, Komga est fait pour la BD). Ce que Lire compte comme téléchargé se lit dans Kavita quand il est configuré, sinon dans Komga ; scans, nouvelles bibliothèques, couvertures et comptes vont dans les deux.
- **Chemins ou noms différents** : `KOMGA_MANGA_ROOT`, `KOMGA_COMICS_ROOT`, `KOMGA_LIBRARY` et `KOMGA_COMICS_LIBRARY` reprennent par défaut les valeurs de Kavita.
- **Différences** : Komga scanne une bibliothèque entière, pas un dossier, donc un import rescanne la bibliothèque qui le contient. Komga ne lit jamais les images en vrac, il n'y a donc rien à désactiver (Lire les emballe toujours en CBZ). Lire n'utilise pas les profils de lecture de Kavita, il n'y a donc rien à reporter ; Komga garde son propre sens de lecture par série. Komga ne laisse un compte créer que ses propres clés d'API : Lire crée chaque jumeau avec un mot de passe et en tire la clé, et pour un compte qui existait déjà dans Komga il prend la clé dans la session Komga de la personne, la première fois qu'elle ouvre Lire avec Komga connecté.

## Kavita ou Komga dans Lire (optionnel, idéal sur iPad)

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
    sub_filter '<head>' '<head><script src="/static/reader-next.js?v=2"></script>';    # /komga/ seulement : droit au livre après une connexion
    sub_filter '</body>' '<a id="lire-back" href="/" aria-label="Revenir à Lire">Lire</a><link rel="stylesheet" href="/static/kavita-overlay.css?v=2"><script src="/static/kavita-overlay.js?v=2" defer></script></body>';
    # sub_filter a besoin des pages non compressées par la liseuse : les recompresser à la sortie (les scripts des
    # liseuses deviennent environ quatre fois plus légers). Les server-sent events et les images restent tels quels.
    gzip on;
    gzip_proxied any;
    gzip_min_length 1024;
    gzip_comp_level 5;
    gzip_vary on;
    gzip_types text/css text/javascript application/javascript application/json application/manifest+json image/svg+xml font/ttf;
}
```

Pendant la lecture, le bouton se montre quelques secondes à l'ouverture, puis à chaque appui au milieu de la page (avec les barres du lecteur) : il ne couvre jamais le texte.

Lire sert ces trois fichiers en `Cache-Control: no-cache` : le navigateur les revérifie à chaque page et ne garde jamais une ancienne copie, quel que soit le `?v=` de ton proxy.

Donne à Komga `SERVER_FORWARD_HEADERS_STRATEGY=framework` pour qu'il construise ses adresses de connexion avec l'hôte et le schéma publics.

## Connexion unique (SSO)

Lire et Kavita peuvent partager une seule connexion via n'importe quel fournisseur OpenID Connect (Pocket ID avec passkeys convient très bien à un serveur maison) :

1. Dans le fournisseur, crée deux clients : Lire, avec l'URL de retour `<PUBLIC_URL>/api/auth/oidc/callback`, et Kavita, avec `<URL de Kavita>/signin-oidc`.
2. Renseigne `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` et `OIDC_NAME` dans `lire.env`.
3. Active OpenID Connect dans Kavita (paramètres admin) avec le même fournisseur ; Kavita rattache les comptes existants par e-mail, donc donne à chacun la même adresse des deux côtés.

Les comptes à mot de passe continuent de fonctionner. Une personne connue du fournisseur obtient un compte Lire à sa première connexion. Avec Pocket ID et `POCKET_ID_API_KEY`, **Réglages > Comptes** crée aussi le compte de connexion de chaque ami et te donne un lien d'enrôlement à usage unique à lui envoyer, et se connecter à Lire connecte à Kavita dans la même étape. Quand Kavita est servi sous le domaine de Lire, Lire relie la progression de lecture de chacun automatiquement à la première ouverture de Kavita. Quand la session Kavita de quelqu'un a expiré, ouvrir un livre depuis Lire le reconnecte par le fournisseur et arrive sur ce livre (les personnes qui se connectent à Kavita avec un mot de passe ne sont pas concernées).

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

**Audiobookshelf** rejoint la même connexion : dans Audiobookshelf (Settings > Authentication), active OpenID Connect avec le même fournisseur, associe les utilisateurs existants par e-mail et laisse la création automatique désactivée. Lire crée le compte Audiobookshelf de chaque personne sous l'e-mail garanti par le fournisseur, et Système prévient quand Audiobookshelf n'associe pas les comptes par e-mail.

## Notifications (Discord, Telegram, ntfy, e-mail...)

**Réglages > Notifications** regroupe les connexions, comme le Connect de Sonarr : Discord, Telegram, ntfy, Gotify, Pushover, Slack, e-mail (SMTP) et un webhook générique. Chacune choisit ses événements (téléchargement lancé, importé, amélioré, renommé, téléchargement bloqué, source mise de côté, série supprimée, téléchargement retiré, demande créée, acceptée ou refusée, problème de santé et sa fin, nouvelle version de Lire) et a un bouton **Tester**. Les messages sont courts, dans la langue d'interface réglée (français par défaut), avec la série, les tomes et un lien vers Lire quand `PUBLIC_URL` est renseignée. Ils partent en arrière-plan : délai de 10 s, trois essais (à 15 s puis 90 s d'écart) si le service ne répond pas, puis un avertissement dans **Système > Événements** ; un import ne les attend jamais. Les secrets (jetons, adresses de webhook, mot de passe SMTP) sont en écriture seule.

**Un téléchargement terminé mais pas rangé** est un problème de santé, affiché dans **Système > État** et envoyé comme les autres : Lire ne peut pas copier ses fichiers (droits, disque plein, erreur du disque) ou réunir ses pages, le dossier de la bibliothèque n'est pas monté, ou le client enregistre hors des dossiers où Lire regarde. Des fichiers que Lire cherche sans les voir peuvent encore arriver, par un script ou une synchronisation : ils ne sont signalés qu'après les heures de **Bloqué après** (Réglages > Téléchargement, 6 par défaut). Ces heures comptent depuis la première fois où Lire cherche les fichiers, pas depuis la fin du téléchargement ; un dossier des téléchargements terminés qui n'est pas monté les attend aussi. Avec un dossier des téléchargements terminés, elles repartent à chaque changement dans ses dossiers. Un transfert lent n'est pas un problème, puisque quelque chose arrive toujours ; une synchronisation qui ne tourne qu'une fois par nuit demande un délai plus long. Une copie que Lire ne sait pas distinguer d'un livre illisible de la bibliothèque (même taille, ou taille impossible à obtenir) n'est pas rangée si le nom de ce livre donne son tome : ce livre est à réparer ou à supprimer. Si son nom n'en donne pas, la copie attend un jour (pas du tout si Lire n'a pas le droit de lire ce livre). Un dossier de la série caché par une erreur du disque est attendu un jour aussi. Ce jour est fait d'essais en échec, jamais séparés de plus de sept heures. Un problème est annoncé quand il est là à deux contrôles de suite, à cinq minutes d'écart, puis quand il est fini. Les téléchargements retenus par le même problème partagent un message, et les suivants attendent jusqu'à une heure pour partager le prochain. Un torrent que Lire n'a pas lancé n'est jamais mentionné.

Un lecteur peut aussi recevoir ses propres nouvelles (demande acceptée ou refusée, tomes demandés arrivés) sur son sujet ntfy ou son webhook Discord, depuis **Mes notifications** dans le menu du compte. Le serveur ntfy est celui des réglages (`READER_NTFY_SERVER`, https://ntfy.sh par défaut) et l'option peut être coupée.

Le webhook générique reçoit un JSON en `POST` (avec `Authorization: Bearer <jeton>` si un jeton est renseigné) :

```json
{"app": "lire", "version": "3.8.0", "event": "grabbed", "title": "Téléchargement lancé",
 "message": "Berserk, tomes 7-9\nBerserk T07-09 [CBZ]", "url": "https://lire.example.org/#/activite",
 "at": "2026-12-12T09:49:04Z", "series": "Berserk", "volumes": "7-9", "release": "Berserk T07-09 [CBZ]",
 "details": {"kind": "manga", "lang": "fr"}}
```

`event` vaut `grabbed`, `imported`, `upgraded`, `renamed`, `failed`, `blocklisted`, `deleted`, `removed`, `request_created`, `request_approved`, `request_refused`, `health_issue`, `health_restored`, `update_available` ou `test` ; `url` vaut `null` sans `PUBLIC_URL`.

## Importer ma bibliothèque

**Bibliothèque > « ... » > Importer ma bibliothèque** s'adresse à ceux qui ont déjà des livres, ou leur liste, ailleurs.

**Déjà dans Kavita ou Komga ?** Rien à faire : Lire reprend tout seul les bibliothèques auxquelles il est relié.

**Si le disque disparaît.** Quand le dossier d'une bibliothèque est soudain absent, illisible ou vide, ou quand ton lecteur ne le liste plus, Lire ne croit pas tes livres supprimés : ils comptent toujours comme possédés, rien n'est cherché ni téléchargé pour ce rayon, et **Système > État** le signale. Remonte le disque et tout reprend tout seul. Si tu as vraiment vidé le rayon, appuie sur **Ce rayon est vide** au même endroit : ses fichiers comptent alors comme manquants.

**Mes fichiers** (administrateurs). Dépose des fichiers ou des dossiers, ou choisis-les. Lire accepte les formats de chaque étagère (CBZ, CBR, CB7, PDF, EPUB, etc. ; ni livres audio, ni images seules). Il lit la série et le tome dans le fichier quand il les donne (ComicInfo.xml, EPUB), sinon dans son nom et ses dossiers, ceux de Calibre compris. Rien n'entre dans la bibliothèque avant que tu appuies sur **Ranger** : vérifie la liste, et passe par **Corriger** pour reprendre une proposition dans l'import manuel. Un fichier que tu as déjà est mis à part et ne remplace jamais le tien. Les fichiers partent par morceaux de 8 Mo au plus : après une coupure, ou si tu as fermé la page, dépose les mêmes fichiers et l'envoi reprend. Avant d'être rangés, ils attendent dans un dossier caché `.lire-depot` de l'étagère, avec un suffixe `.depot` pour qu'aucune liseuse ne les affiche. Lire laisse toujours 1 Go libre sur le disque. Si un proxy placé devant Lire limite la taille des envois, Lire descend tout seul jusqu'à des morceaux de 256 Ko.

**Ma liste** (tout le monde). Donne un export (Goodreads, MyAnimeList, Babelio, Calibre), n'importe quel CSV avec une colonne titre, ou des titres tapés un par ligne (`One Piece T01-T12`). Indique si la liste est ce que tu as ou ce que tu veux lire. Lire cherche chaque titre, puis tu choisis :
- une série que tu as jusqu'au tome 12 est suivie à partir du tome 13 ;
- un livre à lire est recherché ;
- un livre ou une série terminée que tu as déjà est laissé tranquille : il n'y a rien à télécharger ;
- un titre qui ressemble seulement au tien n'est jamais coché d'office.

Quand un tableau donne la longueur d'une série et les tomes que tu possèdes, ce sont tes tomes qui comptent. Une liste contient jusqu'à 3000 titres ; au-delà, la page dit combien de lignes ont été laissées de côté. Les comptes AniList ont leur page, [sans fichier](#anilist). Les choix d'un membre deviennent des demandes, 20 à la fois.

## Import manuel

Quand Lire ne sait pas lire un nom de fichier (pas de numéro de tome, des chapitres, un artbook ou un guide numéroté, une série dérivée, un dossier de sortie à la racine d'une étagère), le fichier reste où il est et apparaît dans **Activité > « ... » > Import manuel** (aussi en lien depuis le plan de rangement). Chaque fichier arrive avec la proposition de Lire : série, tome ou hors-série (numéro ou hors-série pour un magazine), étagère, édition. Corrige-la (une série que Lire connaît, une trouvée sur AniList, ou un nouveau dossier), vérifie le nom qu'il recevra et ce qui gêne, puis importe un fichier ou toute une sélection ; pour une sélection, les numéros de tome sont lus dans chaque nom. Un nom déjà pris donne un doublon `+2` ; un tome déjà présent n'est remplacé que si tu le coches, et l'ancien fichier est mis de côté avec le suffixe `.replaced`, jamais supprimé. Une sélection est rangée d'un bloc : des tomes décalés d'un numéro ou échangés changent seulement de nom, et si un fichier ne peut pas bouger, l'ancien reprend sa place. Les fichiers qu'un torrent partage bougent via qBittorrent et continuent d'être partagés (un déplacement hors du dossier du torrent est refusé). La progression de lecture est gardée, Kavita relit la série, l'historique note l'import, et la série choisie pour un nom de sortie est retenue pour la suivante. **Parcourir un dossier** liste tous les livres de n'importe quel dossier de tes étagères, et rien en dehors.

## Tomes en papier

Tu as déjà une partie d'une série dans ta bibliothèque, en vrai ? Sur la page d'un manga ou d'une BD, ouvre **« ... » > Tes tomes en papier** et coche ceux que tu possèdes (**Du tome 1 au** en coche toute une suite). Ces repères sont à toi seul : ils ne changent rien pour les autres personnes de ton serveur.

Par défaut, Lire ne télécharge pas ces tomes pour toi : le plan de la page les laisse de côté, tout comme les recherches automatiques d'une série que tu suis, meilleures versions comprises. Coche **Télécharger aussi leur version numérique** si tu veux aussi les fichiers. Décocher un tome le remet dans les recherches, un tome choisi à la main est toujours téléchargé, et un pack qui contient aussi tes tomes arrive entier. Un tome peut être à la fois en papier et dans la bibliothèque.

**Bibliothèque > « ... » > Ma collection papier** liste tes séries, avec les tomes que tu as et les numéros qu'il te reste à acheter. Cette liste s'appuie sur les tomes que Lire connaît : pour un manga terminé dont la traduction est en retard, elle peut citer des tomes pas encore sortis dans ta langue.

## AniList

Rien à configurer : un lecteur ouvre **Ma liste AniList** dans le menu du compte et lie son compte avec le code que donne AniList. Lire montre ce qu'il lit ou prévoit de lire et qui n'est pas encore en bibliothèque, et peut le demander automatiquement (pour les membres, en passant par les approbations).

Ça marche aussi dans l'autre sens : chaque manga avance dans la liste AniList du lecteur quand il termine un tome.

1. **Obtenir mon code sur AniList** ouvre AniList, qui demande l'accord et montre un code.
2. Colle ce code dans Lire.

**Sans code : seulement voir ma liste publique** prend un nom d'utilisateur : Lire lit alors une liste publique et n'envoie rien.

- Seul ce qui est terminé à partir de là est envoyé. Un bouton envoie ce qui était déjà lu, quand AniList est en retard.
- Lire envoie le plus haut tome terminé, jamais un numéro plus bas que celui d'AniList. Les séries en pause, abandonnées ou en relecture sur AniList gardent ce statut, et les séries terminées ne sont pas touchées. Une série est marquée terminée quand son dernier tome est lu et qu'AniList la dit finie.
- Mangas seulement : ni comics, ni romans, ni magazines. Une série dont Lire n'est pas sûr de la fiche AniList est listée sur la page, et rien n'est envoyé pour elle.
- Un tome terminé part dans les dix minutes environ.
- Le code donne accès au compte AniList : Lire le garde dans sa base, ne le montre plus jamais et l'efface quand le compte est délié. AniList le fait durer un an ; Lire le dit alors dans les notifications, et un nouveau code reprend là où l'ancien s'est arrêté.

## Clé d'API

**Réglages > Système > Général** crée une clé d'API. Envoyée dans l'en-tête `X-Api-Key`, elle ouvre une partie documentée de l'API (séries, manquants, calendrier, file d'attente, historique, état du système) à tes scripts et tableaux de bord ; la liste des points d'accès est affichée à côté de la clé. Seule son empreinte est conservée et elle se révoque à tout moment.

## Sur iPad

Ouvre Lire dans Safari, touche Partager puis **Sur l'écran d'accueil**. L'app tourne en plein écran, et Kavita ou Komga s'ouvre dedans quand la location ci-dessus est en place.

## Sur un NAS (Unraid, TrueNAS SCALE, Synology)

L'image est construite pour amd64 et arm64. Quel que soit le NAS, la seule règle, sauf si le client a [un dossier des téléchargements terminés](#un-client-sur-une-autre-machine-ou-des-téléchargements-à-part), est que qBittorrent, Kavita et Lire voient les mêmes dossiers de mangas et de BD : `MANGA_SAVE_ROOT` et `COMICS_SAVE_ROOT` sont ces dossiers vus par qBittorrent, `KAVITA_MANGA_ROOT` et `KAVITA_COMICS_ROOT` vus par Kavita, et Lire les monte en `/library/manga` et `/library/comics` (plus `/library/manga-lang` et `/library/comics-lang` pour les autres langues). Garde `/state` sur un stockage persistant.

Les livres et les magazines suivent la même règle : `BOOKS_SAVE_ROOT` et `MAGAZINES_SAVE_ROOT` vus par qBittorrent, `KAVITA_BOOKS_ROOT` et `KAVITA_MAGAZINES_ROOT` vus par Kavita, `/library/books` et `/library/magazines` dans Lire.

- **Unraid** : copie [`templates/lire.xml`](../templates/lire.xml) dans `/boot/config/plugins/dockerMan/templates-user/`, puis choisis-le dans Docker > Add Container. Il règle les montages, les options de durcissement du conteneur et toutes les variables, secrets masqués.
- **TrueNAS SCALE** : installe `ghcr.io/joopinhontas/lire:latest` en application personnalisée, avec des chemins hôte pour `/state` et les dossiers de la bibliothèque, et les variables de `lire.env.example`.
- **Synology Container Manager** : crée un projet à partir du `docker-compose.yml` de ce dépôt, avec `MANGA_DIR` et `COMICS_DIR` pointés sur tes dossiers et ton `lire.env` à côté.

## Mettre à jour

**Lire prévient ses administrateurs quand une nouvelle version sort.** Une pastille apparaît sur **Réglages**, et **Système > État** montre ce qui a changé depuis ta version, avec la commande à copier. Une connexion peut aussi choisir l'événement *Nouvelle version de Lire* (Réglages > Notifications). Une fois par jour, Lire lit la liste des versions sur GitHub ; la requête ne dit rien de ton serveur, pas même sa version. Pour l'arrêter : **Réglages > Système > Général**, ou `UPDATE_CHECK=false`. Une version est annoncée une heure après sa sortie, quand son image est prête.

Lire ne se met jamais à jour tout seul : pour remplacer son propre conteneur, il lui faudrait le socket Docker, donc les clés de toute la machine.

1. **Sauvegarde** : le bouton de l'annonce, ou **Système > Sauvegardes**. Une sauvegarde est aussi faite chaque jour par défaut, dans `data/backups`.
2. **Mets à jour**, dans le dossier de Lire :

   ```bash
   docker compose pull lire && docker compose up -d lire
   ```

   La base se met à jour toute seule au démarrage. Si tu as fixé `LIRE_VERSION` dans `.env`, change-la d'abord. Si tu construis l'image toi-même, lance plutôt `git pull && docker compose up -d --build`.
3. **Recharge la page** si elle était ouverte.

- **Unraid** : Docker > Check for Updates, puis *apply update* sur Lire. **TrueNAS SCALE** et **Synology Container Manager** : télécharge à nouveau l'image depuis leur interface, puis recrée le conteneur avec les mêmes réglages.
- **Automatiquement** : Watchtower et les outils du même genre marchent avec Lire. Lis quand même les notes de version de temps en temps.
- **Depuis la 3.7.0 ou plus ancien** : ces versions n'ont pas l'annonce, cette mise à jour est donc à faire une fois à la main.

**Revenir en arrière.** Remets l'ancienne version dans `.env` (`LIRE_VERSION=3.7.0`), relance la même commande, puis restaure la sauvegarde faite avant la mise à jour dans **Système > Sauvegardes**. Ce qui a été fait dans Lire depuis cette sauvegarde est perdu ; tes fichiers ne sont pas touchés.

## Sécurité

- Sessions : cookie `__Host-` signé HMAC, `HttpOnly`, `SameSite=Lax`, révoqué à chaque changement de mot de passe.
- Mots de passe hachés en scrypt ; connexion limitée par IP et par identifiant, comparaisons à temps constant. Huit essais en dix minutes depuis une adresse la bloquent un moment.
- Derrière un reverse proxy, cette adresse vient de son en-tête `X-Real-IP`, que Lire ne lit que s'il vient d'un proxy listé dans `TRUSTED_PROXIES` (par défaut : cette machine et les réseaux Docker, `127.0.0.0/8,172.16.0.0/12`). **Si ton proxy tourne sur une autre machine, ajoute son adresse** (par exemple `TRUSTED_PROXIES=127.0.0.0/8,172.16.0.0/12,10.0.0.5/32`) et redémarre Lire. Sinon tous tes lecteurs partagent l'adresse du proxy, et les mots de passe faux d'une seule personne bloquent tout le monde : **Système > Santé** le signale et donne l'adresse. N'y mets jamais tout un réseau de lecteurs : n'importe qui y écrirait l'adresse qu'il veut.
- En-tête anti-CSRF sur toute écriture, routes réservées à l'admin, limites de débit par compte sur les recherches.
- Les secrets saisis dans les Réglages sont en écriture seule, et les clés d'API des autres services restent hors des journaux et des URL.
- CSP stricte, COOP, CORP, `Permissions-Policy`, `no-referrer`.
- Conteneur : racine en lecture seule, toutes les capabilities retirées, `no-new-privileges`, utilisateur non privilégié, dépendances figées et auditées.

Une faille ? Ouvre une [alerte de sécurité privée](https://github.com/Joopinhontas/lire/security/advisories/new) plutôt qu'une issue.

**CrowdSec, fail2ban ou un autre outil de sécurité devant Lire.** Depuis la 3.0.2, une page de couvertures ou une longue série ne ressemble plus à un robot. Si Lire dit « Le serveur ne répond pas » alors que le serveur va bien, vérifie d'abord que l'adresse n'est pas bannie (`cscli decisions list`), puis débloque-la (`cscli decisions delete --ip <adresse>`).

## Développement

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt pytest
pytest -q
```

Les tests tournent sur des noms de sorties réalistes (`tests/fixtures`). Quand un titre est mal compris, ajoute-le d'abord dans `tests/test_parse.py`, puis corrige le parseur. Le front est en modules ES natifs dans `app/static`, sans build ; les textes de l'interface vivent dans `app/static/i18n.js` et les deux dictionnaires qu'il fusionne, et doivent exister (`node tests/i18n_parity.mjs`, lancé par les tests) dans les deux langues. Les principes de design sont dans [`docs/DESIGN.md`](DESIGN.md).
