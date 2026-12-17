#!/usr/bin/env python3
# Automatise la configuration d'installation qui se faisait auparavant à la main
# dans les UI (étapes 9c/12a/12d/12e/12f/12g/12j/14c/14d du README). Deux
# sous-commandes, appelées par deux targets Makefile :
#
#   keys      (make api-keys)  collecte les secrets générés au 1er démarrage et
#                              les écrit dans arr/.env : clés API Prowlarr/
#                              Sonarr/Radarr (dans leur config.xml), clé
#                              cross-seed, clé API Jellyfin (créée au besoin).
#   services  (make provision) crée les objets : bibliothèques Jellyfin, apps
#                              Prowlarr, client de téléchargement, root folders
#                              et Connection cross-seed côté Sonarr/Radarr,
#                              puis la configuration complète de Seerr.
#
# Pourquoi deux commandes et pas une : `keys` doit tourner AVANT
# `arr-overrides` (qui a besoin des clés), alors que la configuration Seerr de
# `services` doit tourner APRÈS (elle référence par nom les profils qualité
# qu'arr-overrides crée). Une seule commande aurait dû être
# lancée deux fois de part et d'autre ; deux commandes rendent l'ordre explicite
# dans le README.
#
# CRÉE SI ABSENT, ne réécrit jamais ce qui existe — contrairement à
# apply-arr-overrides.py, qui est déclaratif et fait autorité sur ses objets.
# La distinction est volontaire : ici on provisionne des objets d'infrastructure
# que l'utilisateur peut légitimement ajuster ensuite dans les UI (catégorie du
# client de téléchargement, bibliothèque Jellyfin supplémentaire...) et qu'un
# script lancé par cron n'a pas à ramener de force à un état théorique. C'est
# aussi pourquoi ce script n'est PAS dans scripts/crontab : il s'exécute à
# l'installation, et reste relançable sans rien casser.
#
# Transport : `docker exec <container> curl`, comme apply-arr-overrides.py et
# transmission-stats.py — pas d'appel depuis l'hôte vers les URLs publiques, ce
# qui éviterait de dépendre du DNS, des certificats et de l'ipallowlist. Chaque
# arr est interrogé depuis son propre conteneur, Jellyfin aussi (localhost,
# son image embarque curl) ; Seerr l'est depuis arr-sonarr-1, qui partage son
# réseau `default` — l'image de seerr n'a pas curl. Plus de Jellyfin depuis
# arr-sonarr-1 : les arr ont quitté traefik-public le 2026-11-16.
import json
import os
import shlex
import subprocess
import sys
import urllib.parse

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARR_ENV = os.path.join(REPO_ROOT, "arr", ".env")
JELLYFIN_ENV = os.path.join(REPO_ROOT, "jellyfin", ".env")
PROWLARR_INDEXERS = os.path.join(REPO_ROOT, "arr", "profiles", "prowlarr-indexers.json")

# Conteneur servant de client HTTP pour Seerr (voir en-tête).
PROXY_CONTAINER = "arr-sonarr-1"
JELLYFIN_CONTAINER = "jellyfin-jellyfin-1"

# URL par laquelle Sonarr/Radarr joignent Prowlarr en retour : Prowlarr valide
# cette accessibilité bidirectionnelle au moment du POST de l'application
# (repéré en testant contre des conteneurs jetables), les deux services doivent
# donc tourner.
PROWLARR_INTERNAL_URL = "http://prowlarr:9696"

JELLYFIN_URL = "http://localhost:8096"
SEERR_URL = "http://seerr:5055"

ARRS = {
    "prowlarr": {"container": "arr-prowlarr-1", "url": "http://localhost:9696", "api": "v1",
                 "key_var": "PROWLARR_API_KEY"},
    "sonarr": {"container": "arr-sonarr-1", "url": "http://localhost:8989", "api": "v3",
               "key_var": "SONARR_API_KEY", "service_url": "http://sonarr:8989"},
    "radarr": {"container": "arr-radarr-1", "url": "http://localhost:7878", "api": "v3",
               "key_var": "RADARR_API_KEY", "service_url": "http://radarr:7878"},
}

# Nom de l'application déclarée côté Jellyfin pour la clé API créée par `keys`.
# Une seule clé sert à tout ce qui parle à Jellyfin (Sonarr/Radarr via leur
# connexion, Seerr, clearr) — voir docs/medias.md, pas de clé par service.
JELLYFIN_KEY_APP = "server (infra as code)"

# 9c — bibliothèques Jellyfin, une par Root Folder arr (voir ARR_ROOT_FOLDERS).
# Chemins vus par le CONTENEUR Jellyfin (/library), pas par Sonarr/Radarr
# (/data_root/library) : deux montages différents des mêmes fichiers.
JELLYFIN_LIBRARIES = [
    {"name": "Films", "collection_type": "movies", "path": "/library/film"},
    {"name": "Séries", "collection_type": "tvshows", "path": "/library/series"},
    {"name": "Animés", "collection_type": "tvshows", "path": "/library/anime"},
]

# `Nfo` en tête des lecteurs de métadonnées locaux : c'est la moitié aval du
# correctif d'identification du 2026-08-06. apply-arr-overrides.py provisionne
# l'ÉCRITURE des .nfo côté Sonarr/Radarr (XBMC_METADATA_*), mais sans cette
# option Jellyfin peut ne pas les LIRE en priorité et réidentifie alors chaque
# titre par une recherche TMDB sur le nom de dossier — ce qui avait donné
# « Dead Man » identifié comme « Dead Man Walking », et un One Piece de 2023 au
# lieu de 1999. Un titre mal identifié est aussi un titre insupprimable depuis
# Kodi, dont les ids externes ne matchent alors plus rien côté arr.
#
# C'est déjà la valeur observée sur les 6 bibliothèques de ce déploiement, donc
# vraisemblablement le défaut de Jellyfin — mais un défaut amont n'est pas une
# garantie avec des images en :latest, et cette chaîne-là coûte trop cher à
# rediagnostiquer pour dépendre d'un implicite.
JELLYFIN_METADATA_READER_ORDER = ["Nfo"]

# 12f — Root Folders. Le préfixe /data_root est essentiel : Sonarr/Radarr
# montent tout ${DATA_ROOT} en un seul volume, condition du hardlink à l'import
# (voir docs/telechargement.md, section Hardlinks).
ARR_ROOT_FOLDERS = {
    "sonarr": ["/data_root/library/series", "/data_root/library/anime"],
    "radarr": ["/data_root/library/film"],
}

# 12e — Transmission comme client de téléchargement. Joint par le relais
# transmission-proxy sur traefik-restricted, plus par transmission-vpn:9091 sur
# vpn-internal (2026-11-16) : les arr ont quitté ce réseau, où le client
# BitTorrent pouvait les appeler (voir le bloc `networks:` de sonarr,
# arr/docker-compose.yml). RPC non authentifié, d'où l'absence d'identifiants.
#
# Catégorie = label Transmission ; dossier = completed/<catégorie>, sur lequel
# s'appuient clearr (core.ARR_CATEGORY_KINDS) et le rangement de completed/.
# Le dossier est EXPLICITE (2026-11-27) : avec Transmission >= 4 (labels),
# Radarr 7 n'ajoute plus la catégorie au dossier par défaut de la session et
# déposait ses grabs à la racine de completed/. Bonus : un chemin absolu ne
# dépend plus du download-dir de la session (piège `transmission-remote -w`,
# .claude/docs/transmission.md).
# Sonarr 4.0 ajoute encore la catégorie lui-même, et REFUSE les deux champs
# ensemble (HTTP 400 « Cannot use Category and Directory », vu sur 4.0.20) :
# pas de tvDirectory tant qu'il n'a pas changé comme Radarr 7.
# Réconcilié sur le client existant par align_download_client.
TRANSMISSION_HOST = "transmission-proxy"
TRANSMISSION_PORT = 8080
# Ancienne cible, migrée sur place par migrate_transmission_client (le client
# et le remote path mapping existants gardent leur id et leurs réglages).
LEGACY_TRANSMISSION = ("transmission-vpn", 9091)
ARR_DOWNLOAD_CLIENT = {
    "sonarr": {"tvCategory": "sonarr"},
    "radarr": {"movieCategory": "radarr", "movieDirectory": "/data/completed/radarr"},
}

# 12e (suite) — Catégorie `bd` du client de téléchargement de Prowlarr, qui
# envoie les grabs BD/comics/mangas dans completed/bd, la bibliothèque de
# komga/ (voir .claude/docs/komga.md).
#
# C'est un MAPPING sur le client existant, surtout pas un second client :
# Prowlarr choisit son client de téléchargement en round-robin sur le groupe de
# priorité le plus bas (DownloadClientProvider.GetDownloadClient), SANS regarder
# les catégories. Deux clients Transmission à priorité égale enverraient donc une
# grab sur deux dans completed/bd, films et séries compris. C'est le mapping qui
# route, pas le client : TransmissionBase fait
# `GetCategoryForRelease(release) ?? Settings.Category`, donc une release hors
# mapping garde le comportement actuel (racine de completed/).
#
# Les trois ids plutôt que le seul parent 7000 : GetCategoryForRelease teste
# d'abord l'intersection directe des ids, et ne retombe sur les sous-catégories
# du parent qu'ensuite. Les relever explicitement évite de dépendre de ce
# second passage. Vérifié le 2026-09-22 sur les 5 indexeurs : toute release BD
# pertinente porte 7000, 7020 ou 7030.
PROWLARR_BD_CATEGORY = {
    "clientCategory": "bd",
    "categories": [7000, 7020, 7030],
}

# 12e (suite) — Remote path mapping, la pièce qui fait tenir le fix hardlink du
# 2026-07-23. Transmission annonce ses téléchargements sous /data/completed/
# (son propre montage), Sonarr/Radarr voient les mêmes fichiers sous
# /data_root/.transmission/data/completed/ (le montage unique ${DATA_ROOT},
# condition du hardlink à l'import). Sans ce mapping, les arr reçoivent un
# chemin qui n'existe pas chez eux.
#
# Ajouté ici le 2026-08-09 : il n'était recréé par RIEN, alors que son absence
# est le seul trou de provisioning qui casse le chemin nominal de bout en bout —
# une installation neuve téléchargerait correctement et n'importerait jamais
# rien, stacks vertes et healthchecks au vert, bibliothèque vide. Les trois
# valeurs découlent des montages du dépôt, rien n'y identifie ce déploiement.
# `host` doit correspondre au champ `host` du client de téléchargement
# ci-dessus : c'est par lui que l'arr rattache le mapping au client.
ARR_REMOTE_PATH_MAPPING = {
    "host": TRANSMISSION_HOST,
    "remotePath": "/data/completed/",
    "localPath": "/data_root/.transmission/data/completed/",
}

# 12f — tags créés sur les deux arr. Libellé en tirets et pas en underscores :
# Radarr valide `^[a-z0-9-]+$` et refuse un underscore, que Sonarr accepte
# pourtant — le même libellé des deux côtés est nécessaire pour n'avoir qu'un
# seul filtre à écrire en aval.
# `pour-les-enfants` (2026-08-06, demandé) : posé depuis Seerr au moment de la
# requête (override "tags" par requête, colonne `tags` de sa table
# media_request), il ressort dans le `<tag>` du .nfo écrit par l'arr, puis dans
# les Tags de l'item Jellyfin, puis dans la table `tag` de Kodi — voir
# l'entrée metadata writer de CLAUDE.md pour cette chaîne. Un tag arr sert
# aussi de cible à des règles côté arr (release profiles, restrictions), d'où
# sa création ici plutôt que dans les seuls .nfo.
ARR_TAGS = ["pour-les-enfants"]

# 12g — Connection "Custom Script" pour cross-seed. Custom Script et pas
# Webhook : le type Webhook envoie un payload de test factice que cross-seed
# rejette, ce qui empêche d'enregistrer la connexion (voir docs/telechargement.md). Le chemin
# est celui du montage dans arr/docker-compose.yml : le DOSSIER arr/scripts/,
# pas chaque fichier (2026-09-29). Un montage de fichier suit l'inode, et un
# `git pull` qui remplace le script laissait le conteneur exécuter l'ancien.
CROSS_SEED_SCRIPT = "/custom-scripts/cross-seed-notify.sh"
# Sonarr seulement : finaleType n'existe pas côté Radarr.
FINALE_SCRIPT = "/custom-scripts/mark-finale.sh"
# Chemins d'avant le 2026-09-29 (montage fichier par fichier sous /config).
# Seule exception au « jamais réécrire un objet existant » de ce script : une
# connexion restée sur l'ancien chemin pointerait vers un fichier qui n'existe
# plus, et le test « chemin identique » ci-dessous en ajouterait une seconde.
LEGACY_SCRIPT_PATHS = {
    CROSS_SEED_SCRIPT: "/config/custom-cross-seed-notify.sh",
    FINALE_SCRIPT: "/config/custom-mark-finale.sh",
}

# 14c — profils qualité et dossiers que Seerr doit utiliser, désignés par NOM :
# les ids sont propres à l'instance. Ces profils sont créés par
# `make arr-overrides` (arr/profiles/), qui doit donc tourner avant. Les
# variantes « VF » (enfants) ne sont pas des défauts : le tag pour-les-enfants
# posé à la requête y fait basculer la série ou le film.
SEERR_RADARR_PROFILE = "Films"
SEERR_SONARR_PROFILE = "Séries"
SEERR_SONARR_ANIME_PROFILE = "Anime"
# Fournisseur des saisons affichées par Seerr (voir provision_seerr).
SEERR_METADATA = {"tv": "tmdb", "anime": "tvdb"}
# Règles de remplacement : toute série d'animation va dans la bibliothèque
# Animés (2026-12-17). Seerr n'y envoie seul que les titres portant le mot-clé
# TMDB `anime`, absent des donghua et de l'animation occidentale. `genre` et
# `language` sont des codes TMDB (16 = Animation, `cn` = cantonais). À
# conditions égales Seerr retient la règle la plus précise : l'animation
# asiatique prend aussi le profil Anime, les autres gardent leur profil (VF
# d'abord, 2160p possible).
SEERR_SONARR_OVERRIDES = [
    {"label": "animation", "genre": "16",
     "rootFolder": ARR_ROOT_FOLDERS["sonarr"][1]},
    {"label": "animation asiatique", "genre": "16", "language": "ja|zh|cn|ko",
     "rootFolder": ARR_ROOT_FOLDERS["sonarr"][1],
     "profile": SEERR_SONARR_ANIME_PROFILE},
]


class Skipped(Exception):
    """Prérequis absent (clé non renseignée, fichier non copié, conteneur non
    démarré...) : on le signale et on continue, sans faire échouer le script —
    exit 0 si rien d'autre n'a échoué. Réservé à ce qui est optionnel ou
    volontairement absent À CE STADE de l'installation. Une panne en cours de
    route (HTTP en erreur, service injoignable alors que son conteneur tourne)
    n'en est pas une : c'est une erreur, qui fait sortir le script en 1.

    Levé au milieu d'une boucle, il ne doit concerner que l'élément en cours :
    les fonctions qui itèrent le notent dans `skipped` et passent au suivant."""


def log(message):
    print(message, flush=True)


# --- fichiers .env -----------------------------------------------------------

def read_env(path):
    values = {}
    if not os.path.exists(path):
        return values
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values[key] = value
    return values


def fill_env(path, key, value):
    """Renseigne `key` seulement si elle est absente ou vide, en préservant
    commentaires et ordre du fichier (édition ligne par ligne, pas de
    réécriture depuis un dict) — ces fichiers sont écrits à la main et leurs
    commentaires expliquent chaque valeur."""
    lines = open(path).read().splitlines(keepends=True) if os.path.exists(path) else []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(f"{key}=") or stripped.startswith(f"# {key}="):
            current = stripped.split("=", 1)[1] if "=" in stripped else ""
            if current and not stripped.startswith("#"):
                return False
            lines[i] = f"{key}={value}\n"
            open(path, "w").writelines(lines)
            return True
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    lines.append(f"{key}={value}\n")
    open(path, "w").writelines(lines)
    return True


# --- HTTP via docker exec curl ----------------------------------------------

def request(container, url, method="GET", headers=(), body=None, allow_status=(),
            secret_header=None):
    """`secret_header` = (nom, valeur) d'un en-tête d'authentification. Il passe
    par STDIN et jamais par l'argv : la ligne de commande d'un `docker exec` est
    lisible dans `ps` par n'importe quel processus local, et /proc n'est pas
    monté avec hidepid ici. Le shell lit la valeur sur la première ligne, curl
    consomme le reste du flux pour le corps — un seul canal pour les deux, sans
    fichier temporaire. `headers` reste pour les en-têtes non secrets."""
    args = ["-s", "-w", "\n%{http_code}", "-X", method]
    for header in headers:
        args += ["-H", header]
    if body is not None:
        args += ["-H", "Content-Type: application/json", "--data-binary", "@-"]
    args.append(url)

    payload = json.dumps(body) if body is not None else ""
    if secret_header:
        name, value = secret_header
        quoted = " ".join(shlex.quote(a) for a in args)
        script = f'IFS= read -r s; exec curl -H {shlex.quote(name + ": ")}"$s" {quoted}'
        cmd = ["docker", "exec", "-i", container, "sh", "-c", script]
        payload = value + "\n" + payload
    else:
        cmd = ["docker", "exec"] + (["-i"] if body is not None else []) + \
              [container, "curl"] + args
    res = subprocess.run(cmd, input=payload if (secret_header or body is not None) else None,
                         capture_output=True, text=True, timeout=120)
    if res.returncode != 0:
        # Deux échecs très différents sous le même code non nul. Le démon
        # Docker qui refuse l'exec (conteneur absent ou arrêté) est un
        # prérequis manquant, comme une clé non renseignée : Skipped. Tout le
        # reste vient de curl lui-même, conteneur démarré — connexion refusée
        # (7), timeout (28), nom non résolu (6) : le service visé est en panne
        # ou mal câblé, et l'ancien « ignoré » faisait sortir le script en 0
        # sur un provisioning qui n'avait pas eu lieu.
        if "Error response from daemon" in res.stderr:
            raise Skipped(f"conteneur {container} absent ou arrêté")
        raise RuntimeError(f"{method} {url} : curl a échoué dans {container} "
                           f"(code {res.returncode} — service injoignable ?)")
    payload, _, status = res.stdout.rpartition("\n")
    status = status.strip()
    # curl -s sort 0 sur un 4xx/5xx : c'est le code HTTP qui fait foi (même
    # piège que dans apply-arr-overrides.py).
    if not (status.startswith("2") or status in allow_status):
        raise RuntimeError(f"{method} {url} -> HTTP {status} : {payload[:300]}")
    if not payload.strip():
        return None
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return payload


def arr_request(name, path, method="GET", body=None, api_key=None):
    spec = ARRS[name]
    url = f"{spec['url']}/api/{spec['api']}{path}"
    return request(spec["container"], url, method,
                   secret_header=("X-Api-Key", api_key), body=body)


# --- keys : 12a + 12j -------------------------------------------------------

def arr_api_key_from_disk(name, data_root):
    """La clé est générée au 1er démarrage et écrite dans config.xml — la lire
    là plutôt que dans l'UI est tout l'intérêt de l'étape."""
    path = os.path.join(data_root, ".arr", name, "config", "config.xml")
    if not os.path.exists(path):
        raise Skipped(f"{path} absent — {name} n'a jamais démarré ?")
    content = open(path).read()
    start = content.find("<ApiKey>")
    end = content.find("</ApiKey>")
    if start < 0 or end < 0:
        raise Skipped(f"pas de <ApiKey> dans {path}")
    return content[start + len("<ApiKey>"):end].strip()


def cross_seed_api_key():
    res = subprocess.run(
        ["docker", "compose", "--env-file", os.path.join(REPO_ROOT, ".env.shared"),
         "--env-file", ARR_ENV, "-f", os.path.join(REPO_ROOT, "arr", "docker-compose.yml"),
         "exec", "-T", "cross-seed", "cross-seed", "api-key"],
        capture_output=True, text=True, cwd=REPO_ROOT, timeout=120)
    if res.returncode != 0:
        raise Skipped("`cross-seed api-key` a échoué (service arrêté ?)")
    # La commande logue sa config avant la clé : ne garder que la dernière
    # ligne non vide, qui est la clé elle-même.
    lines = [l.strip() for l in res.stdout.splitlines() if l.strip()]
    if not lines:
        raise Skipped("`cross-seed api-key` n'a rien renvoyé")
    return lines[-1]


def jellyfin_auth(token):
    """En-tête d'authentification Jellyfin — même forme pour une clé API et pour
    un token de session obtenu par `jellyfin_token()`.

    Jellyfin 12.0.0 a retiré les deux autres formes que l'API acceptait
    historiquement : le paramètre d'URL `?api_key=` ET l'en-tête `X-Emby-Token`
    répondent tous les deux 401 depuis la 12 (vérifié le 2026-09-08 sur cette
    installation, juste après la mise à niveau), seul
    `Authorization: MediaBrowser Token="..."` passe. Un helper plutôt que la
    chaîne recopiée sur chaque appel : c'est une forme qui a déjà bougé une
    fois."""
    return ("Authorization", f'MediaBrowser Token="{token}"')


def jellyfin_token(admin_user, admin_password):
    """Jellyfin n'accepte pas la création d'une clé API par clé API : il faut un
    token de session obtenu avec les identifiants admin (d'où jellyfin/.env)."""
    auth = ('MediaBrowser Client="server-infra", Device="make", '
            'DeviceId="server-infra-provision", Version="1.0.0"')
    result = request(JELLYFIN_CONTAINER, f"{JELLYFIN_URL}/Users/AuthenticateByName", "POST",
                     secret_header=("Authorization", auth),
                     body={"Username": admin_user, "Pw": admin_password})
    token = (result or {}).get("AccessToken")
    if not token:
        raise Skipped("authentification Jellyfin refusée — vérifier jellyfin/.env")
    return token


def jellyfin_api_key(token):
    """Réutilise la clé déjà créée pour cette app si elle existe (idempotence),
    sinon en crée une. Jellyfin expose les clés en clair sur /Auth/Keys, ce qui
    permet de les relire après création — l'API ne renvoie rien à la création."""
    existing = request(JELLYFIN_CONTAINER, f"{JELLYFIN_URL}/Auth/Keys",
                       secret_header=jellyfin_auth(token))
    for item in (existing or {}).get("Items", []):
        if item.get("AppName") == JELLYFIN_KEY_APP:
            return item["AccessToken"], False
    request(JELLYFIN_CONTAINER,
            f"{JELLYFIN_URL}/Auth/Keys?App={JELLYFIN_KEY_APP.replace(' ', '%20')}",
            "POST", secret_header=jellyfin_auth(token))
    after = request(JELLYFIN_CONTAINER, f"{JELLYFIN_URL}/Auth/Keys",
                    secret_header=jellyfin_auth(token))
    for item in (after or {}).get("Items", []):
        if item.get("AppName") == JELLYFIN_KEY_APP:
            return item["AccessToken"], True
    raise RuntimeError("clé API Jellyfin créée mais introuvable à la relecture")


def command_keys(shared, done, skipped, errors):
    """Chaque clé est une étape à part (run_step) : un 401 sur /Auth/Keys de
    Jellyfin n'a pas à emporter les clés arr, ni surtout le rapport de ce qui a
    DÉJÀ été écrit dans arr/.env — l'ancienne version laissait l'exception
    remonter jusqu'à main(), qui sortait avant d'afficher les « fait: »."""
    data_root = shared["DATA_ROOT"]
    for name in ("prowlarr", "sonarr", "radarr"):
        var = ARRS[name]["key_var"]

        def arr_key(done, skipped, name=name, var=var):
            if fill_env(ARR_ENV, var, arr_api_key_from_disk(name, data_root)):
                done.append(f"{var} renseignée dans arr/.env")

        run_step(var, arr_key, done, skipped, errors)

    def cross_seed_key(done, skipped):
        if fill_env(ARR_ENV, "CROSSSEED_API_KEY", cross_seed_api_key()):
            done.append("CROSSSEED_API_KEY renseignée dans arr/.env")

    run_step("CROSSSEED_API_KEY", cross_seed_key, done, skipped, errors)

    def jellyfin_key(done, skipped):
        jellyfin_env = read_env(JELLYFIN_ENV)
        user = jellyfin_env.get("JELLYFIN_ADMIN_USER")
        password = jellyfin_env.get("JELLYFIN_ADMIN_PASSWORD")
        if not user or not password:
            raise Skipped("JELLYFIN_ADMIN_USER/PASSWORD absents de jellyfin/.env "
                          "(voir .env.example)")
        key, created = jellyfin_api_key(jellyfin_token(user, password))
        if created:
            done.append(f"clé API Jellyfin créée ({JELLYFIN_KEY_APP})")
        if fill_env(ARR_ENV, "JELLYFIN_API_KEY", key):
            done.append("JELLYFIN_API_KEY renseignée dans arr/.env")

    run_step("JELLYFIN_API_KEY", jellyfin_key, done, skipped, errors)


# --- services : 9c ----------------------------------------------------------

def provision_jellyfin_libraries(jellyfin_key, data_root, done, skipped):
    """Une clé API suffit ici (vérifié le 2026-08-05 en créant puis supprimant une
    bibliothèque jetable) : Jellyfin la traite comme une session élevée pour
    /Library/VirtualFolders. Pas besoin des identifiants admin, contrairement à
    la création d'une clé API elle-même — donc `make provision` ne dépend que de
    arr/.env."""
    existing = request(JELLYFIN_CONTAINER, f"{JELLYFIN_URL}/Library/VirtualFolders",
                       secret_header=jellyfin_auth(jellyfin_key)) or []
    by_name = {v["Name"]: v for v in existing}
    for library in JELLYFIN_LIBRARIES:
        current = by_name.get(library["name"])
        if current:
            if library["path"] not in current["Locations"]:
                skipped.append(f"bibliothèque Jellyfin {library['name']!r} existe mais ne "
                               f"contient pas {library['path']} — à vérifier à la main")
            continue
        # Jellyfin refuse une bibliothèque sur un chemin inexistant (400,
        # « The specified path does not exist »). Sur une installation neuve ces
        # dossiers n'étaient créés que PLUS LOIN dans ce même script, par les
        # root folders Sonarr/Radarr : vu le 2026-09-29 en rejouant
        # l'installation sur une VM. Même règle que provision_root_folders :
        # créer le dossier hôte d'abord (/library == ${DATA_ROOT}/library).
        os.makedirs(os.path.join(data_root, "library", library["path"][len("/library/"):]),
                    exist_ok=True)
        request(JELLYFIN_CONTAINER,
                f"{JELLYFIN_URL}/Library/VirtualFolders"
                f"?name={urllib.parse.quote(library['name'])}"
                f"&collectionType={library['collection_type']}&refreshLibrary=true",
                "POST", secret_header=jellyfin_auth(jellyfin_key),
                body={"LibraryOptions": {"PathInfos": [{"Path": library["path"]}],
                                          "EnableRealtimeMonitor": True,
                                          "LocalMetadataReaderOrder": JELLYFIN_METADATA_READER_ORDER}})
        done.append(f"bibliothèque Jellyfin {library['name']!r} créée ({library['path']})")


# --- services : 12d / 12e / 12f / 12g --------------------------------------

def field_value(obj, name):
    return next((f.get("value") for f in obj.get("fields", []) if f["name"] == name), None)


def provision_root_folders(name, api_key, data_root, done, skipped):
    existing = {r["path"] for r in arr_request(name, "/rootfolder", api_key=api_key)}
    for path in ARR_ROOT_FOLDERS[name]:
        if path in existing:
            continue
        # Sonarr/Radarr refusent un root folder inexistant : le dossier hôte
        # correspondant doit être créé d'abord (/data_root == ${DATA_ROOT}).
        host_path = os.path.join(data_root, path[len("/data_root/"):])
        os.makedirs(host_path, exist_ok=True)
        arr_request(name, "/rootfolder", "POST", {"path": path}, api_key)
        done.append(f"{name} : root folder {path} ajouté")


def provision_tags(name, api_key, done, skipped):
    existing = {t["label"] for t in arr_request(name, "/tag", api_key=api_key)}
    for label in ARR_TAGS:
        if label in existing:
            continue
        arr_request(name, "/tag", "POST", {"label": label}, api_key)
        done.append(f"{name} : tag {label} ajouté")


def migrate_transmission_client(name, api_key, client, done):
    """Repointe un client Transmission resté sur LEGACY_TRANSMISSION vers
    transmission-proxy. PUT du client entier : l'arr le revalide en s'y
    connectant, donc le relais doit déjà être joignable (arr recréés sur
    traefik-restricted). Renvoie le client tel qu'à jour."""
    if (field_value(client, "host"), field_value(client, "port")) != LEGACY_TRANSMISSION:
        return client
    for f in client["fields"]:
        if f["name"] == "host":
            f["value"] = TRANSMISSION_HOST
        elif f["name"] == "port":
            f["value"] = TRANSMISSION_PORT
    updated = arr_request(name, f"/downloadclient/{client['id']}", "PUT", client, api_key)
    done.append(f"{name} : client Transmission repointé sur "
                f"{TRANSMISSION_HOST}:{TRANSMISSION_PORT}")
    return updated if isinstance(updated, dict) and "id" in updated else client


def align_download_client(name, api_key, client, done):
    """Pose sur un client Transmission existant les champs de
    ARR_DOWNLOAD_CLIENT qui diffèrent (catégorie, dossier). Sans ça, un
    changement de ARR_DOWNLOAD_CLIENT ne valait que pour une installation
    neuve. Ne touche qu'aux champs listés."""
    wanted = ARR_DOWNLOAD_CLIENT[name]
    changes = {k: v for k, v in wanted.items() if field_value(client, k) != v}
    if not changes:
        return
    for f in client["fields"]:
        if f["name"] in changes:
            f["value"] = changes[f["name"]]
    arr_request(name, f"/downloadclient/{client['id']}", "PUT", client, api_key)
    done.append(f"{name} : client Transmission, "
                + ", ".join(f"{k}={v}" for k, v in changes.items()))


def provision_download_client(name, api_key, done, skipped):
    existing = arr_request(name, "/downloadclient", api_key=api_key)
    current = [c for c in existing if c["implementation"] == "Transmission"]
    for client in current:
        client = migrate_transmission_client(name, api_key, client, done)
        align_download_client(name, api_key, client, done)
    if current:
        return
    fields = {"host": TRANSMISSION_HOST, "port": TRANSMISSION_PORT, "useSsl": False,
              "urlBase": "/transmission/", "addPaused": False}
    fields.update(ARR_DOWNLOAD_CLIENT[name])
    arr_request(name, "/downloadclient", "POST", {
        "name": "Transmission", "implementation": "Transmission",
        "configContract": "TransmissionSettings", "protocol": "torrent",
        "enable": True, "priority": 1,
        "removeCompletedDownloads": True, "removeFailedDownloads": True,
        "tags": [],
        "fields": [{"name": k, "value": v} for k, v in fields.items()],
    }, api_key)
    done.append(f"{name} : client de téléchargement Transmission ajouté")


def provision_prowlarr_bd_category(arr_env, done, skipped):
    """Ajoute le mapping de catégorie `bd` au client Transmission de Prowlarr.

    Prowlarr a sa propre section Download Clients, indépendante de celle de
    Sonarr/Radarr : elle ne sert QUE ses recherches manuelles. C'est par là que
    passent les grabs de BD, aucun arr ne gérant ce contenu.

    Modifie le client existant au lieu d'en créer un — voir PROWLARR_BD_CATEGORY
    pour pourquoi un second client serait un piège. Idempotent : ne réécrit que
    si le mapping manque, et n'ajoute qu'une entrée à `categories` sans toucher
    au reste de la définition.
    """
    api_key = arr_env.get("PROWLARR_API_KEY")
    if not api_key:
        raise Skipped("PROWLARR_API_KEY absente de arr/.env — `make api-keys` d'abord")

    clients = arr_request("prowlarr", "/downloadclient", api_key=api_key)
    client = next((c for c in clients if c["implementation"] == "Transmission"), None)
    if client is None:
        raise Skipped("aucun client Transmission dans Prowlarr — à créer d'abord")
    client = migrate_transmission_client("prowlarr", api_key, client, done)

    categories = client.get("categories") or []
    if any(c.get("clientCategory") == PROWLARR_BD_CATEGORY["clientCategory"] for c in categories):
        return

    client["categories"] = categories + [dict(PROWLARR_BD_CATEGORY)]
    arr_request("prowlarr", f"/downloadclient/{client['id']}", "PUT", client, api_key)
    done.append("prowlarr : catégorie de téléchargement 'bd' mappée "
                f"sur {PROWLARR_BD_CATEGORY['categories']} (-> completed/bd)")


def provision_remote_path_mapping(name, api_key, done, skipped):
    existing = arr_request(name, "/remotepathmapping", api_key=api_key)
    wanted = ARR_REMOTE_PATH_MAPPING
    # Comparaison sur les trois champs et pas seulement sur le host : deux
    # mappings peuvent coexister pour le même client (dossiers différents), et
    # on ne veut recréer que CELUI-ci s'il manque.
    if any(m.get("host") == wanted["host"]
           and m.get("remotePath") == wanted["remotePath"]
           and m.get("localPath") == wanted["localPath"] for m in existing):
        return
    # Le mapping se rattache au client par son `host` : celui de l'ancienne
    # cible est repointé plutôt que doublé (voir migrate_transmission_client).
    legacy = next((m for m in existing if m.get("host") == LEGACY_TRANSMISSION[0]
                   and m.get("remotePath") == wanted["remotePath"]
                   and m.get("localPath") == wanted["localPath"]), None)
    if legacy:
        legacy["host"] = wanted["host"]
        arr_request(name, f"/remotepathmapping/{legacy['id']}", "PUT", legacy, api_key)
        done.append(f"{name} : remote path mapping repointé sur {wanted['host']}")
        return
    arr_request(name, "/remotepathmapping", "POST", dict(wanted), api_key)
    done.append(f"{name} : remote path mapping {wanted['remotePath']} -> {wanted['localPath']} ajouté")


def migrate_script_path(name, api_key, existing, path, done):
    """Repointe sur `path` une Connection Custom Script restée sur l'ancien
    chemin (voir LEGACY_SCRIPT_PATHS). Renvoie True si une connexion existe
    désormais sur `path`, migrée ou non."""
    legacy = LEGACY_SCRIPT_PATHS[path]
    migrated = False
    for n in existing:
        if n["implementation"] == "CustomScript" and field_value(n, "path") == legacy:
            for f in n["fields"]:
                if f["name"] == "path":
                    f["value"] = path
            arr_request(name, f"/notification/{n['id']}", "PUT", n, api_key)
            done.append(f"{name} : Connection {n['name']} repointée {legacy} -> {path}")
            migrated = True
    return migrated


def provision_cross_seed_script(name, api_key, done, skipped):
    existing = arr_request(name, "/notification", api_key=api_key)
    if migrate_script_path(name, api_key, existing, CROSS_SEED_SCRIPT, done):
        return
    if any(n["implementation"] == "CustomScript"
           and field_value(n, "path") == CROSS_SEED_SCRIPT for n in existing):
        return
    arr_request(name, "/notification", "POST", {
        "name": "cross-seed", "implementation": "CustomScript",
        "configContract": "CustomScriptSettings",
        "onGrab": False, "onDownload": True, "onUpgrade": True,
        "includeHealthWarnings": False, "tags": [],
        "fields": [{"name": "path", "value": CROSS_SEED_SCRIPT},
                   {"name": "arguments", "value": ""}],
    }, api_key)
    done.append(f"{name} : Connection cross-seed (Custom Script) ajoutée")


def provision_finale_script(name, api_key, done, skipped):
    """Connection Custom Script qui marque les fins de saison/série dans les
    .nfo (arr/scripts/mark-finale.sh).

    onRename en plus de onDownload/onUpgrade : un renommage réécrit le .nfo
    sans qu'aucun import n'ait lieu, le marqueur sauterait sinon jusqu'au
    passage du cron. Aucun déclencheur n'existe en revanche pour un rescan
    manuel ni pour un finaleType révisé côté TVDB — c'est précisément ce que
    rattrape `make mark-finales`.
    """
    existing = arr_request(name, "/notification", api_key=api_key)
    if migrate_script_path(name, api_key, existing, FINALE_SCRIPT, done):
        return
    if any(n["implementation"] == "CustomScript"
           and field_value(n, "path") == FINALE_SCRIPT for n in existing):
        return
    arr_request(name, "/notification", "POST", {
        "name": "mark-finale", "implementation": "CustomScript",
        "configContract": "CustomScriptSettings",
        "onGrab": False, "onDownload": True, "onUpgrade": True, "onRename": True,
        "includeHealthWarnings": False, "tags": [],
        "fields": [{"name": "path", "value": FINALE_SCRIPT},
                   {"name": "arguments", "value": ""}],
    }, api_key)
    done.append(f"{name} : Connection mark-finale (Custom Script) ajoutée")


def provision_prowlarr_indexers(arr_env, done, skipped):
    """Crée les indexeurs décrits par arr/profiles/prowlarr-indexers.json.

    Ils ne vivaient que dans la base Prowlarr : sur une installation neuve,
    Prowlarr démarrait vide, les deux applications se synchronisaient sans rien
    pousser, Sonarr/Radarr n'avaient aucun indexeur et cross-seed interrogeait
    des ids inexistants — sans une seule erreur bloquante. Même signature que le
    bug Torznab de 2026-07-28, resté silencieux quatre jours.

    Le fichier est gitignoré (il nomme les trackers, cf. son .example) mais
    sauvegardé par scripts/backup.sh. Créé-si-absent comme le reste de ce
    script : un indexeur est un objet que l'utilisateur ajuste ensuite dans
    l'UI, on ne le ramène pas de force à un état théorique.

    Le corps est bâti sur /api/v1/indexer/schema plutôt que sur un dump : les
    ids sont propres à l'instance, et tout champ non listé garde le défaut de la
    définition Cardigann — donc suit les mises à jour amont au lieu d'être figé.
    """
    prowlarr_key = arr_env.get("PROWLARR_API_KEY")
    if not prowlarr_key:
        raise Skipped("PROWLARR_API_KEY absente de arr/.env — `make api-keys` d'abord")
    if not os.path.exists(PROWLARR_INDEXERS):
        raise Skipped(f"{os.path.relpath(PROWLARR_INDEXERS, REPO_ROOT)} absent "
                      "— copier le .example à côté et l'adapter")
    with open(PROWLARR_INDEXERS, encoding="utf-8") as f:
        wanted = json.load(f).get("indexers", [])
    if not wanted:
        raise Skipped("aucun indexeur déclaré dans prowlarr-indexers.json")

    existing = {i["name"] for i in arr_request("prowlarr", "/indexer", api_key=prowlarr_key)}
    to_create = [spec for spec in wanted if spec["name"] not in existing]
    if not to_create:
        return
    # Chargé une fois, et seulement si on crée vraiment (621 définitions). Son
    # échec emporte toute l'étape : sans schéma aucun indexeur n'est créable.
    schema, app_profile_id = prowlarr_indexer_schema(prowlarr_key)
    # Un indexeur par tour, indépendant des autres : le secret de A absent ne
    # doit pas empêcher de créer B et C (l'ancien `raise Skipped` sortait de la
    # boucle sans même les nommer). Les erreurs sont rendues ensemble à la fin,
    # après que tous les indexeurs créables l'ont été.
    failures = []
    for spec in to_create:
        try:
            create_prowlarr_indexer(spec, arr_env, prowlarr_key, schema, app_profile_id)
        except Skipped as e:
            skipped.append(f"indexeur {spec['name']} : {e}")
            continue
        except Exception as e:
            failures.append(f"{spec['name']} : {e}")
            continue
        done.append(f"prowlarr : indexeur {spec['name']} ajouté")
    if failures:
        raise RuntimeError(" ; ".join(failures))


def prowlarr_indexer_schema(prowlarr_key):
    """Renvoie ({definitionName: squelette}, id de l'app profile « Standard »)."""
    schema = {s["definitionName"]: s
              for s in arr_request("prowlarr", "/indexer/schema", api_key=prowlarr_key)}
    # Le schéma renvoie appProfileId=0 (placeholder) : Prowlarr refuse
    # ("'App Profile Id' must be greater than '0'") tant qu'on ne pointe
    # pas sur un app profile réel. "Standard" est celui créé par défaut
    # à l'installation de Prowlarr, résolu par nom comme le reste de ce
    # script (l'id n'est pas garanti stable d'une instance à l'autre).
    profiles = {p["name"]: p["id"]
                for p in arr_request("prowlarr", "/appprofile", api_key=prowlarr_key)}
    app_profile_id = profiles.get("Standard")
    if app_profile_id is None:
        raise RuntimeError("app profile 'Standard' introuvable dans Prowlarr "
                           f"(profils existants : {sorted(profiles)})")
    return schema, app_profile_id


def create_prowlarr_indexer(spec, arr_env, prowlarr_key, schema, app_profile_id):
    """Crée UN indexeur de prowlarr-indexers.json à partir de son squelette."""
    base = schema.get(spec["definitionName"])
    if base is None:
        raise RuntimeError(f"définition Cardigann {spec['definitionName']!r} inconnue de "
                           "Prowlarr — vérifier definitionName dans prowlarr-indexers.json")
    body = dict(base)
    body.update({"name": spec["name"], "enable": True,
                 "priority": spec.get("priority", 25), "tags": [],
                 "appProfileId": app_profile_id})
    body["fields"] = [dict(f) for f in base.get("fields", [])]

    values = dict(spec.get("fields", {}))
    if spec.get("baseUrl"):
        values["baseUrl"] = spec["baseUrl"]
    for field, var in spec.get("secrets", {}).items():
        secret = arr_env.get(var)
        if not secret:
            # Sans le secret l'indexeur serait créé mais ne répondrait à
            # aucune recherche : mieux vaut ne pas le créer du tout et le
            # dire, plutôt que de laisser un objet inerte dans Prowlarr.
            raise Skipped(f"{var} absente de arr/.env")
        values[field] = secret
    for field in body["fields"]:
        if field["name"] in values:
            field["value"] = values.pop(field["name"])
    if values:
        raise RuntimeError(f"champ(s) {sorted(values)} absent(s) du schéma "
                           f"de {spec['definitionName']!r}")

    arr_request("prowlarr", "/indexer", "POST", body, prowlarr_key)


def provision_prowlarr_apps(arr_env, done, skipped):
    prowlarr_key = arr_env.get("PROWLARR_API_KEY")
    existing = arr_request("prowlarr", "/applications", api_key=prowlarr_key)
    have = {a["implementation"] for a in existing}
    # syncCategories : les catégories Newznab/Torznab que Prowlarr synchronise
    # vers chaque app. Reprises des valeurs par défaut de Prowlarr pour chaque
    # implémentation (films 2xxx, séries 5xxx, anime 5070 à part côté Sonarr).
    apps = {
        "Radarr": {"contract": "RadarrSettings", "target": "radarr",
                   "fields": {"syncCategories": [2000, 2010, 2020, 2030, 2040, 2045,
                                                  2050, 2060, 2070, 2080, 2090]}},
        "Sonarr": {"contract": "SonarrSettings", "target": "sonarr",
                   "fields": {"syncCategories": [5000, 5010, 5020, 5030, 5040, 5045,
                                                  5050, 5090],
                               "animeSyncCategories": [5070],
                               "syncAnimeStandardFormatSearch": True}},
    }
    for implementation, spec in apps.items():
        if implementation in have:
            continue
        target_key = arr_env.get(ARRS[spec["target"]]["key_var"])
        if not target_key:
            skipped.append(f"app Prowlarr {implementation} : "
                           f"{ARRS[spec['target']]['key_var']} absente de arr/.env")
            continue
        fields = {"prowlarrUrl": PROWLARR_INTERNAL_URL,
                   "baseUrl": ARRS[spec["target"]]["service_url"],
                   "apiKey": target_key}
        fields.update(spec["fields"])
        arr_request("prowlarr", "/applications", "POST", {
            "name": implementation, "implementation": implementation,
            "configContract": spec["contract"], "syncLevel": "fullSync",
            "enable": True, "tags": [],
            "fields": [{"name": k, "value": v} for k, v in fields.items()],
        }, prowlarr_key)
        done.append(f"Prowlarr : application {implementation} connectée")


# --- services : 14c / 14d --------------------------------------------------

def seerr_request(path, method="GET", body=None, api_key=None, allow_status=()):
    return request(PROXY_CONTAINER, f"{SEERR_URL}/api/v1{path}", method,
                   secret_header=("X-Api-Key", api_key), body=body,
                   allow_status=allow_status)


def seerr_settings_path(data_root):
    return os.path.join(data_root, ".seerr", "config", "settings.json")


def arr_profile_id(name, api_key, profile_name):
    profiles = arr_request(name, "/qualityprofile", api_key=api_key)
    match = next((p for p in profiles if p["name"] == profile_name), None)
    if match is None:
        raise Skipped(f"profil {profile_name!r} absent de {name} — "
                      "`make arr-overrides` d'abord")
    return match["id"]


def provision_seerr_overrides(seerr_key, arr_env, done, skipped):
    """Crée les règles de remplacement absentes. Reconnues à leurs conditions
    (genre, langue) : une règle dont le dossier ou le profil a été changé à la
    main n'est ni réécrite ni doublée."""
    server = next((s for s in seerr_request("/settings/sonarr", api_key=seerr_key) or []
                   if s.get("hostname") == "sonarr"), None)
    if server is None:
        raise Skipped("Sonarr pas encore connecté à Seerr")

    def conditions(rule):
        return tuple(rule.get(key) or "" for key in ("users", "genre", "language", "keywords"))

    existing = {conditions(rule)
                for rule in seerr_request("/overrideRule", api_key=seerr_key) or []
                if rule.get("sonarrServiceId") == server["id"]}
    for rule in SEERR_SONARR_OVERRIDES:
        if conditions(rule) in existing:
            continue
        payload = {key: rule[key] for key in ("genre", "language", "rootFolder") if key in rule}
        payload["sonarrServiceId"] = server["id"]
        if "profile" in rule:
            payload["profileId"] = arr_profile_id("sonarr", arr_env.get("SONARR_API_KEY"),
                                                  rule["profile"])
        seerr_request("/overrideRule", "POST", payload, seerr_key)
        done.append(f"Seerr : règle « {rule['label']} » -> {rule['rootFolder']}")


def provision_seerr(shared, arr_env, done, skipped):
    settings_file = seerr_settings_path(shared["DATA_ROOT"])
    if not os.path.exists(settings_file):
        raise Skipped("settings.json de Seerr absent — `make up STACK=seerr` d'abord")
    settings = json.load(open(settings_file))
    seerr_key = settings.get("main", {}).get("apiKey")
    if not seerr_key:
        raise Skipped("pas de main.apiKey dans le settings.json de Seerr")

    jellyfin_env = read_env(JELLYFIN_ENV)
    admin_user = jellyfin_env.get("JELLYFIN_ADMIN_USER")
    admin_password = jellyfin_env.get("JELLYFIN_ADMIN_PASSWORD")
    jellyfin_key = arr_env.get("JELLYFIN_API_KEY")
    initialized = bool(settings.get("public", {}).get("initialized"))
    changed = False
    failures = []

    # Les identifiants admin ne servent qu'à créer le compte propriétaire, donc
    # seulement sur une instance jamais initialisée : ne pas les exiger sinon,
    # sous peine de bloquer les vérifications additives ci-dessous sur une
    # installation en service.
    if not initialized and not (admin_user and admin_password):
        raise Skipped("JELLYFIN_ADMIN_USER/PASSWORD absents de jellyfin/.env — "
                      "nécessaires pour créer le compte propriétaire")
    if not jellyfin_key:
        raise Skipped("JELLYFIN_API_KEY absente de arr/.env — `make api-keys` d'abord")

    # `public.initialized` peut rester à `false` même après une installation
    # complète si le compte propriétaire a été créé depuis l'assistant web de
    # Seerr plutôt que par ce script (constaté le 2026-08-27) : le POST
    # /auth/jellyfin ci-dessous répond alors 500 "Jellyfin hostname already
    # configured" plutôt que de créer un doublon. `jellyfin.apiKey` déjà posé
    # est le même signal que la garde additive juste en dessous — plus fiable
    # ici que le flag `initialized`.
    if not initialized and not settings.get("jellyfin", {}).get("apiKey"):
        # Le compte propriétaire de Seerr est créé depuis un compte Jellyfin
        # existant : c'est ce POST qui l'importe, et il n'exige pas d'être
        # authentifié tant que l'instance n'est pas initialisée.
        seerr_request("/auth/jellyfin", "POST", {
            "username": admin_user, "password": admin_password,
            "hostname": "jellyfin", "port": 8096, "useSsl": False, "urlBase": "",
            "email": f"{admin_user}@localhost", "serverType": 2,
        }, seerr_key)
        done.append("Seerr : compte propriétaire créé depuis le compte Jellyfin")
        changed = True

    # Strictement additif : une connexion Jellyfin déjà configurée n'est pas
    # réécrite. Sans cette garde, relancer le script sur une installation en
    # service remplacerait son adresse (souvent l'URL publique, réglée à la main
    # dans l'assistant) par le nom de service interne — un changement non
    # demandé sur une config qui marche.
    if not settings.get("jellyfin", {}).get("apiKey"):
        # externalHostname n'est PAS décoratif : les liens « Lire sur Jellyfin »
        # sont construits dans server/entity/Media.ts, qui retombe sur
        # getHostname() — donc sur ip/port/useSsl, l'adresse *interne* — quand il
        # est vide. Sans lui, tous les liens montrés aux utilisateurs seraient
        # http://jellyfin:8096/..., injoignables depuis un navigateur. Pas de
        # slash final : Media.ts concatène `${jellyfinHost}/web/...`.
        payload = {
            "ip": "jellyfin", "port": 8096, "useSsl": False, "urlBase": "",
            "apiKey": jellyfin_key,
        }
        domain = shared.get("DOMAIN")
        if domain:
            payload["externalHostname"] = f"https://jellyfin.{domain}"
        else:
            skipped.append("Seerr : DOMAIN absent de .env.shared — liens "
                           "« Lire sur Jellyfin » laissés sur l'adresse interne")
        seerr_request("/settings/jellyfin", "POST", payload, seerr_key)
        done.append("Seerr : connexion Jellyfin configurée")
        changed = True

    if not settings.get("jellyfin", {}).get("libraries"):
        # POST …/library/sync force Seerr à réinterroger Jellyfin plutôt que de
        # rendre son cache : sur une installation neuve il n'a encore jamais vu
        # les bibliothèques créées juste avant. Seerr 3.x a remplacé l'ancien
        # `GET …/library?sync=true` (et `?enable=`) de Jellyseerr par cette route
        # et un PUT par bibliothèque : l'ancienne forme répondait 400 « Unknown
        # query parameter 'sync' » — vu le 2026-09-29 en rejouant l'installation
        # sur une VM neuve, invisible en prod où Seerr était déjà configuré.
        libraries = seerr_request("/settings/jellyfin/library/sync", "POST", {},
                                   api_key=seerr_key) or []
        wanted = {library["name"] for library in JELLYFIN_LIBRARIES}
        enable = [library["id"] for library in libraries if library["name"] in wanted]
        if not enable:
            skipped.append("Seerr : aucune des bibliothèques attendues n'est visible côté "
                           "Jellyfin — bibliothèques créées ?")
        else:
            for library_id in enable:
                seerr_request(f"/settings/jellyfin/library/{library_id}", "PUT",
                              {"enabled": True}, api_key=seerr_key)
            done.append(f"Seerr : {len(enable)} bibliothèque(s) Jellyfin activée(s)")
            changed = True

    # minimumAvailability "inCinemas" et pas "released" : TMDb renseigne mal la
    # sortie numérique des films français, Radarr attendait la sortie physique
    # alors que la WEB circulait déjà. Les CAM/TS sont rejetés par le profil.
    for name, payload in (
        ("radarr", {
            "name": "radarr", "hostname": "radarr", "port": 7878,
            "apiKey": arr_env.get("RADARR_API_KEY"), "useSsl": False, "baseUrl": "",
            "activeProfileName": SEERR_RADARR_PROFILE,
            "activeDirectory": ARR_ROOT_FOLDERS["radarr"][0],
            "is4k": False, "minimumAvailability": "inCinemas", "tags": [],
            "isDefault": True, "syncEnabled": True, "preventSearch": False,
            "tagRequests": False,
        }),
        ("sonarr", {
            "name": "sonarr", "hostname": "sonarr", "port": 8989,
            "apiKey": arr_env.get("SONARR_API_KEY"), "useSsl": False, "baseUrl": "",
            "activeProfileName": SEERR_SONARR_PROFILE,
            "activeDirectory": ARR_ROOT_FOLDERS["sonarr"][0],
            "activeAnimeProfileName": SEERR_SONARR_ANIME_PROFILE,
            "activeAnimeDirectory": ARR_ROOT_FOLDERS["sonarr"][1],
            "animeSeriesType": "anime", "enableSeasonFolders": True,
            "is4k": False, "isDefault": True, "syncEnabled": True,
            "preventSearch": False, "tagRequests": False, "monitorNewItems": "all",
            "tags": [], "animeTags": [],
        }),
    ):
        # Radarr et Sonarr indépendants : un profil Radarr absent (Skipped levé
        # par arr_profile_id) sortait de la boucle, et Sonarr n'était alors
        # jamais connecté ni l'installation marquée terminée — sans le dire,
        # exit 0. Chaque serveur est désormais traité, l'échec d'un seul noté.
        try:
            existing = seerr_request(f"/settings/{name}", api_key=seerr_key) or []
            if any(server.get("hostname") == payload["hostname"] for server in existing):
                continue
            key_var = ARRS[name]["key_var"]
            if not payload["apiKey"]:
                skipped.append(f"Seerr : {key_var} absente de arr/.env")
                continue
            payload["activeProfileId"] = arr_profile_id(name, payload["apiKey"],
                                                        payload["activeProfileName"])
            if name == "sonarr":
                payload["activeAnimeProfileId"] = arr_profile_id(
                    name, payload["apiKey"], payload["activeAnimeProfileName"])
            seerr_request(f"/settings/{name}", "POST", payload, seerr_key)
        except Skipped as e:
            skipped.append(f"Seerr : {name} : {e}")
            continue
        except Exception as e:
            failures.append(f"{name} : {e}")
            continue
        done.append(f"Seerr : {name} connecté ({payload['activeProfileName']})")
        changed = True

    # Anime en TVDB, séries en TMDB (2026-10-05) : TMDB range les cours d'un
    # anime dans une seule saison (Frieren, Apothicaire, Ranma ½ 2024) là où
    # TVDB les sépare, et Seerr transmet ses numéros de saison tels quels à
    # Sonarr, qui suit TVDB — demander « la saison » TMDB faisait suivre la S1
    # TVDB. Le PUT teste TVDB et répond 500 si le test échoue. Additif comme le
    # reste : écrit seulement par-dessus le défaut de Seerr (tout en TMDB),
    # jamais par-dessus un choix fait à la main.
    try:
        current = seerr_request("/settings/metadatas", api_key=seerr_key) or {}
        if current == {"tv": "tmdb", "anime": "tmdb"}:
            seerr_request("/settings/metadatas", "PUT", SEERR_METADATA, seerr_key)
            done.append("Seerr : métadonnées anime sur TVDB, séries sur TMDB")
        elif current != SEERR_METADATA:
            skipped.append(f"Seerr : métadonnées réglées à la main ({current}), "
                           f"laissées telles quelles (attendu {SEERR_METADATA})")
    except Exception as e:
        failures.append(f"métadonnées : {e}")

    try:
        provision_seerr_overrides(seerr_key, arr_env, done, skipped)
    except Skipped as e:
        skipped.append(f"Seerr : règles de remplacement : {e}")
    except Exception as e:
        failures.append(f"règles de remplacement : {e}")

    if not initialized:
        seerr_request("/settings/initialize", "POST", {}, seerr_key)
        done.append("Seerr : installation marquée comme terminée")

    # 14d — sans ce scan, Seerr ignore ce qui est déjà téléchargé et le propose
    # à tort en requête ; son cron interne ne passerait que bien plus tard. Ne
    # se déclenche que si quelque chose a été configuré ci-dessus : relancer le
    # script sur une installation en service n'a pas à relancer un scan complet.
    if changed:
        seerr_request("/settings/jobs/jellyfin-full-scan/run", "POST", api_key=seerr_key)
        done.append("Seerr : job « Jellyfin Full Library Scan » lancé")
    if failures:
        raise RuntimeError(" ; ".join(failures))


# --- points d'entrée -------------------------------------------------------

def run_step(label, function, done, skipped, errors, *args):
    """Best-effort par objet, comme apply-arr-overrides.py l'est par domaine : un
    échec isolé ne doit pas emporter le reste du provisioning. Le cas concret qui
    l'a imposé (repéré en testant contre un Sonarr jetable) : Sonarr VALIDE le
    client de téléchargement en s'y connectant au moment du POST, donc un
    `vpn/transmission-vpn` arrêté fait échouer cet objet-là — sans cette
    isolation, root folders, Connections, apps Prowlarr et Seerr sautaient avec
    lui."""
    try:
        function(*args, done, skipped)
    except Skipped as e:
        skipped.append(f"{label} : {e}")
    except Exception as e:
        errors.append(f"{label} : {e}")


def command_services(shared, done, skipped, errors):
    arr_env = read_env(ARR_ENV)

    def jellyfin_libraries(done, skipped):
        jellyfin_key = arr_env.get("JELLYFIN_API_KEY")
        if not jellyfin_key:
            raise Skipped("JELLYFIN_API_KEY absente de arr/.env — `make api-keys` d'abord")
        provision_jellyfin_libraries(jellyfin_key, shared["DATA_ROOT"], done, skipped)

    run_step("bibliothèques Jellyfin", jellyfin_libraries, done, skipped, errors)

    for name in ("sonarr", "radarr"):
        api_key = arr_env.get(ARRS[name]["key_var"])
        if not api_key:
            skipped.append(f"{name} : {ARRS[name]['key_var']} absente de arr/.env "
                           "— `make api-keys` d'abord")
            continue
        run_step(f"{name} root folders", provision_root_folders, done, skipped, errors,
                 name, api_key, shared["DATA_ROOT"])
        run_step(f"{name} tags", provision_tags, done, skipped, errors, name, api_key)
        run_step(f"{name} client de téléchargement", provision_download_client,
                 done, skipped, errors, name, api_key)
        run_step(f"{name} remote path mapping", provision_remote_path_mapping,
                 done, skipped, errors, name, api_key)
        run_step(f"{name} Connection cross-seed", provision_cross_seed_script,
                 done, skipped, errors, name, api_key)
        if name == "sonarr":
            run_step(f"{name} Connection mark-finale", provision_finale_script,
                     done, skipped, errors, name, api_key)

    def prowlarr_apps(done, skipped):
        if not arr_env.get("PROWLARR_API_KEY"):
            raise Skipped("PROWLARR_API_KEY absente de arr/.env — `make api-keys` d'abord")
        provision_prowlarr_apps(arr_env, done, skipped)

    # Indexeurs AVANT les applications : une application déclenche un sync vers
    # Sonarr/Radarr dès sa création, autant qu'elle ait quelque chose à pousser.
    run_step("indexeurs Prowlarr", provision_prowlarr_indexers, done, skipped, errors, arr_env)
    run_step("catégorie BD Prowlarr", provision_prowlarr_bd_category,
             done, skipped, errors, arr_env)
    run_step("applications Prowlarr", prowlarr_apps, done, skipped, errors)
    run_step("Seerr", provision_seerr, done, skipped, errors, shared, arr_env)


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command not in ("keys", "services"):
        print("usage: provision.py {keys|services}", file=sys.stderr)
        return 2
    shared = read_env(os.path.join(REPO_ROOT, ".env.shared"))
    if not shared.get("DATA_ROOT"):
        print("DATA_ROOT absent de .env.shared", file=sys.stderr)
        return 1

    done, skipped, errors = [], [], []
    try:
        if command == "keys":
            command_keys(shared, done, skipped, errors)
        else:
            command_services(shared, done, skipped, errors)
    except Exception as e:
        # Filet : chaque étape est déjà isolée par run_step, mais une exception
        # qui passerait quand même ne doit pas faire sortir avant le rapport —
        # des clés peuvent déjà avoir été écrites dans arr/.env.
        errors.append(str(e))
    # Code de sortie : 1 dès qu'une étape a ÉCHOUÉ ; des « ignoré: » seuls
    # laissent 0 (prérequis optionnels ou pas encore en place, voir Skipped).
    for line in done:
        log(f"fait: {line}")
    if not done and not errors:
        log("déjà provisionné, rien à faire")
    for line in skipped:
        log(f"ignoré: {line}")
    for line in errors:
        print(f"erreur: {line}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
