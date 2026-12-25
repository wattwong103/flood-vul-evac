"""Build the transit flood-exposure report from the staged GTFS feed.

Tests every transit stop and route piece against observed flood water and
writes

    data/curated/city/transit_flood_exposure.json     the summary (tracked)
    data/curated/city/transit/stops.parquet           per-stop flags (not tracked)
    data/curated/city/transit/segments.parquet        per-piece flags (not tracked)

It is a standalone build: it reads the staged feed, the staged satellite tiles
and the curated mapped extents, and does not run or change the city pipeline.

The result is location in observed water, not a model of service disruption.
See bkkflow/transit_exposure.py and docs/TRANSIT_EXPOSURE.md.

    python pipeline/stage_transit_gtfs.py --feed <feed.zip>
    python pipeline/build_transit_exposure.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bkkflow import observed_evac, observed_extent, transit_exposure as te  # noqa: E402
from bkkflow.sources import gsw, mitrearth, transit_gtfs  # noqa: E402
from bkkflow.sources.registry import SourceRegistry, load_registry  # noqa: E402
from bkkflow.util import (  # noqa: E402
    CURATED_DIR, REPO_ROOT, ensure_dir, read_json, sha256_file, utc_now_iso, write_json,
)

STUDY_AREA = "bangkok-bma"
ANALYSIS_CRS = "EPSG:32647"
SUMMARY_NAME = "transit_flood_exposure.json"
#: The pilot areas are the ones the hold-out rule names (BKK-053 D1), not whatever configs exist.
PILOT_IDS = observed_extent.PILOT_AOIS
PILOT_CONFIG_DIR = REPO_ROOT / "config" / "pilots"
#: A stored pilot area may differ from the area its config records by this share, and no more.
PILOT_AREA_TOLERANCE = 0.02

CAVEATS = (
    "Location in observed or mapped water, not a model of service disruption or closure. No row here "
    "says that a line, a station or a service was flooded.",
    "The feed does not say whether a line is elevated, at grade or underground; all are counted alike. "
    "The BTS Skytrain (light_rail) is elevated and the MRT (metro) is underground or elevated: a wet "
    "figure for them is water at that map position, not water on the track.",
    "The network is that of the feed's 2019-2020 calendar; lines opened since are absent.",
    "Yearly satellite water includes rivers and canals. Ferry piers stand at water by design. Water "
    "present in every year (a bridge, a canal crossing, a misplaced point) is given apart, in the "
    "every_year figures; it is not flooding.",
    "The satellite record misses water as well as seeing it: an optical sensor does not see through "
    "cloud, trees or buildings, and a canal narrower than a 30 m pixel is often not classed as water. "
    "Even ferry shapes, which run on water, are only partly wet here. A pixel with no observation in a "
    "year counts as dry.",
    "The satellite record can also show water that was not flooding. See year_notes.",
    "A stop is tested by the 30 m pixel under it; 'wet or adjacent' widens that to the nine pixels "
    "around it, as a sensitivity.",
    "Route length is the summed length of the feed's shapes, not road length and not service: a street "
    "used by several shapes counts once per shape, and a shape counts once however many trips run on it.",
    "A stop served by two modes is counted under each.",
    "Mapped extents are drawn footprints of an event, dated only by year, not observations of each "
    "place. Zero in a pilot area means outside the drawn extent, not that the place did not flood.",
)
YEAR_NOTES = {
    "2011": (
        "The satellite record does not pick out the 2011 flood, the largest in the period: its figures "
        "for 2011 are close to those for 2010. Low figures for 2011 do not mean little was flooded."
    ),
    "2020": (
        "Unexplained, and not evidence of flooding. The 2020 classification puts far more water on "
        "transit lines than 2010-2012 does, while its water area across the city is about the same as "
        "in 2011 (see water_pixels_in_study_area), and no major Bangkok flood is recorded for 2020. A change "
        "of sensor, shadow and mixed pixels are possible causes; none has been checked against imagery."
    ),
}


def _satellite_inputs(years: tuple[int, ...]) -> dict[str, Any]:
    """The staged satellite tile behind each year, by its recorded hash."""
    from bkkflow.aoi import load_aoi

    bounds = tuple(float(value) for value in load_aoi(STUDY_AREA).geometry.union_all().bounds)
    records: dict[str, Any] = {}
    for year in years:
        path, metadata = gsw.staged_tile(year, bounds)
        records[str(year)] = {"file": path.name, "sha256": metadata["content_sha256"]}
    return records


def _pilot_areas(
    curated_dir: Path, config_dir: Path, pilot_ids: tuple[str, ...], study_area: Any
) -> tuple[gpd.GeoDataFrame, dict[str, Any]]:
    """The pilot areas, each checked against the area its config records.

    The pilot areas are the boundary of the held-out mapped extent, so a stored
    area that is not the configured one (stale, or far larger) is refused.
    """
    rows: list[dict[str, Any]] = []
    records: dict[str, Any] = {}
    for pilot in pilot_ids:
        path = curated_dir / "pilots" / pilot / "aoi.parquet"
        geometry = gpd.read_parquet(path).to_crs(ANALYSIS_CRS).geometry.union_all()
        area_km2 = float(geometry.area) / 1e6
        expected = float(read_json(config_dir / f"{pilot}.json")["aoi"]["area_km2"])
        if abs(area_km2 - expected) > PILOT_AREA_TOLERANCE * expected:
            raise ValueError(
                f"the stored area of {pilot} covers {area_km2:.2f} km2, but its config records {expected:.2f} km2"
            )
        if float(geometry.difference(study_area).area) > PILOT_AREA_TOLERANCE * float(geometry.area):
            raise ValueError(f"the stored area of {pilot} lies outside the study area")
        rows.append({"area_id": pilot, "geometry": geometry})
        records[pilot] = {"file": path.name, "sha256": sha256_file(path), "area_km2": round(area_km2, 4)}
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=ANALYSIS_CRS), records


def _mapped_extents(curated_dir: Path, study_area: Any) -> tuple[gpd.GeoDataFrame, dict[str, Any]]:
    """The mapped flood extents of the reported years, as the MitrEarth ingest stored them."""
    path = curated_dir / "city" / "mitrearth" / "flood_extent_gistda.parquet"
    frame = pd.read_parquet(path, columns=["year", "geometry_wkt"])
    years = pd.to_numeric(frame["year"], errors="coerce")
    frame = frame[years.isin(te.MAPPED_YEARS)]
    extents = gpd.GeoDataFrame(
        {"year": pd.to_numeric(frame["year"]).astype(int).to_numpy()},
        geometry=shapely.from_wkt(frame["geometry_wkt"].to_numpy()), crs=ANALYSIS_CRS,
    )
    te.require_years(extents, te.MAPPED_YEARS)
    # The layer stores coordinates without a CRS. If they were not in the analysis CRS they would
    # fall nowhere near the city, and every pilot would read as dry.
    if not shapely.box(*extents.total_bounds).intersects(shapely.box(*study_area.bounds)):
        raise ValueError("the mapped flood extents do not overlap the study area; they are not in the analysis CRS")
    record = {
        "file": path.name, "sha256": sha256_file(path), "source_id": mitrearth.SOURCE_ID,
        "years": sorted(int(year) for year in set(extents["year"])),
    }
    return extents, record


def build(
    *,
    staged_dir: str | Path | None = None,
    curated_dir: str | Path = CURATED_DIR,
    registry: SourceRegistry | None = None,
    pilot_ids: tuple[str, ...] = PILOT_IDS,
    pilot_config_dir: str | Path = PILOT_CONFIG_DIR,
) -> dict[str, Any]:
    """Compute the exposure, write the summary and the two tables, and return the summary."""
    curated_dir = Path(curated_dir)
    source = (registry or load_registry()).require_usable([transit_gtfs.SOURCE_ID])[0]
    stops, shapes, staged = transit_gtfs.load_staged(staged_dir)
    transit_gtfs.check_pin(source, staged["inputs"]["feed"])

    area_path = curated_dir / "aoi" / f"{STUDY_AREA}.parquet"
    area = gpd.read_parquet(area_path).to_crs(ANALYSIS_CRS).geometry.union_all()
    pilots, pilot_records = _pilot_areas(curated_dir, Path(pilot_config_dir), tuple(pilot_ids), area)
    extents, extent_record = _mapped_extents(curated_dir, area)

    segments = te.segment_shapes(shapes, analysis_crs=ANALYSIS_CRS)
    stops = te.flag_satellite_stops(stops, area=area, analysis_crs=ANALYSIS_CRS)
    segments = te.flag_satellite_segments(segments, area=area)
    # From here on only the part of each mapped extent inside a pilot area exists.
    clipped = te.clip_extents_to_areas(extents, pilots)
    stops = te.flag_mapped_stops(stops, clipped, pilots)
    segments = te.flag_mapped_segments(segments, clipped, pilots)

    in_area = stops["in_area"]
    feed = staged["feed"]
    report: dict[str, Any] = {
        "built_at": utc_now_iso(),
        "study_area": STUDY_AREA,
        "analysis_crs": ANALYSIS_CRS,
        "source": {
            "source_id": source.source_id,
            "status": source.status,
            "attribution": source.raw.get("attribution", ""),
            "feed_sha256": staged["inputs"]["feed"]["sha256"],
            "calendar": feed.get("calendar"),
        },
        "network": {
            "stops": int(len(stops)),
            "stops_inside_study_area": int(in_area.sum()),
            "stops_outside_study_area": int((~in_area).sum()),
            "shapes": int(len(shapes)),
            "shapes_left_out_as_broken": int(feed.get("shapes_left_out_as_broken", 0)),
            "trips_on_a_broken_shape": int(feed.get("trips_on_a_broken_shape", 0)),
            "trips_without_a_shape": int(feed.get("trips_without_a_shape", 0)),
            "piece_length_m": te.SEGMENT_LENGTH_M,
            "samples_per_piece": te.SEGMENT_SAMPLES,
        },
        "satellite_water": {
            "source_id": gsw.SOURCE_ID,
            "years": list(te.SATELLITE_YEARS),
            "water_pixels_in_study_area": {
                str(year): int(observed_evac.water_mask(year)[0].sum()) for year in te.SATELLITE_YEARS
            },
            "year_notes": dict(YEAR_NOTES),
            "by_mode": te.summarise_satellite(stops, segments),
        },
        "mapped_extents_in_pilots": {
            "source_id": extent_record["source_id"],
            "years": list(te.MAPPED_YEARS),
            "pilot_areas": list(pilot_ids),
            "held_out_rule": (
                "BKK-053 D1: mapped extents are cut to the pilot areas before any test. The 2011 extent "
                "outside the pilots is held out and is not used here."
            ),
            "by_area_and_mode": te.summarise_mapped(stops, segments),
        },
        "inputs": {
            "staged_tables": {name: staged["outputs"][name]["sha256"] for name in ("stops", "shapes")},
            "study_area": {"file": area_path.name, "sha256": sha256_file(area_path)},
            "pilot_areas": pilot_records,
            "satellite_tiles": _satellite_inputs(te.SATELLITE_YEARS),
            "mapped_extents": extent_record,
        },
        "caveats": list(CAVEATS),
    }
    target = ensure_dir(curated_dir / "city" / "transit")
    stops.to_parquet(target / "stops.parquet", index=False)
    segments.to_parquet(target / "segments.parquet", index=False)
    write_json(curated_dir / "city" / SUMMARY_NAME, report)
    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--staged-dir", type=Path, default=None,
                        help="staged transit feed (default: the project staging directory)")
    parser.add_argument("--curated-dir", type=Path, default=CURATED_DIR,
                        help="curated data holding aoi/, pilots/ and city/mitrearth/ (default: %(default)s)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = build(staged_dir=args.staged_dir, curated_dir=args.curated_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
