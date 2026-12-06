"""Tertiary-student fare from every stop to a campus's fare zone.

Usage: python fares.py <cache_dir> <bundle.json> <out_json> [--campus <id>]

Fares: https://at.govt.nz/bus-train-ferry/fares-and-discounts/bus-and-train-fares
(checked 2026-12-06, page last updated 17/11/2026). Tertiary AT HOP = 40% off adult,
single journeys charged at most 4 zones, $50 rolling 7-day cap on AT HOP.
Zones: AT open data "Fare Zones" feature service, layer 1. Polygons named "A, B" are overlap
areas where 2 zones meet; a trip starting there is charged from the cheaper side.
"""
import json, os, sys, urllib.parse, urllib.request
from collections import deque
import campus

CAMPUS, _args = campus.from_argv(sys.argv[1:])
CACHE, BUNDLE, OUT = _args[0], _args[1], _args[2]
SVC = "https://services2.arcgis.com/JkPEgZJGxhSjYOo0/arcgis/rest/services/FareZones/FeatureServer/1/query"
FARES = {
    "checked": "2026-12-06", "source": "https://at.govt.nz/bus-train-ferry/fares-and-discounts/bus-and-train-fares",
    "tertiary": {"citylink": 0.50, "1": 1.55, "2": 2.90, "3": 3.90, "4": 4.75},
    "adult": {"citylink": 0.95, "1": 3.00, "2": 4.90, "3": 6.50, "4": 7.90},
    "weekly_cap": 50.0,
    # private coach in AT's feed (agency "Mahu City Express"): own tickets, no AT HOP, no student fares.
    # https://www.mahucityexpress.co.nz/luxury-commuting/#fares (checked 2026-12-06): weekly pass = 10 trips in 7 days
    "private": {"MEX": {"single": 19.5, "weekly": 140.0, "operator": "Mahu City Express",
                        "source": "https://www.mahucityexpress.co.nz/luxury-commuting/#fares"}},
}
# university shuttles: own tickets too
for x in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "shuttles.json"), encoding="utf-8"))["shuttles"]:
    if CAMPUS["id"] in x["campuses"]:
        FARES["private"][x["n"]] = {**x["fare"], "operator": x["operator"], "source": x["source"], "year": x["year"]}
# which zones touch which (a bus or train to the City zone passes through neighbours in turn)
ADJ = {
    "City": ["Isthmus", "Lower North Shore", "Waiheke"],
    "Isthmus": ["City", "Northern Manukau", "Waitākere"],
    "Northern Manukau": ["Isthmus", "Southern Manukau"],
    "Southern Manukau": ["Northern Manukau"],
    "Waitākere": ["Isthmus", "East Coast / South Rodney"],
    "Lower North Shore": ["City", "East Coast / South Rodney"],
    "East Coast / South Rodney": ["Lower North Shore", "Waitākere", "Warkworth"],
    "Warkworth": ["East Coast / South Rodney"],
    "Waiheke": ["City"],
}


def zones_from(starts):
    d, q = {z: 1 for z in starts}, deque(starts)
    while q:
        z = q.popleft()
        for n in ADJ.get(z, []):
            if n not in d:
                d[n] = d[z] + 1; q.append(n)
    return d


path = os.path.join(CACHE, "farezones.json")
if not os.path.exists(path):
    q = {"where": "1=1", "outFields": "Name", "outSR": "4326", "f": "geojson", "maxAllowableOffset": "0.0002"}
    req = urllib.request.Request(SVC + "?" + urllib.parse.urlencode(q), headers={"User-Agent": "campus-line builder"})
    json.dump(json.loads(urllib.request.urlopen(req, timeout=300).read())["features"], open(path, "w"))
feats = json.load(open(path))
rings = []
for f in feats:
    g = f.get("geometry") or {}
    polys = [g["coordinates"]] if g.get("type") == "Polygon" else g.get("coordinates", []) if g.get("type") == "MultiPolygon" else []
    names = [n.strip() for n in f["properties"]["Name"].split(",")]
    for p in polys:
        if p:
            xs = [c[0] for c in p[0]]; ys = [c[1] for c in p[0]]
            rings.append((names, p, (min(xs), max(xs), min(ys), max(ys))))


def inside(x, y, ring):
    ins = False
    for i in range(len(ring)):
        x1, y1 = ring[i]; x2, y2 = ring[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            ins = not ins
    return ins


def zone_names(lat, lon):
    out = set()
    for names, poly, (x0, x1, y0, y1) in rings:
        if x0 <= lon <= x1 and y0 <= lat <= y1 and inside(lon, lat, poly[0]) and not any(inside(lon, lat, h) for h in poly[1:]):
            out.update(names)
    return out


cz = sorted(z for z in zone_names(*CAMPUS["centre"]) if z in ADJ) or ["City"]
dist = zones_from(cz)
b = json.load(open(BUNDLE))
res, miss = {}, 0
for s in b["stops"] + b.get("home", []):
    zs = zone_names(*s["p"])
    n = min((dist[z] for z in zs if z in dist), default=None)
    if n is None:
        miss += 1; continue
    res[s["id"]] = min(4, n)
out = dict(FARES, stopZones=res)
json.dump(out, open(OUT, "w"), separators=(",", ":"), ensure_ascii=False)
from collections import Counter
print("fare zones for", len(res), "stops; no zone found for", miss, "; zone counts", dict(sorted(Counter(res.values()).items())))
