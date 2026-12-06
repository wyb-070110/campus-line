"""Median weekly rents by area for the rent map.

Usage: python rent.py <cache_dir> <out_json>

Sources
- Tenancy Services rental bond data, detailed quarterly report (SA2 2019 areas):
  https://www.tenancy.govt.nz/about-tenancy-services/data-and-statistics/rental-bond-data/
- Stats NZ Statistical Area 2 2018 boundaries (same codes as SA2 2019 for Auckland), ArcGIS:
  https://services2.arcgis.com/vKb0s8tBIA3bdocZ/ArcGIS/rest/services/Statistical_Area_2_2018/FeatureServer/0

Output: {"period": "...", "areas": [{"id", "n", "rings": [delta-encoded lat/lon], "r": {"<beds><type>": [median, lq, uq, bonds, flag]}}]}
beds: 1 2 3 4 5 (5 = five or more); type: A all, P apartment, H house. flag 1 = pooled over the last four quarters, 2 = estimated (1-bed: last clean year scaled by the area's rent change), 3 = estimated from similar nearby areas (slot 3 then holds how many areas), 4 = calibrated to Trade Me inner-CBD median (damped by the area's 2-bed level), 5 = area's own previous year scaled by its 2-bed change, 6 = rough median from a small Trade Me sample (slot 1..2 hold the median's distribution-free confidence interval).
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


def centroid(ring):
    """area-weighted centroid of a [lon, lat] ring (shoelace); vertex average if degenerate"""
    A = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        c = x1 * y2 - x2 * y1; A += c; cx += (x1 + x2) * c; cy += (y1 + y2) * c
    if abs(A) < 1e-12:
        return sum(c[1] for c in ring) / len(ring), sum(c[0] for c in ring) / len(ring)
    return cy / (3 * A), cx / (3 * A)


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
    big = max(rs, key=len); cla, clo = centroid(big)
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
        n_, o_ = pool([x for x in allrows.get((a_, "A"), []) if x[0] in recent]), pool([x for x in allrows.get((a_, "A"), []) if x[0] in clean])
        g = n_[0] / o_[0] if n_ and o_ and n_[3] >= 10 and o_[3] >= 10 else g_akl
        g = min(1.2, max(0.85, g))
        areas[a_]["r"][bed + ty] = [round(v * g) for v in old[:3]] + [old[3], 2]
    else:
        cur = pool(rows_in((a_, bed, ty), set(recent)))
        if cur and cur[3] >= 5:
            areas[a_]["r"][bed + ty] = cur + [1]
latest = qs[-1]

# ---- housing mix per area and areas with (almost) no private rentals
import math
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


def apt_share(m_):
    """apartments among apartments + houses: rooms and boarding houses (55% of leases in some student
    areas) are left out, or a street of apartment blocks would look like a mixed suburb"""
    ah = m_.get("Apartment", 0) + m_.get("House", 0)
    return round(m_.get("Apartment", 0) / ah, 2) if ah else None


# share of an area covered by industrial / retail land (OSM, from the map build), sampled on a grid
def zone_cover(ring, zones):
    xs = [c[0] for c in ring]; ys = [c[1] for c in ring]; n = hit = 0; N = 14
    for i in range(N):
        for j in range(N):
            x = min(xs) + (max(xs) - min(xs)) * (i + .5) / N; y = min(ys) + (max(ys) - min(ys)) * (j + .5) / N
            if not inside(x, y, ring):
                continue
            n += 1
            hit += any(bb[0] <= x <= bb[1] and bb[2] <= y <= bb[3] and inside(x, y, zr) for zr, bb in zones)
    return hit / n if n else 0


def inside(x, y, ring):
    c = False
    for i in range(len(ring)):
        x1, y1 = ring[i]; x2, y2 = ring[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


zones = []
zpath = os.path.join(CACHE, "zones.json")
if os.path.exists(zpath):
    for z in json.load(open(zpath)):
        la = lo = 0; ring = []
        for i in range(0, len(z[3]), 2):
            la += z[3][i]; lo += z[3][i + 1]; ring.append((lo / 1e5, la / 1e5))
        xs = [c[0] for c in ring]; ys = [c[1] for c in ring]
        zones.append((ring, (min(xs), max(xs), min(ys), max(ys))))
rings_ll = {str(f["properties"]["SA22018_V1_00"]): max(rings_of(f["geometry"]), key=len) for f in feats if f.get("geometry") and rings_of(f["geometry"])}
NONRES, NONRES_ZONED = 15, 30   # leases a year: below 15 anywhere, or below 30 where industry / retail covers 45%+
nonres = 0
for a, v in areas.items():
    rec_all = mix[(a, "rec")].get("ALL", 0)
    pa = mix[(a, "pre")]
    v["ap"] = apt_share(pa if pa.get("Apartment", 0) + pa.get("House", 0) >= 30 else mix[(a, "rec")])
    pre_q = mix[(a, "pre")].get("ALL", 0) / max(1, len(pre)); rec_q = rec_all / max(1, len(recent))
    if rec_q >= 40 and rec_q > 4 * max(pre_q, 1):
        v["jump"] = [round(pre_q), round(rec_q)]     # e.g. Auckland-University: 12 a quarter -> 287
    zoned = zones and rec_all < NONRES_ZONED and zone_cover(rings_ll[a], zones) >= 0.45
    if rec_all < NONRES or zoned:
        v["nr"] = 1; v["r"] = {}; nonres += 1
    elif bad & set(recent) and v["ap"] is not None and v["ap"] >= 0.6:
        # since the migration many apartments here are filed as houses: "house" figures would be apartments,
        # and the "apartment" ones are short of leases - an apartment area's all-types figure is an apartment figure
        for k in [k for k in v["r"] if k.endswith("H")]:
            del v["r"][k]
        for bed in "12345":
            if bed + "A" in v["r"] and bed + "P" not in v["r"]:
                v["r"][bed + "P"] = list(v["r"][bed + "A"])
print("areas with almost no private rentals:", nonres)

# ---- clean-up: drop cells that cannot be whole-unit rents, then fill gaps from similar areas nearby
MIN_BONDS = 12
one_all = sorted(v["r"]["1A"][0] for v in areas.values() if "1A" in v["r"])
one_akl0 = one_all[len(one_all) // 2] if one_all else 450
dropped = Counter()
# 1-bedrooms far below the city's or the area's own 2-bedrooms are rooms in student halls or income-related
# social rents filed as 1-bed units (Epsom North $278, Point England $127): nobody can rent a whole flat there
for v in areas.values():
    r = v["r"]
    for ty in "APH":
        k = "1" + ty
        if k in r:
            two = r.get("2" + ty, r.get("2A"))
            if r[k][0] < one_akl0 * 0.65 or (two and two[4] == 1 and r[k][0] < two[0] * 0.6):
                del r[k]; dropped["one_bed_rooms"] += 1
one_all = sorted(v["r"]["1A"][0] for v in areas.values() if "1A" in v["r"])
one_akl = one_all[len(one_all) // 2] if one_all else 450
# In the CBD many student flats lease each room separately while the bond still says
# "3-bedroom apartment", so per-room rents land in the whole-unit figures.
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
            elif bed != "1" and uq > 2 * lq and lq < 0.75 * med:
                # a two-humped mix: room lets or income-related social rents under whole-unit leases. A wide
                # spread alone is fine (Remuera 3-bed $862-1,800); a wide spread with a sunken bottom is not
                # (Tamaki 3-bed $187-701). Spread check after Hubert & Vandervieren (2008) / Boeing & Waddell (2017).
                why = "mixed"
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

# Too few leases of a size here in the last year, but enough clean ones the year before: use the area's own
# previous year, moved by its own 2-bedroom rent change (2-bedrooms were not touched by the migration
# misfiling), rather than borrowing from neighbours. Quay St-Customs St 3-bed: none in the last year,
# 15 in Jan-Jun 2025 at $1,000-1,100. Flag 5; slot 3 holds the number of leases.
prev_q = set(qs[-8:-4])
from_prev = 0
for a_, v in areas.items():
    if v.get("nr"):
        continue
    r = v["r"]
    n2, o2 = pool(rows_in((a_, "2", "A"), set(recent))), pool(rows_in((a_, "2", "A"), prev_q))
    g = n2[0] / o2[0] if n2 and o2 and n2[3] >= 10 and o2[3] >= 10 else g_akl
    g = min(1.2, max(0.85, g))
    for ty in "APH":
        if ty == "H" and (v.get("ap") or 0) >= 0.6 and bad & set(recent):
            continue
        one = r.get("1" + ty, r.get("1A", [one_akl]))[0]
        for bed in "2345":
            k = bed + ty
            if k in r:
                continue
            old = pool(rows_in((a_, bed, ty), prev_q))
            if not old or old[3] < MIN_BONDS or old[1] < one * 0.95:     # too few, or room lets mixed in
                continue
            r[k] = [round(x * g) for x in old[:3]] + [old[3], 5]
            from_prev += 1
print("filled from the area's own previous year:", from_prev)


def km(a, b):
    return math.hypot((a[0] - b[0]) * 110.574, (a[1] - b[1]) * 111.32 * math.cos(math.radians(-36.85)))


def wmedian(vals, ws):
    """weighted (lower) median: monotone - if every a_j <= b_j then wmedian(a) <= wmedian(b) - and one
    expensive waterfront area cannot drag it like a mean would"""
    p = sorted(zip(vals, ws)); half = sum(ws) / 2; acc = 0
    for v_, w_ in p:
        acc += w_
        if acc >= half:
            return v_
    return p[-1][0]


# Estimate a missing cell from similar areas nearby. The CBD sits next to inner suburbs of houses
# (Ponsonby, Freemans Bay, Parnell) whose 3-bedrooms cost far more, so:
# - only neighbours with a similar housing mix count (apartment share within ~0.3), weighted by
#   distance x similarity x number of leases; apartment areas look 1 / 1.5 / 2 km out, others 2.5 km;
# - where the area has its own figure for the next size down (or up), scale that by the neighbours'
#   size ratio, so a pricey waterfront area stays pricey and a student area stays cheap;
# - otherwise take the neighbours' weighted median directly.
measured = lambda o, k: k in o["r"] and o["r"][k][4] != 3
filled, refused, by_ratio = 0, 0, 0
for v in areas.values():
    if v.get("nr"):
        continue
    ai = v.get("ap")
    for bed in "12345":
        for ty in "APH":
            k = bed + ty
            if k in v["r"] or (ty == "H" and ai is not None and ai >= 0.6 and bad & set(recent)):
                continue
            refs = [rb + ty for rb in (str(int(bed) - 1), str(int(bed) + 1)) if rb in "12345" and measured(v, rb + ty)]

            def pick(need):
                cand = []
                for o in areas.values():
                    if o is v or o.get("nr") or not all(measured(o, x) for x in need):
                        continue
                    aj = o.get("ap")
                    sim = math.exp(-((ai - aj) ** 2) / (2 * 0.2 ** 2)) if ai is not None and aj is not None else 0.6
                    if sim >= 0.3:
                        cand.append((o, km(v["c"], o["c"]), sim))
                for rad in ((1.0, 1.5, 2.0) if ai is not None and ai >= 0.6 else (2.5,)):
                    nb = [x for x in cand if x[1] <= rad]
                    if len(nb) >= 3:
                        return nb
                return None

            wts_of = lambda nb: [sim * min(1.0, math.log1p(o["r"][k][3]) / math.log1p(50)) / (d + 0.2) ** 2 for o, d, sim in nb]
            nb = pick([k])
            direct = None
            if nb:
                ws = wts_of(nb); direct = wmedian([o["r"][k][0] for o, _, _ in nb], ws)
            ratio = None
            for rk in refs:                       # the area's own next size, scaled by similar areas' size ratio
                nbr = pick([k, rk])
                if nbr:
                    ratio = v["r"][rk][0] * wmedian([o["r"][k][0] / o["r"][rk][0] for o, _, _ in nbr], wts_of(nbr))
                    break
            if direct is None and ratio is None:
                refused += 1
                continue
            # leave-one-out on 360 measured cells: direct 3.1% median error, ratio 5.5%, their mean 3.9% but
            # with the smallest large errors (p90 10.6%; in apartment areas 15.4% vs 31% for direct alone)
            med = (direct + ratio) / 2 if direct is not None and ratio is not None else direct if direct is not None else ratio
            by_ratio += ratio is not None
            src = nb or nbr
            ws = wts_of(src)
            lq = med * wmedian([o["r"][k][1] / o["r"][k][0] for o, _, _ in src], ws)   # spread as in similar areas
            uq = med * wmedian([o["r"][k][2] / o["r"][k][0] for o, _, _ in src], ws)
            nb = src
            v["r"][k] = [round(med), round(min(lq, med)), round(max(uq, med)), len(nb), 3]
            filled += 1
# lower end of a range: in 95% of measured areas a size's lower quartile is at least 95% of the next size down's
# median (3-bed: 161 of 169). The exceptions are CBD student areas, where room leases drag the low end down
# (Symonds St North West 3-bed "$504"), so the low end is raised to that floor - medians are untouched.
floored = 0
for v in areas.values():
    for ty in "APH":
        for b in "2345":
            k, sk = b + ty, str(int(b) - 1) + ty
            if k in v["r"] and sk in v["r"]:
                fl_ = min(round(v["r"][sk][0] * 0.95), v["r"][k][0])
                if v["r"][k][1] < fl_:
                    v["r"][k][1] = fl_; floored += 1
print("range low ends raised to 95% of the next size down:", floored)
# apartment areas: the all-types figure (measured or estimated) is an apartment figure - since the migration the
# "apartment" rows alone are short of leases there, so without this the apartment filter would grey out the CBD
for v in areas.values():
    if bad & set(recent) and not v.get("nr") and (v.get("ap") or 0) >= 0.6:
        for bed in "12345":
            if bed + "A" in v["r"] and bed + "P" not in v["r"]:
                v["r"][bed + "P"] = list(v["r"][bed + "A"])
# estimates must keep sizes in order: a bigger home never cheaper than a smaller one in the same area
ladder_fix = 0
for v in areas.values():
    r = v["r"]
    for ty in "APH":
        changed = True
        while changed:
            changed = False
            ks = [b + ty for b in "12345" if b + ty in r]
            for lo_k, hi_k in zip(ks, ks[1:]):
                if r[hi_k][0] < r[lo_k][0]:
                    est = [x for x in (lo_k, hi_k) if r[x][4] in (3, 5)]
                    if not est:
                        continue
                    del r[est[-1]]; ladder_fix += 1; changed = True
                    break
print("filled from similar nearby areas:", filled, "(", by_ratio, "also scaled from the area's own next size ); left empty:", refused, "; estimates dropped to keep sizes in order:", ladder_fix)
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
    n = norm(re.sub(r"\s*\([^)]*\)", "", v["n"])); hit = None
    head = norm(re.sub(r"\s*\([^)]*\)", "", v["n"]).split("-")[0])
    if any(n.startswith(c) for c in CBD) and "city centre" in SUB:
        hit = SUB["city centre"]
    for cand in (n, re.sub(SUFFIX, "", n), head, re.sub(SUFFIX, "", head), n.split(" ")[0] + " " + n.split(" ")[1] if " " in n else n, n.split(" ")[0]):
        if not hit and cand in SUB:
            hit = SUB[cand]
    if hit:
        v["tm"] = list(hit); matched += 1
for v in areas.values():          # unmatched: borrow the closest matched area's suburb
    if "tm" not in v and matched:
        o = min((o for o in areas.values() if "tm" in o), key=lambda o: km(v["c"], o["c"]))
        v["tm"] = o["tm"]
print("Trade Me suburbs: matched by name", matched, "of", len(areas))
# ---- City Centre 3+ bedrooms: check against Trade Me asking rents
# Bond figures for 1-2 bedroom CBD apartments match Trade Me (2-bed: $580 asking vs about $590 bonds), but
# 3-bedroom ones run well under asking rents: CBD 3-bedroom bonds include student flats let room by room.
# Trade Me's 3-bedroom City Centre listings are split strictly by street into inner-city streets and
# waterfront/downtown towers (Pakenham St, 1 Hobson St, Quay St, Commerce St, 8 Albert St), with no price chop:
# - Inner-city areas take the inner-city median (and P25-P75), damped by the area's 2-bed ratio against the
#   inner-CBD 2-bed median (alpha = 0.7, capped to [0.85, 1.15], never below the cheapest inner-city listing; flag 4).
# - Waterfront areas (Wynyard-Viaduct, Quay St-Customs St when it has no clean figure of its own, Britomart)
#   use the waterfront sample directly as a rough median with its distribution-free confidence interval (flag 6).
import datetime
tm_cal, calibrated = None, 0
snap_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tm_cbd_snapshot.json")
if os.path.exists(snap_path):
    snap = json.load(open(snap_path))
    age = (datetime.date.fromisoformat(latest_day) - datetime.date.fromisoformat(snap["checked"])).days if (latest_day := os.environ.get("UOA_TODAY")) else (datetime.date.today() - datetime.date.fromisoformat(snap["checked"])).days
    if age > 180:
        print("Trade Me CBD snapshot is", age, "days old: not used - refresh build/tm_cbd_snapshot.json")
    else:
        WF_CBD = ("wynyard", "viaduct", "quay street", "britomart")
        is_wf = lambda name: any(w in norm(re.sub(r"\s*\([^)]*\)", "", name)) for w in WF_CBD)
        cbd_twos = sorted(v["r"]["2A"][0] for v in areas.values()
                          if v.get("tm") == ["auckland-city", "city-centre"] and not is_wf(v["n"]) and "2A" in v["r"] and v["r"]["2A"][4] == 1)
        cbd_two = cbd_twos[len(cbd_twos) // 2] if cbd_twos else None
        filled_cbd = 0
        def listing_stats(prices):
            """quartiles of the listings, and a distribution-free confidence interval for their median:
            the k-th smallest to k-th largest listing covers the true median with probability
            1 - 2 * P(Binomial(n, 1/2) < k); the tightest k reaching 87.5% (7/8) is used
            (n = 3 -> 75%, n = 4 -> 87.5%, n = 7 -> k=2, 87.5%)"""
            x = sorted(prices); n = len(x)
            q = lambda f: x[0] if n == 1 else (lambda i: x[int(i)] + (x[min(int(i) + 1, n - 1)] - x[int(i)]) * (i - int(i)))(f * (n - 1))
            cdf = lambda k: sum(math.comb(n, j) for j in range(k)) / 2 ** n          # P(Bin < k)
            k = 1
            while k + 1 <= n - k and 1 - 2 * cdf(k + 1) >= 0.875:
                k += 1
            return {"n": n, "min": x[0], "max": x[-1], "p25": round(q(.25)), "med": round(q(.5)), "p75": round(q(.75)),
                    "ci": [x[k - 1], x[n - k]], "ci_cov": round(1 - 2 * cdf(k), 3), "prices": x}
        min_b = snap.get("apply_from_beds", 3)
        tm_cal = {
            "checked": snap["checked"],
            "beds": {b: listing_stats(x["prices"]) for b, x in snap["beds"].items() if int(b) >= min_b and x.get("prices")},
            "waterfront": {b: listing_stats(x["waterfront"]["prices"]) for b, x in snap["beds"].items()
                           if int(b) >= min_b and isinstance(x.get("waterfront"), dict) and x["waterfront"].get("prices")},
        }
        tm_cal["luxury_over"] = snap["beds"].get("3", {}).get("luxury_over")   # listings above this sit in the waterfront / luxury group
        SOLID = 7          # listings needed before inner-city Trade Me may overrule a bond figure
        for v in areas.values():
            if v.get("nr") or v.get("tm") != ["auckland-city", "city-centre"]:
                continue
            if is_wf(v["n"]):
                v["wf"] = 1
                for b, wx in tm_cal["waterfront"].items():
                    lower = v["r"].get(str(int(b) - 1) + "A")
                    own = b + "A" in v["r"] and v["r"][b + "A"][4] in (1, 2, 5) and v["r"][b + "A"][0] >= wx["min"]
                    if not own and wx["n"] >= 3:
                        med = max(wx["med"], lower[0] if lower else 0)
                        val = [med, min(med, wx["ci"][0]), max(med, wx["ci"][1]), wx["n"], 6]
                        v["r"][b + "A"] = val
                        if (v.get("ap") or 0) >= 0.6:
                            v["r"][b + "P"] = list(val)
                        filled_cbd += 1
                for b in sorted(tm_cal["beds"]):
                    if b in tm_cal["waterfront"]:
                        continue
                    x = tm_cal["beds"][b]; k = b + "A"
                    lower = v["r"].get(str(int(b) - 1) + "A")
                    if k in v["r"] or not lower or x["n"] < 3 or x["med"] <= lower[0]:
                        continue
                    med = x["med"]
                    v["r"][k] = [med, min(med, x["ci"][0]), max(med, x["ci"][1]), x["n"], 6]
                    if (v.get("ap") or 0) >= 0.6 and b + "P" not in v["r"]:
                        v["r"][b + "P"] = list(v["r"][k])
                    filled_cbd += 1
            else:
                # inner-city gradient: damped 2-bedroom ratio against inner-CBD median, capped to [0.85, 1.15]
                two = v["r"].get("2A")
                prem = min(1.15, max(0.85, 1 + 0.7 * (two[0] / cbd_two - 1))) if two and two[4] == 1 and cbd_two else 1.0
                v["prem"] = round(prem, 2)
                for b, x in tm_cal["beds"].items():
                    if x["n"] < SOLID:
                        continue
                    target = max(x["min"], round(x["med"] * prem))
                    for ty in "AP":
                        k = b + ty
                        if k in v["r"] and (v["r"][k][4] == 3 or v["r"][k][0] < target):
                            med = target
                            lq = min(med, max(x["min"], round(x["p25"] * prem)))
                            uq = max(med, round(x["p75"] * prem))
                            v["r"][k] = [med, lq, uq, x["n"], 4]
                            calibrated += 1
                # a size with no figure at all, scaled by the same damped factor: 15+ listings -> flag 4, fewer -> flag 6 (rough + median CI)
                for b in sorted(tm_cal["beds"]):
                    x = tm_cal["beds"][b]; k = b + "A"
                    lower = v["r"].get(str(int(b) - 1) + "A")
                    if k in v["r"] or not lower or x["n"] < 3 or lower[0] > x["ci"][1]:
                        continue
                    med = max(round(x["med"] * prem), x["min"], lower[0])
                    if x["n"] >= 15:
                        v["r"][k] = [med, min(med, max(x["min"], round(x["p25"] * prem))), max(med, round(x["p75"] * prem)), x["n"], 4]
                    else:
                        v["r"][k] = [med, min(med, x["ci"][0]), max(med, x["ci"][1]), x["n"], 6]
                    if (v.get("ap") or 0) >= 0.6 and b + "P" not in v["r"]:
                        v["r"][b + "P"] = list(v["r"][k])
                    filled_cbd += 1
            for ty in "AP":           # sizes stay in order: drop estimates now cheaper than a kept smaller size
                prev = None
                for bd in "12345":
                    k = bd + ty
                    if k not in v["r"]:
                        continue
                    if prev is not None and v["r"][k][0] < prev and v["r"][k][4] in (3, 5, 6):
                        del v["r"][k]
                    else:
                        prev = v["r"][k][0]
        print("City Centre 3+ bedroom figures calibrated to Trade Me median:", calibrated, "; filled/rough:", filled_cbd,
              "; inner stats:", {b: (x["n"], x["p25"], x["med"], x["p75"], x["ci"], x["ci_cov"]) for b, x in tm_cal["beds"].items()},
              "; waterfront stats:", {b: (x["n"], x["med"], x["ci"], x["ci_cov"]) for b, x in tm_cal["waterfront"].items()})

for v in areas.values():
    v.pop("c", None)

out = {"period": latest, "from": recent[0], "beds1": clean if bad & set(recent) else recent, "tm_cbd": tm_cal, "areas": [v for v in areas.values()]}
s = json.dumps(out, separators=(",", ":"))
open(OUT, "w").write(s)
have = sum(1 for v in areas.values() if v["r"])
print("period", latest, "areas with rent", have, "/", len(areas), "bytes", len(s))
for k in ("1A", "2A", "3A", "4A", "5A", "1P", "3H"):
    vals = sorted(v["r"][k][0] for v in areas.values() if k in v["r"])
    if vals:
        print(k, len(vals), "median of medians", vals[len(vals) // 2], "range", vals[0], vals[-1])
