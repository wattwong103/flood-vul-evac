"""Build the private mobility-targets table from the OTP household travel surveys.

The surveys are person-level data with no reuse terms on file, so the table
this writes stays out of git until those terms are confirmed. The builder
refuses an output directory inside any git work tree, prints no target value,
and writes no copy of the survey rows.

    python pipeline/build_mobility_targets.py \\
        --btds-2021 <workbook.xlsx> --hts-2017 <workbook.xlsx> \\
        --population data/curated/population/province_age_margins.csv \\
        --out-dir <a directory outside any git repository>

Every target appears as the raw sample gives it and, when population margins
are given, re-weighted to them. A cell with fewer people than the project's
minimum reported count shows neither its value nor its count.

See docs/MOBILITY_TARGETS.md for what each target means.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bkkflow import mobility_targets, survey_weights  # noqa: E402
from bkkflow.code_identity import capture_code_identity  # noqa: E402
from bkkflow.sources import travel_survey  # noqa: E402
from bkkflow.sources.registry import REJECTED, load_registry  # noqa: E402
from bkkflow.util import ensure_dir, sha256_file, utc_now_iso, write_json  # noqa: E402

SOURCE_IDS = {travel_survey.BTDS_2021: "otp-btds-2021", travel_survey.HTS_2017: "otp-hts-2017"}
READERS = {travel_survey.BTDS_2021: travel_survey.read_btds_2021, travel_survey.HTS_2017: travel_survey.read_hts_2017}
#: What a reader of the table must know about each survey before using a number from it.
SURVEY_NOTES = {
    travel_survey.BTDS_2021: (
        "Collected November 2021 to April 2022, during the COVID-19 pandemic. Only trips longer "
        "than 500 m were recorded. Ages 5 and over."
    ),
    travel_survey.HTS_2017: (
        "The respondent's last working day, 2017. Ages 4 to 80. Mode codes and the sex coding "
        "are read from the blank questionnaire and are assumptions until OTP's code list is seen."
    ),
}
NO_MARGINS = "not computed: no population margins were given"
TABLE_NAME = "mobility_targets"


def inside_git_work_tree(path: Path) -> bool:
    """Whether ``path``, or its nearest existing parent, lies in a git work tree."""
    probe = path.resolve()
    while not probe.exists():
        probe = probe.parent
    result = subprocess.run(
        ["git", "-C", str(probe), "rev-parse", "--is-inside-work-tree"],
        capture_output=True, text=True, check=False,
    )
    return result.returncode == 0 and result.stdout.strip() == "true"


def build(
    *,
    btds_2021: str | Path | None,
    hts_2017: str | Path | None,
    population: str | Path | None,
    out_dir: str | Path,
    minimum_count: int | None = None,
    minimum_cell: int = 20,
) -> dict[str, Any]:
    """Compute the targets, write the table and its provenance, and return the provenance."""
    paths = {travel_survey.BTDS_2021: btds_2021, travel_survey.HTS_2017: hts_2017}
    paths = {survey: Path(path) for survey, path in paths.items() if path is not None}
    if not paths:
        raise ValueError("give at least one survey workbook")
    out_dir = Path(out_dir)
    if inside_git_work_tree(out_dir):
        raise ValueError(
            f"{out_dir.name}: the output directory is inside a git work tree. The targets table is "
            "private until the surveys' terms are confirmed; choose a directory outside any repository."
        )
    registry = load_registry()
    for survey in paths:
        if registry.get(SOURCE_IDS[survey]).status == REJECTED:
            raise ValueError(f"{SOURCE_IDS[survey]} is rejected in the source registry")
    minimum_count = mobility_targets.minimum_reported_count() if minimum_count is None else minimum_count
    margins = pd.read_csv(population) if population is not None else None

    tables: list[pd.DataFrame] = []
    readers: dict[str, Any] = {}
    weighting: dict[str, Any] | str = {} if margins is not None else NO_MARGINS
    inputs: dict[str, Any] = {}
    for survey, path in paths.items():
        source = registry.get(SOURCE_IDS[survey])
        inputs[survey] = {
            "file": path.name, "sha256": sha256_file(path),
            "source_id": source.source_id, "registry_status": source.status,
        }
        data = READERS[survey](path)
        readers[survey] = {**data.report, "note": SURVEY_NOTES[survey]}
        tables.append(mobility_targets.build_targets(data.persons, data.trips, minimum_count=minimum_count))
        if margins is not None:
            weights, report = survey_weights.post_stratify(data.persons, margins, minimum_cell=minimum_cell)
            weighting[survey] = report  # type: ignore[index]
            tables.append(
                mobility_targets.build_targets(
                    data.persons, data.trips, weights=weights, weighting="post_stratified",
                    minimum_count=minimum_count,
                )
            )
    if population is not None:
        inputs["population"] = {"file": Path(population).name, "sha256": sha256_file(population)}

    table = pd.concat(tables, ignore_index=True)
    target = ensure_dir(out_dir)
    table.to_csv(target / f"{TABLE_NAME}.csv", index=False)
    write_json(
        target / f"{TABLE_NAME}.json",
        {"rows": int(len(table)), "targets": json.loads(table.to_json(orient="records"))},
    )
    identity = capture_code_identity()
    provenance: dict[str, Any] = {
        "built_at": utc_now_iso(),
        "status": "private: not for publication until the surveys' reuse terms are confirmed",
        "code_identity": {key: identity.get(key) for key in ("git_commit", "source_sha256", "git_status")},
        "inputs": inputs,
        "readers": readers,
        "weighting": weighting,
        "minimum_reported_count": int(minimum_count),
        "rows": int(len(table)),
        "suppressed_cells": int(table["suppressed"].sum()),
        "disclosure_rule": (
            "A cell with fewer people than the minimum shows neither value nor count; a lone hidden "
            "share takes the next smallest with it."
        ),
    }
    write_json(target / f"{TABLE_NAME}.provenance.json", provenance)
    return provenance


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--btds-2021", type=Path, default=None, help="2021 survey workbook (.xlsx)")
    parser.add_argument("--hts-2017", type=Path, default=None, help="2017 survey workbook (.xlsx)")
    parser.add_argument("--population", type=Path, default=None,
                        help="population margins (.csv: province_code, age_band, sex, population)")
    parser.add_argument("--out-dir", type=Path, required=True,
                        help="output directory; must be outside any git repository")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        provenance = build(
            btds_2021=args.btds_2021, hts_2017=args.hts_2017, population=args.population, out_dir=args.out_dir
        )
    except Exception as error:  # concise CLI boundary; the cause goes to stderr
        print(f"building mobility targets failed: {error}", file=sys.stderr)
        return 1
    # Counts only. Target values are in the private table, never on the console.
    summary = {key: provenance[key] for key in ("rows", "suppressed_cells", "minimum_reported_count", "status")}
    summary["readers"] = {
        survey: {key: report[key] for key in ("persons", "trips")} for survey, report in provenance["readers"].items()
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
