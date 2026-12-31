"""Page servie à la place d'un service en veille (voir scripts/veille.py).

Traefik route ici un sous-domaine dont le conteneur ne tourne pas (routeur
`veille`, priorité la plus basse). Aucun accès à Docker : un réveil est un
fichier vide déposé dans DEMANDES, que l'hôte traite.

Seul un POST sur REVEIL réveille. La page est publique : une visite, un robot
qui suit les liens ou un aperçu de messagerie (des GET) ne démarrent rien.
"""
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ETAT = Path("/veille/etat")          # monté en lecture seule
DEMANDES = Path("/veille/demandes")
REVEIL = "/_veille/reveil"
SANTE = "/_veille/sante"
# Image chargée par la carte du dashboard : son échec (403 de l'ipAllowList)
# dit au visiteur du WAN qu'un service LAN-only ne lui est pas accessible.
SONDE = "/_veille/sonde.svg"
SONDE_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'
# Le nom finit dans un chemin et dans du HTML : rien d'autre ne passe.
NOM_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")

BOUTON = f"""<form method="post" action="{REVEIL}"><button>Réveiller</button></form>
<script>
// Posé par un vrai clic sur la carte du dashboard (dashboard.js). Le fragment
// n'est jamais envoyé au serveur, et n'est écrit dans aucun lien de la page.
if (location.hash === '#reveil') {{ document.forms[0].submit(); }}
</script>"""

# état -> (titre, texte, suite, en-tête HTML en plus)
VUES = {
    "veille": ("{nom} est en veille",
               "Arrêté faute d'utilisation. Le réveil prend quelques secondes.", BOUTON, ""),
    "echec": ("{nom} n'a pas redémarré",
              "Le dernier réveil a échoué. Détail dans le journal de veille du serveur.", BOUTON, ""),
    # Rechargée jusqu'à ce que Traefik rende la main au service, dès qu'il est prêt.
    "reveil": ("{nom} se réveille", "La page s'ouvrira toute seule.",
               '<progress aria-label="Réveil en cours"></progress>',
               '<meta http-equiv="refresh" content="2">'),
    None: ("{nom} est arrêté", "Il n'est pas en veille : il se relance depuis le serveur.", "", ""),
}

HTML = """<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="robots" content="noindex, nofollow, noarchive">
{tete}
<title>{titre}</title>
<style>
:root {{ color-scheme: light dark; --fond: #f4f4f5; --texte: #18181b; --carte: #fff; --bleu: #1d5fb0; }}
@media (prefers-color-scheme: dark) {{ :root {{ --fond: #18181b; --texte: #f4f4f5; --carte: #27272a; }} }}
body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; font-family: system-ui, sans-serif;
  background: var(--fond); color: var(--texte); }}
main {{ box-sizing: border-box; width: min(26rem, 100% - 2rem); padding: 2rem; border-radius: 12px;
  background: var(--carte); text-align: center; }}
h1 {{ font-size: 1.4rem; margin: 0 0 .75rem; }}
p {{ margin: 0 0 1.5rem; line-height: 1.5; }}
main > :last-child {{ margin-bottom: 0; }}
button {{ font: inherit; font-weight: 600; padding: .7rem 1.4rem; border: 0; border-radius: 8px;
  background: var(--bleu); color: #fff; cursor: pointer; }}
progress {{ width: 100%; accent-color: var(--bleu); }}
</style>
</head>
<body><main><h1>{titre}</h1><p>{texte}</p>{suite}</main></body>
</html>
"""


class Page(BaseHTTPRequestHandler):
    timeout = 10

    def service(self):
        nom = (self.headers.get("Host") or "").split(":")[0].split(".")[0].lower()
        return nom if NOM_RE.fullmatch(nom) else None

    def etat(self, nom):
        try:
            etat = (ETAT / nom).read_text().strip() if nom else None
        except OSError:
            return None
        # Demande déposée, pas encore prise en charge par l'hôte.
        if etat in ("veille", "echec") and (DEMANDES / nom).exists():
            return "reveil"
        return etat if etat in VUES else None

    def page(self):
        nom = self.service()
        titre, texte, suite, tete = VUES[self.etat(nom)]
        titre = titre.format(nom=(nom or "Ce service").replace("-", " ").capitalize())
        self.repondre(503, HTML.format(titre=titre, texte=texte, suite=suite, tete=tete))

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
        if self.path == SANTE:
            self.repondre(200, "ok")
        elif self.path.split("?")[0] == SONDE:
            self.repondre(200, SONDE_SVG, mime="image/svg+xml")
        else:
            self.page()

    do_HEAD = do_GET

    def do_POST(self):
        if self.path != REVEIL:
            self.page()
            return
        nom = self.service()
        if self.etat(nom) in ("veille", "echec"):
            (DEMANDES / nom).touch()
            print(f"réveil demandé : {nom}", flush=True)
        self.repondre(303, Location="/")

    def log_message(self, *args):
        pass  # l'access log de Traefik suffit


class Serveur(ThreadingHTTPServer):
    daemon_threads = True


if __name__ == "__main__":
    Serveur(("0.0.0.0", 8080), Page).serve_forever()
