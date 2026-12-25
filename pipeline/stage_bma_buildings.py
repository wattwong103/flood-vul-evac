"""Stage the BMA building footprints and storeys from files the project holds.

The source is not publicly downloadable, so there is nothing to fetch: point
this at the polygon shapefile and the attribute table. The joined reference and
its provenance are written under data/staged, which Git ignores.

    python pipeline/stage_bma_buildings.py --polygons <file.shp> --table <file.csv>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bkkflow.sources import bma_buildings  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--polygons", type=Path, required=True, help="Building polygon shapefile (.shp)")
    parser.add_argument("--table", type=Path, required=True, help="Building attribute table (.csv)")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=bma_buildings.STAGED_PATH,
        help="Ignored staging directory (default: %(default)s)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        provenance = bma_buildings.stage(
            polygons_path=args.polygons, table_path=args.table, out_dir=args.out_dir
        )
    except Exception as error:  # concise CLI boundary; the cause goes to stderr
        print(f"staging failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(provenance, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
