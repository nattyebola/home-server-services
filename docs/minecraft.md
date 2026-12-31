[← Accueil](../README.md) · **Minecraft**

# ⛏️ Minecraft : serveur du LAN, à la demande

Serveur Minecraft Java pour jouer à la maison. Joignable depuis le LAN
seulement.

**Un clic sur sa carte du dashboard le réveille**, puis ouvre sa page
d'administration. Il **se rendort seul après 30 min sans joueur**, monde
enregistré ([mise en veille](exploitation.md#mise-en-veille)).

```sh
make up STACK=minecraft-server      # première fois, ou après un `make down`
make veille STACK=minecraft-server  # endormir tout de suite (refusé si quelqu'un joue)
make down STACK=minecraft-server    # arrêter pour de bon : plus réveillable d'un clic
```

Dans le jeu : *Multijoueur → Ajouter un serveur* → l'IP LAN du serveur
(`MINECRAFT_HOST_IP`), port par défaut. Le client doit être **exactement dans
la même version** que `VERSION` du compose (26.4.1).

## Page d'administration

`https://minecraft-server.<DOMAIN>`, depuis le LAN. Elle montre les joueurs
connectés et permet de :

- changer le **mode de jeu** d'un joueur (survie, créatif, aventure, spectateur) ;
- **téléporter** un joueur vers un autre ;
- **passer la nuit** : réveil au matin suivant, beau temps. Le bouton n'apparaît
  que la nuit.

> [!WARNING]
> **Pas de mot de passe** : toute personne sur le LAN peut s'en servir, enfants
> compris. Aucune commande libre n'est possible, seulement ces trois actions.
> `make switch-lan-only-middleware` sans `SERVICE=` l'ouvre aussi au WAN.

## Comment c'est monté

| Sujet | Choix | Pourquoi |
|---|---|---|
| Image | `itzg/minecraft-server:latest` | pas d'image officielle Mojang ; celle-ci est la référence communautaire |
| Version du jeu | **figée** (`VERSION`) | elle doit être celle des clients, et une montée convertit le monde sans retour |
| Redémarrage | `restart: "no"` | oublié allumé, il ne revient pas après un redémarrage de la machine |
| Arrêt auto | [`veille.py`](exploitation.md#mise-en-veille), 30 min sans joueur (`scripts/minecraft-libre.sh`) | pas `ENABLE_AUTOSTOP` de l'image : arrêté par elle, il ne serait pas « en veille » donc pas réveillable d'un clic |
| Administration | conteneur `admin` (Python sans dépendance), RCON sur le réseau privé de la stack | trois actions fixes ; un panneau complet (Crafty…) voudrait gérer le serveur à la place du dépôt |
| Réseau | port 25565 publié sur l'IP LAN, hors Traefik | protocole TCP propre au jeu ; vide = hôte seul |
| Comptes | hors ligne (`ONLINE_MODE=FALSE`) | les inventaires sont rattachés au pseudo |
| Données | `${DATA_ROOT}/.minecraft` | monde (`MINECRAFT_LEVEL`), `ops.json`, `server.properties` |

Les réglages de jeu (difficulté, mode, PvP…) se changent dans
`${DATA_ROOT}/.minecraft/server.properties`, serveur éteint. L'image n'y
réécrit que ce que le compose définit.

## Console

```sh
docker exec minecraft-server-minecraft-1 rcon-cli list
docker exec -it minecraft-server-minecraft-1 rcon-cli     # interactive
```

Le mot de passe RCON est tiré au hasard à chaque démarrage ; la page
d'administration le relit dans `server.properties`. Rien à configurer, et le
port RCON n'est pas publié.

> [!WARNING]
> **Aucune authentification** : n'importe qui sur le LAN peut prendre le pseudo
> d'un opérateur et en avoir les droits. Ne jamais mettre
> `MINECRAFT_HOST_IP=0.0.0.0` ni rediriger le port 25565 sur la box. Ouvrir le
> serveur à l'extérieur demanderait d'abord une vraie authentification.

## Changer de version du jeu

1. `make down STACK=minecraft-server`, puis copier `${DATA_ROOT}/.minecraft`
   ailleurs : **seul retour arrière possible**.
2. Changer `VERSION` dans `minecraft-server/docker-compose.yml`, puis
   `make up STACK=minecraft-server` : le monde est converti au démarrage.
3. Passer les clients dans la même version.

`make update STACK=minecraft-server` ne met à jour que l'image (Java, scripts),
jamais le jeu, et **allume** le serveur. `make update-all` fait de même s'il est
allumé ou en veille (il se rendort ensuite), et le saute après un `make down`.

## Pièges connus

- **Page d'administration ouverte, « ne répond pas »** : le jeu démarre encore
  (~10 s), ou il est tombé (`make logs STACK=minecraft-server`).
- **Commandes de temps changées en 26.x** : `time query daytime` n'existe plus,
  c'est `time query day`. À revérifier après un changement de version du jeu,
  la page s'en sert.
- **`ONLINE_MODE` à `TRUE` = inventaires vides** : les identifiants des joueurs
  changent. Les anciens restent sur le disque, repasser à `FALSE` les retrouve.
- **Ne pas utiliser les variables `OPS`/`WHITELIST` de l'image** : elles
  cherchent les identifiants chez Mojang, pas les identifiants hors ligne.
  Utiliser `/op <pseudo>` en console.
- **Heures en UTC dans les logs du jeu** (`[10:17:44]` pour 11 h 17) : Java
  ignore ici le montage de `/etc/localtime`. Sans effet sur le jeu.
- **`Tried to load unrecognized recipe … minecraft:chain`** à la première
  connexion d'un joueur venu de la 1.20.6 : objet renommé par Mojang, sans
  conséquence.
- **Conteneur qui s'arrête aussitôt, `Please accept the Minecraft EULA`** :
  `MINECRAFT_EULA` vide et pas d'`eula.txt` dans les données.
