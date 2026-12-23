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

from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

SOURCE_ID = "bma-building-footprints-storeys"

#: The only table columns ever read. Names, house numbers and addresses are
#: absent on purpose; a test pins this list.
TABLE_COLUMNS = ("BL_NSTOREY", "BL_USE", "BL_MATL", "BL_DISTRIC", "Shape_Area", "xcoord", "ycoord")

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
