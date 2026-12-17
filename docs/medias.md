[← Accueil](../README.md) · **Médias**

# 🎬 Médias : Jellyfin, Seerr et Kodi

Ce qui se passe une fois un fichier importé dans `library/` : comment il
devient visible, bien identifié, et demandable par quelqu'un qui n'ouvrira
jamais Sonarr.

```mermaid
flowchart LR
    subgraph arr["arr/"]
        Sonarr
        Radarr
    end
    Lib[("library/<br>+ .nfo")]
    Jellyfin["🎬 Jellyfin<br>jellyfin.DOMAIN"]
    Seerr["🔎 Seerr<br>seerr.DOMAIN"]
    Kodi["📺 Kodi<br>(poste salon)"]
    Users(("👥"))

    Sonarr & Radarr -->|"import + .nfo"| Lib
    Sonarr & Radarr -.->|"rafraîchissement ciblé<br>jellyfin.DOMAIN:8443 via Traefik"| Jellyfin
    Lib -->|"/library (lecture seule)"| Jellyfin
    Jellyfin -->|"jellyfin-kodi (sync)"| Kodi
    Users -->|"demande"| Seerr
    Seerr -->|"seerr-arr"| Sonarr & Radarr
    Seerr -->|"scan des bibliothèques<br>jellyfin:8096"| Jellyfin
```

## Jellyfin

Serveur multimédia, public sur `jellyfin.<DOMAIN>` (avec `rate-limit`).

| Élément | Comment |
|---|---|
| Bibliothèques **Films / Séries / Animés** | créées par `make provision` sur `/library/{film,series,anime}` (montage `:ro` de `${DATA_ROOT}/library`) |
| Bibliothèques personnelles (musique, photos, téléchargements bruts…) | `jellyfin/docker-compose.override.yml`, propre à la machine |
| Anciens téléchargements (`/media/*` = `completed/*`) | antérieurs au projet, ajoutés aux bibliothèques à la main. **Un chemin vide se retire de sa bibliothèque** (voir les pièges) |
| Transcodage matériel | `/dev/dri/renderD128` + groupe `render` ; **VAAPI s'active à la main** (Tableau de bord → Lecture) |
| Tonemapping HDR → SDR | **à activer à la main** (même page, « Activer le tone mapping », réglages par défaut ; activé le 2026-10-18). GPU AMD : passe par Vulkan/libplacebo. Sans lui, un HDR transcodé vers un écran SDR sort délavé, un Dolby Vision profil 5 violet/vert. Sans effet sur le SDR ni sur la lecture directe |
| Plugins | à installer à la main ; `Kodi Sync Queue` est requis pour que Kodi voie les suppressions |
| Compte admin | assistant de 1re connexion, puis identifiants recopiés dans `jellyfin/.env` (voir [installation](installation.md#9-jellyfin)) |

### Des titres bien identifiés : les `.nfo`

La connexion arr → Jellyfin ne transmet **qu'un dossier à rescanner**, aucun
identifiant. Sans aide, Jellyfin devine chaque titre par une recherche TMDB
sur « nom du dossier + année », et se trompe sur les homonymes (*Dead Man*
pris pour *Dead Man Walking*, *One Piece* pour la série live-action).

Sonarr et Radarr écrivent donc un `.nfo` à côté de chaque fichier (metadata
writer « Kodi (XBMC) / Emby », sans images). Il porte les identifiants
IMDb/TMDB/TVDB, et Jellyfin le lit **en premier** : l'identification devient
déterministe.

| Conséquence | Détail |
|---|---|
| ✅ Films en français | `movieMetadataLanguage: French` côté Radarr |
| ⚠️ Séries en anglais / VO (titres **et résumés**) | Sonarr n'a aucun réglage de langue des métadonnées. **Écart accepté** (résumés FR via TMDB écartés le 2026-11-05 : trop complexe). |
| ✅ Suppression depuis Kodi fiable | l'addon clearr envoie les identifiants vus par Jellyfin ; un ID faux rendait le titre insupprimable |
| ✅ Tag `pour-les-enfants` | posé depuis Seerr, il ressort dans le `.nfo`, puis dans Jellyfin, puis dans Kodi, où il sert de filtre (un seul compte, filtrage par tags) |

**Renommage à l'import** : activé sur les deux arr, parce que Jellyfin déduit
la saison du `SxxExx` du **nom de fichier**, qui prime sur le dossier
`Season NN` (un `S01E1172` d'anime atterrissait en saison 1). Le réglage ne
vaut que pour les imports à venir : **ne pas lancer de renommage
rétroactif**. Jellyfin identifie les épisodes par leur chemin, et on perdrait
les « vu » et les positions de reprise.

### Délai d'apparition

```
import par Sonarr/Radarr                 0 s
  → Jellyfin rafraîchit le dossier       +60 s   (LibraryMonitorDelay)
  → Kodi Sync Queue enregistre           +5 s
  → jellyfin-kodi met Kodi à jour        +25 s
```

Les déclencheurs arr → Jellyfin (import, upgrade, renommage, **suppression**)
garantissent que le bon dossier est signalé. Ils **ne raccourcissent pas** les
60 s, qui s'appliquent aussi aux notifications. Ce délai n'a pas été réduit
volontairement : il évite de scanner un fichier encore en cours d'écriture.

## Seerr

Interface de recherche et de demande pour les non-techniciens : une affiche,
un bouton « Demander », et Seerr pilote Sonarr/Radarr en coulisses. Public
sur `seerr.<DOMAIN>`, avec sa propre authentification (comptes Jellyfin).
C'est le successeur de Jellyseerr/Overseerr, fusionnés et dépréciés.

- **« Disponible » vient des bibliothèques Jellyfin**, pas de Sonarr/Radarr.
  Sans bibliothèque Jellyfin sur `library/`, tout paraît absent et Seerr
  propose de redemander l'existant.
- Seerr joint **`sonarr:8989`/`radarr:7878`** par le réseau dédié `seerr-arr`
  (rien d'autre dessus) et **`jellyfin:8096`** en direct. Il ne passe jamais par le domaine public :
  le `rate-limit` de Traefik lui renvoyait des `429` pendant sa synchro
  nocturne, et un 429 y est indiscernable d'un titre supprimé.
- `externalHostname` porte l'URL publique de Jellyfin (sans `/` final). Sans
  elle, les liens « Lire sur Jellyfin » deviendraient `http://jellyfin:8096/…`.
- **Saisons des anime lues sur TVDB, pas TMDB** (Paramètres → Métadonnées).
  TMDB met souvent tous les cours d'un anime dans une seule saison (Frieren,
  Les Carnets de l'apothicaire, Ranma ½), alors que Sonarr, Jellyfin et Kodi
  suivent TVDB, qui les sépare. On peut ainsi demander seulement la dernière
  saison. Les autres séries restent sur TMDB.
- **Toute l'animation va dans Animés**, quelle que soit son origine. Seerr n'y
  envoie seul que les titres au mot-clé TMDB `anime` ; deux règles de
  remplacement (Paramètres → Services) couvrent le reste :

  | Série de genre Animation | Dossier | Profil | Type Sonarr |
  |---|---|---|---|
  | japonaise, chinoise, coréenne | `library/anime` | `Anime` | `anime` avec le mot-clé, sinon `standard` |
  | autre (américaine, française…) | `library/anime` | `Séries` | `standard` |

  Elles ne jouent que sur une demande faite dans Seerr, pas sur un ajout direct
  dans Sonarr. Un dossier choisi à la main dans la demande passe avant.
- Tout est configuré par `make provision` : compte propriétaire, bibliothèques,
  Sonarr/Radarr avec leurs profils, règles de remplacement, fournisseur de
  métadonnées, scan initial.

### Pièges connus

- **Seerr sur `arr_default` = clé API de Prowlarr lisible depuis Internet**
  (corrigé le 2026-11-17). Les arr n'ont pas de login depuis une IP privée,
  conteneurs compris : un Seerr compromis lisait `/initialize.json` de
  Prowlarr et joignait cross-seed. Seerr ne rejoint que `seerr-arr`,
  vérifié par `make check-isolation`.
- **Répertoire de config créé en root = crash `EACCES` en boucle** : l'image
  tourne en UID 1000 et ne corrige pas les droits de son volume. `make up`
  crée `${DATA_ROOT}/.seerr/config` au préalable ; en cas de doute,
  `sudo chown -R "$PUID:$PGID" ${DATA_ROOT}/.seerr`.
- **Anime affiché en une seule saison, ou demande qui récupère la plus
  ancienne** : métadonnées anime repassées sur TMDB. Seerr transmet ses
  numéros de saison tels quels à Sonarr, qui numérote selon TVDB.
- **`settings.json` s'édite conteneur arrêté** (`docker stop`/`start`) : Seerr
  le réécrit lui-même, une édition à chaud est perdue.
- **Série changée de bibliothèque = des épisodes « vus » peuvent repasser en
  non vus** dans Jellyfin (3 sur 93 épisodes déplacés le 2026-12-17). Le
  déplacement se fait dans Sonarr (dossier racine, « déplacer les fichiers »),
  puis scan Jellyfin à lancer à la main : Sonarr ne le prévient pas. Relever
  les épisodes vus avant, comparer après.

## Kodi

Kodi (poste salon) réplique la bibliothèque **Jellyfin**, pas le disque, via
l'addon `jellyfin-kodi` en mode synchro et **chemins directs**. Le dépôt
fournit un addon de menu contextuel, **« Supprimer avec clearr »**, qui
supprime un film, une série ou une saison entière depuis Kodi (torrents,
fichiers et entrée arr).

```sh
make kodi-install      # sur la machine où tourne Kodi, puis redémarrer Kodi
```

Fonctionnement, limites et délais mesurés : [`kodi/README.md`](../kodi/README.md).

### Images : en local, sans Traefik

Kodi télécharge ses vignettes avec `libcurl-gnutls`, que Traefik refuse depuis
le 2026-12-11 ([TLS post-quantique](traefik.md#tls--13-et-post-quantique-uniquement)).
Les titres déjà en cache gardent leurs images, les nouveaux n'en ont aucune. La
synchronisation et la lecture (chemins directs) ne sont pas touchées.

Kodi tournant sur le serveur, il passe par la boucle locale :

| Élément | Où |
|---|---|
| port `127.0.0.1:8096` | `jellyfin/docker-compose.override.yml` (modèle dans le `.example`), puis `make up STACK=jellyfin` |
| substitution d'URL | `~/.kodi/userdata/advancedsettings.xml`, puis redémarrer Kodi |

```xml
<advancedsettings version="1.0">
  <pathsubstitution>
    <substitute>
      <from>https://jellyfin.DOMAINE/</from>
      <to>http://127.0.0.1:8096/</to>
    </substitute>
  </pathsubstitution>
</advancedsettings>
```

La base de Kodi garde les URL publiques : rien à resynchroniser.

**Bruit normal** : une ligne `CCurlFile::Stat … SSL connect error(35)` par
nouvelle image. Kodi n'applique pas la substitution à ce contrôle préalable,
mais l'image se télécharge quand même. Les lignes `FillBuffer … SSL connect
error(35)`, elles, signalent un vrai échec.

> [!WARNING]
> Toujours le préfixe `127.0.0.1:` sur le port. Sans lui, Jellyfin serait
> joignable en direct depuis le LAN, hors de Traefik.

## Pièges connus (Jellyfin)

- **Jellyfin 12 n'accepte par défaut que l'en-tête
  `Authorization: MediaBrowser Token="…"`.** Les connexions Sonarr/Radarr
  envoient `X-Emby-Token` et tombaient en `401` en silence (Jellyfin retombait
  sur son watcher). Rétabli par `EnableLegacyAuthorization=true`, posé via
  l'API (`/System/Configuration`). C'est un sursis : le jour où Jellyfin
  retirera ce réglage, il faudra un correctif côté Servarr.
- **`notification/testall` des arr ne prouve rien** pour Jellyfin : il répond
  `isValid: true` même quand le vrai rafraîchissement est en 401.
- **`system.xml` se modifie par l'API**, pas à la main : Jellyfin réécrit ce
  fichier.
- **`KnownProxies = traefik`** (2026-09-29, posé par l'API
  `/System/Configuration/network`, objet complet). Sans lui Jellyfin voyait
  tout le trafic venir de Traefik (`172.18.0.4`), classé réseau local : pas
  d'IP réelle dans ses journaux, et « accès distant » ne distinguait plus rien.
  Deux limites :
  - les réglages réseau ne s'appliquent **qu'au redémarrage** de Jellyfin ;
  - le nom `traefik` n'est résolu qu'à ce démarrage : si Traefik change d'IP
    (recréé après un autre conteneur), redémarrer Jellyfin
    (`make restart STACK=jellyfin`). Symptôme : `denied (IP: 172.18.0.x)` sur
    toutes les connexions dans les logs.
  Pas le `/16` entier de `traefik-public` : jellyfin, seerr et nextcloud-web y
  vivent, exposés au WAN, et pourraient alors falsifier `X-Forwarded-For`.
- **`jellyfin.db` corrompue** : ne pas supprimer le fichier (Jellyfin se croit
  en mise à niveau et plante en boucle). Tenter
  `sqlite3 <copie>.db ".recover"`, réimport dans une base neuve,
  `PRAGMA integrity_check`. En dernier recours seulement, repartir de zéro
  avec `IsStartupWizardCompleted=false`.
- **Un dossier de bibliothèque vide n'est jamais nettoyé** (2026-10-17).
  Jellyfin le prend pour un disque démonté et le saute à chaque scan
  (`Library folder "/media/series" is inaccessible or empty, skipping`) : les
  titres qu'il contenait restent dans la base, donc dans Kodi, alors que les
  fichiers sont partis. Vu avec *The Last of Us* S2, dernier torrent de
  `completed/series` supprimé par clearr. Fix : retirer le chemin de sa
  bibliothèque (Tableau de bord → Médiathèques, ou
  `DELETE /Library/VirtualFolders/Paths?name=…&path=…&refreshLibrary=true`) ;
  Jellyfin purge alors ses titres et KodiSyncQueue propage. Restent concernés
  `/media/film`, `/media/anime` (bibliothèques Films, Animés) et `/media/kids`
  (seul chemin de la bibliothèque Kids : la supprimer entière).
- **`data/SQLiteBackups/` vide est normal** : copie temporaire avant une
  migration, effacée si elle réussit. La seule sauvegarde de `jellyfin.db` est
  le snapshot restic hebdomadaire.
