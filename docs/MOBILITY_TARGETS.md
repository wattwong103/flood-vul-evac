# Mobility targets from the OTP household travel surveys

**Task:** BKK-038a · **Decided:** North, 24 December 2026 · **Status of the numbers:** private

This note says what the mobility targets are, how they are computed and what
they can and cannot tell the model. It holds **no survey-derived number**. The
targets table is written outside git and stays private until OTP's reuse terms
for the surveys are confirmed.

Targets are evidence about what the mobility model assumes. Nothing in this
task changes a model prior; calibration is BKK-038b.

## The two surveys

| | Household Travel Survey 2017 | Bangkok Travel Demand Survey 2021 |
|---|---|---|
| Registry id | `otp-hts-2017` | `otp-btds-2021` |
| Registry status | `verify` | `verify` |
| Area | Bangkok and seven neighbouring provinces | the same eight provinces |
| Day described | the respondent's last working day | the survey day |
| Period | 2017 | November 2021 to April 2022, during the pandemic |
| Ages | 4 to 80 | 5 and over |
| Trips recorded | all the respondent reported | only trips longer than 500 m |
| Asked only here | — | travel ability; household vehicle ownership as yes/no; weekly trips before and during the pandemic |
| Expansion weights | none | none |

Both are person-level data with free-text address fields and no reuse terms on
file. `verify` means they may be named in documentation and never read by a
run. North's decisions: process them on the machine that holds them; keep the
aggregates out of git until the terms are confirmed; use both surveys, each for
what it suits; describe the whole survey region; report every target
unweighted and re-weighted side by side.

## What is read

`pipeline/bkkflow/sources/travel_survey.py` requests a fixed list of columns
from each workbook and nothing else: home province, age, sex, household car and
motorcycle ownership, travel ability and weekly trip frequency (2021), and for
each trip its purpose, main mode, departure and arrival time, duration and
distance.

Address, building, soi, road and place-name columns are never requested, and
neither are the record, supervisor and household identifiers. Tests pin both
column lists. The workbooks are read in memory; no extract or cache of the rows
is written anywhere.

Two things about the 2017 workbook are read off the blank questionnaire, not an
OTP code list, and are **assumptions**: its mode codes are numbered down the
form's columns (1 car driver … 11 walk or cycle … 15 other), and sex is coded
1 male, 2 female as in the 2021 codebook. The observed frequency of each mode
code is consistent with that numbering. A code that maps to nothing is kept as
`unknown` and counted, not dropped.

## The targets

`pipeline/bkkflow/mobility_targets.py` turns one survey's people and trips into
tidy rows: target, survey, weighting, group, statistic, value, respondents,
suppressed.

| Target | What it measures | Model assumption it informs |
|---|---|---|
| `trips_per_person_day` | recorded trips per person, people with no trip included | overall trip rate; the published 2017 control is 1.97 |
| `trip_making` | share who made at least one trip, and who made none | how many agents stay home all day |
| `participation` | share of people with at least one trip for a purpose | `ActivityProfile.participation` |
| `departure_hour`, `departure_hour_share` | when trips for a purpose start | `start_hour_mean`, `start_hour_sd` |
| `stay_duration_s` | time from arriving to leaving for home, on out-and-back days | `duration_mean_s`, `duration_sd_s` |
| `trip_distance_km` | distance by mode group | how far each mode is used |
| `mode_share_by_distance` | mode shares within a distance band | which modes a two-mode model omits |
| `walk_or_vehicle_by_distance` | walking or cycling against everything else, by distance band | the 1,200 m threshold and vehicle share in `_mode_for` |
| `vehicle_access` | household has a car, a motorcycle only, or neither | `mobility_profiles` shares |
| `travel_ability` (2021) | travels unaided, needs help, cannot travel | the `reduced_mobility` share |
| `weekly_trips` (2021) | weekly trips before and during the pandemic | how far 2021 travel sat below normal |

**Purposes.** The surveys code purposes differently. Each keeps its own detail,
and both fold into a common grouping used for the targets: `work` (work, and
work-related business in 2017), `education`, `other` (shopping, social,
personal errands, escorting), and `home`. Neither survey separates health care,
which the model treats as its own purpose, and only 2021 separates shopping and
social trips from errands.

**Modes.** Sixteen codes in 2021 and fifteen in 2017 fold into walk or cycle,
motorcycle, car, bus and van, rail, taxi and ride-hail, and other. The model
has two modes, so `walk_or_vehicle_by_distance` gives its split directly and
`mode_share_by_distance` shows what that split hides.

## Weighting

Neither workbook carries expansion weights and both samples lean toward
working-age adults. Every target is therefore reported twice:

- **`unweighted`** — as the sample gives it.
- **`post_stratified`** — each person stands for their cell's population shared
  equally among the people in the cell (`pipeline/bkkflow/survey_weights.py`).
  Cells are home province by age band (5–14, 15–24, 25–44, 45–59, 60+).

The population margins come from the approved WorldPop 2026 age structures
summed inside each province's OSM boundary
(`pipeline/build_population_margins.py`,
`data/curated/population/province_age_margins.csv`). They are modelled
population, not registered population, and the staged rasters give each age
band for both sexes together, so **sex is not a weighting dimension**. The
registered age-by-sex table from DOPA was the first choice; its portal refused
automated access, so its terms could not be checked from the build
environment. The weighting code accepts margins split by sex if that table is
supplied later.

What the weighting reports instead of hiding:

- a cell with too few respondents is merged with the next age band, and listed;
- a population cell nobody answered for is listed as uncovered, and nobody's
  weight is stretched to stand for it;
- a group still too small after merging is weighted and listed as thin;
- the effective sample size, which says what unequal weights cost.

Weighting corrects the sample's province and age mix. It cannot correct for who
agreed to answer within a cell: if car owners answered more readily than their
neighbours of the same age, that lean remains in both columns.

## Disclosure rule

A cell with fewer people than the project's minimum reported count (20,
`privacy.minimum_reported_count` in `config/population.json`) shows neither its
value nor its count. Where cells are shares of one total and exactly one would
be hidden, the next smallest is hidden too, since the hidden count could
otherwise be found by subtraction. A category nobody is in has no row.

`pipeline/build_mobility_targets.py` refuses an output directory inside any git
work tree and prints counts only, never a target value.

## What the surveys cannot say

- **Short trips.** The 2021 survey has no trip under 500 m, and the model's
  short walking trips are in that range. The surveys inform longer trips and
  vehicle use, not the total number of trips the model generates.
- **Trip chaining.** Most respondents record one trip out and one home. Stay
  durations use those days only.
- **Children under five** are in neither survey, and under-fifteens are thinly
  sampled.
- **Normal travel in 2021.** Its trip rates and timing describe pandemic-period
  travel. The 2017 values sit beside them, and `weekly_trips` shows the gap as
  respondents reported it.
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
reports, and the number of suppressed cells.
