#!/usr/bin/env python3
"""Mise en veille des services à usage ponctuel (docs/exploitation.md, « Mise en veille »).

Un service sans requête depuis `delai` est arrêté ; le conteneur `veille`
(traefik/veille/) répond alors à sa place et propose de le réveiller. Il n'a
aucun accès à Docker : il dépose un fichier dans demandes/, et c'est ce script,
sur l'hôte, qui démarre le service. Rien d'autre que SERVICES n'est démarrable.

    veille.py tick                 endort les services inactifs (cron, 5 min)
    veille.py demandes             traite les réveils demandés (systemd, cron en filet)
    veille.py endormir <service>   endort tout de suite (refuse s'il est occupé)
    veille.py reveiller <service>  réveille si besoin, et repart pour un délai complet
    veille.py en-veille <service>  code 0 s'il est en veille
    veille.py oublier <stack>      efface l'état (make up / make down)
    veille.py statut

État sous ${DATA_ROOT}/.veille/ : etat/<service> contient veille, reveil ou
echec. Pas de fichier = pas en veille : un service arrêté sans ce fichier l'a
été exprès (make down) ou est en panne, et ne se réveille pas d'un clic.
"""
import fcntl
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

REPO_ROOT = Path(__file__).resolve().parent.parent


class Service(NamedTuple):
    delai: int = 3600  # secondes sans requête avant l'arrêt
    # Commande (depuis la racine du dépôt) dont le code 0 veut dire « rien en
    # cours ». Indispensable à un service qui travaille sans requête web.
    libre: tuple = ()
    # `restart: "no"` : arrêté sans état après un redémarrage de la machine, il
    # redevient réveillable au lieu de passer pour arrêté exprès.
    a_la_demande: bool = False


# Clé = projet compose = routeur Traefik = sous-domaine. Pour en ajouter un :
# une ligne ici, et son Host() dans traefik/docker-compose.yml, sur le routeur
# `veille` s'il est public, sur un routeur `veille-<service>` à lui s'il est
# LAN-only (scripts/tests/test_veille.py vérifie les deux).
SERVICES = {
    "komga": Service(),
    "ernest": Service(libre=("scripts/ernest-update.sh", "libre")),
    # Le jeu ne passe pas par Traefik : ce sont les joueurs connectés qui comptent.
    "minecraft-server": Service(delai=1800, libre=("scripts/minecraft-libre.sh",), a_la_demande=True),
}

VEILLE, REVEIL, ECHEC = "veille", "reveil", "echec"
# Sondes (clearr, healthchecks, dashboard) et rafraîchissement automatique de la
# page Minecraft : pas une utilisation, un onglet oublié n'empêche pas la veille.
CHEMINS_IGNORES = ("/actuator/health", "/health", "/_veille/sonde.svg", "/_etat")
ATTENTE_REVEIL = 180


def data_root():
    if os.environ.get("VEILLE_DATA_ROOT"):  # tests
        return Path(os.environ["VEILLE_DATA_ROOT"])
    for line in (REPO_ROOT / ".env.shared").read_text().splitlines():
        if line.startswith("DATA_ROOT="):
            return Path(line.split("=", 1)[1].strip())
    sys.exit("veille.py : DATA_ROOT absent de .env.shared")


def dossier(nom):
    d = data_root() / ".veille" / nom
    d.mkdir(parents=True, exist_ok=True)
    return d


def log(message):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}", flush=True)


# --- état

def lire_etat(nom):
    try:
        return (dossier("etat") / nom).read_text().strip() or VEILLE
    except FileNotFoundError:
        return None


def ecrire_etat(nom, etat):
    cible = dossier("etat") / nom
    if etat is None:
        cible.unlink(missing_ok=True)
        return
    # Remplacement atomique : le conteneur `veille` lit ce dossier en continu.
    tmp = cible.with_name(f".{nom}.tmp")
    tmp.write_text(etat + "\n")
    tmp.replace(cible)


def verrou():
    """Un arrêt et un réveil ne se croisent jamais. Libéré à la fin du processus."""
    f = open(dossier(".") / "verrou", "w")
    fcntl.flock(f, fcntl.LOCK_EX)
    return f


# --- Docker

def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=True).stdout


def conteneurs(nom):
    ids = docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={nom}",
                 "--filter", "label=com.docker.compose.oneoff=False").split()
    return json.loads(docker("inspect", *ids)) if ids else []


def en_marche(liste):
    return any(c["State"]["Running"] for c in liste)


def compose(nom, action):
    # `-p` sans fichier : compose relit projet et depends_on sur les labels des
    # conteneurs existants. Il ne recrée donc rien, et n'a pas besoin des .env :
    # la règle « toujours passer par make » vise les commandes qui les lisent.
    subprocess.run(["docker", "compose", "-p", nom, action], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)


def tout_pret(liste):
    return bool(liste) and all(
        c["State"]["Running"] and c["State"].get("Health", {}).get("Status", "healthy") == "healthy"
        for c in liste)


# --- activité

def instant(iso):
    # Docker et Traefik écrivent des nanosecondes : la seconde suffit.
    return datetime.fromisoformat(iso[:19]).replace(tzinfo=timezone.utc).timestamp()


def derniere_requete(nom, depuis):
    """Fin de la dernière requête aboutie vers le service, 0 si aucune. Les
    réponses >= 400 ne comptent pas : ce sont surtout des robots."""
    journal = data_root() / ".traefik" / "log" / "access.log"
    motif, dernier = f'"RouterName":"{nom}@docker"', 0
    # .1 : la rotation (copytruncate, 4 h 30) vide le journal courant.
    for chemin in (journal, journal.with_name("access.log.1")):
        try:
            if chemin.stat().st_mtime < depuis:
                continue
            lignes = open(chemin, errors="replace")
        except FileNotFoundError:
            continue
        with lignes:
            for ligne in lignes:
                if motif not in ligne:
                    continue
                try:
                    r = json.loads(ligne)
                    fin = instant(r["StartUTC"]) + r.get("Duration", 0) / 1e9
                except (ValueError, KeyError):
                    continue
                if (r.get("DownstreamStatus") or 0) >= 400:
                    continue
                if (r.get("RequestPath") or "").split("?")[0] in CHEMINS_IGNORES:
                    continue
                dernier = max(dernier, fin)
    return dernier


def derniere_activite(nom, liste, maintenant):
    # Le plus ancien : le worker d'Ernest se relance seul toutes les heures, et
    # compter ce redémarrage comme une activité empêcherait toute veille.
    demarrage = min(instant(c["State"]["StartedAt"]) for c in liste if c["State"]["Running"])
    try:
        demande = (dossier("activite") / nom).stat().st_mtime
    except FileNotFoundError:
        demande = 0
    return max(demarrage, demande, derniere_requete(nom, maintenant - SERVICES[nom].delai))


def est_libre(nom, detail=False):
    commande = SERVICES[nom].libre
    stderr = None if detail else subprocess.DEVNULL
    return not commande or subprocess.run(commande, cwd=REPO_ROOT, stderr=stderr).returncode == 0


# --- actions (verrou tenu par l'appelant)

def endormir(nom):
    # État posé avant l'arrêt : la page de veille peut répondre dès que le
    # routeur du service disparaît (Ernest met jusqu'à 6 min à finir un tour).
    ecrire_etat(nom, VEILLE)
    try:
        compose(nom, "stop")
    except subprocess.CalledProcessError as e:
        ecrire_etat(nom, None)
        log(f"{nom} : arrêt en échec — {e.stderr.strip()[-300:]}")
        return False
    log(f"{nom} : mis en veille")
    return True


def reveiller(nom):
    ecrire_etat(nom, REVEIL)
    debut = time.monotonic()
    try:
        compose(nom, "start")
        while not tout_pret(conteneurs(nom)):
            if time.monotonic() - debut > ATTENTE_REVEIL:
                raise TimeoutError(f"pas prêt après {ATTENTE_REVEIL} s")
            time.sleep(1)
    except (subprocess.CalledProcessError, TimeoutError) as e:
        ecrire_etat(nom, ECHEC)
        log(f"{nom} : réveil en échec — {(getattr(e, 'stderr', None) or str(e)).strip()[-300:]}")
        return False
    ecrire_etat(nom, None)
    log(f"{nom} : réveillé en {time.monotonic() - debut:.0f} s")
    return True


def rafraichir_dashboard():
    # Best-effort : le cron repasse dans les 5 min.
    subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "generate-dashboard.py")],
                   stdout=subprocess.DEVNULL)


# --- commandes

def cmd_tick():
    change, ok = False, True
    with verrou():
        for nom, service in SERVICES.items():
            liste, etat = conteneurs(nom), lire_etat(nom)
            if not en_marche(liste):
                if etat and not liste:
                    ecrire_etat(nom, None)  # supprimé par `make down`
                elif etat == REVEIL:
                    ecrire_etat(nom, VEILLE)  # réveil interrompu
                elif liste and not etat and service.a_la_demande:
                    ecrire_etat(nom, VEILLE)
                    change = True
                continue
            if etat:
                ecrire_etat(nom, None)  # relancé autrement (make up, update…)
            # Occupé compte comme une activité : le délai repart en entier à la
            # fin d'une partie ou d'un tour d'Ernest, pas à la dernière requête.
            if not est_libre(nom):
                (dossier("activite") / nom).touch()
                continue
            maintenant = time.time()
            if maintenant - derniere_activite(nom, liste, maintenant) < service.delai:
                continue
            fait = endormir(nom)
            change, ok = change or fait, ok and fait
    if change:
        rafraichir_dashboard()
    return 0 if ok else 1


def cmd_demandes():
    change, ok = False, True
    with verrou():
        # Relu à chaque tour : une demande peut arriver pendant un réveil.
        while fichiers := sorted(dossier("demandes").iterdir()):
            for f in fichiers:
                # Toujours supprimé, même inconnu : l'unité .path se
                # redéclenche tant que le dossier n'est pas vide.
                f.unlink(missing_ok=True)
                if f.name in SERVICES and lire_etat(f.name) in (VEILLE, ECHEC):
                    ok = reveiller(f.name) and ok
                    change = True
    if change:
        rafraichir_dashboard()
    return 0 if ok else 1


def cmd_endormir(nom):
    with verrou():
        if not en_marche(conteneurs(nom)):
            print(f"{nom} ne tourne pas")
            return 1
        if not est_libre(nom, detail=True):
            print(f"{nom} est occupé, pas de mise en veille", file=sys.stderr)
            return 1
        ok = endormir(nom)
    rafraichir_dashboard()
    return 0 if ok else 1


def cmd_reveiller(nom):
    with verrou():
        (dossier("activite") / nom).touch()
        # Arrêté sans état = arrêté exprès : on n'y touche pas.
        if lire_etat(nom) is None or en_marche(conteneurs(nom)):
            return 0
        ok = reveiller(nom)
    rafraichir_dashboard()
    return 0 if ok else 1


def cmd_statut():
    maintenant = time.time()
    for nom, service in SERVICES.items():
        liste, etat = conteneurs(nom), lire_etat(nom)
        if en_marche(liste):
            inactif = (maintenant - derniere_activite(nom, liste, maintenant)) / 60
            print(f"{nom:16} en marche, inactif depuis {inactif:.0f} min (veille à {service.delai // 60})")
        else:
            print(f"{nom:16} {etat or 'arrêté (pas en veille)'}")
    return 0


def main(argv):
    simples = {"tick": cmd_tick, "demandes": cmd_demandes, "statut": cmd_statut}
    if len(argv) == 1 and argv[0] in simples:
        return simples[argv[0]]()
    if len(argv) == 2:
        commande, nom = argv
        if commande in ("oublier", "en-veille") and nom not in SERVICES:
            return 0 if commande == "oublier" else 1  # stack sans mise en veille
        if nom not in SERVICES:
            print(f"service inconnu : {nom} (connus : {', '.join(SERVICES)})", file=sys.stderr)
            return 2
        if commande == "oublier":
            ecrire_etat(nom, None)
            return 0
        if commande == "en-veille":
            return 0 if lire_etat(nom) else 1
        if commande == "endormir":
            return cmd_endormir(nom)
        if commande == "reveiller":
            return cmd_reveiller(nom)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
