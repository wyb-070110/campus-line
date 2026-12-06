"""Median weekly rents by area for the rent map.

Usage: python rent.py <cache_dir> <out_json>

Sources
- Tenancy Services rental bond data, detailed quarterly report (SA2 2019 areas):
  https://www.tenancy.govt.nz/about-tenancy-services/data-and-statistics/rental-bond-data/
- Stats NZ Statistical Area 2 2018 boundaries (same codes as SA2 2019 for Auckland), ArcGIS:
  https://services2.arcgis.com/vKb0s8tBIA3bdocZ/ArcGIS/rest/services/Statistical_Area_2_2018/FeatureServer/0

Output: {"period": "...", "areas": [{"id", "n", "rings": [delta-encoded lat/lon], "r": {"<beds><type>": [median, lq, uq, bonds, recent]}}]}
beds: 1 2 3 4 5 (5 = five or more); type: A all, P apartment, H house. flag 1 = pooled over the last four quarters, 2 = estimated (1-bed: last clean year scaled by the area's rent change), 3 = estimated from similar nearby areas (slot 3 then holds how many areas).
Per area also: "ap" = share of leases that are apartments (from before the bond system migration, which files many
CBD apartments as houses), "nr": 1 = almost no private rentals (campus, industrial, retail) - no rents shown.
"""
import csv, json, os, re, sys, urllib.parse, urllib.request
from collections import Counter, defaultdict

CACHE, OUT = sys.argv[1], sys.argv[2]
PAGE = "https://www.tenancy.govt.nz/about-tenancy-services/data-and-statistics/rental-bond-data/"
SA2 = "https://services2.arcgis.com/vKb0s8tBIA3bdocZ/ArcGIS/rest/services/Statistical_Area_2_2018/FeatureServer/0/query"
S, W, N, E = -37.15, 174.45, -36.38, 175.05
UA = {"User-Agent": "Mozilla/5.0 (uoa-commute-map builder)"}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r:
        return r.read()


# ---- rent csv (file name changes every month: find it on the page)
csv_path = os.path.join(CACHE, "rent.csv")
try:
    html = get(PAGE).decode("utf-8", "replace")
    link = re.search(r'href="([^"]*detailed-quarterly-tenancy-q1-2020[^"]*\.csv[^"]*)"', html)
    if not link:
        raise RuntimeError("quarterly csv link not found")
    data = get(link.group(1).replace("&amp;", "&"))
    open(csv_path, "wb").write(data)
    print("rent csv", link.group(1).split("/")[-1].split("?")[0], len(data))
except Exception as e:
    if not os.path.exists(csv_path):
        raise
    print("rent csv download failed, using cached copy:", e)

# ---- SA2 boundaries (static; cached)
sa2_path = os.path.join(CACHE, "sa2.json")
if not os.path.exists(sa2_path):
    q = {"where": "1=1", "geometry": f"{W},{S},{E},{N}", "geometryType": "esriGeometryEnvelope", "inSR": "4326",
         "spatialRel": "esriSpatialRelIntersects", "outFields": "SA22018_V1_00,SA22018_V1_NAME,LAND_AREA_SQ_KM",
         "outSR": "4326", "maxAllowableOffset": "0.00012", "geometryPrecision": "5", "f": "geojson", "resultRecordCount": "1000"}
    feats, off = [], 0
    while True:
        q["resultOffset"] = str(off)
        d = json.loads(get(SA2 + "?" + urllib.parse.urlencode(q)))
        feats += d["features"]
        if len(d["features"]) < 1000:
            break
        off += 1000
    json.dump(feats, open(sa2_path, "w"))
feats = json.load(open(sa2_path))


def rings_of(g):
    polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"] if g["type"] == "MultiPolygon" else []
    return [p[0] for p in polys if p and len(p[0]) >= 4]


def enc(ring):
    out, pa, pb = [], 0, 0
    for lo, la in ring:
        a, b = round(la * 1e5), round(lo * 1e5); out += [a - pa, b - pb]; pa, pb = a, b
    return out


areas = {}
for f in feats:
    p, g = f["properties"], f.get("geometry")
    if not g or (p.get("LAND_AREA_SQ_KM") or 0) <= 0:
        continue
    rs = rings_of(g)
    if not rs:
        continue
    big = max(rs, key=len); cla = sum(c[1] for c in big) / len(big); clo = sum(c[0] for c in big) / len(big)
    if not (S <= cla <= N and W <= clo <= E):
        continue
    areas[str(p["SA22018_V1_00"])] = {"id": str(p["SA22018_V1_00"]), "n": p["SA22018_V1_NAME"], "rings": [enc(r) for r in rs], "r": {}, "c": (cla, clo)}
print("areas", len(areas))

# ---- rents
BEDS = {"1": "1", "2": "2", "3": "3", "4": "4", "5": "5", "5+": "5", "6": "5"}
TYPES = {"ALL": "A", "Apartment": "P", "House": "H"}
num = lambda x: None if x in ("", "NULL", None) else float(x)
rows = defaultdict(list)   # (area, bed, type) -> [(quarter, median, lq, uq, bonds)]
quarters = set()
for r in csv.DictReader(open(csv_path, encoding="utf-8-sig")):
    a = r["Location Id"]
    if a not in areas or r["Number Of Beds"] not in BEDS or r["Dwelling Type"] not in TYPES:
        continue
    d, m, y = r["TimeFrame"].split("/")
    qk = f"{y}-{int(m):02d}"; quarters.add(qk)
    rows[(a, BEDS[r["Number Of Beds"]], TYPES[r["Dwelling Type"]])].append(
        (qk, num(r["Median Rent"]), num(r["Lower Quartile Rent"]), num(r["Upper Quartile Rent"]), num(r["Total Bonds"]) or 0))
qs = sorted(quarters)
recent = qs[-4:]                      # always the last year: rents move every year


def pool(xs):
    xs = [x for x in xs if x[1] is not None and x[4] > 0]
    if not xs:
        return None
    w = sum(x[4] for x in xs)
    return [round(sum(x[i] * x[4] for x in xs) / w) for i in (1, 2, 3)] + [int(w)]


def rows_in(key, qset):
    return [x for x in rows.get(key, []) if x[0] in qset]


# Since the bond system migration some leases with no bedroom count are filed as 1-bedroom:
# the 1-bed share of bonds jumps and its median drifts up to the all-sizes median.
# Find those quarters from the data itself; for 1-bed use the last clean year, scaled by
# how much the same area's all-sizes rent moved since.
tot = defaultdict(lambda: [0, 0])
for (a_, bed, ty), lst in rows.items():
    if ty == "A" and bed == "1":
        for x in lst:
            tot[x[0]][0] += x[4]
allb = defaultdict(float)
for r in csv.DictReader(open(csv_path, encoding="utf-8-sig")):
    if r["Location Id"] in areas and r["Dwelling Type"] == "ALL" and r["Number Of Beds"] == "ALL":
        d, m, y = r["TimeFrame"].split("/"); allb[f"{y}-{int(m):02d}"] += num(r["Total Bonds"]) or 0
share = {q: tot[q][0] / allb[q] for q in qs if allb.get(q)}
base = sorted(share[q] for q in qs[:12] if q in share)
base = base[len(base) // 2] if base else 0.15
bad = {q for q in qs if share.get(q, 0) > base * 1.5}
clean = [q for q in qs if q not in bad][-4:]
print("1-bed share baseline %.2f; misfiled quarters: %s; 1-bed taken from %s" % (base, sorted(bad) or "none", clean))
# 1-bed and all-sizes rows: also pooled from ALL beds rows for the growth factor
allrows = defaultdict(list)
for r in csv.DictReader(open(csv_path, encoding="utf-8-sig")):
    if r["Location Id"] in areas and r["Number Of Beds"] == "ALL" and r["Dwelling Type"] in TYPES:
        d, m, y = r["TimeFrame"].split("/")
        allrows[(r["Location Id"], TYPES[r["Dwelling Type"]])].append((f"{y}-{int(m):02d}", num(r["Median Rent"]), num(r["Lower Quartile Rent"]), num(r["Upper Quartile Rent"]), num(r["Total Bonds"]) or 0))
gN = pool([x for k, l in allrows.items() if k[1] == "A" for x in l if x[0] in recent])
gO = pool([x for k, l in allrows.items() if k[1] == "A" for x in l if x[0] in clean])
g_akl = gN[0] / gO[0] if gN and gO else 1.0
print("Auckland all-sizes rent change since the clean 1-bed year: %.3f" % g_akl)
for (a_, bed, ty) in list(rows):
    if bed == "1" and bad & set(recent):
        old = pool(rows_in((a_, bed, ty), set(clean)))
        if not old or old[3] < 5:
            continue
        n_, o_ = pool([x for x in allrows.get((a_, ty), []) if x[0] in recent]), pool([x for x in allrows.get((a_, ty), []) if x[0] in clean])
        g = n_[0] / o_[0] if n_ and o_ and n_[3] >= 10 and o_[3] >= 10 else g_akl
        g = min(1.2, max(0.85, g))
        areas[a_]["r"][bed + ty] = [round(v * g) for v in old[:3]] + [old[3], 2]
    else:
        cur = pool(rows_in((a_, bed, ty), set(recent)))
        if cur and cur[3] >= 5:
            areas[a_]["r"][bed + ty] = cur + [1]
latest = qs[-1]

# ---- housing mix per area and areas with (almost) no private rentals
mix = defaultdict(lambda: defaultdict(float))     # (area, window) -> dwelling type -> bonds
first_bad = min(bad) if bad else None
pre = [q for q in qs if first_bad is None or q < first_bad][-8:]   # two years before the migration
for r in csv.DictReader(open(csv_path, encoding="utf-8-sig")):
    a = r["Location Id"]
    if a not in areas or r["Number Of Beds"] != "ALL":
        continue
    d, m, y = r["TimeFrame"].split("/"); qk = f"{y}-{int(m):02d}"
    b = num(r["Total Bonds"]) or 0
    for win, qset in (("pre", pre), ("rec", recent)):
        if qk in qset:
            mix[(a, win)][r["Dwelling Type"]] += b
NONRES = 15          # fewer new leases than this in a whole year: campus, industrial or retail land
nonres = 0
for a, v in areas.items():
    rec_all = mix[(a, "rec")].get("ALL", 0)
    m_ = mix[(a, "pre")] if mix[(a, "pre")].get("ALL", 0) >= 20 else mix[(a, "rec")]
    v["ap"] = round(m_.get("Apartment", 0) / m_["ALL"], 2) if m_.get("ALL") else None
    if rec_all < NONRES:
        v["nr"] = 1; v["r"] = {}; nonres += 1
    elif bad & set(recent) and v["ap"] is not None and v["ap"] >= 0.6:
        # since the migration many apartments here are filed as houses: "house" figures would be apartments
        for k in [k for k in v["r"] if k.endswith("H")]:
            del v["r"][k]
print("areas with almost no private rentals:", nonres)

# ---- clean-up: drop cells that cannot be whole-unit rents, then fill gaps from nearby areas
# In the CBD many student flats lease each room separately while the bond still says
# "3-bedroom apartment", so per-room rents land in the whole-unit figures.
MIN_BONDS = 12
one_all = sorted(v["r"]["1A"][0] for v in areas.values() if "1A" in v["r"])
one_akl = one_all[len(one_all) // 2] if one_all else 450
dropped = Counter()
for v in areas.values():
    r = v["r"]
    for ty in "APH":
        one = r.get("1" + ty, r.get("1A", [one_akl]))[0]
        prev = prev_k = None
        for bed in "12345":
            k = bed + ty
            if k not in r:
                continue
            med, lq, uq, n, fl = r[k]
            why = None
            if n < MIN_BONDS:
                why = "few"
            elif bed != "1" and lq < one * 0.95:
                why = "rooms"            # cheapest quarter rents for less than a 1-bed here
            elif prev is not None and med < prev:
                # bigger but cheaper than the size below: drop whichever side rests on far fewer leases
                if r[prev_k][3] * 2 < n:
                    del r[prev_k]; dropped["ladder_small_side"] += 1
                else:
                    why = "ladder"
            if why:
                del r[k]; dropped[why] += 1
            else:
                prev, prev_k = med, k
print("dropped cells:", dict(dropped))
import math
def km(a, b):
    return math.hypot((a[0] - b[0]) * 110.574, (a[1] - b[1]) * 111.32 * math.cos(math.radians(-36.85)))
def wquant(vals, ws, q):
    """weighted quantile (midpoint rule): one expensive waterfront area cannot drag the value like a mean would"""
    p = sorted(zip(vals, ws)); tot = sum(w for _, w in p); acc = 0; xs = []
    for v_, w_ in p:
        xs.append(((acc + w_ / 2) / tot, v_)); acc += w_
    if q <= xs[0][0]:
        return xs[0][1]
    for (c0, v0), (c1, v1) in zip(xs, xs[1:]):
        if c0 <= q <= c1:
            return v0 + (v1 - v0) * (q - c0) / ((c1 - c0) or 1)
    return xs[-1][1]


# Estimate a missing cell from similar areas nearby. The CBD sits next to inner suburbs of houses
# (Ponsonby, Freemans Bay, Parnell) whose 3-bedrooms cost far more, so neighbours are weighted by
# distance x similar housing mix x number of leases, apartment areas only look 1-1.5 km out,
# and the weighted median is used.
filled, refused = 0, 0
for v in areas.values():
    if v.get("nr"):
        continue
    ai = v.get("ap")
    for bed in "12345":
        for ty in "APH":
            k = bed + ty
            if k in v["r"]:
                continue
            cand = [(o, km(v["c"], o["c"])) for o in areas.values()
                    if o is not v and not o.get("nr") and k in o["r"] and o["r"][k][4] != 3]
            nb = []
            for rad in ((1.0, 1.5) if ai is not None and ai >= 0.6 else (2.5,)):
                nb = [x for x in cand if x[1] <= rad]
                if len(nb) >= 3:
                    break
            if len(nb) < 3:
                continue
            ws, wts = [], []
            for o, d in nb:
                aj = o.get("ap")
                wt_ = math.exp(-((ai - aj) ** 2) / (2 * 0.2 ** 2)) if ai is not None and aj is not None else 1.0
                conf = min(1.0, math.log1p(o["r"][k][3]) / math.log1p(50))
                ws.append(wt_ * conf / (d + 0.2) ** 2); wts.append(wt_)
            if sum(wts) < 0.5:          # only unlike areas around: better no figure than a misleading one
                refused += 1
                continue
            v["r"][k] = [round(wquant([o["r"][k][i] for o, _ in nb], ws, 0.5)) for i in range(3)] + [len(nb), 3]
            filled += 1
print("filled from similar nearby areas:", filled, "; left empty (only unlike areas nearby):", refused)
# ---- Trade Me suburb for each area (for a "see listings" link). Trade Me localities API is public.
import unicodedata
# Trade Me blocks requests from cloud runners, so a copy of the (rarely changing) list ships in build/.
tm_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tm_localities.json")
try:
    if not os.path.exists(tm_path):
        open(tm_path, "wb").write(get("https://api.trademe.co.nz/v1/Localities.json"))
    tm = [r for r in json.load(open(tm_path)) if r["Name"] == "Auckland"][0]["Districts"]
except Exception as e:
    print("Trade Me localities unavailable:", e); tm = []
norm = lambda x: re.sub(r"[^a-z ]", "", unicodedata.normalize("NFKD", x).encode("ascii", "ignore").decode().lower().replace("-", " ")).strip()
slug = lambda x: re.sub(r"\s+", "-", norm(x))
SUB = {}
for d in tm:
    for sb in d["Suburbs"]:
        SUB.setdefault(norm(sb["Name"]), (slug(d["Name"]), slug(sb["Name"])))
CBD = ("hobson ridge", "queen street", "symonds street", "the strand", "shortland street", "anzac avenue", "wynyard",
       "auckland university", "victoria park", "quay street", "karangahape", "auckland central")
SUFFIX = r"( (north|south|east|west|central|north east|north west|south east|south west|inner|outer|upper|lower|east coast|ridge|heights|park|village))+$"
matched = 0
for v in areas.values():
    n = norm(v["n"]); hit = None
    if any(n.startswith(c) for c in CBD) and "city centre" in SUB:
        hit = SUB["city centre"]
    for cand in (n, re.sub(SUFFIX, "", n), n.split(" ")[0] + " " + n.split(" ")[1] if " " in n else n):
        if not hit and cand in SUB:
            hit = SUB[cand]
    if hit:
        v["tm"] = list(hit); matched += 1
for v in areas.values():          # unmatched: borrow the closest matched area's suburb
    if "tm" not in v and matched:
        o = min((o for o in areas.values() if "tm" in o), key=lambda o: km(v["c"], o["c"]))
        v["tm"] = o["tm"]
print("Trade Me suburbs: matched by name", matched, "of", len(areas))
for v in areas.values():
    v.pop("c", None)

out = {"period": latest, "from": recent[0], "beds1": clean if bad & set(recent) else recent, "areas": [v for v in areas.values()]}
s = json.dumps(out, separators=(",", ":"))
open(OUT, "w").write(s)
have = sum(1 for v in areas.values() if v["r"])
print("period", latest, "areas with rent", have, "/", len(areas), "bytes", len(s))
for k in ("1A", "2A", "3A", "4A", "5A", "1P", "3H"):
    vals = sorted(v["r"][k][0] for v in areas.values() if k in v["r"])
    if vals:
        print(k, len(vals), "median of medians", vals[len(vals) // 2], "range", vals[0], vals[-1])
