"""Page d'administration du serveur Minecraft : mode de jeu, téléportation, nuit.

Aucune authentification, comme le jeu lui-même : c'est le filtre LAN de Traefik
(minecraft-server-lan-only@file) qui la protège. Elle n'offre donc que trois
actions sur des joueurs connectés, jamais de commande libre.
"""
import re
import socket
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PROPRIETES = Path("/minecraft/server.properties")  # monté en lecture seule
JEU = ("minecraft", 25575)

SANTE = "/_sante"
ETAT = "/_etat"  # partie rafraîchie de la page ; ignorée par scripts/veille.py
# Même chemin que sur la page de veille (traefik/veille/serveur.py) : la carte
# du dashboard sonde l'une ou l'autre selon que le serveur dort ou non.
SONDE = "/_veille/sonde.svg"
SONDE_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'

JOUEUR_RE = re.compile(r"[A-Za-z0-9_]{1,16}")
# Dans l'ordre des numéros du jeu (playerGameType).
MODES = {"survival": "Survie", "creative": "Créatif", "adventure": "Aventure", "spectator": "Spectateur"}
CREPUSCULE = 12000  # sur 24000 : à partir de là on peut passer la nuit

MESSAGES = {
    "nuit": "La nuit est passée.",
    "mode": "Mode de jeu changé.",
    "tp": "Joueur téléporté.",
    "jour": "Il fait déjà jour.",
    "parti": "Ce joueur n'est plus connecté.",
    "jeu": "Le serveur de jeu ne répond pas. Réessaie dans quelques secondes.",
}


class Rcon:
    """Une seule connexion gardée ouverte : le jeu écrit deux lignes dans son
    journal à chaque nouvelle connexion."""

    def __init__(self):
        self.prise = None

    def _lire(self, taille):
        donnees = b""
        while len(donnees) < taille:
            morceau = self.prise.recv(taille - len(donnees))
            if not morceau:
                raise ConnectionError("connexion RCON fermée")
            donnees += morceau
        return donnees

    def _echanger(self, genre, texte):
        # Longueur, identifiant, type (3 = mot de passe, 2 = commande), texte, deux zéros.
        corps = struct.pack("<ii", 1, genre) + texte.encode() + b"\0\0"
        self.prise.sendall(struct.pack("<i", len(corps)) + corps)
        taille, = struct.unpack("<i", self._lire(4))
        reponse = self._lire(taille)
        identifiant, _ = struct.unpack("<ii", reponse[:8])
        if identifiant == -1:
            raise ConnectionError("mot de passe RCON refusé")
        return reponse[8:-2].decode(errors="replace")

    def _connecter(self):
        # Relu à chaque connexion : l'image en tire un nouveau à chaque démarrage.
        mot_de_passe = next(ligne.split("=", 1)[1] for ligne in PROPRIETES.read_text().splitlines()
                            if ligne.startswith("rcon.password="))
        self.prise = socket.create_connection(JEU, timeout=5)
        self._echanger(3, mot_de_passe)

    def executer(self, commande):
        try:
            if self.prise is None:
                self._connecter()
            return self._echanger(2, commande)
        except (OSError, StopIteration, struct.error) as e:
            if self.prise is not None:
                self.prise.close()
                self.prise = None
            raise ConnectionError(str(e)) from e


rcon = Rcon()
verrou = threading.Lock()  # tient toute une lecture ou toute une action


def nombre_final(reponse):
    trouve = re.search(r"(\d+)(?: tick\(s\))?\s*$", reponse)
    return int(trouve.group(1)) if trouve else None


def lire_joueurs():
    try:
        reponse = rcon.executer("list")
    except ConnectionError:
        # Le jeu a redémarré depuis la dernière fois : une seconde chance. Pas
        # ailleurs, une action rejouée pourrait compter double.
        reponse = rcon.executer("list")
    noms = (nom.strip() for nom in reponse.partition(":")[2].split(","))
    return [nom for nom in noms if JOUEUR_RE.fullmatch(nom)]


def fait_nuit():
    return (nombre_final(rcon.executer("time query day")) or 0) >= CREPUSCULE


def lire_monde():
    """(joueurs, nuit) avec joueurs = {nom: mode}."""
    with verrou:
        joueurs = {}
        for nom in lire_joueurs():
            numero = nombre_final(rcon.executer(f"data get entity {nom} playerGameType"))
            joueurs[nom] = list(MODES)[numero] if numero in range(len(MODES)) else None
        return joueurs, fait_nuit()


def passer_la_nuit():
    with verrou:
        lire_joueurs()
        if not fait_nuit():
            return "jour"
        # Comme un sommeil : réveil au matin suivant (le compte des jours est
        # gardé) et beau temps.
        rcon.executer("time set wake_up_from_sleep")
        rcon.executer("weather clear")
        return "nuit"


def agir_sur_joueurs(code, commande, *noms):
    with verrou:
        if not set(noms) <= set(lire_joueurs()):
            return "parti"
        # « No player was found », « No entity was found » : parti entre-temps.
        return "parti" if rcon.executer(commande).startswith("No ") else code


# --- HTML

def bloc_joueur(nom, mode, autres):
    boutons = "".join(
        f'<button name="mode" value="{cle}" aria-pressed="{str(cle == mode).lower()}">{libelle}</button>'
        for cle, libelle in MODES.items())
    html = f"""<section aria-labelledby="j-{nom}"><h2 id="j-{nom}">{nom}</h2>
<form method="post" action="/mode"><input type="hidden" name="joueur" value="{nom}">
<fieldset><legend>Mode de jeu</legend>{boutons}</fieldset></form>"""
    if autres:
        choix = "".join(f"<option>{autre}</option>" for autre in autres)
        html += f"""<form method="post" action="/tp"><input type="hidden" name="joueur" value="{nom}">
<label for="v-{nom}">Téléporter vers</label>
<div class="ligne"><select id="v-{nom}" name="vers">{choix}</select><button>Téléporter</button></div></form>"""
    return html + "</section>"


def bloc_etat():
    try:
        joueurs, nuit = lire_monde()
    except ConnectionError:
        return "<p>Le serveur de jeu démarre ou ne répond pas. La page se met à jour toute seule.</p>"
    if nuit:
        ciel = '<form method="post" action="/nuit"><p>Il fait nuit.</p><button>Passer la nuit</button></form>'
    else:
        ciel = "<p>Il fait jour.</p>"
    if not joueurs:
        return ciel + "<p>Personne n'est connecté.</p>"
    return ciel + "".join(bloc_joueur(nom, mode, [a for a in joueurs if a != nom])
                          for nom, mode in joueurs.items())


HTML = """<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Minecraft</title>
<style>
:root {{ color-scheme: light dark; --fond: #f4f4f5; --texte: #18181b; --carte: #fff; --trait: #767676; --vert: #2f6f3a; }}
@media (prefers-color-scheme: dark) {{ :root {{ --fond: #18181b; --texte: #f4f4f5; --carte: #27272a; --trait: #8e8e96; }} }}
body {{ margin: 0; font-family: system-ui, sans-serif; line-height: 1.5; background: var(--fond); color: var(--texte); }}
main {{ box-sizing: border-box; width: min(34rem, 100%); margin: 0 auto; padding: 1.5rem 1rem; }}
h1 {{ font-size: 1.6rem; margin: 0 0 1rem; }}
h2 {{ font-size: 1.2rem; margin: 0 0 .75rem; overflow-wrap: anywhere; }}
section, #etat > form {{ background: var(--carte); border-radius: 12px; padding: 1rem; margin-block-end: 1rem; }}
#etat > form p {{ margin: 0 0 .5rem; }}
fieldset {{ border: 0; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: .5rem; }}
legend, label {{ display: block; padding: 0; margin-block-end: .35rem; }}
section form + form {{ margin-block-start: 1.25rem; }}
.ligne {{ display: flex; gap: .5rem; }}
select {{ flex: 1; min-width: 0; }}
button, select {{ font: inherit; font-size: max(1rem, 1em); min-height: 48px; padding: 0 1rem; box-sizing: border-box;
  border: 1px solid var(--trait); border-radius: 8px; background: var(--carte); color: var(--texte); }}
button {{ cursor: pointer; }}
button[aria-pressed="true"], #etat > form button {{ background: var(--vert); border-color: var(--vert); color: #fff; }}
button[aria-pressed="true"]::before {{ content: "✓ "; }}
:focus-visible {{ outline: 3px solid var(--texte); outline-offset: 2px; }}
[role="status"]:not(:empty) {{ border-inline-start: 4px solid var(--vert); padding: .5rem .75rem; margin: 0 0 1rem;
  background: var(--carte); }}
</style>
</head>
<body><main><h1>Minecraft</h1><p role="status">{message}</p><div id="etat">{etat}</div></main>
<script>
// Suit les arrivées et les départs. Rien n'est remplacé tant qu'un champ ou un
// bouton de la zone a le focus : un choix en cours serait perdu.
(function () {{
  var zone = document.getElementById('etat');
  var dernier = null;
  setInterval(function () {{
    if (document.hidden) {{ return; }}
    fetch('{chemin_etat}', {{ cache: 'no-store', signal: AbortSignal.timeout(10000) }})
      .then(function (r) {{ return r.ok ? r.text() : Promise.reject(r.status); }})
      .then(function (html) {{
        if (html === dernier || zone.contains(document.activeElement)) {{ return; }}
        zone.innerHTML = dernier = html;
      }})
      .catch(function () {{ /* réessayé au tour suivant */ }});
  }}, 5000);
}})();
</script>
</body>
</html>
"""


class Page(BaseHTTPRequestHandler):
    timeout = 10

    def repondre(self, code, corps="", mime="text/html; charset=utf-8", **entetes):
        octets = corps.encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(octets)))
        self.send_header("Cache-Control", "no-store")
        for cle, valeur in entetes.items():
            self.send_header(cle, valeur)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(octets)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == SANTE:
            self.repondre(200, "ok")
        elif url.path == SONDE:
            self.repondre(200, SONDE_SVG, mime="image/svg+xml")
        elif url.path == ETAT:
            self.repondre(200, bloc_etat())
        elif url.path == "/":
            code = parse_qs(url.query).get("m", [""])[0]
            self.repondre(200, HTML.format(message=MESSAGES.get(code, ""), etat=bloc_etat(), chemin_etat=ETAT))
        else:
            self.repondre(404, "Page inconnue.")

    do_HEAD = do_GET

    def do_POST(self):
        # Un autre site ouvert sur le même navigateur ne doit pas pouvoir agir.
        # Pas `Origin` : la politique no-referrer de Traefik le met à « null ».
        if self.headers.get("Sec-Fetch-Site") != "same-origin":
            self.repondre(403, "Requête refusée : passe par les boutons de la page.")
            return
        try:
            taille = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            taille = -1
        if not 0 <= taille <= 1000:
            self.repondre(400, "Requête invalide.")
            return
        champs = {cle: valeurs[0] for cle, valeurs in
                  parse_qs(self.rfile.read(taille).decode(errors="replace")).items()}
        try:
            code = self.agir(champs)
        except ConnectionError as e:
            print(f"jeu injoignable : {e}", flush=True)
            code = "jeu"
        if code is None:
            self.repondre(400, "Requête invalide.")
        else:
            self.repondre(303, Location=f"/?m={code}")

    def agir(self, champs):
        """Code du message à afficher, None si la requête est invalide."""
        joueur, vers, mode = (champs.get(cle, "") for cle in ("joueur", "vers", "mode"))
        if self.path == "/nuit":
            return passer_la_nuit()
        if not JOUEUR_RE.fullmatch(joueur):
            return None
        if self.path == "/mode" and mode in MODES:
            return agir_sur_joueurs("mode", f"gamemode {mode} {joueur}", joueur)
        if self.path == "/tp" and JOUEUR_RE.fullmatch(vers) and vers != joueur:
            return agir_sur_joueurs("tp", f"tp {joueur} {vers}", joueur, vers)
        return None

    def log_message(self, *args):
        pass  # l'access log de Traefik suffit


class Serveur(ThreadingHTTPServer):
    daemon_threads = True


if __name__ == "__main__":
    Serveur(("0.0.0.0", 8080), Page).serve_forever()
