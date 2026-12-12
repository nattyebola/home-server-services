import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import {Spinner} from 'resource:///org/gnome/shell/ui/animation.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Slider} from 'resource:///org/gnome/shell/ui/slider.js';

import {GoveeCloud, GoveeError, isCancelled} from './govee.js';

// Appelée par le raccourci clavier (Paramètres → Clavier → raccourci perso) :
// gdbus call --session --dest org.gnome.Shell --object-path /org/gnome/Shell/Extensions/Govee --method org.gnome.Shell.Extensions.Govee.ToggleAll
const DBUS_PATH = '/org/gnome/Shell/Extensions/Govee';
const DBUS_IFACE = `<node>
  <interface name="org.gnome.Shell.Extensions.Govee">
    <method name="ToggleAll"/>
  </interface>
</node>`;

// Effet lancé par l'interrupteur « Mode musique » : 1 Energic, 2 Spectrum,
// 3 Rolling, 4 Rhythm.
const MUSIC_MODE = 2;
// Sensibilité du micro de l'appareil (0 à 100) tant que le curseur du menu
// n'a jamais été touché ; ensuite, la valeur retenue dans CONFIG_FILE.
const DEFAULT_SENSITIVITY = 80;
// Couleur remise en quittant le mode musique si celle d'avant est inconnue
// (l'appareil jouait une scène : l'API ne la nomme pas).
const FALLBACK_COLOR = {kelvin: 4000};
// Molette ou clavier sur un curseur : un cran par événement, la commande ne
// part qu'après ce délai sans nouveau cran (quota de l'API, ~1 s/commande).
const SLIDER_DELAY_MS = 500;

// Réglages retenus d'une session à l'autre, hors du dossier de l'extension
// (lien symbolique vers le dépôt git).
const CONFIG_FILE = GLib.build_filenamev([GLib.get_user_config_dir(), 'govee-gnome.json']);

function loadConfig() {
    try {
        const [, bytes] = GLib.file_get_contents(CONFIG_FILE);
        return JSON.parse(new TextDecoder().decode(bytes));
    } catch {
        return {}; // absent ou illisible : valeurs par défaut
    }
}

function saveConfig(config) {
    try {
        GLib.file_set_contents(CONFIG_FILE, JSON.stringify(config));
    } catch (e) {
        logError(e, 'govee: sauvegarde des réglages');
    }
}

// PopupSwitchMenuItem ferme le menu à chaque bascule (sauf à la touche Espace) :
// on bascule sans remonter jusqu'à PopupBaseMenuItem.activate(), qui émet le
// signal `activate` sur lequel le menu se referme. Échap le ferme toujours.
const StickySwitchMenuItem = GObject.registerClass(
class StickySwitchMenuItem extends PopupMenu.PopupSwitchMenuItem {
    activate(_event) {
        if (this._switch.mapped)
            this.toggle();
    }
});

// En-tête repliable d'un appareil : bouton ampoule (allume/éteint), nom (un
// clic déplie le détail). Le bouton imbriqué dans la ligne suit le modèle de
// BackgroundAppMenuItem de GNOME Shell (bouton fermer + spinner).
const DeviceHeader = GObject.registerClass(
class DeviceHeader extends PopupMenu.PopupSubMenuMenuItem {
    _init(name, iconOn, iconOff, onBulb) {
        super._init(name, false);
        this._iconOn = iconOn;
        this._iconOff = iconOff;

        // Icône et spinner dans le même bouton : il garde sa taille pendant
        // l'attente, rien ne bouge dans la ligne.
        this._bulbIcon = new St.Icon({style_class: 'popup-menu-icon'});
        this._spinner = new Spinner(16, {hideOnStop: true});
        const box = new St.BoxLayout();
        box.add_child(this._bulbIcon);
        box.add_child(this._spinner);

        this._bulb = new St.Button({
            style_class: 'icon-button',
            child: box,
            can_focus: true,
            y_align: Clutter.ActorAlign.CENTER,
            accessible_name: `Allumer ou éteindre ${name}`,
        });
        this._bulb.connect('clicked', () => onBulb());
        this.insert_child_below(this._bulb, this.label);
    }

    // busy : commande partie, réponse de Govee pas encore reçue.
    setBulb({on, busy, enabled}) {
        this._bulbIcon.gicon = on ? this._iconOn : this._iconOff;
        this._bulbIcon.visible = !busy;
        if (busy)
            this._spinner.play();
        else
            this._spinner.stop();
        this._bulb.reactive = enabled && !busy;
    }
});

// Curseur 0-100 % dans une ligne de menu. onCommit(percent) part à la fin
// d'un glisser, ou SLIDER_DELAY_MS après le dernier cran de molette/clavier ;
// onChange() à chaque cran.
class MenuSlider {
    constructor({icon, name, onChange, onCommit}) {
        this._onCommit = onCommit;
        this._dragging = false;
        this._timer = 0;
        this._setting = false;

        this.slider = new Slider(0);
        this.slider.accessible_name = name;
        this.slider.x_expand = true;
        this.slider.connect('drag-begin', () => {
            this._dragging = true;
        });
        this.slider.connect('drag-end', () => {
            this._dragging = false;
            this._schedule(0);
        });
        this.slider.connect('notify::value', () => {
            if (this._setting)
                return;
            onChange?.();
            if (!this._dragging)
                this._schedule(SLIDER_DELAY_MS);
        });

        this.row = new PopupMenu.PopupBaseMenuItem({activate: false});
        this.row.add_child(new St.Icon({icon_name: icon, style_class: 'popup-menu-icon'}));
        this.row.add_child(this.slider);
    }

    // Ignoré pendant un glisser ou un délai en cours : le curseur sauterait
    // sous le doigt vers la valeur de la commande précédente.
    setPercent(percent) {
        if (percent === null || this._dragging || this._timer)
            return;
        this._setting = true;
        try {
            this.slider.value = percent / 100;
        } finally {
            this._setting = false;
        }
    }

    setEnabled(enabled) {
        this.slider.reactive = enabled;
        this.slider.opacity = enabled ? 255 : 128;
    }

    // La valeur est lue au départ de la commande : un délai relancé par un
    // nouveau cran envoie la dernière position.
    _schedule(delay) {
        this.cancel();
        this._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => {
            this._timer = 0;
            this._onCommit(Math.round(this.slider.value * 100));
            return GLib.SOURCE_REMOVE;
        });
    }

    cancel() {
        if (this._timer)
            GLib.source_remove(this._timer);
        this._timer = 0;
    }
}

const GoveeIndicator = GObject.registerClass(
class GoveeIndicator extends PanelMenu.Button {
    _init(extension) {
        super._init(0.0, 'Govee');

        this._iconOff = Gio.icon_new_for_string(`${extension.path}/icons/lightbulb-symbolic.svg`);
        this._iconOn = Gio.icon_new_for_string(`${extension.path}/icons/lightbulb-on-symbolic.svg`);
        this._icon = new St.Icon({gicon: this._iconOff, style_class: 'system-status-icon'});
        this.add_child(this._icon);

        this._api = new GoveeCloud();
        // [{sku, device, name, hasBrightness, hasMusic, on, online, brightness,
        //   color, music, before, header, item, brightnessSlider, musicItem,
        //   sensitivitySlider, clicks, pending}]
        this._devices = [];
        this._config = {musicSensitivity: DEFAULT_SENSITIVITY, ...loadConfig()};
        this._error = null;
        this._loaded = false;
        this._syncing = false;
        this._refreshing = null; // promesse du rafraîchissement en cours
        this._switchingAll = false;
        this._shortcutBusy = false;

        // Interrupteur global, hors de _section : _rebuild() ne le recrée pas.
        this._allItem = new StickySwitchMenuItem('Tout', false);
        this._allItem.connect('toggled', (_item, state) => {
            if (!this._syncing)
                this._switchAll(state);
        });
        this.menu.addMenuItem(this._allItem);
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        this._section = new PopupMenu.PopupMenuSection();
        this.menu.addMenuItem(this._section);
        this._rebuild();

        this.menu.connect('open-state-changed', (_menu, open) => {
            if (open)
                this._refresh();
        });
        this._refresh();
    }

    // Un appel pendant un rafraîchissement attend celui-ci au lieu d'en lancer
    // un second : le raccourci a besoin de l'état à jour avant de basculer.
    _refresh() {
        this._refreshing ??= this._doRefresh().finally(() => {
            this._refreshing = null;
        });
        return this._refreshing;
    }

    // Le menu garde la dernière liste connue pendant la requête, pour ne pas
    // s'ouvrir vide ; il n'est reconstruit que si la liste ou l'erreur change.
    async _doRefresh() {
        try {
            const list = await this._api.devices();
            const ids = devs => devs.map(d => `${d.device}|${d.name}`).sort().join();
            if (!this._loaded || this._error || ids(list) !== ids(this._devices)) {
                this._clearTimers();
                this._devices = list.map(d => ({
                    ...d, on: false, online: true, brightness: null, color: null,
                    music: false, before: null, header: null, item: null, brightnessSlider: null,
                    musicItem: null, sensitivitySlider: null, clicks: 0, pending: 0,
                }))
                    .sort((a, b) => a.name.localeCompare(b.name));
                this._error = null;
                this._loaded = true;
                this._rebuild();
            }
            await Promise.all(this._devices.map(async d => {
                // Un clic pendant la requête rend sa réponse périmée : l'état a
                // été lu AVANT la commande, l'appliquer remettrait l'interrupteur
                // (et l'ampoule) sur l'ancienne position.
                const clicks = d.clicks;
                try {
                    const state = await this._api.state(d);
                    if (d.clicks !== clicks)
                        return;
                    Object.assign(d, state);
                } catch (e) {
                    if (isCancelled(e))
                        throw e;
                    if (d.clicks !== clicks)
                        return;
                    d.online = false;
                    logError(e, `govee: état de ${d.name}`);
                }
                this._sync(d);
            }));
        } catch (e) {
            if (isCancelled(e))
                return;
            if (!(e instanceof GoveeError))
                logError(e, 'govee: rafraîchissement');
            this._error = e.message;
            this._rebuild();
        }
    }

    _rebuild() {
        this._clearTimers();
        this._section.removeAll();

        if (this._error) {
            this._addInfo(this._error);
            if (this._error.startsWith('Clé API'))
                this._addInfo('Lancer set-api-key.sh dans le dossier de l\'extension');
        } else if (this._devices.length === 0) {
            this._addInfo(this._loaded ? 'Aucun appareil sur le compte' : 'Chargement…');
        }

        // Une ligne repliée par appareil : ampoule pleine ou vide et nom. Le
        // sous-menu porte l'on/off, la luminosité, le mode musique. GNOME
        // n'en laisse qu'un ouvert à la fois.
        for (const d of this._devices) {
            d.header = new DeviceHeader(d.name, this._iconOn, this._iconOff, () => {
                this._setSwitch(d.item, !d.on);
                this._toggle(d, !d.on);
            });
            this._section.addMenuItem(d.header);
            d.item = new StickySwitchMenuItem('Allumée', d.on);
            d.item.connect('toggled', (_item, state) => {
                // setToggleState() émet aussi `toggled` (le signal suit
                // notify::state du Switch) : sans ce garde, chaque resynchro
                // depuis l'API renverrait une commande à l'appareil.
                if (!this._syncing)
                    this._toggle(d, state);
            });
            d.header.menu.addMenuItem(d.item);
            if (d.hasBrightness)
                this._addBrightness(d);
            if (d.hasMusic)
                this._addMusic(d);
            this._sync(d);
        }
        this._updateSummary();
    }

    // Chaque cran compte comme un clic : une relecture d'état en cours ne
    // ramène pas le curseur en arrière.
    _addBrightness(d) {
        d.brightnessSlider = new MenuSlider({
            icon: 'display-brightness-symbolic',
            name: `Luminosité de ${d.name}`,
            onChange: () => d.clicks++,
            onCommit: percent => this._setBrightness(d, percent),
        });
        d.header.menu.addMenuItem(d.brightnessSlider.row);
    }

    // Le curseur de sensibilité n'est visible que mode musique actif.
    _addMusic(d) {
        d.musicItem = new StickySwitchMenuItem('Mode musique', false);
        d.musicItem.connect('toggled', (_item, state) => {
            if (!this._syncing)
                this._setMusic(d, state);
        });
        d.header.menu.addMenuItem(d.musicItem);

        d.sensitivitySlider = new MenuSlider({
            icon: 'audio-input-microphone-symbolic',
            name: `Sensibilité du mode musique de ${d.name}`,
            onCommit: percent => this._setSensitivity(d, percent),
        });
        d.header.menu.addMenuItem(d.sensitivitySlider.row);
    }

    _clearTimers() {
        for (const d of this._devices) {
            d.brightnessSlider?.cancel();
            d.sensitivitySlider?.cancel();
        }
    }

    // Majorité des appareils joignables ; une égalité compte comme allumé.
    _majorityOn() {
        const online = this._devices.filter(d => d.online);
        return online.length > 0 && 2 * online.filter(d => d.on).length >= online.length;
    }

    // Ampoule pleine dès qu'au moins un appareil joignable est allumé ;
    // interrupteur global sur l'état majoritaire.
    _updateSummary() {
        const anyOn = this._devices.some(d => d.online && d.on);
        this._icon.gicon = anyOn ? this._iconOn : this._iconOff;
        this._allItem.setSensitive(this._devices.some(d => d.online));
        // Pendant une bascule globale, chaque réponse ferait osciller
        // l'interrupteur global au gré de la majorité intermédiaire.
        if (!this._switchingAll)
            this._setSwitch(this._allItem, this._majorityOn());
    }

    // setToggleState() émet `toggled` : le garde évite de renvoyer une commande.
    _setSwitch(item, on) {
        this._syncing = true;
        try {
            item.setToggleState(on);
        } finally {
            this._syncing = false;
        }
    }

    _addInfo(text) {
        this._section.addMenuItem(new PopupMenu.PopupMenuItem(text, {reactive: false}));
    }

    _sync(d) {
        // Une réponse peut arriver pour un appareil d'une liste déjà remplacée,
        // dont l'item a été détruit par _rebuild().
        if (!d.item || !this._devices.includes(d))
            return;
        this._setSwitch(d.item, d.on);
        d.item.setSensitive(d.online);
        // Insensible = replié, sans flèche : rien à régler hors ligne.
        d.header.setSensitive(d.online);
        this._syncBulb(d);
        d.header.label.text = d.online ? d.name : `${d.name} (hors ligne)`;
        if (d.brightnessSlider) {
            d.brightnessSlider.setPercent(d.brightness);
            d.brightnessSlider.setEnabled(d.online && d.on);
        }
        if (d.musicItem) {
            this._setSwitch(d.musicItem, d.music);
            d.musicItem.setSensitive(d.online && d.on);
            d.sensitivitySlider.setPercent(this._config.musicSensitivity);
            d.sensitivitySlider.setEnabled(d.online && d.on);
            d.sensitivitySlider.row.visible = d.music;
        }
        this._updateSummary();
    }

    // Spinner tant qu'une bascule attend sa réponse. Seul repère disponible :
    // /device/state renvoie la valeur commandée dès la réponse, il ne confirme
    // pas mieux que celle-ci que la lampe a réagi.
    _syncBulb(d) {
        if (!d.header || !this._devices.includes(d))
            return;
        d.header.setBulb({on: d.online && d.on, busy: d.pending > 0, enabled: d.online});
    }

    // Renvoie le message d'erreur, null si la commande est passée.
    async _toggle(d, on, {notify = true} = {}) {
        console.log(`govee: clic ${d.name} (${d.sku}) -> ${on ? 'on' : 'off'}`);
        d.clicks++;
        d.pending++;
        this._syncBulb(d);
        let error = null;
        try {
            await this._api.turn(d, on);
            d.on = on;
        } catch (e) {
            if (isCancelled(e))
                return null;
            logError(e, `govee: bascule de ${d.name}`);
            error = e.message;
            if (notify)
                Main.notifyError(`Govee : ${d.name}`, error);
        } finally {
            d.pending--;
        }
        // En cas d'échec, remet l'interrupteur sur l'état réel.
        this._sync(d);
        return error;
    }

    async _setBrightness(d, percent) {
        console.log(`govee: luminosité ${d.name} -> ${percent} %`);
        d.clicks++;
        try {
            await this._api.brightness(d, percent);
            d.brightness = percent;
        } catch (e) {
            if (isCancelled(e))
                return;
            logError(e, `govee: luminosité de ${d.name}`);
            Main.notifyError(`Govee : ${d.name}`, e.message);
        }
        // En cas d'échec, remet le curseur sur la valeur réelle.
        this._sync(d);
    }

    // L'API ne dit pas si le mode musique est actif : l'interrupteur montre ce
    // que l'extension a fait depuis l'ouverture de session. À l'activation, la
    // configuration est relue (couleur, luminosité) pour y revenir à l'arrêt.
    async _setMusic(d, on) {
        console.log(`govee: clic mode musique ${d.name} -> ${on ? 'on' : 'off'}`);
        d.clicks++;
        try {
            if (on) {
                const {color, brightness} = await this._api.state(d);
                d.before = {color, brightness};
                await this._api.music(d, {mode: MUSIC_MODE, sensitivity: this._config.musicSensitivity});
            } else {
                // La couleur d'abord : c'est elle qui fait sortir du mode musique.
                const {color, brightness} = d.before ?? {};
                await this._api.color(d, color ?? FALLBACK_COLOR);
                if (brightness) {
                    await this._api.brightness(d, brightness);
                    d.brightness = brightness;
                }
                d.before = null;
            }
            d.music = on;
        } catch (e) {
            if (isCancelled(e))
                return;
            logError(e, `govee: mode musique de ${d.name}`);
            Main.notifyError(`Govee : ${d.name}`, e.message);
        }
        this._sync(d);
    }

    // Retenue même si la commande échoue : elle resservira à la prochaine
    // activation du mode musique.
    async _setSensitivity(d, percent) {
        console.log(`govee: sensibilité musique ${d.name} -> ${percent} %`);
        this._config.musicSensitivity = percent;
        saveConfig(this._config);
        if (!d.music)
            return;
        try {
            await this._api.music(d, {mode: MUSIC_MODE, sensitivity: percent});
        } catch (e) {
            if (isCancelled(e))
                return;
            logError(e, `govee: sensibilité de ${d.name}`);
            Main.notifyError(`Govee : ${d.name}`, e.message);
        }
    }

    // Commande envoyée à tous les appareils joignables, même ceux déjà dans
    // l'état voulu : hors menu ouvert, l'état connu peut dater. Une seule
    // notification pour l'ensemble des échecs.
    async _switchAll(on) {
        if (this._switchingAll)
            return;
        this._switchingAll = true;
        const targets = this._devices.filter(d => d.online);
        console.log(`govee: clic tout -> ${on ? 'on' : 'off'} (${targets.length} appareils)`);
        let failed;
        try {
            for (const d of targets)
                this._setSwitch(d.item, on);
            const errors = await Promise.all(targets.map(d => this._toggle(d, on, {notify: false})));
            failed = targets.map((d, i) => errors[i] && `${d.name} : ${errors[i]}`).filter(Boolean);
        } finally {
            this._switchingAll = false;
        }
        this._updateSummary();
        if (failed.length > 0)
            Main.notifyError('Govee', failed.join('\n'));
    }

    // Raccourci clavier : relit l'état (le menu est fermé, il peut dater),
    // puis bascule vers l'inverse de la majorité. Un appui pendant qu'une
    // bascule est en cours est ignoré.
    async toggleAllFromShortcut() {
        if (this._shortcutBusy)
            return;
        this._shortcutBusy = true;
        try {
            await this._refresh();
            if (!this._devices.some(d => d.online)) {
                this._osd(this._iconOff, this._error ?? 'Aucun appareil joignable');
                return;
            }
            const on = !this._majorityOn();
            this._osd(on ? this._iconOn : this._iconOff, on ? 'Tout allumer' : 'Tout éteindre');
            await this._switchAll(on);
        } catch (e) {
            logError(e, 'govee: raccourci');
        } finally {
            this._shortcutBusy = false;
        }
    }

    // Retour visuel du raccourci, menu fermé (même bulle que le volume).
    // API interne de GNOME Shell : un échec ne doit pas empêcher la bascule.
    _osd(icon, label) {
        try {
            Main.osdWindowManager.showAll(icon, label);
        } catch (e) {
            logError(e, 'govee: bulle OSD');
        }
    }

    destroy() {
        this._clearTimers();
        this._api.destroy();
        super.destroy();
    }
});

export default class GoveeExtension extends Extension {
    enable() {
        this._indicator = new GoveeIndicator(this);
        Main.panel.addToStatusArea(this.uuid, this._indicator);

        // Pas de valeur de retour : gdbus rend la main tout de suite, la
        // bascule se poursuit en arrière-plan.
        this._dbus = Gio.DBusExportedObject.wrapJSObject(DBUS_IFACE, {
            ToggleAll: () => {
                this._indicator.toggleAllFromShortcut();
            },
        });
        this._dbus.export(Gio.DBus.session, DBUS_PATH);
    }

    disable() {
        this._dbus?.unexport();
        this._dbus = null;
        this._indicator?.destroy();
        this._indicator = null;
    }
}
