# Pièges Sonarr / Radarr / Prowlarr / cross-seed / Seerr

Chargé à la demande depuis `CLAUDE.md`. À lire avant de diagnostiquer
un grab, un import bloqué, un regrab en boucle, un custom format, un
score de profil, cross-seed ou Seerr.

## Sonarr / Radarr / Prowlarr

- **Radarr 7 + Transmission 4 : la catégorie n'est plus qu'un label.**
  `TransmissionBase.GetDownloadDirectory()` renvoie `null` dès que
  `SupportsLabels` (Transmission >= 4) si `movieDirectory` est vide : le
  torrent part dans le `download-dir` de la session (`/data/completed`), avec
  le label `radarr`. En 6.4.4, il ajoutait `/radarr`. Vu après la montée
  6.4.4 → 7.0.3 du 2026-11-16 : 3 films à la racine les 24-25/11, importés
  quand même, mais « inconnu » dans clearr (`ARR_CATEGORY_KINDS` lit le
  dossier). Fix : `movieDirectory: /data/completed/radarr` dans
  `ARR_DOWNLOAD_CLIENT`, réaligné sur le client existant par
  `align_download_client`. **En 7, la file de Radarr ignore tout torrent hors
  de `movieDirectory`**, même avec le bon label : ranger un torrent égaré avec
  `transmission-remote -t <id> --move` **avant** de poser le dossier (inode
  conservé, vérifié). **Sonarr 4.0.20 refuse `tvDirectory` + `tvCategory`**
  (400 « Cannot use Category and Directory ») et range encore lui-même : quand
  un `make update` le passe à un majeur, vérifier où atterrissent ses grabs.

- **Sonarr/Radarr recréés « tout seuls »** (vu à `00:00:01` le 2026-10-04 et
  le 2026-10-06) : pas une panne. `arr/.env` modifié dans la journée + `make
  restart` (qui ne recrée pas) → la commande compose suivante recrée les deux
  (à l'époque le `compose run recyclarr` de minuit, retiré le 2026-10-07 ;
  désormais un `make update`/`rebuild`/`up` ultérieur). Ne pas comparer `docker compose config --hash` au
  label `com.docker.compose.config-hash` pour prédire une recréation : les
  deux ne se calculent pas pareil (faux positif le 2026-10-06) ; utiliser
  `up --dry-run`. Depuis le 2026-10-06, Sonarr/Radarr n'ont plus
  d'`env_file` : seule `CROSSSEED_API_KEY` (`cross-seed-notify.sh`) leur est
  passée, ce qui retire aussi les passkeys de trackers de leur environnement.
  Une nouvelle variable utile à un Custom Script s'ajoute à leur
  `environment:`, pas en remettant l'`env_file`.
- **Une release peut être une archive ou un exécutable, et le titre ne le dit
  pas.** Deux cas rencontrés, un `.exe` puis `Ted Lasso S04E06 …Atmos.zipx` le
  2026-09-07 (1,1 Go, vrai ZIP — magic `PK\x03\x04`), tous deux grabés sur
  Nyaa.si. La garde d'import de Sonarr les détecte (« Caution: Found potentially
  dangerous file with extension ») mais **s'arrête là** : l'entrée reste en
  `importPending` sans limite, rien ne la purge et l'épisode reste manquant.
  **Un custom format ne peut PAS traiter ce cas** : l'extension n'est pas dans
  le titre de la release (`Ted Lasso S04E06 1080p ATVP WEB-DL DDP5 1 Atmos` en
  base, vérifié dans l'historique de grab et la blocklist), seulement dans le
  nom du fichier du torrent — un `ReleaseTitleSpecification` n'a donc rien à
  matcher au grab. Ne pas repartir sur cette piste.
  La blocklist ne suffit pas non plus : la même release, blocklistée le 09-06,
  a été regrabée le 09-07 sous un autre infoHash (deux uploads du même titre).
  Fix, deux couches, toutes deux portées par `scripts/apply-arr-overrides.py` :
  - **`failDownloads: [0, 1]`** (Executables + Potentially Dangerous) sur tous
    les indexeurs des deux arr : l'arr marque le download **échoué** au lieu de
    l'attendre, et `autoRedownloadFailed` (déjà à `true`) enchaîne blocklist par
    hash → retrait du client → nouvelle recherche excluant la release. Validé en
    conditions réelles le 2026-09-07 : `downloadFailed / "Failed download
    detected"` 3 min après activation, torrent retiré, 1,1 Go libéré, sans
    intervention.
  - **`cat-id: 1` (Anime) sur l'indexeur Nyaa.si de Prowlarr** : à `0`
    (« All categories », le défaut) Nyaa renvoie aussi ses catégories Live
    Action, Audio et Software. A/B sur la même requête (« Nogizaka46 ») : 75
    résultats dont 63 Live Action à `0`, contre 1 résultat et 0 Live Action à
    `1` ; les recherches d'anime sont inchangées (« One Piece » : 75 dans les
    deux cas). Coût nul mesuré : sur 578 grabs Sonarr, Nyaa.si n'avait servi que
    **2 fois** pour une série non-anime — les deux grabs de l'archive Ted Lasso
    — les 197 grabs de séries standard venant de TR4KER/YggReborn/C411/V3X, et
    0 grab Nyaa.si sur les 34 derniers de Radarr.
  **Piège de placement, mesuré le 2026-09-07** : le champ `categories` d'un
  indexeur synchronisé est **réécrit par l'`ApplicationIndexerSync`** de
  Prowlarr (vidé à `[]` côté Sonarr, remis à `[5000]` après un sync) — restreindre
  Nyaa.si par là ne pouvait pas tenir, d'où le passage par `cat-id` chez
  Prowlarr, qui fait autorité. Même piège que `seedCriteria.seedRatio`.
  **`failDownloads`, lui, SURVIT au sync** : Prowlarr ne l'expose pas sur son
  propre objet indexeur, il ne peut donc pas l'écraser — c'est pourquoi ce
  réglage vit côté arr et n'a pas de pendant Prowlarr.

- **Un compte d'épisodes dans le titre (`[09 of 12]`) est lu par Sonarr comme
  un numéro d'épisode absolu.** Diagnostiqué le 2026-09-04 sur des packs
  d'uploaders russes de Nyaa.si (`… [2026] [09 of 12] [WEBRip] [1080p] [RUS +
  JAP]`, où `09 of 12` veut dire « 9 épisodes sur 12 sortis ») :
  `/api/v3/parse` renvoie `absoluteEpisodeNumbers: [12]`, donc Sonarr grabe le
  pack en croyant obtenir l'épisode 12 — justement manquant — puis refuse
  d'importer son contenu réel (E01→E09, déjà présents en mieux). 14,25 Go
  immobilisés en `importPending`, sur 2 séries.
  **Ce n'est PAS la boucle de regrab par `cutoffFormatScore`** (documentée plus
  bas) : aucun upgrade n'est en jeu, les fichiers en place satisfont le cutoff.
  Toucher à un score de cutoff n'y changerait rien.
  Fix : custom format **`Rejet : pack NN of NN`** (`ReleaseTitleSpecification`,
  `\[\s*\d{1,3}\s+(of|из)\s+\d{1,3}\s*\]`, `arr/profiles/custom-formats.json`)
  scoré **-10000** sur les profils anime : sous le `minFormatScore`, donc rejet
  au grab.
  **Cible le schéma de titre, pas la langue**, et c'est délibéré : le défaut est
  que le parseur ne sait pas lire ce format, donc une release ainsi nommée n'est
  de toute façon jamais grabable correctement, quelle que soit son origine. Un
  ciblage par langue a été **écarté après mesure** — le CF du guide
  `Language: Not Original` matche 6 fichiers VOSTFR parfaitement légitimes
  (tout *Tomb Raider King*, en japonais, parce que sa langue d'origine est le
  coréen), donc le scorer négativement bloquerait tous les anime non japonais
  d'origine. Ne pas reproposer cette voie.
  Validé selon la méthode de la section regex plus bas : sur un corpus de 1099
  titres réels (historique + blocklist + `sceneName`/`relativePath` des
  episodefiles), **3 matchs, tous voulus, 0 faux positif**, et **0 désaccord**
  entre .NET (`/api/v3/parse` + CF jetable) et Python `re` sur les 411 titres à
  risque (ceux contenant `of` ou `[…chiffre…]`).
  Portée volontairement limitée aux profils anime : ce schéma de nommage vient
  de Nyaa.si, qui n'est interrogé que pour les anime. À étendre aux profils
  `Séries` (score dans `arr/profiles/sonarr.json`) s'il y apparaissait.
  La blocklist ne suffisait pas comme parade : la même release y était **déjà**
  depuis le 2026-08-29 et a quand même été regrabée le 03-09 — Sonarr y matche
  le titre de release + l'indexeur, un renommage ou un autre indexeur passe à
  travers.

- **Ne PAS bloquer le groupe ToonsHub** (demandé le 2026-09-10, écarté après
  mesure) : le postulat « ils ne font pas de VOSTFR » est faux. Sur 39 grabs,
  **26 sont tagués `Multi-Subs`/`MULTi`**, et **8 des 10 fichiers ToonsHub en
  place portent réellement une piste `fre`** (lue dans `mediaInfo.subtitles`,
  pas déduite du titre). Ils sont la source principale de 8 séries suivies —
  un `ReleaseGroupSpecification` aurait coupé l'approvisionnement de la moitié
  du catalogue anime pour traiter une minorité de releases.
  Ce qui pollue, c'est leur variante **sans français**, et elle s'annonce dans
  le titre : `(… Japanese Sub …)`, `(English-Sub)`, et le token `ESub` du nom
  de fichier (`MSubs` = multi, à ne pas confondre — `\b[EJ]-?Subs?\b` ne le
  matche pas, il n'y a pas de frontière de mot dans `MSubs`).
  D'où le custom format **`Rejet : sous-titres non FR`** dans
  `arr/profiles/custom-formats.json`, scoré **-10000** sur les profils anime
  (rejet au grab, même mécanique que le pack NN of NN). Depuis le 2026-10-07,
  le minimum VOSTFR des profils rejette déjà toute release sans marqueur FR :
  ce CF reste comme garde pour un titre qui annoncerait les deux.
  **Deux specs `required: true`, pas une** : le marqueur de sous-titres, ET une
  garde `negate: true` sur les marqueurs FR — sans elle un hypothétique
  `(Multi-Subs, English-Sub)` serait rejeté à tort.
  **Ciblé sur le schéma de nommage, pas sur le groupe**, délibérément : la même
  annonce « sous-titres dans une seule langue non française » mérite le même
  traitement de n'importe quel groupe.
  Validé selon la méthode de la section regex plus bas : corpus de 833 titres
  réels (historique + blocklist + `sceneName`/`relativePath`), **10 matchs, tous
  voulus, 0 faux positif**, et **0 désaccord** .NET (`/api/v3/parse` + CF
  jetable supprimé après) / Python `re` sur les 273 titres contenant « sub ».
  **Contrairement au suffixe entre parenthèses du piège de la boucle de regrab,
  ce CF est volontairement symétrique** : il matche aussi bien le titre de
  release (`(English-Sub)`) que le nom de fichier (`ESub`), donc un fichier déjà
  importé score -10000 comme la release — pas d'asymétrie grab/fichier, et les
  fichiers sans FR déjà en place deviennent éligibles à un vrai remplacement.
  **Trou connu, non traité** : `Multi-Subs` est une promesse du titre, pas une
  garantie. `One.Punch.Man.S03E07 …BILI…MSubs-ToonsHub` n'a que `eng/ind/tha`
  en sous-titres. Rien dans le titre ne permet de le voir — seul un contrôle
  post-import du `mediaInfo` le détecterait, non fait.
  Ne pas confondre avec les releases **`RUS + JAP`** (titres cyrilliques
  d'uploaders russes de Nyaa.si) : elles ne viennent pas de ToonsHub et sont
  déjà couvertes par `Pack NN of NN`.

- **Ni Sonarr ni Radarr ne re-cherche un manquant tout seul** : aucune tâche
  planifiée de recherche des manquants depuis Sonarr v3 (leur
  `/api/v3/system/task` ne liste que RSS Sync / Refresh / Import List Sync).
  Ce que le flux RSS a raté à la sortie reste manquant indéfiniment, **sans
  erreur ni signal** — d'où `scripts/search-missing.py`. Ne pas chercher un
  réglage d'UI pour ça, il n'y en a pas.
- **Un titre « manquant » est le plus souvent déjà téléchargé** : avant de
  conclure « aucune release trouvée », croiser `wanted/missing` avec
  `/api/v3/queue`. Le 2026-08-29, 5 des 7 épisodes/films manquants étaient en
  fait `importBlocked`/`importPending` — deux causes récurrentes, toutes deux
  muettes côté UI hors de la file :
  *« matched to series/movie by ID, automatic import is not possible »*
  (release dont le titre ne se parse pas ; le grab a été rattaché via
  l'historique, pas via le nom) et *« Invalid season or episode »* (numérotation
  absolue d'anime que Sonarr ne remappe pas — `One Piece S01E1172` pour
  S23E17). Les deux se débloquent par `GET /api/v3/manualimport?downloadId=…`
  puis `POST /api/v3/command {"name":"ManualImport", …}`, en réinjectant
  `episodeIds`/`movieId` à la main pour le second cas (le candidat revient avec
  `episodes: []`). Vérifier la langue détectée au passage : sur une release
  MULTi/VFF, Radarr a proposé « Vietnamese » — elle part dans le nom du fichier
  renommé et dans le `.nfo` lu par Jellyfin.
  **Jamais `seriesId` dans `GET /manualimport`** : il fait lister le dossier
  de la série en bibliothèque et ignorer `downloadId`/`folder`. Le 2026-10-02,
  le premier candidat renvoyé était un **autre épisode déjà importé**, et le
  `ManualImport` l'a hardlinké sur l'épisode cible (S03E03 posé en S03E07),
  puis a planté (`NullReferenceException`) en laissant ce mauvais import en
  place. Toujours vérifier que `candidat.path` est bien le fichier téléchargé
  avant le POST.
  Un téléchargement non suivi par Sonarr (ajouté à la main dans Transmission,
  parce que `POST /release` renvoie 404 « Unable to find matching series and
  episodes » sur une numérotation absolue) s'importe par
  `manualimport?folder=<chemin du fichier>`.
  **Un `ManualImport` sans `downloadId` DÉPLACE le fichier**, même en
  `importMode: "auto"` : l'arr ne le voit pas comme un téléchargement, donc ni
  hardlink ni copie. Le torrent perd ses données et clearr le marque ABS
  (vécu le 2026-10-02 sur One-Punch Man S03E07 et One Piece E1169). Hors
  file d'attente, toujours `"importMode": "hardlink"` explicite. Réparation :
  `ln <fichier en bibliothèque> <ancien chemin sous completed/>`, puis
  `transmission-remote -t <id> --verify`.
  **Le cas « matched by ID » est automatisé** (2026-10-27) : cron
  `manual-import.py apply --by-id-only` toutes les 15 min, qui n'importe que
  les candidats sans rejet dont TOUS les motifs de file sont ce message, et
  jamais une langue douteuse. Pas de réglage arr pour lever ce garde-fou
  (seul un grab en recherche interactive y échappe). Il bloque surtout des
  titres français ou d'anime abrégés que l'indexeur rattache par TVDB/IMDb.
  Outillé par `scripts/manual-import.py` (`list`/`apply`/`assign`) et le skill
  `.claude/skills/manual-import/SKILL.md`. Le script **sépare cinq familles
  et n'en importe qu'une** — celle sans rejet ni ambiguïté : une cible devinée
  écraserait le fichier d'un autre épisode, et un pack « Not a Custom Format
  upgrade » ne doit jamais être importé, seulement purgé. Un 4e cas ne se
  rattache pas du tout : titre absent du catalogue (« Unknown Movie ») — c'est
  une question pour l'utilisateur, pas un ajout d'office, le téléchargement
  pouvant être volontairement hors arr. 5e cas (2026-12-19) : **« file
  already imported » seul = import fait, file jamais vidée**, pas un doublon
  (fichiers = hardlinks du torrent) ; retrait de file avec
  `removeFromClient=false&blocklist=false`, jamais la purge. La famille se
  juge par fichier, le retrait par téléchargement : `list` signale les packs
  **mixtes** (`downloadKinds`), à finir d'importer avant tout retrait.
  **Sonarr crée une entrée de file PAR ÉPISODE d'un même téléchargement**
  (même `downloadId`), alors que `manualimport?downloadId=…` renvoie tous ses
  fichiers : interroger manualimport par entrée donnait N×N lignes pour un pack
  de N épisodes, et un `ManualImport` avec chaque fichier N fois. Le script
  regroupe par downloadId (`queueIds` garde toutes les entrées) ; le dashboard
  compte de même. **Les downloadId de la file sont en MAJUSCULES**, Transmission
  et clearr affichent le hash en minuscules : `--download-id` se compare sans
  casse, et `assign` retrouve l'id exact dans la file avant d'appeler l'API.
  **Les ids d'épisodes sont globaux à Sonarr** : `assign` vérifie qu'ils
  appartiennent à la série du candidat (`GET /episode?seriesId=`) avant toute
  écriture, sinon un id relevé ailleurs écrasait un épisode d'une autre série.
- **Sonarr/Radarr n'importent pas les fichiers vidéo posés en vrac à la racine
  d'un dossier scanné** — ils ne reconnaissent que la convention
  un-film/une-série par sous-dossier, sans erreur ni log pour les fichiers
  ignorés. Utiliser **Manual Import**, pas le scan automatique.
- **Supprimer un episodefile via l'API déclenche quasi instantanément la
  recherche automatique interne de Sonarr** pour l'épisode redevenu
  « manquant » : dans la fenêtre de quelques secondes entre la suppression et
  un grab manuel visant une release précise, Sonarr a grabé de lui-même autre
  chose (mieux scorée sur le profil de la série). Supprimer un fichier pour
  forcer un remplacement laisse donc une fenêtre de course. Pas de parade
  fiable identifiée.
- **Le cache de `GET /api/v3/release?episodeId=...` expire vite** : un `guid`
  récupéré par un GET précédent peut déjà être invalide au `POST` (grab), avec
  `"Couldn't find requested release in cache, try searching again"` — a
  fortiori si une recherche automatique s'est intercalée. Le grab manuel doit
  suivre la recherche dans la foulée, sans appel intermédiaire.
- **Le paramètre `seriesId` de `GET /api/v3/history` n'est pas fiable** : la
  réponse contient des entrées d'autres séries malgré le filtre. Toujours
  filtrer côté client sur `record["seriesId"]`. Voir aussi `eventType=1`
  (entier) plutôt que la chaîne `"grabbed"`, qui renvoie une réponse vide.
- **`GET /api/v3/wanted/cutoff` ne reflète que le cutoff *qualité*, pas
  `cutoffFormatScore`** — un épisode à la bonne qualité mais sous le score n'y
  apparaît pas, alors qu'il reste éligible à l'upgrade. Ne pas s'en servir
  pour estimer l'ampleur d'une vague de re-recherche : recalculer les scores
  fichier par fichier (`GET /api/v3/episodefile`, champ `customFormats`,
  croisé avec les `formatItems` du profil cible), ou vérifier au cas par cas
  avec `GET /api/v3/release`, dont les `rejections` mentionnent explicitement
  `Existing file meets cutoff`.
- **Les custom formats vivent dans `arr/profiles/custom-formats.json`** : un
  changement fait dans l'UI ou par l'API est écrasé la nuit suivante par
  `apply-arr-overrides.py`. Modifier le JSON, valider la regex (méthode de la
  section regex ci-dessous : 0 désaccord .NET / Python `regex`), puis
  `make arr-overrides`. (Avant le 2026-10-07, le même piège venait de
  recyclarr, qui réécrivait les CF du guide TRaSH.)

- **`downloadPropersAndRepacks: doNotPrefer`** (2026-10-01, tenu par
  `MEDIA_MANAGEMENT_OVERRIDES`). Avec le défaut `preferAndUpgrade`, un REPACK
  prime sur le score CF : `Tomb Raider King S01E12 REPACK … H.264` (CF 5) grabé
  sur un WEBRip x265 en place (CF 10), puis refusé à l'import et resté en
  `importBlocked`. Ne pas revenir à `preferAndUpgrade`. Depuis le 2026-10-07
  (aucun upgrade), un repack ne remplace de toute façon jamais un fichier.

- **Un torrent mort ne passe JAMAIS en échec côté arr** (2026-10-28, vécu
  sur une autre instance : 3 releases C411 en 403 pendant 0 à 6 jours, une
  release Astra sans seeder bloquée 18 jours). L'arr ne lit que l'état de
  Transmission (« downloading ») : tracker en 403, 0 seeder ou métadonnées
  jamais reçues ne déclenchent ni échec, ni blocklist, ni nouvelle recherche,
  et `search-missing` saute ce qui est en file. **`minimumSeeders: 1`** (posé
  par Prowlarr sur les 8 indexeurs des deux arr) **n'est vérifié qu'au grab**
  et ne protège de rien ensuite. Filet : `scripts/stalled-torrents.py`
  (cron horaire **avec `--fix`**, décidé le 2026-10-28) ; `--fix` passe par
  `DELETE /api/v3/queue/bulk?removeFromClient=true&blocklist=true&skipRedownload=false`
  avec **tous** les ids de file du hash (un pack = une entrée par épisode),
  jamais par Transmission directement (l'arr ne blocklisterait rien). Garde-fous
  de `action_for()` : hors file arr, données partielles (`percentDone` ou
  `haveUnchecked` > 0), pause et file d'attente Transmission ne sont jamais
  retirés, **ni rien tant que le réseau n'a pas été sain 24 h** (ajouté le
  2026-10-28 : une coupure fige tout à 0 % ; VPN seul tombé = les arr, qui
  sortent en direct, regrabent et chaque nouvelle release saine aurait été
  blocklistée 24 h plus tard). Voir `network_health()` : réseau vivant = une
  annonce tracker réussie depuis 2 h ; « sain depuis » = max(dernière coupure
  vue, gardée dans `.stalled-torrents.json`, et début de session Transmission,
  qui couvre un serveur resté éteint). Ne pas réduire ça à un test « le réseau
  marche maintenant » : après 23 h de coupure, il retirerait à tort.
  Ce n'est pas l'auto-remédiation Docker écartée par le socle
  (pas de socket, rien sur les conteneurs) : un retrait de file arr.

## La boucle de regrab infini (`cutoffFormatScore` + regex)

Le piège le plus coûteux du repo, diagnostiqué en trois passes. **Impossible
depuis le 2026-10-07** (`upgradeAllowed: false` sur tous les profils) ; reste
la référence si les upgrades sont un jour réactivés, et pour toute regex de
custom format. Récidive côté Radarr le 2026-09-29 : *Coyote vs. Acme* grabé
12 fois, titre `MULTI` (+300) contre fichier `FRENCH` (sans le bonus).

- **Mécanisme** : les CF `VOSTFR`/`SUBFRENCH`/`FRENCH`
  (`ReleaseTitleSpecification`) matchaient le suffixe entre parenthèses que
  certains groupes ajoutent au **titre du post** (`(VF, FRENCH, SUBFRENCH,
  VOSTFR, ...)`) — suffixe **absent du nom réel du fichier `.mkv`**. Au grab
  la release score haut, après import le fichier réévalué score plus bas → la
  release déjà possédée a l'air d'être un upgrade → regrab → réimport → même
  écart → boucle. Confirmé via l'historique : littéralement le même
  magnet/infoHash grabé 3 à 5 fois.
  **Le moteur de la boucle est l'asymétrie grab/fichier**, pas le plafond.
  Abaisser `cutoffFormatScore` seul ne suffit pas : tant que le cutoff reste
  au-dessus du maximum qu'un *fichier* peut atteindre, la porte de l'upgrade
  ne se referme jamais.
- **Un `cutoffFormatScore` n'a de sens que s'il est (a) atteignable et (b)
  posé là où l'objectif du profil est rempli.** Le défaut des guides TRaSH
  (10000) ne l'est jamais, et un calcul naïf par somme des CF positifs ne
  l'est pas non plus : beaucoup sont **mutuellement exclusifs** (un seul tier,
  une seule plateforme de streaming, un seul codec, un seul format audio, une
  seule résolution, un seul niveau de repack — les specs `negate` du guide les
  enchaînent). Pour un profil à CF déterminant, caler sur ce CF ; pour un
  profil généraliste, sur le haut de la distribution **réellement observée**.
  Ces distributions sont **bimodales** selon qu'une release porte ou non un
  tag de groupe « Tier » (+1600 à 1700), largement absent des trackers FR :
  viser le maximum théorique maintiendrait des recherches perpétuelles (donc
  du quota indexeur) pour la majorité des titres.
- **Exclure un terme situé dans un groupe parenthésé demande DEUX assertions**,
  et c'est le cœur des CF de langue de `arr/profiles/custom-formats.json` :
  - lookahead `(?![^()]*\))` — attrape le terme placé **après** un groupe
    imbriqué ;
  - lookbehind `(?<!\([^)]*)` — attrape le terme placé **avant**, le cas
    réellement rencontré.
  Le lookahead seul est contourné par des parenthèses imbriquées : dans
  `(VF, FRENCH, VOSTFR, Koukaku Kidoutai (2026), ...)`, le `(` de `(2026)`
  arrive avant la première `)`, `[^()]*\)` échoue, l'assertion négative
  réussit — et le terme matche alors qu'il est bien dans le suffixe.
  **.NET accepte un lookbehind de longueur variable, Python `re` non** —
  utiliser le module `regex` pour tout test hors Sonarr.
  Méthode de validation à reprendre : calculer la vérité terrain par
  **comptage réel de profondeur de parenthèses**, pas par une autre regex, sur
  les titres réels de `/api/v3/history` + `/api/v3/episodefile` ; puis croiser
  .NET (`/api/v3/parse`, via des CF jetables supprimés après) et Python
  `regex` en exigeant 0 désaccord.
  Deux limites connues laissées en l'état : un terme entouré de groupes fermés
  des **deux** côtés dans les mêmes parenthèses passe encore (aucun schéma de
  nommage réel ne fait ça), et un titre à parenthèses non appariées ne matche
  pas (déjà vrai avant).

## cross-seed

- **`linkType: "hardlink"`, jamais le symlink par défaut** (2026-11-04). En
  symlink, la copie dépend de l'original : la règle de ratio 1.5 des publics
  (`PUBLIC_INDEXER_SEED_RATIO`) fait retirer l'original Nyaa.si **avec ses
  données** par l'arr, et la copie sur un tracker privé — justement le sens
  qui rapporte du ratio — passe ABS (vécu sur *Look Back*, TR4KER). La règle
  ne voit pas la copie (torrent distinct) et l'arr ne sait pas poser de
  condition sur son retrait : le hardlink est la seule parade qui ne demande
  ni script ni exception de ratio. Coût nul (même inode), et tout ce qui
  rattache un torrent à `library/` (clearr, `transmission-stats.py`) passe
  déjà par l'inode. Vérifié dans le code de cross-seed 6.13.9 : en hardlink,
  pas de repli silencieux en symlink — le test de liaison au démarrage lève
  (`CrossSeedError`) et le conteneur ne démarre pas. **Non rétroactif** : les
  298 symlinks valides existants ont été convertis à la main le même jour
  (`ln <cible> tmp && mv -fT tmp <lien>`, sans re-vérification Transmission :
  contenu identique). Un `config.js` modifié exige un `docker restart
  arr-cross-seed-1` : bind-mount de fichier, et `make rebuild` ne recrée pas
  un service dont la config compose n'a pas bougé.
- **Connect « Custom Script », pas « Webhook »** — le type Webhook générique
  de Sonarr/Radarr envoie un payload de test factice (pas de vrai hash) au
  moment d'enregistrer la connexion ; cross-seed le rejette (`A valid
  infoHash or an accessible path must be provided`), ce qui **empêche
  l'enregistrement** de la connexion (échec bloquant, pas un warning). La
  méthode documentée est un Custom Script
  (`arr/scripts/cross-seed-notify.sh`) qui lit
  `$sonarr_download_id`/`$radarr_download_id` et appelle l'API lui-même.
- **`useClientTorrents: true` requis dans `arr/cross-seed/config.js`** (faux
  par défaut) — sans ça le webhook ne consulte jamais le client réel pour
  matcher l'infoHash reçu et échoue systématiquement (`Torrent client does
  not have any torrent with criteria`), même quand le torrent y est bien
  présent. Le job périodique « inject » ne rattrape pas ces échecs non plus.
- **Les URLs Torznab Prowlarr sont par ID d'indexeur
  (`http://prowlarr:9696/<id>/api`), et ces IDs ne sont pas stables.** La
  config a pointé 4 jours sur un indexeur supprimé : chaque webhook
  déclenchait bien une recherche, mais contre un indexeur mort (`410 Gone`),
  donc 0 injection — jamais d'erreur bloquante, juste un `[webhook] Found 0
  torrents` systématique. Si un indexeur est ajouté/supprimé/recréé dans
  Prowlarr, vérifier les IDs actuels et les refléter dans
  `CROSS_SEED_INDEXER_IDS` (`arr/.env`, pas en dur dans `config.js` : quels
  indexeurs existent et dans quel ordre est propre à ce déploiement). **Rien
  ne prévient d'un ID devenu obsolète autrement qu'en lisant les logs
  cross-seed.**
  Nyaa.si est exclu de cette liste : cross-seeder un torrent déjà obtenu d'un
  tracker à ratio vers un tracker public n'apporte aucun bénéfice (seul
  l'inverse en a un), et le retrait ne coupe que cette direction — un fichier
  d'origine Nyaa.si continue d'être cross-seedé vers les indexeurs à ratio.
- **`searchCadence` impose deux contraintes de validation** non documentées
  ailleurs que dans l'erreur elle-même, et une config invalide fait boucler le
  conteneur en crash (`restart: unless-stopped`) : `excludeRecentSearch` doit
  valoir au moins 3× `searchCadence`, et `excludeOlder` de 2 à 5×
  `excludeRecentSearch`. Valeurs retenues : 3 j / 9 j / 30 j — la recherche
  périodique ne couvre donc **que les torrents vus il y a moins de 30 jours**.
  Le rattrapage complet se fait à la demande via `docker exec <container>
  cross-seed search --no-exclude-older --no-exclude-recent-search`,
  **jamais automatisé** (potentiellement des centaines de requêtes d'un coup).
  Un nombre nu passé à ces options est lu en **millisecondes** :
  `--exclude-older 999999999` ne vaut que 11,6 jours (vu le 2026-12-21),
  écrire `"3650 days"`.
- **Un indexeur ajouté n'a pas besoin de rattrapage** : tant qu'un élément n'a
  jamais été cherché sur un indexeur actif, le préfiltre ignore `excludeOlder`
  (`preFilter.js`, « Don't exclude if new indexer was added »), et les autres
  indexeurs, déjà à jour, ne sont pas réinterrogés (horodatage par couple
  élément/indexeur). La première passe `search` suivant l'ajout couvre donc
  tout l'éligible. Vérifié le 2026-12-21 : relancée sans limite d'ancienneté
  juste après, la recherche ne trouvait plus rien à chercher.
- **`--torznab` en ligne de commande désactive en base les autres indexeurs**
  (`syncWithDb` pose `active: false` sur tout ce qui n'est pas dans la liste) :
  le démon, qui partage la base, ne chercherait plus que sur celui-là jusqu'à
  son redémarrage. Ne pas s'en servir pour cibler un indexeur.
- **Les épisodes isolés ne sont jamais cherchés** (428 éléments sur 611 le
  2026-12-21, motif `it is a single episode`) : seuls films et saisons
  complètes le sont. Un « 105 suitable » sur 611 est donc normal.

## Seerr

- **`seerr` ne chown pas lui-même son volume `/app/config`** — contrairement
  aux images linuxserver.io, il tourne nativement en UID 1000 sans étape
  root-puis-drop, donc si `${DATA_ROOT}/.seerr/config` n'existe pas encore,
  Docker le crée en `root:root` et le container crash en boucle (`EACCES`).
  Avant le premier `make up STACK=seerr` :
  `sudo chown -R 1000:1000 ${DATA_ROOT}/.seerr`.
- **Seerr ne détecte les films/séries déjà téléchargés qu'en scannant les
  bibliothèques Jellyfin**, pas en interrogeant Sonarr/Radarr pour l'existant.
  Sans bibliothèque Jellyfin pointant sur `${DATA_ROOT}/library`, tout
  apparaît comme non disponible et Seerr propose de re-demander du contenu
  déjà présent. Après ajout, lancer manuellement « Jellyfin Full Library
  Scan » au lieu d'attendre le cron.

- **Saisons anime : Seerr en TVDB, pas TMDB** (2026-10-05, `SEERR_METADATA`
  dans `provision.py`, onglet Paramètres → Métadonnées, route API
  `/settings/metadatas` — avec un `s`, `/settings/metadata` répond 404).
  TMDB range tous les cours d'un anime dans une seule saison (Frieren 38 ép.,
  Apothicaire 60, Ranma ½ 2024 36), TVDB les sépare en S1/S2/S3, et Seerr
  transmet ses numéros de saison **tels quels** à Sonarr : demander « la »
  saison TMDB faisait suivre la S1 TVDB, la plus ancienne. Sonarr, Jellyfin
  (`SxxExx` du nom de fichier), Kodi et clearr suivent déjà TVDB : seul Seerr
  divergeait. Les séries non-anime restent en TMDB. Le cas d'un anime **non
  découpé sur TVDB non plus** (Boruto, ~293 ép. en S1) reste sans solution :
  pistes évaluées le 2026-10-05 (corriger TVDB, proxy réécrivant skyhook,
  saisons virtuelles par année dans clearr), aucune retenue faute de cas réel.
