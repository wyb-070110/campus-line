"""Light fallback basemap (coastline + major roads) for when map tiles cannot load.
Usage: python osm_base.py <in.pbf> <out.json>"""
import json, math, sys, osmium

S, W, N, E = -37.15, 174.45, -36.38, 175.05
KX = 111320 * math.cos(math.radians(-36.85)); KY = 110574
KINDS = {"motorway": 0, "trunk": 0, "motorway_link": 2, "trunk_link": 2, "primary": 1, "secondary": 2}


def dp(pts, tol):
    if len(pts) < 3:
        return pts
    if pts[0] == pts[-1] and len(pts) > 3:   # closed ring: split at the farthest vertex
        y0, x0 = pts[0]
        m = max(range(len(pts)), key=lambda i: ((pts[i][0] - y0) * KY) ** 2 + ((pts[i][1] - x0) * KX) ** 2)
        return dp(pts[:m + 1], tol)[:-1] + dp(pts[m:], tol)
    (ay, ax), (by, bx) = pts[0], pts[-1]
    dx, dy = (bx - ax) * KX, (by - ay) * KY; ll = math.hypot(dx, dy) or 1e-9
    md, mi = -1, 0
    for i in range(1, len(pts) - 1):
        qy, qx = pts[i]; d = abs(dy * (qx - ax) * KX - dx * (qy - ay) * KY) / ll
        if d > md:
            md, mi = d, i
    if md <= tol:
        return [pts[0], pts[-1]]
    return dp(pts[:mi + 1], tol)[:-1] + dp(pts[mi:], tol)


def enc(pts):
    out, pa, pb = [], 0, 0
    for la, lo in pts:
        a, b = round(la * 1e5), round(lo * 1e5); out += [a - pa, b - pb]; pa, pb = a, b
    return out


coast, roads = [], [[], [], []]
fp = osmium.FileProcessor(sys.argv[1]).with_locations().with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
for w in fp:
    t = w.tags
    isc = t.get("natural") == "coastline"
    k = KINDS.get(t.get("highway"))
    if not isc and k is None:
        continue
    pts = [(n.location.lat, n.location.lon) for n in w.nodes if n.location.valid()]
    if not any(S <= a <= N and W <= b <= E for a, b in pts):
        continue
    if isc:
        coast.append(enc(dp(pts, 6)))
    else:
        roads[k].append(enc(dp(pts, 5)))
s = json.dumps({"coast": coast, "roads": roads}, separators=(",", ":"))
open(sys.argv[2], "w").write(s)
print(len(coast), [len(r) for r in roads], len(s))
