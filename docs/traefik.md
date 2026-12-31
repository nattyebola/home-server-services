[← Accueil](../README.md) · **Traefik & dashboard**

# 🚦 Traefik, exposition et dashboard

Traefik est le **seul** service qui écoute sur l'hôte (80/443). Il obtient les
certificats Let's Encrypt, route chaque sous-domaine vers son conteneur et
applique les middlewares de sécurité. La stack `traefik/` porte trois
conteneurs :

| Conteneur | Rôle |
|---|---|
| `socket-proxy` | API Docker restreinte, lecture seule, sur un réseau interne : Traefik ne voit jamais `/var/run/docker.sock` |
| `traefik` | reverse proxy + TLS (challenge HTTP). Écoute 8080/8443 dans le conteneur (non-root), mappés sur 80/443 ; 443 aussi en UDP pour HTTP/3 |
| `dashboard` | serveur HTTP minimal de la page d'accueil (Traefik ne sait pas servir de fichiers statiques) |

## Qui est exposé, et comment

| Routeur | Hôte | 🏠 LAN only | `rate-limit` | `security-headers` | `hsts` | `compress` |
|---|---|:-:|:-:|:-:|:-:|:-:|
| dashboard | `DOMAIN`, `www.DOMAIN` | | | ✅ | ✅ | ✅ |
| jellyfin | `jellyfin.` | | ✅ | ✅ | ✅ | |
| seerr | `seerr.` | | ✅ | ✅ | ✅ | |
| komga | `komga.` | | ✅ | ✅ | ✅ | |
| nextcloud | `nextcloud.` | | | ❌ *(voir plus bas)* | ✅ | |
| ernest | `ernest.` | | ✅ | ❌ `noindex` seul *(voir plus bas)* | ✅ | |
| veille | `komga.`, `ernest.` quand ils dorment ([mise en veille](exploitation.md#mise-en-veille)) | | ✅ | ✅ | ✅ | |
| veille-minecraft-server | `minecraft-server.` quand il dort | ✅ `minecraft-server-lan-only@file` | | ✅ | ✅ | |
| minecraft-server | `minecraft-server.` ([page d'administration](minecraft.md#page-dadministration)) | ✅ `minecraft-server-lan-only@file` | | ✅ | ✅ | |
| transmission | `transmission.` | ✅ `transmission-lan-only@file` | | ✅ | ✅ | |
| prowlarr / sonarr / radarr | `<nom>.` | ✅ `<nom>-lan-only@file` | | ✅ | ✅ | |
| clearr | `clearr.` | ✅ `clearr-lan-only@file` | | ✅ | ✅ | ✅ |

| Middleware | Défini où | Contenu |
|---|---|---|
| `hsts` | labels du conteneur `traefik` | `max-age` 180 jours, `includeSubDomains` posé **sur chaque service** : un favori vers `jellyfin.` qui ne charge jamais le domaine nu est protégé quand même |
| `security-headers` | labels du conteneur `traefik` | `X-Robots-Tag: noindex, nofollow, noarchive` (ni moteurs ni crawlers IA), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer` |
| `noindex` | labels du conteneur `traefik` | le seul `X-Robots-Tag` de `security-headers` (même valeur, à garder alignée), pour Ernest |
| `rate-limit` | labels du conteneur `traefik` | 50 req/s en moyenne, rafale 100, par IP. Seul rempart anti-force-brute de Komga, qui ne verrouille aucun compte |
| `compress` | labels du conteneur `traefik` | gzip/brotli/zstd des réponses texte (HTML, CSS, JS, JSON, SVG), jamais des images. Sur les backends qui ne compressent pas eux-mêmes : clearr (1,7 Mo → 40 Ko) et le dashboard (28 → 5 Ko) |
| `<service>-lan-only` (un par service : prowlarr, sonarr, radarr, clearr, transmission, minecraft-server) | `traefik/dynamic/lan-only.yml` (provider `file`) | `ipAllowList` sur `LAN_CIDR` |

Les middlewares partagés sont définis **une seule fois** et référencés par
`<nom>@docker`. Ne jamais recopier `stsSeconds` ou des en-têtes en dur dans
un compose file.

> [!NOTE]
> **Nextcloud n'a que `hsts`.** Son contrôle de sécurité compare les en-têtes
> en égalité stricte (`noindex,nofollow`, `sameorigin`), et ceux de
> `security-headers` le faisaient échouer. Ses en-têtes viennent du
> `nginx.conf` officiel, voir [Nextcloud](nextcloud.md).
>
> **Ernest n'a pas `security-headers` non plus**, mais `noindex`. Avec
> `Referrer-Policy: no-referrer`, le navigateur envoie `Origin: null` sur
> tout POST, et la protection CSRF d'Ernest lit `Origin` : le login
> échouerait. Voir [Ernest](ernest.md).

**En-têtes à nom « alias » supprimés** (`global.aliasHeadersStrategy: delete`
dans `traefik.yml`, 2026-11-13) : un en-tête comme `X_Forwarded_For` est lu
par PHP, nginx ou WSGI comme `X-Forwarded-For`, ce qui permettait de falsifier
les en-têtes posés par Traefik. Ils sont retirés de la requête, sans erreur
pour le client (`reject` renverrait un 400).

### Ouvrir temporairement au WAN

Les filtres LAN sont dans un **fichier rechargé à chaud**, pas dans des labels,
pour pouvoir les ouvrir sans recréer aucun conteneur (dépannage à distance
avec seulement un accès SSH). Mode d'emploi :
[Exploitation](exploitation.md#ouvrir-temporairement-les-services-lan-only).

### Détecter ce qui passe depuis le WAN

Compter les 404 des scanners ne montre que les tentatives ratées.
`scripts/wan-audit.py` cherche l'inverse, en lecture seule, sur 48 h par
défaut (`--hours N`) :

| Source | Signal |
|---|---|
| access log Traefik | sonde (`.env`, `.git`, `wp-login`…) servie en 2xx **et** différente d'un chemin témoin inexistant |
| access log Traefik | routeur LAN-only qui répond < 400 à une IP du WAN |
| access log Traefik | requêtes authentifiées (DAV Nextcloud, API Jellyfin, Seerr, Komga) depuis un préfixe /16 inconnu |
| journal SSH | connexion acceptée depuis un préfixe /16 inconnu |
| `occ user:auth-tokens:list` | jeton Nextcloud permanent inconnu (appareil, mot de passe d'application) ; les sessions web, recréées à chaque connexion par navigateur, sont ignorées |
| API Jellyfin | appareil inconnu, session depuis un préfixe inconnu |

« Inconnu » = absent de `${DATA_ROOT}/.wan-audit/connus.json`. Après
relecture de la sortie, `python3 scripts/wan-audit.py --accept` y inscrit
tout ce qui est visible (14 jours d'access log). `/server-report` le lance
sans jamais accepter.

> [!NOTE]
> Opt-in : actif seulement avec `WAN_AUDIT=1` dans `.env.shared`. Sans elle,
> le script s'arrête aussitôt et `/server-report` saute cette vérification.

> [!WARNING]
> **Un 200 ne prouve pas qu'un fichier a fuité.** Komga renvoie sa page
> d'index sur n'importe quel chemin : `/.env` répond 200. D'où le témoin :
> même statut et même taille qu'un chemin bidon = page de repli.

> [!NOTE]
> **Angle mort** : un identifiant volé utilisé depuis un préfixe déjà connu
> (même opérateur mobile) ressemble à un usage légitime. Nextcloud ne garde
> pas l'IP de ses jetons, et son audit (`admin_audit`) est désactivé. Une
> session web ouverte avec un mot de passe volé ne ressort que si elle vient
> d'un préfixe inconnu.

## TLS : 1.3 et post-quantique uniquement

Depuis le 2026-12-11, Traefik n'accepte que **TLS 1.3 avec un échange de clés
hybride post-quantique** (ML-KEM : `X25519MLKEM768`, `SecP256r1MLKEM768`,
`SecP384r1MLKEM1024`). Ça protège du « harvest now, decrypt later » : un
trafic enregistré aujourd'hui ne sera pas déchiffrable demain.

| Réglage | Où | Effet |
|---|---|---|
| `tls.options.default` | `traefik/dynamic/tls.yml` (versionné, chargé à chaud) | tous les routeurs |
| `TLS_PQ_ONLY` | `traefik/.env` | `0` rouvre l'échange classique ([ci-dessous](#rouvrir-léchange-classique)) |
| `serversTransport` | `traefik/traefik.yml` (statique : `make restart STACK=traefik`) | Traefik → backends ; sans effet réel (backends en HTTP), fait taire l'avertissement |

| Client | Passe ? |
|---|---|
| Navigateurs à jour (Firefox, Chrome, Safari récents) | oui |
| OpenSSL ≥ 3.5 : `curl` de l'hôte, Sonarr/Radarr → Jellyfin, Seerr, clearr, cross-seed | oui |
| **GnuTLS** (Ubuntu 26.10 : compilé sans ML-KEM) : GNOME Online Accounts, Evolution, `gio`, Nautilus en WebDAV | **non** ; sur le serveur, contourné par le module OpenSSL de GLib (ci-dessous) |
| **Kodi** (`libcurl-gnutls`) : images de Jellyfin | **non** ; sur le serveur, contourné par la [boucle locale](medias.md#images--en-local-sans-traefik) |
| OpenSSL < 3.5, scripts anciens, la plupart des bots et scanners | non, voulu |

> [!WARNING]
> Un client refusé ne voit qu'un échec de poignée de main
> (`Handshake failed`, `alert handshake failure`, `curl: (35)`), sans rien
> dans le journal d'accès de Traefik. Pour le laisser passer : `TLS_PQ_ONLY=0`
> (tous les routeurs), ou une option TLS dédiée sur le routeur concerné.

### Rouvrir l'échange classique

| `TLS_PQ_ONLY` (`traefik/.env`) | Échanges de clés acceptés |
|---|---|
| `1`, vide, absente ou toute autre valeur | ML-KEM seul (défaut) |
| `0` | ML-KEM, plus `X25519`, `P-256` et `P-384` |

```bash
make up STACK=traefik    # recrée Traefik : coupure de quelques secondes
```

TLS 1.3 reste exigé dans les deux cas. Avec `0`, un navigateur à jour négocie
toujours ML-KEM ; seuls les clients qui ne l'ont pas passent en classique, et
leur trafic enregistré redevient exposé au « déchiffrer plus tard ». Traefik
le rappelle au démarrage (`TLS options "default": … not post-quantum`).

### GNOME du serveur par OpenSSL

Depuis le 2026-12-11. Ubuntu ne fournit que le
module GnuTLS de glib-networking ; son module OpenSSL, compilé à la main,
fait passer toutes les applis GLib de la session (comptes en ligne,
Evolution, gvfs) par l'OpenSSL de l'hôte, qui a ML-KEM.

| Élément | Où |
|---|---|
| module `libgioopenssl.so` | `~/.local/lib/gio-openssl/` |
| `GIO_EXTRA_MODULES` + `GIO_USE_TLS=openssl` | `~/.config/environment.d/60-gio-openssl.conf` (lu à l'ouverture de session) |

```bash
# même version que le paquet glib-networking installé ; dépend de libglib2.0-dev
v=2.90.0; curl -LO https://download.gnome.org/sources/glib-networking/${v%.*}/glib-networking-$v.tar.xz
tar xf glib-networking-$v.tar.xz
meson setup build glib-networking-$v -Dgnutls=disabled -Dopenssl=enabled -Dlibproxy=disabled -Dgnome_proxy=disabled -Dtests=false
ninja -C build && install -Dm644 build/tls/openssl/libgioopenssl.so ~/.local/lib/gio-openssl/libgioopenssl.so
```

> [!WARNING]
> Module hors paquet : à recompiler quand `glib-networking` change de version
> (sinon GLib retombe sur GnuTLS et le compte Nextcloud de GNOME échoue en
> `Handshake failed`). Retour arrière : supprimer le fichier
> `environment.d` et se reconnecter.

Vérifier :

```bash
echo | openssl s_client -connect nextcloud.DOMAIN:443 2>/dev/null | grep "Negotiated TLS1.3 group"   # X25519MLKEM768
curl -s -o /dev/null -w '%{http_code}\n' --curves X25519:P-256 https://nextcloud.DOMAIN/            # 000 = refusé (sauf TLS_PQ_ONLY=0)
```

## HTTP/3 et Early Hints

Depuis le 2026-12-11, `websecure` parle aussi **HTTP/3** (QUIC, port 443 en
UDP). Traefik l'annonce par l'en-tête `Alt-Svc: h3=":443"` ; le navigateur
passe en h3 à la requête suivante et retombe seul en HTTP/2 si l'UDP ne passe
pas.

| Élément | Où | Pourquoi |
|---|---|---|
| `http3.advertisedPort: 443` | `traefik/traefik.yml` | Traefik écoute 8443 dans le conteneur : sans ce réglage, `Alt-Svc` annoncerait 8443 |
| `443:8443/udp` | `traefik/docker-compose.yml` | QUIC passe en UDP |
| 443/udp redirigé | box | sinon h3 ne marche qu'en LAN |
| buffers UDP à 7,5 Mo | hôte, `/etc/sysctl.d/60-quic-buffers.conf` | plafond Linux trop bas pour QUIC |

Sur une machine neuve, poser les buffers une fois :

```bash
sudo install -m 644 traefik/sysctl-quic.conf /etc/sysctl.d/60-quic-buffers.conf && sudo sysctl -p /etc/sysctl.d/60-quic-buffers.conf
```

Seuls les **navigateurs** en profitent. Kodi, les applis Jellyfin et le
client Nextcloud restent en HTTP/2 ou 1.1. Entre Traefik et les backends,
rien ne change.

**Early Hints (103)** : Traefik transmet tel quel un `103` envoyé par un
backend, sans réglage. Il ne sait pas en produire lui-même. Au 2026-12-11,
**aucun backend n'en envoie** (Kestrel, nginx + PHP-FPM, uvicorn, Next.js) :
rien à attendre tant que ça ne change pas.

Vérifier :

```bash
curl -sk -D - -o /dev/null https://DOMAIN/ | grep -i alt-svc
```

Dans le navigateur, outils de développement, colonne « Protocole » : `h3`.

## Le dashboard

Page d'accueil sur le domaine nu et `www.`, publique : les sous-domaines
qu'elle liste sont de toute façon publics via les journaux Certificate
Transparency.

```mermaid
flowchart LR
    Cron["cron */5 min"] --> Gen["generate-dashboard.py"]
    Gen -->|"docker compose config"| Labels["labels Traefik<br>→ sous-domaine, LAN ou public"]
    Gen -->|"docker ps"| State["démarré / arrêté / unhealthy"]
    Gen -->|"API"| Stats["Transmission, Prowlarr,<br>files d'import, restic, crons"]
    Labels & State & Stats --> HTML["dashboard/html/<br>(généré, gitignoré)"]
```

**Ce qu'il affiche**

- **Trois groupes de services** : Public, Local (LAN), Stack non lancée.
  Déduits de l'état réel, rien à maintenir à la main hormis le nom affiché et
  le logo (`scripts/generate-dashboard.py`, `dashboard/assets/logos/`).
  Une stack jamais configurée (`.env.example` sans `.env`) figure dans
  « Stack non lancée ».
- **Nom du service en bandeau**, avec un **voyant** de healthcheck à droite
  (🟢 OK, 🟡 en cours juste après un démarrage, 🔴 en échec, avec
  « ⚠ healthcheck en échec » sous l'adresse). Pas de voyant sur une stack
  arrêtée. Voyant et logo gris, carte toujours cliquable : service
  [en veille](exploitation.md#mise-en-veille), le clic le réveille.
- **Cartes LAN grisées pour un visiteur WAN** : chaque carte sonde une image
  du service avec `<img>` (un `fetch` échouerait pareil qu'il soit bloqué ou
  non, à cause de CORS). Le chemin sondé est dans `PROBE_PATH` et doit
  renvoyer une vraie image.
- **Bandeau rouge** tant que l'accès WAN temporaire est ouvert.
- **Se recharge toute seule** : un onglet laissé ouvert relit la page toutes
  les minutes dès qu'elle a 5 min (un cycle de cron), et recharge s'il en
  existe une plus récente. Onglet en arrière-plan : rechargé à son retour.
- **Pied de page rouge « Page périmée »** seulement si la page *servie* a plus
  de 15 min (génération en panne) ou si le serveur ne répond plus (message
  distinct). L'âge de l'onglet seul ne le déclenche plus.
- **Invisible des moteurs et des crawlers**, par trois voies redondantes :
  `<meta name="robots">`, `dashboard/assets/robots.txt` et l'en-tête
  `X-Robots-Tag`.
- **Section Monitoring** (dépliable) : **santé du tunnel VPN** (voir
  ci-dessous), ratios et débits Transmission par tracker, torrents en erreur ou absents, **imports bloqués / en attente**
  (comptés par téléchargement, un pack compte pour un),
  santé de chaque indexeur Prowlarr (nom cliquable vers son site, nouvel
  onglet), âge de la dernière sauvegarde,
  **tâches planifiées** (vert si la tâche a réussi dans son intervalle).
- **Définitions des valeurs** : au survol sur ordinateur ; sur téléphone
  (écran tactile), un petit bouton **i** devant chaque libellé ouvre la
  définition dans une bulle, refermée en touchant ailleurs.
- **Chaque carte a son titre en bandeau et un voyant d'état global** quand il
  a un sens (état en clair au survol ; tout rouge pulse) :

  | Carte | 🔴 | 🟡 | 🟢 |
  |---|---|---|---|
  | Tunnel VPN | voir ci-dessous | ralenti | sain |
  | Indexeurs | aucun indexeur ne répond | au moins un en échec | tous répondent |
  | Tâches planifiées | une tâche en retard ou en échec | — | toutes à temps |
  | Disques | un disque plein à 90 % ou plus | à 80 % ou plus | sinon |
  | Torrents | un import bloqué, ou la moitié des torrents en erreur ou absents | quelques torrents en erreur ou absents, imports inconnus (« — ») | sinon (les imports en attente sont normaux ; une erreur tracker qui donne sa date de fin, comme l'embargo cross-seed de Gemini, ne compte qu'à partir de 3 h après cette date) |
  | Ratios | ratio total < 1 | entre 1 et 2 | ≥ 2 |

  Pas de voyant sur **Débits** (un débit n'est ni bon ni mauvais) ni sur
  **Ratio par tracker** (seuils génériques, pas les règles de chaque
  tracker). **Débits** et **Ratios** tiennent sur une jauge à deux aiguilles :
  descendant / montant (chacune relative à son plus haut débit sur ~25 h),
  total / session.

**Carte « Tunnel VPN »** (première du Monitoring). Mesures prises dans le
conteneur VPN, donc à travers le tunnel, à chaque régénération (5 min) :

| Ligne | Mesure |
|---|---|
| Voyant (à droite du titre) | synthèse ci-dessous ; état en clair au survol |
| Pays | pays de sortie, selon l'API d'AirVPN (`airvpn.org/api/whatismyip`) |
| Latence, Pertes | 10 pings vers `1.1.1.1` |
| Port | `transmission-remote -pt` (port entrant de Transmission) |
| Connecté | âge du processus OpenVPN (le tunnel ne se reconnecte jamais sans redémarrer le conteneur) |

| Voyant | État | Condition |
|---|---|---|
| 🟢 | Sain | pertes < 5 % et latence < 150 ms |
| 🟡 | Ralenti | pertes ≥ 5 % ou latence ≥ 150 ms |
| 🔴 | Dégradé | pertes ≥ 20 % ou latence ≥ 500 ms |
| 🔴 | Coupé / Port fermé / Hors AirVPN | aucun ping ne passe ; port 40125 fermé ; trafic qui ne sort pas par AirVPN (affiché à la place du pays) |

Tout état rouge pulse ; la ligne en cause est aussi en rouge.

> [!NOTE]
> **Pertes non jugées pendant un téléchargement** (débit descendant ≥ 5 Mo/s) :
> la valeur reste affichée, sans couleur, et ne compte pas dans le voyant.
> Notre propre téléchargement remplit la file du serveur AirVPN vers nous ;
> les pings y sont jetés avec le reste (10-25 % à 60 Mo/s, latence inchangée,
> 0 % hors tunnel). Ce n'est pas du trafic perdu : TCP règle son débit sur ces
> pertes. Une vraie dégradation se voit sur la latence et le débit.

> [!WARNING]
> La page est publique : seul le **pays** est affiché. L'API renvoie aussi le
> nom du serveur AirVPN, jamais affiché : il donne l'IP de sortie, celle qui
> seede.

Un tunnel « Dégradé » qui le reste après un redémarrage : voir
[Choix du serveur AirVPN](telechargement.md#choix-du-serveur-airvpn).

> [!TIP]
> Une carte grisée alors que le conteneur est `healthy` ne vient pas forcément
> du chemin sondé. Les arr redirigent tout vers `/login` (login exigé depuis
> le LAN), d'où leur sonde sur `/Content/Images/Icons/favicon-32x32.png`,
> servi sans authentification. Diagnostiquer d'abord avec
> `curl -o /dev/null -w '%{http_code} %{content_type}' <url data-probe>`.

## Pièges connus

- **Un client non navigateur ne se connecte plus** (`Handshake failed`) :
  il n'a pas ML-KEM (GnuTLS, OpenSSL < 3.5). Voir
  [TLS](#tls--13-et-post-quantique-uniquement).
- **HTTP/3 en LAN mais pas en WAN** : 443/udp non redirigé par la box. Le
  navigateur retombe en HTTP/2 sans rien signaler.

- **Traefik ne retente pas seul un certificat en échec** (par ex. DNS en
  NXDOMAIN au moment de la tentative) : redémarrer le conteneur une fois le
  DNS corrigé.
- **Sans `traefik/dynamic/lan-only.yml`, les routeurs LAN répondent 404**
  (défaillance en mode fermé). `make up` le recrée
  (`lan-only-middleware.sh ensure`).
- **Bruit normal au redémarrage** : une quinzaine de
  `middleware "hsts@docker" does not exist` pendant ~5 s, le temps que Traefik
  lise ses propres labels.
- **Changer le domaine de Nextcloud** ne se limite pas au label : il faut
  aussi `trusted_domains`/`overwrite.cli.url` via `occ config:system:set`.
- **Page surlignée « périmée »** : la régénération échoue. Elle refuse
  volontairement de publier une page fausse quand `docker ps` ou
  `docker compose config` échoue (sinon une stack entière disparaîtrait de la
  page). Lire `dashboard/refresh.log`, relancer `make dashboard-refresh`.
  Une stack jamais configurée (`.env.example` sans `.env`) ne la fait plus
  échouer depuis le 2026-10-08 : son `config` passe en `--no-interpolate`.
- **`socket-proxy` recréé à presque chaque `make update-all`** : normal. Son
  `:latest` est reconstruit chaque semaine depuis master (plus de release
  amont depuis le 2026-11). Traefik n'est pas redémarré pour autant.
  `/changelogs` ne le signale que quand la version d'HAProxy embarquée change.
- **`socket-proxy` tourne sans root** (depuis le 2026-12-08) : utilisateur
  `haproxy` (99) de l'image + groupe docker de l'hôte (`DOCKER_GID` dans
  `.env.shared`). Les tmpfs `/run` et `/tmp` sont montés à son nom : sans ça,
  `Cannot create pidfile /run/haproxy.pid` et redémarrage en boucle. Pendant
  ce temps Traefik garde ses routes mais ne voit plus aucun changement de
  conteneur (`Provider error … lookup socket-proxy`).
- Bruit connu : `missing timeouts for backend 'docker-events'` au démarrage
  du `socket-proxy`. Voulu par l'image (`timeout server 0` pour le flux
  d'événements), et ce backend ne reçoit aucun trafic.
- **Access log** (`${DATA_ROOT}/.traefik/log/`) : seule trace des requêtes WAN,
  403 des filtres LAN compris.
