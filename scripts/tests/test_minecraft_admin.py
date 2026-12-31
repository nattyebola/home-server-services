"""Tests de la page d'administration Minecraft (minecraft-server/admin/serveur.py).

Stdlib seule : un faux serveur RCON répond comme le jeu. Lancé par `make test`.
"""
import http.client
import importlib.util
import socketserver
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

REPO_ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("admin", REPO_ROOT / "minecraft-server/admin/serveur.py")
admin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(admin)


class FauxJeu(socketserver.ThreadingTCPServer):
    """Réponses relevées sur un vrai serveur 26.4.1."""
    allow_reuse_address = daemon_threads = True

    def __init__(self):
        self.joueurs = {"Alice": 0, "Bob": 1}
        self.heure = 18000
        self.commandes, self.connexions = [], 0
        super().__init__(("127.0.0.1", 0), Echange)

    def repondre(self, commande):
        self.commandes.append(commande)
        mots = commande.split()
        if commande == "list":
            return f"There are {len(self.joueurs)} of a max of 20 players online: {', '.join(self.joueurs)}"
        if commande == "time query day":
            return f"Timeline minecraft:day is at {self.heure} tick(s)"
        if mots[:3] == ["data", "get", "entity"]:
            return f"{mots[3]} has the following entity data: {self.joueurs[mots[3]]}"
        return "Set"


class Echange(socketserver.BaseRequestHandler):
    def handle(self):
        self.server.connexions += 1
        while entete := self.request.recv(4):
            corps = self.request.recv(struct.unpack("<i", entete)[0])
            identifiant, genre = struct.unpack("<ii", corps[:8])
            texte = corps[8:-2].decode()
            if genre == 3:
                identifiant, texte = (identifiant if texte == "secret" else -1), ""
            else:
                texte = self.server.repondre(texte)
            reponse = struct.pack("<ii", identifiant, genre) + texte.encode() + b"\0\0"
            self.request.sendall(struct.pack("<i", len(reponse)) + reponse)


class Page(unittest.TestCase):
    def setUp(self):
        self.jeu = self.servir(FauxJeu())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.proprietes = Path(tmp.name, "server.properties")
        self.proprietes.write_text("motd=x\nrcon.password=secret\n")
        rcon = admin.Rcon()
        self.addCleanup(lambda: rcon.prise and rcon.prise.close())
        for cible, valeur in (("JEU", self.jeu.server_address), ("PROPRIETES", self.proprietes), ("rcon", rcon)):
            p = mock.patch.object(admin, cible, valeur)
            p.start()
            self.addCleanup(p.stop)
        self.http = self.servir(admin.Serveur(("127.0.0.1", 0), admin.Page))

    def servir(self, serveur):
        threading.Thread(target=serveur.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(serveur.server_close)
        self.addCleanup(serveur.shutdown)
        return serveur

    def appel(self, methode, chemin="/", champs=None, site="same-origin"):
        c = http.client.HTTPConnection(*self.http.server_address, timeout=5)
        c.request(methode, chemin, urlencode(champs or {}), {"Sec-Fetch-Site": site} if site else {})
        r = c.getresponse()
        corps = r.read().decode()
        c.close()
        return r.status, r.headers["Location"], corps

    def actions(self):
        lectures = ("list", "time query", "data get")
        return [c for c in self.jeu.commandes if not c.startswith(lectures)]

    def test_page_montre_joueurs_et_modes(self):
        corps = self.appel("GET")[2]
        self.assertIn('id="j-Alice"', corps)
        self.assertEqual(corps.count('value="survival" aria-pressed="true"'), 1)
        self.assertEqual(corps.count('value="creative" aria-pressed="true"'), 1)
        self.assertIn("Passer la nuit", corps)
        self.assertEqual(self.actions(), [])

    def test_une_seule_connexion_rcon(self):
        self.appel("GET")
        self.appel("GET", admin.ETAT)
        self.assertEqual(self.jeu.connexions, 1)

    def test_changer_de_mode(self):
        r = self.appel("POST", "/mode", {"joueur": "Bob", "mode": "spectator"})
        self.assertEqual(r[:2], (303, "/?m=mode"))
        self.assertEqual(self.actions(), ["gamemode spectator Bob"])

    def test_teleporter(self):
        self.assertEqual(self.appel("POST", "/tp", {"joueur": "Bob", "vers": "Alice"})[1], "/?m=tp")
        self.assertEqual(self.actions(), ["tp Bob Alice"])

    def test_passer_la_nuit(self):
        self.assertEqual(self.appel("POST", "/nuit")[1], "/?m=nuit")
        self.assertEqual(self.actions(), ["time set wake_up_from_sleep", "weather clear"])

    def test_de_jour_ne_saute_pas_une_journee(self):
        self.jeu.heure = 3000
        self.assertEqual(self.appel("POST", "/nuit")[1], "/?m=jour")
        self.assertEqual(self.actions(), [])
        self.assertNotIn("Passer la nuit", self.appel("GET")[2])

    def test_joueur_parti(self):
        self.assertEqual(self.appel("POST", "/mode", {"joueur": "Zoe", "mode": "creative"})[1], "/?m=parti")
        self.assertEqual(self.appel("POST", "/tp", {"joueur": "Bob", "vers": "Zoe"})[1], "/?m=parti")
        self.assertEqual(self.actions(), [])

    def test_commande_injectee_refusee(self):
        for chemin, champs in (("/mode", {"joueur": "@a", "mode": "creative"}),
                               ("/mode", {"joueur": "Bob\nstop", "mode": "creative"}),
                               ("/mode", {"joueur": "Bob", "mode": "creative @a"}),
                               ("/tp", {"joueur": "Bob", "vers": "0 0 0"}),
                               ("/tp", {"joueur": "Bob", "vers": "Bob"}),
                               ("/stop", {"joueur": "Bob"})):
            self.assertEqual(self.appel("POST", chemin, champs)[0], 400, champs)
        self.assertEqual(self.actions(), [])

    def test_get_et_autre_site_n_agissent_pas(self):
        self.assertEqual(self.appel("GET", "/nuit")[0], 404)
        for site in ("cross-site", "same-site", "none", None):
            self.assertEqual(self.appel("POST", "/nuit", site=site)[0], 403)
        self.assertEqual(self.actions(), [])

    def test_jeu_injoignable(self):
        with mock.patch.object(admin, "JEU", ("127.0.0.1", 1)):
            self.assertIn("ne répond pas", self.appel("GET")[2])
            self.assertEqual(self.appel("POST", "/nuit")[1], "/?m=jeu")

    def test_jeu_redemarre_avec_un_autre_mot_de_passe(self):
        self.appel("GET")
        admin.rcon.prise.shutdown(2)  # connexion morte gardée ouverte
        self.assertIn('id="j-Alice"', self.appel("GET")[2])
        self.proprietes.write_text("rcon.password=perime\n")
        admin.rcon.prise.shutdown(2)
        self.assertIn("ne répond pas", self.appel("GET")[2])

    def test_message_inconnu_jamais_recopie(self):
        self.assertNotIn("<b>x", self.appel("GET", "/?m=%3Cb%3Ex")[2])


if __name__ == "__main__":
    unittest.main()
