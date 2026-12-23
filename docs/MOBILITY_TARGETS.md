# Mobility targets from the OTP household travel surveys

**Task:** BKK-038a · **Decided:** North, 24 December 2026 · **Status of the numbers:** private

This note says what the mobility targets are, how they are computed and what
they can and cannot tell the model. It holds **no survey-derived number**. The
targets table is written outside git and stays private until OTP's reuse terms
for the surveys are confirmed.

Targets are descriptive evidence about what the mobility model assumes. Nothing
in this task changes a model prior, and the targets are not yet calibration
targets: deciding what the model is tuned to is BKK-038b.

## The two surveys

| | Household Travel Survey 2017 | Bangkok Travel Demand Survey 2021 |
|---|---|---|
| Registry id | `otp-hts-2017` | `otp-btds-2021` |
| Registry status | `verify` | `verify` |
| Area | Bangkok and seven neighbouring provinces | the same eight provinces |
| Day described | the respondent's last working day | the survey day |
| Period | 2017 | November 2021 to April 2022, during the pandemic |
| Ages | 4 to 80, per the questionnaire | not stated in the codebook |
| Trips recorded | all the respondent reported | only trips longer than 500 m, per the codebook |
| Asked only here | — | travel ability; household vehicle ownership as yes/no; weekly trips before and during the pandemic |
| Expansion weights | none | none |

Both are person-level data with free-text address fields and no reuse terms on
file. `verify` means they may be named in documentation and never read by a
run. North's decisions: process them on the machine that holds them; keep the
aggregates out of git until the terms are confirmed; use both surveys, each for
what it suits; describe the whole survey region; report every target
unweighted and re-weighted side by side.

The targets describe the whole survey region. The model's city run covers the
50 Bangkok districts only, so a target is not a statement about that area.

## What is read

`pipeline/bkkflow/sources/travel_survey.py` requests a fixed list of columns
from each workbook and nothing else: home province, age, sex, household car and
motorcycle ownership, travel ability and weekly trip frequency (2021), and for
each trip its purpose, mode, departure and arrival time, duration and distance.

Address, building, soi, road and place-name columns are never requested, and
neither are the record, supervisor and household identifiers or the member
number within the household. Tests pin both column lists. The 2017 workbook is
read by column position, so its header row is checked at every requested
position before any data row is read, and a workbook with another layout is
refused. The workbooks are read in memory; no extract or cache of the rows is
written anywhere.

A blank is never turned into an answer. A blank ownership field stays unknown
and is left out of the vehicle-access shares; a blank purpose or an unlisted
code is kept as `unknown` and counted; a blank home province stays blank.

Three things about the 2017 workbook are read off the blank questionnaire and
the file's structure, not an OTP code list, and are **assumptions**:

- its mode codes are numbered down the form's columns (1 car driver … 11 walk
  or cycle … 15 other);
- sex is coded 1 male, 2 female, as in the 2021 codebook;
- a row without a trip number is a further leg of the trip above it. A trip's
  distance and duration are summed over its legs, and its mode is that of its
  longest leg with a recorded distance. Legs without a recorded distance add
  nothing, so such a trip's distance can be understated.

Distances in both surveys are the respondent's own estimate of how far they
travelled. The model measures distance along its network, so a distance band
here and a distance in the model are not the same quantity.

## The targets

`pipeline/bkkflow/mobility_targets.py` turns one survey's people and trips into
tidy rows: target, survey, weighting, group, statistic, value, respondents,
suppressed. The builder adds a `caveat` to every row, naming what must be known
about that survey before a number is used.

| Target | What it measures | Model assumption it informs |
|---|---|---|
| `trips_per_person_day` | recorded trips per person, people with no trip included | overall trip rate |
| `trips_per_person_day_over_500m` | the same, counting only trips over 500 m | the one trip rate the two surveys can be compared on |
| `trip_making`, `trip_making_over_500m` | share who made at least one such trip, and who made none | how many agents stay home all day |
| `participation` | share of people with at least one trip for a purpose | `ActivityProfile.participation` |
| `departure_hour`, `departure_hour_share` | when trips for a purpose start | `start_hour_mean`, `start_hour_sd` |
| `stay_duration_s` | time from arriving somewhere to setting off again | `duration_mean_s`, `duration_sd_s` |
| `mode_share`, `trip_distance_km` | share of trips by mode group, and how far each is used | which modes a two-mode model omits |
| `walk_or_vehicle_by_distance` | walking or cycling against everything else, by distance band | the 1,200 m walking threshold in `_mode_for` |
| `long_trip_mode_by_access` | for trips of 1.2 km or more: on foot, private vehicle, or public and hired transport, by what the household owns | what `_mode_for` does with people who have no vehicle |
| `vehicle_access` | lives in a household with a car, a motorcycle only, or neither | `mobility_profiles` shares |
| `travel_ability` (2021) | travels unaided, needs help, cannot travel | the `reduced_mobility` share |
| `weekly_trips` (2021) | weekly trips before and during the pandemic, as respondents recalled them in bands | the direction of the pandemic effect |

Notes on reading them:

- **Trip rate.** The 2021 survey recorded no trip of 500 m or less, so its
  full trip rate and its share making no trip are not comparable with a full
  diary. The `_over_500m` rows cut both surveys the same way. The published
  2017 figure of 1.97 trips per person per day comes from this same 2017
  survey with OTP's own weighting; matching it checks that trips are being
  counted as OTP counted them, and is not independent evidence.
- **Participation.** The surveys' purposes fold into `work`, `education`,
  `other` and `home`. `other` covers shopping, social trips, errands and
  escorting, so it corresponds to the model's shopping, health-care and
  social profiles taken together, not to any one of them. The 2021 survey has
  no code for work-related business or escorting, so those trips sit under
  other codes there.
- **Departure time.** Means, standard deviations and quartiles count a day
  from 03:00, so a trip at 01:00 belongs to the evening before. The hourly
  shares use the clock hour. A purpose with a morning and an evening peak is
  poorly described by a mean; use the hourly shares.
- **Stay duration.** A stay runs from arriving to the next departure, so the
  last stop of a day, and any stay that ends after the diary does, is absent.
- **Vehicle access** is the share of people living in an owning household, not
  the share who can use the vehicle. The model's profiles also carve out a
  reduced-mobility group with no vehicle, so the shares are not like for like.
- **Modes.** Sixteen codes in 2021 and fifteen in 2017 fold into walk or
  cycle, motorcycle, car, bus and van, rail, taxi and ride-hail, and other. In
  `long_trip_mode_by_access`, private vehicle means car or motorcycle.

## Weighting

Neither workbook carries expansion weights, so a raw sample share is not a
population share. Every target is reported twice, for the same people:

- **`unweighted`** — each person counts once.
- **`post_stratified`** — each person stands for their cell's population shared
  equally among the people in the cell (`pipeline/bkkflow/survey_weights.py`).
  Cells are home province by age band (5–14, 15–24, 25–44, 45–59, 60+).

Both tables describe the people the weighting can place: those with an age in
a band and a home province the margins cover. Were the raw table to hold more
people, the difference between the two would isolate the rest.

The population margins come from the approved WorldPop 2026 age structures
summed inside each province's OSM boundary
(`pipeline/build_population_margins.py`,
`data/curated/population/province_age_margins.csv`). Their limits:

- they are modelled population, not registered population;
- the staged rasters give each age band for both sexes together, so **sex is
  not a weighting dimension**;
- a 2026 age structure is applied to surveys from 2017 and 2021;
- the 60+ margin includes people over 80, whom the 2017 survey did not cover.

The registered age-by-sex table from DOPA was the first choice. Its portal
refused automated access, so its terms could not be checked from the build
environment. The weighting code accepts margins split by sex if that table is
supplied.

What the weighting does with a cell it cannot weight well:

- an age band nobody answered for is listed as uncovered and is never folded
  into a neighbour, so nobody's weight is stretched to stand for it;
- an age band with too few respondents joins the next band that has people,
  and the merge is listed. People in a merged cell share one weight, so the
  merge does not correct the age mix inside it;
- a group still too small after merging gets no weight and is listed as thin.

The effective sample size says what the unequal weights cost. It does not
allow for people being sampled together in households.

**Weighting by province and age does not correct household vehicle
ownership.** The vehicle-access, mode and distance targets may carry the
sample's lean in both columns. A population margin on household vehicle
ownership would be the remedy; none is in hand.

## No intervals

No target carries a confidence interval. Respondents are clustered in
households and weighted, and neither is accounted for, so a difference between
two rows — two surveys, two weightings, two groups — is not a tested
difference. Household-level resampling is the natural way to add intervals and
belongs with BKK-038b.

## Disclosure rule

- A cell with fewer people than the project's minimum reported count (20,
  `privacy.minimum_reported_count` in `config/population.json`) shows neither
  its value nor its count.
- A share is also hidden when the people not in it are that few.
- Where cells are shares of one total, the hidden cells must together hold at
  least the minimum, so further cells are hidden until they do. Among modes
  the extra cell is another vehicle mode, never walking, because the
  walk-or-vehicle split publishes the walking share separately.
- Distance statistics for a mode are hidden whenever that mode's share is.
- The 5th and 95th percentiles need five times the minimum.
- A category nobody is in has no row.
- The provenance file masks every count below the minimum and reports no
  weight.

These rules blunt subtraction between the published cells. They are not a proof
against every comparison of overlapping tables, which is one more reason the
table stays private. `pipeline/build_mobility_targets.py` refuses an output
directory inside any git repository, refuses when it cannot tell, and prints
only the number of rows and of suppressed cells.

## What the surveys cannot say

- **Short trips.** With no trip of 500 m or less in 2021, the surveys inform
  longer trips and vehicle use, not the total number of trips the model
  generates.
- **A pre-pandemic baseline for 2021.** The 2017 values sit beside the 2021
  ones, but the two differ in year, day type, trip floor and purpose codes as
  well as in the pandemic, so 2017 is not a like-for-like baseline.
  `weekly_trips` is retrospective recall in bands, not a measured change.
- **Day type.** One survey asks about the last working day; the other about
  the survey day, whatever day that was.
- **Children under five** are outside the weighting frame.
- **Flood behaviour.** These are ordinary-day diaries. They say nothing about
  warning response, departure delay or destination choice in an evacuation.
- **Spatial pattern.** Origins and destinations are not read; no target is
  spatial.

## Reproducing the table

```
python pipeline/build_population_margins.py
python pipeline/build_mobility_targets.py --btds-2021 <workbook.xlsx> --hts-2017 <workbook.xlsx> \
    --population data/curated/population/province_age_margins.csv --out-dir <outside any git repository>
```

The builder writes `mobility_targets.csv`, `mobility_targets.json` and a
provenance file recording input file names and hashes, reader and weighting
reports with small counts masked, and the number of suppressed cells.
