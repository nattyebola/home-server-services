[← Accueil](../README.md) · **Ernest**

# 🤖 Ernest : assistant IA

Assistant IA multi-comptes sur `ernest.<DOMAIN>` (public), issu de
[nattyebola/ernest-harness](https://github.com/nattyebola/ernest-harness).
Il répond avec du texte, des cartes, des schémas et des graphiques. Les
commandes du modèle tournent dans une sandbox gVisor sans réseau. Les modèles
passent par OpenRouter. Pas d'Ollama ici.

La doc de l'appli elle-même vit dans le harness (`docs/` du clone) ; cette
page ne couvre que son intégration au serveur.

## Comment c'est monté

```mermaid
flowchart LR
    Internet(("🌍")) -->|"443"| Traefik["🚦 Traefik"]
    Traefik -->|"traefik-ernest<br>(Traefik + php seuls)"| PHP["php<br>FrankenPHP + Mercure"]
    PHP --- PG[("postgres")]
    PHP --- VK[("valkey")]
    W["worker"] --- PG
    W --- VK
    W -->|"OpenRouter"| Internet
    PHP & W -->|"réseau interne"| SB["sandbox<br>gVisor, sans Internet"]
```

| Élément | Où |
|---|---|
| Code (build des images) | clone dédié, `HARNESS_DIR` dans `ernest/.env` |
| Secrets de l'appli | `$HARNESS_DIR/secrets/` (créés par `bin/secrets`) |
| Clé OpenRouter, User-Agent Wikimedia | `$HARNESS_DIR/.env.local` |
| Base, fichiers des comptes, `var/` | `${DATA_ROOT}/.ernest/{postgres,workspace,var}` |
| Compose | `ernest/docker-compose.yml` inclut celui du harness + `ernest/surcouche.yml` |

- **Pas d'image publiée** : `make up STACK=ernest` construit `ernest-php-prod`
  et `ernest-sandbox` depuis le clone. Jamais depuis un checkout de
  développement : ses modifications en cours partiraient en prod.
- **`include` + surcouche**, pas de copie du compose du harness. La surcouche
  ajoute ce qu'exige le dépôt (`cap_drop`, `/etc/localtime`, non-root,
  données sous `DATA_ROOT`) et les labels Traefik.
- **4 workers FrankenPHP** (`FRANKENPHP_WORKER_CONFIG: "num 4"`, 2026-12-14),
  pas le défaut de 2 × nombre de cœurs (48 ici). Chaque worker garde Symfony
  en mémoire (~6 Mio) : 91 Mio au repos au lieu de 369. Assez pour 2
  utilisateurs simultanés : la boucle agentique tourne dans `worker`, le flux
  Mercure dans le Go, et une requête PHP dure au pire 30 s (voix). Au-delà de
  4 requêtes en même temps, la suivante attend, elle n'échoue pas.
- **Versions figées, par exception** : postgres et valkey gardent les tags
  du harness. Postgres qui change de majeur = dump + réimport à la main.
- **Réseau `traefik-ernest`**, créé par `make network` avec un sous-réseau
  fixe (`ERNEST_SUBNET` du Makefile = `TRUSTED_PROXIES` de `ernest/.env`).
  Symfony croit le `X-Forwarded-For` de ce sous-réseau, qui sert au
  throttling du login : seuls Traefik et php y vivent (contrôlé par
  `make check-isolation`).

- **En veille après 1 h sans requête** ([mise en veille](exploitation.md#mise-en-veille)),
  jamais pendant une réponse. Réveil en ~5 s ; le worker suit quelques secondes
  après, un message envoyé tout de suite l'attend. Sessions et file de messages
  survivent (disque et postgres) ; Valkey, vidé, ne porte que des caches.

## Installation

```bash
git clone https://github.com/nattyebola/ernest-harness.git "$DATA_ROOT/.ernest/harness"
"$DATA_ROOT/.ernest/harness/bin/secrets"
cp ernest/.env.example ernest/.env   # HARNESS_DIR = le clone
```

Dans `$HARNESS_DIR/.env.local` (permissions 600) : `OPENROUTER_API_KEY=…`
et `WIKIMEDIA_USER_AGENT=…`. Prérequis hôte : gVisor (`runsc`) déclaré comme
runtime Docker.

```bash
make network
make up STACK=traefik     # rejoint traefik-ernest (coupure de quelques secondes)
make up STACK=ernest
docker exec ernest-php-1 bin/console doctrine:migrations:migrate -n
docker restart ernest-worker-1   # il boucle tant que les migrations manquent
```

### Premier compte

```bash
docker exec -it ernest-php-1 bin/console app:user:create vous@exemple.fr --admin --locale=fr --timezone=Europe/Paris
```

Mot de passe demandé sans écho (12 caractères minimum). Puis, en admin :

1. **Administration › Connecteurs** : ajouter un connecteur OpenRouter ;
   modèle et fournisseur sur la page **OpenRouter**.
2. **Utilisateurs › le compte › Modèles autorisés** : les modèles payants
   sont refusés par défaut, admin compris.
3. Les comptes suivants se créent dans **Administration › Utilisateurs**.

## Mettre à jour

Par `make update STACK=ernest`, et dans `make update-all` (avant traefik). Une
mise à jour d'Ernest, c'est du code : le dernier commit de `main` du harness.

```mermaid
flowchart LR
    A["tour en cours ?"] -->|"oui : échec,<br>update-all continue"| X(("reportée"))
    A -->|non| B["git pull --ff-only<br>du clone"]
    B --> C["build --pull<br>php, sandbox"]
    C --> D["up --wait<br>php seul"]
    D --> E["migrations<br>Doctrine"]
    E --> F["up --wait<br>worker, sandbox"]
```

| Étape | Où |
|---|---|
| Aucun tour ni téléchargement de modèle en cours, puis `git pull --ff-only` | `scripts/ernest-update.sh pre` |
| Images reconstruites, étiquetées du commit (`org.opencontainers.image.version`) | `make update`, label de `ernest/surcouche.yml` |
| Migrations, une fois php à jour et **avant** le worker | `scripts/ernest-update.sh post` |
| Journal pour le skill `changelogs` : commit avant → après, lien `compare/<avant>...<après>` du dépôt | `scripts/image-versions.py` (le worker, même image que php, n'y figure pas) |

> [!WARNING]
> **Historique du harness réécrit** (force-push) : `git pull --ff-only`
> refuse et l'update d'Ernest échoue. Vérifier que le clone n'a rien de
> propre (`git -C "$HARNESS_DIR" status`, `git diff --stat HEAD origin/main`),
> puis `git -C "$HARNESS_DIR" reset --hard origin/main` (garde `secrets/` et
> `.env.local`, ignorés par git) et relancer `make update STACK=ernest`.

> [!WARNING]
> Avant la 1.0, une mise à jour d'Ernest peut changer ses formats et perdre
> des conversations (avertissement du harness).

## Programmes scolaires (bibliothèque)

Base de connaissance des programmes officiels, de la maternelle à la 3e, qu'Ernest
consulte avant de faire une leçon, un exercice ou un quiz. Elle vit hors dépôt :
`${DATA_ROOT}/.ernest/workspace/_library/programmes-scolaires/` (visible dans
**Administration › Bibliothèque**, `/library/admin/programmes-scolaires/` pour l'agent).

| Élément | Rôle |
|---|---|
| `<classe>/<matière>.md` | Une fiche par classe et matière : source (BO), sommaire avec numéros de ligne, « En bref » (limites du niveau), notions, attendus, exemples |
| `NOTIONS.md` | Une ligne par notion, pour trouver sa classe avec `grep` |
| `progressions/` | Les « En bref » de français et de maths, classe après classe |
| `INDEX.md` | Mode d'emploi et liste des fiches |

- **Consignes** : **Administration › Prompt système › Consignes complémentaires**
  (fr et en) : demander la classe si elle manque, lire la fiche, rester dans ses
  limites, citer le BO.
- **Plus de 60 fichiers = l'agent ne voit que le nom du dossier** (`Library::MAX_LINES`) :
  c'est la consigne qui lui donne le chemin. Dossier renommé = consigne à changer.

> [!WARNING]
> **Valable pour 2026-2027 seulement.** Les nouveaux programmes arrivent classe par
> classe : à chaque rentrée, comparer les fiches aux tableaux d'Éduscol
> ([cycle 1](https://eduscol.education.gouv.fr/4341/enseigner-au-cycle-1),
> [2](https://eduscol.education.gouv.fr/4347/enseigner-au-cycle-2),
> [3](https://eduscol.education.gouv.fr/4356/enseigner-au-cycle-3),
> [4](https://eduscol.education.gouv.fr/4362/enseigner-au-cycle-4)).
> Rentrée 2027 : CE1, CE2, CM2, 6e (sciences, histoire-géo, EPS…) et 4e (français,
> maths, langues). Rentrée 2028 : 3e.

## Middlewares Traefik

`rate-limit@docker,noindex@docker,hsts@docker`. **Pas
`security-headers@docker`** : son `Referrer-Policy: no-referrer` fait
envoyer `Origin: null` sur tout POST, et la protection CSRF d'Ernest lit
l'en-tête `Origin` (le login échouerait). Ernest pose lui-même
X-Frame-Options, nosniff, Referrer-Policy et CSP. `noindex@docker` ajoute le
seul `X-Robots-Tag`, qu'Ernest n'envoie pas en prod. Pas de `compress` :
Caddy compresse déjà.

## Pièges connus

- **FrankenPHP sous `cap_drop: ALL` : « Operation not permitted »**. Son
  binaire porte `cap_net_bind_service=ep` : sans cette capacité, le noyau
  refuse l'exec. D'où `cap_add: NET_BIND_SERVICE` sur php seul.
- **Chemin relatif dans la surcouche = relatif au clone**, pas à `ernest/`
  (le premier fichier de l'include fixe le dossier du projet). Et une chaîne
  opaque comme `security_opt: seccomp=./…` n'est pas résolue du tout :
  Docker la lit dans `ernest/`. Chemins absolus, et `!override` pour
  remplacer une liste.
- **Noms d'images du harness** (`harness-php-prod`, `harness-sandbox`) :
  partagés avec une instance de dev sur la même machine. La surcouche les
  renomme, sinon un build de prod écraserait celui de dev.
- **`ernest/.env` absent** : `compose config` échoue (le chemin de l'include
  en vient). Le dashboard ignore alors la stack au lieu de planter.
- **`make up` ne reconstruit pas** une image qui existe déjà, même si le
  clone a changé : la prod restait sur l'ancien code (2026-12-11). Mettre à
  jour par `make update STACK=ernest`, qui reconstruit (voir « Mettre à jour »).
- **`container ernest-worker-1 is unhealthy` pendant une mise à jour**
  (corrigé le 2026-12-15) : le worker lit la base dès son démarrage et plante
  (`Undefined column`) tant que les migrations manquent. Elles passaient après
  le `up --wait`, qui échouait donc avant elles. Si ça revient :
  `scripts/ernest-update.sh post`, puis `docker restart ernest-worker-1`.
- **`pull` sur une image construite ici** : « pull access denied for
  ernest-php-prod ». `--ignore-buildable` couvre php et sandbox, pas le
  worker (même image, sans `build:`) : d'où son `pull_policy: never`.
- **Rien n'arrive en direct, `/.well-known/mercure` en 401** (corrigé dans le
  harness le 2026-12-11, `69447a9`) : nom du cookie d'abonnement différent
  entre Symfony hors debug (`__Secure-mercure_access_token`) et le hub
  (`mercure_access_token`). Le tour tourne, la page ne voit rien.
  Depuis `5d47ef2` (2026-12-16), les deux utilisent `__Secure-…` en prod : ne
  pas définir `MERCURE_COOKIE_NAME` ici (réservé au dev, en HTTP simple).
- **Rate-limit** : la page de login fait 60 requêtes au premier chargement
  (burst de 100, mesuré le 2026-12-11). Une page de conversation très
  chargée n'a pas été mesurée : un 429 viendrait de là.

## Sauvegarde

Dans `make backup` depuis le 2026-12-11 : dump `pg_dump --create` de la base
`app` et de ses rôles, plus tout `${DATA_ROOT}/.ernest` sauf `postgres/`
(clone avec `secrets/` et `.env.local`, fichiers des comptes, `var/`).
Restauration : étape « 3b. Ernest » de `make restore`, détail dans
[Sauvegarde](sauvegarde.md).
