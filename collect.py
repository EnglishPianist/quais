#!/usr/bin/env python3
"""Collecte les voies des départs de Paris Montparnasse, Gare de Lyon et Austerlitz.

Interroge l'API publique Train Nomade (données SNCF SIRI Lite) et met à jour
un fichier par jour dans data/days/AAAA-MM-JJ.json. Lancé toutes les 10 min
par GitHub Actions. Aucune dépendance hors bibliothèque standard.
"""
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

STATIONS = {
    "87391003": "Paris Montparnasse",
    "87686006": "Paris Gare de Lyon",
    "87547000": "Paris Austerlitz",
}
API = "https://api.trainnomade.fr/gare/{}.json"
ROOT = Path(__file__).resolve().parent
DAYS = ROOT / "data" / "days"
NAMES = ROOT / "data" / "noms.json"
UA = "quais-predicteur/1.0 (projet perso, github)"


def fetch(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:  # réseau, JSON invalide…
            last = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"échec de {url}: {last}")


def is_hall(v):
    return v.lower().startswith("hall")


def merge(payload, store):
    """Fusionne une réponse de l'API dans le dictionnaire du jour. Renvoie le nb de changements."""
    now = int(payload.get("maintenant_s", 0))
    trains = store.setdefault("trains", {})
    changes = 0
    for p in payload.get("passages", []):
        if "d" not in p or str(p.get("s")) not in STATIONS:
            continue  # on ne garde que les départs de nos 3 gares
        key = f"{p['s']}|{p['n']}|{p['d']}"
        rec = trains.get(key)
        if rec is None:
            rec = trains[key] = {
                "s": str(p["s"]), "n": str(p["n"]), "d": int(p["d"]),
                "de": str(p.get("de", "")), "pr": p.get("pr", ""),
                "vu": now,
            }
            changes += 1
        v = str(p.get("v", "")).strip()
        if not v:
            continue
        if is_hall(v):
            if "hall" not in rec:
                rec["hall"], rec["t_hall"] = v, now
                changes += 1
        else:
            if rec.get("v") != v:
                rec.setdefault("hist", []).append([now, v])
                if "v" not in rec:
                    rec["t_voie"] = now
                rec["v"] = v
                changes += 1
    return changes


def main():
    url = API.format(",".join(STATIONS))
    try:
        payload = fetch(url)
    except RuntimeError as e:
        # On ne fait pas échouer le workflow : un raté de temps en temps est normal.
        print(f"AVERTISSEMENT : {e}", file=sys.stderr)
        return 0
    jour = payload.get("jour", "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", jour):
        print(f"AVERTISSEMENT : champ 'jour' inattendu : {jour!r}", file=sys.stderr)
        return 0

    DAYS.mkdir(parents=True, exist_ok=True)
    path = DAYS / f"{jour}.json"
    store = json.loads(path.read_text()) if path.exists() else {"jour": jour}
    n = merge(payload, store)
    path.write_text(json.dumps(store, ensure_ascii=False, separators=(",", ":"), sort_keys=True))

    # Garde un dictionnaire UIC -> nom de gare pour l'affichage des destinations.
    names = json.loads(NAMES.read_text()) if NAMES.exists() else {}
    before = len(names)
    names.update({str(k): v for k, v in (payload.get("noms") or {}).items()})
    if len(names) != before or not NAMES.exists():
        NAMES.write_text(json.dumps(names, ensure_ascii=False, indent=0, sort_keys=True))

    print(f"{jour} : {len(payload.get('passages', []))} passages, {n} changements, "
          f"{len(store.get('trains', {}))} départs suivis aujourd'hui")
    return 0


if __name__ == "__main__":
    sys.exit(main())
