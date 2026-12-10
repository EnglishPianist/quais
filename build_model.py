#!/usr/bin/env python3
"""Construit docs/model.json à partir des relevés de data/days/.

Pour chaque gare :
  - par numéro de train : probabilité de chaque voie (observations récentes
    pondérées davantage), lissée vers la distribution de la destination quand
    le train a peu d'historique ;
  - par destination : distribution des voies (repli pour un train inconnu) ;
  - correspondance voie -> hall (apprise quand le tableau affiche "Hall 1/2"
    avant la voie exacte) ;
  - délai médian entre l'affichage de la voie et le départ.

Usage : python build_model.py [--si-plus-vieux SECONDES]
"""
import json
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from collect import STATIONS

ROOT = Path(__file__).resolve().parent
DAYS = ROOT / "data" / "days"
NAMES = ROOT / "data" / "noms.json"
OUT = ROOT / "docs" / "model.json"

DEMI_VIE_JOURS = 30   # une observation de 30 jours pèse moitié moins qu'une d'aujourd'hui
LISSAGE = 5.0         # poids (en "observations") de la distribution de la destination
# Gare de Lyon : voies à lettres = Hall 1, voies à numéros = Hall 2 (vérifié sur les relevés).
HALL_RULES = {"87686006": lambda v: "Hall 1" if v.isalpha() else "Hall 2"}
# Poids d'une observation selon le jour : même jour de la semaine, même type
# (semaine / week-end), autre type. Réglés par validation sur les relevés.
# Gare de Lyon : aucun effet mesuré (voies attribuées au jour le jour) -> poids égaux.
POIDS_JOUR = {"87391003": (3.0, 1.5, 0.5), "87547000": (3.0, 1.5, 0.5), "87686006": (1.0, 1.0, 1.0)}
DELAI_MAX_MIN = 180   # au-delà, la voie était connue d'avance (planifiée), pas « affichée »
TOP = 5


def load_observations():
    obs = []
    for f in sorted(DAYS.glob("*.json")):
        try:
            day = json.loads(f.read_text())
            jour = date.fromisoformat(day["jour"])
        except Exception as e:
            print(f"ignoré {f.name}: {e}", file=sys.stderr)
            continue
        for rec in day.get("trains", {}).values():
            rec = dict(rec)
            rec["jour"] = jour
            obs.append(rec)
    return obs


def normalise(counter):
    tot = sum(counter.values())
    return {k: v / tot for k, v in counter.items()} if tot else {}


def top(dist, n=TOP):
    return [[k, round(p, 3)] for k, p in sorted(dist.items(), key=lambda kv: -kv[1])[:n]]


def type_jour(wd):
    return wd >= 5  # True = week-end


def facteur(wd_obs, wd_cible, poids):
    if wd_obs == wd_cible:
        return poids[0]
    return poids[1] if type_jour(wd_obs) == type_jour(wd_cible) else poids[2]


def lisse(c, base):
    n = sum(c.values())
    return {v: (c.get(v, 0) + LISSAGE * base.get(v, 0)) / (n + LISSAGE) for v in set(c) | set(base)}


def par_jour(items, base_for, poids=(1.0, 1.0, 1.0)):
    """items : [(jour_semaine, voie, poids)] -> {jour_semaine: distribution lissée}"""
    out = {}
    for t in range(7):
        c = Counter()
        for wd, v, w in items:
            c[v] += w * facteur(wd, t, poids)
        out[t] = lisse(c, base_for(t))
    return out


def build(obs, today=None):
    today = today or date.today()
    names = json.loads(NAMES.read_text()) if NAMES.exists() else {}
    model = {
        "genere": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "nb_observations": 0,
        "premier_jour": None,
        "dernier_jour": None,
        "noms": {},
        "gares": {},
    }
    with_voie = [o for o in obs if o.get("v")]
    model["nb_observations"] = len(with_voie)
    if with_voie:
        model["premier_jour"] = min(o["jour"] for o in with_voie).isoformat()
        model["dernier_jour"] = max(o["jour"] for o in with_voie).isoformat()

    for s, sname in STATIONS.items():
        mine = [o for o in with_voie if o["s"] == s]
        train_c = defaultdict(Counter)
        dest_c = defaultdict(Counter)
        station_c = Counter()
        train_hist = defaultdict(list)
        train_items = defaultdict(list)
        dest_items = defaultdict(list)
        station_items = []
        train_info = {}
        hall_pairs = defaultdict(Counter)
        delais = []
        changements = 0

        for o in mine:
            age = (today - o["jour"]).days
            w = 0.5 ** (max(age, 0) / DEMI_VIE_JOURS)
            v = o["v"]
            train_c[o["n"]][v] += w
            dest_c[o["de"]][v] += w
            station_c[v] += w
            wd = o["jour"].weekday()
            train_items[o["n"]].append((wd, v, w))
            dest_items[o["de"]].append((wd, v, w))
            station_items.append((wd, v, w))
            train_hist[o["n"]].append((o["jour"].isoformat(), v))
            train_info[o["n"]] = (o["d"], o["de"], o.get("pr", ""))
            if o.get("hall"):
                hall_pairs[v][o["hall"]] += 1
            if o.get("t_voie") is not None and 0 <= o["d"] - o["t_voie"] <= DELAI_MAX_MIN * 60:
                delais.append((o["d"] - o["t_voie"]) / 60)
            if len(o.get("hist", [])) > 1:
                changements += 1

        hall_of = {v: c.most_common(1)[0][0] for v, c in hall_pairs.items()}
        if s in HALL_RULES:
            rule = HALL_RULES[s]
            hall_of.update({o["v"]: rule(o["v"]) for o in mine})
        station_p = normalise(station_c)
        station_j = {t: normalise(Counter({v: p for v, p in d.items()}))
                     for t, d in par_jour(station_items, lambda t: {}, POIDS_JOUR.get(s, (1, 1, 1))).items()}

        def with_halls(dist):
            h = Counter()
            for v, p in dist.items():
                if v in hall_of:
                    h[hall_of[v]] += p
            return top(dict(h), 3) if h else []

        dests, dest_full = {}, {}
        for de, c in dest_c.items():
            # la destination elle-même est lissée vers la gare entière
            n = sum(c.values())
            p = {v: (c.get(v, 0) + LISSAGE * station_p.get(v, 0)) / (n + LISSAGE)
                 for v in set(c) | set(station_p)}
            dest_full[de] = p
            pj = par_jour(dest_items[de], lambda t: station_j[t], POIDS_JOUR.get(s, (1, 1, 1)))
            dest_full[(de, "j")] = pj
            dests[de] = {"voies": top(p), "halls": with_halls(p), "poids": round(n, 2),
                         "par_jour": {str(t): {"voies": top(d, 3), "halls": with_halls(d)[:1]} for t, d in pj.items()}}
            names_de = names.get(de)
            if names_de:
                model["noms"][de] = names_de

        trains = {}
        for n_train, c in train_c.items():
            d, de, pr = train_info[n_train]
            base = dest_full.get(de) or station_p
            n = sum(c.values())
            p = {v: (c.get(v, 0) + LISSAGE * base.get(v, 0)) / (n + LISSAGE)
                 for v in set(c) | set(base)}
            hist = sorted(train_hist[n_train], reverse=True)
            dj = dest_full.get((de, "j"))
            pj = par_jour(train_items[n_train], lambda t: dj[t] if dj else station_j[t], POIDS_JOUR.get(s, (1, 1, 1)))
            trains[n_train] = {
                "d": d, "de": de, "pr": pr,
                "nb": len(hist),
                "voies": top(p),
                "halls": with_halls(p),
                "derniers": hist[:8],
                "par_jour": {str(t): {"voies": top(d, 3), "halls": with_halls(d)[:1]} for t, d in pj.items()},
            }

        model["gares"][s] = {
            "nom": sname,
            "nb": len(mine),
            "halls": hall_of,
            "delai_affichage_min": round(statistics.median(delais)) if delais else None,
            "part_changements_voie": round(changements / len(mine), 3) if mine else None,
            "trains": trains,
            "destinations": dests,
        }
    return model


def main():
    if "--si-plus-vieux" in sys.argv and OUT.exists():
        age_max = int(sys.argv[sys.argv.index("--si-plus-vieux") + 1])
        try:
            genere = datetime.fromisoformat(json.loads(OUT.read_text())["genere"])
            if (datetime.now(timezone.utc) - genere).total_seconds() < age_max:
                print("Modèle récent, pas de recalcul.")
                return 0
        except Exception:
            pass
    model = build(load_observations())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(model, ensure_ascii=False, separators=(",", ":")))
    print(f"Modèle : {model['nb_observations']} départs avec voie, "
          f"{sum(len(g['trains']) for g in model['gares'].values())} numéros de train.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
