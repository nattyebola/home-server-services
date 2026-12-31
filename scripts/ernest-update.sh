#!/usr/bin/env bash
# Étapes propres à Ernest dans `make update STACK=ernest` (voir docs/ernest.md).
# Une mise à jour d'Ernest, c'est du code (le clone HARNESS_DIR), pas une image :
#
#   ernest-update.sh pre    avant le build : aucun tour en cours, puis git pull
#   ernest-update.sh post   php à jour, avant le worker : migrations Doctrine
#   ernest-update.sh libre  code 0 si rien n'est en cours (aussi lu par veille.py)
#
# `pre` échoue plutôt que d'attendre : update-all note Ernest en échec et passe
# aux stacks suivantes, `make update STACK=ernest` se relance plus tard.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PHP=ernest-php-1

harness_dir() {
	sed -n 's/^HARNESS_DIR=//p' "$REPO_ROOT/ernest/.env"
}

# Nombre rendu par `dbal:run-sql` (un tableau d'une cellule).
count() {
	docker exec "$PHP" bin/console dbal:run-sql "$1" | tr -dc '0-9'
}

# Arrêter ou recréer le worker coupe la réponse en cours ; un téléchargement de
# modèle Ollama aussi (requêtes du harness, AGENTS.md « No running turn »).
# Base illisible = occupé : on ne coupe pas ce qu'on ne sait pas vérifier.
libre() {
	local turns pulls
	turns=$(count "SELECT COUNT(*) FROM turn WHERE status IN ('queued', 'running')") || true
	pulls=$(count "SELECT COUNT(*) FROM connector WHERE pending_model IS NOT NULL") || true
	[ "${turns:-1}" = 0 ] && [ "${pulls:-1}" = 0 ] && return
	echo "ernest : ${turns:-?} tour(s) en cours, ${pulls:-?} modèle(s) en téléchargement" >&2
	return 1
}

case "${1:-}" in
libre)
	libre
	;;
pre)
	dir=$(harness_dir)
	[ -d "$dir/.git" ] || { echo "ernest : HARNESS_DIR ($dir) n'est pas un clone git" >&2; exit 1; }
	if [ "$(docker inspect -f '{{.State.Running}}' "$PHP" 2>/dev/null)" = true ]; then
		libre || { echo "ernest : mise à jour reportée" >&2; exit 1; }
	fi
	# --ff-only : un clone qui a divergé (commit local, historique réécrit)
	# est refusé plutôt que fusionné en silence.
	before=$(git -C "$dir" rev-parse --short HEAD)
	git -C "$dir" pull --ff-only -q
	after=$(git -C "$dir" rev-parse --short HEAD)
	echo "ernest : harness $before → $after"
	;;
post)
	docker exec "$PHP" bin/console doctrine:migrations:migrate --no-interaction --allow-no-migration
	;;
*)
	echo "usage: $0 pre|post|libre" >&2
	exit 1
	;;
esac
