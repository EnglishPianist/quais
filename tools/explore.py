#!/usr/bin/env python3
"""Exploration ponctuelle des flux SNCF (SIRI Lite ET, GTFS) : écrit des échantillons dans explore/."""
import csv, io, json, sys, urllib.request, zipfile
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "explore"
OUT.mkdir(exist_ok=True)
UICS = ["87391003", "87686006", "87547000"]
SIRI = "https://proxy.transport.data.gouv.fr/resource/sncf-siri-lite-estimated-timetable"
GTFS = "https://eu.ftp.opendatasoft.com/sncf/plandata/export-opendata-sncf-gtfs.zip"

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "quais-predicteur/1.0", "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.headers, r.read()

def schema(x, depth=0):
    if depth > 14: return "…"
    if isinstance(x, dict): return {k: schema(v, depth + 1) for k, v in x.items()}
    if isinstance(x, list): return [schema(x[0], depth + 1), f"(liste de {len(x)})"] if x else []
    s = str(x); return s[:60]

def find(x, pred, path="", hits=None, limit=4):
    hits = [] if hits is None else hits
    if len(hits) >= limit: return hits
    if isinstance(x, dict):
        if pred(x): hits.append((path, x)); return hits
        for k, v in x.items(): find(v, pred, f"{path}/{k}", hits, limit)
    elif isinstance(x, list):
        for i, v in enumerate(x): find(v, pred, f"{path}[{i}]", hits, limit)
    return hits

log = []
try:
    h, body = get(SIRI)
    log.append(f"SIRI: {len(body)} octets, content-type={h.get('Content-Type')}")
    (OUT / "siri_debut.txt").write_text(body[:3000].decode("utf-8", "replace"))
    data = json.loads(body)
    (OUT / "siri_schema.json").write_text(json.dumps(schema(data), ensure_ascii=False, indent=1))
    txt = json.dumps(data)
    log.append("SIRI occurrences UIC: " + ", ".join(f"{u}={txt.count(u)}" for u in UICS))
    def is_journey(d):
        s = json.dumps(d)
        return any(u in s for u in UICS) and any("Call" in k for k in d)
    hits = find(data, is_journey, limit=3)
    (OUT / "siri_exemples.json").write_text(json.dumps([{"path": p, "journey": j} for p, j in hits], ensure_ascii=False, indent=1)[:200000])
    # tous les noms de champs contenant Quay/Platform
    keys = set()
    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if any(t in k.lower() for t in ("quay", "platform", "voie", "track")): keys.add(f"{k}={str(v)[:40]}")
                walk(v)
        elif isinstance(x, list):
            for v in x[:2000]: walk(v)
    walk(data)
    (OUT / "siri_champs_quai.txt").write_text("\n".join(sorted(keys)[:300]))
except Exception as e:
    log.append(f"SIRI ERREUR: {e!r}")

try:
    h, body = get(GTFS)
    log.append(f"GTFS: {len(body)} octets")
    z = zipfile.ZipFile(io.BytesIO(body))
    lines = []
    for n in z.namelist():
        with z.open(n) as f:
            head = [f.readline().decode("utf-8-sig", "replace").rstrip() for _ in range(4)]
        lines.append(f"== {n} ({z.getinfo(n).file_size} o)\n" + "\n".join(head))
    (OUT / "gtfs_fichiers.txt").write_text("\n\n".join(lines))
    stops = list(csv.DictReader(io.TextIOWrapper(z.open("stops.txt"), "utf-8-sig")))
    ours = [s for s in stops if any(u[:7] in s.get("stop_id", "") or u in s.get("stop_id", "") for u in UICS)]
    (OUT / "gtfs_nos_arrets.json").write_text(json.dumps(ours, ensure_ascii=False, indent=1))
    ids = {s["stop_id"] for s in ours}
    st = [r for r in csv.DictReader(io.TextIOWrapper(z.open("stop_times.txt"), "utf-8-sig")) if r["stop_id"] in ids]
    log.append(f"GTFS: {len(ours)} arrêts chez nous, {len(st)} stop_times")
    tids = {r["trip_id"] for r in st[:40]}
    trips = [t for t in csv.DictReader(io.TextIOWrapper(z.open("trips.txt"), "utf-8-sig")) if t["trip_id"] in tids]
    (OUT / "gtfs_exemples.json").write_text(json.dumps({"stop_times": st[:40], "trips": trips}, ensure_ascii=False, indent=1))
except Exception as e:
    log.append(f"GTFS ERREUR: {e!r}")

(OUT / "journal.txt").write_text("\n".join(log))
print("\n".join(log))
