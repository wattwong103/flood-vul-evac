"""Build province population margins by age band from the WorldPop age rasters.

The margins re-weight the travel-survey samples (see bkkflow/survey_weights.py).
They come from an approved open source, so unlike the survey targets they may
be committed:

    python pipeline/build_population_margins.py \\
        --raster-dir data/staged/population/agesex --pbf data/staged/osm/thailand-261009.osm.pbf

The staged rasters give each age band for both sexes together, so the margins
are by province and age band, with sex recorded as "all". They are modelled
2026 population, not registered population.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bkkflow import survey_weights  # noqa: E402
from bkkflow.sources import population_age  # noqa: E402
from bkkflow.sources.registry import load_registry  # noqa: E402
from bkkflow.util import CURATED_DIR, STAGED_DIR, ensure_dir, utc_now_iso, write_json  # noqa: E402

#: The provinces both travel surveys cover: Bangkok, Samut Prakan, Nonthaburi,
#: Pathum Thani, Phra Nakhon Si Ayutthaya, Chachoengsao, Nakhon Pathom, Samut Sakhon.
SURVEY_PROVINCES = (10, 11, 12, 13, 14, 24, 73, 74)
OSM_SOURCE_ID = "geofabrik-thailand-osm-20261009"
OUTPUT_NAME = "province_age_margins.csv"


def build(*, raster_dir: Path, pbf: Path, out: Path, provinces: tuple[int, ...] = SURVEY_PROVINCES) -> dict[str, Any]:
    registry = load_registry()
    registry.require_approved([population_age.SOURCE_ID, OSM_SOURCE_ID])
    boundaries = population_age.read_osm_provinces(pbf, provinces)
    totals = population_age.province_band_totals(raster_dir, boundaries)
    margins = survey_weights.margins_from_age_band_totals(totals).sort_values(["province_code", "age_band"])
    ensure_dir(out.parent)
    margins.to_csv(out, index=False, lineterminator="\n")
    under_five = totals[totals["band_code"].isin(["00", "01"])]["population"].sum()
    provenance = {
        "built_at": utc_now_iso(),
        "population_source": {
            "source_id": population_age.SOURCE_ID,
            "doi": population_age.DOI,
            "licence": population_age.LICENCE,
            "year": 2026,
            "rasters": len(population_age.BAND_CODES),
            "method": "sum of every raster cell whose centre lies inside the province boundary",
        },
        "boundary_source": {"source_id": OSM_SOURCE_ID, "administrative_level": 4, "file": pbf.name},
        "provinces": {int(row.province_code): row.name for row in boundaries.itertuples()},
        "age_bands": survey_weights.WORLDPOP_BANDS,
        "population_in_frame": float(margins["population"].sum()),
        "population_under_five_outside_frame": float(under_five),
        "meaning": "modelled 2026 population by age band, both sexes together; not registered population",
    }
    write_json(out.with_suffix(".provenance.json"), provenance)
    return provenance


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raster-dir", type=Path, default=STAGED_DIR / "population" / "agesex")
    parser.add_argument("--pbf", type=Path, default=STAGED_DIR / "osm" / "thailand-261009.osm.pbf")
    parser.add_argument("--out", type=Path, default=CURATED_DIR / "population" / OUTPUT_NAME)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    provenance = build(raster_dir=args.raster_dir, pbf=args.pbf, out=args.out)
    print(json.dumps(provenance, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
