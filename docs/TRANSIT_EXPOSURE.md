# Transit exposed to observed flooding

**Task:** BKK-057a · **Decided:** North, 24 December 2026 · **Status:** screening evidence

This note says what the transit flood-exposure report measures and what it
does not. The report is `data/curated/city/transit_flood_exposure.json`, built
by `pipeline/build_transit_exposure.py`.

## What it is

A statement about **location**: which transit stops and which stretches of
route shape stood where water was observed or mapped. The mobility model has no
transit mode, and this does not add one.

It is **not**:

- a model of service disruption, closure or delay;
- a statement about any particular station's flood defences;
- a description of today's network.

## The network

The Namtang GTFS feed (`otp-namtang-gtfs-2019-2020`, registry status
`permitted`): OTP's multi-agency journey-planner feed, held by the project
under North's confirmation of 24 December 2026 that it may be used and that
derived values may be published. It carries bus, metro, light rail, rail and
ferry stops, routes and a shape for every trip.

What to keep in mind about it:

- **It is the 2019–2020 network.** Lines opened since are absent.
- **It does not say what is elevated, at grade or underground.** A wet pixel
  under an elevated station and under a street-level bus stop count alike.
- **About half its stops lie outside Bangkok** and are left out; the report
  says how many.
- **One route shape was defective**: a circular bus route drawn around its loop
  about two hundred times. `sources/transit_gtfs.py` cuts any such shape to one
  lap and counts it. Without that, the feed held about 7,000 km of route that
  does not exist.
- Some stops are served by no trip. They are reported as `unserved`.

Modes follow GTFS `route_type`: bus (3), ferry (4), rail (2), metro (1), light
rail (0, which is how the feed codes the BTS Skytrain). A stop served by two
modes is counted under each.

## Two kinds of evidence, never mixed

### Satellite water, citywide

The JRC Global Surface Water yearly classification at its source 30 m
resolution, for 2010, 2011, 2012 and 2020, inside the Bangkok boundary. This is
the same mask and the same line sampling the road-connectivity screening uses
(`observed_evac.water_mask`, `observed_evac.edges_in_water`), so roads and
transit are judged by one rule.

- **A stop is wet** when the pixel under it is water. "Wet or adjacent" widens
  that to the nine pixels around the stop. A stop position and a 30 m pixel are
  both coarse, and the two numbers bracket that.
- **A route shape** is cut into 100 m pieces, each tested at its start, middle
  and end. A piece joins two points on the shape, so on a bend it is a chord.
- **Route length** is the length of the feed's service shapes. A street used by
  several routes counts once per shape, so this is service length, not road
  length.

Yearly satellite water includes rivers and canals. Two things follow:

- **Ferry piers have their own row.** They stand at water by design.
- **Stops wet in every year are counted apart.** That is permanent water or a
  misplaced point, not flooding.

The satellite record also has a known weakness for this city: it shows less
water in 2011, the year of the largest flood, than in 2020. A cloud-free
optical image is hard to get during a flood, and water under buildings and
trees is not seen. Low numbers for 2011 here do not mean little was flooded.

### Mapped flood extents, inside the pilot areas only

The mapped event extents for 2006, 2010 and 2011 (GISTDA extents redistributed
by MitrEarth, `mitrearth-provincial-geohazard-bangkok`), tested only for stops
and route pieces inside the four pilot areas.

The extents are cut to the pilot areas before anything is tested against them
(`transit_exposure.clip_extents_to_areas`). The 2011 extent outside the pilots
is held out for the future hydraulic model (BKK-053 D1), and using it here
would leave nothing unseen to validate that model against. A stop or route
piece outside every pilot is never tested and carries no flag at all, which is
different from a flag of "not wet".

A route piece belongs to the pilot its middle lies in, and is wet when its
start, middle or end lies in that pilot's extent.

## Reading the two side by side

The two sources disagree sharply for 2011, and that is expected: the mapped
extent is a drawn footprint of the event, and the satellite classification is
what an optical sensor could see in that year. Neither is a depth. They are
reported in separate sections and are not combined into one figure.

## What it cannot say

- Whether a service ran, was diverted or stopped.
- Whether a station flooded. Entrances, platforms and track are not in the
  feed; only the stop point and the route line are.
- Anything about depth or duration.
- Anything about people: no ridership is used. Stops are not weighted by how
  many departures or passengers they have.
- Anything outside Bangkok, or about lines opened after 2020.

## Reproducing it

```
python pipeline/stage_transit_gtfs.py --feed <namtang-gtfs.zip>
python pipeline/build_transit_exposure.py
```

Staging checks the zip against the hash pinned in the source registry and reads
it in memory; nothing is extracted. The build writes the tracked summary and,
untracked, per-stop and per-segment tables under `data/curated/city/transit/`
for a later map layer (BKK-057b).
