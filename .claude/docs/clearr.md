# clearr + addon Kodi — détail

Chargé à la demande depuis `CLAUDE.md`. À lire avant de toucher à
`arr/clearr/` ou `kodi/context.clearr`.

## clearr (`arr/clearr/`) — nettoyage torrents/bibliothèque

- **Remplace l'ancien `scripts/torrent-cleanup.py` / `make cleanup`**
  (2026-07-31) : web LAN-only (`clearr.${DOMAIN}`, middleware
  `clearr-lan-only`), appuyé sur `arr/clearr/app/core.py`. `webapp.py`
  (FastAPI + Jinja2 + Bootstrap) et `cli.py` (`delete-by-inode`) importent
  `core.py`, **jamais l'inverse**. **TUI curses (`make clearr`, `tui.py`)
  supprimée le 2026-10-08, à la demande** — avec elle `core.abs_purge_refusal`,
  `build_tree`, `VIEWS`, la colonne BIB et la dernière purge en masse des
  absents (`Maj+P`). Ne pas la réintroduire sans demande.
  Tourne en conteneur sur `clearr-arr` + `traefik-restricted` : HTTP direct
  vers `transmission-proxy:8080`, `sonarr:8989`, `radarr:7878`,
  `prowlarr:9696`. **Plus sur `vpn-internal` depuis le 2026-11-16** : le
  client BitTorrent y joignait clearr sans auth (200 mesuré), donc ses
  suppressions. Vérifié par `make check-isolation`.
  L'ancien script passait par `docker exec <container> curl` depuis l'hôte —
  plus besoin, et surtout pas de socket Docker (voir Socle).
  Monte `${DATA_ROOT}:/data_root` en lecture-écriture, exactement comme
  sonarr/radarr (même mount unique, même raison hardlink) : core.py et arr
  partagent donc le même référentiel de chemins, **il n'y a plus de
  traduction de chemin à faire** (les `host_to_arr_path()`/
  `arr_path_to_host()` de l'ancien script ont disparu avec).
  1er service du repo avec des dépendances Python tierces
  (`arr/clearr/requirements.txt`) et 2e avec un build custom après
  `nextcloud/app`/`web` (`build: ./clearr`, `python:3-slim`, tag flottant) —
  le code étant cuit dans l'image, `make up STACK=arr` ne le rafraîchit pas.
  **`make rebuild STACK=arr SERVICE=clearr`** (ajouté le 2026-09-23) est le
  chemin normal : il reconstruit et recrée ce seul service, sans pull.
  `make update STACK=arr` rebuilde aussi, mais pulle au passage toutes les
  autres images de la stack en `:latest` — à réserver aux mises à jour
  voulues, pas à un aller-retour de développement.
  Chaque requête recalcule tout (`core.load_full_state()`), **jamais de
  cache ni d'état en mémoire entre deux requêtes**. Mesuré acceptable à l'échelle de cette
  bibliothèque, à revoir si ça dérive.
- **Pas de HTMX ni de Popper**, malgré la validation initiale de
  « FastAPI + HTMX » : `static/clearr.js` est un petit JS maison
  (`data-get`/`data-post`/`data-live`). Bootstrap est vendoré en
  `bootstrap.min.css`/`.min.js` **sans le bundle** — donc pas de Popper,
  donc **aucun tooltip / dropdown / popover Bootstrap n'est disponible**
  (les infobulles passent par un `title=` natif).
  Attributs lus par `clearr.js` en plus des trois verbes : `data-focus-key`
  (élément à refocaliser dans le fragment rechargé), `data-flash` (message de
  résultat à déplacer dans `#alert-zone`), `data-form`, `autofocus` (modale).
- **Front : règles arbitrées le 2026-11-13** (revue modern-web-guidance) :
  - **Une seule requête à la fois vers `#tab-content`** (`claimTabContent()`) :
    clic d'onglet, tri et filtre en direct annulent la requête en vol et le
    filtre en attente ; le filtre annule **dès la frappe**. Avant : la
    dernière réponse arrivée gagnait (filtre tapé puis clic « Séries » → vue
    Torrents 300 ms plus tard ; frappes perdues quand une réponse arrivait
    pendant la saisie). Un POST n'est jamais annulé (le serveur supprimerait
    quand même), il annule seulement ce qui écraserait son résultat.
  - **Résultat d'une suppression = `data-flash`**, déplacé dans `#alert-zone`
    (seule zone `role="status"` de la page). Resté dans `#tab-content`, il
    n'était pas annoncé.
  - **Focus** : rendu après chaque remplacement par `data-focus-key` (onglets,
    en-têtes de tri) ou par nom (champ de filtre). Modale ouverte par script
    → Bootstrap ne rend pas le focus au déclencheur : `modalOpener`, repli sur
    l'onglet actif si la ligne a disparu. **Bootstrap 5.3 ignore `autofocus`**
    dans une modale (il focalise le conteneur) : `clearr.js` le fait sur
    `shown.bs.modal`. `autofocus` sur **Annuler** dans tout écran de
    confirmation.
  - **Barre d'onglets = `<nav aria-label="Vues">` + `aria-current="page"`**,
    pas `role="tablist"` (qui promettait les flèches et des tabpanel). Bandeau
    du haut en `<header>`.
  - **En-têtes de tri** : macro `_sort_header.html` (un `<button class="sort-btn">`
    par `<th scope="col">`, `aria-sort` sur la seule colonne triée, flèche
    `aria-hidden`), commune aux trois gabarits de tableau.
  - **Croix ✕ nommées par leur titre** (`aria-label="Supprimer <nom>"`) : la
    même étiquette sur chaque ligne ne disait pas laquelle on supprimait.
  - Message d'échec réseau d'un POST : « impossible de savoir si la
    suppression a eu lieu », jamais « rien n'a été supprimé » (la connexion
    peut tomber après réception par le serveur).
  - **Piège** : `class="modal-title h5" id="modal-title" text-truncate"`
    (régression du 2026-08-09, corrigée le 2026-11-13) — attribut cassé, sans
    erreur visible autre qu'un titre de modale qui ne se tronquait plus.
  Pour vendorer un asset : `curl`, **jamais `WebFetch`** (qui peut reformater
  du contenu non-HTML — `curl` donne les octets exacts), et vérifier
  l'intégrité par un second téléchargement + comparaison sha256 avant de
  committer.
- **Zéro appel WAN côté serveur**, contrainte demandée explicitement. Les
  jaquettes viennent du cache disque des arr
  (`${DATA_ROOT}/.arr/{sonarr,radarr}/config/MediaCover/<id>/poster-250.jpg`)
  servi par `/poster/{kind}/{arr_id}` — `arr_id` passé par `int()`, c'est
  **la** garantie anti-traversal. Les ids externes
  (`imdbId`/`tvdbId`/`tmdbId`) sont déjà dans les objets arr. Seuls les
  liens sortent, suivis par le navigateur. TVDB adressé par
  `thetvdb.com/dereferrer/series/<tvdbId>` (Sonarr n'expose pas le slug) ;
  Radarr par `<tmdbId>` (son `titleSlug` EST le tmdbId).
  Seules exceptions au « zéro WAN », toutes deux sur le réseau interne :
  `core.quality_profile_names()` et l'API Komga de l'onglet BD.
  `DOMAIN` (liens `sonarr.${DOMAIN}`/`radarr.${DOMAIN}`) vient de
  `.env.shared`, hors du `env_file: .env` du service : injecté par un bloc
  `environment:` dans `arr/docker-compose.yml`. Absent = pas de lien arr,
  le reste fonctionne.
- **Rattachement torrent → titre arr** (`core.build_arr_meta_index()`/
  `torrent_meta()`) : films par chemin exact de `movieFile.path`, séries
  par préfixe de `series.path` — mêmes critères que
  `plan_radarr_deletion`/`plan_sonarr_unmonitor`, en repartant des inodes
  déjà calculés par `analyze_torrent_files()` (donc zéro `stat`
  supplémentaire, symlinks cross-seed déjà résolus). Best-effort : un
  torrent jamais importé n'a ni jaquette ni lien, un arr injoignable dégrade
  la vue sans la casser.
- **Un seul gabarit par comportement partagé entre les vues** :
  `templates/_meta.html` (cellule titre : jaquette + liens),
  `templates/details.html` (fiche « toutes les informations connues », en
  modale, purement descriptive), `render_arr_tab(tab, ...)` + `ARR_TABS`
  pour Séries/Animés/Films. Sans ça le même bloc serait écrit deux ou trois fois.
  `core.find_series_by_id`/`find_movie_by_id` plutôt que des `next((...))`
  recopiés dans les routes.
- **5 onglets web : Torrents / BD / Séries / Animés / Films** (BD ajouté le 2026-09-23).
  Séries et Animés sont **deux vues filtrées d'une seule liste Sonarr** :
  même `fetch`, même gabarit `series_tab.html`, mêmes routes de suppression
  `/series/{id}/...` — seuls le prédicat `select` de la spec `ARR_TABS` et les
  libellés et picto (`kind`/`empty_label`, portés par la spec pour qu'elle reste
  la seule source) changent. Pas d'`animes_tab.html` : il aurait été la copie
  mot pour mot du premier.
  **Le critère est `seriesType == "anime"` (`core.is_anime`), pas le root
  folder** : les deux concordent parfaitement ici (21 anime / 13 standard le
  2026-09-09), mais `library/anime` est un chemin propre à cette installation
  (cf. `ARR_ROOT_FOLDERS` de `provision.py`) là où `seriesType` est la notion
  par laquelle Sonarr lui-même distingue un anime — c'est ce champ qui active
  sa numérotation absolue. Une série mal typée dans Sonarr sort dans le mauvais
  onglet, volontairement : la correction se fait dans Sonarr, pas par une
  heuristique de chemin.
  **Les deux ne concordent plus depuis le 2026-12-17** : l'animation occidentale
  est dans `library/anime` en type `standard` (onglet Séries de clearr).
  **L'onglet d'origine voyage jusqu'à la modale** (`&tab=` sur le lien confirm,
  champ caché `tab` dans `confirm_series.html`) : les deux onglets postent sur
  la même route, et sans ça une suppression depuis Animés rerendait la liste
  des séries standard — donc une vue où le titre supprimé n'était de toute
  façon pas. Ce nom vient du client, d'où `arr_tab_name()` qui le ramène à une
  valeur de `ARR_TABS` (un `ARR_TABS[tab]` nu lèverait un KeyError, donc un 500
  nu, sur une valeur inventée).
- **Onglet BD** (2026-09-23) : les torrents déposés sous `completed/bd`, la
  bibliothèque de `komga/`. Deuxième vue de la liste Transmission, pas une
  source nouvelle — `TORRENT_TABS` joue pour Torrents/BD le rôle que `ARR_TABS`
  joue pour Séries/Animés : même `load_full_state()`, même `torrents_tab.html`,
  mêmes routes de suppression, seuls le prédicat de sélection
  (`core.is_bd_torrent`) et la liste de colonnes changent.
  **Le rattachement se fait sur `downloadDir`, pas sur les fichiers** : c'est la
  catégorie du client de téléchargement Prowlarr qui décide du dossier, donc
  l'information est portée par le torrent et reste juste même quand plus aucun
  fichier n'existe sur disque — un torrent ABS resterait sinon invisible de
  l'onglet censé le montrer. La comparaison inclut le séparateur
  (`BD_ROOT + os.sep`) : un `startswith` nu ferait passer `completed/bdrip`
  pour de la BD, et cet onglet promet « pas d'autre exemplaire » — promesse
  fausse pour un torrent que Sonarr a importé par hardlink. Verrouillé par un
  test.
  **Colonne BIB retirée** (`core.BD_SORT_FIELDS`, dérivé de `SORT_FIELDS` et
  non recopié) : sous `completed/bd` il n'y a jamais de hardlink `library/`,
  la colonne serait vide en permanence — et vide y voudrait dire autre chose
  qu'ailleurs, où l'absence de BIB signale un grab jamais importé.
  **Bouton « Fichiers orphelins » masqué** : il agit sur tout `library/`, pas
  sur la sélection de l'onglet — l'afficher promettrait une portée qu'il n'a
  pas (« Purger les ABS » l'était pour la même raison, avant son retrait).
  **Colonne LIVRES à la place d'AGE** (2026-10-08, demandé) :
  `core.bd_book_count`, fichiers du torrent aux extensions scannées par Komga
  (`KOMGA_BOOK_EXTENSIONS`), compté sur la liste Transmission — juste sans
  Komga et avant son scan. Tri par défaut passé à NOM (`DEFAULT_SORT`), AGE
  n'existant plus dans cet onglet.
  **Jaquette au survol, fiche au clic, lien Komga** (2026-10-08, demandé :
  « traiter les BD comme les arr ») : `core.bd_meta()` rend le même bloc
  qu'`item_meta()`, donc `_meta.html`/`details.html` inchangés.
  `render_torrents_tab` l'utilise pour **toute BD, vue Torrents comprise**,
  à la place de `torrent_meta` (une BD n'a jamais d'arr). Jaquette relayée par
  `/bd-cover/{book_id}` (Komga la génère), id validé par `KOMGA_ID_RE`. ETag de
  Komga relayé dans les deux sens (2026-11-13, `ETAG_RE` filtre le
  `If-None-Match` entrant) : 304 vide après le mois de cache
  (`IMAGE_CACHE_CONTROL`, commun à `/poster`). Fiche :
  section Komga (`_komga_details` : séries, nombre de livres vus par Komga sur
  nombre de fichiers, pages, auteurs, éditeur, livres pas READY — un `.cbr`
  RAR5 ressort ici), résumé de la série, liste des livres. Clé admin, réseau,
  pièges : `.claude/docs/komga.md` (« L'onglet BD de clearr »).
  Exception assumée au « zéro WAN » au même titre que
  `quality_profile_names()` : Komga est interne (par Traefik).
  **Ni ligne de résumé ni avertissement rouge en tête d'onglet** (retirés le
  2026-10-08, à la demande) : à la place, un **faux filtre « Tous »** (picto
  bulle, nombre de groupes rendus) toujours coché, sans `data-kind-filter`
  donc inerte, pour l'alignement avec les autres vues. L'avertissement « pas
  de second exemplaire » ne vit plus que dans la modale de confirmation —
  c'est là qu'il compte, au moment de supprimer.
  **`is_bd` de la modale de confirmation vient du TORRENT, pas de l'onglet**
  (corrigé avant livraison) : ce que la suppression détruit ne dépend pas de la
  vue d'où on a cliqué, et c'est justement depuis l'onglet Torrents — qui
  mélange BD et médias hardlinkés — que l'avertissement manque le plus.
  L'onglet, lui, continue de voyager par `&tab=` + champ caché, pour rerendre
  la bonne vue après suppression (même mécanique que `confirm_series.html`).
  Le faux avertissement « Aucun fichier bibliothèque correspondant » est masqué
  pour une BD : l'absence de correspondance y est la normale, l'annoncer
  ferait croire à un problème à chaque suppression.
- **Colonne TYPE de la vue Torrents** (2026-10-07) : picto
  film / série / anime / BD / inconnu, **à la place de BIB** (demandé : la
  colonne BIB a disparu ; la ligne de résumé de la vue Torrents a suivi le
  2026-10-08, à la demande — le total passe sur le bouton « Tous »), `core.torrent_kind()`. **Sources sûres uniquement, arbitré** : dossier BD,
  puis rattachement arr (`meta["anime"]` posé par `item_meta` via
  `is_anime`, même critère que l'onglet Animés, sinon `meta["kind"]`), puis
  catégorie `completed/{sonarr,radarr}` (`ARR_CATEGORY_KINDS`, suit
  `ARR_DOWNLOAD_CLIENT` de `provision.py`). **Anime pas encore importé**
  (demandé le 2026-10-08) : la catégorie Sonarr est commune aux deux, donc
  c'est la file de Sonarr qui tranche — `includeSeries=true`, et
  `arr_queue_states` rend `{"state", "anime"}` par infoHash (`is_anime` sur la
  série du grab). File injoignable ou grab pas encore dans la file : « série »
  (la catégorie le prouve, « anime » ne se devine pas). Un grab terminé
  bloqué/en import reste bloqué/en import, même anime.
  **Grab arr terminé hors bibliothèque, 3 types** (demandé le 2026-10-07,
  pour retrouver les releases remplacées que BIB montrait) : catégorie arr +
  `percentDone` à 1 + `_linked` faux, départagé par la file de l'arr
  (`core.arr_queue_states()`, `downloadId` = infoHash, comparé en
  majuscules ; un appel par arr à chaque rendu) : dans la file avec un état
  de `QUEUE_BLOCKED_STATES` → `blocked` (signe interdit) ; dans la file sinon
  → `importing` (sablier) ; absent, ou listé `imported`
  (`QUEUE_DONE_STATES`, déjà traité) → `replaced` (recyclage). Sur `_linked`
  (= BIB) et **pas** sur l'absence de meta : un titre retiré de l'arr avec ses
  fichiers restés dans `library/` n'a plus de meta mais reste en
  bibliothèque. **`includeUnknownSeriesItems`/`includeUnknownMovieItems`
  obligatoires** : sans eux, un grab que l'arr n'a pas su rattacher à un
  titre — l'import bloqué typique — manque à la file et passerait pour
  remplacé. **File injoignable = `None`, pas `{}`** dans `arr_queue_states`,
  et le torrent sort **inconnu** (arbitré : un type non vérifiable ne se
  devine pas). Un grab lié à `library/` n'est pas concerné, il garde le type
  de sa catégorie. Limite acceptée : une entrée retirée de la file à la main
  sans import sort aussi en recyclage. Un téléchargement en cours garde le
  type de sa catégorie (ou « anime », ci-dessus). Réservé aux catégories arr : un dossier manuel ou une
  BD ne vont jamais dans `library/`, ce n'est pas un signal pour eux.
  **Type `absent`, loupe, à la place de la colonne ABS** (2026-10-07, web,
  vue Torrents) : `_missing`, testé **en premier**, avant même la BD — sinon
  une BD disparue redevenait une simple bulle et l'info était perdue. Sans
  fichier il n'y a de toute façon ni inode, ni meta, ni lien `library/`.
  **L'onglet BD n'a ni TYPE ni ABS** (`BD_SORT_FIELDS` = `SORT_FIELDS` sans
  TYPE ; ABS, qui y remplaçait TYPE, retirée le 2026-10-08 à la demande) :
  une BD disparue reste signalée par son **titre en rouge** (`_kind`
  « absent » → `title-danger`, `assign_torrent_kinds` tourne aussi pour BD).
  Il ne lit pas les files arr (`queue_states=None`), inutiles à ses deux types.
  **« Purger les ABS » retiré** (web le 2026-10-07, demandé ; `Maj+P` parti
  avec la TUI le 2026-10-08, confirmé) : plus aucune purge en masse des
  absents. Ne pas la réintroduire sans demande. Son garde-fou (montage raté =
  tous ABS) survit en **bandeau rouge, sans rien bloquer** :
  `core.mount_suspicion()` (mêmes critères que l'ex-`abs_purge_refusal` :
  `completed/` absent ou vide, ou plus d'un torrent et tous absents), évalué
  sur l'état global, affiché dans Torrents et BD (2026-10-08).
  **Sains / dégradés** (2026-10-07) : `core.HEALTHY_KINDS` (film, série,
  anime, BD) ; le reste de `TORRENT_KINDS` est dégradé. Le filtre les montre
  en deux `btn-group` distincts, séparés par leur seul espacement (un `.vr`
  entre eux a été jugé de trop ; un seul jeu de radios, même `name`), chaque bouton = picto + libellé (`webapp.KIND_LABELS`) + compte,
  et une infobulle (`title=` sur le `<label>` entier) tirée de
  `webapp.KIND_DESCRIPTIONS`, global Jinja — **même source que le `<title>`
  des pictos du tableau** (`_kind_icon.html`) : une description changée l'est
  partout.
  Couleur du titre de ligne par type (`webapp.KIND_TITLE_CLASSES`, classes
  `.title-*` de `clearr.css`) : rouge = absent ou bloqué, orange = remplacé,
  gris = inconnu, rien pour les sains ni pour « en import ». **Piège** :
  `.table .title-*` et pas `.title-*` seul — Bootstrap colore chaque cellule
  par `.table > :not(caption) > * > *`, plus spécifique : une classe seule
  est ignorée **sans aucun signe**, constaté seulement sur capture d'écran.
  Rouge = `#c92a2a` (celui du picto « bloqué »), pas
  `--bs-danger-text-emphasis`, bordeaux presque noir en thème clair. Remplace l'ancien
  rouge réservé aux ABS (`abs_danger`, supprimé avec la colonne ABS de BD le
  2026-10-08).
  **`_kind` posé avant le tri** (`core.assign_torrent_kinds`, appelé par
  `render_torrents_tab`) : TYPE trie dessus. Il porte aussi l'héritage du
  type par les cross-seeds sans type propre (jamais l'inverse) ; les compteurs
  du filtre viennent de `core.kind_filter_groups` — tous deux dans `core.py`
  pour être testés (`webapp.py` n'a pas de tests).
  **Pictos demandés tels quels** (clins d'œil) : fedora d'Indiana Jones
  (film), OVNI de X-Files (série), tête de Shenron (anime), bulle (BD),
  signe interdit (import bloqué, rouge), sablier (import en cours, violet :
  l'orange est pris par la BD), recyclage (remplacé, sarcelle : le vert est
  pris par l'anime), loupe (absent, framboise), `?`
  (inconnu, sbed/help) ; signe interdit dessiné à la main (anneau + barre épais, rien de tel chez game-icons). SVG game-icons.net (CC BY 3.0, auteurs cités
  dans `templates/_kind_icon.html` — à garder) en ligne, **en sprite**
  (2026-11-13 : chaque tracé défini une fois dans un `<symbol id="ki-…">`
  rendu par `kind_icon_sprite()` en tête de `page.html`, hors de
  `#tab-content` ; chaque instance n'est qu'un `<use>` portant sa classe de
  couleur, son `<title>` et son `aria-label`. Avant : 1,16 Mo de tracés
  recopiés sur une page de 1,68 Mo, renvoyée à chaque frappe du filtre),
  **pas d'emoji** (même
  raison que la croix ✕). Grands (1,6 em) et une couleur par type, variante
  sombre sous `[data-bs-theme="dark"]` dans `clearr.css`.
  **Pictos devant les libellés d'onglets** (2026-10-08, demandé) : même
  macro, `kind_icon(kind, decorative=True)` dans `_tabs.html` → `aria-hidden`
  et **pas de `<title>`** (le survol d'un onglet afficherait sinon la
  description d'un type de torrent). Torrents : aimant (game-icons lorc/magnet,
  `kind == "torrents"`, couleur héritée du lien), qui n'est pas un type de
  `TORRENT_KINDS` — repris, décoratif aussi, sur le bouton « Tous » du filtre
  (son infobulle reste celle du `<label>`).
  **Filtre par type** (radios avant le filtre par nom, 2026-10-07) : **100 %
  CSS**, même mécanique que le filtre par fichier — `data-clearr-kind` sur
  `<html>`, `data-kind` sur chaque `<tr>` (celui du **parent** jusque sur ses
  cross-seeds, le groupe reste entier), radios resynchronisées par
  `syncKindFilters()`. Choisi plutôt qu'un paramètre serveur : le filtre par
  nom traverse 6 routes et 3 modales (`qs`, champs cachés), un 4e paramètre
  aurait dû suivre partout. **« Tous » affiche `groups|length`** (arbitré le
  2026-10-08) : la somme des autres boutons (groupes rendus, cross-seeds non
  comptés à part, après le filtre par nom), pas le total brut Transmission
  qu'affichait l'ancienne ligne de résumé — sinon « Tous » ≠ somme des types.
  Son infobulle le dit. Radios **hors du
  `<form>`** (sinon sérialisées dans le filtre en direct), comptes calculés sur
  les groupes rendus (donc après le filtre par nom), **non mémorisé** (pas de
  `localStorage`, comme le filtre par nom). Bouton à zéro **non rendu**
  (2026-10-08, demandé ; il était grisé), groupe vide compris, **sauf
  « Tous »**, toujours rendu : c'est la sortie d'un filtre dont le bouton a
  disparu. Retiré dans le gabarit (`selectattr("count")`), pas masqué en
  CSS : un bouton `display:none` en fin de `btn-group` laisserait les coins
  carrés au dernier visible (`:last-child`). Type vidé par le filtre par nom
  ou une suppression → bouton disparu, état toujours actif sur `<html>`, ligne
  `data-kind-empty` (« Aucun torrent de ce type ») affichée par
  `syncKindEmpty()`, le CSS ne sachant pas dire « plus aucune ligne ».
  **Pas de variante petit écran** (picto seul essayé puis retiré le
  2026-10-08, à la demande : clearr n'est pas pensé mobile de toute façon).
  **Jamais de `data-kind` dans
  l'onglet BD** : sans radios pour le réinitialiser, un filtre « film » resté
  posé sur `<html>` y masquerait tout.
- **Onglets masqués quand leur service est arrêté** (2026-10-02,
  `webapp.TAB_SERVICES` + `core.service_running`, global Jinja `tab_visible`
  dans `_tabs.html`) : BD → Komga, Séries/Animés → Sonarr, Films → Radarr.
  Seule l'entrée de la barre disparaît, les routes `/tab/...` restent servies.
  Sondes : `/ping` des Servarr (sans auth). **Komga est sondé À TRAVERS
  Traefik** (`https://traefik:8443/actuator/health`, `Host: komga.${DOMAIN}`,
  certificat non vérifié) : aucun réseau commun avec clearr, et il ne faut pas
  en créer un, puisque Komga est exposé au WAN et pourrait alors joindre
  clearr, qui n'a pas d'authentification (arbitré le 2026-10-02, réseau dédié
  écarté). Stack arrêtée = routeur retiré = 404. Le corps `{"status":"UP"}`
  est vérifié, pas seulement le code. Cache de 30 s par service, parce que
  la barre est rendue à chaque clic. Un nom de conteneur absent échoue en
  ~10 ms, donc les sondes restent séquentielles.
- **Texte d'exception échappé** (`html.escape`) dans les deux handlers
  d'erreur HTML : le fragment part dans un `innerHTML` (`clearr.js`).
- **Erreur réseau rendue en bandeau lisible**
  (`@app.exception_handler(RuntimeError)`) plutôt qu'un 500 brut (chaque
  route peut lever indépendamment). Le handler teste le préfixe `/api/` et répond en **JSON**
  dans ce cas : sinon l'addon Kodi recevait le fragment Bootstrap destiné au
  navigateur.
- **Mise en page réglée au détail près, demandée ainsi — ne pas
  « nettoyer » le CSS de `clearr.css` sans redemande** : table resserrée
  (`table-sm`), suppression via une **croix ✕ (U+2715)** et pas un emoji
  (rendu par la police couleur du système, donc ni monochrome ni cohérent
  d'un appareil à l'autre, là où un glyphe texte hérite du rouge de
  `.btn-outline-danger`), colonne d'actions figée à droite dans la vue
  Torrents (`.table-sticky-actions`) sans bordure ni ombre sur son bord
  gauche, tri au clic sur l'en-tête de colonne (reclic = sens inverse).
  Trois pièges CSS à ne pas re-découvrir :
  - `tr.collapsing { transition: none }` est **obligatoire** : les groupes
    cross-seed sont des `<tr class="collapse">` (un `<details>` ne peut pas
    entourer des `<tr>`), et l'animation de hauteur de Bootstrap est pensée
    pour des blocs — sans ça l'ouverture clignote. Comportement documenté
    de Bootstrap sur les tableaux, pas un bug.
  - `background-color` explicite sur la cellule figée : `--bs-table-bg` est
    transparent, les cellules qui défilent dessous resteraient visibles au
    travers. Le surlignage de survol de Bootstrap passe par un `box-shadow`
    inset, donc peint par-dessus et continue de marcher.
  - `.title-link.has-poster` redéclaré explicitement : `.title-link` étant
    déclaré après `.has-poster`, son `text-decoration: none` effaçait le
    souligné pointillé qui signale une jaquette au survol.
  Jaquette chargée seulement au premier survol dans les tableaux
  (`data-poster` porte l'URL, pas un `<img>` — sinon 45 images par rendu
  alors qu'on en regarde une), dans un conteneur flottant attaché au
  `<body>` (les lignes vivent dans `.table-responsive`, dont l'`overflow`
  découperait une vignette). Dans la fiche détail c'est un vrai `<img>` :
  une seule fiche ouverte à la fois, rien à économiser.
  Bootstrap 5.3 ne suit pas `prefers-color-scheme` tout seul — un script en
  tête de `page.html` pose `data-bs-theme` avant le rendu du `<body>` pour
  éviter un flash clair→sombre.
- **Titres sans fichier masqués par défaut dans Séries/Animés/Films**
  (2026-09-09). Demandé : la vocation de clearr est de montrer ce qui occupe
  de la place, et le nombre de titres suivis en attente de diffusion ne peut
  que croître (7/16 séries et 14/42 films au moment de l'ajout, soit 21
  lignes de bruit).
  Critère `core.series_without_files`/`movie_without_files` : ce que l'objet arr
  porte déjà (`statistics.episodeFileCount`, `hasFile`), **jamais un appel
  supplémentaire** — au rendu d'un onglet c'est la seule contrainte qui compte.
  **Ce n'est PAS « rien à supprimer »** : une série sans fichier peut encore
  porter des torrents grabés jamais importés (`series_grabbed_torrents`), que
  seule la purge emporte. C'est pour ça que c'est un **filtre qu'on rebascule
  et pas un retrait en dur**, que le nombre de titres sans fichier reste
  affiché, et que le `title=` de « Sans fichier » renvoie vers l'onglet
  Torrents. Les rattacher au rendu coûterait un appel history par série.
  **Filtre par fichier** (2026-10-08, demandé, remplace le switch « Afficher
  les titres sans fichier » et la ligne de compte « 9/16 série(s) · 7 sans
  fichier masqué(s) ») : radios **Tous / Avec fichier / Sans fichier** du même
  style que le filtre par type des Torrents (classe `.kind-filter` réutilisée),
  « Tous » avec le picto de l'onglet (`spec["kind"]` de `ARR_TABS`, décoratif).
  Comptes sur les lignes **rendues** (après le filtre par nom) ; radio à zéro
  **non rendue** sauf « Tous » (même règle que le filtre par type). Défaut « Avec fichier » (comportement d'avant),
  **non mémorisé** (demandé le 2026-10-08, comme le filtre par type : plus
  de `localStorage`, l'ancienne clé `clearr.showEmpty` n'est plus lue). Le
  filtre par nom passe sur la même ligne et prend
  la place restante, comme côté Torrents.
  **Masquage 100 % CSS depuis `data-clearr-empty` sur `<html>`** (absent =
  avec fichier, `show`, `only`), posé par `clearr.js` : `#tab-content` est
  remplacé en entier à chaque
  clic d'onglet, tri et frappe dans le filtre, donc une classe portée par le
  fragment aurait dû être rejouée en JS après chaque swap — avec un flash des
  lignes masquées entre les deux. Lignes marquées `row-empty`/`row-filled`.
  Défaut écrit en `:not([…="show"]):not([…="only"])` : sans attribut (JS
  coupé, chargement de la page) les titres sans fichier restent masqués.
  **Messages « Aucun titre avec/sans fichier »** : lignes `file-empty-with`/
  `file-empty-only` rendues seulement quand le cas se présente (comptes connus
  au rendu, toute suppression rerend le fragment), affichées par le CSS pour
  le seul filtre concerné — pas de JS, contrairement au `syncKindEmpty()` des
  Torrents. Seul l'état *coché* des radios ne peut pas venir du CSS, d'où
  `syncFileFilters()` via `syncFragmentState()`, appelé aux 3 points d'entrée
  (les 2 chemins de swap + le rendu initial, qui vient de `page.html`).
  Radios **hors du `<form>` de filtre** : dedans, elles seraient sérialisées
  dans les paramètres du filtre en direct.
  **4e radio « Non suivi »** (2026-10-08, demandé, remplace la colonne MON
  des trois vues) : même groupe, donc **exclusif** (pas une bascule
  combinable, choix explicite) ; montre les titres `monitored: false`
  **avec ou sans fichier** (état `unmonitored`, à ajouter aux `:not()` du
  défaut dans `clearr.css` — tout nouvel état aussi, sinon les titres sans
  fichier y restent masqués). Lignes `row-monitored`/`row-unmonitored` ;
  `.row-unmonitored` = **toute la ligne en rouge** dans tous les filtres
  (couleur sur les `<td>`, préfixe `.table`, même piège que `.title-danger`).
  Série : suivi de la série seule, pas des saisons (colonne SAISONS). Un
  `?sort=MON` resté dans une URL retombe sur le 1er champ (`field_index`).
  Gabarit unique `templates/_file_filter.html` (macros `file_toolbar` et
  `file_empty_rows`, importées `with context`), ex-`_rowcount.html` — sinon le
  bloc serait recopié dans `series_tab.html` et `films_tab.html`.
- **Suppression toujours confirmée par une modale**, composant Modal natif
  de Bootstrap plutôt qu'un `<dialog>` fait main : focus trap / Échap /
  clic-sur-le-fond déjà corrects, les réimplémenter aurait été strictement
  moins bien. (Noté le 2026-11-13 : un `<dialog>` + `showModal()` natif ne
  serait plus « fait main » — il fournit page inerte, Échap et retour du
  focus. Choix maintenu, pas de raison de migrer une modale qui marche.)
- **Les écrans de confirmation annoncent aussi les fichiers sans torrent**
  et marquent les torrents encore en seed (🌱) ou arrêtés (⏸,
  `SEEDING_STATUSES`) : `execute_delete_series` supprime les torrents
  **puis** balaie le dossier (`cleanup_orphan_files`), la modale promettait
  donc moins que ce qu'elle faisait. Déclencheur : un fichier `library/`
  dont Sonarr avait retiré le torrent du client après le ratio atteint — le
  hardlink Transmission disparu, le fichier restant.
  `core.orphan_files_under()` factorise le calcul, `series_orphan_files()`
  l'applique au dossier d'une série. **Piège : les deux appelants ne
  raisonnent pas dans le même espace de chemins** — un titre hors arr a ses
  *données* sous le dossier visé (les couverts sont les `host_files` du
  torrent), une série n'y a que des *hardlinks* (les couverts sont les
  `lib_matches`, les données vivant sous `.transmission/data`). Comparer les
  mauvais chemins ferait passer tous les fichiers pour orphelins.
  Les films n'ont volontairement pas d'orphelins : `_delete_movie` ne balaie
  pas le dossier du film (soit un torrent le couvre, soit Radarr supprime son
  propre fichier), donc en annoncer serait promettre plus que ce qui est fait.
- **Bouton « Fichiers orphelins »**, pas une 4e vue (demandé) ; à droite de
  la barre d'onglets (`_tabs.html`, vue Torrents seulement) depuis le
  2026-10-08, pour libérer la ligne des filtres :
  `core.library_orphan_files()`/`delete_library_orphans()`. Comble un trou
  structurel — les 3 vues partent des torrents ou des objets arr, donc un
  fichier ni lié à un torrent ni connu d'un arr n'apparaissait nulle part.
  Le calcul coûte `2 + N` appels arr (~170 ms contre ~50 ms pour l'onglet
  Torrents) : à la demande, jamais au rendu d'un onglet — d'où l'absence de
  compteur ou de bouton grisé.
  Couverture d'un fichier : un **torrent** le couvre s'il partage son inode ;
  un **arr** le couvre si c'est un de ses `episodefile`/`movieFile` **ou** un
  sidecar (`SIDECAR_EXTENSIONS`) sous le dossier d'un titre qu'il connaît
  encore. Ce 2e volet est indispensable depuis le metadata writer (241
  `.nfo`), sans lui ils ressortaient tous orphelins. Corollaire voulu : une
  vidéo posée dans le dossier d'une série suivie mais jamais importée **est**
  un orphelin (c'est le cas qui a motivé la demande), là où un `.nfo` au même
  endroit ne l'est pas. Couverture par **chemin de fichier exact**, pas par
  préfixe de dossier de titre — un préfixe aurait rendu invisible exactement
  le cas cherché.
  **`_arr_covered_paths()` n'est PAS best-effort**, seule exception du
  module : elle lève `RuntimeError` si un appel arr échoue au lieu de
  dégrader. Sans la liste des fichiers d'un arr, tout ce qu'il gère passerait
  pour orphelin — proposer de supprimer la moitié de `library/` sur un
  timeout serait le pire échec possible de cette fonction.
  Le POST **recalcule** la liste au lieu de reprendre les chemins de la
  modale : aucun chemin à supprimer ne vient du client. **Mais il refuse si
  elle diffère de celle affichée** (2026-09-29) : la modale renvoie
  `core.orphans_fingerprint()` (sha256 des `(chemin, taille)`), sinon un
  fichier apparu entre l'affichage et le clic partait sans avoir été annoncé.
- **Fiche détail : agrégé pour une série, complet pour un film.** Série →
  `core.fetch_episode_files()` puis valeurs *distinctes* de qualité /
  groupe / langue / codec / résolution (empiler le `mediaInfo` de 12
  épisodes noierait la fiche ; ce qu'on veut savoir c'est s'il y a un
  mélange). `_distinct()` préserve l'ordre de première apparition, pas
  l'ordre alphabétique. Fichiers triés par `relativePath` (= ordre
  saison/épisode) et non par l'ordre de l'API, qui est celui des ids donc
  des imports. Film → un seul fichier, détail complet, **sans custom
  formats** : le `movieFile` imbriqué dans l'objet film de Radarr n'en porte
  pas (contrairement à l'`episodefile` de Sonarr), les afficher n'aurait
  donné que des tirets.
  `seedRatioLimit` **et** `seedRatioMode` demandés ensemble à `torrent-get`
  (`_seed_limit_label()`) : afficher la limite sans le mode induit en
  erreur, un torrent en mode 0 traînant souvent un `seedRatioLimit` résiduel
  qui ne s'applique pas.
  Une section sans lignes n'est pas rendue — un film sans fichier n'affiche
  simplement ni Fichier(s) ni Média, sans cas particulier dans le code.
- **Mode CLI `delete-by-inode <dev> <ino> [--dry-run]`**, écrit pour le skill
  `anime-vf` (retiré le 2026-09-29), gardé comme outil manuel —
  `docker exec arr-clearr-1 python -m app delete-by-inode …`, pas `docker
  compose run` (l'ENTRYPOINT est déjà `python -m app`) : retrouve et supprime un torrent par `(dev, ino)` déjà
  connu — capturé par l'appelant *avant* qu'un import ne remplace le fichier
  `library/`, un stat a posteriori échouerait. Ne déclenche délibérément
  **pas** `plan_sonarr_unmonitor`/`plan_radarr_deletion` : l'épisode reste
  monitored, il vient d'être remplacé par une meilleure release, pas retiré.
  Sortie JSON sur stdout pour un appelant scripté.
- **Synchronisation arr à la suppression**, pour éviter qu'un titre encore
  monitored soit re-téléchargé : film Radarr → retiré complètement (sans import
  exclusion, cf. plus bas) ; épisode/saison Sonarr → saison désactivée seulement si elle
  est *terminée* (`totalEpisodeCount == episodeCount`) et entièrement
  supprimée, sinon seuls les épisodes concernés — pour ne jamais couper le
  monitoring d'une saison en cours de diffusion. Depuis les vues
  Séries/Films, retrait complet du titre (`DELETE /api/v3/series/{id}`,
  `addImportListExclusion=false`), sans la condition « saison terminée » :
  ici on supprime tout. Matching par chemin, pas par nom — fiable même si le
  titre affiché diffère (VO/VF, ponctuation).
  Best-effort : un arr injoignable ou un fichier jamais importé ne bloque
  jamais la suppression des fichiers eux-mêmes. **Mais l'échec remonte
  toujours** (audit du 2026-09-29) : un arr muet au moment du plan donne une
  action `kind: "unreachable"` (`core.unreachable_action`, visible dans la
  modale, comptée comme échec par `execute_arr_plan`) au lieu d'un plan vide
  indiscernable de « aucun arr ne suit ce fichier » ; `apply_deletion` rend
  `(restants, libéré, arr_failed)` ; `_delete_series`/`_delete_movie` rendent
  `(message, arr_ok)`. `arr_ok=False` = bandeau rouge web
  (`core.arr_failure_note`), `arr_ok: false` dans la réponse `/api/delete`.
  Avant, `do_delete` jetait le compte d'échecs : un film dont le retrait
  Radarr avait échoué s'affichait « supprimé » en vert, puis revenait par
  `search-missing`. Une liste arr **vide** (`[]`) reste un plan vide, pas un
  échec : l'arr a répondu.
- **Suppression d'une série SAISON PAR SAISON** (2026-08-30, web + addon
  Kodi). Deux modes, deux boutons distincts dans la modale — jamais une case
  à cocher, l'intention doit se lire dans le bouton cliqué :
  - **normal** (`purge=False`, le défaut) : les saisons choisies partent, la
    série **reste dans Sonarr**, ses saisons supprimées passent en
    `monitored: false` et `monitorNewItems` est **forcé à `"all"`** — c'est
    tout l'intérêt : une saison future arrive quand même.
  - **purge** (`execute_delete_series`, inchangé) : tout part, série retirée.
    **Aucune exclusion de liste, ni ici ni pour un film** (retirée le
    2026-10-26) : aucune liste d'import n'est configurée, elle ne protégeait
    de rien et laissait des dizaines d'entrées oubliées dans les arr. Si une
    liste d'import est un jour ajoutée, les titres purgés pourront revenir.
    **La sélection de saisons est alors ignorée** — purger une
    partie laisserait les saisons gardées dans `library/` sans plus aucun arr
    pour les revendiquer, donc invisibles des trois vues.
  Les deux chemins sont **deux fonctions séparées** (`execute_delete_seasons`
  vs `execute_delete_series`) et non un paramètre : ils ne partagent ni
  l'ordre des écritures Sonarr, ni ce qu'ils balaient, ni ce qu'ils
  promettent.
  **Le plan part des `episodefile`, jamais des dossiers `Season XX` ni des
  torrents.** Pas des dossiers : format configurable, `Specials` pour la
  saison 0, et une série peut n'en avoir aucun. Pas des torrents : mesuré le
  2026-08-30, **164 des 269 `episodefile` (61 %) n'ont plus aucun torrent**
  (Sonarr les retire du client au `seedRatio` 1.5 des indexeurs publics), des
  saisons entières n'existant que comme fichiers `library/`. `core.
  series_episode_files()` **lève** au lieu de dégrader, comme
  `_arr_covered_paths()` : sans elle on ne supprimerait presque rien tout en
  s'annonçant réussi. Elle teste la **forme** (`isinstance(list)`), pas
  `is None` : `arr_api` rend `{}` sur un corps vide (même trou que celui déjà
  refermé dans `_arr_covered_paths`, rouvert ici jusqu'au 2026-09-29).
  **Ordre imposé dans `execute_delete_seasons()`** : `unmonitor` **avant**
  `DELETE /api/v3/episodefile/bulk`. Supprimer un episodefile d'une saison
  encore suivie déclenche la recherche automatique interne de Sonarr (piège
  déjà documenté dans `.claude/docs/arr-pieges.md`) — les deux répondent
  200, rien ne le signalerait
  à l'exécution, d'où un test dédié qui verrouille l'ordre. **Si l'unmonitor
  échoue, `execute_delete_seasons` lève sans rien supprimer** (2026-09-29) —
  avant, il enchaînait le DELETE et ne le signalait qu'après coup, donc une
  fois la recherche déjà relancée. **Vérifié le 2026-09-29** :
  Sonarr répond `202` au `PUT /api/v3/series/{id}`, mais l'écriture est
  appliquée AVANT la réponse (6 allers-retours sur une saison terminée, relus
  sans délai : saison et épisodes déjà à jour, aucune commande de recherche
  lancée). Le piège `202` asynchrone de `qualitydefinition` ne s'applique pas
  ici, l'ordre unmonitor → DELETE tient. C'est **Sonarr**
  qui retire les hardlinks `library/` (et notifie Jellyfin via
  `onEpisodeFileDelete`, seul déclencheur actif ici — pas de `onSeriesDelete`
  sans purge) ; les torrents ne sont supprimés qu'ensuite. Corollaire :
  `do_delete()` traite désormais `FileNotFoundError` en `debug` et non en
  `warning`, le fichier déjà parti étant le cas NORMAL sur ce chemin.
  **Torrent à cheval sur une saison gardée** (pack `S01-S03`) : **conservé**,
  seuls les hardlinks `library/` de la saison choisie partent, donc **aucun
  espace libéré** — d'où `freed_bytes` distinct de `size_bytes` dans le plan
  et dans le résumé Kodi. Rare (0 sur 87 torrents le 2026-08-30) mais pas
  théorique. Un torrent qu'on n'arrive pas à rattacher à une saison connue
  n'est jamais supprimé au jugé.
  **Balayage des fichiers annexes borné au dossier de saison**, déduit des
  `episodefile` — et **rien n'est balayé** si `dirname == series.path` (série
  sans dossiers de saison) : sinon on emporterait toutes les autres saisons.
  Les sidecars (`SIDECAR_EXTENSIONS`) sont comptés à part **pour l'affichage
  seulement** : depuis le metadata writer une saison porte un `.nfo` par
  épisode (21 pour One Piece S23), les lister noierait le seul cas qui mérite
  d'être lu — une vidéo que Sonarr ne revendique pas.
  **Série vidée de son dernier fichier : son dossier part aussi**
  (`series_emptied` / `series_leftover_paths` dans le plan, 2026-09-23). Sans
  ça `prune_empty_dirs_from` butait sur le `tvshow.nfo` du metadata writer et
  laissait un dossier que **personne ne voit** — les trois vues partent des
  torrents ou des objets arr, et le bouton « Fichiers orphelins » tient un
  sidecar pour *couvert* tant que Sonarr connaît la série — mais que
  **Jellyfin, lui, affiche comme une série sans le moindre épisode** (2
  dossiers dans ce cas, dont *Daemons of the Shadow Realm*, encore `continuing`
  avec sa S02 suivie). La série reste suivie dans Sonarr : le mode sans purge
  ne change pas de promesse, seul le dossier disparaît, et Sonarr le recrée au
  prochain import. **Dépend de `createEmptySeriesFolders: false`** côté Sonarr
  (Media Management) : à `true`, son rescan recrée le dossier et le metadata
  writer son `.nfo` dans l'heure, ce nettoyage ne tiendrait pas.
  Deux bornes voulues : rien n'est emporté si la saison choisie **n'avait aucun
  fichier** (on n'efface pas du disque quand on n'a rien supprimé), et **les
  sidecars seulement** — une vidéo que Sonarr ne revendique pas reste un
  orphelin, dont la suppression est un choix humain (bouton « Fichiers
  orphelins »), pas un effet de bord. Elle fait alors échouer le `rmdir`, ce
  qui est le comportement voulu. La liste est **calculée dans le plan et
  rejouée telle quelle** à l'exécution, comme les `season_dirs` et pour la même
  raison : la recalculer après coup emporterait ce qui n'a jamais été annoncé
  à l'écran.
  Corollaire sur `season_directories()` : sa garde « épisodes à plat, on ne
  balaie rien » protège les **autres** saisons — quand la série est entièrement
  vidée il n'y en a plus, et le dossier est balayé (le test qui verrouillait
  cette garde a été réécrit sur deux saisons à plat, son scénario à une seule
  saison décrivant désormais l'autre cas).
  **Rien de ce qui est supprimé ne vient du client** : le POST ne reçoit que
  des numéros de saison (entiers), le plan est recalculé côté serveur, et une
  saison inconnue de Sonarr est **refusée** (`ValueError` → 400 JSON sur
  `/api/`, via un handler dédié : sans lui l'addon Kodi recevait un 500
  `text/plain` sans champ `message`). `/api/delete` a son propre `except
  ValueError` → 400, placé avant son `except Exception` (qui rendait 500).
  Les saisons **sans aucun fichier** ne sont pas proposées dans l'UI (One
  Piece en aligne 22) mais restent acceptées par l'API.
  `purge` est un **paramètre d'URL** et non un champ : les deux boutons
  soumettent le même formulaire, et un champ caché aurait imposé un second
  `<form>` imbriqué dans le premier — invalide en HTML. C'est ce qui a motivé
  l'ajout de **`data-form`** à `clearr.js` (le pied d'une modale Bootstrap est
  un frère de son corps, `closest("form")` n'y trouve rien).
- **Torrents grabés pour une série mais JAMAIS IMPORTÉS**
  (`core.series_grabbed_torrents()`, 2026-09-09) : la purge d'une série les
  emporte désormais aussi. `find_series_torrents()` ne rattache que par hardlink
  sous le dossier de la série — un grab que Sonarr a refusé d'importer
  (« Series title mismatch », numérotation absolue…) n'a aucun fichier
  `library/`, donc aucun `lib_matches`, donc était **structurellement invisible**
  de la vue Séries. Déclencheur : une série purgée depuis clearr, bien retirée de
  Sonarr, laissant **5 torrents et 21,97 Go** derrière elle, visibles de la seule
  vue Torrents. Mesuré dans la foulée sur le catalogue : **14 torrents / 18,4 Go
  sur 6 séries** étaient dans ce cas. Couvre du même coup le torrent dont Sonarr
  a supprimé le fichier après un upgrade en le laissant en seed.
  **Le rattachement vient de Sonarr, jamais du nom** : `GET
  /api/v3/history/series?seriesId=…&eventType=1` (liste plate, non paginée) porte
  `seriesId` **et** `downloadId` = l'infoHash, croisé avec le `hashString` des
  torrents — d'où l'ajout de ce champ aux `fields` de `list_torrents()`.
  Rapprocher des titres serait strictement moins sûr sur un chemin qui supprime
  des fichiers : deux séries homonymes suffiraient à effacer l'une pour l'autre.
  Le filtre `seriesId` est **refait côté client** — celui de `/api/v3/history`
  laisse passer d'autres séries (piège documenté dans
  `.claude/docs/arr-pieges.md`), on ne parie pas sur
  le fait que `/history/series` soit mieux tenu.
  **ORDRE IMPOSÉ : appeler AVANT `DELETE /api/v3/series/{id}`.** Sonarr purge
  l'historique d'une série avec elle ; après le retrait le rattachement n'existe
  plus et la liste revient simplement **vide, sans erreur**. Les appelants
  (`_delete_series` purge) le calculent donc avant et
  concatènent à `matched` — `execute_delete_series` ne les distingue pas, son
  `still_covered` ne lisant que des `lib_matches` (vides ici, volontairement).
  **Best-effort**, contrairement à `_arr_covered_paths()`/`series_episode_files()`
  qui lèvent : un échec fait *rater* des torrents, il n'en fait jamais supprimer
  à tort — bloquer toute la purge pour un complément coûterait plus qu'il ne
  protège.
  **Volontairement absent du chemin saison par saison** : ces torrents
  n'appartiennent à aucune saison connue (aucun `episodefile`), donc
  `execute_delete_seasons` ne peut pas les rattacher — et la preview partielle ne
  les compte pas, sinon elle annoncerait une taille jamais libérée. L'écran de
  confirmation web les liste dans une section à part disant explicitement
  « emporté(s) uniquement par Purger », même règle que les orphelins : ne jamais
  promettre pour un bouton ce que seul l'autre fait.
- Écrit sur mesure plutôt que d'ajouter un service tiers (Decluttarr,
  Removarr...) : aucun ne couvre « suppression Sonarr/Radarr → nettoyage
  automatique du client torrent », trou connu et non résolu de l'écosystème
  *arr (cf. issue ManiMatter/decluttarr#292).
- **ABS = aucune donnée sur le disque, `incomplete/` compris** (2026-09-29,
  `core.has_partial_files`). Un téléchargement en cours n'a rien sous son
  `downloadDir` : Transmission écrit dans `incomplete/`
  (`incomplete-dir-enabled`) en `.part` (`rename-partial-files`) et ne déplace
  qu'à la fin. Il sortait donc ABS, et « Purger les ABS » l'aurait supprimé
  données comprises. `INCOMPLETE_ROOT` suit `TRANSMISSION_INCOMPLETE_DIR` de
  `vpn/docker-compose.yml` : à changer ensemble. Contrôle fait seulement pour
  un torrent déjà sans fichier sous son downloadDir, donc aucun stat de plus
  sur les autres ; pas un critère `percentDone` (un torrent arrêté à 99,9 %
  dont les données ont disparu doit rester ABS). **Dupliqué dans
  `scripts/transmission-stats.py`** (carte « Absents » du dashboard) : porté
  là-bas seulement le 2026-10-05, le dashboard comptait entre-temps chaque
  téléchargement en cours comme absent. Tout changement du critère ABS se fait
  des deux côtés.
- **clearr retire lui-même les symlinks cross-seed** (2026-11-04,
  `core.remove_torrent_and_links`, utilisé par `do_delete`, la cascade des
  enfants et `delete-by-inode`). `delete-local-data` laisse en place le lien
  d'une entrée cross-seed dont la cible a déjà disparu (original supprimé
  juste avant par la cascade, ou retiré par l'arr au `seedRatio` 1.5 des
  publics) — vraisemblablement parce que Transmission teste l'existence en
  suivant le lien. 552 liens morts (80 fichiers seuls, 472 dans 50 dossiers
  de saison) accumulés depuis juillet, purgés à la main le même jour. Ne
  supprime que des symlinks, puis les dossiers vides jusqu'au dossier du
  tracker (exclu). Depuis le passage de cross-seed en hardlink le même jour,
  c'est un filet : un hardlink, lui, est bien effacé par Transmission.
- **Copie cross-seed d'un original Nyaa.si = ABS au ratio 1.5** (constaté le
  2026-11-04 sur *Look Back*) : l'arr retirait l'original public avec ses
  données, le symlink de la copie privée pointait dans le vide. Réglé le même
  jour par `linkType: "hardlink"` dans cross-seed (voir `arr-pieges.md`,
  section cross-seed) ; les symlinks existants ont été convertis.
## Addon Kodi « Supprimer avec clearr » (`kodi/context.clearr`)

- `make kodi-install`, ajouté le 2026-08-05 — détail humain dans
  `kodi/README.md`. Envoie les ids externes + le chemin du titre sélectionné
  à `POST /api/{preview,delete}/{film,series}` de clearr, qui réutilisent les
  mêmes helpers `_delete_series`/`_delete_movie` que les routes web.
- **Transport HTTP, pas la CLI** : `python -m app delete-…` aurait été aussi
  court, mais clearr tourne en conteneur — l'atteindre depuis un client media
  supposerait SSH ou l'utilisateur Kodi dans le groupe `docker`
  (root-équivalent, cf. Socle). Le conteneur écoute déjà et est joignable en
  LAN, l'addon n'a besoin que d'`urllib`.
- **Résolution par id externe puis par chemin** (`_resolve_target`) : Kodi ne
  connaît pas les ids Sonarr/Radarr, seulement les `ProviderIds` que
  jellyfin-kodi recopie depuis Jellyfin. IMDb d'abord, puis TVDB/TMDB. **Un
  id qui matche plusieurs titres renvoie None (404) plutôt que d'en deviner
  un** — c'est une suppression de fichiers.
  Le repli par chemin sert les titres hors arr (Jellyfin sert aussi
  `completed/` comme bibliothèque), et il est **plus discriminant** que les
  ids : deux dossiers peuvent porter le même `tvdbId` (2 saisons téléchargées
  séparément = 2 séries pour Jellyfin) là où la résolution par id refuse — à
  raison — de trancher.
  `core.resolve_media_path()` ne suppose **aucun préfixe commun** (Kodi voit
  le chemin hôte `${DATA_ROOT}/...`, clearr `/data_root/...`, un client
  distant verrait un partage réseau) : il cherche le plus long suffixe de composants qui existe
  réellement sous `completed/` ou `library/`, **2 composants minimum** — sans
  ce plancher, un chemin finissant par `film` résoudrait sur toute la
  catégorie. Introuvable ou ambigu = rien de supprimé.
- **Le repli par chemin s'interdit `library/`** (`is_arr_managed_path`) : un
  titre qui y vit est presque toujours suivi par un arr, supprimer ses
  fichiers sans retirer son entrée le ferait re-télécharger — et ça referme
  du même coup le cas « id ambigu », dont les fichiers sont justement là.
  Message renvoyant vers l'UI web dans ce cas.
- Supprime les torrents **et** les fichiers du dossier qu'aucun torrent ne
  couvre (choix explicite) : sans ça un titre récupéré à la main, sans
  torrent, serait insupprimable depuis Kodi. Aucun appel arr dans ce mode,
  par construction.
- **Routes `/api/preview/...` appelées avant la confirmation** : la boîte
  annonce « 3 torrents — 15,6 Go » et pas seulement le titre, et un titre non
  résolu est signalé *avant* la confirmation. Elles couvrent les deux modes,
  pas seulement le repli — deux comportements selon l'origine du titre
  auraient été plus de code pour moins de cohérence. `orphan_lines()` plafonne
  à 5 noms : la boîte `yesno` de Kodi ne défile pas, au-delà le texte passe
  sous les boutons.
- **Menu contextuel aussi sur une saison** (`DBType=season`, addon `1.1.0`) :
  Kodi n'expose aucun `uniqueid` sur une saison, `season_target()` fait donc
  **deux appels JSON-RPC** (`GetSeasonDetails` → numéro + `tvshowid`, puis
  `GetTVShowDetails` pour les ids de la série). Depuis une **série**, les
  saisons se choisissent dans un `multiselect` alimenté par la **preview
  clearr**, jamais par `VideoLibrary.GetSeasons` : la base Kodi reflète
  Jellyfin, qui peut connaître des saisons que Sonarr n'a pas.
  Confirmation en `yesnocustom` à trois boutons (Annuler / Supprimer /
  Purger) ; **« Purger » n'apparaît que sur une série dont toutes les saisons
  sont sélectionnées** — jamais depuis une saison, jamais sur un film.
  Deuxième preview seulement si la sélection diffère du tout : sinon le
  résumé annoncerait une taille et un nombre de torrents faux.
  `DeleteTarget` gagne `seasons`/`purge`, **`purge=False` par défaut** : c'est
  un changement de comportement pour un appelant qui n'enverrait pas le champ,
  d'où le bump d'`addon.xml` — un addon non réinstallé cesserait silencieusement
  de purger.
- **Dépend de jellyfin-kodi en chemins directs** (`useDirectPaths=1`) : en
  mode addon, Kodi ne connaît qu'une URL `plugin://`, inexploitable — seuls
  les titres suivis par arr resteraient supprimables.
- **Ids lus par JSON-RPC** (`VideoLibrary.Get*Details`, propriété `uniqueid`)
  et non par les InfoLabels `ListItem.UniqueID(imdb)`/`IMDBNumber`, qui ne
  remontent que l'id désigné par défaut alors qu'on veut pouvoir retomber sur
  les autres.
- **Le retrait de la ligne dans Kodi n'est pas fait par l'addon** (option
  choisie par l'utilisateur après comparatif) : Kodi ne réplique pas le disque
  mais la bibliothèque Jellyfin, donc la chaîne est `clearr supprime` →
  `Jellyfin rafraîchit` → `KodiSyncQueue` → `jellyfin-kodi retire`. Un
  `VideoLibrary.RemoveMovie` local aurait fait disparaître la ligne
  instantanément mais désynchronisé la table de correspondance de
  jellyfin-kodi.
  **Aucun `Container.Refresh` à la fin** : la propagation prend **1 min 38 s**
  (chronométré — <1 s côté serveur, puis 65 s de `LibraryMonitorDelay`, 5 s de
  KodiSyncQueue, 25 s avant `LibraryChanged`, 3 s de retrait). Un refresh
  différé de 6 s rerendait strictement la même liste.
- Durées de notification dans `NOTIFICATION_MS`/`NOTIFICATION_ERROR_MS`
  (2,5 s / 5 s) : la suppression est déjà terminée quand elles s'affichent,
  ce n'est qu'un accusé de réception ; l'erreur reste plus longue, elle porte
  une information à lire. À ne pas confondre avec les toasts de jellyfin-kodi
  (`newvideotime`), qui ne viennent pas de cet addon.
- **L'URL de clearr est un réglage d'addon** (`resources/settings.xml`), pas
  une constante : elle contient `${DOMAIN}`, hors de question dans un fichier
  versionné. `make kodi-install` la pré-remplit depuis `.env.shared` et
  **n'écrase jamais un `settings.xml` existant**, Kodi réécrivant lui-même ce
  fichier. Addon **copié** et non symlinké (Kodi refuse un addon dont le
  dossier est un lien sortant de son `addons/`).
- **Film d'un pack** (addon `1.1.1`, 2026-09-29) : `_preview_arr_movie` rend
  `also`, les descriptions du plan arr qui ne concernent pas ce film (autres
  films du torrent, arr injoignable) — même `plan_arr_actions` que
  l'exécution. Compté aussi dans `summary`, seul champ qu'affiche un addon
  plus ancien ; `also_lines()` les nomme dans la boîte (plafond 5). La
  réponse `/api/delete` porte `arr_ok` ; `False` → notification d'erreur.
- **Pas de jeton d'authentification sur ces routes**, décidé explicitement :
  le service est LAN-only et son UI web expose déjà les mêmes suppressions en
  POST sans jeton — à revoir pour les deux ensemble, jamais pour l'API seule.

