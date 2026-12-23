"""Bangkok Metropolitan Administration building footprints with storeys.

Registry status: ``permitted``. The files are not publicly downloadable; the
project holds them under the permission recorded in the registry, so this
module asks ``require_usable`` and never ``require_approved``.

What is read, and what is not:

* **Read** - storey count, use code, material code, district name, footprint
  area and the coordinate that locates each table row.
* **Never read** - building names, house numbers, village, road, soi and
  address fields. They are left out of the column list at the reader, so they
  never enter memory or any output.

The polygons ship without attributes and the table is in another row order
with a repeating ``OBJECTID``, so there is no key. Each table row is matched to
the polygon that holds its coordinate and has the same footprint area.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from ..buildings import METRES_PER_LEVEL
from ..util import STAGED_DIR, ensure_dir, licence_snapshot_text, read_json, sha256_file, utc_now_iso, write_json
from .registry import SourceRegistry, load_registry

SOURCE_ID = "bma-building-footprints-storeys"

#: The only table columns ever read. Names, house numbers and addresses are
#: absent on purpose; a test pins this list.
TABLE_COLUMNS = ("BL_NSTOREY", "BL_USE", "BL_MATL", "BL_DISTRIC", "Shape_Area", "xcoord", "ycoord")

STAGED_PATH = STAGED_DIR / "bma_buildings"
REFERENCE_FILE = "buildings.parquet"
PROVENANCE_FILE = "provenance.json"

#: Said in every run that uses the reference, so a reader of the run alone
#: knows the height is derived and how old the survey is.
RUN_WARNING = (
    "Building storeys come from the BMA building survey, which its landmark buildings date to "
    f"about 2016-2017. Storeys are converted to height at {METRES_PER_LEVEL} m per storey, a "
    "scenario assumption, so the height is derived, not measured; a building rebuilt since the "
    "survey can carry a stale count. Height never makes a building a refuge."
)

#: A table row describes a polygon only when their footprint areas agree to
#: this many square metres. On the first 200,000 source rows the areas agreed
#: exactly, so the tolerance only absorbs float formatting.
AREA_TOLERANCE_M2 = 0.01

#: A concave footprint can hold its coordinate outside itself. Such a row is
#: matched to a polygon of the same area within this distance, and to none
#: otherwise.
NEAR_DISTANCE_M = 50.0

#: Storey counts outside this range are codes or typing errors, not buildings:
#: the table carries 0, 9998, 1100 and 337, and its highest plausible value is 88.
STOREY_MIN = 1
STOREY_MAX = 100


def clean_storeys(values: pd.Series) -> tuple[pd.Series, dict[str, int]]:
    """Return usable storey counts and a count of everything set aside.

    A value outside ``STOREY_MIN``..``STOREY_MAX`` becomes null. Nothing is
    filled in: an unknown storey count stays unknown.
    """
    numeric = pd.to_numeric(values, errors="coerce")
    missing = numeric.isna()
    zero = numeric == 0
    usable = numeric.between(STOREY_MIN, STOREY_MAX)
    out_of_range = ~missing & ~zero & ~usable
    counts: dict[str, int] = {
        "usable": int(usable.sum()),
        "zero": int(zero.sum()),
        "out_of_range": int(out_of_range.sum()),
        "missing": int(missing.sum()),
    }
    return numeric.where(usable).astype("float64"), counts


def join_polygons_to_table(
    polygons: gpd.GeoDataFrame,
    table: pd.DataFrame,
    *,
    area_tolerance_m2: float = AREA_TOLERANCE_M2,
    near_distance_m: float = NEAR_DISTANCE_M,
) -> tuple[gpd.GeoDataFrame, dict[str, Any]]:
    """Give each polygon the attributes of the table row that describes it.

    A row describes the polygon that contains its coordinate and has its
    footprint area. A row whose coordinate lies outside every such polygon is
    tried against same-area polygons within ``near_distance_m``. Rows that
    still match nothing, and polygons no row describes, are counted and left
    out; nothing is matched on proximity alone.

    When several rows describe one polygon their storey counts must agree, or
    the polygon's storey count is unknown.
    """
    geometries = polygons.geometry.to_numpy()
    areas = shapely.area(geometries)
    tree = shapely.STRtree(geometries)
    row_areas = pd.to_numeric(table["Shape_Area"], errors="coerce").to_numpy(dtype="float64")
    points = shapely.points(
        pd.to_numeric(table["xcoord"], errors="coerce").to_numpy(dtype="float64"),
        pd.to_numeric(table["ycoord"], errors="coerce").to_numpy(dtype="float64"),
    )

    def same_area(rows: np.ndarray, polys: np.ndarray, method: str) -> pd.DataFrame:
        difference = np.abs(areas[polys] - row_areas[rows])
        pairs = pd.DataFrame({"row": rows, "poly": polys, "difference": difference})
        pairs = pairs[pairs["difference"] < area_tolerance_m2]
        # One polygon per row: the closest area, then the lowest polygon index.
        pairs = pairs.sort_values(["row", "difference", "poly"], kind="stable").drop_duplicates("row")
        return pairs.assign(method=method)

    row_index, poly_index = tree.query(points, predicate="within")
    inside = same_area(row_index, poly_index, "inside")
    remaining = np.setdiff1d(np.arange(len(table)), inside["row"].to_numpy())
    if len(remaining):
        near_row, near_poly = tree.query(points[remaining], predicate="dwithin", distance=near_distance_m)
        near = same_area(remaining[near_row], near_poly, "near")
    else:
        near = inside.iloc[0:0]
    matches = pd.concat([inside, near], ignore_index=True).sort_values(["poly", "row"], kind="stable")

    raw_storeys = pd.to_numeric(table["BL_NSTOREY"], errors="coerce").to_numpy(dtype="float64")
    matches["storeys_raw"] = raw_storeys[matches["row"].to_numpy()]
    per_polygon = matches.groupby("poly", sort=True)
    rows_per_polygon = per_polygon["row"].transform("size")
    # NaN never equals NaN, so count distinct raw values with missing as one value.
    distinct_storeys = per_polygon["storeys_raw"].nunique(dropna=False)
    conflicting = distinct_storeys[distinct_storeys > 1].index

    first = matches.drop_duplicates("poly")  # lowest table row for each polygon
    rows = first["row"].to_numpy()
    polys = first["poly"].to_numpy()
    storeys, storey_counts = clean_storeys(pd.Series(first["storeys_raw"].to_numpy()))
    storeys = storeys.mask(np.isin(polys, conflicting.to_numpy()))

    def column(name: str) -> np.ndarray:
        return table[name].to_numpy()[rows]

    joined = gpd.GeoDataFrame(
        {
            "bma_row": rows,
            "storeys": storeys.to_numpy(),
            "storeys_raw": first["storeys_raw"].to_numpy(),
            "use_code": column("BL_USE"),
            "material_code": column("BL_MATL"),
            "district": column("BL_DISTRIC"),
            "footprint_m2": np.round(areas[polys], 2),
            "join_method": first["method"].to_numpy(),
        },
        geometry=geometries[polys],
        crs=polygons.crs,
    )
    report: dict[str, Any] = {
        "polygons": int(len(polygons)),
        "table_rows": int(len(table)),
        "rows_matched": int(len(matches)),
        "rows_unmatched": int(len(table) - len(matches)),
        "matched_inside": int(len(inside)),
        "matched_near": int(len(near)),
        "rows_sharing_a_polygon": int((rows_per_polygon > 1).sum()),
        "polygons_with_conflicting_storeys": int(len(conflicting)),
        "polygons_without_row": int(len(polygons) - len(first)),
        "buildings": int(len(joined)),
        "storeys": storey_counts,
        "area_tolerance_m2": area_tolerance_m2,
        "near_distance_m": near_distance_m,
    }
    return joined, report


def read_table(path: str | Path) -> pd.DataFrame:
    """Read the attribute table, loading ``TABLE_COLUMNS`` and nothing else."""
    return pd.read_csv(
        path,
        usecols=list(TABLE_COLUMNS),
        dtype={"BL_USE": str, "BL_MATL": str, "BL_DISTRIC": str},
        encoding="utf-8-sig",
    )[list(TABLE_COLUMNS)]


def _file_record(path: Path) -> dict[str, Any]:
    # The file name only: a machine path would differ on every computer.
    return {"file": path.name, "sha256": sha256_file(path), "bytes": path.stat().st_size}


def _check_pinned_inputs(pins: dict[str, str] | None, inputs: dict[str, Any]) -> None:
    """Raise when the registry pins input files and these are not them."""
    if not pins:
        return
    different = [
        name for name, expected in pins.items()
        if (inputs.get(name) or {}).get("sha256") != expected
    ]
    if different:
        raise ValueError(
            "the BMA building reference comes from different files than the registry records: "
            + ", ".join(sorted(different))
        )


def _crs_label(crs: Any) -> str:
    epsg = crs.to_epsg()
    return f"EPSG:{epsg}" if epsg else crs.to_wkt()


def stage(
    *,
    polygons_path: str | Path,
    table_path: str | Path,
    out_dir: str | Path | None = None,
    registry: SourceRegistry | None = None,
) -> dict[str, Any]:
    """Join the source files and write the storey reference with its provenance.

    The registry gate runs first, so a source that is not approved or permitted
    writes nothing.
    """
    source = (registry or load_registry()).require_usable([SOURCE_ID])[0]
    polygons_path, table_path = Path(polygons_path), Path(table_path)
    inputs = {"polygons": _file_record(polygons_path), "table": _file_record(table_path)}
    _check_pinned_inputs(source.raw.get("input_sha256"), inputs)

    polygons = gpd.read_file(polygons_path)[["geometry"]]
    if polygons.crs is None or not polygons.crs.is_projected:
        raise ValueError("the building polygons need a projected CRS in metres to be joined by area")
    joined, report = join_polygons_to_table(polygons, read_table(table_path))

    target = ensure_dir(Path(out_dir or STAGED_PATH))
    reference_path = target / REFERENCE_FILE
    joined.to_parquet(reference_path, index=False)
    provenance: dict[str, Any] = {
        "source_id": source.source_id,
        "status": source.status,
        "licence_snapshot": licence_snapshot_text(source.licence, source.raw.get("licence_url")),
        "permission_basis": source.raw.get("permission_basis", ""),
        "attribution": source.raw.get("attribution", ""),
        "staged_at": utc_now_iso(),
        "inputs": inputs,
        "columns_read": list(TABLE_COLUMNS),
        "storey_range": [STOREY_MIN, STOREY_MAX],
        "join": report,
        "output": {
            "file": REFERENCE_FILE,
            "sha256": sha256_file(reference_path),
            "rows": int(len(joined)),
            "crs": _crs_label(joined.crs),
        },
    }
    write_json(target / PROVENANCE_FILE, provenance)
    return provenance


def load_staged(out_dir: str | Path | None = None) -> tuple[gpd.GeoDataFrame, dict[str, Any]]:
    """Return the staged reference, refusing a file that no longer matches its record."""
    target = Path(out_dir or STAGED_PATH)
    reference_path = target / REFERENCE_FILE
    provenance_path = target / PROVENANCE_FILE
    if not reference_path.is_file() or not provenance_path.is_file():
        raise FileNotFoundError(
            f"no staged BMA building reference in {target.name}/; run pipeline/stage_bma_buildings.py first"
        )
    provenance = read_json(provenance_path)
    if sha256_file(reference_path) != provenance.get("output", {}).get("sha256"):
        raise ValueError("the staged BMA building reference has changed since it was staged")
    return gpd.read_parquet(reference_path), provenance


def configured_source_id(config: dict[str, Any]) -> str | None:
    """The storey source a run configuration names, or None when it names none."""
    return (config.get("building_storeys") or {}).get("source_id") or None


def reference_for_run(
    source_id: str,
    *,
    registry: SourceRegistry | None = None,
    staged_dir: str | Path | None = None,
) -> tuple[gpd.GeoDataFrame, dict[str, Any]]:
    """Return the staged reference and its manifest ``source_versions`` entry.

    A run gets the reference only when the registry allows the source, pins
    its two input files, and the staged reference was built from those files.
    """
    if source_id != SOURCE_ID:
        raise ValueError(f"{source_id!r} is not a building storey source")
    source = (registry or load_registry()).require_usable([source_id])[0]
    pins = source.raw.get("input_sha256")
    if not pins:
        raise ValueError(f"{source_id}: the registry must pin the input files in input_sha256")
    reference, provenance = load_staged(staged_dir)
    if provenance.get("source_id") != source_id:
        raise ValueError("the staged building reference belongs to another source")
    _check_pinned_inputs(pins, provenance.get("inputs") or {})
    entry = source.manifest_entry(
        retrieved_at=provenance["staged_at"],
        content_sha256=provenance["output"]["sha256"],
        licence_snapshot=provenance["licence_snapshot"],
        request_parameters={
            "role": "building_storeys",
            "input_sha256": dict(pins),
            "attribution": source.raw.get("attribution", ""),
            "permission_basis": source.raw.get("permission_basis", ""),
            "storey_range": provenance.get("storey_range"),
        },
    )
    return reference[["storeys", "use_code", "material_code", "geometry"]], entry
