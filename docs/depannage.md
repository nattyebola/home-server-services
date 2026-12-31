[← Accueil](../README.md) · **Dépannage**

# 🩺 Dépannage

Chaque page thématique a sa section « Pièges connus ». Celle-ci part du
**symptôme** et renvoie à la bonne page, puis regroupe les pièges Docker qui
touchent toutes les stacks.

## Par symptôme

| Symptôme | Cause probable | Voir |
|---|---|---|
| Komga ou Ernest **arrêté** (`Exited (143)`), page « est en veille » | normal : aucune requête depuis 1 h. Cliquer sur « Réveiller », ou `make reveil STACK=…` | [Mise en veille](exploitation.md#mise-en-veille) |
| Le réveil **traîne jusqu'à 1 min** ou n'aboutit pas | unité `server-veille.path` inactive (`systemctl --user status server-veille.path`, `make veille-install`) : le cron prend le relais ; échec : `${DATA_ROOT}/.veille/veille.log` | [Mise en veille](exploitation.md#mise-en-veille) |
| Un service **ne se met jamais en veille** | `make veille` donne son inactivité ; bloquée à 0 min, il se dit occupé : `make veille STACK=…` dit pourquoi (tour d'Ernest resté `running`, joueur connecté, jeu muet) | [Mise en veille](exploitation.md#mise-en-veille) |
| Carte **Sauvegarde restic en rouge**, `ernest n'a pas pu être réveillé` dans `sauvegarde/backup.log` | Ernest en veille n'a pas redémarré : le reste est sauvegardé, pas sa base. `make reveil STACK=ernest`, puis `make backup` | [Mise en veille](exploitation.md#mise-en-veille) |
| Carte **Sauvegarde restic en rouge**, `repository is already locked` dans `sauvegarde/backup.log` | verrou restic orphelin : `check` et `prune` refusés, le snapshot passe quand même | [Sauvegarde](sauvegarde.md#pièges-connus) |
| Un client (GNOME en ligne, Evolution, script, appli) échoue sur **`Handshake failed`** / `curl: (35)`, le navigateur marche | Traefik n'accepte que TLS 1.3 + ML-KEM ; la bibliothèque TLS du client (GnuTLS, OpenSSL < 3.5) ne l'a pas | [Traefik](traefik.md#tls--13-et-post-quantique-uniquement) |
| **Kodi sans vignettes** sur les titres récents (présentes dans Jellyfin), `FillBuffer … SSL connect error(35)` dans `~/.kodi/temp/kodi.log` (`Stat` seul : bruit normal) | GnuTLS de Kodi refusé par Traefik : port local `127.0.0.1:8096` ou substitution d'URL absents | [Médias](medias.md#images--en-local-sans-traefik) |
| Téléchargement fini, **jamais importé**, aucune erreur | remote path mapping absent, ou entrée `importBlocked`/`importPending` dans la file | [Téléchargement](telechargement.md#pièges-connus-1) |
| Les arr **redemandent un login** depuis le LAN | `trustedNetworks` ne couvre plus le réseau d'où Traefik les joint (`traefik-restricted`), ou arr pas redémarré après `make arr-overrides` | [Téléchargement](telechargement.md) |
| Jellyfin **ne se rafraîchit plus** après un import, test de la connexion Jellyfin en échec | alias `jellyfin.<DOMAIN>` absent de Traefik (recréé sans), ou port 443 au lieu de **8443** | [Architecture](architecture.md#réseaux) |
| `make check-isolation` en échec sur un conteneur exposé | un arr ou clearr a rejoint `traefik-public`/`vpn-internal` : le retirer, sinon repasser les arr en `enabled` | [Architecture](architecture.md#réseaux) |
| Torrent à **0 % depuis des jours**, toujours « en téléchargement » dans Sonarr/Radarr | tracker en erreur (403), aucun seeder ou métadonnées jamais reçues : l'arr ne le passe jamais en échec. le cron horaire le fait remplacer après 24 h s'il n'a aucune donnée, `make stalled-torrents` le liste ; compteur « Figés à 0 % » du dashboard | [Téléchargement](telechargement.md#pièges-connus-1) |
| Tâche **« Torrents bloqués » en rouge**, journal `réseau : aucune annonce tracker réussie depuis 2 h` | VPN ou connexion coupé : aucun torrent ne parle à son tracker. Le cron ne retire rien pendant la coupure ni dans les 24 h suivantes ; voir l'état du conteneur `vpn-transmission-vpn-1` | [Téléchargement](telechargement.md#pièges-connus-1) |
| REPACK grabé puis refusé à l'import (« Not a Custom Format upgrade ») | `downloadPropersAndRepacks` revenu à `preferAndUpgrade` ; relancer `make arr-overrides` | [Téléchargement](telechargement.md#pièges-connus-1) |
| Entrée bloquée en file, « Episode/Movie file already imported », épisodes pourtant présents | import fait, file jamais vidée : pas un doublon. Retirer de la file sans supprimer le torrent (skill `manual-import`, famille « déjà importé ») | [Téléchargement](telechargement.md#pièges-connus-1) |
| Un titre « manquant » depuis des semaines | Sonarr/Radarr ne re-cherchent jamais seuls ; ou il est bloqué dans la file. Skill `sans-fichier` | [Téléchargement](telechargement.md#ce-que-le-dépôt-configure) |
| Fichier en bibliothèque **mauvais** (mauvais épisode, sous-titres, pas de VF), jamais corrigé | « jamais d'upgrade » : même un REPACK correctif est rejeté. Skill `remplacer-release` | [Téléchargement](telechargement.md#pièges-connus-1) |
| Anime **`MULTi` sans audio français**, compté comme VF | groupe pas encore dans la liste noire des MULTi (accepté par défaut). Skill `multi-groupes` pour l'exclure, puis `remplacer-release` ; `/server-report` le détecte | [Téléchargement](telechargement.md#règles-de-sélection) |
| Série sortie d'un bloc, **aucun épisode** | seules des releases en pack de saison existent, la recherche par épisode ne les voit pas ; `search-missing` cherche la saison au passage suivant | [Téléchargement](telechargement.md#pièges-connus-1) |
| Imports **en copie** au lieu de hardlinks, disque qui se remplit | deux bind-mounts séparés, ou `library/` sur un autre disque | [Téléchargement](telechargement.md#hardlinks--un-fichier-deux-chemins) |
| Film grabé par Radarr **à la racine de `completed/`** au lieu de `completed/radarr/`, « inconnu » dans clearr | `movieDirectory` vide dans le client Transmission de Radarr (Radarr 7 n'ajoute plus la catégorie au dossier) ; `make provision` | [Téléchargement](telechargement.md#pièges-connus-1) |
| Le **même torrent regrabé** en boucle | custom format qui matche le titre du post mais pas le nom de fichier | [Téléchargement](telechargement.md#pièges-connus-1) |
| Torrent **ABS** dans clearr juste après un import manuel | `ManualImport` sans `downloadId` : fichier déplacé, pas hardlinké | [Téléchargement](telechargement.md#pièges-connus-1) |
| Recherches cross-seed toujours à `Found 0 torrents` | ID d'indexeur obsolète dans `CROSS_SEED_INDEXER_IDS` | [Téléchargement](telechargement.md#cross-seed) |
| Indexeur en `429` / « API Request Limit reached » | souvent le backoff d'échec de Prowlarr, pas un quota | skill `indexer-quota` |
| `429` en rafale juste après l'ajout d'un anime | la recherche initiale d'une longue saison part épisode par épisode (des centaines de recherches) | [Téléchargement](telechargement.md#pièges-connus-1) |
| Plus de DNS ni de ping dans `transmission-vpn`, `rtnl: generic error (-101)` | conteneur attaché à un 2e réseau, ou `LOCAL_NETWORK` mal réglé | [Téléchargement](telechargement.md#vpn--transmission) |
| Carte « Tunnel VPN » : **10-25 % de pertes** pendant un téléchargement, latence normale | file du serveur AirVPN remplie par notre propre téléchargement : normal, pertes non jugées au-delà de 5 Mo/s | [Téléchargement](telechargement.md#pièges-connus) |
| Tunnel VPN (Transmission, proxy `:8118`) **très lent**, ping de plusieurs secondes, `bad packet ID` dans les logs | route dégradée entre le FAI et le pays AirVPN : redémarrer ne suffit pas, changer l'ordre des `remote` | [Téléchargement](telechargement.md#choix-du-serveur-airvpn) |
| Tous les torrents **Gemini** en erreur `You already have 3 peers on this torrent` | IP de sortie VPN changée plusieurs fois de suite (`vpn-bench`) : anciens pairs pas encore expirés ; attendre 1 h 30 à 3 h | [Téléchargement](telechargement.md#pièges-connus) |
| Torrent cross-seed **Gemini** en erreur `Cross-Seed : va boire ton café, ça débute pas avant le …` | Gemini bloque le cross-seed d'une release récente jusqu'à la date indiquée ; rien à faire, il repart seul ; ignoré par le dashboard jusqu'à la date + 3 h | [Téléchargement](telechargement.md#pièges-connus) |
| `vpn-webproxy-1` **arrêté après un redémarrage de la machine** (`Exited (128)`), `failed to bind host port <IP LAN>:8118/tcp: cannot assign requested address` | Docker a démarré avant que la carte réseau ait son IP ; il ne réessaie pas | [Installation](installation.md#docker-et-lip-du-lan-au-démarrage) |
| `vpn-webproxy-1` **`Up (unhealthy)`**, proxy injoignable, logs `recv() failed (111: Connection refused) while resolving, resolver: 127.0.0.11:53` ; `docker inspect` ne montre aucun réseau | relancé par `docker start`/`restart` après l'échec ci-dessus : conteneur démarré sans endpoint réseau, `make up` n'y touche plus | `docker rm -f vpn-webproxy-1 && make up STACK=vpn` ([détail](installation.md#docker-et-lip-du-lan-au-démarrage)) |
| `transmission-vpn` ne démarre pas / ne route rien | module `ip_tables` absent sur l'hôte | [Installation](installation.md#prérequis) |
| `Connection refused` vers un tracker qui répond ailleurs | DNS du FAI qui renvoie `127.0.0.1` | [plus bas](#dns-du-fai-menteur) |
| Nouveau conteneur **sans routeur Traefik**, `socket-proxy` en `Restarting` | `DOCKER_GID` absent ou faux dans `.env.shared`, ou tmpfs du `socket-proxy` pas à l'uid 99 | [Traefik](traefik.md#pièges-connus) |
| Dashboard surligné **« périmé »** | régénération en échec (`docker ps` ou `docker compose config`), voir `dashboard/refresh.log` | [Traefik](traefik.md#pièges-connus) |
| Dashboard « périmé », `env file … not found` dans `dashboard/refresh.log` | stack avec `env_file: .env` jamais configurée sur l'hôte ; ignorée depuis le 2026-10-08 si elle a un `.env.example` (`--no-interpolate`), sinon créer son `.env` | [Traefik](traefik.md#pièges-connus) |
| Carte **grisée** sur le dashboard alors que le service est `healthy` | chemin de sonde qui redirige vers `/login` (arr : sonder `/Content/…`) | [Traefik](traefik.md#le-dashboard) |
| Les 5 services LAN répondent **404** | `traefik/dynamic/lan-only.yml` absent | [Traefik](traefik.md#pièges-connus) |
| Certificat resté en échec | Traefik ne retente pas seul | [Traefik](traefik.md#pièges-connus) |
| Titre mal identifié dans Jellyfin/Kodi, ou insupprimable depuis Kodi | `.nfo` absent ou ancien : rescan côté arr, puis « Identifier » dans Jellyfin | [Médias](medias.md#des-titres-bien-identifiés--les-nfo) |
| Épisode rangé dans la **mauvaise saison** | Jellyfin lit la saison dans le nom de fichier | [Médias](medias.md#des-titres-bien-identifiés--les-nfo) |
| Titre ou saison supprimé du disque, **toujours dans Jellyfin/Kodi** | c'était le dernier contenu d'un dossier de bibliothèque : Jellyfin saute les dossiers vides | [Médias](medias.md#pièges-connus-jellyfin) |
| Jellyfin : toutes les connexions notées depuis `172.18.0.x` | `KnownProxies` résolu sur une ancienne IP de Traefik | [Médias](medias.md#pièges-connus-jellyfin) |
| Jellyfin mal rafraîchi après un import, `401` dans les logs arr | forme d'authentification refusée par Jellyfin 12 | [Médias](medias.md#pièges-connus-jellyfin) |
| Seerr en crash `EACCES` en boucle | dossier de config créé en root | [Médias](medias.md#pièges-connus) |
| `make check-isolation` : `seerr-seerr-1 -> arr-prowlarr-1 … attendu=fermé obtenu=ouvert` | Seerr remis sur `arr_default` | [Médias](medias.md#pièges-connus) |
| Seerr propose de redemander un titre déjà là | pas de bibliothèque Jellyfin sur `library/` | [Médias](medias.md#seerr) |
| Seerr montre un anime en **une seule saison**, ou sa demande récupère la plus ancienne | métadonnées anime sur TMDB au lieu de TVDB | [Médias](medias.md#pièges-connus) |
| clearr : bandeau rouge après une suppression, ou **tous** les torrents « absent » | arr injoignable au moment de la suppression ; données Transmission non montées | [clearr](clearr.md#pièges-connus) |
| clearr : « Pas de réponse de clearr » après une suppression | connexion coupée pendant la suppression : elle a pu avoir lieu | [clearr](clearr.md#pièges-connus) |
| clearr : un onglet (BD, Séries, Animés, Films) a disparu | son service (Komga, Sonarr, Radarr) ne répond pas ; cache de 30 s après un `make up` | [clearr](clearr.md#pièges-connus) |
| Un port paraît ouvert au WAN quand on teste depuis le serveur | `/etc/hosts` fait résoudre le domaine vers l'IP LAN | [Installation](installation.md#hôte--etchosts) |
| Un service plante en boucle sur `Permission denied` / `EACCES` au premier démarrage | dossier de données créé en root par Docker (démarré sans `make up`) | [plus bas](#arborescences-fantômes-en-root) |
| Minecraft : **version incompatible** ou connexion refusée | client dans une autre version que `VERSION`, ou serveur éteint (c'est son état normal) | [Minecraft](minecraft.md) |
| Minecraft : un joueur se retrouve avec un **inventaire vide** | pseudo différent (majuscules comprises), ou `ONLINE_MODE` repassé à `TRUE` | [Minecraft](minecraft.md#pièges-connus) |
| `minecraft-server-minecraft-1` `Exited` : après un **redémarrage de la machine** ou 30 min sans joueur | voulu, il est en veille : un clic sur sa carte le réveille. Absent (après `make down`) : `make up STACK=minecraft-server` | [Minecraft](minecraft.md) |
| BD illisible dans Komga | `.cbr` en RAR5 ou archive « solid » | [Komga](komga.md#pièges-connus) |
| Nextcloud ou Transmission en **502** juste après un `make up` | un relais nginx garde l'ancienne IP du conteneur recréé derrière lui (corrigé le 2026-09-29 : `restart: true` sur `nextcloud/web`, résolution dynamique sur `vpn/proxy` et `vpn/webproxy`) | [Nextcloud](nextcloud.md#pièges-connus) |
| Plus de nouveaux articles dans **Nextcloud News**, aucune erreur | `useCronUpdates` à faux : le job horaire sort sans rien faire | [Nextcloud](nextcloud.md#pièges-connus) |
| Nextcloud en erreur interne après une restauration ou un renommage du service Postgres | `dbhost` de `config.php` pointe encore vers l'ancien nom (`db-next`) | [Nextcloud](nextcloud.md#pièges-connus) |
| Avertissements de sécurité dans l'admin Nextcloud | `security-headers` remis sur son routeur | [Nextcloud](nextcloud.md#pièges-connus) |
| Une tâche cron « réussit » à la main mais pas sous cron | `%` non échappé | [Exploitation](exploitation.md#tâches-planifiées) |
| Un `.env` modifié « pas pris », puis appliqué plus tard sans raison apparente | `make restart` ne recrée pas ; la commande compose suivante sur la stack le fait | [plus bas](#env-modifié-conteneur-recréé--tout-seul--plus-tard) |
| Un réglage arr corrigé « déjà à jour » alors qu'il a dérivé | écriture Servarr asynchrone (`202`) | [Téléchargement](telechargement.md#pièges-connus-1) |
| Un épisode ou film sorti n'est **pas grabé** pendant 24 h, ou reste manquant | délai de 24 h voulu ; au-delà, aucune release n'annonce le français (`VOSTFR minimum`) | [Téléchargement](telechargement.md#règles-de-sélection) |
| `ernest-worker-1` **redémarre en boucle**, `Undefined column` dans ses logs | migrations Doctrine pas appliquées : `scripts/ernest-update.sh post`, puis `docker restart ernest-worker-1` | [Ernest](ernest.md#pièges-connus) |
| Un fichier sans français (ou sous les règles) n'est **jamais remplacé** | plus aucun upgrade depuis le 2026-10-07 : à remplacer à la main | [Téléchargement](telechargement.md#pièges-connus-1) |
| Un contenu pour enfant grabé en VOSTFR | requête Seerr partie avant la bascule nocturne du tag vers le profil `… VF` | [Téléchargement](telechargement.md#comment-les-profils-les-appliquent) |
| Steam Big Picture sur tty3 : clavier en **QWERTY**, touches volume/luminosité sans effet, ou pas de copier-coller avec GNOME | gamescope ne reprend ni la disposition, ni les touches multimédia, ni le presse-papiers de GNOME | [`steam-tv/`](../steam-tv/README.md#pièges-connus) |
| Jeu sur tty3 : plus de son ou plus de manette après l'overlay Steam (Maj+Tab, bouton Steam) | l'overlay prend le focus, le jeu se croit en arrière-plan et ne reprend pas | [`steam-tv/`](../steam-tv/README.md#pièges-connus) |
| Steam ne s'ouvre pas dans GNOME, ou Big Picture figé au retour sur tty3 | Big Picture est gelé hors de tty3 pour économiser ~25-30 W de GPU | [`steam-tv/`](../steam-tv/README.md#pause-hors-de-tty3) |
| `pipewire-pulse` occupe plusieurs Go (OOM, Transmission et arr bousculés), ou jeu muet au retour sur tty3 | jeu gelé hors de tty3 dont le flux audio tourne encore | [`steam-tv/`](../steam-tv/README.md#son-des-jeux-gelés) |

## Pièges Docker transverses

### Bind-mount de fichier figé sur l'ancien contenu

Un bind-mount de **fichier** suit l'inode capturé au démarrage, pas le chemin.
Si le fichier hôte est *remplacé* (éditeur qui réécrit, `mv`, génération par
script), le conteneur continue de lire l'ancien, alors que `docker inspect`
montre le bon chemin. **`make restart STACK=…`** suffit. Quand un fichier
doit pouvoir être remplacé à chaud, monter son **dossier** (c'est le cas de
`traefik/dynamic/`).

### `.env` modifié, conteneur recréé « tout seul » plus tard

`make restart` redémarre un conteneur **sans le recréer** : il garde
l'environnement de sa création. Une valeur modifiée dans un `.env` de stack
n'est donc pas appliquée. La première commande compose qui touche ensuite
ce service voit l'écart et le recrée (un `make update`, un `make rebuild`…).
Jusqu'au 2026-10-07, c'était le sync recyclarr de minuit pour Sonarr et
Radarr. Rien de cassé, la config en attente s'applique.

> [!TIP]
> Après avoir modifié un `.env` : `make up STACK=…`, pas `make restart`.

Sonarr et Radarr ne lisent plus `arr/.env` en entier (2026-10-06) : seule
`CROSSSEED_API_KEY` leur est passée. Une édition des passkeys d'indexeurs
ne les touche donc plus.

### Pas de montage sous un parent en lecture seule

Docker ne peut pas créer un point de montage à l'intérieur d'un montage `:ro`
(`mkdirat … read-only file system`). Solution : un seul montage, ou deux
montages côte à côte. Rencontré sur cross-seed et sur le dashboard.

### Hardlink refusé entre deux montages du même disque

`link()` échoue en `Cross-device link` dès que source et destination sont sur
deux bind-mounts distincts, **même s'il s'agit de la même partition** (et même
si `stat` affiche le même `st_dev`). D'où le montage unique
`${DATA_ROOT}:/data_root`, voir [Téléchargement](telechargement.md#hardlinks--un-fichier-deux-chemins).

### Secret « introuvable » avec `cap_drop: ALL`

Sans `CAP_DAC_OVERRIDE`, root dans le conteneur ne lit plus un fichier `600`
appartenant à l'utilisateur de l'hôte. Beaucoup d'outils rapportent alors
« fichier absent ». Solution : `user: "${PUID}:${PGID}"`. Ne jamais élargir
les permissions du secret, ni assouplir le `cap_drop`.

### Arborescences fantômes en root

Un chemin d'exemple non remplacé dans un override, ou un dossier monté qui
n'existe pas encore, est créé par Docker **en root**. Les services non-root
crashent alors en `EACCES`. `make up` crée à
l'avance **tous** les dossiers montés sous `DATA_ROOT` et sous le dépôt
(`scripts/ensure-bind-dirs.py`, qui lit `docker compose config`). Hors de ces
deux racines (chemins propres à la machine, dans un override), rien n'est
créé : remplir les `.example` avant de les utiliser.
Un dossier déjà créé en root se répare par `sudo chown -R <PUID>:<PGID> …`,
conteneur arrêté.

### DNS du FAI menteur

Certains FAI répondent `127.0.0.1` pour des domaines de trackers (blocage
anti-piratage). Cela ressemble à une panne réseau (`Connection refused`) alors
que le domaine répond via un résolveur public. D'où `dns:
${DNS_PRIMARY}/${DNS_SECONDARY}` sur `jellyfin`, `arr/*` et `vpn/*`. À ajouter
sur tout nouveau service qui interroge des trackers.

### Réseau d'une autre stack introuvable

Un réseau créé par une stack s'appelle `<dossier>_<nom>` : `vpn_vpn-internal`,
`arr_default`. La déclaration `external: true` doit porter ce `name:`.

## Windows / WSL2

**Non supporté.** Ce dépôt suppose un vrai hôte Linux, et WSL2 casse plusieurs
briques centrales :

| Brique | Ce qui casse sous WSL2 |
|---|---|
| Kill-switch VPN | noyau Microsoft figé, pas de chargement de module : le correctif `ip_tables` ne s'applique pas |
| Let's Encrypt, accès public | NAT routeur → Windows → VM, `netsh portproxy` à maintenir, IP de VM qui change à chaque redémarrage |
| Sauvegarde, disponibilité | Windows arrête la VM au repos : le cron du dimanche ne tourne pas |
| Hardlinks, clearr | cassés si `DATA_ROOT` est sur un disque Windows (`/mnt/c`, drvfs) : retour aux copies complètes |
| Transcodage Jellyfin | le passthrough GPU vise CUDA/DirectML, pas VAAPI (`/dev/dri/renderD128`) |

Le modèle non-root, lui, n'y pose aucun problème. Nextcloud ou Jellyfin sans
transcodage pourraient tourner en bricolant, mais pas l'ensemble.

## Historique

- Un ancien plugin Nextcloud (`cms_pico`) laissait une règle de proxy
  `location /sites/` dans la config nginx ; retirée avec le plugin.
