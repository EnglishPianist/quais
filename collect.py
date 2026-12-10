#!/usr/bin/env python3
"""Collecte les voies des départs de Paris Montparnasse, Gare de Lyon et Austerlitz.

Deux sources, lues à chaque passage (toutes les 10 min via GitHub Actions) :
  - « tn »   : API publique Train Nomade (fenêtre d'environ 3 h 30) ;
  - « siri » : flux SIRI Lite Estimated Timetable de la SNCF (trains des
               60 prochaines minutes), en direct depuis transport.data.gouv.fr.
Train Nomade repose lui-même sur ce flux SNCF : la seconde source sert surtout
de secours et élargit un peu la couverture. Si une source tombe, l'autre suffit.

Chaque départ est enregistré dans data/days/AAAA-MM-JJ.json. Bibliothèque
standard uniquement.
"""
import io
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

STATIONS = {
    "87391003": "Paris Montparnasse",
    "87686006": "Paris Gare de Lyon",
    "87547000": "Paris Austerlitz",
}
TN_API = "https://api.trainnomade.fr/gare/{}.json"
SIRI_URL = "https://proxy.transport.data.gouv.fr/resource/sncf-siri-lite-estimated-timetable"
PARIS = ZoneInfo("Europe/Paris")
ROOT = Path(__file__).resolve().parent
DAYS = ROOT / "data" / "days"
NAMES = ROOT / "data" / "noms.json"
UA = "quais-predicteur/1.0 (projet perso, github)"


def fetch(url, tries=3, timeout=60):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # réseau, délai…
            last = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"échec de {url}: {last}")


def is_hall(v):
    return v.lower().startswith("hall")


def seconds(dt):
    return dt.hour * 3600 + dt.minute * 60 + dt.second


def seconds_since(day, dt):
    """Secondes écoulées depuis minuit du jour `day` (peut dépasser 86400 ou être négatif)."""
    midnight = datetime.combine(day, datetime.min.time(), PARIS)
    return int((dt - midnight).total_seconds())


# ---------------------------------------------------------------- sources

def from_trainnomade(raw):
    """-> {jour: (now_s, [passages])}, noms"""
    payload = json.loads(raw)
    jour = payload.get("jour", "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", jour):
        raise ValueError(f"champ 'jour' inattendu : {jour!r}")
    passages = []
    for p in payload.get("passages", []):
        if str(p.get("s")) not in STATIONS:
            continue
        base = {"s": str(p["s"]), "n": str(p["n"]), "pr": p.get("pr", ""), "v": str(p.get("v", "")).strip()}
        if "d" in p:
            passages.append({**base, "d": int(p["d"]), "de": str(p.get("de", ""))})
        elif "a" in p:  # arrivée : sert à suivre la rame qui repartira
            passages.append({**base, "a": int(p["a"]), "o": str(p.get("o", ""))})
    now = int(payload.get("maintenant_s", 0))
    return {jour: (now, passages)}, {str(k): v for k, v in (payload.get("noms") or {}).items()}


def from_siri(raw):
    """Lit le XML SIRI Lite ET. -> {jour: (now_s, [passages])}, noms"""
    ns = ""
    by_day, names = {}, {}
    now_dt = datetime.now(PARIS)
    for ev, el in ET.iterparse(io.BytesIO(raw), events=("start", "end")):
        tag = el.tag.split("}")[-1]
        if ev == "start":
            if not ns and "}" in el.tag:
                ns = el.tag.split("}")[0] + "}"
            continue
        if tag == "ResponseTimestamp" and el.text:
            try:
                now_dt = datetime.fromisoformat(el.text.replace("Z", "+00:00")).astimezone(PARIS)
            except ValueError:
                pass
        if tag != "EstimatedVehicleJourney":
            continue
        n = el.findtext(f".//{ns}TrainNumberRef") or ""
        de = el.findtext(f"{ns}DestinationRef") or ""
        orig = el.findtext(f"{ns}OriginRef") or ""
        dname = el.findtext(f"{ns}DestinationName")
        if de and dname:
            names[de] = dname
        cat = el.findtext(f"{ns}ProductCategoryRef") or ""
        m = re.search(r"::(\w+)::", cat)
        pr = m.group(1) if m else ""
        for call in el.iter():
            ctag = call.tag.split("}")[-1]
            if ctag not in ("RecordedCall", "EstimatedCall"):
                continue
            ref = call.findtext(f"{ns}StopPointRef") or ""
            uic = ref.rsplit(":", 1)[-1]
            aimed_d = call.findtext(f"{ns}AimedDepartureTime")
            aimed_a = call.findtext(f"{ns}AimedArrivalTime")
            if uic not in STATIONS or not n or not (aimed_d or aimed_a):
                continue
            if aimed_d:
                dt = datetime.fromisoformat(aimed_d).astimezone(PARIS)
                v = (call.findtext(f"{ns}DeparturePlatformName") or "").strip()
                rec = {"s": uic, "n": n, "d": seconds(dt), "de": de, "pr": pr, "v": v}
            else:  # terminus chez nous : une arrivée
                dt = datetime.fromisoformat(aimed_a).astimezone(PARIS)
                v = (call.findtext(f"{ns}ArrivalPlatformName") or "").strip()
                rec = {"s": uic, "n": n, "a": seconds(dt), "o": orig, "pr": pr, "v": v}
            day = dt.date()
            by_day.setdefault(day.isoformat(), [seconds_since(day, now_dt), []])[1].append(rec)
        el.clear()
    return {k: (v[0], v[1]) for k, v in by_day.items()}, names


# ---------------------------------------------------------------- fusion

def merge(passages, now, store, src="tn"):
    """Fusionne des départs dans le dictionnaire du jour. Renvoie le nb de changements."""
    trains = store.setdefault("trains", {})
    arrivees = store.setdefault("arrivees", {})
    changes = 0
    for p in passages:
        if "a" in p:
            key = f"{p['s']}|{p['n']}|{p['a']}"
            rec = arrivees.setdefault(key, {"s": p["s"], "n": p["n"], "a": p["a"], "o": p.get("o", ""), "pr": p.get("pr", "")})
            v = p.get("v", "")
            if v and not is_hall(v) and rec.get("v") != v:
                rec["v"] = v
                changes += 1
            continue
        key = f"{p['s']}|{p['n']}|{p['d']}"
        rec = trains.get(key)
        if rec is None:
            rec = trains[key] = {"s": p["s"], "n": p["n"], "d": p["d"],
                                 "de": p.get("de", ""), "pr": p.get("pr", ""), "vu": now}
            changes += 1
        srcs = rec.setdefault("src", [])
        if src not in srcs:
            srcs.append(src)
            changes += 1
        v = p.get("v", "")
        if not v:
            continue
        if is_hall(v):
            if "hall" not in rec:
                rec["hall"], rec["t_hall"] = v, now
                changes += 1
            continue
        vs = rec.setdefault("vs", {})
        if vs.get(src) != v:
            vs[src] = v
            changes += 1
        if rec.get("v") != v:
            rec.setdefault("hist", []).append([now, v, src])
            if "v" not in rec:
                rec["t_voie"] = now
            rec["v"] = v
            changes += 1
    return changes


def main():
    results, names, ok = {}, {}, []
    for src, url, parse in (("tn", TN_API.format(",".join(STATIONS)), from_trainnomade),
                            ("siri", SIRI_URL, from_siri)):
        try:
            days, nm = parse(fetch(url))
            results[src] = days
            names.update(nm)
            ok.append(src)
        except Exception as e:
            # Pas d'échec du workflow : un raté de temps en temps est normal.
            print(f"AVERTISSEMENT [{src}] : {e}", file=sys.stderr)
    if not ok:
        return 0

    DAYS.mkdir(parents=True, exist_ok=True)
    stats = []
    jours = sorted({j for days in results.values() for j in days})
    for jour in jours:
        path = DAYS / f"{jour}.json"
        store = json.loads(path.read_text()) if path.exists() else {"jour": jour}
        n = 0
        for src, days in results.items():
            if jour in days:
                now, passages = days[jour]
                n += merge(passages, now, store, src)
        if n:
            path.write_text(json.dumps(store, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
        stats.append(f"{jour} : {n} changements, {len(store.get('trains', {}))} départs suivis")

    known = json.loads(NAMES.read_text()) if NAMES.exists() else {}
    if any(known.get(k) != v for k, v in names.items()):
        known.update(names)
        NAMES.write_text(json.dumps(known, ensure_ascii=False, indent=0, sort_keys=True))

    print(f"sources OK : {', '.join(ok)} | " + " | ".join(stats))
    return 0


if __name__ == "__main__":
    sys.exit(main())
