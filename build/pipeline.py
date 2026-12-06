"""Rebuild campus map pages (<path>/index.html) from the latest Auckland Transport timetable.

Usage:  python build/pipeline.py [--force] [--offline] [--campus <id>]

1. Download AT's GTFS feed (skipped with --offline).
2. Stop if it is the same feed, rents, campuses.json and shuttles.json as last time and the sample weekday
   has not passed (state kept in build/state.json), unless --force, --offline, or --campus.
3. Make sure the OpenStreetMap extracts exist in .cache/ (streets, campus, coastline,
   land use). If not, download the New Zealand extract and rebuild them (needs pyosmium).
4. Fetch rents by area (rent.py, skipped with --offline), then build the data bundle, fares,
   stations and <path>/index.html for each published campus (or the single --campus <id>).

Sets `changed=true|false` in $GITHUB_OUTPUT when run inside GitHub Actions.
"""
import hashlib, json, os, re, shutil, subprocess, sys, urllib.request, zipfile
from datetime import datetime
from zoneinfo import ZoneInfo
import campus


def halls_json(c, out):
    """student halls for one campus, from the hand-checked build/halls.json (official sites only).
    A university's own halls only show on that university's maps; independent ones (UniLodge) show everywhere.
    lib_official is the official page's distance to UoA's General Library, so it only stays on the UoA City map."""
    p = os.path.join(HERE, "halls.json")
    h = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {"halls": []}
    unis = {x.get("operator") for x in campus.load_all()}
    keep = []
    for x in h["halls"]:
        if x.get("operator") in unis and x.get("operator") != c.get("operator"):
            continue
        x = dict(x)
        if c["id"] != "uoa-city":
            x.pop("lib_official", None)
        keep.append(x)
    json.dump({**h, "halls": keep}, open(out, "w", encoding="utf-8"), ensure_ascii=False)
    return out


def today():
    return datetime.now(ZoneInfo("Pacific/Auckland")).date()   # GitHub runners are on UTC

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CACHE = os.path.join(ROOT, ".cache")
STATE = os.path.join(HERE, "state.json")
GTFS_URL = "https://gtfs.at.govt.nz/gtfs.zip"
PBF_URL = "https://download.geofabrik.de/australia-oceania/new-zealand-latest.osm.pbf"
OSM_FILES = ["ways.json", "campus.json", "base.json", "zones.json"]


def fetch(url, out):
    print("download", url, flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "campus-line-builder (GitHub Actions)"})
    with urllib.request.urlopen(req, timeout=900) as r, open(out + ".part", "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    os.replace(out + ".part", out)


def run(*args):
    print("+", " ".join(os.path.basename(a) if a.endswith(".py") else a for a in args), flush=True)
    subprocess.run([sys.executable, *args], check=True)


def output(key, val):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"{key}={val}\n")


def parse_args(argv):
    force = offline = False
    cid = None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--force":
            force = True; i += 1
        elif a == "--offline":
            offline = True; i += 1
        elif a == "--campus":
            if i + 1 >= len(argv):
                raise SystemExit("--campus requires a value")
            cid = argv[i + 1]; i += 2
        elif a.startswith("--campus="):
            cid = a.split("=", 1)[1]; i += 1
        else:
            raise SystemExit(f"unknown argument: {a}")
    return force, offline, cid


def sha256_file(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest() if os.path.exists(path) else ""


HASHED = re.compile(r"^[a-z]+\.[0-9a-f]{10}\.json$")


def put_hashed(obj, folder, stem):
    """Write obj as compact JSON to <folder>/<stem>.<hash>.json; return the file name."""
    raw = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    name = f"{stem}.{hashlib.sha256(raw).hexdigest()[:10]}.json"
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, name)
    if not os.path.exists(p):
        open(p, "wb").write(raw)
    return name


def prune_data(pages):
    """Delete content-named data files that no map page points at any more."""
    refs, dirs = set(), {os.path.join(ROOT, "data")}
    for page in pages:
        d = os.path.dirname(page)
        dirs.add(d)
        if os.path.exists(page):
            for u in re.findall(r'"((?:\.\./data/)?[a-z]+\.[0-9a-f]{10}\.json)"', open(page, encoding="utf-8").read()):
                refs.add(os.path.normpath(os.path.join(d, u)))
    for d in dirs:
        if os.path.isdir(d):
            for f in os.listdir(d):
                p = os.path.normpath(os.path.join(d, f))
                if HASHED.match(f) and p not in refs:
                    os.remove(p)


def site_stats(bundles):
    """Keep the product page's figures in step with the build: <span data-stat="...">
    lines:all (bus + train lines reaching any campus; only when every campus was built), campuses, halls."""
    p = os.path.join(ROOT, "index.html")
    if not os.path.exists(p):
        return
    s = open(p, encoding="utf-8").read()
    ids = {c["id"] for c in campus.load_all(published_only=True)}
    stats = {"campuses": len(ids), "halls": len(json.load(open(os.path.join(HERE, "halls.json")))["halls"])}
    if ids <= set(bundles):
        ms = [m for m, _ in {(r["m"], r["n"]) for i in ids for r in json.load(open(bundles[i]))["routes"] if not r.get("sh")}]
        stats["lines:all"] = f'{ms.count("bus")} + {ms.count("train")}'
    t = s
    for k, v in stats.items():
        t = re.sub(rf'(<span [^>]*data-stat="{k}"[^>]*>)[^<]*(</span>)', lambda m: f"{m.group(1)}{v}{m.group(2)}", t)
    if t != s:
        open(p, "w", encoding="utf-8").write(t)
        print("index.html figures updated")


def main():
    force, offline, cid = parse_args(sys.argv[1:])
    targets = [campus.get(cid)] if cid else campus.load_all(published_only=True)
    if not targets:
        print("no campuses to build")
        output("changed", "false")
        return

    os.makedirs(CACHE, exist_ok=True)
    z = os.path.join(CACHE, "gtfs.zip")
    rent = os.path.join(CACHE, "rent.json")
    csha = sha256_file(campus.CONFIG_PATH)
    ssha = sha256_file(os.path.join(HERE, "shuttles.json"))
    tsha = sha256_file(os.path.join(HERE, "template.html"))   # a page change rebuilds too

    if offline:
        sha = sha256_file(z)
        rsha = sha256_file(rent)
    else:
        fetch(GTFS_URL, z)
        sha = sha256_file(z)
        state = json.load(open(STATE)) if os.path.exists(STATE) else {}
        fresh = state.get("weekday", "") >= today().isoformat()
        run(os.path.join(HERE, "rent.py"), CACHE, rent)      # rents are published monthly
        rsha = sha256_file(rent)
        if (sha == state.get("sha256") and rsha == state.get("rent_sha256")
                and csha == state.get("campuses_sha256") and ssha == state.get("shuttles_sha256")
                and tsha == state.get("template_sha256") and fresh and not force and not cid):
            print("timetable unchanged, nothing to do")
            output("changed", "false")
            return
        g = os.path.join(CACHE, "gtfs")
        shutil.rmtree(g, ignore_errors=True)
        zipfile.ZipFile(z).extractall(g)

        if not all(os.path.exists(os.path.join(CACHE, f)) for f in OSM_FILES):
            pbf = os.path.join(CACHE, "nz.osm.pbf")
            fetch(PBF_URL, pbf)
            run(os.path.join(HERE, "osm_extract.py"), pbf, CACHE)
            run(os.path.join(HERE, "osm_base.py"), pbf, os.path.join(CACHE, "base.json"))
            run(os.path.join(HERE, "osm_zones.py"), pbf, os.path.join(CACHE, "zones.json"))
            os.remove(pbf)

    bus_cache = os.path.join(CACHE, "bus.geojson")
    if not offline or not os.path.exists(bus_cache):
        shutil.copy(os.path.join(HERE, "bus.geojson"), bus_cache)

    last_bundle = None
    bundles = {}
    built_paths = []
    for c in targets:
        cdir = os.path.join(CACHE, c["id"])
        os.makedirs(cdir, exist_ok=True)
        campus_json = os.path.join(cdir, "campus.json")
        others = [{"path": o["path"], "label": o["label"]}   # the campus switch on the map: the same university's other campuses
                  for o in campus.load_all(published_only=True) if o["id"] != c["id"] and o["brand"] == c["brand"]]
        json.dump({**c, "others": others}, open(campus_json, "w", encoding="utf-8"), separators=(",", ":"), ensure_ascii=False)
        bundle = os.path.join(cdir, "bundle.json")
        run(os.path.join(HERE, "build2.py"), CACHE, bundle, "--campus", c["id"])
        fares = os.path.join(cdir, "fares.json")
        run(os.path.join(HERE, "fares.py"), CACHE, bundle, fares, "--campus", c["id"])
        stations = os.path.join(cdir, "stations.json")   # train stations near campus, for "where can I go from here"
        run(os.path.join(HERE, "stations.py"), os.path.join(CACHE, "gtfs"),
            json.load(open(bundle))["days"]["w"].replace("-", ""), stations, "--campus", c["id"])
        out_html = os.path.join(ROOT, c["path"], "index.html")
        os.makedirs(os.path.dirname(out_html), exist_ok=True)
        b = json.load(open(bundle, encoding="utf-8"))
        g = b.pop("g")
        cdir_out, shared = os.path.dirname(out_html), os.path.join(ROOT, "data")
        files = {"data": put_hashed(b, cdir_out, "data"), "graph": put_hashed(g, cdir_out, "graph")}
        for k, src in (("base", os.path.join(CACHE, "base.json")), ("zones", os.path.join(CACHE, "zones.json")), ("rent", rent)):
            files[k] = "../data/" + put_hashed(json.load(open(src, encoding="utf-8")), shared, k)
        files_json = os.path.join(cdir, "files.json")
        json.dump(files, open(files_json, "w"), separators=(",", ":"))
        run(os.path.join(HERE, "assemble2.py"), os.path.join(HERE, "template.html"), out_html,
            "FILES=" + files_json, "FARES=" + fares, "HALLS=" + halls_json(c, os.path.join(cdir, "halls.json")), "STATIONS=" + stations,
            "CAMPUS=" + campus_json)
        last_bundle = bundle
        bundles[c["id"]] = bundle
        built_paths.append(f"{c['path']}/index.html")

    site_stats(bundles)
    prune_data({os.path.join(ROOT, x["path"], "index.html") for x in campus.load_all(published_only=True) + targets})
    days = json.load(open(last_bundle))["days"]
    json.dump({"sha256": sha, "rent_sha256": rsha, "campuses_sha256": csha, "shuttles_sha256": ssha,
               "template_sha256": tsha,
               "weekday": days["w"], "days": days, "built": today().isoformat()},
              open(STATE, "w"), indent=2)
    print(", ".join(built_paths), "rebuilt for", days)
    output("changed", "true")


if __name__ == "__main__":
    main()
