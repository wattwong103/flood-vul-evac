"""Stage the Bangkok GTFS transit feed the project holds.

The feed is not publicly downloadable, so there is nothing to fetch: point this
at the zip. Stops, route shapes and their provenance are written under
data/staged, which Git ignores.

    python pipeline/stage_transit_gtfs.py --feed <feed.zip>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bkkflow.sources import transit_gtfs  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--feed", type=Path, required=True, help="GTFS feed (.zip)")
    parser.add_argument("--out-dir", type=Path, default=transit_gtfs.STAGED_PATH,
                        help="ignored staging directory (default: %(default)s)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        provenance = transit_gtfs.stage(feed_path=args.feed, out_dir=args.out_dir)
    except Exception as error:  # concise CLI boundary; the cause goes to stderr
        print(f"staging failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(provenance, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
