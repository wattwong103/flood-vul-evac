"""Report what the BMA storey reference adds to the city building table.

Builds the city building table twice from the cached OSM footprints, without
and with the staged BMA storey reference, and writes height coverage for both
and the agreement between BMA storeys and OSM levels:

    data/curated/city/building_storeys_agreement.json

It is a standalone build: it reads the cached city footprints and the staged
reference and does not run or change the city pipeline. Both storey counts are
evidence; the agreement reports consistency, not the accuracy of either.

Usage::

    python pipeline/build_storey_agreement.py
    python pipeline/build_storey_agreement.py --curated-dir <dir> --staged-dir <dir>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import geopandas as gpd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bkkflow import buildings as buildings_module  # noqa: E402
from bkkflow.sources import bma_buildings  # noqa: E402
from bkkflow.sources.registry import SourceRegistry  # noqa: E402
from bkkflow.util import CURATED_DIR, read_json, utc_now_iso, write_json  # noqa: E402

OUTPUT_NAME = "building_storeys_agreement.json"


def build(
    *,
    curated_dir: str | Path = CURATED_DIR,
    staged_dir: str | Path | None = None,
    aoi_id: str = "bangkok-bma",
    analysis_crs: str = "EPSG:32647",
    registry: SourceRegistry | None = None,
) -> dict[str, Any]:
    """Return the coverage and agreement report; write nothing."""
    curated_dir = Path(curated_dir)
    footprints = gpd.read_parquet(curated_dir / "city" / "buildings.parquet")
    aoi_frame = gpd.read_parquet(curated_dir / "aoi" / f"{aoi_id}.parquet")
    city = read_json(curated_dir / "city" / "provenance.json")
    reference, version = bma_buildings.reference_for_run(
        bma_buildings.SOURCE_ID, registry=registry, staged_dir=staged_dir
    )

    def table(storey_reference: gpd.GeoDataFrame | None) -> gpd.GeoDataFrame:
        return buildings_module.build_building_table(
            footprints, aoi_frame=aoi_frame, analysis_crs=analysis_crs,
            building_version="storey-agreement", storey_reference=storey_reference,
        )

    with_reference = table(reference)
    over_several = int((with_reference["bma_buildings_inside"] > 1).sum())
    mixed = int(
        (
            (with_reference["bma_buildings_inside"] > 1)
            # "<" is False when either side is unknown; "!=" would count two unknowns as differing.
            & (with_reference["bma_storeys_min"] < with_reference["bma_storeys_max"])
        ).sum()
    )
    return {
        "built_at": utc_now_iso(),
        "aoi_id": aoi_id,
        "analysis_crs": analysis_crs,
        "footprint_source": {"source_id": city.get("source_id"), "content_sha256": city.get("content_sha256")},
        "storey_source": version,
        "matching_rule": "reference building under the footprint's interior point",
        "height_coverage_without_reference": buildings_module.height_coverage(table(None)),
        "height_coverage_with_reference": buildings_module.height_coverage(with_reference),
        "footprints_over_several_reference_buildings": over_several,
        "of_those_with_differing_storeys": mixed,
        "agreement_with_osm_levels": buildings_module.storey_agreement(with_reference),
        "reading": (
            "Difference is BMA storeys minus OSM levels. OSM levels are volunteered, so this is "
            "consistency between two sources, not the accuracy of either."
        ),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--curated-dir", type=Path, default=CURATED_DIR,
                        help="curated data holding city/buildings.parquet and aoi/ (default: %(default)s)")
    parser.add_argument("--staged-dir", type=Path, default=None,
                        help="staged BMA reference (default: the project staging directory)")
    parser.add_argument("--out", type=Path, default=None,
                        help=f"output file (default: <curated-dir>/city/{OUTPUT_NAME})")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = build(curated_dir=args.curated_dir, staged_dir=args.staged_dir)
    out = args.out or args.curated_dir / "city" / OUTPUT_NAME
    write_json(out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
