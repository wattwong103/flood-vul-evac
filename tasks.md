# BKK/FLOW — unfinished work

**Live list:** 11 October 2026; updated 20 October 2026 (paper scope,
BKK-016a, BKK-052, BKK-053, BKK-054), 21 October 2026 (BKK-055),
23 October 2026 (BKK-056), 10 November 2026 (BKK-056a) and 24 December 2026
(BKK-039a)

**Baseline:** `main` at merge commit `959d6f9` (PR #77)

**Evidence boundary:** the admitted four-area release remains demonstration
evidence; the city layer has no current result.

**Paper scope (North, 20 October 2026):** a bounded methods/demonstration paper
on the four-area release: one-at-a-time sensitivity (BKK-016a), related work
(BKK-052) and the observed-extent check (BKK-053). The citywide P0 gates
(BKK-034 to BKK-040) are stated future work in the manuscript, not submission
blockers. They still gate any citywide claim.

This is the forward-looking task list. Completed release work is intentionally
absent. Historical detail stays in
[`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md), while exact
release identities stay in
[`docs/RELEASE_EVIDENCE_2026-10-11.md`](docs/RELEASE_EVIDENCE_2026-10-11.md).

## How to use this list

- `READY` means the next owner can write a bounded implementation plan.
- `DECISION` means North or the scientific owner must choose the stated
  interpretation before implementation.
- `EXTERNAL` means the project needs evidence, data, permission or an account
  it does not currently hold.
- `BLOCKED` means another numbered task must pass first.
- `PARKED` means real work, but not part of the next pass.
- `IN PROGRESS` means a named owner has open work or pull requests against the
  task.

Each implementation task gets its own branch, tests and pull request. A task is
closed only when every acceptance criterion is evidenced. New data and run
outputs remain outside Git.

`Data steward` is currently an unassigned project role responsible for source
acquisition, licence review and checksum evidence. North must name or accept a
holder before work assigned to that role starts.

## Priority order

| Priority | Task | State | Next owner | Depends on |
|---|---|---|---|---|
| P0 | BKK-033 — durable release deposit | EXTERNAL | North / archive account owner | — |
| P0 | BKK-034 — population concept and independent controls | DECISION | North + population owner | — |
| P0 | BKK-035 — authoritative Bangkok boundary reconciliation | EXTERNAL | Data steward + North | — |
| P0 | BKK-036A — resolve citywide bare-earth terrain | EXTERNAL | Data steward | BKK-035 |
| P0 | BKK-036B — event forcing and observations | EXTERNAL | Data steward + flood owner | BKK-035 |
| P0 | BKK-036C — hydraulic model and held-out validation | BLOCKED | Flood-model owner | BKK-036A, BKK-036B |
| P0 | BKK-037 — verified evacuation destinations and capacities | EXTERNAL | Data steward + operators | BKK-035 |
| P0 | BKK-038a — mobility targets from the OTP household travel surveys | IN PROGRESS | Implementer (PR open), then North (OTP terms) | — |
| P0 | BKK-038b — Bangkok mobility calibration and joint sensitivity | DECISION | Mobility owner | BKK-034, BKK-038a |
| P1 | BKK-039a — BMA storeys as height evidence on OSM footprints | IN PROGRESS | Implementer (PR open), then North (review and merge) | — |
| P1 | BKK-039b — BMA footprints as the footprint source | DECISION | North + exposure owner | BKK-039a |
| P1 | BKK-039c — Open Buildings 2.5D height against the BMA reference | READY | Implementer | BKK-039a |
| P1 | BKK-040 — admitted citywide run | BLOCKED | Scientific owner + implementer | BKK-034, BKK-035, BKK-036A/B/C, BKK-037, BKK-038, BKK-039a/c, BKK-041 |
| P1 | BKK-041 — directed vehicle routing | READY | Implementer | — |
| P1 | BKK-042 — explicit run-scale identity in the UI | READY | Implementer | — |
| P1 | BKK-043 — comparison-figure presentation repair | READY | Implementer | — |
| P1 | BKK-044 — external release-ledger verifier | DECISION | North, then implementer | — |
| P1 | BKK-045 — machine-readable validation output | READY | Implementer | — |
| P1 | BKK-046 — reconcile stale status documentation | READY | Documentation owner | — |
| P1 | BKK-047 — expose the admitted pilot release in the app | BLOCKED | App owner | BKK-044 |
| P2 | BKK-048 — profile frontend performance concerns | PARKED | Implementer | — |
| P2 | BKK-049 — harden named-pilot identity edge cases | PARKED | Implementer | — |
| P2 | BKK-050 — complete paper metadata and ODbL statement | READY | Paper owner + authors | — |
| P2 | BKK-016a — four-area one-at-a-time sensitivity ensemble | IN PROGRESS | Implementer (sensitivity session; PR #79) | — |
| P2 | BKK-051 — prepare a submission package | BLOCKED | Paper owner | BKK-033, BKK-050, BKK-016a, BKK-052, BKK-053 |
| P2 | BKK-052 — related work and novelty defence | IN PROGRESS | Paper owner (related-work session) | — |
| P2 | BKK-053 — observed-extent plausibility check | IN PROGRESS | Paper owner (design note), then North (metric) | — |
| P1 | BKK-054 — GSW water-share denominator (yearly code 0 is mostly never-water) | IN PROGRESS | Implementer (BKK-054b PR), then paper owner | — |
| P1 | BKK-055 — site flood views: the flood, trips cut off, flood observations | IN PROGRESS | Implementer (BKK-055a design PR), then app owner | BKK-055h waits on PR #94 for 2010/2011 |
| P1 | BKK-056 — point-observation skill check with a baseline ladder | READY | Implementer (BKK-056b); Data steward (BKK-056c) | BKK-056c on an admitted point-observation source |
| P2 | BKK-057a — transit exposed to observed flooding | IN PROGRESS | Implementer (PR open), then North (review and merge) | BKK-039a (the `permitted` status) |
| P2 | BKK-057b — transit exposure on the site map | READY | App owner | BKK-057a |
| P2 | BKK-057c — OTP traffic zones as a reporting geography | READY | Implementer | BKK-039a |
| P2 | BKK-057d — MRT station ridership as time-of-day evidence | PARKED | Mobility owner | a rail mode in the model |

## P0 — evidence needed before stronger scientific or citywide claims

### BKK-033 — Deposit the admitted release independently

- Preserve the 239-file candidate and sibling ledger without changing either.
- Deposit the ZIP in durable storage controlled independently of this working
  Dropbox and obtain a stable public identifier or DOI.
- Record the deposit URL, identifier, licence, date, ZIP byte count and SHA-256;
  retrieve it again and verify SHA-256
  `e93fe4cebc965a5bd706908d0504468d1c949149f897a77f9e368c2d6a87403f`.
- Link the stable record from the repository and manuscript. A local copy or a
  repository release alone does not close this task.

### BKK-034 — Choose and ingest independent population controls

Decision required: choose whether the primary target is resident, registered
or de-facto/event-time population, and name its reference date. Keep the other
concepts as separate quantities rather than silently treating them as equal.

- Retrieve the exact approved DOPA/NSO resource with resource-level reuse
  terms, retrieval timestamp and checksum.
- Build and test a 50-district geography/date crosswalk; report every unmatched
  or changed unit.
- Publish raw WorldPop, official-control and reconciled totals side by side,
  with discrepancies and uncertainty by geography.
- Change the population version whenever control choice, crosswalk or weights
  change. Do not modify the admitted release retrospectively.

### BKK-035 — Reconcile the metropolitan and district boundaries

- Obtain an authoritative BMA and 50-district geometry with explicit reuse
  permission, or record a reviewed decision to retain the OSM geometries.
- Compare validity, CRS, topology, area and union coverage against the admitted
  OSM boundaries and publish the spatial differences.
- Recompute rather than repeat the historical `76.1429 km²` discrepancy; it is
  not a current city result until reproduced on the admitted boundary set.
- Version the accepted geometry and add boundary-mismatch regression tests.

### BKK-036A — Resolve a citywide bare-earth terrain source

- Resolve whether the RTARF/RTSD catalogue leads to downloadable elevation
  tiles covering Bangkok; a survey index alone is insufficient.
- Record tile identities, access and redistribution terms, horizontal CRS,
  vertical datum, ground classification, resolution and checksums.
- Validate a representative Bangkok sample against independent checkpoints and
  publish bias/error by terrain setting.
- If RTARF/RTSD tiles are inaccessible or unfit, record the negative finding and
  evidence, keep BKK-036C and BKK-040 blocked, and open an approved alternative-
  source task before closing this investigation.
- Do not substitute SRTM-lineage or Copernicus DSM values for flood depth. See
  [`docs/CITY_SCALE_LIMITATIONS.md`](docs/CITY_SCALE_LIMITATIONS.md).

### BKK-036B — Admit forcing and event observations

- Select a historical event with timestamped rainfall, river level and tide
  boundary series plus time-specific observed flood extent.
- Licence-check, checksum and gap-audit every series; define timezone, datum,
  units and interpolation rules.
- Reserve observations, dates or areas for held-out validation before fitting.
  JRC annual water may be contextual evidence but is not event depth or timing.

### BKK-036C — Build and validate the city flood model

- Before coding, approve a method note choosing a shallow-water or storage-cell
  formulation and documenting drainage, infiltration, roughness, grid and time
  step assumptions.
- Pass mass-conservation, numerical-stability and resolution tests.
- Report calibration and held-out extent/depth metrics separately, including
  uncertainty and failure cases.
- Keep outputs labelled `modelled`; no result becomes operational through this
  task alone.

### BKK-037 — Verify evacuation destinations and integer capacities

- Replace hypothetical pilot destinations and unverified OSM candidates with
  operator-reviewed records carrying operator, status, capacity basis,
  accessible entrance, usable floor, opening conditions and inspection date.
- Record source, reuse terms and evidence for every field; unknown capacity
  remains null, never zero or an inferred default.
- Verify flood-safe access under the selected event before a destination is
  routable. Preserve the model's integerized-capacity conservation contract.

### BKK-038a — Build mobility targets from the OTP household travel surveys

North's decisions, 24 December 2026: process the 2017 and 2021 OTP household
travel surveys on the machine that holds them; keep the aggregates out of git
until OTP's reuse terms are confirmed; use both surveys, each for what it
suits; describe the whole survey region; report every target unweighted and
re-weighted side by side.

- Read each workbook through a fixed column list that holds no address,
  place-name or identifier column.
- Compute trip rate, trip making, participation, departure time, stay
  duration, distance and mode, vehicle access and travel ability, each with the
  number of people behind it; hide any cell under 20 people.
- Re-weight by home province and age band to open population margins, for
  the same people as the raw table, and report merged, uncovered and thin
  cells and the effective sample size.
- Write the table outside git. The repository holds the code, tests on made-up
  data and [`docs/MOBILITY_TARGETS.md`](docs/MOBILITY_TARGETS.md), with no
  survey-derived number.
- **Open for North:** confirm OTP's reuse terms before any target is published
  or used in a run; supply OTP's 2017 code list, since its mode codes, sex
  coding and trip-leg structure are read from the blank questionnaire and the
  file; supply DOPA's registered population by age, sex and province if the
  weighting should use registered population and sex.
- Not done here, for BKK-038b: intervals by household resampling; a population
  margin on household vehicle ownership; a Bangkok-only cut beside the
  whole-region targets.

### BKK-038b — Calibrate mobility and run interaction-aware sensitivity

Decision required: define the OTP target population, trip purposes, mode set,
time periods and meaning of weighted agents. BKK-038a supplies the evidence;
this task decides what the model is tuned to.

- Calibrate trip rate, timing, purpose, destination and mode jointly against
  reusable Bangkok evidence. The documented OTP control is 1.97 trips/person/day
  versus 3.712 in the legacy pilot audit; do not conceal that mismatch with one
  post-hoc multiplier. See
  [`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md).
- Compare spatial/temporal volumes at 1 km or coarser on held-out evidence.
- Add a preregistered multi-parameter design covering mobility, warning,
  compliance, preparation, capacity and flood impedance interactions.
- Publish parameter bounds, seeds, convergence, uncertainty intervals and
  sensitivity rankings. Until these pass, retain `demonstration` status.

## P1 — engineering and publication readiness

### BKK-039 — Validate building height locally

Split on 24 December 2026, after North cleared the Bangkok Metropolitan
Administration (BMA) building survey for use, including building-level values
in public outputs. The survey holds 2.03 million footprints with storey counts
and dates from about 2016–2017 by its landmark buildings. Throughout: never
infer occupancy, structural safety, refuge eligibility or capacity from height
alone.

#### BKK-039a — BMA storeys as height evidence on OSM footprints

- Register the survey as a `permitted` source: held under a recorded
  permission, not publicly downloadable, never passing the approved gate.
- Stage it by joining polygons to the attribute table on location and
  footprint area, reading no name, house-number or address field.
- Rank BMA storeys above OSM `building:levels` and below a tagged OSM height.
  A footprint takes the storey count of the BMA building under its interior
  point (North, 24 December 2026, on measurement of five rules).
- A run uses the source only when its configuration names it; the registry pins
  the source files by hash (polygons, their index and projection
  files, and the table). The city configuration names it (North, 24 December
  2026); the four pilot areas and the legacy pilot do not, so released bundles
  are unchanged. A city run now needs the reference staged first.
- Evidence: `data/curated/city/building_storeys_agreement.json`. Height
  evidence inside Bangkok rises from 8.1% to 72.5% of OSM footprints; BMA
  storeys are within one storey of OSM levels for 85.3% of 17,691 footprints
  carrying both, and read lower on tall buildings. A verification city run
  with the source on published and passed validation (8 of 8 checks); it is
  not an admitted city result.

#### BKK-039b — BMA footprints as the footprint source

- Decide whether BMA's 2.03 million footprints replace the 273,769 OSM
  footprints inside Bangkok, with OSM kept where BMA has none.
- This changes every building count and exposure figure and needs a rule for
  buildings newer than the survey, so it needs North's decision and a
  cross-harness review before any implementation.

#### BKK-039c — Open Buildings 2.5D height against the BMA reference

- Ingest the approved Open Buildings 2.5D layer as an estimated exposure
  attribute with immutable source identity.
- Compare its 2016 or 2017 layer, the years nearest the survey, with BMA
  storeys, and report coverage, bias and error by storey band and building use.
  Report bias in metres across 2.8–3.5 m per storey, since 3.0 m is an
  assumption.

### BKK-040 — Produce a new citywide result

- Start only after BKK-034, BKK-035, BKK-036A, BKK-036B, BKK-036C, BKK-037,
  BKK-038, BKK-039 and BKK-041 pass their gates.
- Stage all of Bangkok from one accepted boundary and source set, then produce
  immutable baseline and event runs with complete manifests.
- Pass saved-run replay, source-drift, denominator, spatial-coverage and paired
  comparison audits before publishing any city number.
- Keep the current state as **no current city result** until all criteria pass;
  never revive the superseded BBBike-era run.

### BKK-041 — Respect vehicle direction and access restrictions

- Preserve OSM `oneway`, directional and access restrictions in vehicle graphs;
  keep pedestrian semantics separate.
- Add regression fixtures for forward/reverse one-way travel, access exclusions,
  contraflow exceptions and parallel edges.
- Block publication of vehicle results when the graph contract is absent or
  inconsistent.

### BKK-042 — Resolve scale before rendering the stage rail

- Publish or derive an explicit `pilot`/`city` scale for every supported run.
- Do not default a scale-unknown run to the canonical pilot rail; show recorded
  stages only, or a clear unavailable state.
- Test pilot, city, missing-scale, stale response and error-state cases.

### BKK-043 — Repair future comparison figures

- Fix report generation so long footers fit, p95 values use the approved display
  precision and network counts are labelled `edges`, not `ways`.
- Add a rendering/content regression test for Sai Mai-sized labels and values.
- Apply the fix only to newly generated reports. Do not rewrite the frozen
  11 October release candidate or its checksums.

### BKK-044 — Implement the external release-ledger verifier

Decision required: approve or amend the version-1 schema and forbidden scratch
name list in
[`docs/EXTERNAL_LEDGER_VERIFIER_DESIGN.md`](docs/EXTERNAL_LEDGER_VERIFIER_DESIGN.md).

- After approval, implement the explicit release-root/ledger CLI tests-first.
- Reject malformed or duplicate-key JSON, unsafe/duplicate paths, symlink or
  junction escape, missing/extra/non-regular files and size/hash mismatch.
- Run manifest, saved-run replay and fixed-cohort pair checks against the
  supplied external root, never an implicit repository `runs/` directory.
- Emit deterministic machine-readable output and remain read-only. Verification
  must not publish, repair or scientifically promote a release.

### BKK-045 — Keep validation output valid for machines

- Remove the `[:4000]` truncation from `pipeline/run.py validate`, or provide a
  separately named human summary while stdout remains complete JSON.
- Add a regression payload longer than 4,000 characters and prove stdout parses
  and contains the final checks.
- Keep the saved `validation.json` authoritative and document the CLI contract.

### BKK-046 — Reconcile status documentation

- Update the remaining-concerns table to close the completed BKK-024 replacement
  release, BKK-018 diagnostics and completed portion of BKK-019.
- Replace stale 10 October test/run directions and obsolete README limitations
  without rewriting dated historical records.
- Retain the real open scale-unknown rail, city-science and calibration concerns;
  link to this live list instead of duplicating a second backlog.

### BKK-047 — Expose the admitted pilot release in the app

- Begin only after the repository verifier passes against the exact admitted
  candidate.
- Register the four pilot pairs without copying generated data into Git and show
  their demonstration status, denominators and limitations in the UI.
- Refuse partial, altered or unverifiable releases and keep superseded city
  results unavailable.

### BKK-055 — Add the flood, trips-cut-off and flood-observation views

Designed with North on 20 October 2026 in
[`docs/SITE_FLOOD_VIEWS_DESIGN.md`](docs/SITE_FLOOD_VIEWS_DESIGN.md). Past and
what-if floods only; no live view. North decided that the site may show the
MitrEarth/GISTDA mapped footprints (BKK-053 D8 still governs journal figures)
and that the views use new demonstration runs, labelled as separate from the
11 October release.

- Eleven ordered tasks, BKK-055a to BKK-055k, one PR each, tests first
  (design note §7). BKK-055a is the design note and this entry.
- The flood: how big, how deep and can people move, for what-if floods in the
  four pilots; past years show depth as Unknown and movement as Not yet.
- Trips cut off: everyday trips inside the district, classed unaffected,
  detour or no route, plus whether people can still reach an open road exit.
  Never called commutes; never drawn as individual trajectories.
- Flood observations: what the project holds, and replay of mapped past floods
  through roads and trips. Replay closes roads directly and never becomes a
  depth surface; 2011 is replayed only inside the pilot AOIs (BKK-053 D1).
- Replay of 2010 and 2011 waits on PR #94. Nothing here edits the admitted
  release or cites a city result before BKK-040.

### BKK-056 — Score flood surfaces against timed point observations

Found on 23 October 2026 while assessing an external Bangkok forecast
(github.com/Sompote/bangkok-flood-forecast, commit `45997f8`). Its README
reports AUC 0.56–0.58 against citizen flood reports over the 2026 season. Our
own check of its one shipped replay (`app/data_demo`, issued 26 September 2026
09:00, highest probability over leads 1–6) gave AUC 0.49 for the cells holding
reports, below 12 h rain alone (0.67) and building density (0.60). A skill
score without baselines hides that. This task builds the check for our own
surfaces: BKK-053 (oec-v1) scores surfaces against mapped extent; this scores
them against timed points (road-sensor depths, flood reports). It is not
calibration and not the held-out validation of BKK-036C, which may use it.
Nothing here edits the admitted release or cites a city result before
BKK-040.

**Decided, 10 November 2026 (BKK-056a).** North chose D1–D6; the protocol is
[`docs/POINT_SKILL_PROTOCOL.md`](docs/POINT_SKILL_PROTOCOL.md) (`psk-v1`).
D1: 100 m blocks, published at 1 km. D2: wet at ≥ 0.15 m; a sensor block is
dry only if at least 90% of scheduled readings arrived and all were below
0.15 m; report controls come from blocks with building cover above zero. D3:
the full ladder, with building cover as the exposure proxy. D4: oec-v1's
correlogram rule and fallback. D5: report differences and intervals with no
claim rule, so the record has no verdict field. D6: as written below. North
also confirmed the note's five ASSUMPTION readings in review of PR #105. The
options listed below are kept as the record of what was offered.

- Three PRs. **BKK-056a** (DECISION, done): a protocol note `psk-v1` recording
  North's choices D1–D6. **BKK-056b** (IN REVIEW): the harness, tested
  on synthetic fixtures only, in four stacked PRs from #106: grid statistics,
  labels and building cover, block scores and rungs, then the ladder and
  record. North decided its open points on 10 November 2026 (note s5). **BKK-056c** (EXTERNAL): the first
  locked real run, once the Data steward admits a timed point-observation
  source (BKK-036B covers forcing and extent, not sensors or reports) and
  North decides privacy and consent for any citizen-report source.
- D1 unit (recommended option first): 100 m blocks in EPSG:32647 as in
  oec-v1, published only at 1 km; or the 1 km grid; or the scored surface's
  native grid.
- D2 labels: a sensor block is wet at a window maximum ≥ 0.15 m (oec-v1's
  `SECONDARY_DEPTH_M`, equal to the API's flood-area threshold; or 0.10 m)
  and dry only when its sensor reported below that at every scheduled reading
  in the window (or a minimum reporting share); a gap never makes a block
  dry. Reports are presence-only: a block without one is a `not_reported`
  control, never `observed_dry`, drawn from blocks with exposure above zero
  (or every in-domain block).
- D3 ladder: AUC with the toroidal null as chance, as in oec-v1; an exposure
  or reporting proxy, mandatory for presence-only labels (North picks
  building cover or people present); distance to mapped channel; rain-only
  and persistence when their inputs exist. Alternative: the exposure rung
  only. No DSM elevation rung until BKK-036A admits a bare-earth surface
  ([`docs/CITY_SCALE_LIMITATIONS.md`](docs/CITY_SCALE_LIMITATIONS.md)).
- D4 bootstrap block length: oec-v1's correlogram rule with its
  not-estimable fallback (no interval, no D5 verdict); or a fixed length.
  The rule is untested on sparse sensor labels.
- D5 claim: "adds skill over rung k" only when the lower bound of the paired
  block-bootstrap 95% interval of AUC(candidate) − AUC(rung k) is above 0;
  or report differences with no claim rule.
- D6 time: timed surfaces against observations in [t, t + lead]. Declared
  scenarios have no calendar date: their peak rank is scored against every
  observation in the event window, as spatial plausibility in the manner of
  BKK-053. A pilot scenario is a distance-to-water decay (`flood.py`), so its
  rank equals the channel rung's and that comparison shows no difference by
  construction; the record states this rather than reporting it as a finding.
- 056b: a `psk-v1` record locks cases, rungs, windows, seeds and block
  lengths before any score; evaluation refuses an unlocked case.
- 056b: reuse oec-v1's `auc` unchanged (negate scores: it ranks the lower
  value as wetter), tested equal to it on shared ranks. The null, bootstrap,
  correlogram and TOC are new code, because oec-v1's are bound to its two
  rows and 100 m blocks; on oec-v1's fixtures they reproduce oec-v1's
  results. oec-v1's code, `PROTOCOL` and tests stay untouched and pass.
- 056b: unknown is never dry and presence-only data never yield
  `observed_dry`. Below oec-v1's minimum of 30 positives or 30 negatives a
  case is `undefined_*` with null metrics, never 0 or 0.5.
- 056b: per rung and candidate, the AUC, TOC (in the score's units),
  toroidal-null p, block-bootstrap interval and paired difference interval,
  with no verdict field (D5). A rung without its input is null with a
  reason, never dropped. Under the not-estimable fallback both intervals are
  null; a case with no computable correlogram lag is locked as undefined, as
  in oec-v1.
- 056b: no observation reaches `build_depth_surface` or `build_flood_slices`
  (regression test); fixed seeds give a byte-identical JSON record.
- 056b: a planted reporting-bias fixture with fixed seeds: reports follow
  building cover and the candidate is building cover plus noise, so it beats
  chance (toroidal-null p < 0.05), yet the lower bound of its defined paired
  difference interval against the exposure rung is not above 0 (a test
  assertion only; the record carries no verdict).
- 056b (D2b): with readings all below 0.15 m, a sensor block with 89% of
  scheduled readings is `unknown` and one with 90% is `observed_dry`; fewer
  than 90% with a maximum ≥ 0.15 m is `observed_wet`; a gap never makes a
  block dry.
- 056c: the admitted source carries licence, checksums, gap audit, timezone
  and units; reports are aggregated to blocks at ingest with no text, photos
  or report ids; the locked record is committed before any score and names
  and excludes the dates, areas and observations reserved for held-out
  validation under BKK-036B/C (as oec-v1 reserves 2011 outside the pilots).
- 056c: it scores the pilot scenario surfaces and, from a new demonstration
  city run that is not cited as a current city result, the drainage
  screening index against the full ladder; outputs stay outside Git; results
  are reported as plausibility with intervals and nulls, never as
  calibration or operational validity.
- The BMA road-sensor feed lists about 262 sensors citywide, so most pilot
  cases may be `undefined`. That is the correct result, not a failure.

## P2 — parked maintenance and paper handoff

### BKK-048 — Profile frontend performance before changing it

- Measure viewport count repetition, visibility-toggle refetches and anchor-loop
  cost on representative pilot and city fixtures.
- Open targeted tasks only for reproduced bottlenecks; preserve pagination,
  completeness warnings and scientific semantics.

### BKK-049 — Harden named-pilot identity edge cases

- Add platform-aware absolute, nested, dot-segment and backslash traversal
  rejection cases.
- Add wrong-AOI network, building and population version-label negatives.
- Tighten the parked error-message assertion and rename the misleading test
  helper without changing production behaviour.

### BKK-057 — Use the transit and zone files the project holds

North's decisions, 24 December 2026: the GTFS feeds, OTP's traffic zones and
2017 zone table, and MRTA's station ridership are registered as `permitted`,
and values derived from them may be published. Transit exposure is built first.
The model has no transit mode and none of this adds one.

#### BKK-057a — Transit exposed to observed flooding

- Stage the Namtang GTFS feed (bus, metro, light rail, rail, ferry) as stops
  and route shapes, pinned by hash and read without extracting the zip.
- Report which stops and route pieces stood in observed water: the JRC yearly
  satellite water citywide for 2010, 2011, 2012 and 2020, and the mapped flood
  extents for 2006, 2010 and 2011 inside the four pilot areas only. The 2011
  mapped extent outside the pilots stays held out (BKK-053 D1).
- Report ferry piers on their own row, and water present in every year
  (bridges, canal crossings) apart from water present in some years only.
- Route length in water is summed from samples 25 m apart along each shape.
- Evidence: `data/curated/city/transit_flood_exposure.json`; method and limits
  in [`docs/TRANSIT_EXPOSURE.md`](docs/TRANSIT_EXPOSURE.md). It is location in
  observed water, not a model of service disruption.

#### BKK-057b — Show transit exposure on the site map

- Serve the per-stop and per-segment tables BKK-057a writes and draw them on
  the observed-and-assets screen, with the same caveats on screen.

#### BKK-057c — OTP traffic zones as a reporting geography

- Stage OTP's eBUM traffic zones (727 in Bangkok, across all 50 districts) and
  the 2017 zone table of population, households, income and study places.
- Decide with North whether the zone population is a second control for
  BKK-034 or a reporting layer only.

#### BKK-057d — MRT station ridership as time-of-day evidence

- MRT Blue Line hourly entries and exits by station, for months in 2019, 2020
  and 2024. Parked: the model cannot produce a comparable number until it has
  a rail mode.

### BKK-050 — Complete manuscript metadata and data attribution

- Preserve the confirmed author order: Watcharapong Wongkaew, Pongsun
  Bunditsakulchai, Fuko Nakai and Yoshihide Sekimoto.
- Supply verified affiliations, corresponding-author email and any journal-
  required ORCIDs. Funding and competing interests remain `None` unless an
  author corrects them.
- Retain the agreed privacy/ethics and CRediT declarations; obtain co-author
  approval rather than inferring roles or institutional determinations.
- Add a manuscript-specific ODbL attribution/produced-work statement consistent
  with the actual OSM-derived artefacts and the target journal's data policy.

### BKK-016a — Run the four-area one-at-a-time sensitivity ensemble

In progress since 20 October 2026 as PR #79, kept as one pull request by North's
decision. Size concern: about 1,200 changed lines against the ~300-line
guideline. This is the one-at-a-time part of the MEDIUM BKK-016 item in
[`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md).

- Record a case table of approved levels: each case moves one factor (flood
  severity, compliance, warning reach or mean preparation delay) away from the
  baseline.
- Run every case with predrawn departure draws (`predraw-v1`).
- Publish the ensemble report only after the saved-run replay audit passes for
  every case.
- Run the four admitted pilots from merged `main`; outputs stay outside Git.
- This is not calibration and not an interaction study; both remain BKK-038.
  Report the results as scenario sensitivity for the named areas only.

### BKK-051 — Prepare the paper submission package

- Scope decided 20 October 2026 (North): a bounded methods/demonstration paper
  built on BKK-016a, BKK-052 and BKK-053. State in the manuscript that the
  citywide P0 gates (BKK-034 to BKK-040) are future work.
- Rebuild and inspect the final PDF, verify citations and claims, and prepare the
  journal-specific source, figures, supplement, data/code availability statement
  and cover letter.
- Point to the durable release identifier and exact code/release boundary; do
  not imply citywide, calibrated or operational validity.

### BKK-052 — Write the related work and novelty defence

In progress since 20 October 2026. Needs no repository code.

- Drafts go to `Research/flood-landuse/papers/bkkflow/drafts/` under the
  Dropbox root, outside this repository.
- Close it under the workspace documents rule: claims traced, citations
  verified, novelty checked against prior art, fresh-context review.

### BKK-053 — Check modelled flood extent against observed extent

In progress since 20 October 2026. A design note is being drafted at
`Research/flood-landuse/papers/bkkflow/analysis/observed-extent-check-design.md`
under the Dropbox root.

- Decision required: North picks the comparison metric from the design note.
  The implementation task is opened only after that choice.
- Extent-only plausibility check. Observed extent never feeds the depth surface
  and never tunes the flood model.
- It is not held-out hydraulic validation, which remains BKK-036B and BKK-036C.

### BKK-054 — Fix the GSW water-share denominator

Found on 20 October 2026: about 99% of the BMA's yearly GSW code-0 pixels lie
outside the JRC Maximum Water Extent, so they were never detected as water.
Every "share of classified" divided by code ≠ 0 and overstated water 5.7–6.0×;
water km² were unaffected. BKK-054a (PR #85) registered the extent tile. For
BKK-054b, North chose recoding with the extent: share = water ÷ (AOI − unknown).

- A failing regression test lands first: code 0 outside the max extent stays in
  the denominator, and water km² are unchanged.
- One decoder serves `measure_year` and `build_observed_cells`. `aoi_area_km2`
  is renamed `classified_km2` through the city run, report, API and site.
- Without the extent tile the share is null with a reason, never water ÷
  classified.
- README and `docs/IMPLEMENTATION_STATUS.md` figures come from a fresh BMA city
  run, not hand edits. Nothing under `bkkflow-release-archives/` is touched.
- Paper owner, outside this repository: `bkkflow-paper.tex:267,274` and
  `CLAIMS.md:49` need rewording.

## Invariants for every next pass

- Never edit, regenerate or silently replace the admitted 11 October release.
- Never cite a current city result until BKK-040 passes.
- Never convert missing data to zero or a scenario assumption to an observation.
- Never place downloaded data, run outputs, archives or manuscripts in this
  source repository.
- Record exact commands, test results, run identifiers and unresolved concerns
  in each pull request and handoff.

**DONE_WITH_CONCERNS** — the merged release is closed; every known unfinished
item is either actionable, in progress, decision-gated, externally gated or
explicitly parked above.
