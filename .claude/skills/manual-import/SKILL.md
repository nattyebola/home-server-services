---
name: manual-import
description: Débloque les téléchargements terminés que Sonarr/Radarr refusent d'importer tout seuls (état importBlocked/importPending dans la file), en distinguant ce qui s'importe sans risque, ce qui demande de choisir une cible, et ce qu'il ne faut pas importer du tout. À utiliser quand l'utilisateur signale un téléchargement fini qui n'apparaît pas dans la bibliothèque, un titre « manquant » alors qu'il a été grabé, une entrée bloquée dans la file d'attente, ou demande de traiter les imports manuels en attente.
---

# manual-import — débloquer les imports en attente

## Contexte

Un téléchargement à 100 % n'est pas un titre importé. Sonarr et Radarr
rangent dans leur file, en `importBlocked` ou `importPending`, tout ce
qu'ils ont refusé d'importer automatiquement — et **rien ne les en sort
tout seul** : ni le temps, ni un redémarrage, ni la recherche périodique.
L'item continue de compter comme manquant dans `wanted/missing`. Le
dashboard les compte (cartes « Bloqués » et « En attente », par
téléchargement), mais ne dit pas quoi en faire : c'est le rôle de ce skill.

C'est le piège de diagnostic principal sur cette infra. Le 2026-08-29, sur
20 titres comptés manquants, **5 étaient en réalité téléchargés à 100 % et
coincés là** — dont trois épisodes de *Tomb Raider King* depuis quatre
jours et *One Piece* S23E17 depuis presque un mois. Avant de conclure
« aucune release trouvée », toujours croiser avec la file.

Deux vues portent des informations différentes, et il faut les deux :

- `GET /api/v3/queue` donne le **motif** du blocage (`statusMessages`) ;
- `GET /api/v3/manualimport?downloadId=…` donne les **candidats** fichier
  par fichier, avec la cible que l'arr a su résoudre et ses `rejections`.

Un candidat sans aucun rejet peut très bien être bloqué côté file : c'est
le cas le plus fréquent ici.

## Les cinq familles de blocage

`scripts/manual-import.py list` les sépare, parce qu'elles n'appellent pas
la même décision. **Ne jamais les traiter en bloc.**

1. **IMPORTABLE** — aucun rejet, cible résolue. Le blocage vient de la
   file : typiquement *« matched to series/movie by ID, automatic import is
   not possible »*, c'est-à-dire une release dont le titre ne se parse pas
   et que l'arr n'a rattachée qu'en relisant l'historique du grab. Import
   direct, sans risque. C'était le cas des trois *Tomb Raider King* et de
   *La vie est un miracle*. **Depuis le 2026-10-27, un cron le fait toutes
   les 15 min** (`apply --by-id-only`, journal `arr/manual-import.log`) : un
   cas « matched by ID » encore en file veut dire que le cron n'a pas encore
   tourné, que l'item a un autre motif en plus, ou une langue douteuse.

2. **À RATTACHER** — le candidat revient avec `episodes: []` /
   `movie: null` : l'arr ne sait pas à quoi le fichier correspond. Deux
   sous-cas très différents, à distinguer AVANT d'agir :
   - la **numérotation absolue des anime**, que Sonarr ne remappe pas
     (*« Invalid season or episode »* sur `One Piece S01E1172`, qui est en
     fait S23E17). Le titre est au catalogue, seule la cible manque →
     `assign`.
   - le **titre absent du catalogue** (*« Unknown Movie »*, *« Movie title
     mismatch »*). Là il n'y a rien à rattacher tant que le film/la série
     n'a pas été ajouté à l'arr. Vérifier d'abord :
     `GET /api/v3/movie` ou `/series`, chercher par titre. Si le titre est
     bien absent, **le dire à l'utilisateur au lieu de l'ajouter d'office** :
     un téléchargement peut très bien avoir été fait à la main, hors arr, et
     ne rien avoir à faire dans la bibliothèque gérée.

3. **REFUSÉ** — cible résolue, mais de vrais rejets sur le candidat
   (*« Not a Custom Format upgrade for existing episode file(s) »*,
   *« was not found in the grabbed release »*). Ce sont des releases dont
   on ne veut pas : un pack dont les épisodes sont déjà là en mieux, un
   doublon. `apply` ne les touche jamais. La bonne suite est en général de
   les purger (voir plus bas) — mais c'est une suppression, donc à
   confirmer avec l'utilisateur.

4. **DÉJÀ IMPORTÉ** (`deja`) — le seul rejet est *« Episode/Movie file
   already imported at <date> »*. Ce n'est **pas un doublon** : l'import a eu
   lieu, les fichiers de la bibliothèque sont des hardlinks de ce torrent,
   mais l'arr n'a jamais vidé l'entrée de file. Purger serait une erreur :
   `removeFromClient` coupe le seed, `blocklist` bloque la release en place.
   La retirer de la file **sans toucher au torrent** (voir plus bas), après
   accord. Cas The Lowdown S01, resté 7 semaines en file (2026-12-19).

5. **ERREUR** — l'appel `manualimport` lui-même a échoué. À rapporter tel
   quel, ne pas retenter en boucle.

**Téléchargement mixte** (`⚠ téléchargement mixte`, ou plusieurs valeurs dans
`downloadKinds`) : la famille vaut pour un fichier, mais un retrait ou une
purge porte sur tout le `downloadId`.

- S'il reste un fichier importable ou à rattacher : le traiter d'abord, puis
  relancer `list`. Retirer l'entrée avant le ferait oublier à l'arr.
- S'il ne reste que déjà importé + refusé : retirer de la file sans toucher au
  torrent (famille 4). Jamais la purge, qui couperait le seed.

## Comment l'utiliser

Depuis la racine du repo (`server/`) :

```bash
python3 scripts/manual-import.py list          # diagnostic (défaut)
python3 scripts/manual-import.py list --json   # même chose, sortie machine
python3 scripts/manual-import.py apply --dry-run
python3 scripts/manual-import.py apply         # importe la famille 1 seulement
```

Pour la famille 2, une fois la cible identifiée :

```bash
# Sonarr — rattacher un fichier à un ou plusieurs épisodes
python3 scripts/manual-import.py assign sonarr \
  --download-id <hash> --episode-ids 1596

# Radarr — rattacher à un film, en corrigeant une langue mal détectée
python3 scripts/manual-import.py assign radarr \
  --download-id <hash> --movie-id 41 --language French
```

`--path <nom de fichier>` si le téléchargement en contient plusieurs,
`--dry-run` sur les deux sous-commandes.

**« Unable to parse file »** : le *fichier* est nommé sans année, résolution
ni source (`Le_Grand_Bain.FR.x265-10bit.AAC.mkv`), alors que la *release*
grabée l'était. Le script le classe en REFUSÉ, mais ce n'est pas un vrai
rejet : la cible est résolue par l'historique du grab, seule la qualité
manque (le candidat n'a pas de clé `quality`). `assign` refuse alors de
partir sans `--quality` : reprendre celle du grab
(`GET /api/v3/history/movie?movieId=<id>&eventType=1`), après avoir vérifié
les pistes du fichier (`ffprobe`) — le nom de la release peut mentir
(cas du 2026-11-11 : une release `MULTi` dont le fichier n'avait qu'une
piste audio, en VO).

## Étapes

1. **Diagnostiquer** — `list`. S'il n'y a rien, le dire et s'arrêter : le
   problème de l'utilisateur est ailleurs (chercher plutôt du côté de
   `wanted/missing` et de `scripts/search-missing.py`).

2. **Traiter la famille 1** — `apply`. C'est la seule action sans décision
   à prendre. Vérifier au passage l'avertissement *« langue douteuse »* (voir
   plus bas) : s'il apparaît, préférer `assign … --language French` fichier
   par fichier plutôt qu'`apply` en masse.

3. **Traiter la famille 2, une par une.** Résoudre la cible d'abord, ne
   jamais deviner : un `episodeIds` faux **écrase le fichier d'un autre
   épisode**.
   - Anime en numérotation absolue : `GET /api/v3/episode?seriesId=<id>&
     seasonNumber=<n>` et matcher sur `absoluteEpisodeNumber`, pas sur le
     numéro affiché dans le nom de la release.
   - Titre absent du catalogue : remonter à l'utilisateur, cf. famille 2
     ci-dessus.

4. **Signaler les familles 3 et 4** sans rien supprimer : lister ce que
   c'est et pourquoi ça ne s'importera jamais, puis demander s'il faut
   purger (famille 3) ou retirer de la file (famille 4).

5. **Vérifier** que l'import a bien eu lieu — l'API répond `queued`/`started`,
   ce n'est pas une confirmation. Relire `GET /api/v3/episode?seriesId=…`
   (`hasFile`) ou `GET /api/v3/movie/<id>` (`hasFile`), et confirmer que la
   file s'est vidée. Un `apply` qui « réussit » sans que `hasFile` passe à
   `true` veut dire que l'import a été refusé après coup — relancer `list`,
   le candidat aura cette fois des `rejections`.

## Purger une entrée qui ne s'importera jamais

Pour la famille 3, après accord de l'utilisateur. Les arr exigent une clé
API même en local (l'API exige `X-Api-Key` quel que soit `authenticationRequired`) : elle est lue dans
`arr/.env` et passée **sur stdin** (`-H @-`), jamais dans la ligne de
commande, où `ps` la montrerait. `-f` fait échouer la commande sur un 4xx
au lieu de sortir en 0.

```bash
# Sonarr
grep '^SONARR_API_KEY=' arr/.env | cut -d= -f2- | sed 's/^/X-Api-Key: /' \
  | docker exec -i arr-sonarr-1 curl -sf -X DELETE -H @- \
    "http://localhost:8989/api/v3/queue/<queueId>?removeFromClient=true&blocklist=true&skipRedownload=true"

# Radarr
grep '^RADARR_API_KEY=' arr/.env | cut -d= -f2- | sed 's/^/X-Api-Key: /' \
  | docker exec -i arr-radarr-1 curl -sf -X DELETE -H @- \
    "http://localhost:7878/api/v3/queue/<queueId>?removeFromClient=true&blocklist=true&skipRedownload=true"
```

Un pack Sonarr occupe **une entrée de file par épisode**, toutes avec le
même `downloadId` : en purger une retire le torrent, les autres entrées
disparaissent avec lui. Ne pas enchaîner les DELETE sur chacune.

`blocklist=true` n'est pas optionnel ici : sans elle, le flux RSS peut
reproposer exactement la même release et on rejoue le même import bloqué —
c'est le schéma de regrab en boucle documenté dans `CLAUDE.md`.
`skipRedownload=true` évite de déclencher une recherche de remplacement,
qui n'a pas lieu d'être quand le fichier est déjà présent en mieux.
Vérifier ensuite que les fichiers déjà en place n'ont pas bougé
(`hasFile`) : `removeFromClient` supprime les données du torrent, mais un
fichier importé en hardlink survit — le confirmer plutôt que le supposer.

## Retirer de la file sans toucher au torrent

Pour la famille 4 (déjà importé), après accord. Même appel que la purge,
avec les deux paramètres inversés : le torrent continue de seeder, la
release n'est pas bloquée, et l'arr ignore ensuite ce téléchargement.

```bash
grep '^SONARR_API_KEY=' arr/.env | cut -d= -f2- | sed 's/^/X-Api-Key: /' \
  | docker exec -i arr-sonarr-1 curl -sf -X DELETE -H @- \
    "http://localhost:8989/api/v3/queue/<queueId>?removeFromClient=false&blocklist=false&skipRedownload=true"
```

(Radarr : `arr-radarr-1`, port 7878, `RADARR_API_KEY`.) Un seul appel par
`downloadId`, comme pour la purge. Vérifier ensuite que la file est vide
(`list`) et que `hasFile` est toujours vrai sur les épisodes ou le film.

## Langue mal détectée

`list` marque **⚠ langue douteuse** quand le nom du fichier porte un tag
d'audio français (`MULTI`/`VFF`/`VF2`/`TRUEFRENCH`/`FRENCH`…) alors que la
langue détectée n'est pas le français. Sur `La.Vie.est.un.Miracle.2002.MULTI…`,
Radarr proposait *Vietnamese*. Ce n'est pas cosmétique : la langue part dans
le nom du fichier renommé et dans le `.nfo` lu par Jellyfin. Corriger avec
`assign … --language French`.

**`VOSTFR`/`SUBFRENCH` ne comptent pas** : sous-titres français, audio en VO.
Une VOSTFR anime détectée *Japanese* est juste ; la forcer en *French*
inventerait une VF (faux positif rencontré le 2026-10-11, retiré du script
depuis). Si une alerte apparaît quand même, vérifier le tag avant de
corriger : une `MULTi VOSTFR` reste une MULTi.

## Limites connues

- `apply` traite tous les arr d'un coup. Pour n'en viser qu'un, passer
  `--download-id`.
- Le script ne sait pas **ajouter** un film ou une série au catalogue : la
  famille 2 « titre absent » se termine toujours par une question à
  l'utilisateur.
- `importMode: auto` laisse l'arr choisir entre hardlink et copie selon sa
  config `mediamanagement` — c'est voulu, mais ça veut dire qu'un import
  peut consommer de l'espace disque si le hardlink échoue (voir le piège
  des deux bind-mounts séparés dans `CLAUDE.md`). Ça ne vaut **qu'avec un
  `downloadId`** (toujours présent dans le script) : un import fait hors du
  script sans `downloadId` déplace le fichier et casse le seed. Dans ce cas,
  passer `"importMode": "hardlink"`.
- Rien ici ne détecte un téléchargement bloqué **avant** la fin (seeding
  arrêté, torrent mort) : ce script ne regarde que ce qui est téléchargé à
  100 % et refusé à l'import. Un torrent qui ne finit pas relève de
  clearr (web).
