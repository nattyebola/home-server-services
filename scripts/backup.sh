#!/usr/bin/env bash
# Weekly restic backup: Nextcloud DB + data, .env secrets, and a manifest of
# the exact image digests running at backup time (compose files stay on
# :latest — see CLAUDE.md — so the manifest is what makes a restore
# reproducible instead of pulling whatever :latest resolves to that day).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Message explicite plutôt que l'erreur brute de `source` : ce script est aussi
# lancé par cron, où une ligne « No such file or directory » sans contexte est
# tout ce qu'on retrouverait dans backup.log.
if [ ! -f "$REPO_ROOT/.env.shared" ]; then
	echo "$(basename "$0"): .env.shared introuvable — voir .env.shared.example (étape 2 du README)" >&2
	exit 1
fi
set -a
source "$REPO_ROOT/.env.shared"
set +a
BACKUP_DIR="$REPO_ROOT/sauvegarde"
STAGING_DIR="$BACKUP_DIR/.staging"
export RESTIC_REPOSITORY="$BACKUP_DIR/restic-repo"
# The password must NOT live next to the repository it encrypts: anyone who
# walks off with (or copies) sauvegarde/ would get both, and the repo holds
# every .env of the deployment. Keeping them together made the encryption
# protect against nothing but a lost disk platter.
# Default location outside the checkout and outside the backed-up tree;
# RESTIC_PASSWORD_FILE in the environment still wins, and the legacy path is
# accepted so an existing install keeps working until it is moved.
RESTIC_PASSWORD_FILE="${RESTIC_PASSWORD_FILE:-$HOME/.config/server-restic-password}"
LEGACY_PASSWORD_FILE="$BACKUP_DIR/restic-password"
if [ ! -f "$RESTIC_PASSWORD_FILE" ] && [ -f "$LEGACY_PASSWORD_FILE" ]; then
	echo "note: restic password still at $LEGACY_PASSWORD_FILE (inside the backed-up tree)." >&2
	echo "      move it to $RESTIC_PASSWORD_FILE — keep a copy elsewhere first." >&2
	RESTIC_PASSWORD_FILE="$LEGACY_PASSWORD_FILE"
fi
export RESTIC_PASSWORD_FILE

# Toutes les stacks du Makefile (STACKS) : komga y manquait, son digest
# n'apparaissait donc pas dans le manifeste d'images.
STACKS="traefik jellyfin nextcloud vpn arr seerr komga ernest minecraft-server"

compose_for() {
	local stack="$1"; shift
	local args=(--env-file "$REPO_ROOT/.env.shared")
	[ -f "$REPO_ROOT/$stack/.env" ] && args+=(--env-file "$REPO_ROOT/$stack/.env")
	args+=(-f "$REPO_ROOT/$stack/docker-compose.yml")
	docker compose "${args[@]}" "$@"
}

mkdir -p "$STAGING_DIR"
# Le staging contient le dump Postgres en clair le temps du `restic backup` :
# le rendre inaccessible aux autres comptes de la machine.
chmod 700 "$STAGING_DIR"

if [ ! -f "$RESTIC_PASSWORD_FILE" ]; then
	echo "No restic password file at $RESTIC_PASSWORD_FILE — generating one." >&2
	echo "Keep a copy of it somewhere else (password manager); without it the backup is unreadable." >&2
	mkdir -p "$(dirname "$RESTIC_PASSWORD_FILE")"
	( umask 077; openssl rand -base64 32 > "$RESTIC_PASSWORD_FILE" )
fi

if ! restic snapshots >/dev/null 2>&1; then
	restic init
fi

# Verrou orphelin : un restic tué (SIGKILL, OOM, coupure) laisse le sien, et
# restic ne le lève pas seul. `check` et `forget --prune`, qui veulent le dépôt
# pour eux seuls, échouaient alors chaque dimanche (du 29/11 au 20/12/2026,
# verrou posé le 28/11). Sans `--remove-all`, `unlock` ne retire que les
# verrous périmés (processus absent sur cette machine, ou plus de 30 min) :
# une opération en cours n'est pas touchée.
restic unlock

echo "==> dumping nextcloud DB (consistent, not a raw copy of the bdd data dir)"
# La base réelle de Nextcloud est "nextcloud" (POSTGRES_DB=nextcloud codé en
# dur sur le service app, docker-compose.yml) — pas $POSTGRES_USER. nextcloud/.env
# ne définit que POSTGRES_USER/PASSWORD (le superuser d'amorçage de l'image
# postgres, "postgres"), donc l'ancien fallback "${POSTGRES_DB:-$POSTGRES_USER}"
# dumpait silencieusement la base "postgres" (quasi vide) au lieu de "nextcloud"
# — repéré le 2026-07-24 en testant `make restore` pour de vrai : toutes les
# sauvegardes précédentes avaient un dump DB vide (26 lignes, 0 `COPY`).
# Best-effort (ajouté le 2026-07-30) : sans ce check, `set -e` faisait
# échouer TOUT le script (aucun manifeste d'images, aucun restic backup) si
# `nextcloud` était arrêté au moment du cron hebdo — pas juste sauter le
# dump DB. Le fichier d'un run précédent est supprimé plutôt que laissé tel
# quel : un vieux dump silencieusement re-sauvegardé comme s'il était frais
# serait pire qu'une sauvegarde manquante.
if "$REPO_ROOT/scripts/require-running.sh" nextcloud/bdd; then
	# umask 077 : le dump porte les hachages de mots de passe, les jetons de
	# session et les jetons d'application de Nextcloud. Il était créé en
	# rw-rw-r-- (543 Mo lisibles par tout compte de la machine) et n'était
	# jamais purgé — il restait donc en clair sur le disque système en
	# permanence, là où le dépôt restic, lui, est chiffré.
	# --create : le dump porte son propre CREATE DATABASE, avec son
	# propriétaire. Sans lui, un cluster neuf (perte du disque DATA_ROOT, le
	# scénario visé) n'a pas de base `nextcloud` où importer.
	# Les rôles à part (pg_dumpall --roles-only) : pg_dump n'en sauvegarde
	# aucun, or Nextcloud se connecte avec le rôle `oc_<admin>` que son
	# installeur a créé (dbuser de config.php), propriétaire de la base. Sans
	# ce fichier, une restauration sur cluster neuf échoue sur chaque
	# `OWNER TO`, puis Nextcloud ne peut plus se connecter du tout.
	( umask 077; compose_for nextcloud exec -T bdd \
		sh -c 'pg_dump -U "$POSTGRES_USER" --create "${POSTGRES_DB:-nextcloud}"' \
		>"$STAGING_DIR/nextcloud-db.sql" )
	( umask 077; compose_for nextcloud exec -T bdd \
		sh -c 'pg_dumpall -U "$POSTGRES_USER" --roles-only' \
		>"$STAGING_DIR/nextcloud-roles.sql" )
else
	echo "nextcloud/bdd n'est pas démarré — dump DB ignoré pour cette sauvegarde" >&2
	rm -f "$STAGING_DIR/nextcloud-db.sql" "$STAGING_DIR/nextcloud-roles.sql"
fi

echo "==> dumping ernest DB"
# Même logique que Nextcloud : dump cohérent plutôt que copie à chaud de
# ${DATA_ROOT}/.ernest/postgres (exclu plus bas), best-effort, ancien dump
# supprimé si la base est arrêtée. Base `app`, superuser `app` (compose du
# harness) ; les rôles à part, dont `harness`, celui de l'appli.
# Ernest en veille (cas courant un dimanche à 3 h) : réveillé d'abord, sinon la
# base manquerait à la sauvegarde. Déjà éveillé : repart pour un délai complet,
# il ne s'endort donc pas pendant le dump. Un réveil raté ne bloque pas le
# reste, mais le script finit en échec (veille_ko, en bas).
veille_ko=""
"$REPO_ROOT/scripts/veille.py" reveiller ernest || veille_ko=1
if "$REPO_ROOT/scripts/require-running.sh" ernest/postgres; then
	( umask 077; compose_for ernest exec -T postgres \
		sh -c 'pg_dump -U "$POSTGRES_USER" --create "$POSTGRES_DB"' \
		>"$STAGING_DIR/ernest-db.sql" )
	( umask 077; compose_for ernest exec -T postgres \
		sh -c 'pg_dumpall -U "$POSTGRES_USER" --roles-only' \
		>"$STAGING_DIR/ernest-roles.sql" )
else
	echo "ernest/postgres n'est pas démarré — dump DB ignoré pour cette sauvegarde" >&2
	rm -f "$STAGING_DIR/ernest-db.sql" "$STAGING_DIR/ernest-roles.sql"
fi

echo "==> recording exact image digests currently running"
: >"$STAGING_DIR/image-manifest.txt"
for stack in $STACKS; do
	# -a : un service en veille (scripts/veille.py) compte aussi.
	for cid in $(compose_for "$stack" ps -aq); do
		docker inspect "$cid" --format '{{.Name}} {{.Config.Image}} {{.Image}}' \
			>>"$STAGING_DIR/image-manifest.txt"
	done
done

git -C "$REPO_ROOT" rev-parse HEAD >"$STAGING_DIR/infra-commit.txt"

echo "==> restic backup"
# Deliberately NOT backed up: $DATA_ROOT/library (media, redownloadable via
# arr), $DATA_ROOT/.transmission/data (in-flight/completed downloads, same
# reasoning), $DATA_ROOT/.jellyfin/cache (transcodes/image cache, purely
# regenerated) — huge and disposable, would blow up the restic repo for no
# recovery value.
# Nuance depuis komga/ (2026-09-22) : la bibliothèque BD vit sous
# .transmission/data/completed/bd, donc elle non plus n'est pas sauvegardée, et
# contrairement aux vidéos AUCUN arr ne sait la reconstituer. Ce qui tient lieu
# d'inventaire, c'est la base de Komga ($DATA_ROOT/.komga/config, sauvegardée
# ci-dessous) : elle porte le nom de chaque série et de chaque tome, donc de
# quoi savoir quoi re-télécharger. Ne pas l'en retirer en croyant n'y perdre
# que des vignettes.
# The per-stack .env files are collected by looping over $STACKS instead of
# being listed by hand: jellyfin/.env was created on 2026-08-05 and never added
# to the old hardcoded list, so the admin credentials `make provision` needs to
# bootstrap the Jellyfin API key and Seerr's owner account existed NOWHERE but
# on this disk — gitignored, and unbacked-up. The loop makes the next .env
# covered by construction. Missing files are skipped so a stack without one
# (seerr) doesn't abort the backup.
env_files=("$REPO_ROOT/.env.shared")
for stack in $STACKS; do
	[ -f "$REPO_ROOT/$stack/.env" ] && env_files+=("$REPO_ROOT/$stack/.env")
done
# Same category as the .env files: gitignored because it names the trackers this
# deployment uses, but needed to rebuild Prowlarr from scratch (see
# arr/profiles/prowlarr-indexers.json.example). The secrets it points at live in
# arr/.env, already above.
[ -f "$REPO_ROOT/arr/profiles/prowlarr-indexers.json" ] &&
	env_files+=("$REPO_ROOT/arr/profiles/prowlarr-indexers.json")
# Montages propres à la machine (bibliothèques perso, GPU de Jellyfin) :
# gitignorés par décision, seul leur .example est versionné — donc sans cette
# ligne leurs valeurs n'existaient nulle part ailleurs que sur ce disque.
for stack in $STACKS; do
	[ -f "$REPO_ROOT/$stack/docker-compose.override.yml" ] &&
		env_files+=("$REPO_ROOT/$stack/docker-compose.override.yml")
done
# Configuration OpenVPN (clé privée + certificats AirVPN) : gitignorée, et
# sans elle transmission-vpn ne démarre pas. Régénérable depuis le compte
# AirVPN, mais ce n'est pas à découvrir au milieu d'une restauration.
[ -d "$REPO_ROOT/vpn/custom" ] && env_files+=("$REPO_ROOT/vpn/custom")
echo "    gitignored config files included: ${#env_files[@]}"

# Cache et logs à l'intérieur des arborescences sauvegardées ci-dessous — revus
# un par un le 2026-09-24. Critère : rien qui manquerait à une restauration.
# Le gain réel est surtout sur ce qui CHANGE chaque semaine (logs, aperçus) :
# restic déduplique, un fichier figé ne coûte qu'une fois dans le dépôt.
# Ajouter une exclusion ne perturbe pas `restic forget --group-by host`
# (le groupement se fait sur les chemins, pas sur les exclusions).
# Délibérément GARDÉS malgré l'apparence : le code Nextcloud (l'entrypoint
# décide installation/mise à jour d'après version.php, et custom_apps/ porte
# des apps posées à la main), les Backups/ des arr (seule copie cohérente de
# leur base, restic lisant les .db à chaud), corbeille et versions Nextcloud
# (données utilisateur).
excludes=(
	# Aperçus Nextcloud, régénérés à la demande — ~10 Gio avant une purge.
	--exclude "$DATA_ROOT/.nextcloud/nexcloud/data/appdata_*/preview"
	# Log applicatif et journal d'audit Nextcloud (acceptée : l'historique
	# d'audit disparaît avec le disque).
	--exclude "$DATA_ROOT/.nextcloud/nexcloud/data/nextcloud.log*"
	--exclude "$DATA_ROOT/.nextcloud/nexcloud/data/audit.log*"
	# Logs des arr (Servarr, cross-seed) — restent sur le disque.
	--exclude "$DATA_ROOT/.arr/*/config/logs"
	--exclude "$DATA_ROOT/.arr/*/config/logs.db*"
	# Affiches des arr, retéléchargées au rafraîchissement suivant.
	--exclude "$DATA_ROOT/.arr/*/config/MediaCover"
	--exclude "$DATA_ROOT/.transmission/config/transmission-home/transmission.log*"
	# Images téléchargées par Jellyfin (3,2 Gio). Accepté : un rafraîchissement
	# complet des métadonnées après restauration, et perte des images choisies
	# à la main. Les collections/playlists vivent dans data/, sauvegardé.
	--exclude "$DATA_ROOT/.jellyfin/config/metadata"
	# Données vivantes de Postgres d'Ernest : couvertes par ernest-db.sql.
	--exclude "$DATA_ROOT/.ernest/postgres"
	# Jeu et bibliothèques Minecraft, retéléchargés au démarrage par l'image.
	--exclude "$DATA_ROOT/.minecraft/*.jar"
	--exclude "$DATA_ROOT/.minecraft/libraries"
	--exclude "$DATA_ROOT/.minecraft/versions"
	--exclude "$DATA_ROOT/.minecraft/logs"
)

# Minecraft : stack facultative, absente d'une installation qui ne s'en sert
# pas — restic sort en erreur sur un chemin inexistant.
optional_dirs=()
[ -d "$DATA_ROOT/.minecraft" ] && optional_dirs+=("$DATA_ROOT/.minecraft")

# Serveur allumé pendant la sauvegarde : il réécrit ses fichiers de région en
# continu, restic en copierait un à moitié écrit. On enregistre tout, puis on
# suspend les écritures le temps du backup ; le trap les rétablit même si une
# étape échoue. Serveur éteint (cas normal) : rien à faire.
minecraft_rcon() { compose_for minecraft-server exec -T minecraft rcon-cli "$@"; }
if "$REPO_ROOT/scripts/require-running.sh" minecraft-server/minecraft; then
	echo "==> pausing minecraft world saves"
	trap 'minecraft_rcon save-on || true' EXIT
	# Best-effort : un serveur encore en train de démarrer ne répond pas, ce
	# n'est pas une raison pour perdre toute la sauvegarde de la semaine.
	{ minecraft_rcon save-off && minecraft_rcon save-all flush; } ||
		echo "minecraft ne répond pas — monde sauvegardé à chaud" >&2
fi

restic backup \
	"${excludes[@]}" \
	"${env_files[@]}" \
	"$DATA_ROOT/.nextcloud/nexcloud" \
	"$DATA_ROOT/.jellyfin/config" \
	"$DATA_ROOT/.arr" \
	"$DATA_ROOT/.seerr/config" \
	"$DATA_ROOT/.komga/config" \
	"$DATA_ROOT/.transmission/config" \
	"$DATA_ROOT/.ernest" \
	"${optional_dirs[@]}" \
	"$STAGING_DIR" \
	--tag weekly --tag "commit-$(git -C "$REPO_ROOT" rev-parse --short HEAD)"

# Sans attendre la fin du script : `check` et `prune` durent plusieurs minutes.
if [ -n "$(trap -p EXIT)" ]; then
	minecraft_rcon save-on || true
	trap - EXIT
fi

# Le dump n'a plus de raison d'exister une fois dans le dépôt chiffré. Il
# était conservé indéfiniment (543 Mo en clair) entre deux sauvegardes.
rm -f "$STAGING_DIR/nextcloud-db.sql" "$STAGING_DIR/nextcloud-roles.sql" \
	"$STAGING_DIR/ernest-db.sql" "$STAGING_DIR/ernest-roles.sql"

echo "==> checking repository integrity (structure + 5% of data packs read back)"
# 5%/week averages a full --read-data pass roughly every ~5 months without
# adding much I/O to each run — catches silent corruption long before a
# restore would, instead of only discovering it then.
restic check --read-data-subset=5%

echo "==> pruning old snapshots (keep last 8 weekly, ~2 months)"
# --group-by host is NOT cosmetic. restic forget defaults to grouping by
# (host, paths) and applies the policy to each group SEPARATELY, so every time
# the backup path list below changes, a new group is born and the old one stops
# being fed — and therefore stops being pruned, keeping its snapshots forever.
# That already happened here: adding .arr/.jellyfin/.seerr/.transmission/etc
# left a stale 5-path group pinning ~10 GiB (visible in sauvegarde/backup.log).
# Worse than the wasted space: right after such a change the real retention
# drops to a single snapshot while this message still claims 8 weeks of history.
# Grouping by host alone keeps one policy across path-list changes.
restic forget --group-by host --keep-weekly 8 --prune

# Plus de tag git `backup-AAAA-MM-JJ` (retiré le 2026-09-29, tags supprimés) :
# la restauration se fait avec la version COURANTE du dépôt, qui relit les
# données des versions précédentes (exercé sur une VM vierge le même jour),
# alors que revenir à l'infra de la sauvegarde réintroduisait des bugs corrigés
# depuis. Le commit reste noté pour information : infra-commit.txt dans le
# snapshot, et le tag restic `commit-<sha>` ci-dessus.

echo "==> done: $(restic snapshots --latest 1 --compact)"

if [ -n "$veille_ko" ]; then
	echo "ernest n'a pas pu être réveillé : sa base MANQUE à cette sauvegarde" >&2
	exit 1
fi

# Marqueur lu par la carte « Tâches planifiées » du dashboard. Écrit ici, et
# non dans la ligne cron comme les autres tâches, pour valoir aussi pour
# `make backup`. `set -e` : jamais atteint si une étape a échoué. mkdir : sur
# une machine neuve, `make backup` passe avant `make cron-install`.
mkdir -p "$DATA_ROOT/.cron-status"
date +%s >"$DATA_ROOT/.cron-status/backup"
