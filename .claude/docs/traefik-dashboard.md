# Traefik, dashboard, exposition LAN/WAN

Chargé à la demande depuis `CLAUDE.md`. À lire avant de toucher à
`traefik/`, `dashboard/`, `scripts/generate-dashboard.py`,
`scripts/lan-only-middleware.sh` ou à un label/middleware Traefik.

## Traefik, dashboard, exposition

- **`hsts` et `security-headers` : middlewares partagés, définis une seule
  fois sur le container `traefik` lui-même** (labels sans routeur associé —
  un container avec `traefik.enable=true` peut déclarer un middleware sans
  router pour que d'autres stacks le référencent via `<nom>@docker`). Ne
  jamais redéfinir `stsSeconds`/`customResponseHeaders` en dur dans un compose
  file, toujours `hsts@docker`/`security-headers@docker`. Un routeur qui a
  déjà un autre middleware les combine en liste :
  `sonarr-lan-only@file,security-headers@docker,hsts@docker`.
  - `hsts` : `stsSeconds=15552000`, `stsIncludeSubdomains`, `forceSTSHeader`,
    sur tous les services y compris LAN-only.
  - `security-headers` : `X-Robots-Tag: noindex, nofollow, noarchive`
    (serveur perso, aucun service ne doit être indexé ni appris par un
    crawler d'entraînement IA), `X-Frame-Options: DENY`,
    `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.
    **Seule exception : le routeur `nextcloud`, qui n'a que `hsts@docker`**
    (2026-09-24). Ces valeurs écrasaient celles de `nextcloud/web/nginx.conf`,
    et le contrôle de sécurité de Nextcloud (`SecurityHeaders.php`) compare
    en égalité stricte : `noindex,nofollow` (le `noarchive` en plus suffit à
    échouer) et `sameorigin` (`DENY` casse les iframes same-origin de
    certaines apps). Les en-têtes viennent donc du nginx.conf officiel. Piège
    nginx associé : un `add_header` dans une `location` annule tous ceux du
    bloc `server`, d'où leur répétition dans les deux `location` des assets
    statiques — sinon js/css partent sans aucun en-tête de sécurité. Ne pas
    remettre `security-headers@docker` sur Nextcloud.
  - `rate-limit` : `average=50`, `burst=100` par IP, sur `jellyfin` et
    `seerr` seulement (Nextcloud a son propre anti-bruteforce, les arr et
    transmission sont LAN-only). Limite tout le routeur, pas seulement le
    login — Traefik seul ne sait pas cibler par code de réponse ou chemin.
    Valeurs volontairement généreuses pour ne jamais gêner un usage normal.
  - `compress` (2026-11-13) : réponses texte seulement
    (`includedContentTypes`), sur `clearr` et `dashboard`, dont uvicorn et
    nginx-unprivileged ne compressent rien. À ajouter à tout backend qui ne
    compresse pas lui-même ; inutile sur ceux qui le font déjà (vérifier
    `Content-Encoding` avec `curl -H 'Accept-Encoding: gzip'` d'abord). Pas de risque BREACH tant que la page compressée ne
    porte aucun secret (jeton, cookie de session). Changer ce label = recréer
    `traefik` (`make up STACK=traefik`), donc une coupure de quelques secondes
    de tous les services.
    **C'est ce middleware qui rate-limitait Seerr** quand il passait par le
    domaine public (voir `.claude/docs/arr-config.md`) : y ajouter un
    service qui parle à
    Jellyfin en volume demande d'y penser.
- **HTTP/3 sur `websecure`** (2026-12-11) : `http3.advertisedPort: 443`
  obligatoire (Traefik écoute 8443 dans le conteneur, `Alt-Svc` annoncerait
  sinon un port non publié et le navigateur resterait en h2 sans erreur).
  `443:8443/udp` publié ; buffers UDP de l'hôte via
  `traefik/sysctl-quic.conf` → `/etc/sysctl.d/60-quic-buffers.conf`. Early
  Hints : Traefik relaie les `103` des backends sans réglage, n'en génère
  pas ; aucun backend n'en émet (vérifié le 2026-12-11). Tester h3 : le
  `curl` de l'hôte n'a pas HTTP/3, passer par un navigateur
  (`performance.getEntriesByType('navigation')[0].nextHopProtocol`).
- **TLS 1.3 + ML-KEM seulement** (2026-12-11, `traefik/dynamic/tls.yml`,
  versionné par exception dans `.gitignore`, + `serversTransport` statique
  dans `traefik.yml`). Choix de l'utilisateur, en connaissance de cause :
  **GnuTLS d'Ubuntu n'a pas ML-KEM**, donc GNOME Online Accounts → Nextcloud
  et un client GnuTLS du LAN (via la box) sont cassés ; « si ça exclut des
  bots, c'est gagnant ». Ne pas proposer de rouvrir `X25519` sans demande.
  **Débrayable** par `TLS_PQ_ONLY=0` (`traefik/.env`, 2026-12-27) : `tls.yml`
  est un template Go qui lit la variable. Seul `0` ouvre (fermé par défaut,
  même sur une faute de frappe) ; TLS 1.3 exigé dans les deux cas. Un template
  est rendu commentaires compris : pas de doubles accolades dans ce fichier.
  `serversTransport`, statique donc sans template, reste toujours strict.
  Vérifié : arr → Jellyfin (test de notification), conteneurs OpenSSL 3.5,
  curl de l'hôte (OpenSSL 4). Un client refusé ne laisse **aucune trace** dans
  l'access log (échec avant HTTP). Diagnostiquer un client : capture des
  ClientHello dans le netns de Traefik (`docker run --net
  container:traefik-traefik-1 --cap-add NET_RAW alpine` + tcpdump, sans
  filtre de taille : GRO agrège les segments), groupe `0x11ec` =
  X25519MLKEM768. **GNOME du serveur contourné** : module OpenSSL de
  glib-networking compilé à la main (`~/.local/lib/gio-openssl/`,
  `~/.config/environment.d/60-gio-openssl.conf`, détail `docs/traefik.md`).
  **Kodi du serveur contourné** aussi (2026-12-16, vignettes absentes) :
  `127.0.0.1:8096` dans l'override de Jellyfin + `pathsubstitution` dans
  `advancedsettings.xml`, détail `docs/medias.md`.
  Tester un backend GLib : un `gio cat https://…` passe par gvfsd (son
  environnement à lui), pas par celui du shell.
- **`global.aliasHeadersStrategy: delete`** (`traefik.yml`, 2026-11-13) :
  supprime les en-têtes dont le nom est un alias d'un autre (`_` ou `.` à la
  place d'un `-`), lus comme le vrai par PHP/nginx/WSGI → `X-Forwarded-*`
  falsifiables. `delete` plutôt que `reject` (400) pour ne casser aucun
  client. Fait taire l'avertissement de démarrage de Traefik ≥ 3.6. Remplace
  l'ancien `underscoreHeadersStrategy` (déprécié). Statique : changer =
  `make restart STACK=traefik`.
- **Le dashboard vit sur le domaine nu et `www.${DOMAIN}`**, pas
  `dashboard.${DOMAIN}` : `Host(${DOMAIN}) || Host(www.${DOMAIN})` dans
  `traefik/docker-compose.yml`. Nextcloud est sur `nextcloud.${DOMAIN}` — et
  changer le domaine de Nextcloud n'est pas qu'un label Traefik :
  `trusted_domains`/`overwrite.cli.url` sont dans `config/config.php`
  (persisté, hors compose), à mettre à jour via `occ config:system:set` dans
  le container `app` et **pas** en éditant le fichier à la main, sinon
  Nextcloud rejette le nouveau nom d'hôte (« domaine non fiable »).
- **Le dashboard est accessible en WAN comme en LAN** — les sous-domaines
  qu'il liste sont de toute façon publics via Certificate Transparency dès
  qu'un certificat a été émis, donc restreindre la page n'apportait aucune
  confidentialité réelle. Ne pas proposer d'y revenir sans redemande.
  Les cartes des services LAN-only restent dans le HTML et sont grisées côté
  client par une sonde `<img>` (`onload`/`onerror`, **pas** `fetch`/`XHR` —
  ceux-ci échouent pareil bloqués ou non par CORS, donc ne distinguent pas un
  403 d'un succès). Chemin de la sonde dans `PROBE_PATH` : ne pas supposer
  `/favicon.ico` générique, `transmission-proxy` le redirige vers du HTML.
  **Une carte grisée alors que le conteneur est `healthy` ne vient pas
  forcément du chemin sondé** : le 2026-09-17, les trois arr grisaient parce
  qu'ils redirigeaient tout vers `/login` (voir `trustedNetworks` dans
  `.claude/docs/arr-config.md`) — le dashboard était le symptôme, pas la cause.
  Du 2026-09-29 au 2026-11-16 les arr exigeaient un login même en LAN : leur
  sonde vise donc `/Content/Images/Icons/favicon-32x32.png`, servi sans
  authentification, gardé tel quel depuis (valable dans les deux modes).
  Réflexe de diagnostic : `curl -o /dev/null -w '%{http_code} %{content_type}'`
  sur l'URL `data-probe` de la carte, avant de toucher à `PROBE_PATH`.
  Exclu des moteurs/crawlers par trois voies redondantes (volontaire, couvre
  les crawlers qui ne parsent pas le HTML) : `<meta name="robots">`,
  `dashboard/assets/robots.txt` et l'en-tête `X-Robots-Tag`. Garder
  `robots.txt` à jour dans `dashboard/assets/` (source versionnée), pas dans
  `dashboard/html/` (généré, gitignoré).
- **Les middlewares LAN-only vivent dans le provider `file`, pas dans
  des labels Docker** (`traefik/dynamic/lan-only.yml`, `watch: true`,
  référencés en `<service>-lan-only@file`) — pour
  pouvoir être ouverts au WAN et refermés **sans recréer un seul conteneur**
  (`make switch-lan-only-middleware` : « tester/corriger si je ne suis pas
  chez moi mais que j'ai un accès SSH »). Un label ne peut changer qu'en
  recréant le conteneur qui le porte, ce qui aurait voulu dire redémarrer les
  4 arr + le proxy à chaque aller-retour.
  **Un middleware par service** (2026-10-28, ex-`arr-lan-only` partagé) :
  c'est la seule granularité d'ouverture possible, puisqu'un middleware est
  le même objet pour tous les routeurs qui le citent. `SERVICE=sonarr` ouvre
  sonarr sans clearr. Un service LAN-only qui arrive ajoute `<nom>` à
  `SERVICES` dans le script et `<nom>-lan-only@file` à son routeur.
  **Le middleware est rendu inopérant, pas retiré des routeurs** : seule sa
  plage change, `LAN_CIDR` ↔ `0.0.0.0/0` + `::/0`. **`::/0` n'est pas
  décoratif** — sans lui un client IPv6 resterait bloqué et l'ouverture serait
  silencieusement partielle.
  **Un dossier monté, pas un fichier** : un bind-mount de *fichier* garde
  l'inode qu'il avait au démarrage (voir « Réseau et Docker » dans
  `CLAUDE.md`). Le script
  écrit par `mktemp` + `mv` atomique, pour que Traefik — qui surveille le
  dossier — ne lise jamais un fichier à moitié écrit.
  **Refermeture par un garde cron (`rearm`, toutes les 5 min)**, pas par un
  `sleep 3600` détaché : le cron survit à la déconnexion SSH qui a servi à
  ouvrir et à un redémarrage, ce qu'un processus en arrière-plan ne fait pas —
  et l'oubli est le vrai risque de cette commande. Contrepartie assumée : la
  refermeture tombe entre 60 et 65 min. L'échéance vit dans
  `${DATA_ROOT}/.lan-only-open-until`, son absence = fermé.
  **`ensure` suit le fichier d'état, il ne referme pas aveuglément** : un
  `make up` pendant une fenêtre ouverte recréait le fichier en mode fermé
  alors que le bandeau continuait d'annoncer « ouvert jusqu'à HH:MM » — on se
  croit joignable de l'extérieur alors qu'on ne l'est plus. Il nettoie au
  passage une échéance périmée.
  **Le mode de défaillance est fermé, pas ouvert** : sans
  `traefik/dynamic/lan-only.yml`, Traefik ne résout plus le middleware et les
  routeurs LAN répondent **404**. D'où le `lan-only-middleware.sh ensure` appelé
  par `make up`. `traefik/dynamic/` est versionné par un `.gitkeep` — si
  Docker devait créer le dossier lui-même il le ferait en root sur l'hôte ;
  son contenu est gitignoré, il porte `LAN_CIDR`.
  **Pas de marqueur `.cron-status` pour ce garde** : muet en permanence, il ne
  serait jamais que vert. C'est le **bandeau orange du dashboard**
  (`render_lan_only_banner()`, services ouverts et heure de refermeture) qui porte la
  visibilité, et c'est pour lui que la bascule régénère le dashboard dans les
  deux sens. Il fallait un signal *serveur* : les cartes sont grisées côté
  client par la sonde `<img>`, qui verrait justement ces services répondre.
  **Un service reste classé « Local (LAN) » même fenêtre ouverte** : faire
  basculer les 5 cartes dans « Public » ferait perdre l'information utile
  (« normalement restreint »).
  **Piège du déplacement, à retenir plus généralement : sortir une
  déclaration des labels casse tout code qui la cherchait là.**
  `extract_traefik_services()` déduisait « LAN » de la présence d'un label
  frère `...ipallowlist.sourcerange` — plus de label, plus de détection, et
  les 5 cartes remontaient dans « Public ». Corrigé par
  `lan_middleware_names()`, qui relève les middlewares porteurs d'un
  `ipAllowList` dans le fichier dynamique, la voie par label restant
  acceptée. Penser à `grep` la clé de label retirée avant de conclure.
  Parseur maison (regex) et **pas PyYAML** : `generate-dashboard.py` n'a
  aucune dépendance hors stdlib, c'est ce qui a motivé sa réécriture depuis
  bash+jq — PyYAML est installé ici mais ne le serait pas forcément sur une
  installation neuve.
- **`scripts/generate-dashboard.py`** : vues dans `dashboard/templates/*.html`
  rendues via `string.Template` de la stdlib (substitution `$variable`
  uniquement, **zéro logique dans un template** — boucles, conditions et
  calculs géométriques des jauges restent en Python). CSS/JS en fichiers
  statiques sous `dashboard/assets/`, copiés vers `dashboard/html/assets/`
  comme les logos. **Zéro dépendance hors stdlib**, et `jq` a disparu du
  chemin de génération. Réécrit depuis un bash+jq qui concaténait des
  chaînes ; rester en bash avec `envsubst` avait été envisagé et écarté — les
  boucles restaient aussi pénibles, ce qui était précisément le problème.
- **Mise en page du dashboard réglée au détail près, demandée ainsi — ne pas
  « nettoyer » `.stats-flow`/`.stat-*` dans `dashboard.css` ni réorganiser
  `build_stats_section()` sans redemande.** Points de fond seuls :
  - Toutes les cartes de « Monitoring » sont **à plat dans un seul flux
    flexbox** (`.stats-flow`, `flex-wrap`, largeur fixe par `flex: 0 0 190px`)
    — pas de grille CSS, pas de sous-section titrée. Chaque carte porte son
    propre libellé.
  - Section **masquée par défaut, dépliable via un switch** ; le titre et le
    switch restent toujours visibles, seul `#monitoring-content` est masqué.
    L'état du switch (comme celui de « Tous les trackers ») vit en
    `localStorage` — indispensable, la page est régénérée par cron toutes les
    5 min et l'utilisateur devrait sinon redéplier à chaque rechargement.
  - Les jauges sont du **SVG pur** (`gauge_svg()`/`zone_gauge_svg()`), aucune
    lib JS de graphiques. Jauge de ratio : pas d'arc de remplissage, le fond
    est divisé en 3 zones de sévérité fixes sur l'échelle 0-4, l'aiguille
    pointe sa position. Seuils générique torrenting (rouge `<1`, jaune `1–2`,
    vert `≥2`), **pas** le seuil `seedRatio` d'un indexeur particulier.
  - Jauge de débit cappée sur `speed_scale` = maximum observé sur
    l'historique ~25 h (`historical_max_speed()`), plancher 1 Mo/s — pas une
    capacité de ligne figée en config : le débit VPN réel dépend du pair
    distant et de l'overhead du tunnel, une valeur figée serait fausse dès le
    premier changement de serveur.
  - Seules les valeurs qui signalent une **anomalie** sont colorées dans la
    carte Torrents (rouge si `>0`, sinon vert) : « En erreur », « Absents »,
    et depuis le 2026-08-31 les deux compteurs d'imports. 0 en téléchargement
    n'est pas anormal, contrairement à une erreur. « Actifs » = `status != 0`
    (spec RPC), « surveillés » = tous les torrents présents.
    **« En erreur » exclut une erreur tracker sous embargo daté** (2026-11-17,
    demandé : le cross-seed Gemini « ça débute pas avant le JJ/MM/AAAA à
    HH:MM UTC » jaunissait la carte) jusqu'à la date + 3 h. Seule la date est
    matchée (`EMBARGO_RE`) : formulation changée = recompté, échec sûr. Ne pas
    élargir à « toute erreur d'un torrent cross-seed » (cacherait un
    `Unregistered torrent` ou le plafond de 3 pairs).
    **« Figés à 0 % »** (2026-10-28, demandé ; ajouté pour
    équilibrer les colonnes en 3/3/3) : non en pause, 0 octet reçu
    (`percentDone` et `haveUnchecked` à 0), ajouté depuis plus d'**1 h**
    (`STALLED_ZERO_SECONDS` dans `transmission-stats.py`). Seuil volontairement
    distinct des 24 h de `stalled-torrents.py` : ici un signal, là un retrait
    possible. Coloré et compté dans le voyant comme « En erreur » (orange, rouge
    à 50 % des torrents).
  - **Disposition (2026-11-05, demandée)** : colonne 1 Actifs / En
    bibliothèque / En cross-seed, colonne 2 En pause / En attente / En erreur,
    colonne 3 Absents / Bloqués / Figés à 0 %. Elle remplace le rangement par
    source (torrents / fichiers / imports).
  - **Compteurs d'imports (Bloqués / En attente)** dans cette même carte,
    demandés le 2026-08-31 : nombre de **téléchargements distincts**
    (downloadId) Sonarr+Radarr en `importBlocked`/`importPending`
    (`arr_stuck_imports()`), les mêmes états que `stuck_queue_records()` de
    `scripts/manual-import.py` — **à garder alignés**, ce qui est compté doit
    être ce que `manual-import.py list` sait traiter. **Par downloadId, pas par
    entrée de file** (2026-09-29) : Sonarr crée une entrée par épisode d'un
    même téléchargement, un pack de 12 épisodes affichait « 12 » pour une seule
    chose à débloquer ; `manual-import.py` regroupe de la même façon.
    **`GET /api/v3/queue` masque par défaut les entrées orphelines**, et le
    paramètre qui les réintègre n'a pas le même nom d'un arr à l'autre :
    `includeUnknownSeriesItems=true` (Sonarr) / `includeUnknownMovieItems=true`
    (Radarr). Une entrée devient orpheline dès que son titre quitte le
    catalogue — un download que l'arr voit toujours chez le client alors que la
    série a été retirée — donc précisément un import qui ne se débloquera
    jamais seul. Les deux scripts l'ont ignoré : `arr_stuck_imports()` ne
    passait aucun des deux, `stuck_queue_records()` seulement le volet films.
    5 entrées `importBlocked` sont ainsi restées invisibles des deux, la carte
    affichant un **0 vert** — le faux négatif silencieux que son propre
    docstring dit vouloir éviter. Corrigé le 2026-09-09 (`unknown_param` dans
    `ARR_QUEUE_APPS` et dans `ARRS`). Ne jamais conclure « 0 import bloqué »
    d'une lecture de file sans ces paramètres. Comble un trou de visibilité : un téléchargement fini que l'arr
    refuse d'importer ne se débloque jamais tout seul et ne ressort nulle part
    ailleurs (le 2026-08-29, 5 des 20 titres comptés manquants étaient là).
    **Seule fonction du fichier en tout-ou-rien et pas en best-effort** : un
    arr arrêté ou injoignable affiche « — », jamais le compte de l'autre seul
    — un `0` partiel annoncerait l'absence de l'anomalie même qu'on cherche à
    voir. Colonnes à ~137px une fois à 3 dans une carte restée `stat-span-2`
    (un span-3 aurait décalé la carte tracker et les tâches planifiées, cf. le
    calage en rangées de 4 slots), d'où des libellés courts et un `flex-wrap`
    ciblé dans `.stat-torrents-files`. **Les 9 valeurs de la carte portent un
    `title=` natif** donnant leur définition exacte (généralisé le 2026-08-31
    depuis la seule colonne Imports) : les libellés tiennent en deux mots mais
    aucun ne dit ce qui est compté — « Actifs » est un `status` RPC, « Absents »
    et « En bibliothèque » les marqueurs ABS/BIB de clearr. Ces définitions
    vivent dans `transmission-stats.py` : les reprendre de là, pas les
    réinventer.
    Corollaire assumé du rattachement à cette carte : `vpn/transmission-vpn`
    arrêté remplace tout le bloc par un placeholder, compteurs d'imports
    compris, alors qu'ils ne dépendent que des arr.
  - Indexeurs Prowlarr : liste avec une coche/croix colorée **par indexeur**
    (seule puce, plus de point coloré devant depuis le 2026-11-13) plutôt
    qu'un compte agrégé, pour voir directement LEQUEL est en échec sans
    changer d'écran. `/api/v1/indexer` croisé avec `/api/v1/indexerstatus`
    (vide si tout va bien).
    Nom = lien vers le site (2026-11-29) : champ `baseUrl` de l'indexeur
    (miroir configuré), `indexerUrls[0]` en repli, **http(s) seulement**
    (`indexer_site_url()`) — valeur issue d'une définition tierce, dans un
    href de la page exposée au WAN. Pas de lien plutôt qu'un lien douteux.
- **Carte « Tunnel VPN » (2026-10-20, `render_tunnel_card()`)**, en tête du
  Monitoring, après un tunnel tombé à ~90 Ko/s sans que rien ne le montre
  (route dégradée vers la Belgique, voir `docs/telechargement.md`). Mesures
  par `docker exec` dans `vpn-transmission-vpn-1` : ping, `transmission-remote
  -pt`, API `airvpn.org/api/whatismyip`, âge du processus `openvpn`. Seuils
  dans `TUNNEL_LOSS_PCT`/`TUNNEL_RTT_MS`. **Jamais omise** quand le VPN
  tourne : un ping sans réponse vaut 100 % de pertes, pas une inconnue.
  **Pertes ignorées au-delà de `TUNNEL_BUSY_BPS` (5 Mo/s descendant,
  2026-11-03)** : en plein téléchargement, 10-25 % de pings perdus vers
  1.1.1.1 *et* vers la passerelle du tunnel (10.7.6.1), latence ~25 ms, 0 %
  hors tunnel, `RcvbufErrors` négligeables. C'est la file du serveur vers
  nous, remplie par nos propres flux : pas un défaut. Changer de cible de
  ping n'y fait rien (essayé). Coupure (100 %) toujours jugée.
  **N'afficher que le pays, jamais `server_name`** de l'API : la page est
  publique et le nom du serveur donne l'IP de sortie qui seede. Pas
  d'auto-remédiation derrière (décision du socle), la carte est le signal.
  **Ordre des cartes refait pour la mettre en tête**, puis Disque placé entre
  Ratios et Torrents à la demande : Tunnel, Débits, Indexeurs (2 cases) /
  Ratios, Disque, Torrents / Tâches, Tracker — 12 slots, 3 rangées de 4
  pleines. Tracker et Tâches restent sur une même rangée.
- **Débits et Ratios sur une case chacun (2026-10-20,
  `render_needle_gauge_card()`)** : **une seule jauge à 2 aiguilles** au lieu
  de 2 jauges en `stat-span-2` (1re aiguille neutre, 2e bleue, la pastille
  devant chaque valeur reprend sa couleur). La jauge de débit a perdu son arc
  de remplissage (deux remplissages superposés ne se lisent pas). **Chaque
  aiguille de débit garde sa propre échelle** (max observé sur ~25 h dans ce
  sens) : à échelle commune, l'aiguille montante resterait collée à 0. La
  jauge se lit « près de son max habituel », pas comme une comparaison
  descendant/montant. Indexeurs passés en `stat-span-2`, liste sur 2
  colonnes (`columns: 2`, remplies de haut en bas).
- **Titre en bandeau, contenu centré (2026-10-20, demandé)** : dans chaque
  carte du Monitoring, le 1er enfant (`.stat-label` ou `.stat-header-row`)
  devient un petit bandeau teinté pleine largeur, en haut à gauche ; tout le
  reste est centré horizontalement et verticalement dans l'espace restant
  (marges `auto`, règles `.stats-flow > .stat …` en fin de `dashboard.css`,
  aucun template touché). **Toute nouvelle carte doit donc avoir son titre
  en 1er enfant direct.** Les contenus pleine largeur (colonnes, barres,
  tableau, lignes libellé/valeur) sont listés dans le `:is(...)` qui les
  étire.
  **Même traitement pour les cartes de service Public/Local** : le nom en
  bandeau (`.card > .card-header`), logo, alerte healthcheck et adresse centrés
  dessous. Le nom est donc le 1er enfant de `card-clickable.html` et
  `card-down.html`.
- **Voyant d'état global généralisé (2026-10-20, `render_status_light()` /
  `render_stat_header()`)**, né sur la carte Tunnel VPN. Même échelle
  partout (vert / jaune / rouge pulsé), règle = les couleurs déjà affichées
  dans la carte, libellé en clair en `title=`/`aria-label` :

  | Carte | Rouge | Jaune | Vert |
  |---|---|---|---|
  | Service (Public/Local) | healthcheck en échec | healthcheck en cours (`starting`) | healthcheck OK |
  | Tunnel VPN | voir `tunnel_state()` | ralenti | sain |
  | Indexeurs | tous en échec | au moins un en échec (2026-11-29 : un tracker tombé n'empêche pas les autres de chercher) | tous OK |
  | Tâches planifiées | une tâche en retard/échec | — | toutes à temps |
  | Disques | un disque ≥ 90 % | un disque ≥ 80 % | sinon |
  | Torrents | erreur, absent, import bloqué/en attente > 0 | imports inconnus (« — ») | aucune anomalie |
  | Ratios | total < 1 | total 1–2 | total ≥ 2 |

  **Pas de voyant** sur Débits (un débit n'est ni bon ni mauvais), Ratio par
  tracker (seuils génériques, pas les règles réelles de chaque tracker) ni
  sur une carte de service arrêtée ou un placeholder (arrêt possiblement
  volontaire). Ratios : le total seul, la session repart de zéro à chaque
  redémarrage.
- **Deux sections principales de même rang (2026-11-13, demandé)** :
  « Services » (`section-services.html`, sous-sections Public / Local (LAN) /
  Stack non lancée en `h3.subsection-title`) et « Monitoring », titres
  `h2.main-title` de même taille. Le `h1` « Tableau de bord » est
  `visually-hidden`.
- **Une section vide n'est pas affichée** (plus de placeholder « aucun ») ; la
  section Monitoring ne s'affiche que si `vpn/transmission-vpn` tourne, pas
  seulement si `transmission-stats.py` a réussi — évite un message d'erreur
  générique le temps qu'un conteneur redémarre.
  **En revanche une carte dont la stack est arrêtée montre un placeholder
  « Arrêté »** (`render_stat_placeholder()`, grisé, dans le même gabarit de
  span pour ne pas décaler la mise en page) plutôt que de disparaître
  silencieusement. Cible précisément ce cas : si la stack tourne mais que la
  donnée manque pour une autre raison, comportement best-effort inchangé
  (carte omise). `render_indexers_card()` prend donc `running` en argument,
  pour court-circuiter avant tout appel si `arr/prowlarr` est arrêté.
- **Le dashboard reflète l'état `unhealthy`** (`docker ps --filter
  health=unhealthy`, voyant rouge + avertissement ; le contour rouge du logo a
  été retiré le 2026-10-20, jugé de trop) et est
  régénéré **par cron toutes les 5 min**, pas seulement par `make
  dashboard-refresh` — sinon un service devenu unhealthy resterait affiché
  comme sain arbitrairement longtemps.
- **Onglet ouvert : rechargement auto + verdict « périmé » sur la page
  servie** (2026-10-28). L'ancien contrôle comparait l'horodatage de la page
  *affichée* à l'horloge : un onglet laissé ouvert 15 min annonçait « la
  régénération ne tourne plus », à tort. Désormais, dès 5 min d'âge,
  `dashboard.js` relit `index.html` (`fetch`, `no-store`) chaque minute,
  recharge si son `data-generated` est plus récent, sinon distingue
  « génération en panne » (page servie > 15 min) de « serveur injoignable ».
  Rien quand l'onglet est masqué, `visibilitychange` relance au retour. Les
  switchs survivent au rechargement (localStorage).
- **Une commande d'inspection en échec fait échouer la régénération, elle ne
  rend jamais un état vide** : `docker ps` (`docker_ps_set()`) et, depuis le
  2026-09-29, `docker compose config` (`docker_compose_config()`). Ce dernier
  renvoyait `{}` sur timeout/code ≠ 0/JSON illisible : la stack disparaissait
  de la page, **y compris de « Stack non lancée »**, avec exit 0 et marqueur
  vert. Désormais `RuntimeError` : le dernier `index.html` valide reste servi,
  le surlignage « page périmée » de `dashboard.js` et la tâche au rouge
  signalent la panne. Pas de faux positif sur une stack non configurée :
  `config` réussit sans son `.env` (aucun `${VAR:?}` dans les compose). À
  l'inverse les cartes de données (Prowlarr, Transmission…) restent
  best-effort : une réponse inattendue omet la carte, jamais la page —
  `prowlarr_indexer_health()` vérifie donc qu'il reçoit une **liste** (une
  erreur Servarr arrive en objet `{"message": …}`, qui passe `json.loads` et
  faisait planter toute la régénération sur `AttributeError`).
- **Écritures atomiques à nom de temporaire unique** (`write_atomically()` :
  `mkstemp` dans le même dossier + `os.replace`, `chmod 644` sinon nginx lit
  un 0600 en 403). Deux régénérations tombent ensemble (tick */5 et `rearm`) :
  un temporaire au nom fixe (`index.html.tmp`) publiait une page tronquée et
  faisait planter l'autre run. Même course dans `copy_assets()`, qui vidait
  `logos/` avant de le recopier (logos absents le temps de la copie) : il
  copie désormais fichier par fichier puis ne retire que les fichiers sans
  source, en épargnant les temporaires d'un run concurrent. Remplacer un
  fichier est sans risque ici : c'est le **dossier** `dashboard/html/` qui est
  monté dans nginx, pas des fichiers ; ne jamais renommer ce dossier lui-même
  (le montage suivrait l'ancien inode).
- **Stats Transmission visibles WAN et LAN**, sans gating : ce sont des
  chiffres agrégés en snapshot, pas un accès de contrôle au client — voulu
  explicitement. `scripts/transmission-stats.py` sort le JSON consommé par le
  générateur. Ratio session = `current-stats` (remis à zéro à chaque
  redémarrage du daemon, donc « depuis l'uptime ») ; ratio total =
  `cumulative-stats`. `${DATA_ROOT}/.transmission-stats-history.jsonl` ne sert
  plus qu'à l'échelle des jauges de débit (rétention ~25 h).
  Un torrent multi-tracker compte dans **chaque** tracker auquel il annonce
  (impossible de départager l'upload par tracker côté RPC) : le ratio par
  tracker reste correct individuellement, mais la somme peut dépasser le
  volume réel total.
  Ratio calculé côté Transmission, peut différer du ratio compté par chaque
  tracker (leur propre comptage d'annonce fait foi). Pas de lecture directe
  des ratios de compte sur les trackers privés — Prowlarr n'expose aucune
  notion de compte, il faudrait un scraper dédié par tracker. Reporté.
- **Carte « Tâches planifiées »** : une ligne par tâche de `scripts/crontab`,
  point vert si elle a tourné avec succès il y a moins de temps que
  l'intervalle attendu de son cron, rouge sinon. Deux mécanismes de détection :
  - **Sauvegarde restic** : les deux à la fois. L'âge réel du dernier
    snapshot (`restic snapshots --latest 1 --no-lock`) : un marqueur seul ne
    prouve pas qu'un snapshot existe. Et le marqueur `backup`, écrit par
    `backup.sh` lui-même : l'âge seul est resté vert 4 semaines alors que
    `check` et `prune` échouaient. `--no-lock` obligatoire (voir `backup.md`).
  - **Les autres** : leur ligne de `scripts/crontab` écrit
    `date +\%s > __DATA_ROOT__/.cron-status/<nom>` en fin de chaîne `&&`
    (donc jamais atteint si une étape échoue) ; `cron_marker_age_seconds()`
    compare à l'intervalle de `SCHEDULED_TASKS`, codé en dur par tâche
    plutôt qu'un parseur générique d'expression cron — trop peu de tâches
    pour qu'une abstraction simplifie quoi que ce soit.
  **Ne jamais écrire un chemin, un uid ou `DATA_ROOT` en littéral dans
  `scripts/crontab`** : `make cron-install` substitue `__REPO_ROOT__`,
  `__PUID__` et `__DATA_ROOT__` depuis ce checkout et `.env.shared` (cron ne
  charge pas `.env.shared` lui-même), et le `sed` réécrit **tout** le fichier,
  commentaires compris — ne pas y épeler ces valeurs même en commentaire.
  **La composition de la liste ne dépend jamais de la disponibilité d'un
  marqueur** : une tâche sans marqueur est affichée **en rouge, pas absente**.
  En revanche une tâche liée à une **stack arrêtée est absente** — rouge
  serait un faux signal d'échec pour un arrêt volontaire. D'où un 4e élément
  dans `SCHEDULED_TASKS` : la liste des services `<project>/<service>`
  requis. Ce filtrage est un affichage, pas une garantie : le vrai fix est
  côté cron (`require-running.sh`).
- **Marge de 20 % (`CRON_MARKER_SLACK = 1.2`)** sur l'intervalle attendu de
  chaque tâche, et sur `BACKUP_MAX_AGE_DAYS` : sans marge, un marqueur comparé
  pile à l'intervalle du cron passe rouge dès que la génération tombe dans les
  dernières secondes avant le tick suivant (jitter du scheduler, ou un
  `dashboard-refresh` manuel hors cycle) alors que la tâche tourne
  normalement.
- **`scripts/require-running.sh <project>/<service> [...]`** : exit 0
  seulement si chaque service listé a un conteneur `running`. Deux usages —
  en tête de chaîne `&&` dans `scripts/crontab` (silencieux plutôt qu'un
  échec répété toutes les 5 min contre une stack arrêtée), et dans
  `scripts/backup.sh` pour rendre le dump Nextcloud **best-effort plutôt que
  fatal** : sous `set -e`, un `nextcloud` arrêté faisait échouer TOUT le
  script (aucun manifeste, aucun `restic backup`). Le `nextcloud-db.sql` d'un
  run précédent est **supprimé** du staging plutôt que laissé si le dump est
  sauté — un vieux dump re-sauvegardé comme s'il était frais serait pire
  qu'une sauvegarde manquante.
  Pas de gating équivalent sur la sauvegarde restic elle-même : c'est une
  sauvegarde globale, pas le cron d'un seul service.

- **Couleurs de thème = tokens sur `:root`** (2026-11-13) : toute couleur qui
  diffère entre clair et sombre est une variable définie dans le `:root` de
  `dashboard.css` et redéfinie dans **son unique** `@media
  (prefers-color-scheme: dark)`. Ne pas rouvrir un bloc sombre par composant.
  `<meta name="color-scheme">` dans `page.html` évite le flash blanc des
  rechargements automatiques en mode sombre.
- **Accessibilité acquise, à ne pas défaire** (revue du 2026-11-13) : switchs
  en `role="switch"` avec un nom qui dit ce qu'ils activent (« Trackers
  privés » en `aria-hidden`), tableau des trackers dans un conteneur
  `tabindex="0" role="region"` (défilement clavier sur mobile) avec noms en
  `<th scope="row">`, `role="list"` sur les `.status-list` (Safari retire la
  sémantique de liste sous `list-style: none` + `flex`), `<main>` autour des
  sections, `fetch` de la sonde de fraîcheur borné à 10 s.
- **Définitions au téléphone : bouton « i » + popover** (2026-11-13,
  demandé, `render_info_tip()` / `info-tip.html`). Toute valeur qui porte un
  `title=` de définition (Torrents, Tunnel VPN, légendes des jauges, tâches
  planifiées) a aussi son bouton, **placé avant le libellé** (alignés en
  colonne, demandé), **visible seulement en
  `(hover: none) and (pointer: coarse)`** — `hover: none` seul attrape aussi
  un navigateur sans pointeur (Chrome headless l'affichait). `popover`
  `auto`, pas `hint` (absent de Safari iOS) ; bulle centrée, pas d'ancrage
  CSS (trop peu répandu) ; aucun polyfill ni CDN. La bulle n'est affichée
  que par `.info-tip:popover-open` : sans support popover elle reste cachée
  et le bouton n'apparaît pas (`@supports selector(:popover-open)`). Ids
  `info-tip-N` uniques par rendu (`itertools.count`). **Une nouvelle valeur
  avec définition passe par `render_stat_item(title=…)`** pour avoir les deux.
- **Titres des cartes du Monitoring en `<h3 class="stat-label">`**
  (2026-11-13, demandé) : `stat-header.html`, `stat-placeholder.html`,
  `tracker-card.html`. `h3.stat-label` neutralise marges et graisse du
  navigateur, rendu identique à l'ancien `<span>`.

## Page de veille (`traefik/veille/`, routeur `veille`)

- **Aucun `allownonrunning`** : un conteneur arrêté fait disparaître son
  routeur, et le routeur `veille` (`priority=1`) prend la suite. Traefik ignore
  un conteneur pas encore `healthy`, donc la page reste jusqu'au bon moment ;
  d'où `start_interval` sur les healthchecks (sinon 30 s d'attente pour rien).
- **`tls=true` sans `certresolver`** : le certificat du service est déjà dans
  `acme.json`. Avec un resolver, une règle à deux `Host()` pourrait demander un
  certificat commun de plus.
- **Service LAN-only = routeur `veille-<service>` à lui**, avec
  `<service>-lan-only@file` : sur le routeur `veille`, public, n'importe qui le
  réveillerait depuis internet. `test_veille.py` le vérifie.
- **`/_veille/sonde.svg`** : image sondée par la carte endormie (grisée depuis
  le WAN). Un service qui la sert aussi (Minecraft) garde la même sonde éveillé.
- **Page en 503** : la sonde Komga de clearr attend 200 + JSON, elle conclut
  « arrêté » sans rien réveiller.
- **`docker compose -p <stack> start|stop` sans fichier** dans `veille.py` :
  seule exception à « toujours `make` ». Compose relit les labels, ne recrée
  rien et n'a pas besoin des `.env`.
- **Juste après un arrêt, 1 à 2 s de réponse vide ou en erreur** : bascule des
  routeurs Traefik, pas un bug de la page.

## socket-proxy

- **Non-root depuis le 2026-12-08** : `user: "99:99"` + `group_add:
  ${DOCKER_GID}` (`.env.shared`, `:?` pour échouer net s'il manque). Les
  tmpfs `/run` et `/tmp` portent `uid=99,gid=99` : l'entrypoint y écrit la
  config rendue et le pidfile. Ne pas revenir à root pour « simplifier ».
- Seul conteneur à monter `docker.sock` (`:ro`), sur un réseau `internal`
  que seul Traefik rejoint. L'avertissement `missing timeouts for backend
  'docker-events'` vient du modèle de l'image : ne pas le corriger.
