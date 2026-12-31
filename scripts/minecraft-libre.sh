#!/usr/bin/env bash
# Code 0 si personne ne joue : scripts/veille.py peut endormir le serveur.
# mc-monitor et pas rcon-cli : chaque connexion RCON écrit deux lignes dans le
# journal du jeu, et ce test tourne toutes les 5 min.
set -euo pipefail

JEU=minecraft-server-minecraft-1

# Jeu tombé alors que la page d'administration tourne encore : rien à protéger.
[ "$(docker inspect -f '{{.State.Running}}' "$JEU" 2>/dev/null)" = true ] || exit 0

# Sans réponse (démarrage, blocage), on le considère occupé.
joueurs=$(docker exec "$JEU" mc-monitor status --show-player-count 2>/dev/null) || joueurs="?"
[ "$joueurs" = 0 ] && exit 0
echo "minecraft-server : $joueurs joueur(s) connecté(s)" >&2
exit 1
