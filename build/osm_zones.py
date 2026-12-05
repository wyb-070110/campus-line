"""Commercial/retail and industrial landuse polygons (display only).
Usage: python osm_zones.py <in.pbf> <out.json>"""
import json, math, sys, osmium

S, W, N, E = -37.15, 174.45, -36.38, 175.05
KX = 111320 * math.cos(math.radians(-36.85)); KY = 110574
KIND = {"retail": 0, "commercial": 0, "industrial": 1}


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


def area(r):
    a = 0
    for i in range(len(r)):
        y1, x1 = r[i]; y2, x2 = r[i - 1]; a += x1 * y2 - x2 * y1
    return abs(a) / 2 * KX * KY


def enc(pts):
    out, pa, pb = [], 0, 0
    for la, lo in pts:
        a, b = round(la * 1e5), round(lo * 1e5); out += [a - pa, b - pb]; pa, pb = a, b
    return out


zones = []
fp = (osmium.FileProcessor(sys.argv[1]).with_locations()
      .with_areas(osmium.filter.KeyFilter("landuse"))
      .with_filter(osmium.filter.EntityFilter(osmium.osm.AREA)))
for a in fp:
    k = KIND.get(a.tags.get("landuse"))
    if k is None:
        continue
    for ring in a.outer_rings():
        pts = [(n.lat, n.lon) for n in ring]
        if not pts or not (S <= pts[0][0] <= N and W <= pts[0][1] <= E):
            continue
        A = area(pts)
        if A < 2500:
            continue
        zones.append([k, a.tags.get("name") or "", round(A), enc(dp(pts, 4))])
s = json.dumps(zones, separators=(",", ":"))
open(sys.argv[2], "w").write(s)
print(len(zones), sum(1 for z in zones if z[0] == 0), sum(1 for z in zones if z[0] == 1), len(s))
print([z[1] for z in sorted(zones, key=lambda z: -z[2]) if z[1]][:25])
