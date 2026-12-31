[← Accueil](../README.md) · **Téléchargement**

# 🧲 Téléchargement : VPN, Transmission et arr

La chaîne qui transforme une demande (« je veux ce film ») en fichier rangé
dans la bibliothèque, sans jamais sortir hors du tunnel VPN.

| Service | Stack | Rôle |
|---|---|---|
| `transmission-vpn` | `vpn/` | client torrent ; tout son trafic passe par OpenVPN (AirVPN) |
| `transmission-proxy` | `vpn/` | nginx, seul pont entre Traefik et le RPC de Transmission |
| `webproxy` | `vpn/` | relais TCP vers le Privoxy intégré (navigateur du LAN → IP du tunnel) |
| Prowlarr | `arr/` | gère les indexeurs (trackers) et les partage aux autres |
| Sonarr / Radarr | `arr/` | suivent séries / films, grabent, importent dans `library/` |
| cross-seed | `arr/` | re-partage un fichier déjà téléchargé sur d'autres trackers |
| clearr | `arr/` | suppression propre torrent + bibliothèque → [page dédiée](clearr.md) |

Toutes les interfaces sont **LAN uniquement** (`transmission.`, `prowlarr.`,
`sonarr.`, `radarr.`, `clearr.<DOMAIN>`).

## Le parcours d'un téléchargement

```mermaid
sequenceDiagram
    autonumber
    actor U as Utilisateur
    participant S as Seerr
    participant A as Sonarr / Radarr
    participant P as Prowlarr
    participant T as Transmission (VPN)
    participant J as Jellyfin
    participant K as Kodi
    participant C as cross-seed

    U->>S: Demande un film / une série
    S->>A: Ajoute le titre (profil qualité choisi)
    A->>P: Recherche (RSS ou recherche active)
    P-->>A: Releases des indexeurs
    A->>T: Grab de la meilleure release
    Note over T: Télécharge dans<br>completed/{sonarr,radarr}
    T-->>A: Téléchargement terminé
    A->>A: Import : hardlink vers library/, renommage, .nfo
    A->>J: « Rafraîchis ce dossier »
    Note over J: ~60 s (LibraryMonitorDelay)
    J->>K: Synchronisation (jellyfin-kodi)
    A-)C: Notification d'import (Custom Script)
```

## VPN / Transmission

```mermaid
flowchart LR
    LAN(("🏠 LAN")) --> Traefik
    Traefik -->|"traefik-restricted<br>+ filtre LAN"| Proxy["transmission-proxy"]
    Proxy -->|"vpn-internal"| TVPN["transmission-vpn"]
    Arr["Prowlarr / Sonarr /<br>Radarr / clearr"] -->|"traefik-restricted<br>transmission-proxy:8080"| Proxy
    XS["cross-seed"] -->|"vpn-internal<br>transmission-vpn:9091"| TVPN
    Browser["Navigateur du LAN"] -->|"IP_LAN:8118"| WebProxy["webproxy"] --> TVPN
    TVPN ==>|"tunnel OpenVPN"| Internet(("🌍"))
```

- Le client torrent se configure sur
  `https://transmission.<DOMAIN>/transmission/rpc`. Aucun port n'est publié sur
  l'hôte.
- Les arr et clearr passent par **`transmission-proxy:8080`** (depuis le
  2026-11-16). Seul cross-seed joint encore `transmission-vpn:9091` en direct.
  Raison : sur `vpn-internal`, le client BitTorrent pouvait appeler les arr
  et clearr.
- **`webproxy`** expose le Privoxy de l'image pour qu'un navigateur du LAN
  sorte par l'IP du tunnel (contourner un blocage géographique).
- **10 téléchargements simultanés** (`TRANSMISSION_DOWNLOAD_QUEUE_SIZE`, défaut
  5). Un magnet qui ne trouve pas ses métadonnées garde sa place sans rien
  télécharger : à 5, trois magnets bloqués suffisaient à geler toute la file.

> [!CAUTION]
> Privoxy **n'a aucune authentification**. Le port est lié à l'IP LAN de
> l'hôte (défaut `127.0.0.1`), jamais `0.0.0.0` : un port publié par Docker
> contourne le pare-feu. Ne jamais le rediriger sur la box. Côté navigateur,
> désactiver WebRTC (il révèle l'IP réelle) et n'y connecter aucun compte
> personnel : l'IP de sortie est celle qui seede.

### Choix du serveur AirVPN

`vpn/custom/default.ovpn` (gitignoré) liste **plusieurs serveurs**, essayés
dans l'ordre :

```
remote nl3.vpn.airdns.org 443
remote de3.vpn.airdns.org 443
remote be3.vpn.airdns.org 443
```

| Qui choisit | Comment |
|---|---|
| Le serveur, dans un pays | le DNS d'AirVPN (`nl3.vpn.airdns.org`), selon **sa** charge. Il ignore la route depuis chez nous. |
| Le pays | OpenVPN prend le premier `remote` qui **accepte la connexion**, puis s'y tient. |

- Le certificat client est lié au **compte**, pas au serveur : un fichier
  généré pour un pays marche pour tous. Seules les lignes `remote` changent.
  Le port 40125 est réservé sur le compte, valable sur tous les serveurs.
- **Mettre en tête le pays qui marche le mieux depuis chez nous.** Depuis le
  2026-10-20 : Pays-Bas (la Belgique était en tête, voir les pièges).
- Comparer des pays : skill `vpn-bench` (`scripts/vpn-bench.py`).
- Pas de `rcvbuf`/`sndbuf` : présents dans l'ancien fichier sans raison
  connue, retirés le 2026-10-20 sans perte de débit (~35 Mo/s dans le tunnel).

### Pièges connus

- **Plusieurs `remote` ne protègent que d'une panne franche, pas d'une
  dégradation.** Un serveur joignable mais à 60 % de pertes accepte la
  connexion : OpenVPN y reste. Le 2026-10-20, tunnel et proxy à ~90 Ko/s,
  ping de 3,4 s : un transitaire entre le FAI et la Belgique perdait 40 à
  90 % des paquets. Redémarrer n'y changeait rien (autre serveur belge,
  même route). Diagnostic : pinger les serveurs **depuis l'hôte, hors
  tunnel**, et `mtr -n -r -c 10 <ip>` pour situer le saut fautif.

  ```sh
  for c in be nl de ch; do
    ip=$(getent ahostsv4 $c.vpn.airdns.org | head -1 | cut -d' ' -f1)
    echo "$c $ip"; ping -c 10 -i 0.3 -W 2 $ip | tail -2
  done
  ```
- **Pertes de ping élevées pendant un téléchargement : normal, rien à
  régler.** À ~60 Mo/s, 10 à 25 % des pings se perdent dans le tunnel,
  latence inchangée (~25 ms). Constaté le 2026-11-03 :

  | Ping | Pertes |
  |---|---|
  | hôte, hors tunnel → 1.1.1.1 | 0 % |
  | tunnel → 1.1.1.1, 8.8.8.8, 9.9.9.9 | 15-25 % |
  | tunnel → passerelle AirVPN (`10.7.6.1`) | 0-15 % |
  | tunnel → 1.1.1.1, à 8 Mo/s | 4 % |

  Notre téléchargement remplit la file du serveur AirVPN vers nous ; quand
  elle est pleine, il jette sans tri, pings compris. Ce n'est pas du trafic
  perdu : TCP/µTP renvoient et règlent leur débit sur ces pertes. Le goulot
  n'est ni la ligne (ping hôte à 0 %) ni le client OpenVPN
  (`RcvbufErrors` ~0,01 % dans `/proc/net/snmp` du conteneur, `tun0` sans
  drop). Rien à changer côté client :

  | Idée | Pourquoi non |
  |---|---|
  | `rcvbuf`/`sndbuf`, `txqueuelen` | agrandissent **nos** files, qui ne débordent pas |
  | Tunnel en TCP | TCP dans TCP : les deux renvoient et ralentissent ensemble, le débit s'effondre |
  | File plus grande (côté serveur, hors de portée) | même débit, plus de latence (bufferbloat) |
  | Brider Transmission sous la capacité | pertes ~0 %, mais du débit perdu pour un indicateur |

  La carte « Tunnel VPN » ne juge plus les pertes au-delà de 5 Mo/s
  descendant (voir [Traefik](traefik.md)). Pour aller plus vite : un autre
  serveur, skill `vpn-bench`.
- **Impossible de relancer le tunnel sans redémarrer le conteneur.** L'image
  ajoute `remap-usr1 SIGTERM` au `.ovpn` : un `SIGUSR1` à OpenVPN l'arrête,
  donc le conteneur entier. De toute façon, les scripts de l'image arrêtent
  puis relancent Transmission à chaque chute du tunnel. Un redémarrage ne
  perd que les compteurs de **session** : le ratio cumulé (`stats.json`) et
  le temps de seed par torrent survivent.
- **Changer d'IP de sortie plusieurs fois de suite bloque Gemini** (ou tout
  tracker qui plafonne les pairs par compte). Gemini accepte **3 pairs par
  compte et par torrent**, et garde ceux des anciennes IP jusqu'à expiration.
  Le 2026-10-20, 4 serveurs AirVPN en 2 h 30 (un `vpn-bench`) : les 14
  torrents Gemini en erreur `You already have 3 peers on this torrent.
  Ignoring.`, plus aucun seed vers Gemini. Aucune donnée touchée. Cause
  déduite (seul Gemini touché, ce message précis), pas confirmée côté
  tracker. Ça se résorbe seul en une à deux annonces (intervalle de 90 min) ;
  sinon `transmission-remote -t <ids> --reannounce` plus tard.
- **Gemini refuse le cross-seed d'une release trop récente.** Un torrent
  injecté par cross-seed peu après la sortie reste en erreur `Cross-Seed : va
  boire ton café, ça débute pas avant le <date> UTC.` (vu le 2026-11-17, ratio
  0, données vérifiées). Rien à faire : l'annonce suivante après la date passe
  seule ; sinon `--reannounce` à ce moment-là. Le dashboard ne compte pas
  ce torrent « En erreur » avant la date + 3 h (`is_errored()` de
  `transmission-stats.py`, qui ne lit que la date du message).
- **Ne jamais attacher `transmission-vpn` à un second réseau Docker.** L'image
  pousse une route `redirect-gateway def1`, qui couvre aussi `172.16.0.0/12`,
  la plage des réseaux Docker. Un second réseau casse tout le routage sortant
  (`rtnl: generic error (-101)`, plus de DNS ni de ping), de façon
  reproductible. D'où le sidecar `transmission-proxy`.
- **Même piège avec `LOCAL_NETWORK`** : n'y mettez jamais le sous-réseau du
  conteneur (chaque entrée fait un `ip route replace`). Pour laisser un pair
  du même réseau joindre le RPC, utiliser `UFW_ALLOW_GW_NET=true`.
- **Module `ip_tables` requis sur l'hôte** (absent par défaut sur les Ubuntu
  récents, passés à nftables) : `/etc/modules-load.d/ip-tables.conf` contenant
  `ip_tables`. Sans lui, le kill-switch ne se met pas en place.
- **`webproxy` arrêté après un redémarrage de la machine** (`cannot assign
  requested address` sur `<IP LAN>:8118`) : Docker a démarré avant l'IP du
  LAN et ne retente pas. Drop-in systemd décrit dans
  [Installation](installation.md#docker-et-lip-du-lan-au-démarrage) ; pour
  relancer : `make up STACK=vpn`. S'il est `Up (unhealthy)` sans réseau
  (relancé par `docker start` après l'échec) : `docker rm -f vpn-webproxy-1`
  puis `make up STACK=vpn`.
- **`transmission-remote -w <dir>` avant `-a` change le dossier par défaut de
  la session**, pas celui du torrent ajouté. Toujours écrire
  `-a <magnet> -w <dir>`. Sonarr collant sa catégorie au dossier par défaut
  courant, l'erreur se propage à tous ses grabs suivants (Radarr, qui a un
  dossier fixe depuis le 2026-11-27, n'est plus touché).
- **`settings.json` n'est réécrit qu'à l'arrêt du daemon** : lire l'état réel
  par `session-get`, jamais dans le fichier ; une édition à chaud est perdue.
- **Déplacer des données** : `torrent-set-location … move=true`, jamais `mv`.
  Sur le même disque, l'inode est conservé : les hardlinks survivent, ceux de
  cross-seed compris.

## Prowlarr, Sonarr, Radarr

Images `lscr.io/linuxserver/*`. Elles démarrent normalement en root pour
appliquer `PUID`/`PGID` ; ici elles tournent dans le mode non-root documenté
par LinuxServer (`user: PUID:PGID` + `tmpfs /run`, sans `cap_add`). On perd
seulement les Docker Mods, qui ne sont pas utilisés.

### Hardlinks : un fichier, deux chemins

Un fichier téléchargé est **à la fois** seedé par Transmission et rangé dans la
bibliothèque, sans occuper deux fois la place :

```mermaid
flowchart LR
    subgraph disk["Un seul disque, un seul montage ${DATA_ROOT}:/data_root"]
        D[".transmission/data/completed/sonarr/<br>Release.Name.S01E01.mkv"]
        L["library/series/Titre/Season 01/<br>Titre - S01E01.mkv"]
        I[("inode 123456<br>les octets")]
        D --- I
        L --- I
    end
    T["Transmission<br>(seed)"] --> D
    J["Jellyfin / Kodi<br>(lecture)"] --> L
```

Trois conditions, toutes posées par `make provision` :

1. **Un seul montage** `${DATA_ROOT}:/data_root` pour Sonarr et Radarr. Deux
   bind-mounts séparés, même d'un seul et même disque, font échouer `link()`
   en `Cross-device link`, et l'import retombe **silencieusement** en copie
   (~185 Go récupérés en corrigeant).
2. **Remote path mapping** : Transmission annonce `/data/completed/…`, les arr
   voient `/data_root/.transmission/data/completed/…`. Sans lui les
   téléchargements aboutissent mais ne sont **jamais importés**, sans erreur.
3. Root folders sur `/data_root/library/{film,series,anime}`.

Si `library/` est sur un autre disque que le reste de `DATA_ROOT`
(vérifiable avec `df`), les imports deviennent des copies : ça marche, en plus
lent et en plus gros.

### Règles de sélection

Ce que les profils Sonarr/Radarr doivent obtenir, pour les films, les séries
et les anime (règles fixées le 2026-10-07, appliquées le jour même).

| Critère | Règle |
|---|---|
| **Regrab** | Le **minimum** : un seul téléchargement par épisode ou film. Moins de bande passante, moins de ratio consommé, moins de pollution. |
| **Langue** | Œuvre d'origine française : **VOF obligatoire**. Sinon **VOSTFR minimum**, VF ou MULTi (avec le français) **préféré**. |
| **Profil enfants** | **VF obligatoire** (VOF ou VF), quelle que soit l'origine. |
| **Résolution** | **2160p** préféré, sinon **1080p**, sinon **720p** en dernier recours. **Anime : 1080p maximum.** |
| **Codec** | **x264 minimum** ; plus le codec est récent, plus il est préféré : AV1 > x265 > x264. |
| **Colorimétrie** | **HDR** préféré. |
| **Débit** | Bornes min/max par résolution (voir plus bas). |
| **Délai et cutoff** | **24 h** d'attente avant de grabber, puis **plus jamais de remplacement** : on attend la bonne release au lieu de remplacer la première venue. |

Une œuvre française n'a pas de profil à part : ses releases ne sont jamais
titrées VOSTFR, la règle « VOSTFR minimum » donne d'elle-même la VOF.

> [!NOTE]
> La langue se juge sur une **annonce explicite** du titre (`VOSTFR`,
> `SUBFRENCH`, `FRENCH`, `VFF`, `MULTi`…). Vérifié sur 589 fichiers : 0 %
> sans français quand un tracker français l'annonce, mais **12 % sans
> français pour un `MULTi` de Nyaa** (pistes multiples d'une plateforme).
> Ces 12 % viennent tous d'un seul groupe, **VARYG** (9 MULTi sur 13 sans
> français). D'où des profils anime qui comptent un `MULTi` comme de la VF
> **sauf pour une liste noire de groupes** : VARYG, Anime-DL et ToonsHub au
> 2026-12-17. Un `NO-VF` dans le titre (`MULTI.NO-VF`) n'est jamais lu
> comme une VF.
>
> Un `MULTi` de ces trois groupes compte comme une **VOSTFR** : leurs 25
> fichiers mesurés ont tous des sous-titres français. Un groupe exclu sans
> cette preuve serait refusé.
>
> Liste noire depuis le 2026-11-13. Avant, c'était une liste blanche (un
> groupe n'était accepté qu'après lecture de ses fichiers), mais un groupe
> hors liste n'était jamais téléchargé et ne pouvait donc jamais faire ses
> preuves.

> [!WARNING]
> Sans upgrade, un `MULTi` sans français téléchargé comme VF **reste en
> place**. `/server-report` le détecte (fichier MULTi en bibliothèque sans
> piste audio française). Le skill Claude `multi-groupes` propose alors
> d'exclure le groupe, puis `/remplacer-release` remplace le fichier.

#### Comment les profils les appliquent

Six profils, déclarés dans `arr/profiles/` et appliqués chaque nuit par
`make arr-overrides`. Chacun traduit les règles ci-dessus pour un public :

| Arr | Profil | But | Langue exigée | Langue préférée | Résolutions |
|---|---|---|---|---|---|
| Sonarr | `Séries` | séries, défaut | VOSTFR | VF ou MULTi | 2160p > 1080p > 720p |
| Sonarr | `Séries VF` | séries pour enfants | VF ou MULTi | — | 2160p > 1080p > 720p |
| Sonarr | `Anime` | anime, défaut | VOSTFR | VF explicite, ou MULTi d'un groupe non exclu | 1080p > 720p |
| Sonarr | `Anime VF` | anime pour enfants | VF explicite, ou MULTi d'un groupe non exclu | — | 1080p > 720p |
| Radarr | `Films` | films, défaut | VOSTFR | VF ou MULTi | 2160p > 1080p > 720p |
| Radarr | `Films VF` | films pour enfants | VF ou MULTi | — | 2160p > 1080p > 720p |

Dans tous les profils, à langue égale : la meilleure résolution, puis le
meilleur codec (AV1 > x265 > x264), puis le HDR. Une release sous la langue
exigée, ou qui coche un rejet, n'est jamais grabée.

Toutes les résolutions d'un profil sont dans **un seul groupe de qualités** :
Sonarr/Radarr classent par qualité *avant* le score, et sans ce groupe une
VOSTFR 2160p battrait toujours une MULTi 1080p. Dans le groupe, c'est le
score des custom formats (`arr/profiles/custom-formats.json`) qui décide,
avec des ordres de grandeur qui fixent les priorités :

| Ordre | Custom format | Score |
|---|---|---|
| 1. langue | VF : `Langue : VF` (séries, films ; `MULTi` compris), ou en anime `Langue : VF (hors MULTi)` + `Langue : MULTi (groupe non exclu)` | 3000 |
| | `Langue : VOSTFR` | 2000 |
| | *minimum du profil* | 2000, ou 3000 pour un profil `… VF` |
| 2. résolution | `Résolution : 2160p` / `1080p` | 300 / 200 |
| 3. codec | `Codec : AV1` / `x265` / `x264` | 30 / 20 / 10 |
| 4. HDR | `HDR` | 5 |
| rejet | `Rejet : codec ancien`, `3D`, `bonus`, `upscale` (+ `pack NN of NN`, `sous-titres non FR` en anime) | -10000 |

**Jamais d'upgrade** (`upgradeAllowed: false`) : le premier grab est
définitif. Pour qu'il soit le bon, un **délai unique de 24 h** (profil de
délai par défaut, aucun profil de délai à tag) laisse arriver les meilleures
releases avant de choisir. Mesuré le 2026-10-07 : la release minimale sort en
moins de 24 h dans 90 % des cas (anime) à 100 % (séries, films), et la
meilleure est déjà là à 24 h pour 65 % des anime et 73 % des séries.

**Quand le délai s'applique.** Les 24 h se comptent depuis la **publication
de la release sur l'indexeur**, pas depuis le moment où l'arr la voit.

1. Release de moins de 24 h : rejetée et mise **en attente** dans la file
   (statut `delay`).
2. Les releases trouvées ensuite pour le même épisode ou film rejoignent les
   candidates.
3. Dès que la plus ancienne en attente dépasse 24 h, l'arr prend **la
   meilleure** des candidates, même toute récente. Le grab part au RSS sync
   suivant (Sonarr toutes les 15 min, Radarr toutes les 30 min).

| Situation | Délai |
|---|---|
| Nouvel épisode ou film tout juste sorti, vu au RSS | **appliqué** (le cas visé) |
| Titre déjà sorti ajouté par Seerr ou à la main | appliqué, mais ses releases ont déjà plus de 24 h : grab immédiat |
| Recherche lancée depuis l'interface | **ignoré** |
| Commande envoyée par l'API, dont `search-missing.py` | **ignoré** a priori : l'API marque la commande `trigger: manual`, ce que le code Servarr traite comme une recherche lancée par l'utilisateur |

> [!WARNING]
> Une recherche lancée à la main ou par l'API grabbe sans attendre, et ce
> grab est définitif. Pour un épisode sorti il y a moins de 24 h, mieux vaut
> laisser le RSS faire.

**Tailles** (Mo/min, globales à chaque arr : elles valent pour tous ses
profils) :

| Résolution | Min | Max | Pourquoi |
|---|---|---|---|
| 720p | 5 | 40 | |
| 1080p | 7 | 80 | 7 laisse passer les AV1/x265 bien compressés (anime ~8-16) ; 80 garde les WEB-DL non réencodés (~55-60) et coupe les remux |
| 2160p | 20 | 100 (films BluRay : 120) | plafond tenu pour le disque : un WEB 2160p non réencodé dépasse souvent 100 |

**Profils enfants** : le tag `pour-les-enfants`, posé depuis Seerr à la
requête, fait basculer la série ou le film sur la variante `VF` de son profil
(`Séries` → `Séries VF`, `Anime` → `Anime VF`, `Films` → `Films VF`). Sens
unique : retirer le tag ne repasse pas en VOSTFR.

> [!WARNING]
> La bascule par tag se fait **la nuit suivante**. Une requête Seerr d'un
> contenu déjà sorti part tout de suite, avec le profil par défaut. Pour un
> enfant, choisir directement le profil `… VF` dans les options de la
> requête Seerr.

### Ce que le dépôt configure

| Réglage | Porté par | Effet |
|---|---|---|
| Profils, custom formats, tailles, délai | `arr/profiles/` + `apply-arr-overrides.py` | les règles ci-dessus, réappliquées chaque nuit |
| Ratio 1.5 sur les indexeurs publics | `PUBLIC_INDEXER_SEED_RATIO` | un tracker public ne compte pas le ratio ; les privés ne sont pas touchés |
| Repacks | `downloadPropersAndRepacks: doNotPrefer` | un REPACK ne passe pas devant le score (et sans upgrade, ne remplace jamais un fichier) |
| RSS sync toutes les 15 min | `INDEXER_CONFIG_OVERRIDES` | intervalle commun à tous les indexeurs (pas de réglage par indexeur) ; la page RSS films de V3X (100 releases, sans pagination) ne couvre que ~40 min aux heures chargées : à 30 min, Radarr y laissait des trous de quelques minutes (`rss sync didn't cover the period`) |
| Rejet des archives/exécutables | `failDownloads` | une « release » `.exe`/`.zipx` est marquée en échec et remplacée automatiquement |
| Recherche des manquants | `search-missing.py`, lundi 5 h | Sonarr/Radarr **ne re-cherchent jamais** seuls un manquant raté au RSS ; chaque manquant retenté chaque semaine, plafonné à 30 recherches par arr, rotation par ancienneté ; un film seulement en salle n'est pas cherché (il attend sa sortie numérique ou physique ; sans aucune date connue, un an après la salle) ; une saison diffusée sans aucun fichier est cherchée d'un bloc (packs) ; sauf une saison d'anime de plus de 26 épisodes, jamais cherchée (Sonarr la ferait épisode par épisode : quotas vidés) ; tâche en rouge si l'arr fait échouer la commande de recherche |
| Imports rattachés par ID | `manual-import.py apply --by-id-only`, toutes les 15 min | une release au nom non reconnu (titre français, titre d'anime abrégé) est téléchargée via l'identifiant TVDB/IMDb de l'indexeur, puis **refusée à l'import** par Sonarr/Radarr, sans réglage pour lever ce garde-fou ; ce cas, et lui seul, est importé automatiquement (décidé le 2026-10-27 : 18 imports de ce type en 3 mois, aucun mauvais fichier) |
| Torrents bloqués | `stalled-torrents.py`, toutes les heures | un torrent mort (tracker en 403, aucun seeder, métadonnées jamais reçues) reste « en téléchargement » **indéfiniment** côté arr ; est bloqué un torrent incomplet, ajouté il y a plus de **24 h** et **sans aucune activité depuis 24 h**. Le cron (`--fix`, décidé le 2026-10-28) le fait retirer par son arr (blocklist + nouvelle recherche), **seulement** s'il est dans une file arr, sans aucune donnée, ni en pause ni en attente dans Transmission, **et après 24 h de réseau sain** (aucun retrait pendant une coupure ni dans les 24 h qui suivent) ; les autres sont seulement signalés (journal `${DATA_ROOT}/.stalled-torrents.log`, état dans `.stalled-torrents.json`). `make stalled-torrents` liste sans rien retirer. La carte Torrents du dashboard compte à part les torrents « figés à 0 % » depuis plus d'**1 h** |
| Marqueurs de fin de saison | `mark-finale.sh`, hook + cron 2 h | `†` fin de saison, `‡` fin de série, `½` mi-saison devant le titre d'épisode (visible dans Kodi) |

Pas de recyclarr (retiré le 2026-10-07) : sur nos trackers français, les
custom formats des guides TRaSH ne changeaient le choix que dans 3 % des cas,
**toujours en pire** (une VOSTFR préférée à une MULTi), et leurs rejets
écartaient de bonnes releases françaises. Détail dans
`.claude/docs/arr-config.md`.

**Déclaratif ou additif ?** `apply-arr-overrides.py` **fait autorité** : une
modification faite à la main dans l'UI sur son périmètre est annulée la nuit
suivante. `provision.py` fait l'inverse : il **crée ce qui manque et ne
réécrit jamais**, donc ce qu'il a créé (client de téléchargement, root
folders, tags…) peut être ajusté librement dans les UI. Seule exception :
l'hôte, la catégorie et le dossier du client Transmission, réalignés à chaque
`make provision` (clearr et le rangement de `completed/` en dépendent).

### Retirer un indexeur

Un indexeur vit à cinq endroits. En oublier un ne produit aucune erreur
visible.

| Où | Quoi faire | Sinon |
|---|---|---|
| Prowlarr (UI ou `DELETE /api/v1/indexer/<id>`) | le supprimer | — (Sonarr/Radarr suivent à la synchro) |
| `arr/profiles/prowlarr-indexers.json` | retirer son entrée | `make provision` le recrée |
| `arr/.env` : `PROWLARR_INDEXER_<NOM>_*` | retirer la clé | secret orphelin |
| `arr/.env` : `CROSS_SEED_INDEXER_IDS` | retirer son ID | cross-seed interroge un ID mort |
| `arr/.env` : `TRACKER_ALIASES` | retirer son alias s'il en a un | — |

Puis `make up STACK=arr` (`.env` modifié). Ses torrents restent dans
Transmission : les retirer avec leurs données **seulement** si chaque fichier
a un autre lien (`stat -c %h` > 1 : `library/` ou torrent source). Un
fichier à lien unique est la seule copie. C'est le cas des BD
(`completed/bd`, lues par Komga) et d'un film hors Radarr que Jellyfin voit
par `/media`. On retire alors le torrent **sans** ses données. Fait le
2026-12-14 pour deux trackers fermés (140 torrents, 7 gardés sur disque).

### Pièges connus

- **Radarr 7 dépose ses films à la racine de `completed/`.** Depuis Radarr
  7.0 (installé le 2026-11-16), avec Transmission 4 qui gère les labels, la
  catégorie `radarr` devient **seulement un label** : Radarr n'ajoute plus
  `/radarr` au dossier par défaut de Transmission. Trois films ont atterri à
  la racine les 24 et 25/11, importés quand même. Effet visible : clearr ne
  sait plus classer un film grabé mais pas encore importé (« inconnu »). Fix
  (2026-11-27) : dossier explicite `movieDirectory: /data/completed/radarr`,
  posé par `make provision`. Sonarr 4.0 range encore lui-même et **refuse**
  catégorie + dossier ensemble (HTTP 400) : à reprendre quand il changera
  comme Radarr.

  > [!WARNING]
  > Un torrent Radarr hors de `completed/radarr` n'est plus suivi par
  > Radarr. Pour en ranger un : `transmission-remote -t <id> --move
  > /data/completed/radarr` (l'inode est conservé), jamais `mv`.

- **`NO-VF` contient `VF`.** Jusqu'au 2026-11-13, un titre
  `MULTI.NO-VF` (groupe Anime-DL) était lu comme une VF : 8 épisodes sans
  audio français (mais sous-titrés) ont été grabés comme VF. `NO-VF` est
  désormais exclu explicitement de toutes les règles « VF ».
- **Un torrent mort ne passe jamais en échec côté arr.** Tracker en 403,
  aucun seeder, métadonnées jamais reçues : Sonarr/Radarr ne voient que
  « en téléchargement » et attendent sans fin (18 jours vécus). Le filtre
  `minimumSeeders: 1` n'est vérifié qu'au grab. `stalled-torrents.py` les
  signale au-delà de 24 h sans activité.
- **Une coupure réseau fige tous les torrents à 0 %**, comme un tracker
  mort. Sans garde-fou, le remplacement automatique blocklisterait des
  releases saines. Pire si **seul le VPN** tombe : Sonarr/Radarr sortent en
  direct, regrabent aussitôt, et la nouvelle release, figée elle aussi,
  serait retirée 24 h plus tard (boucle d'un tour par jour). Le cron ne
  retire donc rien tant qu'il n'a pas vu **24 h de réseau sain** :

  | Situation | Détection | Effet |
  |---|---|---|
  | Coupure en cours | aucune annonce tracker réussie depuis 2 h | tâche en rouge sur le dashboard, aucun retrait |
  | Retour du réseau | heure de la dernière coupure, gardée dans `.stalled-torrents.json` | aucun retrait pendant 24 h |
  | Serveur éteint, Transmission redémarré | durée de la session Transmission | aucun retrait pendant 24 h |
- **Un titre « manquant » est souvent déjà téléchargé**, bloqué dans la file
  (`importBlocked`/`importPending`) : aucune erreur visible hors de la file.
  Le dashboard compte ces téléchargements (un pack compte pour un, même si
  Sonarr crée une entrée de file par épisode) ; `scripts/manual-import.py`
  (skill `manual-import`) les débloque. Le cas « matched by ID » est importé
  par cron toutes les 15 min : ce qui reste bloqué au-delà demande une décision.
- **Entrée de file « file already imported » alors que les fichiers sont
  là** : l'import a eu lieu (hardlinks du torrent), l'arr n'a juste jamais
  vidé la file. Ce n'est pas un doublon : ne pas purger (le seed serait
  coupé, la release en place bloquée). `manual-import.py` la classe
  « DÉJÀ IMPORTÉ » ; on la retire de la file sans toucher au torrent.
  Si le script signale un « téléchargement mixte » (pack importé en partie),
  importer d'abord les fichiers restants.
- **Un REPACK grabé puis refusé à l'import** (« Not a Custom Format upgrade »),
  sur un fichier déjà en place en mieux : symptôme du défaut
  `preferAndUpgrade`, qui fait passer le repack avant le score. Réglé à
  `doNotPrefer` par `make arr-overrides` (2026-10-01). L'entrée restée en file
  se purge via le skill `manual-import`.
- **Une série ajoutée en « épisodes futurs » n'est jamais cherchée** :
  ses épisodes déjà diffusés restent non suivis, même si la saison est
  cochée (Sonarr suit par épisode). C'est souvent voulu.
- **Une série sortie d'un bloc n'existe souvent qu'en packs de saison**,
  que la recherche d'un épisode ne remonte pas. `search-missing` cherche
  donc par saison une saison diffusée sans aucun fichier (depuis le
  2026-10-14). Pour une saison partiellement présente, lancer une
  recherche de saison à la main.
- **Une longue saison d'anime vide les quotas des indexeurs.** Pour un
  anime, une recherche de saison sans pack trouvé devient une recherche
  par épisode : *Atashin'chi* (329 épisodes), le 2026-11-09, a fait
  357 recherches en 3 h 30 et des 429 en cascade. C'est aussi ce qui se
  passe à l'ajout de la série. `search-missing` ne cherche plus une
  saison d'anime de plus de 26 épisodes. Avant d'ajouter un long anime,
  vérifier qu'il existe en français (texte libre dans Prowlarr), et
  l'ajouter sans recherche initiale.
- Le skill `sans-fichier` liste les titres suivis que Sonarr/Radarr
  cherchent sans rien trouver, et vérifie pour chacun ce qui est possible.
  Il écarte ce qui n'est pas sorti (un film seulement en salle n'est pas
  sorti) et ce qui est sorti depuis moins de 7 jours : une release qui
  existe est grabée en un jour (4 jours au pire, mesuré le 2026-10-23).
- **Un fichier mauvais n'est jamais remplacé seul** (mauvais épisode,
  sous-titres décalés) : sans upgrade, toute release d'un titre présent est
  rejetée, REPACK correctif compris. Cas du 2026-10-19 : l'E01 de *Reborn as
  a Goblin* était l'E02 (erreur Crunchyroll), le REPACK de tous les groupes
  est resté ignoré. Le skill `remplacer-release` cherche une autre release,
  la grabe, force l'import et vérifie le contenu.
- **Fichiers posés en vrac** à la racine d'un dossier scanné : ignorés sans
  log. Utiliser *Manual Import*.
- **Un import manuel par l'API sans `downloadId` déplace le fichier** au lieu
  de le hardlinker : le torrent perd ses données et passe ABS dans clearr.
  Hors file d'attente, passer `"importMode": "hardlink"`. Pour réparer :
  `ln` du fichier de `library/` vers son ancien chemin sous `completed/`, puis
  vérifier le torrent dans Transmission.
- **Écritures asynchrones** : certaines écritures de config Servarr répondent
  `202 Accepted` et s'appliquent plus tard (observé de 0,5 s à 53 s). Un
  « lire → comparer » juste derrière voit encore l'ancienne valeur.
  `apply-arr-overrides.py` relit donc jusqu'à stabilisation (`settle()`) :
  il faut **60 s sans rien à corriger**, relu toutes les 10 s. Un
  `make arr-overrides` dure donc au moins 2 minutes (Sonarr puis Radarr).
- **Rapport de `make arr-overrides` en cas d'erreur** : les lignes
  `corrigé:` listent tout ce qui a été écrit, même si l'étape a échoué
  ensuite ; un indexeur en échec n'empêche pas de traiter les suivants. Exit 1
  dès qu'une ligne `erreur:` apparaît.
- **`make provision` / `make api-keys` : `ignoré:` ≠ `erreur:`**. `ignoré:`
  (exit 0) = prérequis pas encore en place (clé absente, conteneur arrêté,
  fichier à copier) : relancer une fois corrigé. `erreur:` (exit 1) = service
  injoignable ou réponse HTTP en erreur. Un élément ignoré n'empêche plus de
  traiter les autres (indexeurs, serveurs Seerr).
- **Un fichier déjà en place n'est jamais remplacé**, même s'il ne respecte
  pas les règles (importé avant le 2026-10-07, ou à la main) : sans upgrade,
  rien ne le rattrape. Le remplacer à la main (supprimer le fichier puis
  lancer une recherche, ou grab manuel dans l'UI).
- **Boucle de regrab** (avant le 2026-10-07) : un custom format qui matche le
  titre du post mais pas le nom du fichier (`MULTI` dans le titre, `FRENCH`
  dans le fichier) fait scorer la release plus haut que le fichier importé ;
  la même release a l'air d'un upgrade d'elle-même (12 grabs de *Coyote vs.
  Acme* le 29/09). Impossible sans upgrade ; à garder en tête si on les
  réactive.
- **Pas de login sur les arr depuis le LAN** (`authenticationRequired:
  disabledForLocalAddresses`, posé par `make arr-overrides`, 2026-11-16).
  Toute IP Docker compte comme locale : c'est sûr **seulement** parce que les
  arr ne partagent aucun réseau avec un service exposé (voir
  [Architecture](architecture.md#réseaux)). Depuis le WAN, le filtre LAN de
  Traefik répond 403 avant. Preuve : `make check-isolation`.
  Réglage relu au démarrage seulement : redémarrer l'arr après un changement.
- **Un indexeur se règle dans Prowlarr, pas dans l'arr.** Les applications
  Prowlarr sont en `fullSync` : toutes les 6 h, Prowlarr réécrit les
  indexeurs de Sonarr/Radarr depuis les siens. Un RSS coupé dans Radarr
  revient au sync suivant (testé le 2026-11-23 sur Nyaa.si). Le RSS se règle
  dans le profil de synchro de l'indexeur, donc pour **toutes** les apps à la
  fois. Radarr × Nyaa.si (0 grab, ~100 requêtes/jour) : laissé tel quel, par
  choix.
- **Ajouter un anime cherche chaque épisode, même si un pack de saison
  existe.** Pour un anime, Sonarr cherche la saison complète, puis chaque
  épisode quoi qu'il ait trouvé, et ne grabe qu'à la fin (codé en dur, aucun
  réglage). Ajout de *Slime* le 2026-11-22 : ~5 800 requêtes en 2 h, pack S01
  trouvé à la 1re requête mais grabé 48 min plus tard. Aucun 429 : accepté
  tel quel.
- **`trustedNetworks` = le réseau Docker du proxy**, pas le LAN : il désigne
  les proxies dont on croit le `X-Forwarded-For` (l'IP réelle du client dans
  les journaux).

## cross-seed

Re-partage sur d'autres trackers un fichier déjà téléchargé (même contenu,
autre `.torrent`), ce qui améliore le ratio sans télécharger une deuxième
fois. Déclenché à chaque import par un **Custom Script** Sonarr/Radarr
(`arr/scripts/cross-seed-notify.sh`), plus une recherche périodique.

- Le montage reste `/data` (cross-seed n'a pas de remote path mapping) ; ses
  liens vont dans `/data/.cross-seed-links`, **sous le même montage**.
- **Liens en hardlink** (`linkType: "hardlink"`, depuis le 2026-11-04), pas en
  symlink : la copie ne dépend plus de l'original. Si cross-seed ne peut pas
  créer de hardlink, il refuse de démarrer (pas de repli en symlink).
- La recherche périodique ne couvre que les torrents de moins de 30 jours
  (cadence 3 j / exclusion 9 j / 30 j, contraintes de validation de
  cross-seed). Un rattrapage complet se lance à la main, jamais en automatique.

### Pièges connus

- **Custom Script, pas Webhook** : le Webhook générique envoie un test sans
  vrai hash, cross-seed le rejette et **la connexion ne s'enregistre pas**.
- **Scripts montés en dossier** : `arr/scripts/` est vu en
  `/custom-scripts` (lecture seule) par Sonarr et Radarr. Un script modifié
  par `git pull` est pris en compte **tout de suite**, sans restart. Avant le
  2026-09-29, chaque script était monté seul sous `/config/custom-*.sh`, et
  le conteneur gardait l'ancienne version. `make provision` repointe une
  connexion restée sur l'ancien chemin.
- **Copie privée perdue quand l'original public part** (avant le
  2026-11-04) : l'arr retire un original Nyaa.si au ratio 1.5 avec ses
  données ; en symlink, sa copie sur un tracker privé pointait dans le vide
  (ABS dans clearr). Réglé par le hardlink. Réparer un ancien cas : recréer le
  fichier de la copie par hardlink depuis `library/`, puis vérifier le torrent.
- **Image tenue en `:6`** (depuis le 2026-12-31), pas `:latest` : la v7
  importe `config.js` dans sa base puis le renomme, ce qui échoue sur un
  fichier monté. Recherches et injections restent alors en pause, conteneur
  pourtant healthy. Pour passer en v7 :
  1. arrêter cross-seed et copier `${DATA_ROOT}/.arr/cross-seed/config`
     (la v6 refuse de démarrer sur une base migrée) ;
  2. retirer le montage de `config.js` du compose, copier le fichier dans ce
     dossier, passer l'image en `:7` ;
  3. `make update STACK=arr`, puis chercher `Migrated file config to database`
     dans les logs, et aucun `recovery mode`.

  Ensuite les réglages vivent en base : `config.js` et
  `CROSS_SEED_INDEXER_IDS` ne sont plus lus.
- **`useClientTorrents: true`** requis dans `arr/cross-seed/config.js`, sinon
  chaque notification échoue (`Torrent client does not have any torrent…`).
- **Les ID d'indexeur Prowlarr changent** quand un indexeur est recréé. Un ID
  obsolète dans `CROSS_SEED_INDEXER_IDS` ne produit **aucune erreur**,
  seulement `Found 0 torrents` à chaque fois. Après toute recréation
  d'indexeur, mettre à jour `arr/.env` puis `make up STACK=arr`.

## Voir aussi

- [Médias](medias.md) — ce qui se passe après l'import (Jellyfin, `.nfo`,
  Kodi, Seerr).
- [clearr](clearr.md) — supprimer un titre sans qu'il revienne.
- [Komga](komga.md) — les BD passent par Prowlarr mais **sans** arr.
