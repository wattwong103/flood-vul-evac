# Transit exposed to observed flooding

**Task:** BKK-057a · **Decided:** North, 24 December 2026 · **Status:** screening evidence

This note says what the transit flood-exposure report measures and what it
does not. The report is `data/curated/city/transit_flood_exposure.json`, built
by `pipeline/build_transit_exposure.py`.

## What it is

A statement about **location**: which transit stops and which stretches of
route shape lie where water was observed or mapped. The mobility model has no
transit mode, and this does not add one.

It is **not**:

- a model of service disruption, closure or delay;
- a statement that any line, station or service was flooded;
- a description of today's network.

## The network

The Namtang GTFS feed (`otp-namtang-gtfs-2019-2020`, registry status
`permitted`): OTP's multi-agency journey-planner feed, held by the project
under North's confirmation of 24 December 2026 that it may be used and that
derived values may be published. It carries bus, metro, light rail, rail and
ferry stops, routes and a shape for every trip.

What to keep in mind about it:

- **It is the 2019–2020 network.** Lines opened since are absent.
- **It does not say what is elevated, at grade or underground.** The BTS
  Skytrain (`light_rail`) is elevated; the MRT (`metro`) is underground or
  elevated. A wet figure for them is water at that map position, not water on
  the track.
- **About half its stops lie outside Bangkok** and are left out; the report
  says how many.
- **One route shape is broken and is left out.** One bus shape holds 64,179
  points over only 302 positions, jumping between them: about 7,000 km of line
  for a route whose other shape is 16 km. No single line can be recovered from
  it without inventing one, so `sources/transit_gtfs.py` leaves out any shape
  that keeps revisiting its points and names it in the staging record. Two
  trips run on it.
- Some stops are served by no trip. They are reported as `unserved`.

Modes follow GTFS `route_type`: bus (3), ferry (4), rail (2), metro (1), light
rail (0, which is how the feed codes the BTS Skytrain). A stop served by two
modes is counted under each.

## Two kinds of evidence, never mixed

### Satellite water, citywide

The JRC Global Surface Water yearly classification at its source 30 m
resolution, for 2010, 2011, 2012 and 2020, inside the Bangkok boundary. It is
the same water mask the road-connectivity screening uses
(`observed_evac.water_mask`). The sampling is this module's own.

- **A stop is wet** when the pixel under it is water. "Wet or adjacent" widens
  that to the nine pixels around the stop (about 80 m across), as a
  sensitivity: a stop position and a 30 m pixel are both coarse.
- **A route shape** is cut into 100 m pieces that follow the shape round its
  bends. Each piece is sampled four times, 25 m apart, and each sample stands
  for a quarter of the piece. **Wet length is the length the wet samples stand
  for.** A piece is never counted as wholly wet because one point of it is.
- **Route length** is the summed length of the feed's shapes. It is not road
  length: a street used by several shapes counts once per shape. It is not
  service either: a shape counts once however many trips run on it.

#### Permanent water is reported apart

Yearly satellite water includes rivers and canals, so most of what is "wet" is
not flooding:

- **Ferry piers have their own row.** They stand at water by design.
- **Water present in every year is given apart.** Each row carries the wet
  figure, the part of it wet in all four years (`_every_year`: a bridge, a
  canal crossing, a misplaced point) and the rest (`_not_every_year`). The two
  parts add up to the wet figure. About two thirds of the bus route length wet
  in 2010 or 2011 is wet in every year.

"Wet in every year" is a rule of thumb for permanent water, not a permanent
water layer. A place flooded in all four years would be counted as permanent,
and a canal the sensor saw in only some years would not.

#### What the satellite record gets wrong

- **It misses water.** An optical sensor does not see through cloud, trees or
  buildings, and a canal narrower than a 30 m pixel is often not classed as
  water. Even ferry shapes, which run on water, are only about 64% wet here. A
  pixel with no observation in a year counts as dry.
- **It does not pick out the 2011 flood.** The figures for 2011, the year of
  the largest flood in the period, are close to those for 2010. Low figures
  for 2011 do not mean little was flooded.
- **The 2020 figures are unexplained and are not evidence of flooding.** The
  2020 classification puts several times more water on transit lines than
  2010–2012 does, while its water area across the city is about the same as in
  2011 (the report gives the pixel counts). No major Bangkok flood is recorded
  for 2020. A change of sensor, shadow and mixed pixels are possible causes;
  none has been checked against imagery. The rows are kept so the problem is
  visible, with this warning written into the report itself.

### Mapped flood extents, inside the pilot areas only

The mapped event extents for 2006, 2010 and 2011 (GISTDA extents redistributed
by MitrEarth, `mitrearth-provincial-geohazard-bangkok`), tested only for stops
and route pieces inside the four pilot areas.

These are drawn footprints of an event, dated only by year. They are not
observations of each place. **Zero means outside the drawn extent, not that the
place did not flood.**

The extents are cut to the pilot areas before anything is tested against them
(`transit_exposure.clip_extents_to_areas`). The 2011 extent outside the pilots
is held out for the future hydraulic model (BKK-053 D1), and using it here
would leave nothing unseen to validate that model against. Two things keep
that boundary honest:

- The pilot areas are the four the rule names, fixed in code. Each stored area
  is checked against the area its config records, and the build stops if they
  differ. The report records each area's hash.
- A stop or route piece outside every pilot is never tested and carries no
  value at all, which is different from a value of "not wet".

A route piece belongs to the pilot its middle lies in, and its samples are
tested against that pilot's part of the extent only. A sample that falls just
outside the pilot reads dry: a small undercount at the boundary.

A year missing from the mapped layer stops the build. It is never reported as
a year with nothing flooded.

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

## Open method questions

- **A permanent-water layer.** Removing the classification's permanent class,
  or the mapped water bodies, would be a second way to set permanent water
  aside. It would also remove some flooding along the banks.
- **The 2020 rows.** North decided on 24 December 2026 to keep them, marked as
  unexplained. Checking sample sites against imagery could still explain them.
- **Weighting.** Stops and shapes could be weighted by departures. That is a
  different measure and would need its own review.

## Reproducing it

```
python pipeline/stage_transit_gtfs.py --feed <namtang-gtfs.zip>
python pipeline/build_transit_exposure.py
```

Staging checks the zip against the hash pinned in the source registry and reads
it in memory; nothing is extracted. The build checks the staged tables against
their staging record, and that record against the registry pin. It writes the
tracked summary, which names every input by its hash, and, untracked, per-stop
and per-piece tables under `data/curated/city/transit/` for a later map layer
(BKK-057b).

The staged tables live in a local, untracked folder, like every staged source
in this project. Someone who edits both a staged table and its record on their
own machine would not be caught by these checks; the hashes in the report are
what make a published figure traceable.
