"""Build the transit flood-exposure report from the staged GTFS feed.

Tests every transit stop and route segment against observed flood water and
writes

    data/curated/city/transit_flood_exposure.json     the summary (tracked)
    data/curated/city/transit/stops.parquet           per-stop flags (not tracked)
    data/curated/city/transit/segments.parquet        per-segment flags (not tracked)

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

from bkkflow import transit_exposure as te  # noqa: E402
from bkkflow.sources import gsw, mitrearth, transit_gtfs  # noqa: E402
from bkkflow.sources.registry import SourceRegistry, load_registry  # noqa: E402
from bkkflow.util import CURATED_DIR, REPO_ROOT, ensure_dir, sha256_file, utc_now_iso, write_json  # noqa: E402

STUDY_AREA = "bangkok-bma"
ANALYSIS_CRS = "EPSG:32647"
SUMMARY_NAME = "transit_flood_exposure.json"
CAVEATS = (
    "Location in observed or mapped water, not a model of service disruption or closure.",
    "The feed does not say whether a line is elevated, at grade or underground; all are counted alike.",
    "The network is that of the feed's 2019-2020 calendar; lines opened since are absent.",
    "Yearly satellite water includes rivers and canals. Ferry piers stand at water by design, and a "
    "stop wet in every year is permanent water or a misplaced point, not flooding.",
    "A stop is tested by the 30 m pixel under it; 'wet or adjacent' widens that to the nine pixels around it.",
    "Route length is the length of the feed's service shapes, so a street used by several routes counts once per shape.",
    "A stop served by two modes is counted under each.",
)


def pilot_ids_from_config() -> tuple[str, ...]:
    return tuple(sorted(path.stem for path in (REPO_ROOT / "config" / "pilots").glob("*.json")))


def _satellite_inputs(years: tuple[int, ...]) -> dict[str, Any]:
    """The staged satellite tile behind each year, by its recorded hash."""
    from bkkflow.aoi import load_aoi

    bounds = tuple(float(value) for value in load_aoi(STUDY_AREA).geometry.union_all().bounds)
    records: dict[str, Any] = {}
    for year in years:
        path, metadata = gsw.staged_tile(year, bounds)
        records[str(year)] = {"file": path.name, "sha256": metadata["content_sha256"]}
    return records


def _mapped_extents(curated_dir: Path) -> tuple[gpd.GeoDataFrame, dict[str, Any]]:
    """The mapped flood extents of the reported years, as the MitrEarth ingest stored them."""
    path = curated_dir / "city" / "mitrearth" / "flood_extent_gistda.parquet"
    frame = pd.read_parquet(path, columns=["year", "geometry_wkt"])
    years = pd.to_numeric(frame["year"], errors="coerce")
    frame = frame[years.isin(te.MAPPED_YEARS)]
    extents = gpd.GeoDataFrame(
        {"year": pd.to_numeric(frame["year"]).astype(int).to_numpy()},
        geometry=shapely.from_wkt(frame["geometry_wkt"].to_numpy()), crs=ANALYSIS_CRS,
    )
    return extents, {"file": path.name, "sha256": sha256_file(path), "source_id": mitrearth.SOURCE_ID}


def build(
    *,
    staged_dir: str | Path | None = None,
    curated_dir: str | Path = CURATED_DIR,
    registry: SourceRegistry | None = None,
    pilot_ids: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Compute the exposure, write the summary and the two tables, and return the summary."""
    curated_dir = Path(curated_dir)
    source = (registry or load_registry()).require_usable([transit_gtfs.SOURCE_ID])[0]
    stops, shapes, staged = transit_gtfs.load_staged(staged_dir)
    transit_gtfs._check_pin(source, staged["inputs"]["feed"])

    area = gpd.read_parquet(curated_dir / "aoi" / f"{STUDY_AREA}.parquet").to_crs(ANALYSIS_CRS).geometry.union_all()
    segments = te.segment_shapes(shapes, analysis_crs=ANALYSIS_CRS)
    stops = te.flag_satellite_stops(stops, area=area, analysis_crs=ANALYSIS_CRS)
    segments = te.flag_satellite_segments(segments, area=area)

    pilot_ids = pilot_ids_from_config() if pilot_ids is None else pilot_ids
    pilots = pd.concat(
        [
            gpd.read_parquet(curated_dir / "pilots" / pilot / "aoi.parquet").to_crs(ANALYSIS_CRS)[["geometry"]]
            .assign(area_id=pilot)
            for pilot in pilot_ids
        ],
        ignore_index=True,
    )
    pilots = gpd.GeoDataFrame(pilots, geometry="geometry", crs=ANALYSIS_CRS)
    extents, extent_record = _mapped_extents(curated_dir)
    # From here on only the part of each mapped extent inside a pilot area exists.
    clipped = te.clip_extents_to_areas(extents, pilots)
    stops = te.flag_mapped_stops(stops, clipped, pilots)
    segments = te.flag_mapped_segments(segments, clipped, pilots)

    in_area = stops["in_area"]
    report: dict[str, Any] = {
        "built_at": utc_now_iso(),
        "study_area": STUDY_AREA,
        "analysis_crs": ANALYSIS_CRS,
        "source": {
            "source_id": source.source_id,
            "status": source.status,
            "attribution": source.raw.get("attribution", ""),
            "feed_sha256": staged["inputs"]["feed"]["sha256"],
            "calendar": staged["feed"].get("calendar"),
        },
        "network": {
            "stops": int(len(stops)),
            "stops_inside_study_area": int(in_area.sum()),
            "stops_outside_study_area": int((~in_area).sum()),
            "shapes": int(len(shapes)),
            "segment_length_m": te.SEGMENT_LENGTH_M,
            "segment_samples": te.SEGMENT_SAMPLES,
        },
        "satellite_water": {
            "source_id": gsw.SOURCE_ID,
            "years": list(te.SATELLITE_YEARS),
            "by_mode": te.summarise_satellite(stops, segments),
            "stops_wet_in_every_year_by_mode": te.always_wet_by_mode(stops),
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
        "inputs": {"satellite_tiles": _satellite_inputs(te.SATELLITE_YEARS), "mapped_extents": extent_record},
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
