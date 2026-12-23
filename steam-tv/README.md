# steam-tv/ — Steam Big Picture sur une console virtuelle

Steam Big Picture seul sur **tty3**, sous [gamescope](https://github.com/ValveSoftware/gamescope)
(comme sur un Steam Deck), à côté de la session GNOME sur tty2. HDR, VRR,
manettes, clavier AZERTY, touches multimédia et presse-papiers partagé avec
GNOME. Comme [`kodi/`](../kodi/) et [`gnome/`](../gnome/), ce n'est pas un
service de la stack : c'est un réglage
**poste de salon**.

Testé sur Ubuntu avec GNOME 50, gamescope 3.16, Radeon RX 9070 (RDNA 4), TV
4K HDR en HDMI.

```mermaid
flowchart LR
    subgraph vt2["tty2 · Ctrl+Alt+F2"]
        GNOME["🖥️ GNOME Shell"]
    end
    subgraph vt3["tty3 · Ctrl+Alt+F3"]
        getty["autologin getty"] --> zp["~/.zprofile"] --> st["steam-tv"]
        st --> gs["gamescope (DRM, HDR)"] --> steam["🎮 Steam -gamepadui"]
        st -.->|"gel / dégel"| gs
    end
    thd["⌨️ triggerhappy (root)"] -->|"seulement si tty3 actif"| key["steam-tv-key"]
    key -->|wpctl| audio["🔊 volume"]
    key -->|xprop| gs
```

## Installation

`sudo` demande le mot de passe dans le terminal, ou, sans terminal (prompt `!`
de Claude Code), dans une fenêtre sur l'écran GNOME (`scripts/askpass.sh`) :

```sh
make steam-tv-install
```

| Côté | Fichier installé | Source |
|---|---|---|
| utilisateur | `~/.local/bin/steam-tv` (lien) | `steam-tv` |
| utilisateur | bloc ajouté une fois à `~/.zprofile` | `zprofile.snippet` |
| utilisateur | presse-papiers partagé, lancé par `steam-tv` depuis le dépôt | `steam-tv-clipboard` |
| utilisateur | pont coin / masquer → `mangoapp`, lancé par `steam-tv` depuis le dépôt | `steam-tv-fps` |
| utilisateur | arrêt du son des jeux gelés, lancé par `steam-tv` depuis le dépôt | `steam-tv-audio` |
| utilisateur | `~/.local/bin/mangoapp` (**compilé**) | `build-mangoapp.sh` |
| root | `/etc/systemd/system/getty@tty3.service.d/autologin.conf` | `systemd/getty@tty3-autologin.conf` |
| root | `/etc/systemd/system/triggerhappy.service.d/root.conf` | `systemd/triggerhappy-root.conf` |
| root | `/etc/systemd/system/triggerhappy.socket.d/datagram.conf` | `systemd/triggerhappy-datagram.conf` |
| root | `/etc/triggerhappy/triggers.d/steam-tv.conf` | `triggers.conf` |
| root | `/usr/local/bin/steam-tv-key` (**copie**) | `steam-tv-key` |

La partie root est dans `install-root.sh` (paquets `triggerhappy`,
`x11-utils`, `xclip` et de quoi compiler `mangoapp`). Elle se relance sans risque après une modification du dépôt.
`steam-tv-key` est **copié**, pas lié : triggerhappy l'exécute en root, il ne
doit pas rester modifiable par l'utilisateur.

Prérequis : `gamescope` et Steam installés, shell de login **zsh** (le bloc va
dans `~/.zprofile`).

> [!WARNING]
> L'autologin ouvre ta session sans mot de passe sur tty3 : quiconque est
> devant l'écran a accès au compte. Rien ne démarre au boot : la session
> s'ouvre au premier `Ctrl+Alt+F3`.

## Utilisation

| Action | Comment |
|---|---|
| Aller dans Big Picture | `Ctrl+Alt+F3` |
| Revenir à GNOME | `Ctrl+Alt+F2` |
| Relancer après une sortie de Steam | `steam-tv` (ou `exit`, l'autologin relance) |
| Journal | `~/.local/state/steam-tv.log` |

La bascule prend environ 1 s : les deux sessions restent ouvertes. Le son suit
(PipeWire est commun). Un jeu laissé sur tty3 est mis en pause avec Steam (voir
[Pause hors de tty3](#pause-hors-de-tty3)).

**Une seule instance de Steam par utilisateur.** Si Steam tourne dans GNOME,
`steam-tv` propose de le fermer (`steam -shutdown`) avant de lancer gamescope.
Tant que Big Picture tourne sur tty3, pas de Steam dans GNOME.

**Un Steam gelé compte aussi** : tant que Big Picture est en pause sur tty3,
Steam ne s'ouvre pas dans GNOME. Repasser par `Ctrl+Alt+F3` puis quitter
Steam depuis Big Picture.

**Mises à jour du client** : un seul client pour les deux sessions
(`~/.steam`). Il télécharge en arrière-plan et applique au redémarrage :
bouton *Redémarrer* de la notification, ou au prochain lancement.

### Bouton de télécommande (input-remapper)

Deux boutons, un par sens. Sortie dans input-remapper :

| Bouton | Sortie |
|---|---|
| → Big Picture | `Control_L + Alt_L + KEY_F3` |
| → bureau | `Control_L + Alt_L + KEY_F2` |

Une seule touche qui bascule dans les deux sens est impossible ici :
input-remapper ne sait pas quelle console est active.

## Pause hors de tty3

Laissé seul en arrière-plan, Big Picture continue de dessiner son interface :
**~25-30 W** de GPU en continu (mesuré le 2026-11-09, sur tty2 : 18 % de
charge et 31-60 W dégelé, contre 0-3 % et 11-13 W gelé ; mémoire vidéo à
456-772 MHz au lieu de 96). Le CPU, lui, ne bouge pas (~45 W dans les deux
cas). `steam-tv` gèle donc tout le groupe dès que tty3 n'est plus affichée.

```mermaid
flowchart LR
    run["▶️ Big Picture actif"] -->|"départ de tty3<br/>(+ 2 s)"| cut["🔇 son des jeux débranché"]
    cut --> frz["❄️ systemctl --user freeze"]
    frz -->|"retour sur tty3<br/>(instantané)"| thaw["systemctl --user thaw"]
    thaw --> plug["🔊 son rebranché"] --> run
```

| | |
|---|---|
| Ce qui est gelé | le scope systemd `steam-tv.scope` (gamescope, Steam, le presse-papiers partagé) **et** les scopes de jeu `app-steam-app<id>-<pid>.scope` : depuis sa mise à jour du 2026-11-13, Steam lance chaque jeu dans son propre scope |
| Mécanisme | cgroup freezer, comme une mise en veille : tout s'arrête d'un bloc |
| Gel | **2 s après la bascule** (`settle`) : `poll()` sur `/sys/class/tty/tty0/active`, que le noyau signale à chaque changement de console (repli : sondage à la seconde). Les 2 s laissent gamescope rendre l'écran ; un aller-retour plus rapide ne gèle rien |
| Reprise | **instantanée** : ioctl `VT_WAITACTIVE` sur tty3, qui rend la main dès la bascule (repli : sondage à la seconde) |
| Son | débranché de PipeWire **avant** le gel, rebranché **après** le dégel (~0,1 s) par `steam-tv-audio` : voir [Son des jeux gelés](#son-des-jeux-gelés) |
| État | `systemctl --user show steam-tv.scope -p FreezerState` (`frozen` / `running`) |
| Icône Steam dans GNOME | un clic (menu, *Quitter Steam*…) **dégèle** Steam et ses jeux : `dbus-monitor` voit l'appel D-Bus destiné au Steam du scope. Regel après 5 s sans nouveau clic. Le jeu reste muet pendant ce temps |

Pendant le gel :
- Steam est **hors ligne** : ni téléchargement, ni mise à jour. Il se reconnecte
  seul au dégel.
- Un jeu solo reprend tel quel ; un jeu **en ligne** perd sa connexion.
- La mémoire vive reste occupée : 1 à 2 Go pour Big Picture seul, plus celle
  du jeu (~9 Go au total avec 007 First Light, mesuré le 2026-11-09).

> [!NOTE]
> **Un jeu en cours est figé avec le reste**, 2 s après la bascule : on
> n'entend plus son son sur le bureau, il ne consomme plus rien (0 % de CPU,
> GPU au repos). Au retour, il reprend là où il s'était arrêté, image et son
> (vérifié avec 007 First Light). Jusqu'au 2026-11-09, le gel n'était vérifié
> que toutes les 5 min : le jeu continuait, son compris, jusque-là.

> [!WARNING]
> Télé éteinte **en restant sur tty3** : rien n'est gelé, tty3 est toujours la
> console active (une TV éteinte reste vue « branchée » en HDMI). Revenir au
> bureau (`Ctrl+Alt+F2`) avant d'éteindre.

### Son des jeux gelés

Un jeu Wine gelé garde son flux audio ouvert. Laissé branché, PipeWire continue
de lui réclamer du son à chaque cycle (Proton 11 ouvre ses flux avec
`prebuf=0`) et le jeu, gelé, ne lit rien :

- les demandes s'empilent dans `pipewire-pulse` : **1,35 Go/h**. Le 2026-12-22,
  18,9 Go et OOM, avec Transmission, le VPN et Sonarr/Radarr bousculés ;
- au dégel, le jeu les reçoit toutes d'un coup, déborde de son tampon de 30 ms
  et **reste muet**.

`steam-tv-audio` arrête donc le flux avant le gel. Pas de tampon ajouté, donc
**aucune latence en plus** en jeu.

| Étape | Ce qui se passe |
|---|---|
| `debrancher` | note les liens du flux, les retire, et le fait passer un instant par une sortie factice (`steam-tv-parking`, détruite aussitôt) |
| toutes les 30 s pendant le gel | recommence si WirePlumber a rebranché le flux (sortie par défaut changée, ampli allumé) |
| `rebrancher` | remet les liens notés (`$XDG_RUNTIME_DIR/steam-tv.audio.json`) |

Pourquoi la sortie factice : un flux **sans aucun lien** continue de tourner tant
que la carte son joue autre chose (une vidéo sur le bureau). Il ne s'arrête que
si sa dernière sortie s'arrête, d'où ce passage par une sortie où il est seul.

Écartés : `pulse.idle.timeout` (plus de fuite, mais son perdu au dégel),
`PULSE_LATENCY_MSEC` (ajoute de la latence), geler gamescope sans le jeu (le jeu
peut continuer d'avancer).

## HDR

`gamescope --hdr-enabled`, puis *Paramètres → Affichage → HDR* dans Big
Picture. Un jeu SDR n'est pas délavé : gamescope le place correctement dans le
signal HDR.

**`DXVK_HDR=1` est posé par `steam-tv`** pour tous les jeux lancés sur tty3.
Sans lui, DXVK et vkd3d-proton ne signalent pas l'écran HDR au jeu, dont
l'option HDR reste grisée : gamescope ne le pose pas lui-même (constaté avec
gamescope 3.16). Rien ne change sous GNOME. Pour couper le HDR d'un seul jeu :
`DXVK_HDR=0 %command%` dans ses options de lancement.

### Le curseur « luminosité » de GNOME et son équivalent

| | GNOME 50 (mutter) | gamescope |
|---|---|---|
| Ce que c'est | facteur du **blanc de référence** (10–210 %, 100 % = 203 nits) | luminance du **contenu SDR**, en nits |
| Contenu touché | tout ce que GNOME compose | SDR seulement (UI de Steam, jeux non HDR) |
| Réglage par défaut | — | 400 nits (`--hdr-sdr-content-nits`) |
| En ligne de commande | D-Bus `org.gnome.Mutter.DisplayConfig`, propriété `Backlight`, méthode `SetBacklight` | propriété X `GAMESCOPE_SDR_ON_HDR_CONTENT_BRIGHTNESS` sur la racine du Xwayland de gamescope (float 32 bits stocké en `CARDINAL`) |
| Dans l'interface | curseur HDR, touches luminosité | *Luminosité du contenu SDR* de Big Picture |

Aucun des deux n'envoie quoi que ce soit à la TV : c'est un réglage logiciel du
compositeur. Un jeu HDR garde sa propre luminosité, à régler dans ses options.

## FSR 4

**`PROTON_FSR4_UPGRADE=1` est posé par `steam-tv`**, comme `DXVK_HDR`. Au
lancement, GE-Proton télécharge le `amdxcffx64.dll` d'AMD (mis en cache) dans
le préfixe du jeu : un jeu qui propose **FSR 3.1** utilise alors FSR 4
(upscaling par IA, net, moins de fourmillement), sans rien changer dans ses
menus.

> [!NOTE]
> Garder `=1` (version par défaut de GE-Proton) plutôt qu'un numéro figé. Le
> fichier vient d'URL d'AMD qui disparaissent : constaté le 2026-11-03 avec
> GE-Proton11-1, seule la 4.0.0 répondait encore (4.0.3 et 4.1.0 en 404).
> GE-Proton se rabat alors sur la plus récente encore disponible, quel que soit
> le numéro demandé. Les versions récentes de GE-Proton suivent la liste à jour : avec
> GE-Proton11-12, `=1` donne la 4.1.1 (vérifié dans Space Marine 2).

| Condition | Ici |
|---|---|
| GPU RDNA4 (RX 9000) | RX 9070 : FSR 4 natif |
| Jeu en **FSR 3.1** (pas 2.x ni 3.0), DX12 | à vérifier par jeu |
| **GE-Proton** comme couche de compatibilité | les Proton de Valve ignorent la variable |

Vérifié en 4.1.1 : Space Marine 2 (FSR 3.1 → 4) et 007 First Light (SDK
FidelityFX 2, FSR 4 natif : il lui manquait seulement le `amdxcffx64.dll`).

Vérifier qu'il agit : `PROTON_FSR4_INDICATOR=1 %command%` affiche un filigrane
FSR 4 en jeu. Le couper pour un jeu : `PROTON_FSR4_UPGRADE=0 %command%`.

## Clavier

- **AZERTY** : gamescope ne lit pas la disposition de GNOME et démarre en
  QWERTY US. `steam-tv` force `XKB_DEFAULT_LAYOUT=fr`,
  `XKB_DEFAULT_VARIANT=latin9`. À changer si la disposition GNOME change
  (`gsettings get org.gnome.desktop.input-sources sources`).
- **Touches multimédia** : sous GNOME, c'est GNOME qui les traite ; sous
  gamescope, personne. triggerhappy lit les claviers et appelle
  `steam-tv-key`, qui **ne fait rien si tty3 n'est pas la console active**
  (sinon GNOME et lui agiraient en double).

| Touche | Effet sur tty3 |
|---|---|
| Volume + / − | ±5 % (plafond 100 %), `wpctl` sur la sortie par défaut |
| Muet | bascule |
| Luminosité + / − | ±25 nits sur le contenu SDR, entre 100 et 1000 |

Une touche maintenue répète. Pas d'indicateur à l'écran. Le curseur de Steam
ne suit pas les touches, et le bouger écrase leur réglage.

## Compteur d'IPS

Sous gamescope, Steam **n'injecte pas son overlay classique** dans les jeux :
l'option *compteur d'IPS en jeu* n'existe pas dans Big Picture, et l'activer
depuis le Steam de GNOME ne change rien sur tty3. Comme sur un Steam Deck, le
compteur passe par le menu **Performances** (bouton `…` → icône batterie),
dessiné par `mangoapp`. Ce menu ne propose ici que le coin où l'afficher.

| | |
|---|---|
| Qui le dessine | `mangoapp` (MangoHud), lancé par `gamescope --mangoapp`, qui annonce à Steam qu'il est là (`STEAM_USE_MANGOAPP`) |
| D'où il vient | **compilé** par `build-mangoapp.sh` (version et SHA-256 fixés dans le script) : ni le paquet Ubuntu `mangohud` ni le binaire officiel ne le contiennent |
| Monter de version | changer `version` et `sha256` dans `build-mangoapp.sh`, `make steam-tv-install`, relancer `steam-tv` |
| Absent | `steam-tv` lance gamescope sans `--mangoapp` et le signale |
| Affichage | **IPS seuls, police 48 px** : `MANGOHUD_CONFIG=read_cfg,fps_only,font_size=48` dans `steam-tv` |
| Coin, Masquer | le menu ne règle que l'ancien compteur de Steam (`InGameOverlayShowFPSCorner` de `localconfig.vdf`) : `steam-tv-fps` (lancé par `steam-tv`) le recopie dans le fichier de `mangoapp` (`MANGOHUD_CONFIGFILE`), relu à chaque modification. Délai : 2 s, plus le temps que Steam enregistre le réglage |

## Presse-papiers partagé

GNOME et gamescope sont deux compositeurs distincts, chacun avec son
presse-papiers. `steam-tv` lance `steam-tv-clipboard` le temps que gamescope
tourne : il copie le **texte** d'un côté à l'autre (pas les images ni les
fichiers).

- Il passe par les deux Xwayland : `:0` côté GNOME (cookie
  `/run/user/<uid>/.mutter-Xwaylandauth.*`, mutter le synchronise avec le
  presse-papiers Wayland), et celui de gamescope (le `DISPLAY` du process
  `steam`). Un client X y lit et pose la sélection sans avoir le focus.
- Sondage toutes les secondes : un copier est disponible de l'autre côté en
  1 s au plus. Si les deux côtés ont changé dans la même seconde, GNOME
  l'emporte.
- Au lancement, le presse-papiers de GNOME est recopié dans gamescope.

> [!NOTE]
> Tout texte copié passe de l'autre côté, mots de passe compris. Même
> utilisateur des deux côtés : rien n'est exposé à un autre compte.

## Pièges connus

| Symptôme | Cause | Solution |
|---|---|---|
| Clavier en QWERTY sur tty3 | XKB de gamescope = US par défaut | `XKB_DEFAULT_*` dans `steam-tv` |
| Touches multimédia sans effet sur tty3 | rien ne les gère hors de GNOME | triggerhappy (cette page) |
| Une touche ne fait rien | le clavier envoie un autre code | `sudo thd --dump /dev/input/event*`, puis adapter `triggers.conf` |
| Touches luminosité mortes après un redémarrage (volume OK) | socket du paquet en flux, `th-cmd` en datagrammes : l'ajout à chaud par udev échoue, thd ignore le clavier virtuel qu'input-remapper crée après lui. Trace : `journalctl -b \| grep th-cmd` (`failed with exit code 1`) | drop-in `triggerhappy-datagram.conf` (`make steam-tv-install`) |
| `sudo: A terminal is required` ou `no askpass program` | `sudo` lancé sans terminal hors du Makefile, ou en SSH sans écran GNOME | `make steam-tv-install` (fenêtre GNOME), ou depuis un vrai terminal |
| Steam refuse de démarrer sur tty3 | Steam déjà ouvert dans GNOME | `steam-tv` le ferme ; sinon le quitter depuis GNOME |
| Copier-coller absent entre GNOME et Big Picture | deux compositeurs, deux presse-papiers ; ou `xclip` manquant | `steam-tv-clipboard` (lancé par `steam-tv`), `make steam-tv-install` |
| Option HDR grisée dans un jeu Proton | `DXVK_HDR` absent : le jeu ne voit pas l'écran HDR | posé par `steam-tv` ; relancer `steam-tv` si Big Picture tournait avant |
| FSR 4 absent (pas de filigrane avec `PROTON_FSR4_INDICATOR=1`) | jeu sous un Proton de Valve, ou jeu en FSR 2.x/3.0 | GE-Proton dans *Propriétés → Compatibilité* ; sinon rien à faire |
| Steam ne s'ouvre pas (ou reste figé) dans GNOME | l'instance de tty3 est gelée | `Ctrl+Alt+F3`, quitter Steam depuis Big Picture |
| Big Picture figé au retour sur tty3 | le dégel n'a pas eu lieu (surveillance arrêtée) | `systemctl --user thaw steam-tv.scope` depuis GNOME ou SSH, puis `steam-tv/steam-tv-audio rebrancher` pour le son |
| `pipewire-pulse` grossit de ~22 Mo/min, jusqu'à l'OOM | jeu gelé dont le flux tourne encore (`steam-tv` lancé avant le 2026-12-23, ou « un flux tourne encore » affiché sur tty3) | relancer `steam-tv` ; dans l'immédiat, repasser sur tty3 ou fermer le jeu libère la mémoire. Ne pas redémarrer `pipewire-pulse` : le jeu ne se reconnecte pas |
| Jeu muet au retour sur tty3 | liens non remis | `steam-tv/steam-tv-audio rebrancher` ; sinon relancer le jeu |
| Pas de compteur d'IPS sur tty3, option absente de Big Picture | Steam n'injecte pas son overlay sous gamescope ; `mangoapp` manquant | menu Performances ; `make steam-tv-install` puis relancer `steam-tv` |
| Icône Steam de GNOME sans effet | le Steam de tty3 est gelé, et `steam-tv` lancé avant le dégel au clic | relancer `steam-tv` ; sinon `systemctl --user thaw steam-tv.scope && steam -shutdown` |
| Le son du jeu continue hors de tty3 | jeu hors de `steam-tv.scope` (Steam ≥ 13/11/2026 : un scope par jeu) | `steam-tv` gèle aussi les `app-steam-app*.scope` ; relancer `steam-tv` |
| Plus de son (007 First Light) ou plus de manette (Warhammer: Chaosbane) après un passage par l'overlay (Maj+Tab, bouton Steam) | sous `gamescope -e`, l'overlay prend le focus : Wine signale au jeu qu'il passe en arrière-plan, le jeu met son audio ou ses manettes en veille et la reprise rate. Trace : le jeu réinitialise ses sorties audio (`mmdevapi` dans `PROTON_LOG`) à chaque retour de l'overlay. Le gel de `steam-tv` n'y est pour rien | option du jeu « son en arrière-plan » (ou équivalent) réglée pour que le son continue : validé sur 007 le 2026-11-19. Sans option dans le jeu (Chaosbane ; un clic de souris rend la manette) : `"UseTakeFocus"="N"` sous `[Software\\Wine\\X11 Driver]` de `compatdata/<appid>/pfx/user.reg`, jeu fermé. Wine réactive alors la fenêtre dès le retour du focus, sans attendre `WM_TAKE_FOCUS` que gamescope n'envoie pas : validé le 2026-11-19. `RADV_DEBUG=nocompute` (ProtonDB) : sans effet |
| Retour au shell de tty3 après une mise à jour | Steam s'est arrêté au lieu de se relancer, gamescope avec lui | `steam-tv` |

> [!TIP]
> Montées de version : avec `UPDATE_JOURNAL=1`, `make update-all` note les
> versions de Steam et de gamescope (sans les mettre à jour) ; `/changelogs`
> dans Claude Code résume ce qui peut toucher steam-tv
> ([exploitation](../docs/exploitation.md#suivi-des-versions)).

> [!NOTE]
> Après une montée de version de gamescope, si la luminosité ne répond plus,
> revérifier le nom de la propriété :
> `DISPLAY=<DISPLAY du process steam> xprop -root | grep -i sdr`.
