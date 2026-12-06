"""Extract walkable street network (Auckland bbox) + university campus polygons from a NZ .osm.pbf.
Usage: python osm_extract.py <in.pbf> <out_dir>
Outputs: ways.json  -> {"nodes": {id: [lat, lon]}, "ways": [[nid, ...], ...]}
         campus.json -> list of polygons (outer rings, [[lat, lon], ...]) for amenity=university matching configured campuses
"""
import json, sys, osmium
import campus

NAME_RULES = campus.all_osm_name_rules()

S, W, N, E = -37.35, 174.30, -36.25, 175.35
WALK = {"footway", "path", "pedestrian", "steps", "living_street", "residential", "service",
        "unclassified", "tertiary", "tertiary_link", "secondary", "secondary_link", "primary",
        "primary_link", "trunk", "trunk_link", "track", "cycleway", "road", "bridleway"}
BAD_SERVICE = {"driveway", "parking_aisle", "drive-through", "emergency_access"}
OK_FOOT = {"yes", "designated", "permissive"}

pbf, out = sys.argv[1], sys.argv[2]
nodes, ways, campus = {}, [], []


def inbox(lat, lon):
    return S <= lat <= N and W <= lon <= E


fp = (osmium.FileProcessor(pbf)
      .with_locations()
      .with_areas(osmium.filter.TagFilter(("amenity", "university")))
      .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY | osmium.osm.AREA)))

for obj in fp:
    if obj.is_way():
        t = obj.tags
        hw = t.get("highway")
        if hw not in WALK:
            continue
        foot, access = t.get("foot"), t.get("access")
        if foot in ("no", "private", "use_sidepath"):
            continue
        if access in ("no", "private") and foot not in OK_FOOT:
            continue
        if hw == "service" and t.get("service") in BAD_SERVICE and foot not in OK_FOOT:
            continue
        if t.get("area") == "yes" and hw != "pedestrian":
            continue
        refs = []
        keep = False
        for n in obj.nodes:
            if not n.location.valid():
                continue
            lat, lon = n.location.lat, n.location.lon
            if inbox(lat, lon):
                keep = True
            nodes[n.ref] = (round(lat, 6), round(lon, 6))
            refs.append(n.ref)
        if keep and len(refs) > 1:
            ways.append(refs)
    elif obj.is_area():
        name = (obj.tags.get("name") or "")
        if not any(all(p in name for p in rule) for rule in NAME_RULES):
            continue
        for ring in obj.outer_rings():
            pts = [(round(n.lat, 6), round(n.lon, 6)) for n in ring]
            if pts and inbox(*pts[0]):
                campus.append({"name": name, "ring": pts})

used = set(r for w in ways for r in w)
json.dump({"nodes": {str(k): v for k, v in nodes.items() if k in used}, "ways": ways},
          open(f"{out}/ways.json", "w"))
json.dump(campus, open(f"{out}/campus.json", "w"))
print("ways", len(ways), "nodes", len(used), "campus rings", len(campus))
for c in campus:
    la = [p[0] for p in c["ring"]]; lo = [p[1] for p in c["ring"]]
    print(" ", c["name"], len(c["ring"]), round(min(la), 4), round(max(la), 4), round(min(lo), 4), round(max(lo), 4))
