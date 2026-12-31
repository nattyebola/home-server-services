"""Tests de scripts/veille.py et de la page traefik/veille/serveur.py.

Stdlib seule, aucun appel à Docker : les fonctions qui le pilotent sont
remplacées. Lancé par `make test`.
"""
import http.client
import importlib.util
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]


def charger(nom, chemin):
    spec = importlib.util.spec_from_file_location(nom, REPO_ROOT / chemin)
    module = importlib.util.module_from_spec(spec)
    sys.modules[nom] = module
    spec.loader.exec_module(module)
    return module


veille = charger("veille", "scripts/veille.py")
serveur = charger("serveur", "traefik/veille/serveur.py")


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.123456789Z")


def conteneur(marche=True, depuis=10 * 3600, sante="healthy"):
    return {"State": {"Running": marche, "StartedAt": iso(time.time() - depuis),
                      "Health": {"Status": sante}}}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.racine = Path(tmp.name)
        self.journal = self.racine / ".traefik" / "log" / "access.log"
        self.journal.parent.mkdir(parents=True)
        self.actions = []
        self.parc = {nom: [conteneur()] for nom in veille.SERVICES}
        for cible, valeur in {
            "conteneurs": lambda nom: self.parc[nom],
            "compose": self.compose,
            "rafraichir_dashboard": lambda: None,
            "est_libre": lambda nom, detail=False: True,
            "log": lambda message: None,
        }.items():
            p = mock.patch.object(veille, cible, valeur)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, VEILLE_DATA_ROOT=tmp.name)
        p.start()
        self.addCleanup(p.stop)

    def compose(self, nom, action):
        self.actions.append((nom, action))
        self.parc[nom] = [conteneur(marche=action == "start", depuis=0)]

    def requete(self, nom, il_y_a, statut=200, chemin="/", duree=0, fichier=None):
        with open(fichier or self.journal, "a") as f:
            f.write(json.dumps({
                "DownstreamStatus": statut, "Duration": int(duree * 1e9), "RequestPath": chemin,
                "RouterName": f"{nom}@docker", "StartUTC": iso(time.time() - il_y_a),
            }, separators=(",", ":")) + "\n")


class Tick(Base):
    def test_endort_les_inactifs(self):
        veille.cmd_tick()
        self.assertEqual(self.actions, [(nom, "stop") for nom in veille.SERVICES])
        self.assertEqual(veille.lire_etat("komga"), "veille")

    def test_requete_recente_garde_eveille(self):
        self.requete("komga", 600)
        veille.cmd_tick()
        self.assertNotIn(("komga", "stop"), self.actions)
        self.assertIn(("ernest", "stop"), self.actions)

    def test_requete_longue_compte_jusqu_a_sa_fin(self):
        self.requete("ernest", 5000, duree=4000)
        veille.cmd_tick()
        self.assertNotIn(("ernest", "stop"), self.actions)

    def test_robots_et_sondes_ne_comptent_pas(self):
        self.requete("komga", 60, statut=404, chemin="/.env")
        self.requete("komga", 60, chemin="/actuator/health")
        self.requete("minecraft-server", 60, chemin="/_etat")
        self.requete("minecraft-server", 60, chemin="/_veille/sonde.svg?t=1")
        veille.cmd_tick()
        self.assertIn(("komga", "stop"), self.actions)
        self.assertIn(("minecraft-server", "stop"), self.actions)

    def test_journal_tourne_a_4h30(self):
        self.requete("komga", 600, fichier=self.journal.with_name("access.log.1"))
        self.journal.touch()
        veille.cmd_tick()
        self.assertNotIn(("komga", "stop"), self.actions)

    def test_demarrage_recent_garde_eveille(self):
        self.parc["komga"] = [conteneur(depuis=60)]
        veille.cmd_tick()
        self.assertNotIn(("komga", "stop"), self.actions)

    def test_worker_relance_toutes_les_heures_n_empeche_pas_la_veille(self):
        self.parc["ernest"] = [conteneur(), conteneur(depuis=60)]
        veille.cmd_tick()
        self.assertIn(("ernest", "stop"), self.actions)

    def test_occupe_jamais_endormi(self):
        with mock.patch.object(veille, "est_libre", lambda nom: nom != "ernest"):
            veille.cmd_tick()
        self.assertIn(("komga", "stop"), self.actions)
        self.assertNotIn(("ernest", "stop"), self.actions)

    def test_delai_repart_a_la_fin_de_l_occupation(self):
        with mock.patch.object(veille, "est_libre", lambda nom: False):
            veille.cmd_tick()
        veille.cmd_tick()
        self.assertEqual(self.actions, [])

    def test_a_la_demande_reveillable_apres_redemarrage_machine(self):
        self.parc = {nom: [conteneur(marche=False)] for nom in veille.SERVICES}
        veille.cmd_tick()
        self.assertEqual(veille.lire_etat("minecraft-server"), "veille")
        self.assertIsNone(veille.lire_etat("komga"))

    def test_a_la_demande_supprime_reste_arrete(self):
        self.parc["minecraft-server"] = []
        veille.cmd_tick()
        self.assertIsNone(veille.lire_etat("minecraft-server"))

    def test_arrete_expres_reste_sans_etat(self):
        self.parc["komga"] = []
        veille.cmd_tick()
        self.assertIsNone(veille.lire_etat("komga"))

    def test_relance_a_la_main_efface_l_etat(self):
        veille.ecrire_etat("komga", "veille")
        self.requete("komga", 60)
        veille.cmd_tick()
        self.assertIsNone(veille.lire_etat("komga"))

    def test_reveil_interrompu_redevient_reveillable(self):
        self.parc["komga"] = [conteneur(marche=False)]
        veille.ecrire_etat("komga", "reveil")
        veille.cmd_tick()
        self.assertEqual(veille.lire_etat("komga"), "veille")


class Demandes(Base):
    def demander(self, nom):
        (veille.dossier("demandes") / nom).touch()

    def test_reveille_et_vide_le_dossier(self):
        self.parc["komga"] = [conteneur(marche=False)]
        veille.ecrire_etat("komga", "veille")
        self.demander("komga")
        self.demander("traefik")  # hors SERVICES
        self.assertEqual(veille.cmd_demandes(), 0)
        self.assertEqual(self.actions, [("komga", "start")])
        self.assertIsNone(veille.lire_etat("komga"))
        self.assertEqual(list(veille.dossier("demandes").iterdir()), [])

    def test_refuse_un_service_arrete_expres(self):
        self.parc["komga"] = []
        self.demander("komga")
        veille.cmd_demandes()
        self.assertEqual(self.actions, [])

    def test_echec_visible_et_reessayable(self):
        veille.ecrire_etat("komga", "veille")
        self.demander("komga")
        with mock.patch.object(veille, "ATTENTE_REVEIL", -1), \
                mock.patch.object(veille, "tout_pret", lambda liste: False):
            self.assertEqual(veille.cmd_demandes(), 1)
        self.assertEqual(veille.lire_etat("komga"), "echec")


class Reveiller(Base):
    def test_deja_eveille_repousse_la_veille(self):
        veille.cmd_reveiller("ernest")
        veille.cmd_tick()
        self.assertNotIn(("ernest", "stop"), self.actions)


class Configuration(unittest.TestCase):
    def test_routeur_de_veille_couvre_chaque_service(self):
        compose = (REPO_ROOT / "traefik" / "docker-compose.yml").read_text()
        regles = re.findall(r"routers\.(veille[\w-]*)\.rule=(.*)\"", compose)
        hotes = [h for _, regle in regles for h in re.findall(r"Host\(`([\w-]+)\.", regle)]
        self.assertEqual(sorted(hotes), sorted(veille.SERVICES))
        # Routeur à part = service LAN-only : il ne se réveille que depuis le LAN.
        for routeur in {nom for nom, _ in regles} - {"veille"}:
            service = routeur.removeprefix("veille-")
            self.assertIn(f"routers.{routeur}.middlewares={service}-lan-only@file,", compose)


class Page(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.etat, self.demandes = Path(tmp.name, "etat"), Path(tmp.name, "demandes")
        self.etat.mkdir()
        self.demandes.mkdir()
        for cible, valeur in (("ETAT", self.etat), ("DEMANDES", self.demandes)):
            p = mock.patch.object(serveur, cible, valeur)
            p.start()
            self.addCleanup(p.stop)
        self.http = serveur.Serveur(("127.0.0.1", 0), serveur.Page)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def appel(self, methode, chemin="/", hote="komga.example.org"):
        c = http.client.HTTPConnection(*self.http.server_address, timeout=5)
        c.request(methode, chemin, headers={"Host": hote})
        r = c.getresponse()
        corps = r.read().decode()
        c.close()
        return r, corps

    def test_visite_ne_reveille_pas(self):
        (self.etat / "komga").write_text("veille\n")
        r, corps = self.appel("GET", "/series/1")
        self.assertEqual(r.status, 503)
        self.assertIn("<button", corps)
        self.assertEqual(list(self.demandes.iterdir()), [])

    def test_bouton_reveille(self):
        (self.etat / "komga").write_text("veille\n")
        r, _ = self.appel("POST", serveur.REVEIL)
        self.assertEqual((r.status, r.headers["Location"]), (303, "/"))
        self.assertEqual([f.name for f in self.demandes.iterdir()], ["komga"])
        self.assertIn("http-equiv=\"refresh\"", self.appel("GET")[1])

    def test_post_ailleurs_ne_reveille_pas(self):
        (self.etat / "komga").write_text("veille\n")
        self.assertEqual(self.appel("POST", "/wp-login.php")[0].status, 503)
        self.assertEqual(list(self.demandes.iterdir()), [])

    def test_arrete_expres_sans_bouton(self):
        self.assertNotIn("<button", self.appel("GET")[1])
        self.appel("POST", serveur.REVEIL)
        self.assertEqual(list(self.demandes.iterdir()), [])

    def test_sonde_du_dashboard(self):
        r, corps = self.appel("GET", serveur.SONDE + "?t=1")
        self.assertEqual((r.status, r.headers["Content-Type"]), (200, "image/svg+xml"))

    def test_hote_forge(self):
        for hote in ("../etat.example.org", "<script>.example.org", ""):
            r, corps = self.appel("POST", serveur.REVEIL, hote)
            self.assertNotIn("<script>.", corps)
        self.assertEqual(list(self.demandes.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
