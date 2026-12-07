"""v2 bundle: per-trip timetables (weekday/Sat/Sun), buses + trains, for arrive-by planning.
Usage: python build2.py <data_dir> <out_json> [--campus <id>]
Reuses the graph + campus part of build.py."""
import re, sys, os
_here = os.path.dirname(os.path.abspath(__file__))
_src = open(os.path.join(_here, "build.py")).read().split("# ---------------------------------------------------------------- GTFS")[0]
exec(compile(_src, "build.py", "exec"))

WALK_LIM = CAMPUS["walk"]
UOA_WALK_BUS, UOA_WALK_TRAIN, UOA_WALK_FERRY = WALK_LIM["bus"], WALK_LIM["train"], WALK_LIM["ferry"]
MAX_CAMPUS_WALK = max(WALK_LIM.values())
# Commuter ferry routes only - no tourist or vehicle ferries (Rangitoto, Tiritiri, Rakino, harbour cruise, Sealink car ferries).
# Ferries are automatically excluded for campuses with no wharf within walk.ferry.
FERRY_OK = {"DEV", "BAYS", "BIRK", "HOBS", "WSTH", "HMB", "PINE", "GULF", "MTIA", "MTID", "MTAR"}
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
TODAY = datetime.now(ZoneInfo("Pacific/Auckland")).date()   # GitHub runners are on UTC

G = f"{D}/gtfs"
_geo = f"{D}/bus.geojson"
gj = json.load(open(_geo)) if os.path.exists(_geo) else {"features": []}   # optional: shapes only
stops = {r["stop_id"]: r for r in csv.DictReader(open(f"{G}/stops.txt", encoding="utf-8-sig")) if r["location_type"] in ("", "0")}
routes = {}
for r in csv.DictReader(open(f"{G}/routes.txt", encoding="utf-8-sig")):
    if re.fullmatch(r"RB[A-Z]", r["route_short_name"]):   # rail replacement buses run only on works days
        continue
    if r["route_type"] in ("2", "3"):
        routes[r["route_id"]] = (r["route_short_name"], "train" if r["route_type"] == "2" else "bus", r["route_color"])
    elif r["route_type"] == "4" and r["route_short_name"] in FERRY_OK:
        routes[r["route_id"]] = (r["route_short_name"], "ferry", r["route_color"])
cal = list(csv.DictReader(open(f"{G}/calendar.txt", encoding="utf-8-sig")))
cdates = list(csv.DictReader(open(f"{G}/calendar_dates.txt", encoding="utf-8-sig")))
WDN = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
pd = lambda x: date(int(x[:4]), int(x[4:6]), int(x[6:]))


def active(d):
    ds, wd = d.strftime("%Y%m%d"), WDN[d.weekday()]
    a = {r["service_id"] for r in cal if r[wd] == "1" and r["start_date"] <= ds <= r["end_date"]}
    for r in cdates:
        if r["date"] == ds:
            (a.add if r["exception_type"] == "1" else a.discard)(r["service_id"])
    return a


alltrips, svc_n = [], Counter()
for r in csv.DictReader(open(f"{G}/trips.txt", encoding="utf-8-sig")):
    if r["route_id"] in routes:
        alltrips.append((r["trip_id"], r["route_id"], r["service_id"], r["trip_headsign"], r["shape_id"]))
        svc_n[r["service_id"]] += 1
# sample days: the busiest Tuesday still ahead in the feed (a normal term week, not a holiday
# timetable), plus the Saturday and Sunday nearest to it. UOA_DAYS=YYYYMMDD,YYYYMMDD,YYYYMMDD overrides.
d0 = min(pd(r["start_date"]) for r in cal); d1 = max(pd(r["end_date"]) for r in cal)
for r in cdates:
    d0, d1 = min(d0, pd(r["date"])), max(d1, pd(r["date"]))
lo = max(d0, TODAY) if TODAY <= d1 else d0
span = [lo + timedelta(i) for i in range((d1 - lo).days + 1)]
n_on = lambda d: sum(svc_n[s] for s in active(d))
if os.environ.get("UOA_DAYS"):
    w_, s_, u_ = [pd(x) for x in os.environ["UOA_DAYS"].split(",")]
else:
    w_ = max([d for d in span if d.weekday() == 1], key=lambda d: (n_on(d), -d.toordinal()))
    near = lambda k: min([d for d in span if d.weekday() == k] or [w_], key=lambda d: (abs((d - w_).days), d))
    s_, u_ = near(5), near(6)
DAYS = {"w": w_, "s": s_, "u": u_}
print("sample days", {k: v.isoformat() for k, v in DAYS.items()})
act = {k: active(v) for k, v in DAYS.items()}
trips = {}
for tid, rid, sid, hs, shp in alltrips:
    days = [k for k in DAYS if sid in act[k]]
    if days:
        trips[tid] = (routes[rid], hs, shp, days)
print("trips", len(trips))

# university shuttles (shuttles.json): not in AT's feed, so their stops and weekday trips are added by hand
SHUTTLES = [x for x in json.load(open(os.path.join(_here, "shuttles.json"), encoding="utf-8"))["shuttles"] if CAMPUS["id"] in x["campuses"]]
tt = defaultdict(list)   # trip -> [(sequence, stop, arrival s, departure s, pickup type, drop-off type)]
for x in SHUTTLES:
    for code, q in x["stops"].items():
        stops[code] = {"stop_lat": q["p"][0], "stop_lon": q["p"][1], "stop_code": code, "stop_name": q["name"]}
    for leg in x["weekday"]:
        for t_ in leg["trips"]:
            dep, arr = [int(h) * 3600 + int(m) * 60 for h, m in (c.split(":") for c in t_.split("-"))]
            tid = f'{x["n"]} {leg["from"]} {t_}'
            trips[tid] = ((x["n"], "bus", ""), leg["head"], "", ["w"])
            tt[tid] = [(1, leg["from"], dep, dep, "0", "1"), (2, leg["to"], arr, arr, "1", "0")]

# alighting stops near campus: edge = walk to the campus edge (decides what counts as direct),
# uoa = the walk shown and timed (to the campus door when the campus sets door_walk, else the edge)
uoa, uoa_out, edge = {}, {}, {}
centre = tuple(CAMPUS["centre"])
stop_radius = CAMPUS["stop_radius"]
for sid, s in stops.items():
    p = (float(s["stop_lat"]), float(s["stop_lon"]))
    if dist(p, centre) < stop_radius:
        sn = snap(p)
        if sn:
            w = dist_at(dcamp, sn)
            if w <= MAX_CAMPUS_WALK:
                edge[sid] = w
                uoa[sid] = dist_at(ddoor, sn) if ddoor else w
                uoa_out[sid] = dist_at(ddoor_out, sn) if ddoor_out else w
                if uoa[sid] > 4000:
                    del uoa[sid], uoa_out[sid], edge[sid]
uoa_ids = sorted(uoa)
uidx = {s: i for i, s in enumerate(uoa_ids)}


def near_campus(sid, mode):
    return sid in uoa and edge[sid] <= WALK_LIM[mode] and (not ddoor or mode == "ferry" or uoa[sid] <= CAMPUS["door_walk"])


def secs(t):
    h, m, s = t.split(":"); return int(h) * 3600 + int(m) * 60 + int(s)


for r in csv.DictReader(open(f"{G}/stop_times.txt", encoding="utf-8-sig")):
    if r["trip_id"] in trips:
        tt[r["trip_id"]].append((int(r["stop_sequence"]), r["stop_id"], secs(r["arrival_time"]), secs(r["departure_time"]), r["pickup_type"], r["drop_off_type"]))

# events[stop][route][day] -> list of (dep_min, arr_min, alight_idx)
events = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
heads = defaultdict(Counter); shapes = defaultdict(Counter); used_alight = set()
for tid, seq in tt.items():
    seq.sort(); (rn, mode, col), hs, shp, days = trips[tid]
    best = None; out = []
    for _, sid, arr, dep, pu, do in reversed(seq):
        if near_campus(sid, mode):
            if do != "1":
                c = (arr + uoa[sid] / WALK_SPEED * 60, arr, sid)
                if best is None or c[0] < best[0]:
                    best = c
            continue
        if best and pu != "1":
            out.append((sid, dep, best))
    for sid, dep, (_, arr, al) in out:
        for d in days:
            events[sid][(rn, mode, col)][d].append((dep // 60, arr // 60, uidx[al]))
        used_alight.add(al)
    if out:
        heads[rn][hs] += 1; shapes[rn][shp] += len(out)

rkeys = sorted({k for s in events.values() for k in s},
               key=lambda k: (k[1] == "bus", not k[0][0].isdigit(), int("".join(c for c in k[0] if c.isdigit()) or 0), k[0]))
ridx = {k: i for i, k in enumerate(rkeys)}
print("routes", [k[0] for k in rkeys])

STOPS = []
nev = 0
for sid, rr in events.items():
    s = stops[sid]; p = (float(s["stop_lat"]), float(s["stop_lon"]))
    sn = snap(p)
    if not sn:
        continue
    ev = []
    for k, byday in rr.items():
        row = [ridx[k]]
        for d in "wsu":
            lst = sorted(set(byday.get(d, [])))
            deps, rides, al = [], [], []
            prev = 0
            for dep, arr, a in lst:
                deps.append(dep - prev); prev = dep; rides.append(arr - dep); al.append(a)
            nev += len(lst)
            row.append([deps, rides, al[0] if al and len(set(al)) == 1 else al])
        ev.append(row)
    STOPS.append({"id": s["stop_code"], "n": s["stop_name"], "p": [round(p[0], 5), round(p[1], 5)],
                  "sn": [sn[0], round(sn[1], 1), round(sn[2], 1)], "t": int(any(k[1] == "train" for k in rr)), "f": int(any(k[1] == "ferry" for k in rr)), "e": ev})
print("stops", len(STOPS), "events", nev)

# home_events[stop][route][day] -> list of (dep_min_from_campus, arr_min_at_stop, board_uoa_idx)
home_events = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
for tid, seq in tt.items():
    k, hs, shp, days = trips[tid]
    if k not in ridx:
        continue
    _, mode, _ = k
    board = None
    for _, sid, arr, dep, pu, do in seq:
        if near_campus(sid, mode):
            if pu != "1":   # the stop that lets you leave class latest; on a tie, the shorter walk
                c = (dep - uoa_out[sid] / WALK_SPEED * 60, -uoa_out[sid], dep, sid)
                if board is None or c > board:
                    board = c
            continue
        if board and do != "1":
            dep_min = board[2] // 60
            if dep_min >= 900:
                arr_min = arr // 60
                for d in days:
                    home_events[sid][k][d].append((dep_min, arr_min, uidx[board[3]]))

HOME = []
hnev = 0
best_27w = 0
for sid, rr in home_events.items():
    s = stops[sid]; p = (float(s["stop_lat"]), float(s["stop_lon"]))
    sn = snap(p)
    if not sn:
        continue
    ev = []
    for k, byday in rr.items():
        row = [ridx[k]]
        for d in "wsu":
            lst = sorted(set(byday.get(d, [])))
            deps, rides, al = [], [], []
            prev = 0
            for dep, arr, a in lst:
                deps.append(dep - prev); prev = dep; rides.append(arr - dep); al.append(a)
            hnev += len(lst)
            if k[0] == "27W" and d == "w" and lst:
                best_27w = max(best_27w, lst[-1][0])
            row.append([deps, rides, al[0] if al and len(set(al)) == 1 else al])
        ev.append(row)
    HOME.append({"id": s["stop_code"], "n": s["stop_name"], "p": [round(p[0], 5), round(p[1], 5)],
                 "sn": [sn[0], round(sn[1], 1), round(sn[2], 1)], "t": int(any(k[1] == "train" for k in rr)), "f": int(any(k[1] == "ferry" for k in rr)), "e": ev})
print("home stops", len(HOME), "events", hnev, "27W latest weekday dep", f"{best_27w // 60:02d}:{best_27w % 60:02d}")

dstop = dijkstra([x for st in STOPS + HOME for x in seeds_of(st["sn"])], KEEP_WALK)
keep_e = [ei for ei, (u, v, L, _) in enumerate(EDGES) if comp[u] in good and min(dstop.get(u, 1e18), dstop.get(v, 1e18)) <= KEEP_WALK]
keep_n = sorted({n for ei in keep_e for n in EDGES[ei][:2]})
nmap = {n: i for i, n in enumerate(keep_n)}; emap = {ei: i for i, ei in enumerate(keep_e)}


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
nlat, nlon, nz = [], [], []; pl = pn = pz = 0
for n in keep_n:
    a, b, z = round(NODES[n][0] * Q), round(NODES[n][1] * Q), round(Z_NODE[n])
    nlat.append(a - pl); nlon.append(b - pn); nz.append(z - pz); pl, pn, pz = a, b, z
eu, ev_, el, eg = [], [], [], []
for ei in keep_e:
    u, v, L, mid = EDGES[ei]
    eu.append(nmap[u]); ev_.append(nmap[v]); el.append(round(L, 1))
    flat = []; pa, pb = round(NODES[u][0] * Q), round(NODES[u][1] * Q)
    for q in dp([NODES[u]] + mid + [NODES[v]])[1:-1]:
        a, b = round(q[0] * Q), round(q[1] * Q); flat += [a - pa, b - pb]; pa, pb = a, b
    eg.append(flat)
for st in STOPS + HOME:
    st["sn"][0] = emap.get(st["sn"][0], -1)

# route geometry: buses from the user's GeoJSON, trains from GTFS shapes actually used
RL = defaultdict(list)
for f in gj["features"]:
    rn = f["properties"]["ROUTENUMBER"]
    g_ = f["geometry"]; lines = [g_["coordinates"]] if g_["type"] == "LineString" else g_["coordinates"]
    for l in lines:
        RL[rn].append([[round(p[0], 5), round(p[1], 5)] for p in dp([(c[1], c[0]) for c in l], 6)])
need_shapes = {s for k in rkeys if k[1] in ("train", "ferry") or not RL.get(k[0]) for s, _ in shapes[k[0]].most_common(6)}
shp = defaultdict(list)
for r in csv.DictReader(open(f"{G}/shapes.txt", encoding="utf-8-sig")):
    if r["shape_id"] in need_shapes:
        shp[r["shape_id"]].append((int(r["shape_pt_sequence"]), float(r["shape_pt_lat"]), float(r["shape_pt_lon"])))
ROUTES = []
for k in rkeys:
    rn, mode, col = k
    sh = next((x for x in SHUTTLES if x["n"] == rn), None)
    if sh:   # no published route: a straight line between the stops, drawn dashed
        ROUTES.append({"n": rn, "m": mode, "c": "", "sh": 1, "head": [h for h, _ in heads[rn].most_common(4)], "lines": [[q["p"] for q in sh["stops"].values()]]})
        continue
    if mode in ("train", "ferry") or not RL.get(rn):
        lines = [[[round(p[0], 5), round(p[1], 5)] for p in dp([(a, b) for _, a, b in sorted(shp[s])], 6)] for s, _ in shapes[rn].most_common(6) if s in shp]
    else:
        lines = RL[rn]
    ROUTES.append({"n": rn, "m": mode, "c": ("#" + col) if col and mode in ("train", "ferry") else "", "head": [h for h, _ in heads[rn].most_common(4)], "lines": lines})

feed = next(csv.DictReader(open(f"{G}/feed_info.txt", encoding="utf-8-sig")), {}) if os.path.exists(f"{G}/feed_info.txt") else {}
bundle = {"days": {k: v.isoformat() for k, v in DAYS.items()}, "keepWalk": KEEP_WALK,
          "feed": {"version": feed.get("feed_version", ""), "start": feed.get("feed_start_date", ""), "end": feed.get("feed_end_date", ""), "built": TODAY.isoformat()},
          "campus": [[[round(p[0], 5), round(p[1], 5)] for p in c["ring"]] for c in city],
          "uoa": [{"n": stops[s]["stop_name"], "id": stops[s]["stop_code"], "p": [float(stops[s]["stop_lat"]), float(stops[s]["stop_lon"])], "w": round(uoa[s]), "wo": round(uoa_out[s])} for s in uoa_ids],
          "routes": ROUTES, "stops": STOPS, "home": HOME,
          "g": {"lat": nlat, "lon": nlon, "z": nz, "eu": eu, "ev": ev_, "el": el, "eg": eg}}
s = json.dumps(bundle, separators=(",", ":"))
open(OUT, "w").write(s)
print("kept nodes", len(keep_n), "edges", len(keep_e), "bundle bytes", len(s))
