#!/usr/bin/env python3
"""Construit docs/horaires.json : départs théoriques des 3 gares pour les prochains jours.

Source : GTFS SNCF (TGV, Intercités, TER ; pas de Transilien), mis à jour
quotidiennement par la SNCF. Le numéro de train est dans trip_headsign.
Lancé une fois par jour par GitHub Actions.

Usage : python build_schedule.py [chemin_gtfs.zip]
"""
import csv
import io
import json
import sys
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from collect import STATIONS, UA

GTFS_URLS = [
    "https://eu.ftp.opendatasoft.com/sncf/plandata/Export_OpenData_SNCF_GTFS_NewTripId.zip",
    "https://eu.ftp.opendatasoft.com/sncf/plandata/export-opendata-sncf-gtfs.zip",
]
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs" / "horaires.json"
JOURS = 14

TYPES = {"TGV INOUI": "highSpeedRail", "OUIGO": "highSpeedRail", "Lyria": "highSpeedRail",
         "INTERCITES": "longDistance", "Train TER": "regionalRail"}


def uic_of(stop_id):
    tail = stop_id.rsplit("-", 1)[-1]
    if tail.startswith("StopArea:OCE"):
        tail = tail[len("StopArea:OCE"):]
    return tail[-8:] if tail[-8:].isdigit() else ""


def product_of(stop_id):
    body = stop_id.split("OCE", 1)[-1].rsplit("-", 1)[0]
    for k, v in TYPES.items():
        if k.lower() in body.lower():
            return v
    return ""


def secs(hms):
    h, m, s = (int(x) for x in hms.split(":"))
    return h * 3600 + m * 60 + s


def rows(z, name):
    return csv.DictReader(io.TextIOWrapper(z.open(name), "utf-8-sig"))


def build(z, today=None, jours=JOURS):
    today = today or date.today()
    names = {}
    for s in rows(z, "stops.txt"):
        u = uic_of(s["stop_id"])
        if u and u not in names:
            names[u] = s["stop_name"]

    deps = {}   # trip_id -> (uic, d, product)
    last = {}   # trip_id -> (seq, uic)
    for r in rows(z, "stop_times.txt"):
        u = uic_of(r["stop_id"])
        seq = int(r["stop_sequence"] or 0)
        t = r["trip_id"]
        if t not in last or seq > last[t][0]:
            last[t] = (seq, u)
        if u in STATIONS and r.get("pickup_type", "0") != "1" and r["departure_time"]:
            deps[t] = (u, secs(r["departure_time"]), product_of(r["stop_id"]))

    trips = {}
    for t in rows(z, "trips.txt"):
        if t["trip_id"] in deps:
            trips[t["trip_id"]] = (t["service_id"], t["trip_headsign"].strip())

    window = {(today + timedelta(days=i)).strftime("%Y%m%d") for i in range(jours)}
    services = {}
    for c in rows(z, "calendar_dates.txt"):
        if c["date"] in window:
            services.setdefault(c["service_id"], set())
            if c["exception_type"] == "1":
                services[c["service_id"]].add(c["date"])
            else:
                services[c["service_id"]].discard(c["date"])

    out = {}
    for tid, (service, num) in trips.items():
        u, d, pr = deps[tid]
        de = last[tid][1]
        if de == u or not num:
            continue  # terminus chez nous : pas un départ
        for ymd in services.get(service, ()):
            # un départ à 24:30 appartient au lendemain
            day = datetime.strptime(ymd, "%Y%m%d").date() + timedelta(days=d // 86400)
            out.setdefault(day.isoformat(), {}).setdefault(u, set()).add((num, d % 86400, de, pr))

    used = {de for g in out.values() for lst in g.values() for _, _, de, _ in lst}
    return {
        "genere": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "noms": {u: names[u] for u in used if u in names},
        "jours": {j: {u: sorted(map(list, lst), key=lambda x: x[1]) for u, lst in g.items()}
                  for j, g in sorted(out.items())},
    }


def coverage(z):
    dates = [c["date"] for c in rows(z, "calendar_dates.txt") if c["exception_type"] == "1"]
    return (min(dates), max(dates)) if dates else ("", "")


def main():
    if len(sys.argv) > 1:
        candidates = [(sys.argv[1], Path(sys.argv[1]).read_bytes())]
    else:
        candidates = []
        for url in GTFS_URLS:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=180) as r:
                    candidates.append((url, r.read()))
            except Exception as e:
                print(f"AVERTISSEMENT : {url} : {e}", file=sys.stderr)
    today = date.today().strftime("%Y%m%d")
    best = None
    for url, data in candidates:
        z = zipfile.ZipFile(io.BytesIO(data))
        lo, hi = coverage(z)
        print(f"{url} : {len(data)} octets, dates {lo} -> {hi}")
        if hi >= today and (best is None or hi > best[1]):
            best = (z, hi)
    if best is None:
        print("Aucun GTFS ne couvre les jours à venir : horaires.json inchangé.", file=sys.stderr)
        return 0
    model = build(best[0])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(model, ensure_ascii=False, separators=(",", ":")))
    n = sum(len(l) for g in model["jours"].values() for l in g.values())
    print(f"Horaires : {n} départs sur {len(model['jours'])} jours.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
