# Campus Line / 校园线

Campus Line covers the University of Auckland, AUT, Massey University (Albany) and UP Education (345 Queen Street). The UoA map is an unofficial interactive map of the Auckland bus and train lines that reach the University of Auckland City Campus with no transfer, and of when to leave home to arrive on time.

一个非官方的互动地图：哪些奥克兰公交和火车线路不用换乘就能到奥克兰大学 City Campus，以及住在哪里、几点出门才赶得上。

**Live site / 网址:** https://wyb-070110.github.io/campus-line/ (product page / 产品介绍)
**UoA City Campus map / 地图:** https://wyb-070110.github.io/campus-line/uoa/
**UoA Grafton Campus map / 地图:** https://wyb-070110.github.io/campus-line/uoa-grafton/
**Other campus maps / 其他校区地图:** [AUT City](https://wyb-070110.github.io/campus-line/aut/), [AUT North](https://wyb-070110.github.io/campus-line/aut-north/), [AUT South](https://wyb-070110.github.io/campus-line/aut-south/), [Massey Albany](https://wyb-070110.github.io/campus-line/massey/), [UP Education](https://wyb-070110.github.io/campus-line/up-cbd/)

## What it does / 功能

- Overview of every direct line, coloured the way Auckland Transport colours its own maps
- Line pages: first and last trips, peak and daytime frequency, clock-face pattern, every stop with the latest trip you can take
- Plan a trip: tap where you live (or search an address) to get the latest time to leave and the walking route
- Search by time: set your class time and get a map of how early each street needs to leave
- Rent map: pick how many people live together, a weekly budget and how early you are willing to leave; areas that fit both are highlighted and ranked
- 中文 / English

## How it updates / 自动更新

A GitHub Actions job (`.github/workflows/update.yml`) runs every night. It downloads Auckland Transport's GTFS timetable; if the feed changed (or the sample weekday has passed) it rebuilds every published campus map (`<path>/index.html`) and publishes them. The product page (`index.html`, `assets/`) is static and edited by hand; old links such as `/#rent` are forwarded to `/uoa/#rent`. Streets and land use from OpenStreetMap are refreshed once a month. You can also run it by hand from the Actions tab ("Run workflow", tick *force* to rebuild anyway).

每天夜里 GitHub Actions 会自动下载 AT 最新时刻表，有变化就重新生成网页并发布；街道和用地数据每月更新一次。也可以在 Actions 页面手动运行。

Build locally / 本地生成:

```
pip install osmium==4.3.2
python build/pipeline.py --force
```

`build/` holds the scripts, the page template (`template.html`), the campus list (`campuses.json`), the AUT shuttle's stops and times (`shuttles.json`, updated by hand) and the BusService route shapes (`bus.geojson`).

## Adding a campus

Each campus is one object in `build/campuses.json`:

- Required: `id`, `path` (output folder), `centre` (`[lat, lon]`), `brand` (short tag on the map/header), `title` (`{zh, en}`), `label` (`{zh, en}`), `publish` (`true` to build and commit nightly).
- Optional (defaults in `build/campus.py`): `walk` (`{bus: 400, train: 700, ferry: 1600}` m), `walk_only` (`1500` m), `stop_radius` (`1800` m), `osm` (`{name_has: ["Auckland", "Universit"], exclude: [], radius: 600, bbox: null, min_area: 2000}`), `dest` (`{p: centre, name: label}`), `marker` (`centre`), `stations` (`{radius: 2500, exclude: [...]}`).

Build one campus locally (even if `publish: false`):

```
python build/pipeline.py --offline --campus <id>
```

## Data / 数据来源

- Timetables: Auckland Transport GTFS (published 2026-12-03), CC BY 4.0
- Bus route shapes: Auckland Transport open data (BusService)
- Streets, land use and campus outline: © OpenStreetMap contributors, ODbL
- Rents: Tenancy Services rental bond data (MBIE), median weekly rent by Stats NZ SA2 area over the last four quarters; SA2 boundaries © Stats NZ, CC BY 4.0. One-bedroom figures for the last year are distorted by the bond system migration, so they are estimated from the last clean year (see `build/rent.py`).
- Basemap: Esri

Times are scheduled, not real-time. Check Auckland Transport before you travel.
时刻为计划时刻，不是实时数据，出行请以 AT 官方信息为准。
