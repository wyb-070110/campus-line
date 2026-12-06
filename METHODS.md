# Methods and sources

How the map's numbers are made, and the literature each choice was checked against (December 2026).
Every reference below was checked to exist: DOIs resolved on Crossref; official pages opened.

## Rents (`build/rent.py`)

| Step | What we do | Checked against |
|---|---|---|
| Source | Tenancy Services bond lodgements, quarterly medians and quartiles per SA2 × bedrooms × dwelling type; last 4 quarters pooled; cells under 12 leases dropped | New bonds are the "flow" measure, i.e. rents agreed now ([Stats NZ, new CPI rent methodology](https://www.stats.govt.nz/methods/new-methodology-for-rental-prices-in-the-cpi/); [Tenancy Services: MBIE vs Trade Me figures](https://www.tenancy.govt.nz/rent-bond-and-bills/market-rent/difference-between-mbie-and-trade-me-rental-figures/)) |
| Room lets / social rents mixed into whole-unit leases | Multi-bed cell dropped if its lower quartile is under 95% of the area's 1-bed median, or if its spread is two-humped (upper quartile > 2 × lower quartile **and** lower quartile < 75% of the median) | Spread checks for skewed data: Hubert & Vandervieren 2008, [doi:10.1016/j.csda.2007.11.008](https://doi.org/10.1016/j.csda.2007.11.008); cleaning of rental listings: Boeing & Waddell 2017, [doi:10.1177/0739456X16664789](https://doi.org/10.1177/0739456X16664789) |
| Missing cells | Similar nearby areas: inverse distance squared × apartment-share similarity × lease count, weighted median; averaged with the area's own next size × neighbours' size ratio. Leave-one-out on 360 measured cells: 3.1–3.9% median error | Power-2 IDW: Shepard 1968; review in Li & Heap 2014, [doi:10.1016/j.envsoft.2013.12.008](https://doi.org/10.1016/j.envsoft.2013.12.008). Housing submarkets beat pure distance (Auckland data): Bourassa, Cantoni & Hoesli 2007, [doi:10.1007/s11146-007-9036-8](https://doi.org/10.1007/s11146-007-9036-8). Auxiliary-variable interpolation: Montero & Larraz 2011, [doi:10.1080/10835547.2011.12091301](https://doi.org/10.1080/10835547.2011.12091301) |
| Previous year | Area's own previous year × its 2-bedroom change (backtest on 1,388 cells: 3.1% median error) | Flow-measure consistency: Adams et al. 2024, [doi:10.1257/aeri.20220685](https://doi.org/10.1257/aeri.20220685) |
| City Centre 3+ bedrooms | Trade Me asking rents (snapshot in `tm_cbd_snapshot.json`), split by street into inner-city and waterfront groups (no price cut); inner-city median, damped by each area's 2-bed level; waterfront as a rough median | Asking vs agreed rents, over-priced listings stay longer: Allen, Rutherford & Thomson 2009, [doi:10.1007/s11146-007-9092-0](https://doi.org/10.1007/s11146-007-9092-0); listing snapshots over-sample long stays: Anily, Hornik & Israeli 1999, [doi:10.1080/07350015.1999.10524826](https://doi.org/10.1080/07350015.1999.10524826); online listings as a supplement to agreed rents: Boeing, Wegmann & Jiao 2020, [doi:10.1177/0739456X20904435](https://doi.org/10.1177/0739456X20904435) |
| Small samples (3–11 listings) | Distribution-free confidence interval for the median from order statistics, coverage stated (e.g. 75% with 3 listings) | Thompson 1936, [doi:10.1214/aoms/1177732502](https://doi.org/10.1214/aoms/1177732502); Campbell & Gardner 1988, [doi:10.1136/bmj.296.6634.1454](https://doi.org/10.1136/bmj.296.6634.1454) |

## Commute (`build/build2.py`, page)

| Step | What we do | Checked against |
|---|---|---|
| Walking speed | 80 m/min default (slow option 70, ~design value) | Design speeds 1.2–1.25 m/s: Knoblauch, Pietrucha & Nitzburg 1996 (TRR 1538); younger adults walk faster: Bohannon & Andrews 2011, [doi:10.1016/j.physio.2010.12.004](https://doi.org/10.1016/j.physio.2010.12.004) |
| "Direct" | Off the bus ≤ 5 min walk from campus, train ≤ 9 min, ferry ≤ 20 min (always marked not recommended). UoA maps count to the campus edge; AUT, Massey and UP Education maps count times to the library or building door (`door_walk`), with the door ≤ 900 m from the stop (Massey 1,000 m) | People walk further to trains than buses: Daniels & Mulley 2013, [doi:10.5198/jtlu.v6i2.308](https://doi.org/10.5198/jtlu.v6i2.308); El-Geneidy et al. 2014, [doi:10.1007/s11116-013-9508-z](https://doi.org/10.1007/s11116-013-9508-z) |
| Trip home | For each bus or train, the campus stop that lets you leave class latest (departure minus walk) | Same rule as the trip in (arrival plus walk) |
| Frequent line | Weekday morning peak **and** daytime every 15 min or better (AT also requires weekends; per-line data would wrongly drop paired lines such as 25B + 25L) | [AT frequent network: every 15 min, 7am–7pm, 7 days](https://at.govt.nz/bus-train-ferry/bus-services/frequent-buses-on-key-routes); turn-up-and-go threshold near 11 min: Fan & Machemehl 2009, [doi:10.3141/2111-19](https://doi.org/10.3141/2111-19) |
| Timetable | Arrive-by from the published GTFS timetable | Schedule-based results differ from real operation: Wessel & Farber 2019, [doi:10.5198/jtlu.2019.1502](https://doi.org/10.5198/jtlu.2019.1502) — hence the "arrive early by" setting |
| AUT shuttle | City–South only, not in AT's feed. Semester weekday trips typed into `build/shuttles.json`; no weekend trips; the map line is a straight dash because AUT publishes no route. Re-check when AUT posts a new year's timetable | [AUT shuttle buses](https://www.aut.ac.nz/student-life/around-campus/getting-around-aut/shuttle-buses) (2026 timetable, checked 2026-12-07) |
| Fares | AT tertiary HOP fares by zone, $50 weekly cap; MEX (Mahu City Express) is a private coach: own tickets, $140 weekly pass; the AUT shuttle is priced on its own too ($5 one way for students, 10 trips a week); ferries not in the zone fares | [AT fares](https://at.govt.nz/bus-train-ferry/fares-and-discounts/bus-and-train-fares); [Mahu City Express fares](https://www.mahucityexpress.co.nz/luxury-commuting/#fares) |

## Not adopted (and why)

- **Only the last 6 months of bonds** (MBIE's market-rent window): too few CBD leases per cell; Auckland rents moved under 1% over the year, so the 12-month pool adds little lag.
- **Walk-only zone shortened to 0.8–1 km**: a user decision (1.5 km).
- **Range queries over an arrival window** (accessibility research): the page answers one concrete question — when to leave for a given class time.
