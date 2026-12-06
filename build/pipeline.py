"""Rebuild uoa/index.html (the UoA map) from the latest Auckland Transport timetable.

Usage:  python build/pipeline.py [--force]

1. Download AT's GTFS feed.
2. Stop if it is the same feed as last time and the sample weekday has not passed
   (state kept in build/state.json), unless --force.
3. Make sure the OpenStreetMap extracts exist in .cache/ (streets, campus, coastline,
   land use). If not, download the New Zealand extract and rebuild them (needs pyosmium).
4. Fetch rents by area (rent.py), build the data bundle and write uoa/index.html.

Sets `changed=true|false` in $GITHUB_OUTPUT when run inside GitHub Actions.
"""
import hashlib, json, os, shutil, subprocess, sys, urllib.request, zipfile
from datetime import datetime
from zoneinfo import ZoneInfo


def halls_json():
    """student halls: a hand-checked file in build/ (official sites only); empty list if missing"""
    p = os.path.join(HERE, "halls.json")
    if not os.path.exists(p):
        p = os.path.join(CACHE, "halls_empty.json"); open(p, "w").write('{"halls": []}')
    return p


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
    req = urllib.request.Request(url, headers={"User-Agent": "uoa-commute-map-builder (GitHub Actions)"})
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


def main():
    force = "--force" in sys.argv
    os.makedirs(CACHE, exist_ok=True)
    z = os.path.join(CACHE, "gtfs.zip")
    fetch(GTFS_URL, z)
    sha = hashlib.sha256(open(z, "rb").read()).hexdigest()
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    fresh = state.get("weekday", "") >= today().isoformat()
    rent = os.path.join(CACHE, "rent.json")
    run(os.path.join(HERE, "rent.py"), CACHE, rent)      # rents are published monthly
    rsha = hashlib.sha256(open(rent, "rb").read()).hexdigest()
    if sha == state.get("sha256") and rsha == state.get("rent_sha256") and fresh and not force:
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

    shutil.copy(os.path.join(HERE, "bus.geojson"), os.path.join(CACHE, "bus.geojson"))
    bundle = os.path.join(CACHE, "bundle.json")
    run(os.path.join(HERE, "build2.py"), CACHE, bundle)
    fares = os.path.join(CACHE, "fares.json")
    run(os.path.join(HERE, "fares.py"), CACHE, bundle, fares)
    stations = os.path.join(CACHE, "stations.json")   # train stations near campus, for "where can I go from here"
    run(os.path.join(HERE, "stations.py"), os.path.join(CACHE, "gtfs"), json.load(open(bundle))["days"]["w"].replace("-", ""), stations)
    run(os.path.join(HERE, "assemble2.py"), os.path.join(HERE, "template.html"), os.path.join(ROOT, "uoa", "index.html"),
        "DATA=" + bundle, "BASE=" + os.path.join(CACHE, "base.json"), "ZONES=" + os.path.join(CACHE, "zones.json"), "RENT=" + rent, "FARES=" + fares, "HALLS=" + halls_json(), "STATIONS=" + stations)

    days = json.load(open(bundle))["days"]
    json.dump({"sha256": sha, "rent_sha256": rsha, "weekday": days["w"], "days": days, "built": today().isoformat()},
              open(STATE, "w"), indent=2)
    print("uoa/index.html rebuilt for", days)
    output("changed", "true")


if __name__ == "__main__":
    main()
