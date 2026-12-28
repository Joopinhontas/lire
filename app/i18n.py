"""Server-side messages in the reader's language (French by default). French and English are written here, the other
languages of the interface in locales/<code>.json ("messages" for these, "notifications" for connect.py's)."""
import json
from contextvars import ContextVar
from pathlib import Path

LANGS = ("fr", "en", "de", "es", "it", "pt")
OTHERS = {code: json.loads((Path(__file__).parent / "locales" / f"{code}.json").read_text(encoding="utf-8"))
          for code in LANGS if code not in ("fr", "en")}
lang: ContextVar[str] = ContextVar("lang", default="fr")

MESSAGES = {
    "admin_only": {"fr": "Réservé à l'administrateur.", "en": "Admins only."},
    "slow_down": {"fr": "Doucement : trop de recherches d'un coup, réessaie dans une minute.",
                  "en": "Easy: too many searches at once, try again in a minute."},
    "too_many_tries": {"fr": "Trop d'essais, réessaie dans quelques minutes.",
                       "en": "Too many attempts, try again in a few minutes."},
    "bad_login": {"fr": "Identifiant ou mot de passe incorrect.", "en": "Wrong username or password."},
    "anilist_down": {"fr": "AniList ne répond pas ({err}).", "en": "AniList is not answering ({err})."},
    "search_down": {"fr": "Recherche impossible pour l'instant ({err}).", "en": "Search is unavailable right now ({err})."},
    "kavita_down": {"fr": "Kavita ne répond pas ({err}).", "en": "Kavita is not answering ({err})."},
    "komga_down": {"fr": "Komga ne répond pas ({err}).", "en": "Komga is not answering ({err})."},
    "qbittorrent_down": {"fr": "Le client de téléchargement ne répond pas ({err}).",
                         "en": "The download client is not answering ({err})."},
    "client_cannot": {"fr": "{client} ne sait pas faire ça.", "en": "{client} cannot do that."},
    "no_client": {"fr": "aucun client de téléchargement activé pour ce type de sortie",
                  "en": "no enabled download client takes this kind of release"},
    "prowlarr_down": {"fr": "Prowlarr ne répond pas ({err}) : la recherche de sorties est impossible pour l'instant.",
                      "en": "Prowlarr is not answering ({err}): releases cannot be searched right now."},
    "upstream_down": {"fr": "Un service ne répond pas ({err}).", "en": "A service is not answering ({err})."},
    "two_letters": {"fr": "Tape au moins deux lettres.", "en": "Type at least two letters."},
    "reload_series": {"fr": "Recharge la fiche de la série puis réessaie.", "en": "Reload the series page and try again."},
    "reload_page": {"fr": "Recharge la page puis réessaie.", "en": "Reload the page and try again."},
    "too_many_files": {"fr": "{asked} fichiers demandés, limite de {limit} par téléchargement : gardes-en {limit} "
                             "au plus, puis recommence avec les autres.",
                       "en": "{asked} files asked for, limit of {limit} per download: keep {limit} at most, then start "
                             "again with the others."},
    "files_left": {"fr": "limite de {limit} par téléchargement, il reste {left} des {asked} fichiers : recommence pour le reste",
                   "en": "limit of {limit} per download, {left} of {asked} files left: start again for the rest"},
    "files_left_request": {"fr": "limite de {limit} par demande, il reste {left} des {asked} fichiers : coche seulement ceux "
                                 "qui ne sont pas encore demandés, puis redemande",
                           "en": "limit of {limit} per request, {left} of {asked} files not asked for: tick only those not "
                                 "requested yet, then ask again"},
    "live_no_source": {"fr": "Aucune source active à télécharger pour l'instant.", "en": "No active source to download for now."},
    "still_sending": {"fr": "Lire envoie encore la sélection précédente de cette série. Réessaie quand c'est fini.",
                      "en": "Lire is still sending the previous selection of this series. Try again once it is done."},
    "live_failed": {"fr": "Le téléchargement n'a pas pu partir. Réessaie depuis la fiche.",
                    "en": "The download could not start. Try again from the series page."},
    "feed_refused": {"fr": "Lire ne suit pas cette adresse : {why}.", "en": "Lire will not follow this address: {why}."},
    "feed_bad_scheme": {"fr": "seules les adresses http et https sont acceptées", "en": "only http and https addresses are taken"},
    "feed_credentials": {"fr": "elle contient un identifiant ou un mot de passe", "en": "it carries a user name or password"},
    "feed_private_address": {"fr": "elle mène à une adresse privée ou locale", "en": "it leads to a private or local address"},
    "feed_unreachable": {"fr": "le site ne répond pas", "en": "the site is not answering"},
    "feed_http_error": {"fr": "le site refuse la demande", "en": "the site refuses the request"},
    "feed_not_a_feed": {"fr": "ce n'est ni un flux RSS ou Atom ni une page de numéros", "en": "it is neither an RSS or Atom feed nor a page of issues"},
    "feed_too_big": {"fr": "le fichier dépasse la taille permise", "en": "the file is over the size allowed"},
    "feed_too_many_redirects": {"fr": "trop de redirections", "en": "too many redirects"},
    "feed_other": {"fr": "réponse illisible", "en": "unreadable answer"},
    "unknown_release": {"fr": "sortie inconnue", "en": "unknown release"},
    "indexer_refused": {"fr": "l'indexeur a refusé le téléchargement", "en": "the indexer refused the download"},
    "not_in_library": {"fr": "Cette série n'est pas dans cette bibliothèque, supprime-la depuis ton lecteur (Kavita ou Komga).",
                       "en": "This series is not in this library, delete it from your reader (Kavita or Komga)."},
    "shared_folder": {"fr": "Le dossier « {folder} » contient aussi : {names}. Rien n'a été supprimé.",
                      "en": "The folder \"{folder}\" also holds: {names}. Nothing was deleted."},
    "no_library": {"fr": "{reader} ne voit pas le dossier {folder} : monte-le dans le conteneur {reader} pour créer la bibliothèque « {library} ».",
                   "en": "{reader} cannot see the folder {folder}: mount it in the {reader} container so the \"{library}\" library can be created."},
    "library_refused": {"fr": "{reader} a refusé de créer la bibliothèque « {library} » : {reason}",
                        "en": "{reader} refused to create the \"{library}\" library: {reason}"},
    "library_other_name": {"fr": "{reader} a déjà une bibliothèque sur {folder}, mais elle s'appelle « {found} », pas « {library} » : un administrateur doit écrire son nom dans Réglages > Médias.",
                           "en": "{reader} already has a library on {folder}, but it is called \"{found}\", not \"{library}\": an administrator must write its name in Settings > Media."},
    "reader_refused": {"fr": "{reader} a refusé : {reason}",
                       "en": "{reader} refused: {reason}"},
    "reader_missing": {"fr": "{reader} ne trouve pas cette série ou ce tome : recharge la bibliothèque.",
                       "en": "{reader} does not find this series or volume: reload the library."},
    "reader_key_refused": {"fr": "{reader} n'accepte plus ton compte : déconnecte-toi de Lire puis reconnecte-toi. Si ça ne suffit pas, demande un nouveau mot de passe à un administrateur.",
                           "en": "{reader} no longer accepts your account: sign out of Lire, then sign in again. If that is not enough, ask an administrator for a new password."},
    "lire_key_refused": {"fr": "{reader} refuse la clé d'API de Lire : un administrateur doit en mettre une valide dans Réglages > Médias.",
                         "en": "{reader} refuses Lire's API key: an administrator must set a valid one in Settings > Media."},
    "volume_not_ready": {"fr": "{reader} n'a pas fini de lire ce fichier : réessaie dans quelques minutes. Si ça dure, le fichier est sans doute abîmé.",
                         "en": "{reader} has not finished reading this file: try again in a few minutes. If it lasts, the file is probably damaged."},
    "accounts_kept": {"fr": "« {name} » a encore un compte dans : {services}. Lire n'y supprime que les comptes qu'il a créés, et seulement si le service répond : supprime-le là-bas pour lui retirer l'accès.",
                      "en": "\"{name}\" still has an account in: {services}. Lire only removes the accounts it made there, and only when the service answers: remove it there to end the access."},
    "no_kavita_account": {"fr": "Ton compte n'est pas encore relié à Kavita : reconnecte-toi à Lire.",
                          "en": "Your account is not linked to Kavita yet: sign in to Lire again."},
    "no_reader_account": {"fr": "Ton compte n'est pas encore relié à {reader} : reconnecte-toi à Lire.",
                          "en": "Your account is not linked to {reader} yet: sign in to Lire again."},
    "no_such_reader": {"fr": "Ce lecteur n'est pas configuré.", "en": "This reader is not set up."},
    "sso_user_failed": {"fr": "Le compte de connexion unique n'a pas pu être créé.",
                        "en": "The single sign-on account could not be created."},
    "sso_taken": {"fr": "Cette identité de connexion unique est déjà liée à un autre compte.",
                  "en": "This single sign-on identity is already linked to another account."},
    "path_refused": {"fr": "Chemin refusé.", "en": "Path refused."},
    "up_no_shelf": {"fr": "Le dossier de cette étagère n'est pas monté dans Lire.",
                    "en": "This shelf's folder is not mounted in Lire."},
    "up_not_book": {"fr": "Format non pris en charge.", "en": "Format not supported."},
    "up_full": {"fr": "Plus assez de place sur le disque.", "en": "Not enough space left on the disk."},
    "up_readonly": {"fr": "Lire ne peut pas écrire dans le dossier de cette étagère : vérifie ses droits.",
                    "en": "Lire cannot write to this shelf's folder: check its permissions."},
    "up_damaged": {"fr": "Fichier abîmé, ou qui n'est pas ce que son nom annonce.",
                   "en": "Damaged file, or not what its name says."},
    "up_pack": {"fr": "Archive de plusieurs livres : décompresse-la, puis dépose les fichiers.",
                "en": "Archive of several books: unpack it, then drop the files."},
    "up_unknown": {"fr": "Envoi inconnu : recommence.", "en": "Unknown upload: start again."},
    "up_resume": {"fr": "L'envoi reprend ailleurs.", "en": "The upload resumes elsewhere."},
    "up_piece": {"fr": "Morceau trop gros.", "en": "Piece too large."},
    "li_unreadable": {"fr": "Lire n'arrive pas à lire ce fichier. Un export CSV, XML ou JSON convient, ou une liste de "
                            "titres, un par ligne.",
                      "en": "Lire cannot read this file. A CSV, XML or JSON export works, or a list of titles, one per "
                            "line."},
    "li_empty": {"fr": "Aucun titre trouvé dans cette liste.", "en": "No title found in this list."},
    "li_too_big": {"fr": "Liste trop lourde (5 Mo au plus).", "en": "List too large (5 MB at most)."},
    "li_replaced": {"fr": "Cette liste a été remplacée : recharge la page.", "en": "This list was replaced: reload the page."},
    "li_member_max": {"fr": "Pas plus de {n} demandes à la fois.", "en": "No more than {n} requests at once."},
    "tidy_running": {"fr": "Le rangement est déjà en cours.", "en": "Tidying is already running."},
    "mi_bad_folder": {"fr": "Nom de dossier refusé : un seul niveau, sans / \\ : * ? \" < > |.",
                      "en": "Folder name refused: one level, without / \\ : * ? \" < > |."},
    "mi_too_many": {"fr": "Pas plus de {n} fichiers à la fois.", "en": "No more than {n} files at once."},
    "mi_qbit_down": {"fr": "Le client de téléchargement ne répond pas : sans lui, Lire ne sait pas quels fichiers un "
                           "torrent partage encore. Rien n'a bougé.",
                     "en": "The download client is not answering: without it Lire cannot tell which files a torrent "
                           "still seeds. Nothing moved."},
    "bad_username": {"fr": "Identifiant : lettres minuscules, chiffres, point, tiret ou souligné (2 à 31 caractères).",
                     "en": "Username: lowercase letters, digits, dot, dash or underscore (2 to 31 characters)."},
    "user_exists": {"fr": "« {name} » existe déjà.", "en": "\"{name}\" already exists."},
    "kavita_user_failed": {"fr": "Le compte Kavita n'a pas pu être créé (le nom y existe peut-être déjà).",
                           "en": "The Kavita account could not be created (the name may already exist there)."},
    "kavita_password_kept": {"fr": "Mot de passe Kavita inchangé (compte Kavita introuvable).",
                             "en": "Kavita password unchanged (no Kavita account found)."},
    "reader_user_failed": {"fr": "Le compte {reader} n'a pas pu être créé (le nom y existe peut-être déjà).",
                           "en": "The {reader} account could not be created (the name may already exist there)."},
    "reader_password_kept": {"fr": "Mot de passe {reader} inchangé (compte {reader} introuvable).",
                             "en": "{reader} password unchanged (no {reader} account found)."},
    "no_such_user": {"fr": "Compte introuvable.", "en": "Account not found."},
    "keep_admin": {"fr": "Impossible de supprimer le compte administrateur.", "en": "The admin account cannot be deleted."},
    # Member requests and stuck downloads (features.py)
    "follow_needs_trust": {"fr": "Le suivi automatique est réservé aux comptes de confiance : demande à un administrateur.",
                           "en": "Automatic follow is for trusted accounts only: ask an admin."},
    "request_not_found": {"fr": "Demande introuvable.", "en": "Request not found."},
    "request_decided": {"fr": "Cette demande a déjà été traitée.", "en": "This request has already been handled."},
    "request_failed": {"fr": "Aucune sortie de la demande n'a pu être lancée : recharge la fiche de la série et réessaie.",
                       "en": "None of the requested releases could be started: reload the series page and try again."},
    "not_lire_download": {"fr": "Ce téléchargement n'a pas été lancé par Lire.",
                          "en": "This download was not started by Lire."},
    # Year in review (wrapped.py)
    "wrapped_year": {"fr": "Seules l'année en cours et la précédente sont disponibles.",
                     "en": "Only this year and the previous one are available."},
    "no_alternative": {"fr": "Aucune autre source vivante ne couvre ces tomes pour l'instant.",
                       "en": "No other live source covers these volumes right now."},
    "anilist_bad_name": {"fr": "Ce nom d'utilisateur AniList n'est pas valide.",
                         "en": "This is not a valid AniList username."},
    "anilist_no_user": {"fr": "Aucun compte AniList public à ce nom.", "en": "No public AniList account by that name."},
    "anilist_not_linked": {"fr": "Lie d'abord ton compte AniList.", "en": "Link your AniList account first."},
    "anilist_nothing": {"fr": "Rien à suivre dans ta liste.", "en": "Nothing to follow in your list."},
    "anilist_nothing_found": {"fr": "Aucune sortie trouvée pour cette série pour l'instant.",
                              "en": "No release found for this series right now."},
    "series_unknown": {"fr": "Série inconnue : recharge la liste.", "en": "Unknown series: reload the list."},
    "series_unmatched": {"fr": "Cette série n'est reliée à aucune fiche : cherche-la une fois depuis « Chercher ».",
                         "en": "This series is not linked to any entry: look it up once from Search."},
    "bad_profile": {"fr": "Profil invalide : vérifie les formats, le seuil et les tailles.",
                    "en": "Invalid profile: check the formats, the cutoff and the sizes."},
    "profile_exists": {"fr": "Un profil porte déjà ce nom.", "en": "A profile already has this name."},
    "profile_last": {"fr": "Il faut garder au moins un profil.", "en": "At least one profile must remain."},
    # Activity, Settings, System (activity.py, settings.py, system.py)
    "bad_setting": {"fr": "Valeur refusée pour {field}.", "en": "Value refused for {field}."},
    "bad_date": {"fr": "Date attendue au format AAAA-MM-JJ.", "en": "Date expected as YYYY-MM-DD."},
    "not_blocklisted": {"fr": "Cette sortie n'est pas dans la liste noire.", "en": "This release is not on the blocklist."},
    "queueing_off": {"fr": "La file d'attente de qBittorrent est désactivée : active-la dans ses options pour changer l'ordre.",
                     "en": "qBittorrent's queueing is off: turn it on in its options to change the order."},
    "override_trusted": {"fr": "Forcer une sortie écartée est réservé aux comptes de confiance.",
                         "en": "Forcing a skipped release is for trusted accounts only."},
    "needs_override": {"fr": "Certaines sorties choisies sont écartées : confirme pour les forcer.",
                       "en": "Some chosen releases are skipped: confirm to force them."},
    "no_such_task": {"fr": "Tâche inconnue.", "en": "Unknown task."},
    "task_running": {"fr": "Cette tâche tourne déjà.", "en": "This task is already running."},
    "no_such_backup": {"fr": "Sauvegarde introuvable.", "en": "Backup not found."},
    "bad_backup": {"fr": "Ce fichier n'est pas une sauvegarde de Lire lisible : rien n'a été restauré.",
                   "en": "This file is not a readable Lire backup: nothing was restored."},
    "readers_connections_off": {"fr": "Les notifications personnelles sont désactivées par l'administrateur.",
                                "en": "Personal notifications are turned off by the admin."},
    "too_many_connections": {"fr": "{n} connexions au plus par compte.", "en": "At most {n} connections per account."},
    "api_key_route": {"fr": "Cette adresse n'est pas ouverte à la clé d'API.",
                      "en": "This endpoint is not open to the API key."},
}


def pick(header: str | None) -> str:
    """Language from the app header first, then the browser's Accept-Language."""
    for part in (header or "").replace(";", ",").split(","):
        code = part.strip().lower()[:2]
        if code in LANGS:
            return code
    return "fr"


def tr(key: str, **params) -> str:
    entry, code = MESSAGES[key], lang.get()
    text = entry.get(code) or OTHERS.get(code, {}).get("messages", {}).get(key) or entry["en"]
    return text.format(**params)
