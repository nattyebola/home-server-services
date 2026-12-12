# gnome/ — extension GNOME Shell « Govee »

Un menu dans la barre de GNOME Shell avec un interrupteur « Tout » et une
ligne dépliable par appareil Govee du compte (lampes, bandeaux…) : on/off,
curseur de luminosité, et « Mode musique » pour les appareils qui l'ont.
Comme [`kodi/`](../kodi/), ce n'est pas un service de la stack : c'est un
outil **poste de travail**, installé dans la session de l'utilisateur.

Testée sur GNOME Shell 50 et 51 (Wayland).

## Installation

1. Demander une **clé API** dans l'app Govee Home : Profil → Réglages →
   « Apply for API Key ». Elle arrive par e-mail.
2. L'enregistrer dans le **trousseau GNOME** (jamais sur disque en clair) :
   ```
   gnome/govee@local/set-api-key.sh
   ```
   Saisie masquée dans un terminal, fenêtre `zenity` sinon. La clé passe par
   stdin : ni historique du shell, ni `ps`.
3. Vérifier que l'API répond, hors GNOME Shell :
   ```
   gjs -m gnome/govee@local/tools/check.js
   ```
4. Installer et activer :
   ```
   make gnome-install
   # première installation : se déconnecter / reconnecter (Wayland), puis
   gnome-extensions enable govee@local
   ```

`make gnome-install` crée un **lien symbolique** vers ce dossier : modifier le
code ici suffit, mais GNOME Shell ne recharge une extension qu'à l'ouverture de
session (Wayland) — désactiver/réactiver ne recharge pas les modules JS.

## Choix et limites

- **API cloud, pas l'API LAN.** Govee a une API locale (UDP), mais elle doit
  être activée appareil par appareil (« LAN Control » dans l'app) et
  l'option n'existe pas pour les H6008 et H6199 utilisés ici, même firmware à
  jour. Conséquences : il faut Internet, 1 à 5 s par commande, quota ~10 000
  requêtes/jour (l'extension en fait ~4 par ouverture du menu).
- **Les groupes de l'app sont masqués** (tout SKU finissant par `Group`) :
  l'API accepte leur on/off mais `/device/state` répond « devices not
  exist », l'interrupteur afficherait un état faux. L'interrupteur « Tout »
  fait le même travail.

> [!NOTE]
> Govee a renommé le SKU des groupes `BaseGroup` → `GeneralGroup` (constaté
> le 2026-12-09) : le groupe « Contrôle du groupe de base » est alors apparu
> dans le menu. D'où le filtre par suffixe plutôt que par nom exact.
- **Le menu reste ouvert quand on bascule un interrupteur**
  (`StickySwitchMenuItem`) ; Échap ou un clic à côté le ferme.
- Noms affichés = noms donnés dans l'app Govee.
- **Un sous-menu par appareil** (`PopupSubMenuMenuItem`), replié par
  défaut. L'en-tête porte un **bouton ampoule** (pleine ou vide) qui allume
  ou éteint l'appareil ; un clic sur le nom déplie le détail (interrupteur
  « Allumée », curseurs). GNOME ne garde qu'un sous-menu ouvert à la fois.
  Même montage que le menu « applications en arrière-plan » de GNOME
  (`BackgroundAppMenuItem` : bouton fermer imbriqué dans la ligne).
- **Spinner dans le bouton ampoule** du clic jusqu'à la réponse de Govee
  (1 à 5 s selon la charge du cloud, mesuré le 2026-12-12), y compris depuis
  l'interrupteur « Allumée » et « Tout ». Bouton inactif pendant ce temps.
  C'est le seul repère d'allumage effectif : `/device/state` renvoie la
  valeur commandée dès la réponse, il ne confirme rien de plus.
- **Ampoule pleine dans la barre** dès qu'au moins un appareil joignable est
  allumé, vide sinon. L'état n'est relu qu'à l'ouverture du menu : un appareil
  allumé depuis l'app ou la télécommande ne change l'icône qu'à ce moment-là.
- **Un clic pendant cette relecture l'emporte** : l'état lu avant la commande
  est ignoré (compteur `clicks` par appareil), sinon l'interrupteur et
  l'ampoule revenaient sur l'ancienne position.

## Luminosité et mode musique

Capacités annoncées par l'API (`GET /user/devices`, 2026-12-12) :

| Appareil | Luminosité | Mode musique |
|---|---|---|
| H6199 (bandeau TV) | ✅ | ✅ |
| H6008 (ampoules) | ✅ | ❌ (l'app passe par le micro du téléphone, pas l'API) |

Ces lignes n'apparaissent que si l'appareil annonce la capacité : un nouvel
appareil les reçoit tout seul.

- **Curseur** : une commande à la fin d'un glisser ; à la molette ou au
  clavier, 500 ms après le dernier cran. Grisé quand l'appareil est éteint.
  La luminosité arrive dans la même réponse que l'on/off : pas de requête en
  plus à l'ouverture du menu.
- **Mode musique** : effet Spectrum (constante `MUSIC_MODE` en tête
  d'`extension.js`). L'appareil écoute **avec son propre micro** : il suit
  le son de la pièce, pas celui du PC.
- **Sensibilité** : curseur micro sous « Mode musique », visible seulement
  mode musique actif. Chaque réglage renvoie la commande (1 requête) et
  s'applique en direct. La valeur est retenue d'une session à l'autre dans
  `~/.config/govee-gnome.json` (80 % tant qu'il n'a jamais été touché,
  `DEFAULT_SENSITIVITY`).
- **À l'arrêt, retour à la configuration d'avant** : à l'activation,
  l'extension relit la couleur (ou température) et la luminosité, puis les
  remet à l'arrêt. 2 requêtes à l'activation (état + commande), 2 à l'arrêt
  (couleur + luminosité).

> [!WARNING]
> L'API ne dit **jamais** si le mode musique est actif (`musicMode` vaut
> toujours `""` dans `/device/state`). L'interrupteur montre ce que
> l'extension a fait depuis l'ouverture de session : après une reconnexion,
> ou un mode musique lancé depuis l'app, il est sur « off » alors que le
> bandeau danse. Pour en sortir : l'activer puis le couper (la couleur
> relue est alors celle d'avant le mode musique, l'API la garde).

> [!NOTE]
> L'API ne nomme pas non plus la scène en cours. Un appareil qui jouait une
> scène (ou DreamView) revient à sa dernière couleur fixe, pas à la scène ;
> sans couleur connue, à 4000 K (`FALLBACK_COLOR`).

## Interrupteur global et raccourci clavier

En tête du menu, **« Tout »** allume ou éteint tous les appareils joignables
d'un coup. Sa position suit la **majorité** des appareils joignables ; une
égalité compte comme allumé (un appui éteint alors tout). La commande part
vers chaque appareil, même ceux déjà dans l'état voulu, en parallèle.

Le même basculement est exposé en **D-Bus**, pour un raccourci clavier ou une
touche de télécommande :

```
gdbus call --session --dest org.gnome.Shell \
  --object-path /org/gnome/Shell/Extensions/Govee \
  --method org.gnome.Shell.Extensions.Govee.ToggleAll
```

À poser dans Paramètres → Clavier → Raccourcis personnalisés (commande sur une
seule ligne, sans les `\`). Le raccourci relit d'abord l'état des appareils
(le menu est fermé, l'état connu peut dater), bascule vers l'inverse de la
majorité et l'annonce par une bulle à l'écran (comme le volume) : ~2 s au
total, 1 + 2×N requêtes. Un appui pendant une bascule en cours est ignoré.

Raccourci posé ici : **Ctrl+Alt+G** (Ctrl+lettre seul volerait la touche à
toutes les applications). Bouton de télécommande : dans input-remapper, la
sortie d'une combinaison est une **macro**, pas `Control_L + Alt_L + g` ;
sortie vide = bouton muet. Pour la touche Menu (`XF86MenuKB`) de la MeLE :

```
modify(Control_L, modify(Alt_L, key(g)))
```

Save **puis Apply** : l'injection reste arrêtée pendant l'édition du preset.

| Situation | Bulle |
|---|---|
| Majorité éteinte | « Tout allumer » |
| Majorité allumée ou égalité | « Tout éteindre » |
| Aucun appareil joignable / clé absente | message d'erreur |

> [!NOTE]
> Toute application de la session peut appeler cette méthode. C'est le même
> niveau d'accès que la clé API dans le trousseau : rien de plus exposé.

Diagnostic : `journalctl --user -f | grep govee:` — une ligne par clic et par
requête API (code HTTP, durée, valeur envoyée). Un clic doit donner exactement une ligne
`POST /device/control` (une par appareil joignable pour « Tout ») ; plusieurs, c'est la boucle `setToggleState` → `toggled`
qui revient (voir plus bas).

## Montée de version de GNOME Shell

`metadata.json` déclare `"shell-version": ["50", "51"]` : à la version
majeure suivante, GNOME Shell **désactive l'extension d'office**
(`gnome-extensions info govee@local` → `État: OUT OF DATE`), l'ampoule
disparaît de la barre, rien d'autre ne casse.

Passage à 51 (2026-12-12) : seule la ligne `shell-version` a changé. Les
internes listés plus bas (`_switch`, `activate()`, `toggled` émis par
`setToggleState()`, `osdWindowManager.showAll()`) sont identiques en 51.

Pour la remettre en service :

1. ajouter la nouvelle version dans `shell-version` ;
2. se reconnecter, ouvrir le menu, basculer un interrupteur en surveillant les
   logs (ci-dessus) ;
3. si ça casse, les deux points fragiles sont dans `extension.js` :
   - **`StickySwitchMenuItem`** surcharge `activate()` et lit `_switch`, des
     internes de `PopupSwitchMenuItem` (`resource:///org/gnome/shell/ui/popupMenu.js`,
     extractible avec `gresource extract /usr/lib/gnome-shell/libshell-*.so
     /org/gnome/shell/ui/popupMenu.js`) : le plus susceptible de changer ;
   - **le garde `_syncing`** existe parce qu'en GNOME 50 et 51 `setToggleState()`
     émet `toggled`. Sans lui, chaque resynchro depuis l'API renvoie une
     commande, et un 429 fait basculer l'appareil en boucle. Si GNOME cesse
     d'émettre ce signal, le garde devient inutile mais inoffensif ;
   - **`Main.osdWindowManager.showAll()`** (bulle du raccourci), interne
     lui aussi : si elle casse, le raccourci bascule quand même, sans bulle,
     avec une erreur `govee: bulle OSD` dans les logs ;
   - **`DeviceHeader`** insère son bouton dans `PopupSubMenuMenuItem` avant
     `label`, et utilise `Spinner` (`resource:///org/gnome/shell/ui/animation.js`) ;
   - **`Slider`** (`resource:///org/gnome/shell/ui/slider.js`) : propriété
     `value` (0 à 1), signaux `notify::value`, `drag-begin`, `drag-end`.
     Le curseur s'en sert tel quel, comme le menu luminosité de GNOME.

`govee.js` ne dépend que de libsoup 3 et libsecret, stables d'une version à
l'autre.
