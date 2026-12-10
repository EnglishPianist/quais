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
TOP = 6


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


def load_arrivals():
    arr = []
    for f in sorted(DAYS.glob("*.json")):
        try:
            day = json.loads(f.read_text())
            jour = date.fromisoformat(day["jour"])
        except Exception:
            continue
        for rec in day.get("arrivees", {}).values():
            if rec.get("v"):
                arr.append({**rec, "jour": jour})
    return arr


# Une rame qui arrive repart en général entre 15 min et 3 h plus tard, de la même voie.
ROTATION_MIN, ROTATION_MAX = 10 * 60, 180 * 60
OCCUPATION_MIN = 25   # voies prises par un autre départ à ± 25 min (hors trains couplés, ± 3 min)


def rotations(deps, arrs):
    """Apprend les liens arrivée -> départ (même rame) qui se répètent d'un jour à l'autre.

    Pour chaque départ dont la voie est connue, la rame est la dernière arrivée sur
    cette même voie avant le départ. Renvoie {gare: {n_depart: [n_arrivee, vus_ensemble, meme_voie]}}.
    """
    arr_by = defaultdict(list)
    for a in arrs:
        arr_by[(a["jour"], a["s"])].append(a)
    pairs, both = Counter(), Counter()
    for o in deps:
        if not o.get("v"):
            continue
        cands = arr_by.get((o["jour"], o["s"]), [])
        window = [a for a in cands if ROTATION_MIN <= o["d"] - a["a"] <= ROTATION_MAX]
        same = [a for a in window if a["v"] == o["v"]]
        if same:
            a = max(same, key=lambda a: a["a"])
            pairs[(o["s"], a["n"], o["n"])] += 1
        for a in window:
            both[(o["s"], a["n"], o["n"])] += 1
    out = defaultdict(dict)
    for (s, na, nd), k in pairs.items():
        b = both[(s, na, nd)]
        if k >= 2 and k / b >= 0.5:
            cur = out[s].get(nd)
            if cur is None or k > cur[2]:
                out[s][nd] = [na, b, k]
    return out


def normalise(counter):
    tot = sum(counter.values())
    return {k: v / tot for k, v in counter.items()} if tot else {}


def top(dist, n=TOP):
    return [[k, round(p, 2)] for k, p in sorted(dist.items(), key=lambda kv: -kv[1])[:n] if p >= 0.005]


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


def build(obs, today=None, arrs=()):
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

    rots = rotations(with_voie, list(arrs))
    model["occupation_min"] = OCCUPATION_MIN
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
                         "par_jour": {str(t): {"voies": top(d, 6), "halls": with_halls(d)[:1]} for t, d in pj.items()}
                                      if len(set(POIDS_JOUR.get(s, (1, 1, 1)))) > 1 else {}}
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
                "par_jour": {str(t): {"voies": top(d, 6), "halls": with_halls(d)[:1]} for t, d in pj.items()}
                            if len(set(POIDS_JOUR.get(s, (1, 1, 1)))) > 1 else {},
            }

        model["gares"][s] = {
            "nom": sname,
            "nb": len(mine),
            "halls": hall_of,
            "delai_affichage_min": round(statistics.median(delais)) if delais else None,
            "part_changements_voie": round(changements / len(mine), 3) if mine else None,
            "trains": trains,
            "rotations": rots.get(s, {}),
            "destinations": dests,
        }
    return model


def calibration(obs, arrs, jours=10):
    """Validation glissante : prédit chacun des derniers jours avec les jours d'avant,
    et mesure le taux réel de réussite selon la probabilité annoncée."""
    with_voie = [o for o in obs if o.get("v")]
    days = sorted({o["jour"] for o in with_voie})[-jours:]
    pts = defaultdict(list)
    for d in days:
        prev = [o for o in obs if o["jour"] < d]
        if len({o["jour"] for o in prev}) < 3:
            continue
        m = build(prev, today=d, arrs=[a for a in arrs if a["jour"] < d])
        wd = str(d.weekday())
        today_known = [o for o in with_voie if o["jour"] == d]
        for o in today_known:
            g = m["gares"][o["s"]]
            e = g["trains"].get(o["n"]) or g["destinations"].get(o["de"])
            if not e:
                continue
            occ = {x["v"] for x in today_known if x is not o and x["s"] == o["s"]
                   and 3 * 60 < abs(x["d"] - o["d"]) <= OCCUPATION_MIN * 60}
            pj = e["par_jour"].get(wd) or e
            voies = [(v, p) for v, p in pj["voies"] if v not in occ]
            tot = sum(p for _, p in voies) or 1
            voies = [(v, p / tot) for v, p in voies]
            if voies:
                pts[(o["s"], "top3")].append((sum(p for _, p in voies[:3]), o["v"] in [v for v, _ in voies[:3]]))
                pts[(o["s"], "top1")].append((voies[0][1], voies[0][0] == o["v"]))
            halls = pj["halls"] or e["halls"]
            if halls and o["v"] in g["halls"]:
                pts[(o["s"], "hall")].append((halls[0][1], halls[0][0] == g["halls"][o["v"]]))
    out = defaultdict(dict)
    for (s, k), lst in pts.items():
        out[s][k] = table(lst)
    return out


def table(points, bins=5):
    """[(proba annoncée, réussi)] -> [[proba max du groupe, taux réel], ...], croissant."""
    points = sorted(points)
    if len(points) < 20:
        return []
    size = len(points) / bins
    groups = [points[int(i * size):int((i + 1) * size)] for i in range(bins)]
    res = [[round(g[-1][0], 3), sum(h for _, h in g) / len(g), len(g)] for g in groups if g]
    # taux croissants (regroupe les groupes voisins qui s'inversent)
    i = 0
    while i < len(res) - 1:
        if res[i][1] > res[i + 1][1]:
            n = res[i][2] + res[i + 1][2]
            res[i:i + 2] = [[res[i + 1][0], (res[i][1] * res[i][2] + res[i + 1][1] * res[i + 1][2]) / n, n]]
            i = max(i - 1, 0)
        else:
            i += 1
    return [[p, round(r, 3)] for p, r, _ in res]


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
    obs, arrs = load_observations(), load_arrivals()
    model = build(obs, arrs=arrs)
    model["calibration"] = calibration(obs, arrs)
    model["nb_arrivees"] = len(arrs)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(model, ensure_ascii=False, separators=(",", ":")))
    print(f"Modèle : {model['nb_observations']} départs avec voie, "
          f"{sum(len(g['trains']) for g in model['gares'].values())} numéros de train.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
