"""Train stations near campus and the lines that stop there, for "where can I go from here".

Usage: python stations.py <gtfs_dir> <sample_weekday YYYYMMDD> <out_json> [--campus <id>]

The commute bundle only keeps stops where you would board to get to campus, so the stations inside
the walking zone (Waitematā, Te Waihorotiu, Karanga-a-Hape...) are not in it. Output:
{"stations": [{"n": name, "p": [lat, lon], "lines": [{"n": route short name, "to": [far-end names],
"peak": median minutes between departures 7-9am, "trips": weekday departures}]}]}
"""
import csv, json, math, os, sys
from collections import defaultdict
import campus

CAMPUS_CFG, _args = campus.from_argv(sys.argv[1:])
G, DAY, OUT = _args[0], _args[1], _args[2]
CAMPUS, RADIUS = tuple(CAMPUS_CFG["centre"]), CAMPUS_CFG["stations"]["radius"]
rd = lambda f: csv.DictReader(open(os.path.join(G, f), encoding="utf-8-sig"))
dist = lambda la, lo: math.hypot((la - CAMPUS[0]) * 110574, (lo - CAMPUS[1]) * 111320 * math.cos(math.radians(36.85)))

stops = {r["stop_id"]: r for r in rd("stops.txt")}
parent = {}
for sid, r in stops.items():
    if r.get("location_type") == "1" and "Train Station" in r["stop_name"] and dist(float(r["stop_lat"]), float(r["stop_lon"])) <= RADIUS:
        parent[sid] = r
plat = {sid: r["parent_station"] for sid, r in stops.items() if r.get("parent_station") in parent}

# services running on the sample weekday
dow = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
import datetime
d = datetime.date(int(DAY[:4]), int(DAY[4:6]), int(DAY[6:]))
on = {r["service_id"] for r in rd("calendar.txt") if r[dow[d.weekday()]] == "1" and r["start_date"] <= DAY <= r["end_date"]}
for r in rd("calendar_dates.txt"):
    if r["date"] == DAY:
        (on.add if r["exception_type"] == "1" else on.discard)(r["service_id"])

routes = {r["route_id"]: r for r in rd("routes.txt") if r["route_type"] == "2"}
trips = {r["trip_id"]: (routes[r["route_id"]]["route_short_name"], r.get("trip_headsign", ""), r.get("direction_id", "0")) for r in rd("trips.txt")
         if r["route_id"] in routes and r["service_id"] in on}

deps = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))      # station -> line -> direction -> departure minutes
heads = defaultdict(lambda: defaultdict(set))      # station -> line -> headsigns
for r in rd("stop_times.txt"):
    t = trips.get(r["trip_id"])
    if not t or r["stop_id"] not in plat:
        continue
    h, m, _ = r["departure_time"].split(":")
    st = plat[r["stop_id"]]
    deps[st][t[0]][t[2]].append(int(h) * 60 + int(m))
    if t[1]:
        heads[st][t[0]].add(t[1])


def peak(by_dir):
    """median gap between departures 7-9am in one direction (the less frequent direction, to be safe)"""
    out = []
    for ds in by_dir.values():
        x = sorted(v for v in ds if 420 <= v < 540)
        g = sorted(b - a for a, b in zip(x, x[1:]) if b > a)
        if g:
            out.append(g[len(g) // 2])
    return max(out) if out else None


EXCLUDE = set(CAMPUS_CFG["stations"]["exclude"])
import re
from collections import Counter
def ends(hs):
    """far ends of a line from its headsigns: 'Manukau 1 To Swanson 1 Via Waitemata 4' -> Manukau, Swanson"""
    c = Counter()
    for h in sorted(hs):                                # sorted: ties break the same way every run
        for part in re.split(r" To ", re.sub(r" Via .*| Direct| (Anti )?Clockwise", "", h)):
            name = re.sub(r"\s+\d+$", "", part.strip())
            if name and name not in EXCLUDE:
                c[name] += 1
    return [n for n, _ in c.most_common(2)]


out = []
for sid, r in parent.items():
    lines = [{"n": ln, "to": ends(heads[sid][ln]), "peak": peak(bd), "trips": sum(len(x) for x in bd.values())} for ln, bd in deps[sid].items()]
    if lines:
        out.append({"n": r["stop_name"].replace(" Train Station", ""), "p": [round(float(r["stop_lat"]), 5), round(float(r["stop_lon"]), 5)],
                    "lines": sorted(lines, key=lambda x: x["n"])})
json.dump({"stations": sorted(out, key=lambda s: dist(*s["p"]))}, open(OUT, "w"), separators=(",", ":"), ensure_ascii=False)
for s in sorted(out, key=lambda s: dist(*s["p"])):
    print(s["n"], round(dist(*s["p"])), [(l["n"], l["peak"], l["trips"], l["to"][:3]) for l in s["lines"]])
