# traefik-public is declared `external: true` in every stack's compose file so that
# no single `docker compose down` can delete a network the other stacks depend on.
# It must therefore be created once, out-of-band, before any stack is started.
NETWORK := traefik-public
# Réseau à part pour clearr et le proxy RPC Transmission — voir la cible `network`.
RESTRICTED_NETWORK := traefik-restricted
# Réseau à part pour Ernest, avec Traefik seul — voir la cible `network`.
# Sous-réseau FIXE : c'est le TRUSTED_PROXIES d'ernest/.env (même valeur).
ERNEST_NETWORK := traefik-ernest
ERNEST_SUBNET := 172.31.254.0/28
STACKS := traefik jellyfin nextcloud vpn arr seerr komga ernest minecraft-server

# Stacks parcourues par `update-all`. traefik y est EN DERNIER : sa mise à jour
# coupe brièvement le reverse proxy (accepté explicitement le 2026-08-29), donc
# autant que ça arrive une fois, à la fin, et pas au milieu d'une boucle qu'une
# stack suivante pourrait faire échouer. Le dashboard est régénéré après, il
# reflète donc l'état d'après redémarrage.
UPDATE_STACKS := nextcloud vpn jellyfin arr seerr komga ernest minecraft-server traefik

.PHONY: help require-env-shared network up down restart restart-all config logs update rebuild update-all backup restore cron-install dashboard-refresh clearr arr-overrides search-missing stalled-torrents mark-finales kodi-install gnome-install steam-tv-install veille reveil veille-install api-keys provision switch-lan-only-middleware check-isolation test

# `make` sans argument affiche l'aide plutôt que de lancer la première cible
# (c'était `network`, qui ne dit rien de ce que le reste sait faire).
.DEFAULT_GOAL := help

# Aide générée depuis les annotations `##` des cibles elles-mêmes, pas depuis une
# liste séparée : une liste à part diverge dès qu'on ajoute une cible sans y
# penser. Format d'une annotation : `cible: ## <ARGS> — description`, ARGS entre
# chevrons quand la cible en attend.
help: ## — liste les cibles disponibles et leurs arguments
	@echo "usage: make <cible> [ARG=valeur]"
	@echo ""
	@grep -hE '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| sort \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[1m%-28s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "  STACK  : $(STACKS)"
	@echo "  autres : SERVICE=<nom> (rebuild), SNAPSHOT=<id|latest> (restore), KODI_HOME=<chemin> (kodi-install), GNOME_EXT_DIR=<chemin> (gnome-install)"

# Kodi profile of the user running make (a media client, not a stack) — see the
# kodi-install target and kodi/README.md. Overridable for a Kodi running under
# another user or a non-default profile path: make kodi-install KODI_HOME=...
# sudo : en terminal, invite classique ; sans terminal (prompt `!` de Claude Code),
# fenêtre de mot de passe sur l'écran GNOME (scripts/askpass.sh, zenity).
SUDO = $(if $(shell [ -t 0 ] && echo tty),sudo,SUDO_ASKPASS=$(CURDIR)/scripts/askpass.sh sudo -A)
KODI_HOME ?= $(HOME)/.kodi
# same for gnome-install: make gnome-install GNOME_EXT_DIR=...
GNOME_EXT_DIR ?= $(HOME)/.local/share/gnome-shell/extensions

# Vérifie .env.shared AVANT toute recette qui en dépend. En cible à part et pas
# en première ligne de recette : les `$(eval ...)` d'une recette sont expansés
# quand make traite la règle, donc AVANT que sa première commande ne s'exécute —
# le `test -f` qui gardait cron-install était du code mort, et un dépôt
# fraîchement cloné répondait `grep: .env.shared: Aucun fichier ou dossier de ce
# nom` au lieu de dire quoi faire. Trouvé en rejouant l'installation depuis un
# clone neuf le 2026-08-09.
require-env-shared:
	@test -f .env.shared || { \
		echo "" >&2; \
		echo "  .env.shared est absent." >&2; \
		echo "  C'est l'étape 2 de l'installation (voir docs/installation.md) :" >&2; \
		echo "" >&2; \
		echo "      cp .env.shared.example .env.shared" >&2; \
		echo "      \$$EDITOR .env.shared      # PUID/PGID/DOMAIN/DATA_ROOT/LAN_CIDR…" >&2; \
		echo "" >&2; \
		exit 1; }
	@# Placeholders laissés tels quels : c'est le piège documenté dans CLAUDE.md
	@# — Docker crée sinon silencieusement /path/to/your/data en root sur l'hôte
	@# (déjà arrivé le 2026-07-22, nettoyé à la main). Sans ce test, l'erreur
	@# visible était un « mkdir: Permission denied » qui ne dit pas pourquoi.
	@root=$$(grep '^DATA_ROOT=' .env.shared | cut -d= -f2-); \
	dom=$$(grep '^DOMAIN=' .env.shared | cut -d= -f2-); \
	if [ -z "$$root" ] || [ "$$root" = "/path/to/your/data" ]; then \
		echo "" >&2; \
		echo "  DATA_ROOT vaut encore le placeholder de .env.shared.example." >&2; \
		echo "  Mettez-y le chemin réel du disque de données, puis relancez." >&2; \
		echo "" >&2; exit 1; \
	fi; \
	if [ ! -d "$$root" ]; then \
		echo "" >&2; \
		echo "  DATA_ROOT pointe sur $$root, qui n'existe pas." >&2; \
		echo "  Créez-le (et vérifiez qu'il vous appartient) avant de continuer :" >&2; \
		echo "      mkdir -p $$root" >&2; \
		echo "" >&2; exit 1; \
	fi; \
	if [ "$$dom" = "example.com" ]; then \
		echo "" >&2; \
		echo "  DOMAIN vaut encore example.com : la demande de certificat échouera." >&2; \
		echo "" >&2; exit 1; \
	fi

network: ## — crée les réseaux Traefik s'ils manquent (prérequis de tout `up`)
	@docker network inspect $(NETWORK) >/dev/null 2>&1 || docker network create $(NETWORK)
	@# Réseau séparé pour les services que Traefik doit joindre mais qui n'ont
	@# RIEN à voir avec les services exposés au WAN : clearr (suppression de
	@# fichiers, sans authentification) et le proxy RPC Transmission (sans
	@# authentification lui aussi). Sur traefik-public, ils étaient joignables en
	@# direct par jellyfin, seerr et nextcloud-web — les trois seuls services
	@# réellement atteignables depuis Internet — ce qui court-circuitait
	@# entièrement les middlewares LAN-only.
	@docker network inspect $(RESTRICTED_NETWORK) >/dev/null 2>&1 || docker network create $(RESTRICTED_NETWORK)
	@# Ernest croit le X-Forwarded-For de tout ce réseau (throttling de son
	@# login) : il n'y a donc que Traefik et ernest-php dessus, et son
	@# sous-réseau est fixé pour pouvoir l'écrire dans ernest/.env.
	@docker network inspect $(ERNEST_NETWORK) >/dev/null 2>&1 || docker network create --subnet $(ERNEST_SUBNET) $(ERNEST_NETWORK)

# .env.shared is the single source of truth for PUID/PGID/RENDER_GID/DOMAIN/DATA_ROOT,
# used by every stack. docker compose never reads it unless told to, so up/down/config/logs
# always go through this Makefile instead of calling `docker compose` directly in a stack dir.
# docker-compose.override.yml (gitignored, host-specific bind mounts — see
# */docker-compose.override.yml.example) is loaded when present so the base
# compose files stay free of any one deployment's folder layout.
# Ernest : le commit du clone, posé comme version de ses images au build
# (label lu par scripts/image-versions.py pour le skill `changelogs`). Calculé
# par le shell à chaque ligne, pas par une fonction make : make développe toutes
# les lignes d'une recette avant la première, donc avant le `git pull` d'`update`.
compose_env = $(if $(filter ernest,$(STACK)),HARNESS_REVISION=$$(git -C "$$(sed -n 's/^HARNESS_DIR=//p' ernest/.env)" rev-parse --short HEAD 2>/dev/null),)
compose = $(compose_env) docker compose --env-file .env.shared $(if $(wildcard $(STACK)/.env),--env-file $(STACK)/.env,) -f $(STACK)/docker-compose.yml $(if $(wildcard $(STACK)/docker-compose.override.yml),-f $(STACK)/docker-compose.override.yml,)

# Crée les dossiers de données d'une stack avant que Docker ne le fasse en root
# (voir le commentaire de `up` et scripts/ensure-bind-dirs.py). `--profile '*'` :
# sans lui, `config` ignore les services sous `profiles:` — leur dossier
# naissait alors en root (cas de recyclarr, retiré le 2026-10-07).
ensure_data_dirs = root=$$(grep '^DATA_ROOT=' .env.shared | cut -d= -f2-); \
	test -n "$$root" || (echo "DATA_ROOT not set in .env.shared" >&2 && exit 1); \
	if [ "$(STACK)" = "arr" ]; then touch "$$root/.clearr.log"; fi; \
	$(compose) --profile '*' config --format json | python3 scripts/ensure-bind-dirs.py "$$root" "$(CURDIR)"

up: require-env-shared network ## STACK=<nom> — démarre (ou met à jour) les conteneurs de la stack
	@test -n "$(STACK)" || (echo "usage: make up STACK=<$(STACKS)>" >&2 && exit 1)
	@# Dossiers de données créés ICI, par l'utilisateur qui lance make, et pas
	@# par Docker : une source de bind-mount absente, Docker la crée en root:root,
	@# et les services qui tournent en PUID:PGID (quasiment tous) plantent sur
	@# EACCES. Générique (scripts/ensure-bind-dirs.py lit `compose config`) depuis
	@# qu'une installation neuve suivie pas à pas, le 2026-09-29, a montré que
	@# c'était vrai de CHAQUE stack — jellyfin, nextcloud, vpn, arr en plus des
	@# seerr/komga/traefik déjà couverts à la main. Cas particulier de komga :
	@# completed/bd est monté en :ro, Docker ne pourrait même pas le créer.
	@# Les montages de FICHIER sont créés avant (le script ne ferait que des
	@# dossiers) : .clearr.log (arr/docker-compose.yml), dont l'absence faisait
	@# créer un DOSSIER par Docker et crasher clearr sur IsADirectoryError.
	@$(ensure_data_dirs)
	@# Les routeurs arr/transmission référencent `<nom>@file` : sans
	@# traefik/dynamic/lan-only.yml, Traefik ne sait pas résoudre leur middleware
	@# et répond 404. Écrit ici (en mode fermé) plutôt que laissé au premier
	@# `make switch-lan-only-middleware`, pour qu'aucun démarrage ne puisse partir
	@# sans lui — et pour le monter côté traefik dès le premier up.
	@scripts/lan-only-middleware.sh ensure
	$(compose) up -d
	@scripts/veille.py oublier $(STACK)

down: ## STACK=<nom> — arrête et supprime les conteneurs de la stack
	@test -n "$(STACK)" || (echo "usage: make down STACK=<$(STACKS)>" >&2 && exit 1)
	$(compose) down
	@# Arrêt voulu, donc plus « en veille » : ne se réveille plus d'un clic.
	@scripts/veille.py oublier $(STACK)

restart: require-env-shared ## STACK=<nom> — redémarre les conteneurs sans les recréer (remonte les bind-mounts)
	@test -n "$(STACK)" || (echo "usage: make restart STACK=<$(STACKS)>" >&2 && exit 1)
	$(compose) restart

restart-all: ## — `restart` sur chaque stack qui a des conteneurs, même arrêtés (même ordre que update-all, traefik en dernier)
	@# Même garde que update-all : un daemon injoignable ferait tout sauter en succès.
	@docker ps -q >/dev/null || (echo "docker ne répond pas — rien redémarré" >&2 && exit 1)
	@failed=""; \
	for s in $(UPDATE_STACKS); do \
		if [ -z "$$(docker ps -aq --filter label=com.docker.compose.project=$$s)" ]; then \
			echo "skip $$s (aucun conteneur)"; \
			continue; \
		fi; \
		echo "\n======================== restart $$s ========================\n"; \
		$(MAKE) restart STACK=$$s || failed="$$failed $$s"; \
	done; \
	if [ -n "$$failed" ]; then \
		echo "échec(s) :$$failed" >&2; \
		exit 1; \
	fi

config: ## STACK=<nom> — affiche le compose résolu (labels, env, montages)
	@test -n "$(STACK)" || (echo "usage: make config STACK=<$(STACKS)>" >&2 && exit 1)
	$(compose) config

logs: ## STACK=<nom> — suit les logs de la stack (Ctrl-C pour sortir)
	@test -n "$(STACK)" || (echo "usage: make logs STACK=<$(STACKS)>" >&2 && exit 1)
	$(compose) logs -f

# pull the latest image for each service, rebuild the ones with a local
# Dockerfile (nextcloud app/web ; arr/clearr), then recreate. nextcloud
# additionally needs its post-upgrade occ maintenance run every time app:
# gets a new image.
# `--profile manual` sur le PULL seulement : sans lui docker compose ignore les
# services profilés, qui ne seraient alors JAMAIS mis à jour (cas de recyclarr,
# image de six mois constatée le 2026-08-29). Surtout pas sur le `up -d` en
# dessous, qui les démarrerait comme services permanents. Aucun service n'est
# profilé depuis le retrait de recyclarr (2026-10-07) : l'option est gardée pour
# qu'un futur service manuel ne soit pas oublié.
update: require-env-shared network ## STACK=<nom> — pull/rebuild puis recrée la stack
	@test -n "$(STACK)" || (echo "usage: make update STACK=<$(STACKS)>" >&2 && exit 1)
	@# Versions notées avant le pull, comparées après le up : journal lu par le
	@# skill `changelogs` (voir scripts/image-versions.py). Best-effort, ne
	@# fait jamais échouer l'update.
	@$(compose) --profile manual config --format json | python3 scripts/image-versions.py snapshot $(STACK)
	@# Ernest : aucun tour en cours, puis `git pull` du clone (son code est
	@# sa version, voir scripts/ernest-update.sh).
	@if [ "$(STACK)" = "ernest" ]; then scripts/ernest-update.sh pre; fi
	@# --ignore-buildable : une image construite ici (ernest-php-prod…) n'est
	@# sur aucun registre, le pull échouait ; elle est reconstruite plus bas.
	$(compose) --profile manual pull --ignore-buildable
	@# --pull : interroge le registre pour l'image du FROM même si une copie
	@# locale taguée existe (sinon BuildKit s'en contente et la base reste
	@# figée, cas de nginx-unprivileged constaté le 2026-10-09). Digest
	@# inchangé = toutes les étapes en cache, même image, `up` ne recrée rien.
	@if [ "$(STACK)" = "nextcloud" ] || [ "$(STACK)" = "arr" ] || [ "$(STACK)" = "ernest" ]; then $(compose) build --pull -q; fi
	@# Ernest : php seul d'abord, puis les migrations, avant le worker. Il lit la
	@# base dès son démarrage et plante sur un schéma en retard : le `up --wait`
	@# échouait avant d'atteindre les migrations (2026-12-15).
	@if [ "$(STACK)" = "ernest" ]; then \
		$(compose) up -d --wait --wait-timeout 900 php && \
		scripts/ernest-update.sh post; \
	fi
	@# --wait : rend la main quand chaque conteneur est healthy (et échoue s'il
	@# devient unhealthy), plutôt qu'aussitôt créé. Sans lui les `occ` ci-dessous
	@# partaient pendant que l'entrypoint de Nextcloud faisait encore son propre
	@# `occ upgrade` sur une nouvelle image, et update-all déclarait « succès »
	@# une stack qui ne redémarrait pas. Plafond large : une montée de version
	@# Nextcloud prend plusieurs minutes (voir le start_period de app).
	$(compose) up -d --remove-orphans --wait --wait-timeout 900
	@$(compose) --profile manual config --format json | python3 scripts/image-versions.py record $(STACK)
	@if [ "$(STACK)" = "nextcloud" ]; then \
		$(compose) exec app ./occ app:update --all -n && \
		$(compose) exec app ./occ db:add-missing-columns && \
		$(compose) exec app ./occ db:add-missing-indices && \
		$(compose) exec app ./occ db:add-missing-primary-keys && \
		$(compose) exec app ./occ maintenance:mimetype:update-js && \
		$(compose) exec app ./occ maintenance:mimetype:update-db; \
	fi

# Reconstruire UN service sans toucher au reste de sa stack. Le besoin vient
# des services `build:` du dépôt (arr/clearr, nextcloud/app, nextcloud/web) :
# leur code est cuit dans l'image, donc `make up` ne le rafraîchit pas, et
# `make update` — le seul chemin qui rebuildait — pulle aussi toutes les autres
# images de la stack. Reconstruire clearr après un changement d'une ligne
# emportait donc au passage Prowlarr, Sonarr et Radarr en :latest,
# soit du changement non demandé au milieu d'une modif ciblée (2026-09-23).
#
# Pas de `pull` ici, c'est tout l'intérêt : on ne veut QUE reconstruire depuis
# les sources locales. Et pas de `--remove-orphans` (contrairement à `update`)
# — sur un `up` d'un seul service, il porterait sur toute la stack.
#
# Suppose la stack déjà démarrée par `make up` au moins une fois : ce sont ses
# recettes qui créent les dossiers et fichiers que certains services attendent.
rebuild: require-env-shared network ## STACK=<nom> SERVICE=<nom> — recrée UN service (+ rebuild s'il a un build:), sans pull
	@test -n "$(STACK)" || (echo "usage: make rebuild STACK=<$(STACKS)> SERVICE=<nom>" >&2 && exit 1)
	@test -n "$(SERVICE)" || { \
		echo "usage: make rebuild STACK=$(STACK) SERVICE=<nom>" >&2; \
		echo "  services de $(STACK) : $$($(compose) --profile '*' config --services 2>/dev/null | sort | tr '\n' ' ')" >&2; \
		exit 1; }
	@# Sans ce test, un nom mal tapé donne un « no such service » sec qui ne dit
	@# pas quels noms existent — et ils ne se devinent pas (`bdd`, `web`...).
	@$(compose) --profile '*' config --services 2>/dev/null | grep -qx "$(SERVICE)" || { \
		echo "$(SERVICE) n'est pas un service de la stack $(STACK)." >&2; \
		echo "  disponibles : $$($(compose) --profile '*' config --services 2>/dev/null | sort | tr '\n' ' ')" >&2; \
		exit 1; }
	@# `--profile '*'` partout : sans lui un service profilé est
	@# invisible de `config --services`, donc refusé par le test ci-dessus alors
	@# qu'il existe. Ça ne peut rien démarrer d'autre au passage, le service
	@# étant toujours nommé explicitement — c'est `up` SANS cible qui ignore les
	@# services profilés, pas `up <service>`.
	@# `build` sur un service sans `build:` est un no-op silencieux, la cible
	@# vaut donc aussi pour « juste recréer ce service-là ».
	$(compose) --profile '*' build $(SERVICE)
	$(compose) --profile '*' up -d $(SERVICE)

# runs `update` for every stack that had update logic in the old ~/docker
# script (nextcloud, vpn, jellyfin — traefik was never part of it, but can
# still be updated on its own with `make update STACK=traefik`). Keeps going
# on a failed stack instead of aborting the rest (a stuck vpn pull shouldn't
# block jellyfin/arr/seerr from updating), reports a pass/fail summary at
# the end, then prunes now-dangling :latest images (every update leaves the
# previous digest orphaned, see CLAUDE.md image-tag decision) and refreshes
# the dashboard so it reflects the new containers without waiting for the
# next 5-min cron tick.
# Une stack sans AUCUN conteneur démarré est sautée : `update` finit par un
# `up -d`, qui ne se contente pas de recréer l'existant mais démarre tout ce
# que le compose file déclare — une stack volontairement arrêtée (déploiement
# qui n'utilise pas nextcloud, stack coupée le temps d'une maintenance)
# remontait donc toute seule, sans que rien ne le signale. Le test porte sur
# la stack entière, pas service par service : si au moins un conteneur tourne
# la stack est considérée active et mise à jour en entier (ce qui relance au
# passage un service isolé qui serait tombé — voulu).
# Une stack EN VEILLE (scripts/veille.py) n'est pas arrêtée exprès : mise à jour
# comme les autres, sinon Komga, presque toujours endormi, ne le serait jamais.
# Elle se rendort d'elle-même après son délai. Les stacks sautées sont
# listées à la fin, `make update STACK=<nom>` reste le moyen d'en mettre une
# à jour sans la démarrer au préalable... à ceci près qu'il la démarrera.
update-all: ## — `update` sur les stacks démarrées, prune les images orphelines, régénère le dashboard, récap des versions (+ Steam/gamescope de steam-tv, notés sans MAJ)
	@# Sans ce garde, un daemon injoignable ferait sortir tous les `docker ps`
	@# vides : chaque stack serait déclarée arrêtée, donc sautée, et update-all
	@# se terminerait en SUCCÈS sans avoir rien mis à jour.
	@docker ps -q >/dev/null || (echo "docker ne répond pas — rien mis à jour" >&2 && exit 1)
	@failed=""; skipped=""; start=$$(date +%s); \
	for s in $(UPDATE_STACKS); do \
		if [ -z "$$(docker ps -q --filter status=running --filter label=com.docker.compose.project=$$s)" ] \
			&& ! scripts/veille.py en-veille $$s; then \
			echo "\n======================== skip $$s (aucun conteneur démarré) ========================\n"; \
			skipped="$$skipped $$s"; \
			continue; \
		fi; \
		echo "\n======================== update $$s ========================\n"; \
		$(MAKE) update STACK=$$s || failed="$$failed $$s"; \
	done; \
	docker image prune -f; \
	$(MAKE) dashboard-refresh; \
	echo ""; \
	python3 scripts/image-versions.py host; \
	python3 scripts/image-versions.py recap --since $$start; \
	echo ""; \
	if [ -n "$$skipped" ]; then \
		echo "stack(s) arrêtée(s), non mise(s) à jour :$$skipped"; \
		echo "  (\`make update STACK=<nom>\` pour en mettre une à jour — elle sera démarrée)"; \
	fi; \
	if [ -n "$$failed" ]; then \
		echo "échec(s) :$$failed" >&2; \
		exit 1; \
	fi; \
	echo "stacks démarrées mises à jour avec succès"

# régénère dashboard/html/index.html à partir des labels Traefik réels
# (docker compose config) et de l'état d'exécution courant (docker ps) —
# voir scripts/generate-dashboard.py (vues dans dashboard/templates/).
# Servi par le service dashboard de traefik/docker-compose.yml (make up
# STACK=traefik), pas besoin qu'il tourne pour régénérer le contenu.
dashboard-refresh: ## — régénère dashboard/html/ (aussi fait par cron toutes les 5 min)
	@python3 scripts/generate-dashboard.py

# collecte les secrets générés au premier démarrage et les écrit dans arr/.env
# (clés API Prowlarr/Sonarr/Radarr lues dans leur config.xml, clé cross-seed,
# clé API Jellyfin créée au besoin) — voir scripts/provision.py. À lancer AVANT
# arr-overrides, qui en a besoin.
api-keys: ## — collecte les clés API générées au 1er démarrage dans arr/.env (avant arr-overrides)
	@python3 scripts/provision.py keys

# crée les objets de configuration qui se faisaient à la main dans les UI :
# bibliothèques Jellyfin, applications Prowlarr, client de téléchargement, root
# folders et Connection cross-seed côté Sonarr/Radarr, configuration Seerr —
# voir scripts/provision.py. À lancer APRÈS arr-overrides : la config Seerr
# référence par nom les profils qualité que celui-ci provisionne. Idempotent et
# strictement additif (ne réécrit jamais un objet existant), donc relançable.
provision: ## — crée les objets de config des UI (biblios Jellyfin, objets arr, Seerr) — après arr-overrides
	@python3 scripts/provision.py services

# applique la config arr versionnée : profils de qualité, custom formats, tailles
# et délai (arr/profiles/), connexion Jellyfin, .nfo, ratio des indexeurs
# publics… — voir scripts/apply-arr-overrides.py. Déclaratif et faisant
# autorité, aussi lancé par cron chaque nuit (scripts/crontab).
arr-overrides: ## — applique la config arr du dépôt (profils, tailles, délai, Jellyfin…) ; aussi lancé par cron
	@python3 scripts/apply-arr-overrides.py

# prouve qu'aucun chemin depuis Internet, le tunnel VPN ou un conteneur exposé
# n'atteint les arr ni clearr hors de l'ipAllowList de Traefik : c'est ce qui
# rend sûr leur accès sans login depuis le LAN (voir scripts/check-isolation.sh).
# À relancer après tout changement de réseau Docker, de redirection sur la box
# ou de middleware LAN-only. Lecture seule ; -v via ARGS=-v.
check-isolation: ## ARGS=-v — prouve l'isolement WAN/VPN des services sans login (arr, clearr)
	@bash scripts/check-isolation.sh $(ARGS)

# repose les marqueurs de fin de saison / fin de série / mi-saison dans le
# <title> des .nfo d'épisode — seul canal qui remonte jusqu'au listing de Kodi
# (voir .claude/docs/arr-config.md). Filet du hook Custom Script de Sonarr, qui
# couvre déjà import/upgrade/renommage : reste un rescan manuel, ou un
# finaleType/status révisé côté TVDB, qu'aucun déclencheur ne signale.
# Idempotent et réversible (retire un marqueur devenu faux), donc relançable.
mark-finales: ## — repose les marqueurs de fin de saison/série dans les .nfo (filet du hook Sonarr)
	@docker exec arr-sonarr-1 sh /custom-scripts/mark-finale.sh --all

# relance une recherche sur les épisodes/films manquants déjà sortis — ni Sonarr
# ni Radarr n'ont de tâche planifiée pour ça, donc ce que le flux RSS a raté à
# la sortie n'est jamais retenté. Plafonné et à rotation pour ne pas rafaler les
# indexeurs, voir scripts/search-missing.py ; aussi lancé par cron le lundi à
# 5h, voir scripts/crontab. `ARGS="--dry-run"` pour voir la sélection sans rien
# envoyer aux indexeurs.
search-missing: ## ARGS=<options> — recherche les manquants déjà sortis (aussi lancé par cron)
	@python3 scripts/search-missing.py $(ARGS)

# liste les torrents Sonarr/Radarr sans activité depuis 24 h (tracker en 403,
# aucun seeder, métadonnées jamais reçues) — les arr les laissent « en
# téléchargement » indéfiniment. `ARGS=--fix` les fait retirer par leur arr
# (blocklist + nouvelle recherche), seulement s'ils n'ont aucune donnée ; voir
# scripts/stalled-torrents.py. Aussi lancé par cron toutes les heures, avec --fix.
stalled-torrents: ## ARGS=--fix — liste les torrents arr bloqués depuis 24 h (--fix : les fait remplacer)
	@python3 scripts/stalled-torrents.py $(ARGS)

# ouvre/referme au WAN les services normalement restreints au LAN
# (transmission + prowlarr/sonarr/radarr/clearr) en réécrivant la plage
# d'adresses de leur middleware ipAllowList, chargée à chaud par Traefik depuis
# traefik/dynamic/lan-only.yml — aucun conteneur n'est recréé, ce qui est tout
# l'intérêt par rapport à commenter un label par service. Refermeture
# automatique une heure après l'ouverture, assurée par le garde `rearm` de
# scripts/crontab (donc résistante à une déconnexion SSH et à un redémarrage).
# Régénère le dashboard à la fin dans les deux sens : c'est lui qui porte le
# bandeau d'avertissement tant que l'ouverture est active.
switch-lan-only-middleware: ## SERVICE=<nom…> — ouvre/referme les services LAN-only au WAN (referme seul au bout d'1 h ; SERVICE=sonarr n'ouvre que lui)
	@scripts/lan-only-middleware.sh toggle $(SERVICE)

test: ## — lance les tests de clearr (chemins destructifs), de la mise en veille et de la page Minecraft (stdlib, rien à installer)
	@# unittest et pas pytest : le dépôt n'installe aucune dépendance de
	@# développement, et python3 est déjà un prérequis. Les tests tournent dans
	@# un répertoire temporaire (CLEARR_DATA_ROOT) et ne touchent NI la
	@# bibliothèque réelle NI les API arr — les appels réseau sont bouchonnés.
	@python3 arr/clearr/tests/test_core.py
	@python3 scripts/tests/test_veille.py
	@python3 scripts/tests/test_minecraft_admin.py

# mise en veille des services ponctuels (scripts/veille.py, SERVICES) : le cron
# endort les inactifs, un clic sur le dashboard les réveille.
veille: ## [STACK=<nom>] — met un service en veille tout de suite ; sans STACK, montre l'état de chacun
	@scripts/veille.py $(if $(STACK),endormir $(STACK),statut)

reveil: ## STACK=<nom> — réveille un service en veille (comme un clic sur sa carte)
	@test -n "$(STACK)" || (echo "usage: make reveil STACK=<nom>" >&2 && exit 1)
	@scripts/veille.py reveiller $(STACK)

# unité systemd UTILISATEUR (pas de sudo) qui traite une demande de réveil dans
# la seconde ; sans elle, le cron de `make cron-install` le fait dans la minute.
veille-install: require-env-shared ## — installe l'unité systemd utilisateur qui réveille les services à la demande
	@root=$$(grep '^DATA_ROOT=' .env.shared | cut -d= -f2-); \
	dest="$(HOME)/.config/systemd/user"; mkdir -p "$$dest" "$$root/.veille/demandes"; \
	for u in server-veille.path server-veille.service; do \
		sed -e "s|__REPO_ROOT__|$(CURDIR)|g" -e "s|__DATA_ROOT__|$$root|g" scripts/systemd/$$u > "$$dest/$$u"; \
		echo "installed $$dest/$$u"; \
	done
	@systemctl --user daemon-reload
	@systemctl --user enable server-veille.path
	@systemctl --user restart server-veille.path

# weekly restic backup (nextcloud DB dump + data + .env secrets + image
# digest manifest) — see scripts/backup.sh. Also run by cron, see CLAUDE.md.
backup: require-env-shared ## — sauvegarde restic (aussi faite par cron le dimanche à 3 h)
	@scripts/backup.sh

# restore a restic snapshot to sauvegarde/restore-<snapshot>/ and print the
# manual steps to bring it back — see scripts/restore.sh. Pas de
# require-env-shared : sur une machine neuve, .env.shared est DANS la
# sauvegarde, c'est restore.sh qui le retrouve.
restore: ## SNAPSHOT=<id|latest> — restaure un snapshot dans sauvegarde/ sans toucher au live
	@scripts/restore.sh $(if $(SNAPSHOT),$(SNAPSHOT),latest)

# installs scripts/crontab as this host's crontab (nextcloud cron.php +
# weekly backup) — versioned here instead of only living in the live
# crontab, where it would otherwise vanish silently (migration, reinstall...).
# __REPO_ROOT__, __PUID__ and __DATA_ROOT__ in scripts/crontab are substituted
# with this checkout's absolute path and .env.shared's PUID/DATA_ROOT (cron
# never loads .env.shared itself) so the file stays portable across
# machines/users. .cron-status/ (added 2026-07-30) holds one heartbeat file
# per scheduled task, written by scripts/crontab on success — read by
# scripts/generate-dashboard.py's "Tâches planifiées" card (see
# cron_marker_age_seconds()) ; created here rather than left to the first
# cron tick so the dashboard doesn't have to guess between "never ran" and
# "directory missing".
# The substituted content goes through scripts/install-crontab.sh rather than
# straight into `crontab -`: this repo's jobs are merged into a marked block and
# every other line of the crontab (jobs the user added by hand, unrelated to
# this repo) is preserved — piping into `crontab -` replaced the whole crontab
# and dropped them silently.
cron-install: require-env-shared ## — installe les crons du repo dans le crontab, en préservant les jobs perso
	$(eval PUID := $(shell grep '^PUID=' .env.shared | cut -d= -f2-))
	$(eval DATA_ROOT := $(shell grep '^DATA_ROOT=' .env.shared | cut -d= -f2-))
	@test -n "$(PUID)" || (echo "PUID not set in .env.shared" >&2 && exit 1)
	@test -n "$(DATA_ROOT)" || (echo "DATA_ROOT not set in .env.shared" >&2 && exit 1)
	@mkdir -p "$(DATA_ROOT)/.cron-status" "$(DATA_ROOT)/.veille"
	@# logrotate n'interprète aucune variable : ses chemins doivent être
	@# littéraux. On rend donc le fichier avec les mêmes substitutions que le
	@# crontab, vers DATA_ROOT (état d'exécution, hors du checkout — il
	@# contiendrait sinon des chemins propres à ce déploiement dans un dépôt
	@# public). La ligne cron pointe sur ce rendu, pas sur la source.
	@sed -e "s|__REPO_ROOT__|$(CURDIR)|g" -e "s|__DATA_ROOT__|$(DATA_ROOT)|g" scripts/logrotate.conf > "$(DATA_ROOT)/.logrotate.conf"
	@echo "rendered $(DATA_ROOT)/.logrotate.conf"
	sed -e "s|__REPO_ROOT__|$(CURDIR)|g" -e "s|__PUID__|$(PUID)|g" -e "s|__DATA_ROOT__|$(DATA_ROOT)|g" scripts/crontab | scripts/install-crontab.sh "$(CURDIR)"
	@echo "installed crontab:"
	@crontab -l

# installs the "Supprimer avec clearr" context menu addon (kodi/context.clearr)
# into this user's Kodi profile: an entry on any movie/TV show that asks clearr
# to delete it (torrents + library files + Sonarr/Radarr entry). Copied rather
# than symlinked — Kodi refuses to load an addon whose directory is a symlink
# outside its addons dir. clearr's URL holds ${DOMAIN}, which can't live in a
# versioned file (public repo), so it is a Kodi addon setting pre-filled here
# from .env.shared — same reason the crontab placeholders are substituted above.
# Never overwrites an existing settings.xml: Kodi rewrites that file itself, and
# the URL may have been adjusted by hand since.
kodi-install: require-env-shared ## [KODI_HOME=<chemin>] — installe l'addon de menu contextuel clearr dans Kodi
	$(eval DOMAIN := $(shell grep '^DOMAIN=' .env.shared | cut -d= -f2-))
	@test -n "$(DOMAIN)" || (echo "DOMAIN not set in .env.shared" >&2 && exit 1)
	@test -d "$(KODI_HOME)" || (echo "$(KODI_HOME) not found — run Kodi once first, or pass KODI_HOME=" >&2 && exit 1)
	@mkdir -p "$(KODI_HOME)/addons" "$(KODI_HOME)/userdata/addon_data/context.clearr"
	@rm -rf "$(KODI_HOME)/addons/context.clearr"
	@cp -r kodi/context.clearr "$(KODI_HOME)/addons/context.clearr"
	@find "$(KODI_HOME)/addons/context.clearr" -name __pycache__ -prune -exec rm -rf {} +
	@if [ -f "$(KODI_HOME)/userdata/addon_data/context.clearr/settings.xml" ]; then \
		echo "settings.xml already there — clearr URL left untouched"; \
	else \
		printf '<settings version="2">\n    <setting id="clearr_url">https://clearr.%s</setting>\n</settings>\n' \
			"$(DOMAIN)" > "$(KODI_HOME)/userdata/addon_data/context.clearr/settings.xml"; \
		echo "clearr URL set to https://clearr.$(DOMAIN)"; \
	fi
	@echo "installed to $(KODI_HOME)/addons/context.clearr — restart Kodi to load it"

# links the Govee on/off GNOME Shell extension (gnome/govee@local) into this
# user's extensions dir. Symlinked, unlike kodi-install: GNOME Shell loads a
# linked extension fine, so the repo stays the only copy. Refuses to replace a
# real directory there — it may hold local edits that were never committed.
gnome-install: ## [GNOME_EXT_DIR=<chemin>] — installe l'extension GNOME Shell Govee (on/off dans la barre)
	@mkdir -p "$(GNOME_EXT_DIR)"
	@dest="$(GNOME_EXT_DIR)/govee@local"; \
	if [ -e "$$dest" ] && [ ! -L "$$dest" ]; then \
		echo "$$dest exists and is not a symlink — move it away first" >&2; exit 1; \
	fi; \
	ln -sfn "$(CURDIR)/gnome/govee@local" "$$dest"; \
	echo "linked $$dest -> $(CURDIR)/gnome/govee@local"; \
	echo "new install: log out/in (Wayland), then gnome-extensions enable govee@local"

# Steam Big Picture alone on tty3 under gamescope (steam-tv/README.md). User part
# here (launcher symlinked like gnome-install, ~/.zprofile hook appended once),
# root part in steam-tv/install-root.sh — sudo prompts (terminal, or GNOME dialog without one).
steam-tv-install: ## — Steam Big Picture sur tty3 (gamescope HDR, autologin, AZERTY, touches multimédia, compteur d'IPS) ; demande sudo
	@mkdir -p "$(HOME)/.local/bin"
	@dest="$(HOME)/.local/bin/steam-tv"; \
	if [ -e "$$dest" ] && [ ! -L "$$dest" ]; then \
		echo "$$dest exists and is not a symlink — move it away first" >&2; exit 1; \
	fi; \
	ln -sfn "$(CURDIR)/steam-tv/steam-tv" "$$dest"; \
	echo "linked $$dest -> $(CURDIR)/steam-tv/steam-tv"
	@if grep -q '^# steam-tv :' "$(HOME)/.zprofile" 2>/dev/null; then \
		echo "~/.zprofile hook already present"; \
	else \
		{ echo; cat steam-tv/zprofile.snippet; } >> "$(HOME)/.zprofile"; \
		echo "appended tty3 hook to ~/.zprofile"; \
	fi
	$(SUDO) steam-tv/install-root.sh "$$(id -un)"
	steam-tv/build-mangoapp.sh
