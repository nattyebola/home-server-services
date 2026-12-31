[← Accueil](../README.md) · **Installation**

# 🚀 Installation

Vingt-deux étapes en quatre phases. **L'ordre n'est pas cosmétique** : chaque
phase produit ce dont la suivante a besoin.

```mermaid
flowchart LR
    subgraph P1["① Préparation · ~30 min"]
        direction TB
        s1["1-4 · repo, .env.shared,<br>réseau, secrets"] --> s5["5-6 · VPN, montages<br>(optionnels)"] --> s7["7 · DNS"]
    end
    subgraph P2["② Démarrage · ~15 min"]
        direction TB
        s8["8 · traefik"] --> s9["9-10 · jellyfin,<br>nextcloud"] --> s11["11 · vpn"] --> s12["12 · arr"] --> s13["13 · seerr, komga"]
    end
    subgraph P3["③ Provisionnement · ~15 min"]
        direction TB
        s14["14 · make api-keys"] --> s15["15 · restart arr"] --> s16["16 · arr-overrides"] --> s17["17 · make provision"] --> s18["18 · indexeurs"]
    end
    subgraph P4["④ Finalisation · ~10 min"]
        direction TB
        s19["19 · dashboard"] --> s20["20 · vérifier"] --> s21["21 · backup + cron"] --> s22["22 · Kodi (optionnel)"]
    end
    P1 --> P2 --> P3 --> P4
```

> [!CAUTION]
> **Ne jamais copier un `.example` sans remplir ses valeurs.** Un chemin
> d'exemple (`/path/to/…`) dans un override fait créer par Docker toute
> l'arborescence bidon, **en root**, sur l'hôte. Les cibles `make` refusent de
> démarrer tant que `.env.shared` contient les valeurs d'exemple ou que
> `DATA_ROOT` n'existe pas.

## Prérequis

| | Élément | Remarque |
|---|---|---|
| ✅ | Hôte **Linux natif** (bare metal ou VM Linux) | Windows/WSL2 non supporté, voir [Dépannage](depannage.md#windows--wsl2) |
| ✅ | Docker Engine + **Compose v2** (`docker compose`), `make`, `git` | |
| ✅ | Un domaine dont vous gérez le DNS, et les ports 80/443 redirigés vers la machine (443 en TCP **et** UDP) | Let's Encrypt par challenge HTTP ; UDP pour HTTP/3 |
| ✅ | `python3` | stdlib seule, aucun paquet pip |
| ✅ | [`restic`](https://restic.net/), `logrotate` | logrotate tourne sans root, avec son propre fichier d'état |
| VPN | module noyau `ip_tables` chargé | absent par défaut sur les Ubuntu récents : `echo ip_tables \| sudo tee /etc/modules-load.d/ip-tables.conf && sudo modprobe ip_tables` |
| VPN | Docker qui attend l'IPv4 du LAN au boot | si `WEBPROXY_HOST_IP` est une IP LAN : sans ça, `webproxy` peut rester arrêté après un redémarrage ([détail](#docker-et-lip-du-lan-au-démarrage)) |
| VPN | une config OpenVPN (`.ovpn`) | testé avec AirVPN |
| option | GPU exposant `/dev/dri/renderD128` | transcodage Jellyfin, à déclarer dans `jellyfin/docker-compose.override.yml` (voir son `.example`) ; sans GPU, rien à faire |
| option | Kodi 19+ avec `jellyfin-kodi` en mode sync | pour l'addon de l'étape 22 |

### Docker et l'IP du LAN au démarrage

`webproxy` publie son port sur l'IP LAN (`WEBPROXY_HOST_IP`). Si Docker
démarre avant que la carte réseau ait son adresse, la publication échoue
(`cannot assign requested address`) et **Docker ne réessaie pas**, malgré
`restart: unless-stopped`.

`NetworkManager-wait-online` ne protège pas : constaté le 2026-11-09, il a
rendu la main 5 s avant même le lien Ethernet. Un drop-in fait attendre Docker
(30 s au plus, pour qu'un câble débranché ne bloque pas tout) :

```sh
sudo tee /etc/systemd/system/docker.service.d/wait-lan-ip.conf >/dev/null <<'EOF'
[Service]
ExecStartPre=/bin/sh -c 'for i in $(seq 30); do ip -4 -o addr show <interface> | grep -q inet && exit 0; sleep 1; done; exit 0'
EOF
sudo systemctl daemon-reload
```

`<interface>` : celle du LAN (`ip -4 -br addr`). Déjà tombé dans ce cas :
`make up STACK=vpn` relance `webproxy`.

> [!WARNING]
> Ne pas le relancer par `docker start`/`make restart` : il repart `Up` mais
> **sans aucun réseau** (endpoint resté cassé), donc `unhealthy`, et `make up`
> le voit démarré et n'y touche plus (constaté le 2026-11-10). Dans ce cas :
> `docker rm -f vpn-webproxy-1 && make up STACK=vpn` (relais sans état).

## ① Préparation

### 1. Cloner

```sh
git clone <url-du-repo> server && cd server
```

### 2. Valeurs partagées

```sh
cp .env.shared.example .env.shared
```

| Variable | Valeur |
|---|---|
| `PUID` / `PGID` | uid/gid du propriétaire des fichiers créés (`id`) |
| `RENDER_GID` | `getent group render` (si GPU) |
| `DOCKER_GID` | `getent group docker` : le `socket-proxy` lit le socket Docker sans root |
| `DOMAIN` | votre domaine |
| `DATA_ROOT` | où vivent les données, idéalement un disque avec de la place |
| `LAN_CIDR` | plage du réseau local : c'est elle qui restreint les services LAN-only |
| `DNS_PRIMARY` / `DNS_SECONDARY` | résolveurs forcés (Cloudflare par défaut) |
| `UPDATE_JOURNAL` | `1` pour journaliser les montées de version (skill `/changelogs` de Claude Code), vide sinon |
| `WAN_AUDIT` | `1` pour que `/server-report` (Claude Code) lance `scripts/wan-audit.py`, vide sinon |

### 3. Réseaux Docker partagés

```sh
make network
```

### 4. Secrets de chaque stack

```sh
cp traefik/.env.example    traefik/.env      # ACME_EMAIL, TLS_PQ_ONLY (0 = accepter les clients TLS sans ML-KEM)
cp nextcloud/.env.example  nextcloud/.env    # POSTGRES_*, NEXTCLOUD_ADMIN_*
cp vpn/.env.example        vpn/.env          # OPENVPN_USERNAME/PASSWORD, WEBPROXY_HOST_IP (IP LAN, ou vide = hôte seul)
cp arr/.env.example        arr/.env          # clés API : remplies aux étapes 14 et 18
cp minecraft-server/.env.example minecraft-server/.env   # facultatif : licence, IP LAN, monde
```

### 5. Config OpenVPN *(si stack `vpn`)*

Déposer le `.ovpn` du fournisseur dans `vpn/custom/` (dossier gitignoré, à
créer : `mkdir -p vpn/custom`) (voir
[haugene/docker-transmission-openvpn](https://haugene.github.io/docker-transmission-openvpn/),
`OPENVPN_PROVIDER=CUSTOM`).

### 6. Montages personnels *(optionnel)*

```sh
cp jellyfin/docker-compose.override.yml.example  jellyfin/docker-compose.override.yml
cp nextcloud/docker-compose.override.yml.example nextcloud/docker-compose.override.yml
# puis remplacer chaque /path/to/… par un vrai chemin
```

`arr/docker-compose.override.yml` n'est à créer que pour mettre la
bibliothèque ailleurs que `${DATA_ROOT}/library`.

### 7. DNS

Un enregistrement A/AAAA vers l'IP publique pour chaque sous-domaine déployé :

| Toujours | Selon les stacks |
|---|---|
| `DOMAIN`, `www.DOMAIN` (dashboard) | `nextcloud.` · `jellyfin.` · `seerr.` · `komga.` |
| | `transmission.` (vpn) · `prowlarr.` `sonarr.` `radarr.` `clearr.` (arr) |

## ② Démarrage

### 8. Traefik, en premier

```sh
make up STACK=traefik
make logs STACK=traefik     # vérifier l'obtention des certificats
```

### 9. Jellyfin

```sh
make up STACK=jellyfin
cp jellyfin/.env.example jellyfin/.env      # JELLYFIN_ADMIN_USER/PASSWORD
```

Créer le compte admin dans l'assistant (`https://jellyfin.<DOMAIN>`), puis
reporter ses identifiants dans `jellyfin/.env`. Ils ne servent qu'aux deux
opérations que Jellyfin refuse à une clé API : créer la première clé API
(étape 14) et le compte propriétaire de Seerr (étape 17). Les bibliothèques
sont créées à l'étape 17.

### 10. Nextcloud

```sh
make up STACK=nextcloud
```

Le compte admin est créé depuis `nextcloud/.env`, et les réglages de
reverse-proxy (`trusted_domains`, `overwriteprotocol`, `trusted_proxies`,
`overwrite.cli.url`) sont posés par le compose : rien à faire à la main pour
`https://nextcloud.<DOMAIN>`. Les flux de l'app News se
rafraîchissent seuls, via le cron de l'hôte (`cron.php`, étape
`make cron-install`).

### 11. VPN / Transmission

```sh
make up STACK=vpn
```

Client torrent à pointer sur `https://transmission.<DOMAIN>/transmission/rpc`.

### 12. Arr *(après `vpn`, dont il rejoint le réseau)*

```sh
make up STACK=arr
```

### 13. Seerr et Komga

```sh
make up STACK=seerr     # après jellyfin et arr ; démarre non configuré (étape 17)
make up STACK=komga     # ne dépend que de Traefik
```

> [!WARNING]
> **Réclamer Komga tout de suite** : la première visite de
> `https://komga.<DOMAIN>` crée le compte admin, et le service est public.
> Puis *Settings → Libraries → Add* →
> `/data_root/.transmission/data/completed/bd`.

`make up` crée au préalable **tous** les dossiers
de données montés par la stack, au nom de l'utilisateur qui lance `make` :
laissés à Docker, ils naîtraient en root et presque tous les services
planteraient en boucle sur `Permission denied` (vérifié sur une installation
neuve le 2026-09-29).

[Minecraft](minecraft.md) est indépendant du reste et facultatif :
`make up STACK=minecraft-server` une première fois, puis un clic sur sa carte
du dashboard suffit.

## ③ Provisionnement

### 14. Collecter les clés API

```sh
make api-keys
```

Les clés sont générées au premier démarrage, donc impossibles à connaître
avant. La commande lit celles de Prowlarr/Sonarr/Radarr, demande celle de
cross-seed, crée la clé Jellyfin et écrit le tout dans `arr/.env`, sans
écraser une valeur déjà présente.

### 15. Redémarrer arr

```sh
make up STACK=arr       # cross-seed repart avec les vraies clés
```

### 16. Profils qualité

```sh
make arr-overrides      # profils, custom formats, tailles, délai, Jellyfin, .nfo…
```

Crée les six profils de `arr/profiles/` (voir
[Règles de sélection](telechargement.md#règles-de-sélection)). Sur une
installation neuve, les profils par défaut de Sonarr/Radarr (`Any`, `HD-1080p`…)
restent à côté : les supprimer dans l'UI une fois les nouveaux en place.

### 17. Le reste de la configuration

```sh
make provision
```

Crée ce qui se faisait à la main dans les UI :

- bibliothèques Jellyfin **Films / Séries / Animés** ;
- applications Sonarr/Radarr dans Prowlarr, Transmission comme client (et sa
  catégorie `bd`) ;
- root folders `/data_root/library/…` et **remote path mapping** : sans lui,
  les téléchargements ne sont jamais importés, en silence (voir
  [pourquoi](telechargement.md#hardlinks--un-fichier-deux-chemins)) ;
- Connections cross-seed et marqueurs de fin de saison, tags ;
- toute la configuration de Seerr (compte propriétaire, bibliothèques,
  Sonarr/Radarr avec les profils de l'étape 16, premier scan).

**Après l'étape 16**, parce que Seerr désigne les profils par leur nom.
**Additif et relançable** : ne réécrit jamais un objet existant (sauf
l'hôte, la catégorie et le dossier du client Transmission des arr, réalignés),
et un service arrêté ne fait échouer que ce qui le concerne.

### 18. Indexeurs Prowlarr

```sh
cp arr/profiles/prowlarr-indexers.json.example arr/profiles/prowlarr-indexers.json
# l'adapter, puis :
make provision
```

- Ce fichier est **gitignoré** (il nomme vos trackers) mais sauvegardé. Il ne
  contient **aucun secret** : les `apikey`/`passkey` y sont désignés par nom
  de variable, à renseigner dans `arr/.env`. Un indexeur dont la variable
  manque n'est pas créé, et le script le signale.
- N'y lister que ce qui **diffère du défaut** de la définition Cardigann.
  Pour trouver un `definitionName` :
  ```sh
  docker exec arr-prowlarr-1 curl -s -H "X-Api-Key: <clé>" \
    http://localhost:9696/api/v1/indexer/schema \
    | python3 -c 'import json,sys; [print(i["definitionName"], "—", i["name"]) for i in json.load(sys.stdin)]' \
    | grep -i <tracker>
  ```
- **Tracker sans définition dans Prowlarr** : écrire un YAML Cardigann dans
  `${DATA_ROOT}/.arr/prowlarr/config/Definitions/Custom/<id>.yml` (hors dépôt,
  il nomme le tracker ; sauvegardé avec la config de Prowlarr), puis
  *System → Tasks → Indexer Definition Update*. Son `id` devient le
  `definitionName`, et le reste se déclare comme pour un autre indexeur.
  **Provisoire** : dès que Prowlarr livre une définition officielle, supprimer
  ce YAML ; si le `definitionName` officiel diffère, recréer l'indexeur et
  reporter son nouvel ID dans `CROSS_SEED_INDEXER_IDS`.
- Reporter les ID dans `CROSS_SEED_INDEXER_IDS` (`arr/.env`, l'ID est dans
  l'URL de l'indexeur), puis `make up STACK=arr`.

> [!WARNING]
> Un ID d'indexeur **change si l'indexeur est recréé**, et un ID obsolète ne
> produit aucune erreur, seulement des recherches cross-seed vides.

## ④ Finalisation

### 19. Dashboard

```sh
make dashboard-refresh      # sinon le domaine nu reste vide jusqu'au premier cron
```

### 20. Vérifier

`https://<DOMAIN>`, `nextcloud.`, `jellyfin.`, `seerr.`, `komga.`, et
depuis le LAN `transmission.`, `sonarr.`, `clearr.`… Le dashboard montre d'un
coup d'œil ce qui répond.

### 21. Sauvegardes et tâches planifiées

```sh
make backup          # 1re fois : crée le dépôt et ~/.config/server-restic-password
make cron-install    # installe les 12 tâches du dépôt, sans toucher aux vôtres
make veille-install  # réveil au clic des services en veille (docs/exploitation.md)
```

> [!IMPORTANT]
> Copier **immédiatement** `~/.config/server-restic-password` dans un
> gestionnaire de mots de passe : sans lui, la sauvegarde est illisible.

Détail des tâches : [Exploitation](exploitation.md#tâches-planifiées).

### 22. Addon Kodi *(optionnel, sur la machine qui fait tourner Kodi)*

```sh
make kodi-install     # ou KODI_HOME=/autre/.kodi
```

Redémarrer Kodi. Si l'entrée n'apparaît pas : *Paramètres → Extensions → Mes
extensions → Menus contextuels*. Nécessite le plugin Jellyfin **Kodi Sync
Queue** ; détails dans [`kodi/README.md`](../kodi/README.md).

## Réglages restés manuels

Ces réglages ne sont pas provisionnés. Ils sont conservés par la sauvegarde,
mais à refaire sur une installation neuve :

- plugins Jellyfin, transcodage matériel VAAPI ;
- le port d'écoute Transmission ouvert côté VPN (`settings.json`).

### Hôte : fail2ban (SSH ouvert au WAN)

La box redirige le port 22 et SSH accepte les mots de passe (choix assumé).
Les réglages Debian par défaut (bannissement de 10 min) laissaient revenir les
mêmes IP en boucle : environ 3 500 échecs par jour. À poser **hors du repo**,
dans `/etc/fail2ban/jail.d/local.conf` :

```ini
[sshd]
bantime  = 1h
findtime = 1h
maxretry = 5

[recidive]
# une IP bannie 3 fois en une journée l'est pour une semaine
enabled  = true
bantime  = 1w
findtime = 1d
```

```sh
sudo fail2ban-client reload
sudo fail2ban-client status sshd    # ou pkexec depuis la session GNOME
```

> [!WARNING]
> 5 échecs de mot de passe en une heure depuis une même IP la bloquent une
> heure, y compris la vôtre.

### Hôte : `/etc/hosts`

Sur le serveur, le domaine et chaque sous-domaine pointent vers son IP LAN :

```
<IP_LAN>  <DOMAIN>
<IP_LAN>  www.<DOMAIN>
<IP_LAN>  clearr.<DOMAIN>
<IP_LAN>  jellyfin.<DOMAIN>
<IP_LAN>  komga.<DOMAIN>
<IP_LAN>  minecraft-server.<DOMAIN>
<IP_LAN>  nextcloud.<DOMAIN>
<IP_LAN>  prowlarr.<DOMAIN>
<IP_LAN>  radarr.<DOMAIN>
<IP_LAN>  seerr.<DOMAIN>
<IP_LAN>  sonarr.<DOMAIN>
<IP_LAN>  transmission.<DOMAIN>
```

Un sous-domaine ajouté plus tard doit y être ajouté aussi.

> [!WARNING]
> Conséquence : depuis le serveur, « l'IP publique » résolue est en fait
> l'IP LAN. Un test d'exposition lancé depuis l'hôte voit donc tout port
> en écoute comme ouvert au WAN. Pour tester ce que voit Internet, résoudre
> via un résolveur public (`dig +short A <DOMAIN> @1.1.1.1`) et sonder depuis
> le conteneur VPN, qui sort par AirVPN :
> `docker exec vpn-transmission-vpn-1 timeout 6 bash -c "</dev/tcp/<IP>/<port>"`.
