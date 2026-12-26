# Config arr : chaîne vers Jellyfin/Kodi + scripts de provisioning

Chargé à la demande depuis `CLAUDE.md`. À lire avant de toucher à
`scripts/provision.py`, `scripts/apply-arr-overrides.py`,
`scripts/search-missing.py`, `arr/profiles/` (profils de qualité),
ou aux connexions arr → Jellyfin.

## Chaîne arr → Jellyfin → Kodi

- **Metadata writer « Kodi (XBMC) / Emby » activé sur Sonarr et Radarr**,
  porté par `scripts/apply-arr-overrides.py` (`XBMC_METADATA_*`, 2026-08-06) :
  **Jellyfin n'apprend jamais les ids externes des arr** — la connexion
  Emby/Jellyfin ne signale qu'un dossier à rescanner, aucun identifiant ne
  circule, donc Jellyfin réidentifie chaque titre par une recherche TMDB sur
  le nom de dossier + année. Deux erreurs réelles constatées, toutes deux dues
  à un homonyme plus populaire (`Dead Man (1995)` pris pour *Dead Man
  Walking*, `One Piece` sans année pris pour la série live-action de 2023).
  Les `.nfo` écrits à côté des fichiers portent les `uniqueid`
  imdb/tmdb/tvdb, et les bibliothèques Jellyfin ont `Nfo` en tête de leur
  `LocalMetadataReaderOrder` : l'identification devient déterministe.
  **Ce n'est pas qu'un problème d'affichage** : un id faux rendait le titre
  insupprimable depuis Kodi (l'addon envoie les ids vus par Jellyfin, et le
  repli par chemin s'interdit `library/`).
  Images désactivées volontairement (`movieImages`/`seriesImages`/
  `seasonImages`/`episodeImages`/`episodeImageThumb`) : Jellyfin télécharge
  déjà ses jaquettes dans son cache, on ne veut que les identifiants dans
  `library/`.
  **Contrepartie : le `.nfo` fait autorité sur le titre affiché**, Jellyfin
  n'utilise donc plus la traduction TMDB. D'où `movieMetadataLanguage: 2`
  (French) côté Radarr. **Sonarr n'a aucun champ équivalent** (vérifié champ
  par champ ; son `uiLanguage` ne concerne que son interface), donc **les
  titres de séries s'affichent en anglais/original** — écart **accepté
  explicitement** après avoir écarté les deux parades : renommer et
  verrouiller le titre dans Jellyfin (manuel), ou reprendre le titre français
  depuis les `alternateTitles` de Sonarr (qui les connaît, mais sans étiquette
  de langue — deviner lequel est le français est exactement le genre
  d'heuristique qui a produit le bug corrigé ici). Ne pas reproposer sans
  redemande.
  **Les résumés (`<plot>`) des séries et épisodes sont aussi en anglais**, même
  cause (le serveur de métadonnées de Sonarr ne renvoie que l'anglais, celui de
  Radarr toutes les traductions). Retirer le `<plot>` ne fait pas revenir le FR
  (testé le 2026-11-05 : Jellyfin garde l'ancien texte, ou laisse l'épisode vide
  en `ReplaceAllMetadata`). Parade écartée le 2026-11-05 (« trop complexe ») :
  réécrire `<plot>` depuis TMDB `fr-FR` dans `mark-finale.sh`, par id TMDB
  (série) et `/find` par id TVDB (épisode). Ne pas reproposer sans redemande.
  Jellyfin **relit un `.nfo` modifié tout seul** (il en suit la date à son
  scan) ; un `/Items/{id}/Refresh` explicite ne sert qu'à ne pas attendre.
  Les `.nfo` ne sont écrits qu'à l'import ou sur rescan — rattraper une
  bibliothèque existante avec `RescanMovie`/`RescanSeries` sans argument.
  Pour **réidentifier** un titre déjà faux : `POST
  /Items/RemoteSearch/{Movie,Series}` puis `POST /Items/RemoteSearch/Apply/{id}`
  (équivalent API du bouton « Identifier ») — un rescan arr seul ne suffit
  pas, Jellyfin ne relit un `.nfo` qu'à un rafraîchissement de métadonnées.
  Audit à refaire de la même façon en cas de doute : comparer
  `imdbId`/`tmdbId`/`tvdbId` des objets arr aux `ProviderIds` des items
  Jellyfin **appariés par chemin** (`/library/...` côté Jellyfin ↔
  `/data_root/library/...` côté arr).
- **Marqueurs de fin de saison / de série dans le `<title>` des `.nfo`**
  (`arr/scripts/mark-finale.sh`, 2026-09-15) : `†` fin de saison, `‡` fin de
  série, `½` mi-saison, en préfixe du titre d'épisode. Demandé pour repérer
  les finales dans le **listing de saison de Kodi**.
  **Le `<title>` du `.nfo` est le seul canal qui y arrive**, les deux autres
  ayant été vérifiés et écartés :
  - Sonarr n'expose **aucun token de renommage** pour `finaleType` — testé sur
    `/config/naming/examples`, `{Episode FinaleType}` et `{FinaleType}` se
    comportent exactement comme un token inventé (remplacés par du vide), et
    `Sonarr.Core.dll` ne connaît `FinaleType` que comme champ de modèle.
  - **Kodi n'offre aucun hook de décoration des listings** : un
    `kodi.context.item` ne s'exécute qu'au clic, et le label vient directement
    de `MyVideos*.db` (`episode.c00`). L'alternative — un `xbmc.service` qui
    réécrit `c00` — a été écartée : `objects/tvshows.py` de jellyfin-kodi
    réécrit le titre à chaque resync **sans garde de checksum** (son
    `get_checksum()` est du code mort), et le marqueur ne serait visible que
    dans Kodi, pas dans Jellyfin web/mobile.
  **`finaleType` seul ne dit PAS que la série est finie** : TVDB marque le
  dernier épisode diffusé, pas une fin définitive — 6 des 16 séries marquées
  `series` étaient encore `continuing` au moment de l'ajout. D'où la règle
  croisée : `series` + `status == ended` → `‡`, `series` sur tout autre statut
  → `†`. Ce repli n'est pas cosmétique : un épisode ne porte **qu'une** valeur
  de `finaleType`, donc un `series` non confirmé qu'on laisserait sans
  marqueur priverait la saison de sa propre fin de saison.
  **Pas d'emoji, vérifié police par police** : `NotoSans-Regular.ttf` (skin
  Estuary) ne couvre que 2 840 codepoints et `arial.ttf` (repli de Kodi)
  34 515, aucune des deux n'atteignant le plan 1 — et aucune police emoji
  n'est installée sur l'hôte. Un 🏁 s'afficherait en tofu. Les trois glyphes
  retenus sont dans la police du skin **elle-même**, donc sans dépendance au
  mécanisme de repli. Même raisonnement que la croix `✕` de clearr.
  **Trois pièges de manipulation des `.nfo`, tous silencieux** — c'est
  pourquoi le patch se fait par **numéro de ligne, sans parser le XML**, et
  pourquoi `xmlstarlet` a été écarté après coup :
  - un `.nfo` de fichier multi-épisodes contient **deux `<episodedetails>`
    racine** (format Kodi, mais XML illégal) : xmlstarlet rejette le fichier
    entier avec « Extra content at the end of the document » (Amphibia
    S01E19-E20) ;
  - une **apostrophe dans le chemin** casse son expression XPath interne
    (« FROM - S01E10 - Oh, the Places We'll Go » → `Invalid expression`) —
    fréquent dans les titres anglais ;
  - `xmlstarlet sel` **sans `-T`** rend les entités non décodées (`&amp;`),
    que `ed -u` ré-échappe : le titre se dégradait en `&amp;amp;` à chaque
    passage, donc ne se stabilisait jamais et était réécrit sans fin (vu sur
    « Question & Answer », Dorohedoro S02E11). Rester dans la forme échappée
    du fichier supprime le problème par construction — le glyphe ajouté n'a
    rien à échapper.
  La ligne de remplacement passe par un **fichier**, pas par `awk -v` : même
  piège d'échappement que `scripts/install-crontab.sh`.
  **Deux appelants, une seule implémentation** (pas de python dans l'image
  Sonarr, mais curl/jq/sed/awk y sont ; `arr/scripts/` monté **en dossier**
  en `ro` sur `/custom-scripts`, comme `cross-seed-notify.sh`) :
  - la Connection Custom Script de Sonarr (`provision.py`), sur
    **Import/Upgrade/Rename** — c'est elle qui rend le marqueur présent *dès
    la première apparition* de l'épisode dans Kodi : le hook s'exécute en ~1 s
    là où Jellyfin ne scanne que 60 s plus tard (`LibraryMonitorDelay`), donc
    il lit un `.nfo` déjà marqué, sans passe supplémentaire ;
  - `make mark-finales` / le cron de 2 h (`--all`), filet pour ce qu'aucun
    déclencheur ne signale : un **rescan manuel** qui réécrit les `.nfo`, et un
    `finaleType`/`status` **révisé côté TVDB** sans qu'aucun fichier ne bouge.
  Le script est **idempotent et réversible** (il retire un marqueur devenu
  faux avant de reposer le bon) — vérifié : 29 titres au premier passage,
  0 au second. Le mode hook fait **deux passes espacées de 5 s** parce qu'on
  ne sait pas si Sonarr écrit le `.nfo` avant ou après avoir lancé le script :
  même classe que les écritures Servarr asynchrones de `CLAUDE.md`, on ne
  parie pas sur l'ordre, on repasse.
- **Renommage des fichiers à l'import activé sur les deux arr**
  (`renameEpisodes`/`renameMovies`, 2026-09-07, portés par
  `scripts/apply-arr-overrides.py`) : **Jellyfin résout la saison d'un épisode
  par le `SxxExx` du NOM DE FICHIER, qui prime sur le dossier `Season NN`** —
  et un `.nfo` ne peut pas rattraper ça, la saison étant figée à la résolution
  du chemin (le NFO n'a corrigé que le titre et le numéro d'épisode).
  Déclencheur : `One Piece S01E1172 …-Tsundere-Raws.mkv`, nommé par son groupe
  en saison 1 + numérotation absolue, rangé en **S1E17** par Jellyfin donc par
  Kodi, alors que Sonarr l'avait correctement importé en S23E17 dans
  `Season 23` et que son `.nfo` disait `<season>23</season>`.
  **Le toggle n'agit qu'à l'import : aucun rattrapage rétroactif n'a été fait,
  et il ne faut pas en lancer un** (`RenameFiles`/`RenameSeries` renommerait
  les 390 fichiers en place). Deux coûts mesurés le 2026-09-07 :
  - Jellyfin identifie ses items **par chemin** : renommer = ancien item
    supprimé + nouveau créé, et le `UserData` reste sur l'ancien id. **62
    épisodes marqués vus et 5 positions de reprise** seraient perdus, Kodi
    compris (sa table vient de jellyfin-kodi).
  - **49 des 390 fichiers n'ont pas de `sceneName`** (imports manuels). Un CF
    `ReleaseTitleSpecification` est réévalué **après** import sur `sceneName`
    s'il existe, **sinon sur le nom de fichier** — c'est pour ça qu'un
    renommage peut changer un score alors que les profils ne servent qu'au
    choix d'une release. Le format en place ne portant aucun token de langue,
    ces fichiers perdraient `FRENCH`/`VOSTFR`/`MULTi` : **16 passeraient sous
    le `cutoffFormatScore`** de leur profil, donc remis en recherche au
    prochain RSS sync — du quota indexeur brûlé pour des fichiers inchangés.
    (Mesuré avant le 2026-10-07 ; sans upgrade, un score qui baisse ne
    relance plus rien, mais le score affiché reste faux.)
    Corollaire : ne pas versionner le format de nommage dans les overrides sans
    y reporter d'abord la langue (`{MediaInfo AudioLanguages}` ou
    `{Custom Formats}`). Pour les imports à venir la question ne se pose pas,
    une release grabée depuis un indexeur a toujours son `sceneName`.
  Le cas One Piece a donc été corrigé **à la main et à l'unité**, en gardant
  `VOSTFR` dans le nouveau nom (`One Piece S23E17 VOSTFR …`) puis
  `RescanSeries` : `cfScore` inchangé à 50, aucun regrab, hardlink et seed
  intacts (l'inode ne bouge pas, le nom sous `.transmission/data` non plus).
  Seule perte, annoncée : la position de reprise de cet épisode.
  **Piège de diagnostic** : `GET /api/v3/rename?seriesId=…` renvoie `[]` tant
  que `renameEpisodes` est à `false` — Sonarr construit le nom cible avec le
  même code que l'import, qui retourne le nom d'origine dans ce cas. Donc ni
  preview ni `RenameFiles` ne fonctionnent avant d'avoir activé le toggle, et
  un `[]` ne veut pas dire « tout est déjà conforme ».
- **Connexion Sonarr/Radarr → Jellyfin entièrement provisionnée**
  (`JELLYFIN_FIELDS`/`JELLYFIN_TRIGGERS` dans
  `scripts/apply-arr-overrides.py`), création incluse.
  `mapFrom=/data_root/library` / `mapTo=/library` est **obligatoire** : les
  arr voient la bibliothèque sous `/data_root/library/...` (mount unique du
  fix hardlink), Jellyfin sous `/library/...` — sans ça le refresh ciblé ne
  trouve pas le bon dossier. Cible `https://jellyfin.<DOMAIN>:8443`
  (2026-11-16, avant `jellyfin:8096` en direct) : sur `traefik-restricted`, ce
  nom est un alias du conteneur Traefik, qui relaie au routeur jellyfin. Port
  **8443** (écoute interne de Traefik), pas 443 : l'alias mène au conteneur,
  pas à l'hôte (« connection refused » sur 443). Flux à sens unique, c'est
  tout l'intérêt : Jellyfin ne peut plus joindre les arr.
  Déclencheurs voulus : `onSeriesDelete`+`onEpisodeFileDelete` côté Sonarr,
  `onMovieDelete`+`onMovieFileDelete` côté Radarr. Ils étaient **tous à
  `False`** depuis la création des connexions : Jellyfin ne découvrait une
  suppression que par son propre watcher. Les `*ForUpgrade` restent
  volontairement à `False` — le remplacement est déjà annoncé par `onUpgrade`,
  les activer ajouterait un « retiré puis rajouté » à chaque upgrade.
  **Déclaratif et faisant autorité** : tout déclencheur `on*` hors de la liste
  voulue est remis à `False`.
  `JELLYFIN_API_KEY` dans `arr/.env` — même clé que celle de Seerr, réutilisée
  plutôt qu'une clé dédiée. Le reste (`JELLYFIN_FIELDS`, triggers) est déclaré
  **dans le script** et non en `.env` : l'hôte se déduit de `DOMAIN`
  (`.env.shared`) et `mapFrom`/`mapTo` découlent des montages du repo, rien là-dedans
  n'identifie ce déploiement.
  **`MissingIntegration` → `note:` + exit 0**, pas une erreur : `docs/installation.md`
  donne cette connexion pour optionnelle, un déploiement sans Jellyfin verrait
  sinon le cron quotidien sortir en échec. D'où un 3e canal de sortie dans
  `main()` (`notes`, à côté de `changed`/`errors`) — à réutiliser pour toute
  future intégration optionnelle plutôt que de choisir entre « silencieux » et
  « échec ». Sans clé mais avec une connexion existante, les champs non
  secrets et les déclencheurs sont quand même maintenus.
  **Piège central : l'API Servarr renvoie les champs secrets masqués en
  `********`** et les préserve quand on les repasse tels quels. C'est ce qui
  rend possible le mode « sans clé », mais ça veut aussi dire qu'une clé qui
  aurait dérivé est **indétectable** par comparaison (elle est donc exclue de
  `jellyfin_signature()`, sinon chaque passage réécrirait pour rien).
  `POST /api/v3/notification/testall` est le seul moyen de vérifier qu'une clé
  stockée fonctionne encore.
  Rien ne fait dériver ces champs automatiquement : le réalignement
  quotidien ne sert qu'à rattraper une
  modification par mégarde dans l'UI, la reproductibilité sur une installation
  neuve étant l'objectif principal.
  **Ces déclencheurs ne raccourcissent PAS le délai de Jellyfin** (affirmé à
  tort puis démenti par la mesure) : `POST /Library/Media/Updated` émis à la
  main déclenche le rafraîchissement **60 s plus tard** — Jellyfin fait passer
  les mises à jour *signalées* par le même temporisateur `LibraryMonitorDelay`
  (60 s, `${DATA_ROOT}/.jellyfin/config/config/system.xml`) que les événements
  inotify. Ce qu'ils apportent : le bon dossier est signalé explicitement,
  sans dépendre d'inotify. Réduire le délai demanderait de baisser
  `LibraryMonitorDelay` lui-même — **non fait**, réglage global qui protège
  aussi les imports d'un scan lancé sur un fichier encore en écriture.
  Trou connu : une suppression qui ne retire pas le titre côté arr (vue
  Torrents, où Sonarr se contente d'un `unmonitor`) ne notifie rien et reste
  tributaire du watcher.
  Bruit connu : Sonarr logue deux `[Warn] MediaBrowserProxy: Unable to send
  notification to Emby` par suppression alors que `notify` est à `false` —
  c'est la notification *à l'écran* des clients, pas le rafraîchissement de
  bibliothèque. Sans effet, non diagnostiqué plus loin.
- **Tag `pour-les-enfants` sur les deux arr**, créé par `scripts/provision.py`
  (`ARR_TAGS`) : posé depuis Seerr au moment de la requête (override `tags`
  par requête), il ressort dans le `<tag>` du `.nfo`, donc dans les `Tags` de
  l'item Jellyfin, donc dans la table `tag` de Kodi, où il sert de filtre.
  Dans `provision.py` et pas `apply-arr-overrides.py` : un tag est un objet
  que l'utilisateur peut légitimement renommer, donc créé-si-absent et jamais
  réécrit. Rattachement **par libellé**, les ids diffèrent d'un arr à l'autre.
  **Libellé en tirets, pas en underscores** : Radarr valide `^[a-z0-9-]+$` et
  refuse `pour_les_enfants`, là où Sonarr l'accepte — divergence de validation
  entre les deux, à ne pas re-découvrir. Le même libellé des deux côtés est ce
  qui permet de n'écrire qu'un seul filtre en aval.
- **Profils de qualité : page blanche du 2026-10-07** (`arr/profiles/`, appliqués
  par `apply-arr-overrides.py`). Règles fixées par l'utilisateur, inscrites
  dans `docs/telechargement.md` (« Règles de sélection ») : regrab minimum ;
  VOF si œuvre française, sinon VOSTFR minimum, VF/MULTi préféré ; profil
  enfants VF obligatoire ; 2160p > 1080p > 720p (anime : 1080p max) ; x264
  minimum, AV1 > x265 > x264 ; HDR préféré ; bornes de débit ; délai et cutoff
  calés sur les mesures. Données : base d'analyse hors repo, **supprimée
  le 2026-10-07** une fois l'étude faite, ~15 800 releases de 7
  indexeurs, 589 fichiers lus par ffprobe.
  **Choix et pourquoi** :
  - **Recyclarr retiré.** Mesuré : tags « Tier » sur 0,6 % des candidats
    (16 grabs Sonarr sur 326, 0 Radarr sur 57) ; à barème réduit aux règles,
    le choix est identique dans 98 % des cas, **jamais meilleur avec les CF
    TRaSH, pire dans 3 %** (VOSTFR préférée à une MULTi : tags de plateforme
    et HDR10+ > bonus MULTi). Ses rejets écartaient des releases françaises
    valables : `LQ`/`No-RlsGroup` sur les encodages BluRay d'AZAZE (*Dead
    Man*, *Down by Law*, *Underground* importés à la main), `Bad Dual Groups`
    sur les MULTi VF2 de ZiGZaG. Et ~380 lignes de contournements
    (`recyclarr.yml`) + une part d'`apply-arr-overrides.py` pour défaire
    ce qu'il réécrivait (tailles, langue Radarr forcée à « Original »), image
    figée en `:8`. Ne pas le réintroduire sans nouvelle mesure.
  - **Un seul groupe de qualités par profil** : Sonarr/Radarr classent par
    qualité AVANT le score ; sans groupe, une VOSTFR 2160p bat toujours une
    MULTi 1080p. Choix utilisateur : langue d'abord. Les scores portent
    l'ordre par ordres de grandeur (langue 3000/2000, résolution 300/200,
    codec 30/20/10, HDR 5) ; `minFormatScore` = 2000 (VOSTFR) ou 3000 (VF).
  - **`upgradeAllowed: false`** (cutoff A de l'étude, choix utilisateur) :
    1 grab par item, garanti. Simulé : un upgrade « langue/résolution »
    coûtait 1,05 grab/épisode en série live, 1,19 en anime (la VF d'un anime
    sort ~23 j après la VOSTFR). Corollaire : un fichier non conforme déjà
    en place n'est jamais rattrapé — à la main.
  - **Délai unique de 24 h** (profil de délai par défaut ; tout profil de
    délai à tag est supprimé chaque nuit). Mesuré : release minimale ≤ 24 h
    dans 90 % (anime) à 100 % des cas ; meilleure release du 1er coup à 24 h :
    65 % anime, 73 % séries live. `bypassIfHighestQuality` à **false**
    obligatoire : avec un seul groupe, toute release est « la meilleure
    qualité » et partirait sans attendre. Remplace le délai anime de 3 h
    (tag `anime-vostfr-delai`) et le délai manuel `fr-priority` (6 h), tags
    supprimés. Délai compté depuis la publication sur l'indexeur ; ignoré
    par toute recherche `trigger: manual` (interface **et** `POST /command`,
    donc `search-missing.py`). Détail : `docs/telechargement.md`.
  - **Langue sur annonce explicite** : précision mesurée sur fichiers — 0 %
    sans FR quand un tracker français annonce VF/VOSTFR, 2 % pour une VOSTFR
    Nyaa, **12 % pour un `MULTi` Nyaa** (multi de plateforme sans FR), 100 %
    sans marqueur. D'où `Langue : VF (hors MULTi)` sur les profils anime,
    complété le 2026-10-07 par `Langue : MULTi (groupe vérifié)` (3000, liste noire depuis, voir plus bas) : les
    12 % sont tous VARYG (9/13 sans FR), les autres groupes mesurés 58/58 avec
    audio FR. Liste blanche à l'origine (`ReleaseGroupSpecification`) :
    un groupe inconnu (T3KASHi…) restait rejeté. Sans elle, 314 épisodes perdaient
    une MULTi VF pour une VOSTFR (737 releases Tsundere-Raws sur Nyaa, dont les
    tags FR entre parenthèses sont ignorés). Spec niée sur la VF explicite pour
    ne pas compter double (221 titres `MULTI.VFF`). Validé : 0 désaccord .NET /
    Python sur 4 973 titres anime, groupe pris du parse .NET. Étendue le
    même soir à SUPPLY, BATGirl, FW, GL0P (seuil du skill : ≥ 5 fichiers FR
    sur ≥ 2 œuvres, 0 sans FR ; 181 fichiers MULTi, 0 sans FR, pour les 10
    groupes ; `--verifier` : 0 désaccord sur 101 titres). FDRY ajouté le
    2026-10-25 (8 fichiers FR, 0 sans FR, 2 œuvres hors anime ; `--verifier` :
    0 désaccord sur 116 titres).
    **Passée en liste noire le 2026-11-13** (choix utilisateur) : CF renommé
    `Langue : MULTi (groupe non exclu)`, spec de groupe **niée**,
    `^(VARYG|Anime-DL)$`. La liste blanche s'auto-bloquait : un groupe hors
    liste n'était jamais grabé, donc jamais prouvé. FDRY y était entré sur
    8 fichiers tous `MULTi.VFF`, qui ne prouvaient rien (le CF est nié sur
    la VF explicite). Le risque accepté : sans upgrade, un MULTi sans FR
    reste en place. Filet passif : `multi_groupes.py --controle` dans
    `/server-report`. Un MULTi sans groupe parsé est accepté. Le même jour,
    `\bNO[ ._-]?VF\b` nié sur `Langue : VF` et `Langue : VF (hors MULTi)` :
    `\bVF\b` lisait une VF dans `MULTI.NO-VF`, et 8 épisodes Anime-DL sans
    audio FR (sous-titrés FR) avaient été grabés à 3000. `--verifier` : 0
    désaccord sur 159 titres. CF renommé sur place
    (`PUT /customformat/<id>`), `apply-arr-overrides.py` ne supprimant pas
    les CF orphelins. Liste tenue par le skill `multi-groupes`
    (`EXCLUSION_NOTES` garde la mesure de chaque exclusion, le fichier
    fautif finissant remplacé). **ToonsHub exclu le 2026-12-17** (9 MULTi sur
    13 sans FR, tous de source CR ; ses 4 MULTi de source NF ont la VF, la
    spec ne voit que le groupe), **mais compté comme VOSTFR** (choix
    utilisateur, même jour) : CF `Langue : MULTi (groupe exclu, sous-titré
    FR)` à 2000, car 13/13 ont des sous-titres FR. Étendu le même jour à
    VARYG (4/4 fichiers, 11/11 descriptions Nyaa) et Anime-DL (8/8, tous
    `NO-VF` ; ses `MULTI` sans `NO-VF` n'ont pas été mesurés). Nié
    sur la VF et la VOSTFR explicites (pas de double compte), `NO-VF` n'étant
    pas une VF (lookbehind). Y ajouter un
    groupe : il doit aussi être dans la liste noire, sinon 3000 + 2000 (le
    script signale l'incohérence). Les
    lookarounds anti-suffixe entre parenthèses sont gardés (titres de post
    qui listent tous les tags).
  - **Anime 1080p max** : 30 épisodes sur 1 441 (2 %) ont une 2160p avec
    langue acceptable.
  - **Tailles** (Mo/min, globales par arr) : 720p 5-40, 1080p 7-80, 2160p
    20-100 (BluRay Radarr 120). Mesuré (médianes proposées, Mo/min) : x265 ≈
    ⅓ de x264 (anime 1080p 16 vs 57, série live 26 vs 53), animation 30-40 %
    sous le live. 7 laisse passer les KAF AV1/x265 (rejetées à 15 avant) ; 80
    garde les WEB-DL Crunchyroll non réencodés (~55-60) ; plafond 2160p tenu à
    100 pour le disque (bibliothèque ~730 Go pour 1 To de budget) même s'il
    coupe plus de la moitié des WEB 2160p non réencodés. Un plafond par codec
    ou par type de média n'existe pas dans Sonarr/Radarr (tailles par
    qualité) ; possible seulement par CF `Size`, en Go absolus.
  - **Profils enfants pilotés par le tag `pour-les-enfants`** (sens unique,
    `kids_profiles` dans le JSON) : la bascule est nocturne, une requête Seerr
    partie avant a déjà grabé — choisir le profil VF dans Seerr à la requête.
  Migration du 2026-10-07 (script ponctuel hors repo) : séries/films et
  collections Radarr basculés, Seerr repointé (`activeProfileId`/`Name`,
  `activeAnime…`), profils par défaut et 73 CF TRaSH supprimés par arr.
  **Piège Seerr** : `PUT /api/v1/settings/{sonarr,radarr}/{id}` répond 400
  si le corps contient `id` (lecture seule). **Piège Radarr** : un profil
  référencé par une **collection** est « in use » même sans aucun film dessus.
  Validation des regex (méthode `arr-pieges.md`) : 0 désaccord .NET
  (`/parse`) / Python `regex` sur 11 982 titres rattachés ; rejet « bonus »
  amputé de `Trailer`/`Teaser` (faux positif *Trailer Park Boys*).
- **Toute l'animation dans `library/anime`** (2026-12-17, demande de
  l'utilisateur ; `SEERR_SONARR_OVERRIDES` dans `provision.py`, API
  `/overrideRule`). Seerr ne teste que le mot-clé TMDB `anime` (210024), absent
  des donghua et des séries occidentales. Règle « genre 16 » = dossier seul :
  le profil `Séries` reste, `Anime` plafonne à 1080p et note les MULTi pour
  les groupes anime. Règle « genre 16 + ja|zh|cn|ko » = dossier + profil
  `Anime` ; la plus précise gagne. Une règle ne change pas le `seriesType`, et
  Seerr les ignore pour un titre au mot-clé `anime`. Tester sans créer de
  demande : `POST /overrideRule/advancedRequest`. Nouveau cas = une entrée
  dans la liste ; une règle existante n'est jamais réécrite.
- **Seerr parle à Jellyfin en direct (`jellyfin:8096`)**, pas par le domaine
  public (2026-08-24) : il était réglé sur `https://jellyfin.${DOMAIN}:443`,
  donc chaque requête traversait Traefik et son middleware `rate-limit` — que
  son propre `AvailabilitySync` fait sauter (13 × `429` pendant le sync de
  03:00, dont 12 titres non retrouvés). Comme ce job retire la disponibilité
  d'un média introuvable, **un 429 y est indiscernable d'une suppression
  réelle**, et le job se déclare quand même « complete ».
  **Piège : renseigner `externalHostname` en même temps.** Les liens « Lire
  sur Jellyfin » sont construits dans `server/entity/Media.ts`, qui retombe
  sur `getHostname()` (= l'adresse *interne*) quand il est vide — tous les
  liens montrés aux utilisateurs deviendraient `http://jellyfin:8096/...`. Il
  porte donc l'URL publique complète, schéma inclus et **sans slash final**
  (`Media.ts` concatène `${jellyfinHost}/web/...`). `mediaUrl` est recalculé
  en `@AfterLoad()`, les entrées déjà en base reprennent la bonne URL seules.
  **Éditer `settings.json` conteneur arrêté** (`docker stop`/`start`, pas de
  recréation) : Seerr le réécrit lui-même, une édition à chaud est perdue.
  `provision.py` écrit déjà l'adresse interne **et** `externalHostname` dérivé
  de `DOMAIN` — la dérive venait de l'assistant web, pas du script.

## Scripts de provisioning arr

- **Décidé le 2026-11-23, ne pas reproposer** : (1) ne pas couper le RSS de
  Radarr × Nyaa.si (0 grab) — impossible côté arr (`fullSync` le rétablit au
  sync suivant, vérifié), et l'app profile Prowlarr couperait aussi Sonarr ;
  tags / `addOnly` écartés par l'utilisateur. (2) Pas de script « pack de
  saison d'abord » pour les ajouts d'anime : la recherche épisode par épisode
  de Sonarr (codée en dur pour le type anime, même après un pack trouvé) est
  acceptée. Détail : `docs/telechargement.md`, « Pièges connus ».

- **`scripts/provision.py` (`make api-keys` / `make provision`)** automatise
  la configuration d'installation qui se faisait à la main dans les UI :
  bibliothèques Jellyfin, clés API arr + cross-seed + Jellyfin, applications
  Prowlarr, client de téléchargement, root folders, remote path mapping,
  Connection cross-seed, tags, config Seerr complète.
  **Deux targets et pas un** parce que l'ordre est contraint dans les deux
  sens : `api-keys` doit précéder `arr-overrides` (qui a besoin des clés), et la config Seerr de `provision` doit les suivre (elle
  désigne les profils qualité **par nom**).
  **Créé-si-absent, jamais réécrit** — l'inverse d'`apply-arr-overrides.py`.
  Volontaire : ce sont des objets d'infrastructure que l'utilisateur peut
  légitimement ajuster ensuite dans les UI, et ce script n'est donc **pas**
  dans `scripts/crontab`. Piège évité de peu : un premier jet POSTait
  `/settings/jellyfin` de Seerr sans garde, ce qui aurait remplacé l'adresse
  réglée à la main sur une installation en service.
  **Best-effort par objet (`run_step`)**, imposé par des validations
  synchrones côté serveur : Sonarr valide le client de téléchargement en s'y
  connectant au moment du POST (un `transmission-vpn` arrêté faisait échouer
  tout le provisioning) ; la Connection Custom Script exige que le fichier
  existe côté conteneur ; Prowlarr vérifie que Sonarr/Radarr sait le joindre
  en retour sur `PROWLARR_INTERNAL_URL`.
  **Ignoré (`Skipped`) ≠ erreur** (2026-09-29) : `Skipped` = prérequis
  optionnel ou pas encore en place (clé non renseignée, fichier non copié,
  conteneur arrêté — le démon Docker refuse l'exec), exit 0. Une erreur de
  transport curl (connexion refusée, timeout, conteneur démarré) ou un HTTP en
  erreur est une **erreur**, exit 1 — avant, `request()` la classait en
  « ignoré » et le script sortait en 0 sans avoir rien provisionné. Dans une
  boucle (indexeurs Prowlarr, serveurs arr de Seerr), un élément ignoré ou en
  erreur n'arrête plus les suivants : un secret d'indexeur absent empêchait de
  créer les autres, un profil Radarr absent empêchait de connecter Sonarr et
  de marquer Seerr initialisé. `keys` isole aussi chaque clé : une erreur
  Jellyfin n'efface plus du rapport les clés arr déjà écrites dans `arr/.env`.
  `jellyfin/.env` porte `JELLYFIN_ADMIN_USER`/`PASSWORD`, nécessaires aux deux
  seules opérations que Jellyfin refuse à une clé API : créer la première clé
  (bootstrap) et créer le compte propriétaire de Seerr. **Une clé API suffit
  en revanche pour créer une bibliothèque** — ne pas réintroduire de
  dépendance aux identifiants dans `make provision`.
  **`Authorization: MediaBrowser Token="<jeton>"`** (`jellyfin_auth()`) est la
  seule forme d'authentification que Jellyfin 12.0.0 accepte **par défaut**,
  pour une clé API comme pour un token de session : il a désactivé les deux
  autres, historiquement équivalentes — le paramètre d'URL `?api_key=` **et**
  l'en-tête `X-Emby-Token` répondaient **401** (les deux vérifiés le
  2026-09-08, quelques heures après la mise à niveau automatique — le volet
  Jellyfin de `make api-keys`/`make provision` était cassé sans que rien ne le
  signale, le cron n'appelant pas ce script). La clé stockée, elle, reste
  valide : un 401 ici veut dire « mauvaise forme d'en-tête », pas « clé à
  regénérer » — et la relire par `?api_key=` pour « vérifier » ne prouverait
  que ça. **`scripts/provision.py` reste sur la forme `MediaBrowser Token`** :
  c'est la seule qui ne dépend d'aucun réglage serveur.
  **En revanche les connexions Sonarr/Radarr → Jellyfin, elles, ont bien
  cassé — affirmé le contraire ici, à tort.** Leur implémentation .NET
  (`MediaBrowserProxy`) envoie `X-Emby-Token` : depuis la mise à niveau, tout
  rafraîchissement ciblé de bibliothèque échouait en `401 Unauthorized` sur
  `GET /Items` (`Unable to process notification queue for Jellyfin`, 4 fois
  côté Sonarr et 1 côté Radarr entre le 2026-09-08 09:28 et le 2026-09-09
  03:19). Dégradation silencieuse et pas panne : Jellyfin retombait sur son
  propre watcher.
  **`POST /api/v3/notification/testall` ne détecte PAS ce cas** : il répond
  `isValid: true` alors que le chemin réel est en 401 — il ne sonde qu'un
  endpoint public. Ne jamais s'en servir seul pour conclure qu'une connexion
  Jellyfin fonctionne ; reproduire la vraie requête
  (`docker exec jellyfin-jellyfin-1 curl -H "X-Emby-Token: …" http://localhost:8096/Items?…`
  — plus depuis arr-sonarr-1, qui n'est plus sur `traefik-public`).
  Réparé le 2026-09-09 en repassant **`EnableLegacyAuthorization` à `true`**
  côté Jellyfin, ce qui réautorise `X-Emby-Token` et `?api_key=` sans rien
  ouvrir en anonyme (sans jeton c'est toujours 401). Écrit **par l'API**
  (`GET` puis `POST /System/Configuration`, objet complet), pas en éditant
  `config/config/system.xml` : Jellyfin réécrit ce fichier lui-même, une
  édition à chaud serait perdue — même piège que le `settings.json` de Seerr.
  Le réglage est pris en compte **sans redémarrage**.
  À surveiller : c'est un sursis, pas une cible. Le jour où Jellyfin retirera
  le flag, seul un correctif upstream côté Servarr débloquera ces connexions.
  Détail sans conséquence : après suppression d'une bibliothèque Jellyfin,
  celle-ci reste un moment listée par l'endpoint que Seerr interroge (cache
  côté Jellyfin) — elle arrive désactivée côté Seerr. Corollaire voulu : une
  bibliothèque personnelle (ex. « Kids ») n'est pas activée dans Seerr par le
  script, `JELLYFIN_LIBRARIES` seul l'est.
- **`scripts/apply-arr-overrides.py` (`make arr-overrides`)**, cron
  quotidien : **déclaratif et faisant autorité**. Périmètre : profils de
  qualité, custom formats, tailles de palier, profil de délai et bascule des
  profils enfants (`arr/profiles/`, voir l'entrée « Profils de qualité »),
  connexions Jellyfin, metadata writer, ratio des indexeurs publics,
  renommage des fichiers à l'import (`renameEpisodes`/`renameMovies`), rejet
  des téléchargements non-média (`failDownloads`), catégorie Anime de
  Nyaa.si, section `host` des trois arr (`trustedNetworks`/`allowedHosts`,
  voir ci-dessous).
  Résout profils, qualités et custom formats **par nom, jamais par id**
  (propres à chaque instance — c'est précisément pourquoi un dump d'API brut
  ne serait pas reproductible). Idempotent et best-effort par arr.
  `custom-formats.json` est commun aux deux arr ; `sonarr.json`/`radarr.json`
  portent tailles, délai, tag enfants et profils. **Le JSON fait autorité** :
  tout custom format absent de `scores` est à 0 sur le profil. Un profil
  absent est créé depuis `/api/v3/qualityprofile/schema` ; ses qualités sont
  dépliées puis regroupées dans le seul groupe déclaré (id 1000, réservé aux
  groupes), le reste désactivé. Ne crée ni ne supprime rien d'autre : un
  profil ou un CF ajouté à la main dans l'UI reste (mais à 0 dans nos
  profils).
  `api_put` passe par un `api_write` commun qui **vérifie la réponse** :
  `curl -s` sort 0 même sur un 400, sans ça une écriture refusée par la
  validation Sonarr était comptée comme réussie.
  **`settle()` : relecture jusqu'à 60 s de calme continu** (7 passes propres
  consécutives à 10 s d'écart, `SETTLE_STABLE_SECONDS`), appliqué aux tailles
  de palier. Nécessaire à cause des écritures Servarr
  asynchrones — voir le piège des écritures Servarr asynchrones dans
  `CLAUDE.md`. **La fenêtre doit couvrir la latence max mesurée (53 s)**, pas
  une latence typique : l'ancien réglage (2 passes à 5 s) concluait après
  ~5 s et manquait une écriture atterrie à t=20 s (2026-09-29). Une passe qui
  corrige remet le compteur à zéro, donc une écriture en deux temps ne conclut
  pas sur la première accalmie. Plafond : deux fenêtres + 2 passes (16 passes,
  ~2 min 30 par étape au pire) ; en dessous, une écriture atterrie à 53 s était
  déclarée « non stabilisée ». Coût accepté : ≥ 1 min par étape sous
  `settle()` (Sonarr puis Radarr), même sans dérive.
  **Ce qui a été écrit est toujours rapporté**, même si l'étape échoue ensuite
  (`StepFailed` porte les corrections déjà faites, `settle()` les cumule) ; dans
  une boucle (indexeurs, paliers, CF, profils), un élément en échec est noté et
  les suivants sont traités. Exit 1 dès qu'il y a une erreur.
  **Signatures de comparaison = tous les champs que le corps force** : la
  connexion Jellyfin compare aussi `tags` et `includeHealthWarnings`, les
  profils anime l'`allowed` de chaque qualité d'un groupe. Sans ça la dérive de
  ces champs n'était jamais corrigée. Valeurs normalisées (liste triée,
  booléen) pour ne pas réécrire en boucle — vérifié sur les valeurs relues le
  2026-09-29.
- **`authenticationRequired: disabledForLocalAddresses` sur les trois arr
  (2026-11-16)** : plus de login depuis le LAN, à la demande. Ce mode tient
  **toute** IP RFC1918 pour locale, conteneurs compris. Du 2026-09-29 au
  2026-11-16 il était donc à `enabled` : jellyfin/seerr/nextcloud-web
  (`traefik-public`) lisaient `/initialize.json` sans auth, qui renvoie la
  **clé API en clair** (200 mesuré depuis jellyfin). L'audit du 2026-11-16 a
  trouvé pire : `transmission-vpn` (client BitTorrent) et `webproxy` joignaient
  aussi les arr **et clearr** (200, sans auth) par `vpn-internal`.
  Ce qui rend le mode sûr est **réseau** (`arr/docker-compose.yml`, bloc
  `networks:` de sonarr) : arr et clearr ont quitté `traefik-public` et
  `vpn-internal` pour `traefik-restricted`. Les deux dépendances qui les y
  retenaient passent par un relais à sens unique :
  - Transmission : `transmission-proxy:8080` (client, remote path mapping et
    client de Prowlarr migrés sur place par `make provision`, `core.RPC_URL`
    pour clearr ; `client_max_body_size 50m` dans `vpn/proxy/nginx.conf`, un
    `.torrent` de gros pack dépasse le 1 Mo par défaut de nginx) ;
  - Jellyfin : alias de Traefik, voir la connexion Jellyfin plus haut.
  Voisins restants : seerr (sur `seerr-arr`, sonarr/radarr seuls depuis le
  2026-11-17 : sur `arr_default` il lisait la clé de Prowlarr, 200 mesuré),
  cross-seed, clearr (ils ont déjà les clés), Traefik
  et transmission-proxy. **Preuve : `make check-isolation`** (WAN, sortie
  AirVPN, chaque conteneur exposé vers chaque IP des arr et de clearr, avec un
  témoin positif par source ; ~6 min, les ports filtrés attendent leur
  timeout). 147/147 le 2026-11-16, 20 échecs avant la refonte.
  `trustedNetworks` suit : `TRAEFIK_NETWORK = "traefik-restricted"`.
  `/initialize.json` reste lisible depuis le LAN, c'est le prix accepté.
  Sonde du dashboard inchangée (`/Content/…`, valable dans les deux modes).
- **`trustedNetworks` des trois arr = le réseau Docker du proxy, pas le LAN**
  (2026-09-17). `authenticationRequired: disabledForLocalAddresses` ne
  reconnaît plus une IP LAN relayée par Traefik : les trois arr s'étaient mis
  à exiger un login depuis le LAN, **et le symptôme visible n'était pas
  l'authentification** mais les trois cartes grisées sur le dashboard, dont la
  sonde `<img>` tombait sur la redirection vers `/login`. Le raisonnement
  complet et les mesures sont dans le commentaire de `trusted_proxy_networks()`
  (`scripts/apply-arr-overrides.py`) ; l'essentiel :
  - le champ désigne les **proxies** dont le `X-Forwarded-For` est cru, pas les
    adresses tenues pour locales — y mettre `LAN_CIDR` ne restreint rien et
    laisse croire le contraire ;
  - une fois le proxy reconnu, `disabledForLocalAddresses` accepte **toute**
    adresse RFC1918 et refuse une IP publique : la restriction au LAN reste
    donc l'affaire de l'`ipAllowList` de Traefik, et une fenêtre
    `make switch-lan-only-middleware` fait bien redemander un mot de passe ;
  - `allowedHosts` est **obligatoire** dès que l'auth n'est pas `Enabled` (le
    PUT part en 400 sinon), et sa liste doit couvrir les appelants internes
    (`sonarr`, `localhost`) autant que le nom public, sous peine de casser
    Prowlarr → applications, cross-seed et Seerr silencieusement.
  Ces réglages ne sont **relus qu'au démarrage** : après un
  `make arr-overrides` qui les corrige, redémarrer les conteneurs concernés,
  sinon `config.xml` est à jour et le comportement inchangé.
  Le subnet est **inspecté à chaque exécution** (`docker network inspect
  traefik-public`) au lieu d'être figé : Docker le réattribue à la recréation
  du réseau, et une valeur périmée ferait revenir la panne sans rien signaler —
  le cron quotidien la rattrape désormais seul. Ce qui reste à vérifier sur un
  autre déploiement se lit en comparant deux lignes : le subnet du réseau et le
  `ForwardedHeadersConfigurator|Trusting forwarded headers from ...` que chaque
  arr affiche à son démarrage.
- **`scripts/search-missing.py` (`make search-missing`)**, cron hebdomadaire
  le lundi 5h : relance une recherche sur les épisodes/films manquants
  **déjà sortis**. Comble un trou structurel — **ni Sonarr ni Radarr n'a de
  tâche planifiée de recherche des manquants** (leur `/api/v3/system/task` ne
  liste que RSS Sync / Refresh / Import List Sync), donc une release absente ou
  rejetée au moment où l'item passe dans le flux RSS n'est **plus jamais
  retentée**. Constaté le 2026-08-29 : `The Simpsons` S37E13/E15 manquants
  depuis janvier/février alors qu'une release approuvée était disponible chez
  les indexeurs à l'instant du diagnostic.
  **Le quota indexeur est la contrainte dominante**, pas la couverture : une
  passe « tous les manquants, chaque nuit » est exactement la rafale qui a fait
  tomber C411 le 2026-07-28. Trois garde-fous, dans cet ordre — cadence
  hebdomadaire ; plafond dur par exécution (`MAX_SEARCHES_PER_RUN`) ; **mémoire
  de la dernière recherche par item** (`${DATA_ROOT}/.search-missing-state.json`,
  `MIN_RESEARCH_INTERVAL_DAYS`), qui sert d'abord les plus anciennement
  cherchés. Sans cette rotation le plafond écarterait toujours les mêmes items ;
  avec elle, tout finit couvert en étalant la charge.
  N'est **jamais** recherché : un item **déjà dans la file** (y compris
  `importBlocked` — la release est trouvée, la rechercher ne ferait que
  consommer du quota et risquer un doublon), et un film **sans sortie
  numérique ou physique passée** (`movie_release()`, 2026-10-20). Pas
  `isAvailable` : en `minimumAvailability: inCinemas`, un film est
  « disponible » dès la salle, où il n'existe que des CAM refusées ; le
  2026-10-19, les 7 recherches Radarr étaient toutes des films seulement en
  salle. `movie_release()` est partagée avec `sans_fichier.py` (une seule
  définition de « sorti »). Sans aucune date numérique ni physique, le statut
  Radarr `released` ne vaut que si la salle a plus d'un an
  (`THEATRICAL_FALLBACK_DAYS`, 2026-12-26) : Radarr le donne aussi à un film
  récent resté en salle (*Sekiro: No Defeat*). Sonarr n'a pas besoin de l'équivalent : son
  `wanted/missing` ne renvoie que des épisodes déjà diffusés.
  **`MIN_RESEARCH_INTERVAL_DAYS = 6`** (2026-10-20, 14 auparavant = un lundi
  sur deux) : chaque manquant est retenté à chaque passage hebdomadaire ;
  6 et pas 7 pour qu'un lancement manuel en semaine ne fasse pas sauter le
  lundi suivant. Seul `MAX_SEARCHES_PER_RUN` (relevé de 12 à **30** le même jour, ~150
  requêtes par arr et par passage) peut encore repousser un item.
  **Saison d'anime de plus de `MAX_ANIME_SEASON_EPISODES` (26) épisodes, sans
  aucun fichier : jamais cherchée** (2026-11-10). Pour un anime, `SeasonSearch`
  sans pack trouvé enchaîne une recherche par épisode absolu, hors plafond
  (un item = une saison) : *Atashin'chi*, 357 recherches le 2026-11-09. Ne pas
  remplacer par une recherche par épisode (choix de l'utilisateur).
  `--dry-run` liste la sélection sans rien envoyer aux indexeurs — le réflexe
  avant de toucher aux plafonds.
  **Saison entièrement diffusée, sans aucun fichier, ≥ 2 épisodes manquants =
  une `SeasonSearch`** (2026-10-14), un seul item du plafond, dont la date
  s'inscrit sur chaque épisode couvert. Avant, tout partait en
  `EpisodeSearch` : une série sortie d'un bloc n'existe souvent qu'en packs,
  que la recherche d'un épisode ne remonte pas (*Man vs. Baby* : 1 résultat
  par épisode, 25 pour la saison, restée vide trois semaines). Saison en
  cours de diffusion exclue : Sonarr y refuse les packs, l'épisode par
  épisode reste le bon outil.
  **Un `201` sur `POST /command` ne vaut pas recherche faite** (2026-09-29) :
  `wait_command()` relit `GET /command/{id}` pendant au plus
  `COMMAND_WATCH_SECONDS` (60 s). En `failed`/`aborted`/`cancelled`/`orphaned`,
  les items **ne sont pas** marqués cherchés (sinon sortis de la rotation
  pour rien) et le script sort en **exit 1** (marqueur cron non écrit, tâche
  rouge au dashboard). Encore `queued`/`started` au bout du délai = acceptée :
  une recherche de 30 items dure souvent plus, et attendre la fin bloquerait
  cron pour un échec tardif rare. La file Sonarr est lue avec
  `includeUnknownSeriesItems` (le script passait la variante Radarr, ignorée).
- **Limite de ratio 1.5 sur les indexeurs marqués publics**
  (`PUBLIC_INDEXER_SEED_RATIO`) : `seedCriteria.seedRatio` posé sur tout
  indexeur dont
  l'indexeur Prowlarr correspondant a `privacy: public`, jamais sur les
  autres — un tracker privé compte le ratio comme une monnaie, un public n'en
  tient aucun compte, donc y seeder au-delà du nécessaire n'immobilise que la
  copie Transmission. Rattachement par le dernier segment du `baseUrl` de
  l'indexeur synchronisé (`http://prowlarr:9696/<id>/`) : seul Prowlarr porte
  l'information `privacy`, les arr n'en gardent que l'URL.
  **La valeur fait autorité sur l'indexeur PROWLARR**
  (`torrentBaseSettings.seedRatio`), pas seulement côté arr : les deux
  applications Prowlarr sont en `syncLevel: fullSync` et sa tâche
  `ApplicationIndexerSync` tourne **toutes les 6 h**, réécrivant l'indexeur de
  chaque arr depuis la définition de Prowlarr — ce qui efface tout
  `seedCriteria` que l'arr portait. Une valeur posée seulement côté arr ne
  peut donc pas tenir plus de 6 h. La passe côté arr est **conservée** comme
  filet : effet immédiat sans attendre un sync, et seul recours si `syncLevel`
  passait à `addOnly`/`disabled`.
  Prowlarr expose bien `torrentBaseSettings.seedRatio`, `seedTime`,
  `packSeedTime` et `appMinimumSeeders` sur son propre objet indexeur (une
  version antérieure de ce fichier affirmait le contraire, à tort).
  `forceSave=true` sur le PUT côté arr : Sonarr/Radarr testent la connexion à
  l'indexeur au moment de l'écriture, et ces trackers répondent régulièrement
  520/530 — sans ça une panne passagère ferait échouer un réalignement
  purement local.
  Ne pas confondre avec la limite globale de Transmission
  (`ratio-limit-enabled: false`, laissée telle quelle) : c'est bien une limite
  **par torrent** (`seedRatioMode=1`) que les arr poussent au grab.
  **Non rétroactif** : `seedRatio` ne s'applique qu'au moment du grab. Les
  torrents déjà présents ont été repris une fois à la main (`torrent-set` en
  masse). Refaire ce rattrapage si un indexeur public est ajouté avec des
  torrents déjà en place. Un torrent annonçant **aussi** à un tracker privé
  est exclu : lui couper le seed coûterait du ratio là où il compte.
- **Passer une série ou un film en VF** : poser le tag `pour-les-enfants`
  (bascule la nuit suivante) ou choisir à la main le profil `Séries VF` /
  `Anime VF` / `Films VF`. **Les fichiers déjà en place ne sont pas
  remplacés** (aucun upgrade) : supprimer ceux à refaire, puis lancer une
  recherche. L'ancien torrent reste chez Transmission, à retirer depuis
  clearr. Ne marche que si une release VF existe chez les indexeurs.
  `VOSTFR` veut dire VO + sous-titres français, **pas** de l'audio français.
- **`scripts/vpn-bench.py` (skill `vpn-bench`)** compare latence/débit entre
  le serveur AirVPN configuré (`vpn/custom/default.ovpn`) et d'autres pays.
  Marche parce que le certificat client AirVPN est lié au **compte**, pas au
  serveur : seules les lignes `remote [pays].vpn.airdns.org <port>` changent
  (toutes remplacées, le fichier liste plusieurs serveurs de repli), rien
  à regénérer depuis le site. **Restaure systématiquement la config d'origine
  à la fin** (backup sur disque en plus de la copie en mémoire, pour survivre
  à un kill dur) — jamais de changement permanent sans le redemander.
  Latence mesurée vers un tracker tiré au hasard parmi les torrents actifs
  (accepté explicitement : moins reproductible, plus simple).

