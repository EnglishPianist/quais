"""Test de bout en bout : simule plusieurs relevés sur plusieurs jours."""
import json, random, sys, tempfile
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect, build_model

def payload(jour, now, passages):
    return {"jour": jour, "maintenant_s": now, "noms": {"87751008": "Marseille Saint-Charles", "87756056": "Nice"}, "passages": passages}

def run():
    tmp = Path(tempfile.mkdtemp())
    collect.DAYS = build_model.DAYS = tmp / "days"
    collect.NAMES = build_model.NAMES = tmp / "noms.json"
    collect.DAYS.mkdir()
    random.seed(1)
    today = date(2026, 11, 27)
    for k in range(20):
        jour = (today - timedelta(days=k)).isoformat()
        store = {"jour": jour}
        v6107 = random.choice(["K"] * 8 + ["L", "J"])      # train régulier, Hall 1
        v7885 = random.choice(["15"] * 6 + ["17", "19"])   # Hall 2
        base = [{"n": "6107", "d": 34680, "s": "87686006", "de": "87751008", "pr": "highSpeedRail"},
                {"n": "7885", "d": 34920, "s": "87686006", "de": "87756056", "pr": "highSpeedRail"},
                {"n": "1", "a": 34000, "s": "87686006", "de": "87686006"},          # arrivée : ignorée
                {"n": "9", "d": 34000, "s": "99999999", "de": "1"}]                  # autre gare : ignorée
        # relevé 1 : rien ; relevé 2 : hall ; relevé 3 : voie exacte
        collect.merge(collect.from_trainnomade(json.dumps(payload(jour, 32400, [dict(b) for b in base])))[0][jour][1], 32400, store)
        collect.merge(collect.from_trainnomade(json.dumps(payload(jour, 33000, [dict(base[0], v="Hall 1"), dict(base[1], v="Hall 2")])))[0][jour][1], 33000, store)
        collect.merge(collect.from_trainnomade(json.dumps(payload(jour, 33480, [dict(base[0], v=v6107), dict(base[1], v=v7885)])))[0][jour][1], 33480, store)
        collect.merge(collect.from_trainnomade(json.dumps(payload(jour, 33600, [dict(base[0], v=v6107), dict(base[1], v=v7885)])))[0][jour][1], 33600, store)
        (collect.DAYS / f"{jour}.json").write_text(json.dumps(store))
        collect.NAMES.write_text(json.dumps({"87751008": "Marseille Saint-Charles", "87756056": "Nice"}))
    day = json.loads((collect.DAYS / f"{today}.json").read_text())
    assert len(day["trains"]) == 2, day
    r = day["trains"]["87686006|6107|34680"]
    assert r["hall"] == "Hall 1" and r["t_hall"] == 33000 and r["t_voie"] == 33480 and len(r["hist"]) == 1, r

    m = build_model.build(build_model.load_observations(), today=today)
    g = m["gares"]["87686006"]
    t = g["trains"]["6107"]
    assert t["nb"] == 20 and t["voies"][0][0] == "K" and t["voies"][0][1] > 0.6, t
    assert t["halls"][0][0] == "Hall 1" and t["halls"][0][1] > 0.95, t
    assert g["halls"]["15"] == "Hall 2" and g["halls"]["K"] == "Hall 1"
    assert g["delai_affichage_min"] == 22, g["delai_affichage_min"]
    assert abs(sum(p for _, p in g["destinations"]["87751008"]["voies"]) - 1) < 0.05
    assert m["gares"]["87391003"]["nb"] == 0
    print("OK", json.dumps(t, ensure_ascii=False))
    out = Path(tempfile.gettempdir()) / "model_exemple.json"
    out.write_text(json.dumps(m, ensure_ascii=False))

run()
