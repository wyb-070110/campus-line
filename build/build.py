"""Build the data bundle for a campus direct-bus walking map.
Usage: python build.py <data_dir> <out_json> [--campus <id>]
Needs: data_dir/ways.json, campus.json (from osm_extract.py), gtfs/ (AT GTFS), bus.geojson
"""
import csv, heapq, json, math, os, sys
from collections import defaultdict, Counter
import campus, dem

CAMPUS, _args = campus.from_argv(sys.argv[1:])
D, OUT = _args[0], _args[1]
DATE = "20270309"            # a Tuesday in semester 1, inside the GTFS validity window
WEEKDAY = "tuesday"
WALK_SPEED = 72.0            # m/min (4.32 km/h, urban design speed incl. crossings; Knoblauch et al. 1996)
UOA_WALK = CAMPUS["walk"]["bus"]   # m: alight stop walk limit for buses
MAX_WALK = 1200              # m: 15 min coverage
KEEP_WALK = 1500             # m: graph kept for click routing
LAT0 = -36.85
KX = 111320 * math.cos(math.radians(LAT0)); KY = 110574


def xy(p):
    return (p[1] * KX, p[0] * KY)


def dist(a, b):
    return math.hypot((a[1] - b[1]) * KX, (a[0] - b[0]) * KY)


# ---------------------------------------------------------------- graph
print("loading ways")
raw = json.load(open(f"{D}/ways.json"))
coord = {int(k): tuple(v) for k, v in raw["nodes"].items()}
ways = raw["ways"]
use = Counter()
for w in ways:
    for i, r in enumerate(w):
        use[r] += 2 if i in (0, len(w) - 1) else 1
key = {r for r, c in use.items() if c > 1}

nid = {}
NODES = []


def node(r):
    if r not in nid:
        nid[r] = len(NODES); NODES.append(coord[r])
    return nid[r]


EDGES = []  # (u, v, length, [intermediate coords])
seen = set()
for w in ways:
    start = 0
    for i in range(1, len(w)):
        if w[i] in key or i == len(w) - 1:
            seg = w[start:i + 1]
            if len(seg) >= 2 and seg[0] != seg[-1]:
                pts = [coord[r] for r in seg]
                L = sum(dist(pts[j], pts[j + 1]) for j in range(len(pts) - 1))
                u, v = node(seg[0]), node(seg[-1])
                k = (min(u, v), max(u, v), round(L))
                if k not in seen and L > 0.5:
                    seen.add(k); EDGES.append((u, v, L, pts[1:-1]))
            start = i
print("graph nodes", len(NODES), "edges", len(EDGES))

_dem = dem.DEM(D, allow_fetch=not os.environ.get("UOA_OFFLINE"))
Z_NODE = [_dem.elev(p[0], p[1]) for p in NODES]

adj = defaultdict(list)
adj_to = defaultdict(list)    # reverse-time cost: walking y -> x (for Dijkstra seeded at destination)
adj_from = defaultdict(list)  # forward-time cost: walking x -> y (for Dijkstra seeded at origin)
for ei, (u, v, L, _) in enumerate(EDGES):
    dh = Z_NODE[v] - Z_NODE[u]
    f_uv = dem.tobler_factor(dh, L)
    f_vu = dem.tobler_factor(-dh, L)
    adj[u].append((v, L, ei)); adj[v].append((u, L, ei))
    adj_from[u].append((v, L * f_uv, ei)); adj_from[v].append((u, L * f_vu, ei))
    adj_to[u].append((v, L * f_vu, ei)); adj_to[v].append((u, L * f_uv, ei))

# keep components with > 3 km of street (drop islands of footpaths)
comp = [-1] * len(NODES); clen = []
for s in range(len(NODES)):
    if comp[s] != -1:
        continue
    c = len(clen); comp[s] = c; st = [s]; tot = 0
    while st:
        x = st.pop()
        for y, L, _ in adj[x]:
            tot += L
            if comp[y] == -1:
                comp[y] = c; st.append(y)
    clen.append(tot / 2)
good = {c for c, t in enumerate(clen) if t > 3000}
print("components", len(clen), "kept", len(good))

# spatial grid of segments for snapping
CELL = 100.0
grid = defaultdict(list)
for ei, (u, v, L, mid) in enumerate(EDGES):
    if comp[u] not in good:
        continue
    pts = [NODES[u]] + mid + [NODES[v]]
    acc = 0.0
    for j in range(len(pts) - 1):
        a, b = pts[j], pts[j + 1]
        ax, ay = xy(a); bx, by = xy(b)
        for gx in range(int(min(ax, bx) // CELL), int(max(ax, bx) // CELL) + 1):
            for gy in range(int(min(ay, by) // CELL), int(max(ay, by) // CELL) + 1):
                grid[(gx, gy)].append((ei, j, acc))
        acc += dist(a, b)


def snap(p, maxd=250):
    """nearest point on network -> (edge, offset from u, snap distance)"""
    px, py = xy(p); best = None
    r = 1
    while True:
        cx, cy = int(px // CELL), int(py // CELL)
        for gx in range(cx - r, cx + r + 1):
            for gy in range(cy - r, cy + r + 1):
                for ei, j, acc in grid.get((gx, gy), ()):
                    u, v, L, mid = EDGES[ei]
                    pts = [NODES[u]] + mid + [NODES[v]]
                    ax, ay = xy(pts[j]); bx, by = xy(pts[j + 1])
                    dx, dy = bx - ax, by - ay; ll = dx * dx + dy * dy
                    t = 0 if ll == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / ll))
                    d = math.hypot(ax + t * dx - px, ay + t * dy - py)
                    if best is None or d < best[2]:
                        best = (ei, acc + t * math.sqrt(ll), d)
        if best and best[2] <= r * CELL or r * CELL >= maxd:
            return best if best and best[2] <= maxd else None
        r += 1


def dijkstra(seeds, cutoff, graph_adj=None):
    g_adj = adj if graph_adj is None else graph_adj
    d = {}; h = []
    for n, c in seeds:
        if c < d.get(n, 1e18):
            d[n] = c; heapq.heappush(h, (c, n))
    while h:
        c, x = heapq.heappop(h)
        if c > d[x] or c > cutoff:
            continue
        for y, L, _ in g_adj[x]:
            nc = c + L
            if nc < d.get(y, 1e18) and nc <= cutoff:
                d[y] = nc; heapq.heappush(h, (nc, y))
    return d


def seeds_of(sn):
    ei, off, sd = sn; u, v, L, _ = EDGES[ei]
    return [(u, sd + off), (v, sd + L - off)]


def dist_at(d, sn):
    ei, off, sd = sn; u, v, L, _ = EDGES[ei]
    return sd + min(d.get(u, 1e18) + off, d.get(v, 1e18) + L - off)


# ---------------------------------------------------------------- campus
def pip(pt, ring):
    y, x = pt; inside = False
    for i in range(len(ring)):
        y1, x1 = ring[i]; y2, x2 = ring[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


osm = CAMPUS["osm"]
s_, w_, n_, e_ = osm["bbox"]
rings = [c for c in json.load(open(f"{D}/campus.json"))]
city = [c for c in rings
        if all(p in c["name"] for p in osm["name_has"])
        and not any(ex in c["name"] for ex in osm["exclude"])
        and s_ < sum(p[0] for p in c["ring"]) / len(c["ring"]) < n_
        and w_ < sum(p[1] for p in c["ring"]) / len(c["ring"]) < e_]
def ring_area(r):
    A = 0
    for i in range(len(r)):
        y1, x1 = r[i]; y2, x2 = r[i - 1]; A += x1 * y2 - x2 * y1
    return abs(A) / 2 * KX * KY


city = [c for c in city if ring_area(c["ring"]) > osm["min_area"]]   # core teaching blocks only
print("campus rings", [(c["name"], len(c["ring"])) for c in city])
if city:
    clat0 = min(p[0] for c in city for p in c["ring"])
    clat1 = max(p[0] for c in city for p in c["ring"])
    clon0 = min(p[1] for c in city for p in c["ring"])
    clon1 = max(p[1] for c in city for p in c["ring"])
    camp_nodes = [i for i, p in enumerate(NODES) if comp[i] in good
                  and clat0 <= p[0] <= clat1 and clon0 <= p[1] <= clon1
                  and any(pip(p, c["ring"]) for c in city)]
else:
    camp_nodes = []
if not city:   # no campus outline on OpenStreetMap (small colleges in an office block): start from the entrance
    sn = snap(tuple(CAMPUS["dest"]["p"]), 150)
    camp_nodes = [n for n, _ in seeds_of(sn)] if sn else []
# also nodes on the campus edge (streets bounding it)
for c in city:
    for p in c["ring"][::3]:
        sn = snap(tuple(p), 60)
        if sn:
            camp_nodes += [n for n, _ in seeds_of(sn)]
print("campus nodes", len(set(camp_nodes)))
dcamp = dijkstra([(n, 0) for n in set(camp_nodes)], max(CAMPUS["walk"].values()) + 100)
# door_walk: walking times count to the campus destination (dest.p, the library door), not the campus edge
# (dest.doors: the building's other entrances)
ddoor = ddoor_out = None
if CAMPUS.get("door_walk"):
    _doors = [s for s in (snap(tuple(p), 150) for p in [CAMPUS["dest"]["p"], *CAMPUS["dest"].get("doors", [])]) if s]
    if not _doors:
        raise SystemExit(f"{CAMPUS['id']}: no street within 150 m of dest.p")
    _dseeds = [x for s in _doors for x in seeds_of(s)]
    ddoor = dijkstra(_dseeds, 4000, adj_to)
    ddoor_out = dijkstra(_dseeds, 4000, adj_from)

# ---------------------------------------------------------------- GTFS
G = f"{D}/gtfs"
gj = json.load(open(f"{D}/bus.geojson"))
geo_routes = {f["properties"]["ROUTENUMBER"] for f in gj["features"]}

stops = {}
for r in csv.DictReader(open(f"{G}/stops.txt", encoding="utf-8-sig")):
    if r["location_type"] in ("", "0"):
        stops[r["stop_id"]] = r
routes = {}
for r in csv.DictReader(open(f"{G}/routes.txt", encoding="utf-8-sig")):
    if r["route_type"] == "3" and r["route_short_name"] in geo_routes:
        routes[r["route_id"]] = r["route_short_name"]
active = set()
for r in csv.DictReader(open(f"{G}/calendar.txt", encoding="utf-8-sig")):
    if r[WEEKDAY] == "1" and r["start_date"] <= DATE <= r["end_date"]:
        active.add(r["service_id"])
for r in csv.DictReader(open(f"{G}/calendar_dates.txt", encoding="utf-8-sig")):
    if r["date"] == DATE:
        (active.add if r["exception_type"] == "1" else active.discard)(r["service_id"])
trips = {}
for r in csv.DictReader(open(f"{G}/trips.txt", encoding="utf-8-sig")):
    if r["route_id"] in routes and r["service_id"] in active:
        trips[r["trip_id"]] = (routes[r["route_id"]], r["trip_headsign"])
print("routes", len(set(routes.values())), "trips on", DATE, len(trips))

# walk distance from every stop near campus to campus
stop_snap = {}
uoa_walk = {}
for sid, s in stops.items():
    p = (float(s["stop_lat"]), float(s["stop_lon"]))
    if dist(p, tuple(CAMPUS["centre"])) < 1200:
        sn = snap(p)
        if sn:
            w = dist_at(dcamp, sn)
            if w <= UOA_WALK:
                uoa_walk[sid] = w
print("UoA stops", len(uoa_walk), sorted(stops[s]["stop_name"] for s in uoa_walk))


def secs(t):
    h, m, s = t.split(":"); return int(h) * 3600 + int(m) * 60 + int(s)


tt = defaultdict(list)
for r in csv.DictReader(open(f"{G}/stop_times.txt", encoding="utf-8-sig")):
    if r["trip_id"] in trips:
        tt[r["trip_id"]].append((int(r["stop_sequence"]), r["stop_id"], secs(r["arrival_time"]),
                                 secs(r["departure_time"]), r["pickup_type"], r["drop_off_type"]))

board = defaultdict(lambda: defaultdict(list))   # stop -> route -> [(dep, ride_min, walk_after, alight_sid)]
heads = defaultdict(Counter)
for tid, seq in tt.items():
    seq.sort(); rn, hs = trips[tid]
    best_after = None  # scan backwards: best (arrival, alight) to UoA from later stops
    out = []
    for _, sid, arr, dep, pu, do in reversed(seq):
        if sid in uoa_walk:
            if do != "1":
                cand = (arr + uoa_walk[sid] / WALK_SPEED * 60, arr, sid)
                if best_after is None or cand[0] < best_after[0]:
                    best_after = cand
            continue
        if best_after and pu != "1":
            out.append((sid, dep, best_after))
    for sid, dep, (_, arr, alight) in out:
        board[sid][rn].append((dep, (arr - dep) / 60, alight))
    if out:
        heads[rn][hs] += 1

print("boarding stops", len(board), "routes direct", len({r for s in board.values() for r in s}))

# ---------------------------------------------------------------- per-stop info
route_list = sorted({r for s in board.values() for r in s},
                    key=lambda x: (not x[0].isdigit(), int(''.join(c for c in x if c.isdigit()) or 0), x))
ridx = {r: i for i, r in enumerate(route_list)}
STOPS = []
for sid, rr in board.items():
    s = stops[sid]; p = (float(s["stop_lat"]), float(s["stop_lon"]))
    sn = snap(p)
    if not sn:
        continue
    info = []
    for rn, lst in rr.items():
        rides = sorted(x[1] for x in lst); deps = sorted(x[0] for x in lst)
        am = sum(1 for d in deps if 7 * 3600 <= d < 9 * 3600)
        alight = Counter(x[2] for x in lst).most_common(1)[0][0]
        info.append([ridx[rn], round(rides[len(rides) // 2]), am, len(deps), deps[0] // 60, deps[-1] // 60,
                     stops[alight]["stop_name"], round(uoa_walk[alight] / WALK_SPEED)])
    info.sort(key=lambda x: x[1])
    STOPS.append({"id": s["stop_code"], "n": s["stop_name"], "p": [round(p[0], 5), round(p[1], 5)],
                  "sn": [sn[0], round(sn[1], 1), round(sn[2], 1)], "r": info})
print("stops out", len(STOPS))

# multi-source walk distance from boarding stops
dstop = dijkstra([x for st in STOPS for x in seeds_of(st["sn"])], KEEP_WALK)

# ---------------------------------------------------------------- trim + encode graph
keep_e = [ei for ei, (u, v, L, _) in enumerate(EDGES)
          if comp[u] in good and min(dstop.get(u, 1e18), dstop.get(v, 1e18)) <= KEEP_WALK]
keep_n = sorted({n for ei in keep_e for n in EDGES[ei][:2]})
nmap = {n: i for i, n in enumerate(keep_n)}
emap = {ei: i for i, ei in enumerate(keep_e)}


def dp(pts, tol=2.0):
    if len(pts) < 3:
        return pts
    a, b = xy(pts[0]), xy(pts[-1]); dx, dy = b[0] - a[0], b[1] - a[1]; ll = math.hypot(dx, dy) or 1e-9
    md, mi = -1, 0
    for i in range(1, len(pts) - 1):
        q = xy(pts[i]); d = abs(dy * (q[0] - a[0]) - dx * (q[1] - a[1])) / ll
        if d > md:
            md, mi = d, i
    if md <= tol:
        return [pts[0], pts[-1]]
    return dp(pts[:mi + 1], tol)[:-1] + dp(pts[mi:], tol)


Q = 1e5
nlat, nlon = [], []
pl = pn = 0
for n in keep_n:
    a, b = round(NODES[n][0] * Q), round(NODES[n][1] * Q)
    nlat.append(a - pl); nlon.append(b - pn); pl, pn = a, b
eu, ev, el, eg = [], [], [], []
for ei in keep_e:
    u, v, L, mid = EDGES[ei]
    eu.append(nmap[u]); ev.append(nmap[v]); el.append(round(L, 1))
    g = dp([NODES[u]] + mid + [NODES[v]])[1:-1]
    flat = []
    pa, pb = round(NODES[u][0] * Q), round(NODES[u][1] * Q)
    for q in g:
        a, b = round(q[0] * Q), round(q[1] * Q); flat += [a - pa, b - pb]; pa, pb = a, b
    eg.append(flat)
ndist = [min(65535, round(dstop.get(n, 65535))) for n in keep_n]
for st in STOPS:
    st["sn"][0] = emap.get(st["sn"][0], -1)
print("kept nodes", len(keep_n), "edges", len(keep_e))

# ---------------------------------------------------------------- route lines from the user's GeoJSON
UOA = tuple(CAMPUS["centre"])
def flat_geom(g):
    return [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
RL = defaultdict(list)
for f in gj["features"]:
    rn = f["properties"]["ROUTENUMBER"]
    if rn not in ridx:
        continue
    lines = flat_geom(f["geometry"])
    near = min(dist(UOA, (c[1], c[0])) for l in lines for c in l)
    for l in lines:
        pts = dp([(c[1], c[0]) for c in l], 6)
        RL[rn].append({"name": f["properties"]["ROUTENAME"], "c": [[round(p[0], 5), round(p[1], 5)] for p in pts]})
ROUTES = []
for rn in route_list:
    names = []
    seen_n = set()
    for x in RL[rn]:
        if x["name"] not in seen_n:
            seen_n.add(x["name"]); names.append(x["name"])
    to_uoa = [n for n in names if " To " in n.title()]
    ROUTES.append({"n": rn, "names": names, "head": [h for h, _ in heads[rn].most_common(3)],
                   "lines": [x["c"] for x in RL[rn]], "agency": ""})

bundle = {"date": DATE, "speed": WALK_SPEED, "maxWalk": MAX_WALK, "keepWalk": KEEP_WALK,
          "campus": [[[round(p[0], 5), round(p[1], 5)] for p in c["ring"]] for c in city],
          "uoaStops": [{"n": stops[s]["stop_name"], "id": stops[s]["stop_code"],
                        "p": [float(stops[s]["stop_lat"]), float(stops[s]["stop_lon"])], "w": round(w)}
                       for s, w in uoa_walk.items()],
          "routes": ROUTES, "stops": STOPS,
          "g": {"lat": nlat, "lon": nlon, "d": ndist, "eu": eu, "ev": ev, "el": el, "eg": eg}}
s = json.dumps(bundle, separators=(",", ":"))
open(OUT, "w").write(s)
print("bundle bytes", len(s))
