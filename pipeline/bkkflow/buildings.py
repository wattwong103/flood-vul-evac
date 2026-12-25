"""Building height, exposure and the refuge distinction.

The plan is explicit on the failure mode this module exists to prevent:

    "Never silently convert building height into 'safe shelter'."

So height and refuge eligibility are separate fields, separate layers, and
separate confidences. A tall building is an exposure and capacity *input*; a
refuge is a reviewed record with an operator, hours and verified capacity.

Height provenance is ranked: measured/tagged OSM height first, then a storey
reference where a run supplies one, then ``building:levels``, the last two
converted at a stated metres-per-level assumption, then nothing. Where no
source exists the height is null and the record is marked ``unknown`` rather
than filled with a default.

The storey reference is the BMA building survey. A footprint takes the storey
count of the reference building under its interior point. That rule was chosen
on measurement (2026-12-24, about 274,000 footprints): it agreed with OSM levels at
least as well as largest-overlap, tallest-overlapping and overlap-weighted
rules, and it is the simplest. Half of OSM footprints sit over several
reference buildings, so the lowest and highest storey counts inside each
footprint are recorded beside the chosen one.
"""

from __future__ import annotations

import re
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

METRES_PER_LEVEL = 3.0
METRES_PER_LEVEL_SOURCE = (
    "Scenario assumption: 3.0 m per storey. Not a Bangkok building-code survey. "
    "Sensitivity to 2.8-3.5 m should be reported before any capacity claim."
)

HEIGHT_SOURCE_RANK = {
    "osm_height": 1,
    "bma_storeys": 2,
    "osm_building_levels": 3,
    "unknown": 4,
}

#: Columns a storey reference adds to the building table. They are absent when
#: a run supplies no reference, so such a run's table is unchanged.
REFERENCE_COLUMNS = (
    "osm_levels",
    "bma_storeys",
    "bma_storeys_min",
    "bma_storeys_max",
    "bma_buildings_inside",
    "bma_use_code",
    "bma_material_code",
)

# Residential-capable tags, used for dasymetric allocation only.
RESIDENTIAL_TAGS = {
    "house",
    "residential",
    "apartments",
    "dormitory",
    "detached",
    "semidetached_house",
    "terrace",
    "bungalow",
    "hut",
    "cabin",
    "farm",
}

DESTINATION_TAGS = {
    "work": {"office", "industrial", "retail", "commercial", "warehouse"},
    "education": {"school", "university", "college", "kindergarten"},
    "health_care": {"hospital", "clinic", "healthcare"},
}


def _parse_height(value: Any) -> float | None:
    """Parse an OSM height value into metres.

    Handles the forms that actually appear in the extract: bare numbers, metric
    suffixes with or without a decimal point, and feet/foot marks.
    """
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    if text in {"no", "none"}:
        return None
    feet = bool(re.match(r"^\d+(\.\d+)?\s*('|ft|feet|foot)$", text))
    number = re.match(r"^(\d+(?:\.\d+)?)", text)
    if not number:
        return None
    metres = float(number.group(1))
    if feet:
        return round(metres * 0.3048, 2)
    return round(metres, 2)


def _parse_levels(value: Any) -> float | None:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    text = str(value).strip()
    if not text or text.lower() in {"no", "none"}:
        return None
    number = re.match(r"^(\d+(?:\.\d+)?)", text)
    if not number:
        return None
    return float(number.group(1))


def match_reference_storeys(
    footprints: gpd.GeoSeries, reference: gpd.GeoDataFrame
) -> pd.DataFrame:
    """Storey evidence for each footprint, in footprint order.

    ``bma_storeys`` is the storey count of the reference building under the
    footprint's interior point, its boundary included. Where several reference
    polygons hold that point, as when it falls on a shared wall, the one
    covering most of the footprint is taken, then the first in reference
    order. ``bma_buildings_inside`` counts the
    reference buildings whose own interior point lies in the footprint, and
    ``bma_storeys_min``/``bma_storeys_max`` span those and the chosen one.
    """
    count = len(footprints)
    result = pd.DataFrame(
        {
            "bma_storeys": np.full(count, np.nan),
            "bma_storeys_min": np.full(count, np.nan),
            "bma_storeys_max": np.full(count, np.nan),
            "bma_buildings_inside": np.zeros(count, dtype="int64"),
            "bma_use_code": pd.Series([None] * count, dtype=object),
            "bma_material_code": pd.Series([None] * count, dtype=object),
        }
    )
    if count == 0 or reference.empty:
        return result
    if reference.crs is not None and footprints.crs is not None and reference.crs != footprints.crs:
        reference = reference.to_crs(footprints.crs)

    # Only reference buildings near these footprints are worth indexing.
    min_x, min_y, max_x, max_y = footprints.total_bounds
    bounds = shapely.bounds(reference.geometry.to_numpy())
    near = (
        (bounds[:, 2] >= min_x) & (bounds[:, 0] <= max_x)
        & (bounds[:, 3] >= min_y) & (bounds[:, 1] <= max_y)
    )
    reference = reference[near]
    if reference.empty:
        return result
    # One invalid polygon can abort a spatial test, and the survey holds some.
    reference_geometries = shapely.make_valid(reference.geometry.to_numpy())
    footprint_geometries = footprints.to_numpy()
    storeys = reference["storeys"].to_numpy(dtype="float64")

    # "intersects" keeps a point lying exactly on a reference boundary, which
    # "within" would drop on both sides of a shared wall.
    footprint_index, reference_index = shapely.STRtree(reference_geometries).query(
        shapely.point_on_surface(footprint_geometries), predicate="intersects"
    )
    chosen = pd.DataFrame({"footprint": footprint_index, "reference": reference_index})
    chosen["cover"] = 0.0
    tied = chosen["footprint"].duplicated(keep=False).to_numpy()
    if tied.any():
        # Rounded to a square centimetre, so two buildings covering the same
        # share are a tie for reference order to settle, not for float noise.
        chosen.loc[tied, "cover"] = np.round(
            shapely.area(
                shapely.intersection(
                    footprint_geometries[chosen.loc[tied, "footprint"].to_numpy()],
                    reference_geometries[chosen.loc[tied, "reference"].to_numpy()],
                )
            ),
            4,
        )
    chosen = (
        chosen.sort_values(["footprint", "cover", "reference"], ascending=[True, False, True], kind="stable")
        .drop_duplicates("footprint")[["footprint", "reference"]]
    )
    at, pick = chosen["footprint"].to_numpy(), chosen["reference"].to_numpy()
    result.loc[at, "bma_storeys"] = storeys[pick]
    result.loc[at, "bma_use_code"] = reference["use_code"].to_numpy()[pick]
    result.loc[at, "bma_material_code"] = reference["material_code"].to_numpy()[pick]

    inside_reference, inside_footprint = shapely.STRtree(footprint_geometries).query(
        shapely.point_on_surface(reference_geometries), predicate="within"
    )
    inside = pd.DataFrame({"footprint": inside_footprint, "reference": inside_reference})
    counts = inside.groupby("footprint").size()
    result.loc[counts.index.to_numpy(), "bma_buildings_inside"] = counts.to_numpy()
    spread = pd.concat([chosen, inside], ignore_index=True).drop_duplicates()
    spread["storeys"] = storeys[spread["reference"].to_numpy()]
    span = spread.groupby("footprint")["storeys"].agg(["min", "max"])
    result.loc[span.index.to_numpy(), "bma_storeys_min"] = span["min"].to_numpy()
    result.loc[span.index.to_numpy(), "bma_storeys_max"] = span["max"].to_numpy()
    return result


def build_building_table(
    buildings: gpd.GeoDataFrame,
    *,
    aoi_frame: gpd.GeoDataFrame,
    analysis_crs: str,
    building_version: str,
    storey_reference: gpd.GeoDataFrame | None = None,
) -> gpd.GeoDataFrame:
    """Normalise footprints into the building table with ranked height evidence.

    ``storey_reference`` is the staged BMA building reference. Without it the
    table is exactly what it was before the reference existed.
    """
    frame = buildings.copy()
    if frame.empty:
        return frame
    if "building" not in frame.columns:
        frame["building"] = "yes"

    aoi_projected = aoi_frame.to_crs(analysis_crs)
    clip = aoi_projected.geometry.union_all()
    frame = frame.to_crs(analysis_crs)

    # A single invalid polygon raises a GEOS topology exception that aborts the
    # whole run, and a real extract always contains some. The validity scan
    # runs once, in the analysis CRS, where the spatial test will use it.
    # raises a GEOS topology exception that aborts the entire run. Repair
    # again in the analysis CRS, immediately before the spatial test.
    repaired = 0
    dropped = 0
    invalid_after = ~frame.geometry.is_valid
    if invalid_after.any():
        import shapely

        original = frame.geometry.values[invalid_after]
        fixed = shapely.make_valid(original)
        usable = np.array([shapely.get_type_id(item) in (3, 6) for item in fixed])
        frame = frame.copy()
        frame.loc[invalid_after, "geometry"] = np.where(usable, fixed, original)
        repaired += int(invalid_after.sum())
        # A footprint make_valid could not turn back into a polygon stays
        # invalid, and one invalid geometry aborts the entire spatial test.
        # Drop it and count it rather than silently keeping broken geometry.
        still_invalid = ~frame.geometry.is_valid
        dropped = int(still_invalid.sum())
        if dropped:
            frame = frame[~still_invalid].copy()
    else:
        dropped = 0
    frame = frame[frame.geometry.notna() & ~frame.geometry.is_empty]
    frame = frame[frame.geometry.intersects(clip)].copy()
    frame["geometry"] = frame.geometry.intersection(clip)
    frame = frame[~frame.geometry.is_empty].copy()
    frame = frame[frame.geom_type.isin(["Polygon", "MultiPolygon"])]
    frame = frame.reset_index(drop=True)

    # GDAL's OSM driver does not expose the element type, so supply a
    # consistent one rather than requiring every source to provide it.
    if "osm_type" not in frame.columns:
        frame["osm_type"] = "way"
    if "osm_id" not in frame.columns:
        frame["osm_id"] = frame.index.to_numpy()
    # GDAL can emit a null osm_id. Those footprints still need a stable
    # identity, so fall back to a hash of the footprint centroid rather than
    # dropping them or numbering them by row order.
    missing = frame["osm_id"].isna()
    if missing.any():
        import hashlib

        centroids = frame.geometry[missing].centroid
        frame.loc[missing, "osm_id"] = [
            str(int(hashlib.sha256(f"{c.x:.3f},{c.y:.3f}".encode("utf-8")).hexdigest()[:12], 16))
            for c in centroids
        ]
    # Source extracts deliver osm_id as a string; the fallback above is also a
    # string, but a caller may pass integers. Normalise so Parquet gets one type.
    frame["osm_id"] = frame["osm_id"].astype(str)
    frame["building_id"] = [
        f"b_{int(osm_id)}_{osm_type}"
        for osm_id, osm_type in zip(frame["osm_id"].to_numpy(), frame["osm_type"].to_numpy())
    ]
    frame["footprint_m2"] = frame.geometry.area
    frame["footprint_source"] = "openstreetmap"

    tagged_height = frame.get("height", pd.Series([None] * len(frame))).apply(_parse_height)
    levels = frame.get("building:levels", pd.Series([None] * len(frame))).apply(_parse_levels)

    frame["height_m"] = tagged_height
    frame["height_source"] = np.where(tagged_height.notna(), "osm_height", "unknown")
    if storey_reference is not None:
        evidence = match_reference_storeys(frame.geometry, storey_reference)
        for column in evidence.columns:
            frame[column] = evidence[column].to_numpy()
        from_reference = frame["bma_storeys"].notna() & tagged_height.isna()
        if from_reference.any():
            frame.loc[from_reference, "height_m"] = (
                frame.loc[from_reference, "bma_storeys"] * METRES_PER_LEVEL
            ).round(2)
            frame.loc[from_reference, "height_source"] = "bma_storeys"
    fill = levels.notna() & (frame["height_source"] == "unknown")
    if fill.any():
        frame.loc[fill, "height_m"] = (levels[fill] * METRES_PER_LEVEL).round(2)
        frame.loc[fill, "height_source"] = "osm_building_levels"

    frame["height_levels"] = levels
    if storey_reference is not None:
        # height_levels is the count the height was derived from; the OSM tag
        # stays visible beside it.
        frame["osm_levels"] = levels.astype("float64")
        used_reference = frame["height_source"] == "bma_storeys"
        frame.loc[used_reference, "height_levels"] = frame.loc[used_reference, "bma_storeys"]
    frame["height_confidence"] = np.where(
        frame["height_source"] == "osm_height",
        "tagged",
        np.where(
            frame["height_source"] == "bma_storeys",
            "derived_from_bma_storeys",
            np.where(frame["height_source"] == "osm_building_levels", "derived_from_levels", "unknown"),
        ),
    )
    frame["height_metres_per_level"] = np.where(
        frame["height_source"].isin(["osm_building_levels", "bma_storeys"]), METRES_PER_LEVEL, np.nan
    )

    frame["building_version"] = building_version
    frame["is_residential_candidate"] = frame["building"].astype(str).isin(RESIDENTIAL_TAGS)
    frame["use_class"] = frame["building"].astype(str)
    frame["centre_x"] = frame.geometry.centroid.x
    frame["centre_y"] = frame.geometry.centroid.y

    # A refuge claim is a separate, explicitly unverified layer.
    frame["osm_shelter_tag"] = frame.get("amenity", pd.Series([None] * len(frame))).astype(str).eq(
        "shelter"
    )
    frame["refuge_status"] = np.where(
        frame["osm_shelter_tag"], "osm_tagged_candidate_unverified", "not_a_refuge"
    )
    frame["refuge_verified"] = False
    frame["refuge_capacity"] = np.nan
    frame["refuge_operator"] = None
    frame["refuge_accessible"] = False
    frame["refuge_reviewed_at"] = None

    keep = [
        "building_id",
        "osm_id",
        "osm_type",
        "footprint_m2",
        "footprint_source",
        "use_class",
        "is_residential_candidate",
        "height_m",
        "height_levels",
        "height_source",
        "height_confidence",
        "height_metres_per_level",
        *REFERENCE_COLUMNS,
        "centre_x",
        "centre_y",
        "osm_shelter_tag",
        "refuge_status",
        "refuge_verified",
        "refuge_capacity",
        "refuge_operator",
        "refuge_accessible",
        "refuge_reviewed_at",
        "building_version",
        "geometry",
    ]
    for column in ("name", "amenity", "office", "shop", "building"):
        if column in buildings.columns:
            keep.append(column)
    return frame[[column for column in dict.fromkeys(keep) if column in frame.columns]]


def height_coverage(buildings: gpd.GeoDataFrame) -> dict[str, Any]:
    """Report how much of the AOI has any height evidence at all."""
    total = len(buildings)
    if total == 0:
        return {"buildings": 0}
    tagged = int((buildings["height_source"] == "osm_height").sum())
    from_levels = int((buildings["height_source"] == "osm_building_levels").sum())
    from_reference = int((buildings["height_source"] == "bma_storeys").sum())
    unknown = total - tagged - from_levels - from_reference
    coverage: dict[str, Any] = {
        "buildings": total,
        "tagged_height": tagged,
        "derived_from_levels": from_levels,
        "unknown_height": unknown,
        "coverage_share": round((tagged + from_levels + from_reference) / total, 4),
        "metres_per_level": METRES_PER_LEVEL,
        "metres_per_level_source": METRES_PER_LEVEL_SOURCE,
    }
    # Reported only for a table built with a storey reference, so a run without
    # one keeps the report it has always written.
    if "bma_storeys" in buildings.columns:
        coverage["derived_from_bma_storeys"] = from_reference
    return coverage


#: OSM level bands for the agreement report: (label, lowest, below). Each band
#: is half-open, so a half level such as 2.5 falls in "2" and every compared
#: footprint lands in exactly one band.
AGREEMENT_BANDS = (
    ("under 1", None, 1),
    ("1", 1, 2),
    ("2", 2, 3),
    ("3", 3, 4),
    ("4", 4, 5),
    ("5-7", 5, 8),
    ("8-22", 8, 23),
    ("23+", 23, None),
)


def storey_agreement(buildings: pd.DataFrame) -> dict[str, Any]:
    """Compare reference storeys with OSM levels where a footprint has both.

    The difference is reference minus OSM. Both are evidence and neither is
    ground truth: OSM levels are volunteered, so this reports consistency, not
    the accuracy of either source.
    """
    if not {"bma_storeys", "osm_levels"} <= set(buildings.columns):
        return {"compared": 0, "bands": []}
    both = buildings[buildings["bma_storeys"].notna() & buildings["osm_levels"].notna()]
    if both.empty:
        return {"compared": 0, "bands": []}
    levels = both["osm_levels"].astype("float64")
    difference = both["bma_storeys"].astype("float64") - levels

    def summary(selected: pd.Series) -> dict[str, Any]:
        return {
            "compared": int(len(selected)),
            "exact_share": round(float((selected == 0).mean()), 4),
            "within_one_share": round(float((selected.abs() <= 1).mean()), 4),
            "mean_difference": round(float(selected.mean()), 4),
        }

    bands: list[dict[str, Any]] = []
    for label, lowest, below in AGREEMENT_BANDS:
        in_band = pd.Series(True, index=levels.index)
        if lowest is not None:
            in_band &= levels >= lowest
        if below is not None:
            in_band &= levels < below
        if in_band.any():
            bands.append({"osm_levels": label, **summary(difference[in_band])})
    return {**summary(difference), "bands": bands}


def candidate_destinations(buildings: gpd.GeoDataFrame) -> pd.DataFrame:
    """Aggregate building tags into destination attractor classes.

    These are *scenario* attractors derived from OSM tags. A building tagged
    ``office=yes`` is evidence of a possible workplace, not a verified
    destination, and the class carries that status.
    """
    records: list[dict[str, Any]] = []
    for purpose, tags in DESTINATION_TAGS.items():
        mask = buildings["use_class"].astype(str).isin(tags)
        selected = buildings[mask]
        if selected.empty:
            records.append(
                {
                    "purpose": purpose,
                    "candidate_count": 0,
                    "status": "no_tagged_candidates",
                    "footprint_m2": 0.0,
                }
            )
            continue
        records.append(
            {
                "purpose": purpose,
                "candidate_count": int(len(selected)),
                "status": "scenario_from_osm_tags",
                "footprint_m2": round(float(selected["footprint_m2"].sum()), 2),
            }
        )
    return pd.DataFrame(records)
