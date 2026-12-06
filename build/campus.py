"""Load campus definitions from build/campuses.json and apply defaults.

CLI:
  python build/campus.py paths   -> print '<path>/index.html' for each published campus
  python build/campus.py dirs    -> print '<path>' for each published campus
"""
import json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "campuses.json")

DEFAULTS = {
    "walk": {"bus": 400, "train": 700, "ferry": 1600},
    "walk_only": 1500,
    "stop_radius": 1800,
    "osm": {"name_has": ["Auckland", "Universit"], "exclude": [], "radius": 600, "min_area": 2000},
    "stations": {
        "radius": 2500,
        "exclude": ["Waitemata", "Te Waihorotiu", "Karanga-a-Hape", "The Strand Auckland", "The Strand", "Britomart"],
    },
}


def _resolve(raw):
    c = dict(raw)
    lat, lon = c["centre"]
    c["walk"] = {**DEFAULTS["walk"], **c.get("walk", {})}
    c.setdefault("walk_only", DEFAULTS["walk_only"])
    c.setdefault("stop_radius", DEFAULTS["stop_radius"])
    osm = {**DEFAULTS["osm"], **c.get("osm", {})}
    if not osm.get("bbox"):
        r = osm["radius"]
        dlat = r / 110574
        dlon = r / (111320 * math.cos(math.radians(lat)))
        osm["bbox"] = [lat - dlat, lon - dlon, lat + dlat, lon + dlon]
    c["osm"] = osm
    dest = dict(c.get("dest") or {})
    dest.setdefault("p", list(c["centre"]))
    dest.setdefault("name", dict(c["label"]))
    c["dest"] = dest
    c.setdefault("marker", list(c["centre"]))
    c["stations"] = {**DEFAULTS["stations"], **c.get("stations", {})}
    return c


def load_all(published_only=False):
    items = [_resolve(x) for x in json.load(open(CONFIG_PATH, encoding="utf-8"))]
    return [c for c in items if not published_only or c.get("publish")]


def get(campus_id=None):
    items = load_all()
    if campus_id is None:
        return items[0]
    for c in items:
        if c["id"] == campus_id:
            return c
    raise SystemExit(f"unknown campus: {campus_id}")


def from_argv(argv):
    """Extract optional --campus <id> from argv; return (campus_dict, remaining_args)."""
    cid = os.environ.get("CAMPUS")
    rest = []
    i = 0
    while i < len(argv):
        if argv[i] == "--campus":
            if i + 1 >= len(argv):
                raise SystemExit("--campus requires a value")
            cid = argv[i + 1]
            i += 2
        elif argv[i].startswith("--campus="):
            cid = argv[i].split("=", 1)[1]
            i += 1
        else:
            rest.append(argv[i])
            i += 1
    return get(cid), rest


def all_osm_name_rules():
    """Union of osm.name_has patterns across all configured campuses."""
    rules, seen = [], set()
    for c in load_all():
        t = tuple(c["osm"]["name_has"])
        if t and t not in seen:
            seen.add(t)
            rules.append(list(t))
    return rules or [DEFAULTS["osm"]["name_has"]]


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "paths":
        for c in load_all(published_only=True):
            print(f"{c['path']}/index.html")
    elif len(sys.argv) == 2 and sys.argv[1] == "dirs":   # each map's folder: its page and its data files
        for c in load_all(published_only=True):
            print(c["path"])
    else:
        raise SystemExit("Usage: python build/campus.py paths|dirs")
