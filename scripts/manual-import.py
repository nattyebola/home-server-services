#!/usr/bin/env python3
# Débloque les téléchargements terminés que Sonarr/Radarr refusent d'importer
# tout seuls (état `importBlocked` / `importPending` dans la file).
#
# Pourquoi c'est un script et pas trois curl : le diagnostic demande de croiser
# /api/v3/queue (qui porte le MOTIF du blocage) avec
# /api/v3/manualimport?downloadId=… (qui porte les CANDIDATS et leurs rejets),
# et ces deux vues ne disent pas la même chose. Le 2026-08-29, 5 des 7 titres
# comptés « manquants » étaient en réalité téléchargés à 100 % et coincés là,
# invisibles hors de la file.
#
# Quatre familles, que `list` sépare parce qu'elles n'appellent PAS la même
# décision :
#
#   importable — aucun rejet sur le candidat, cible (épisode/film) résolue.
#     Le blocage vient de la file, pas du fichier : typiquement « matched to
#     series/movie by ID, automatic import is not possible », c'est-à-dire une
#     release dont le titre ne se parse pas et que l'arr n'a rattachée que via
#     l'historique du grab. Import direct, sans risque.
#
#   à rattacher — le candidat revient avec `episodes: []` / `movie: null`,
#     l'arr ne sait pas à QUOI le fichier correspond. Cas récurrent ici : la
#     numérotation absolue des anime, que Sonarr ne remappe pas
#     (`One Piece S01E1172` pour S23E17). Demande une décision humaine, d'où
#     `assign` et non une devinette : se tromper de cible écrase le fichier
#     d'un autre épisode.
#
#   refusé — la cible est résolue MAIS le candidat porte de vrais rejets
#     (« Not a Custom Format upgrade », « was not found in the grabbed
#     release »). Ce sont des releases qu'on ne veut pas : un pack dont les
#     épisodes sont déjà là en mieux, un doublon. Jamais importées par `apply`
#     — la bonne suite est en général de les purger de la file.
#
#   déjà importé — le seul rejet est « … file already imported at <date> » :
#     l'import a eu lieu (fichiers de la bibliothèque = hardlinks du torrent)
#     mais l'arr n'a jamais vidé l'entrée de file. Rien à importer ni à
#     purger : la retirer de la file SANS toucher au torrent ni le bloquer,
#     sinon on coupe le seed et on blocklist la release en place (cas
#     The Lowdown S01, resté 7 semaines en file, constaté le 2026-12-19).
#
# La famille se juge fichier par fichier, mais un retrait de file ou une purge
# porte sur TOUT le téléchargement : `list` signale ceux qui en mélangent
# plusieurs (`downloadKinds`), pour ne pas perdre les fichiers restants ni
# couper le seed de ceux déjà importés.
#
# Best-effort par arr : un Sonarr injoignable n'empêche pas le diagnostic
# Radarr.
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ARRS = {
    "sonarr": {
        "container": "arr-sonarr-1",
        "url": "http://localhost:8989/api/v3",
        "key": "SONARR_API_KEY",
        "queue_id_field": "episodeId",
        "target_key": "episodes",
        "title_key": "series",
        "unknown_param": "includeUnknownSeriesItems=true",
    },
    "radarr": {
        "container": "arr-radarr-1",
        "url": "http://localhost:7878/api/v3",
        "key": "RADARR_API_KEY",
        "queue_id_field": "movieId",
        "target_key": "movie",
        "title_key": "movie",
        "unknown_param": "includeUnknownMovieItems=true",
    },
}

# Tags scène qui impliquent une piste AUDIO française. Servent uniquement à
# SIGNALER une détection de langue douteuse : sur
# `La.Vie.est.un.Miracle.2002.MULTI...`, Radarr a proposé « Vietnamese ». Une
# langue fausse part dans le nom du fichier importé et dans le `.nfo`.
# VOSTFR/SUBFRENCH exclus : sous-titres FR, audio en VO — la langue détectée
# (japonais, anglais…) y est juste, et la forcer en French inventerait une VF
# (faux positif sur une VOSTFR anime le 2026-10-11).
FRENCH_TAGS = re.compile(r"\b(MULTI|MULTi|VFF|VFQ|VF|VF2|TRUEFRENCH|FRENCH)\b")
# `MULTI.NO-VF` (Anime-DL) annonce l'ABSENCE de VF : sans ce garde, \bVF\b le
# lirait comme une VF et l'alerte pousserait à forcer French.
NO_VF = re.compile(r"\bNO[ ._-]?VF\b", re.I)

# Même mécanisme que scripts/apply-arr-overrides.py et
# scripts/search-missing.py, dupliqué plutôt qu'importé (chaque script du repo
# est autonome) : la clé API passe par STDIN, jamais dans l'argv d'un
# `docker exec`, lisible dans `ps` par n'importe quel processus local.
CURL_WRITE_OUT = "\n%{http_code}"

# Seul motif de file que `apply --by-id-only` (lancé par cron) importe sans
# humain : une release que l'indexeur a rattachée par identifiant (TVDB/IMDb)
# parce que son nom ne se parse pas (titre français, titre d'anime abrégé).
# Sonarr/Radarr la téléchargent mais refusent de l'importer seuls, sans réglage
# pour lever ce garde-fou. Décision du 2026-10-27 : sur 18 imports de ce type
# depuis le 24/07 (6 releases, toutes C411), aucun mauvais fichier, et
# jusqu'à 4 jours de blocage. Tout autre motif reste à la main.
MATCHED_BY_ID = re.compile(r"matched to (series|movie) by ID")

# Rejet de Sonarr (« Episode file already imported at … ») et de Radarr
# (« Movie file already imported at … ») : l'historique dit que CE
# téléchargement a déjà été importé. Seul, il ne désigne pas un doublon.
ALREADY_IMPORTED = re.compile(r"file already imported at", re.I)


def load_env_file(path):
    values = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key] = value
    return values


def _curl(container, api_key, args, stdin=None):
    quoted = " ".join(shlex.quote(a) for a in args)
    script = f'IFS= read -r k; exec curl -s -w {shlex.quote(CURL_WRITE_OUT)} -H "X-Api-Key: $k" {quoted}'
    payload = api_key.encode() + b"\n" + (stdin or b"")
    res = subprocess.run(["docker", "exec", "-i", container, "sh", "-c", script],
                         input=payload, capture_output=True, timeout=120)
    if res.returncode != 0:
        raise RuntimeError(f"docker exec {container} a échoué — container arrêté ?")
    body, _, code = res.stdout.decode().rpartition("\n")
    return code.strip(), body.strip()


def api_get(arr, api_key, path):
    code, body = _curl(arr["container"], api_key, [f"{arr['url']}{path}"])
    if not code.startswith("2"):
        raise RuntimeError(f"GET {path} : HTTP {code} — {body[:200] or 'réponse vide'}")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        raise RuntimeError(f"GET {path} : réponse illisible — {body[:200]!r}")


def api_post(arr, api_key, path, obj):
    code, body = _curl(arr["container"], api_key,
                       ["-X", "POST", "-H", "Content-Type: application/json",
                        "--data", "@-", f"{arr['url']}{path}"],
                       stdin=json.dumps(obj).encode())
    if not code.startswith("2"):
        raise RuntimeError(f"POST {path} : HTTP {code} — {body[:300] or 'réponse vide'}")
    return json.loads(body) if body else None


def stuck_queue_records(arr, api_key):
    """Entrées de la file dont le téléchargement est fini mais l'import non.
    `importPending` compte autant qu'`importBlocked` : l'arr y range aussi ce
    qu'il a renoncé à rattacher, et ça ne se débloque pas tout seul.

    `includeUnknown*Items` est indispensable et son nom diffère d'un arr à
    l'autre (d'où `unknown_param` dans ARRS) : sans lui la file masque toute
    entrée dont le titre n'est plus au catalogue, alors que c'est justement le
    cas qui ne se résout jamais seul. Le volet séries manquait — 5 entrées
    `importBlocked` restaient invisibles ici comme sur le dashboard (constaté le
    2026-09-09). Garder aligné avec ARR_QUEUE_APPS de
    scripts/generate-dashboard.py, qui compte ce que cette fonction sait traiter."""
    queue = api_get(arr, api_key, "/queue?page=1&pageSize=1000"
                                  "&includeSeries=true&includeMovie=true"
                                  f"&{arr['unknown_param']}")
    return [r for r in queue.get("records", [])
            if r.get("trackedDownloadState") in ("importBlocked", "importPending")]


def queue_reasons(record):
    """Motifs affichés par la file — c'est là, et pas sur le candidat, que se
    lit « matched by ID, automatic import is not possible »."""
    reasons = []
    for message in record.get("statusMessages") or []:
        reasons.extend(message.get("messages") or [])
    if record.get("errorMessage"):
        reasons.append(record["errorMessage"])
    # Dédup en préservant l'ordre : un pack répète le même motif par fichier.
    seen, unique = set(), []
    for reason in reasons:
        if reason not in seen:
            seen.add(reason)
            unique.append(reason)
    return unique


def classify(arr, candidate):
    """-> ("importable" | "assign" | "deja" | "refuse", raisons)"""
    rejections = [r.get("reason", str(r)) for r in candidate.get("rejections") or []]
    target = candidate.get(arr["target_key"])
    resolved = bool(target) if arr["target_key"] == "movie" else bool(target)
    if not resolved:
        return "assign", rejections
    if rejections and all(ALREADY_IMPORTED.search(r) for r in rejections):
        return "deja", rejections
    if rejections:
        return "refuse", rejections
    return "importable", []


def suspicious_language(candidate):
    """Vrai si le nom du fichier annonce du français que la détection n'a pas
    vu. Purement indicatif — l'appelant décide."""
    name = os.path.basename(candidate.get("path", ""))
    if not FRENCH_TAGS.search(name) or NO_VF.search(name):
        return False
    return not any(l.get("name") == "French" for l in candidate.get("languages") or [])


def describe_target(arr, candidate):
    if arr["target_key"] == "movie":
        movie = candidate.get("movie") or {}
        return f"{movie.get('title', '?')} ({movie.get('year', '?')})" if movie else "— non résolu —"
    episodes = candidate.get("episodes") or []
    if not episodes:
        return "— non résolu —"
    series = (candidate.get("series") or {}).get("title", "?")
    return series + " " + ", ".join(f"S{e['seasonNumber']:02d}E{e['episodeNumber']:02d}" for e in episodes)


def same_download_id(a, b):
    """Les downloadId de la file sont en MAJUSCULES (Sonarr/Radarr normalisent
    l'infoHash), alors que Transmission et clearr affichent le hash en
    minuscules : comparé à la casse près, un `--download-id` copié de là ne
    correspondait à rien et le script concluait « rien en attente »."""
    return (a or "").casefold() == (b or "").casefold()


def canonical_download_id(arr, api_key, given):
    """Le downloadId tel que l'arr l'écrit, retrouvé dans sa file sans égard à
    la casse. Sert aux appels qui prennent l'id tel quel (manualimport,
    ManualImport) : on ne parie pas sur une comparaison insensible côté arr.
    Absent de la file = renvoyé inchangé, l'appel suivant dira ce qu'il en est."""
    queue = api_get(arr, api_key, "/queue?page=1&pageSize=1000"
                                  f"&{arr['unknown_param']}")
    for record in queue.get("records", []):
        if same_download_id(record.get("downloadId"), given):
            return record["downloadId"]
    return given


def collect(arr, api_key, only_download_id=None):
    """-> liste de dicts, un par candidat de fichier, enrichis du contexte file.

    Regroupé par downloadId AVANT d'interroger manualimport : Sonarr crée une
    entrée de file PAR ÉPISODE d'un même téléchargement (même downloadId), et
    manualimport renvoie, lui, tous les fichiers du téléchargement. Un appel par
    entrée donnait N×N lignes pour un pack de N épisodes, et `apply` envoyait
    chaque fichier N fois dans le même ManualImport. On garde les ids de toutes
    les entrées (`queueIds`) : c'est par eux qu'une purge vise la file."""
    groups = {}
    for record in stuck_queue_records(arr, api_key):
        download_id = record.get("downloadId")
        if only_download_id and not same_download_id(download_id, only_download_id):
            continue
        groups.setdefault(download_id, []).append(record)

    rows = []
    for download_id, records in groups.items():
        # `title_key` est vide sur un « unknown movie/series item » — la file ne
        # sait pas à quoi rattacher le téléchargement. Le titre de la release est
        # alors la seule accroche lisible pour l'utilisateur.
        first = records[0]
        title = (first.get(arr["title_key"]) or {}).get("title") or first.get("title", "?")
        # Motifs de toutes les entrées du téléchargement, dédoublonnés en
        # préservant l'ordre (chaque épisode d'un pack répète en général le même).
        reasons = list(dict.fromkeys(r for record in records for r in queue_reasons(record)))
        queue_ids = [record.get("id") for record in records]
        try:
            candidates = api_get(arr, api_key,
                                 f"/manualimport?downloadId={download_id}&filterExistingFiles=false")
        except RuntimeError as e:
            rows.append({"downloadId": download_id, "queueId": queue_ids[0], "queueIds": queue_ids,
                         "title": title, "kind": "erreur", "path": None, "target": None,
                         "reasons": [str(e)], "queue_reasons": reasons})
            continue
        for candidate in candidates:
            kind, rejections = classify(arr, candidate)
            rows.append({
                "downloadId": download_id,
                "queueId": queue_ids[0],
                "queueIds": queue_ids,
                "title": title,
                "kind": kind,
                "path": candidate.get("path"),
                "target": describe_target(arr, candidate),
                "targetIds": ([e["id"] for e in candidate.get("episodes") or []]
                              if arr["target_key"] == "episodes"
                              else (candidate.get("movie") or {}).get("id")),
                "quality": ((candidate.get("quality") or {}).get("quality") or {}).get("name"),
                "languages": [l.get("name") for l in candidate.get("languages") or []],
                "suspiciousLanguage": suspicious_language(candidate),
                "reasons": rejections,
                "queue_reasons": reasons,
                "_candidate": candidate,
            })
    kinds = {}
    for row in rows:
        kinds.setdefault(row["downloadId"], set()).add(row["kind"])
    for row in rows:
        row["downloadKinds"] = sorted(kinds[row["downloadId"]])
    return rows


def build_file(arr, candidate, download_id, target_ids=None, languages=None, quality=None):
    entry = {
        "path": candidate["path"],
        "quality": quality if quality is not None else candidate["quality"],
        "languages": languages if languages is not None else candidate.get("languages") or [],
        "releaseGroup": candidate.get("releaseGroup"),
        "downloadId": download_id,
    }
    if arr["target_key"] == "movie":
        entry["movieId"] = target_ids if target_ids is not None else candidate["movie"]["id"]
    else:
        entry["seriesId"] = candidate["series"]["id"]
        entry["episodeIds"] = (target_ids if target_ids is not None
                               else [e["id"] for e in candidate["episodes"]])
    return entry


def resolve_language(arr, api_key, name):
    for language in api_get(arr, api_key, "/language"):
        if language.get("name", "").lower() == name.lower():
            return [{"id": language["id"], "name": language["name"]}]
    raise RuntimeError(f"langue inconnue de {arr['container']} : {name!r}")


def resolve_quality(arr, api_key, name):
    for definition in api_get(arr, api_key, "/qualitydefinition"):
        if definition["quality"]["name"].lower() == name.lower():
            return {"quality": definition["quality"],
                    "revision": {"version": 1, "real": 0, "isRepack": False}}
    raise RuntimeError(f"qualité inconnue de {arr['container']} : {name!r}")


def mixed_warning(kinds):
    """Consigne pour un téléchargement dont les fichiers n'appellent pas tous
    la même décision, None sinon."""
    if len(kinds) < 2:
        return None
    if {"importable", "assign"} & set(kinds):
        return "traiter d'abord les fichiers à importer, sans retirer ni purger l'entrée"
    if "deja" in kinds:
        return "retirer de la file sans toucher au torrent, jamais purger (fichiers en bibliothèque)"
    return None


def print_rows(rows, arr_name):
    order = {"importable": 0, "assign": 1, "deja": 2, "refuse": 3, "erreur": 4}
    labels = {"importable": "IMPORTABLE", "assign": "À RATTACHER",
              "deja": "DÉJÀ IMPORTÉ", "refuse": "REFUSÉ", "erreur": "ERREUR"}
    if not rows:
        print(f"{arr_name} : rien en attente d'import manuel")
        return
    print(f"{arr_name} : {len(rows)} fichier(s) en attente")
    for row in sorted(rows, key=lambda r: order.get(r["kind"], 9)):
        print(f"  [{labels[row['kind']]}] {row['title']} — {row['target']}")
        print(f"      downloadId={row['downloadId']} queueId={row.get('queueId')}"
              + (f" (une entrée de file par épisode : {','.join(map(str, row['queueIds']))})"
                 if len(row.get("queueIds") or []) > 1 else ""))
        if row["path"]:
            print(f"      {os.path.basename(row['path'])}")
        if row.get("quality"):
            print(f"      qualité={row['quality']} langue(s)={','.join(row['languages']) or '—'}"
                  + ("  ⚠ langue douteuse (tag FR dans le nom)" if row["suspiciousLanguage"] else ""))
        warning = mixed_warning(row["downloadKinds"])
        if warning:
            print(f"      ⚠ téléchargement mixte ({', '.join(labels[k] for k in row['downloadKinds'])}) : {warning}")
        for reason in row["reasons"]:
            print(f"      rejet : {reason}")
        for reason in row["queue_reasons"][:2]:
            print(f"      file  : {reason}")


def cmd_list(args, env):
    payload = {}
    errors = []
    for name, arr in ARRS.items():
        api_key = env.get(arr["key"])
        if not api_key:
            errors.append(f"{name} : {arr['key']} absent de arr/.env (voir `make api-keys`)")
            continue
        try:
            rows = collect(arr, api_key, args.download_id)
        except Exception as e:
            errors.append(f"{name} : {e}")
            continue
        payload[name] = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
        if not args.json:
            print_rows(rows, name)
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    for error in errors:
        print(f"ERREUR {error}", file=sys.stderr)
    return 1 if errors else 0


def cmd_apply(args, env):
    """N'importe QUE la catégorie « importable ». Les autres demandent une
    décision : les avaler ici reviendrait à écraser un épisode au hasard, à
    importer un pack explicitement refusé ou à réimporter un fichier déjà là."""
    errors, imported = [], 0
    for name, arr in ARRS.items():
        api_key = env.get(arr["key"])
        # Erreur, comme dans `list` et `assign` : un `continue` muet faisait
        # conclure « rien à importer » (exit 0) alors que l'arr n'avait même pas
        # été interrogé.
        if not api_key:
            errors.append(f"{name} : {arr['key']} absent de arr/.env (voir `make api-keys`)")
            continue
        try:
            rows = [r for r in collect(arr, api_key, args.download_id) if r["kind"] == "importable"]
        except Exception as e:
            errors.append(f"{name} : {e}")
            continue
        if args.by_id_only:
            # Langue douteuse exclue : elle demande un `assign --language` à
            # la main, pas un import en l'état.
            rows = [r for r in rows
                    if r["queue_reasons"]
                    and all(MATCHED_BY_ID.search(reason) for reason in r["queue_reasons"])
                    and not r["suspiciousLanguage"]]
        if not rows:
            continue
        files = [build_file(arr, r["_candidate"], r["downloadId"]) for r in rows]
        # Horodaté en mode cron : le journal n'a sinon aucune date.
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M ") if args.by_id_only else ""
        print(f"{stamp}{name} : {len(files)} fichier(s) à importer")
        for row in rows:
            print(f"  - {row['title']} — {row['target']}"
                  + ("   ⚠ langue détectée douteuse, voir `assign --language`" if row["suspiciousLanguage"] else ""))
        if args.dry_run:
            print("  (dry-run : rien envoyé)")
            continue
        try:
            result = api_post(arr, api_key, "/command",
                              {"name": "ManualImport", "importMode": "auto", "files": files})
            print(f"  commande {result.get('id')} : {result.get('status')}")
            imported += len(files)
        except Exception as e:
            errors.append(f"{name} : {e}")
    # Vaut aussi en dry-run : un silence complet se lit comme un échec du
    # script, pas comme « rien de la famille 1 en attente ».
    # Muet en mode cron : une ligne tous les quarts d'heure noierait le journal.
    if not imported and not errors and not args.by_id_only:
        print("rien à importer sans ambiguïté — voir `list` pour les autres familles")
    for error in errors:
        print(f"ERREUR {error}", file=sys.stderr)
    return 1 if errors else 0


def cmd_assign(args, env):
    """Force la cible d'un fichier que l'arr n'a pas su rattacher."""
    arr = ARRS[args.arr]
    api_key = env.get(arr["key"])
    if not api_key:
        print(f"ERREUR {arr['key']} absent de arr/.env", file=sys.stderr)
        return 1
    download_id = canonical_download_id(arr, api_key, args.download_id)
    candidates = api_get(arr, api_key,
                         f"/manualimport?downloadId={download_id}&filterExistingFiles=false")
    if args.path:
        candidates = [c for c in candidates if os.path.basename(c["path"]) == os.path.basename(args.path)]
    if len(candidates) != 1:
        print(f"ERREUR {len(candidates)} candidat(s) pour ce downloadId — préciser --path",
              file=sys.stderr)
        for c in candidates:
            print(f"  {os.path.basename(c['path'])}", file=sys.stderr)
        return 1
    candidate = candidates[0]
    languages = resolve_language(arr, api_key, args.language) if args.language else None
    quality = resolve_quality(arr, api_key, args.quality) if args.quality else None
    # Fichier sans résolution ni source dans son nom (« Unable to parse file ») :
    # l'arr ne propose aucune qualité et l'import planterait sur une clé absente.
    if quality is None and not candidate.get("quality"):
        print("ERREUR qualité non détectée sur ce fichier — préciser --quality "
              "(ex. celle du grab : `GET /api/v3/history/…?eventType=1`)", file=sys.stderr)
        return 1
    target = args.movie_id if arr["target_key"] == "movie" else args.episode_ids
    if target is None:
        print("ERREUR --episode-ids (sonarr) ou --movie-id (radarr) est requis", file=sys.stderr)
        return 1
    # seriesId vient du candidat : Sonarr le résout via l'historique du grab même
    # quand il échoue à trouver l'épisode. Absent = rien à quoi rattacher.
    if arr["target_key"] == "episodes" and not (candidate.get("series") or {}).get("id"):
        print("ERREUR série non résolue sur ce candidat — import manuel via l'UI",
              file=sys.stderr)
        return 1
    # Les ids d'épisodes sont globaux à Sonarr, pas relatifs à la série : une
    # faute de frappe (ou un id relevé sur une autre série) passait sans bruit et
    # l'import écrasait le fichier d'un épisode d'une AUTRE série, sous le
    # seriesId du candidat. Refus avant toute écriture, dry-run compris.
    if arr["target_key"] == "episodes":
        series_id = candidate["series"]["id"]
        known = {e["id"] for e in api_get(arr, api_key, f"/episode?seriesId={series_id}")}
        foreign = [i for i in target if i not in known]
        if foreign:
            print(f"ERREUR épisode(s) {','.join(map(str, foreign))} hors de la série "
                  f"{candidate['series'].get('title', series_id)} — voir "
                  f"`GET /api/v3/episode?seriesId={series_id}`", file=sys.stderr)
            return 1
    entry = build_file(arr, candidate, download_id, target_ids=target, languages=languages,
                       quality=quality)
    print(f"{os.path.basename(candidate['path'])} -> {arr['target_key']}={target}"
          + (f" langue={args.language}" if args.language else "")
          + (f" qualité={args.quality}" if args.quality else ""))
    if args.dry_run:
        print("(dry-run : rien envoyé)")
        return 0
    result = api_post(arr, api_key, "/command",
                      {"name": "ManualImport", "importMode": "auto", "files": [entry]})
    print(f"commande {result.get('id')} : {result.get('status')}")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Débloque les téléchargements terminés que Sonarr/Radarr refusent d'importer seuls.")
    sub = parser.add_subparsers(dest="command")

    p_list = sub.add_parser("list", help="diagnostique ce qui est coincé (défaut)")
    p_list.add_argument("--download-id", help="ne regarder que ce téléchargement")
    p_list.add_argument("--json", action="store_true", help="sortie machine")
    p_list.set_defaults(func=cmd_list)

    p_apply = sub.add_parser("apply", help="importe les fichiers sans rejet ni ambiguïté")
    p_apply.add_argument("--download-id", help="ne traiter que ce téléchargement")
    p_apply.add_argument("--dry-run", action="store_true")
    p_apply.add_argument("--by-id-only", action="store_true",
                         help="seulement les fichiers bloqués par « matched by ID » (mode cron)")
    p_apply.set_defaults(func=cmd_apply)

    p_assign = sub.add_parser("assign", help="force la cible d'un fichier non rattaché")
    p_assign.add_argument("arr", choices=sorted(ARRS))
    p_assign.add_argument("--download-id", required=True)
    p_assign.add_argument("--episode-ids", type=lambda s: [int(x) for x in s.split(",")],
                          help="sonarr : ids d'épisodes, séparés par des virgules")
    p_assign.add_argument("--movie-id", type=int, help="radarr : id du film")
    p_assign.add_argument("--path", help="nom du fichier si le téléchargement en contient plusieurs")
    p_assign.add_argument("--language", help="force la langue (ex. French) si la détection est fausse")
    p_assign.add_argument("--quality", help="force la qualité (ex. WEBDL-1080p) si l'arr n'en détecte "
                                            "aucune (nom de fichier non parsable)")
    p_assign.add_argument("--dry-run", action="store_true")
    p_assign.set_defaults(func=cmd_assign)

    args = parser.parse_args()
    if not args.command:
        args = parser.parse_args(["list"])
    env = load_env_file(os.path.join(REPO_ROOT, "arr", ".env"))
    return args.func(args, env)


if __name__ == "__main__":
    sys.exit(main())
