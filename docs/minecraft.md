[← Accueil](../README.md) · **Minecraft**

# ⛏️ Minecraft : serveur du LAN, à la demande

Serveur Minecraft Java pour jouer à la maison. **Éteint par défaut** : on
l'allume quand les enfants veulent jouer. Joignable depuis le LAN seulement.

```sh
make up STACK=minecraft-server      # allumer (prêt en ~10 s)
make down STACK=minecraft-server    # éteindre : enregistre le monde d'abord
```

Dans le jeu : *Multijoueur → Ajouter un serveur* → l'IP LAN du serveur
(`MINECRAFT_HOST_IP`), port par défaut. Le client doit être **exactement dans
la même version** que `VERSION` du compose (26.4.1).

## Comment c'est monté

| Sujet | Choix | Pourquoi |
|---|---|---|
| Image | `itzg/minecraft-server:latest` | pas d'image officielle Mojang ; celle-ci est la référence communautaire |
| Version du jeu | **figée** (`VERSION`) | elle doit être celle des clients, et une montée convertit le monde sans retour |
| Redémarrage | `restart: "no"` | oublié allumé, il ne revient pas après un redémarrage de la machine |
| Réseau | port 25565 publié sur l'IP LAN, hors Traefik | protocole TCP propre au jeu ; vide = hôte seul |
| Comptes | hors ligne (`ONLINE_MODE=FALSE`) | les inventaires sont rattachés au pseudo |
| Données | `${DATA_ROOT}/.minecraft` | monde (`MINECRAFT_LEVEL`), `ops.json`, `server.properties` |
| Dashboard | absent | il ne liste que les services exposés par Traefik |

Les réglages de jeu (difficulté, mode, PvP…) se changent dans
`${DATA_ROOT}/.minecraft/server.properties`, serveur éteint. L'image n'y
réécrit que ce que le compose définit.

## Console

```sh
docker exec minecraft-server-minecraft-1 rcon-cli list
docker exec -it minecraft-server-minecraft-1 rcon-cli     # interactive
```

Le mot de passe RCON est tiré au hasard à chaque démarrage et connu du seul
conteneur : rien à configurer. Le port RCON n'est pas publié.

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
jamais le jeu, et **allume** le serveur. `make update-all` le saute s'il est
éteint, et le redémarre s'il est allumé.

## Pièges connus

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
