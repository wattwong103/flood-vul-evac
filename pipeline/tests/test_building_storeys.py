"""Tests for BMA storeys as ranked height evidence on OSM footprints.

The rule under test: a footprint takes the storey count of the reference
building under its interior point. A tagged OSM height in metres outranks it;
OSM ``building:levels`` ranks below it. Without a reference nothing changes.
Every geometry here is made up.
"""

from __future__ import annotations

import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Polygon, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bkkflow import buildings, validate  # noqa: E402

CRS = "EPSG:32647"
AOI = gpd.GeoDataFrame(geometry=[box(100.49, 13.70, 100.52, 13.74)], crs="OGC:CRS84")

#: Footprints 100 m apart in the analysis CRS, each 20 m x 10 m.
ORIGIN_X, ORIGIN_Y = 663000.0, 1517000.0


def _footprint(slot: int) -> Polygon:
    x = ORIGIN_X + 100.0 * slot
    return box(x, ORIGIN_Y, x + 20.0, ORIGIN_Y + 10.0)


def _osm() -> gpd.GeoDataFrame:
    frame = gpd.GeoDataFrame(
        {
            "osm_id": ["1", "2", "3", "4", "5"],
            "building": ["yes"] * 5,
            "height": ["151", None, None, None, None],
            "building:levels": ["40", "3", None, None, "2"],
            "amenity": [None] * 5,
            "geometry": [_footprint(slot) for slot in range(5)],
        },
        crs=CRS,
    )
    return frame.to_crs("OGC:CRS84")  # footprints arrive in longitude/latitude


def _reference() -> gpd.GeoDataFrame:
    """Reference buildings under footprints 1, 2, 3 and 5; nothing under 4.

    Footprint 3 (20 m wide, interior point at its centre) sits over three
    reference buildings. The one under the interior point is the smallest and
    is neither the tallest nor the lowest, so only the interior-point rule
    gives 4: largest-overlap and tallest would give 9, a mean about 4.6.
    """
    third = _footprint(2)
    x0, y0, x1, y1 = third.bounds
    return gpd.GeoDataFrame(
        {
            "storeys": [5.0, 2.0, 9.0, 4.0, 1.0, np.nan],
            "use_code": ["4120", "1100", "4300", "1100", "2280", "9998"],
            "material_code": ["1", "2", "2", "1", "3", "9"],
            "geometry": [
                _footprint(0),  # under the tagged-height footprint
                _footprint(1),  # under the footprint that also has OSM levels
                box(x0, y0, x0 + 8.0, y1),  # left 40% of footprint 3: the largest and tallest
                box(x0 + 8.0, y0, x0 + 12.0, y1),  # middle 20%: holds the interior point
                box(x0 + 12.0, y0, x1, y1),  # right 40%: the lowest
                _footprint(4),  # under footprint 5, but its storey count is unknown
            ],
        },
        crs=CRS,
    )


def _table(reference: gpd.GeoDataFrame | None = None) -> pd.DataFrame:
    table = buildings.build_building_table(
        _osm(), aoi_frame=AOI, analysis_crs=CRS, building_version="v", storey_reference=reference
    )
    return table.set_index("osm_id")


def test_reference_storeys_rank_between_tagged_height_and_osm_levels() -> None:
    table = _table(_reference())

    # A tagged height in metres still wins.
    assert table.loc["1", "height_source"] == "osm_height"
    assert table.loc["1", "height_m"] == pytest.approx(151.0)
    # Reference storeys outrank OSM levels: 2 storeys x 3.0 m, not 3 levels x 3.0 m.
    assert table.loc["2", "height_source"] == "bma_storeys"
    assert table.loc["2", "height_m"] == pytest.approx(6.0)
    assert table.loc["2", "height_levels"] == 2.0
    assert table.loc["2", "osm_levels"] == 3.0
    assert table.loc["2", "height_confidence"] == "derived_from_bma_storeys"
    assert table.loc["2", "height_metres_per_level"] == pytest.approx(3.0)
    # No OSM evidence at all: the reference fills it.
    assert table.loc["3", "height_source"] == "bma_storeys"
    assert table.loc["3", "height_m"] == pytest.approx(12.0)


def test_no_reference_building_or_unknown_storeys_never_invents_a_height() -> None:
    table = _table(_reference())

    # Nothing under footprint 4: unknown, not a default.
    assert table.loc["4", "height_source"] == "unknown"
    assert pd.isna(table.loc["4", "height_m"])
    assert pd.isna(table.loc["4", "bma_storeys"])
    # A reference building with an unknown storey count falls through to OSM levels.
    assert table.loc["5", "height_source"] == "osm_building_levels"
    assert table.loc["5", "height_m"] == pytest.approx(6.0)
    assert pd.isna(table.loc["5", "bma_storeys"])


def test_footprint_over_several_reference_buildings_takes_the_one_under_its_interior_point() -> None:
    table = _table(_reference())

    assert table.loc["3", "bma_storeys"] == 4.0  # the building under the interior point
    assert table.loc["3", "bma_use_code"] == "1100"
    assert table.loc["3", "bma_material_code"] == "1"
    # The spread is recorded so a mixed block is visible, not averaged away.
    assert table.loc["3", "bma_buildings_inside"] == 3
    assert table.loc["3", "bma_storeys_min"] == 1.0
    assert table.loc["3", "bma_storeys_max"] == 9.0
    assert table.loc["2", "bma_buildings_inside"] == 1
    assert table.loc["4", "bma_buildings_inside"] == 0


def _match_one(footprint: Polygon, reference: gpd.GeoDataFrame) -> pd.Series:
    """Match one footprint given in the analysis CRS, so its coordinates stay exact."""
    return buildings.match_reference_storeys(gpd.GeoSeries([footprint], crs=CRS), reference).iloc[0]


def test_interior_point_on_a_shared_wall_takes_the_building_covering_more_of_the_footprint() -> None:
    """Two reference buildings meet exactly under the interior point."""
    third = _footprint(2)
    x0, y0, x1, y1 = third.bounds
    middle = (x0 + x1) / 2
    assert third.representative_point().x == middle  # the fixture really puts the point on the wall
    reference = gpd.GeoDataFrame(
        {
            "storeys": [3.0, 6.0],
            "use_code": ["1100", "4120"],
            "material_code": ["1", "2"],
            "geometry": [
                box(x0 + 4.0, y0, middle, y1),  # first in order, covers 30% of the footprint
                box(middle, y0, x1, y1),  # covers 50% of the footprint
            ],
        },
        crs=CRS,
    )

    matched = _match_one(third, reference)

    assert matched["bma_storeys"] == 6.0
    assert matched["bma_use_code"] == "4120"


def test_equal_cover_on_a_shared_wall_falls_back_to_reference_order() -> None:
    third = _footprint(2)
    x0, y0, x1, y1 = third.bounds
    middle = (x0 + x1) / 2
    reference = gpd.GeoDataFrame(
        {"storeys": [3.0, 6.0], "use_code": ["1100", "4120"], "material_code": ["1", "2"],
         "geometry": [box(x0, y0, middle, y1), box(middle, y0, x1, y1)]},
        crs=CRS,
    )

    assert _match_one(third, reference)["bma_storeys"] == 3.0


def test_osm_levels_stay_numeric_when_no_footprint_has_any() -> None:
    osm = _osm()
    osm["building:levels"] = None

    table = buildings.build_building_table(
        osm, aoi_frame=AOI, analysis_crs=CRS, building_version="v", storey_reference=_reference()
    )

    assert table["osm_levels"].dtype == "float64"


def test_reference_in_another_crs_gives_the_same_storeys() -> None:
    table = _table(_reference().to_crs("OGC:CRS84"))

    assert table.loc["2", "bma_storeys"] == 2.0
    assert table.loc["3", "bma_storeys"] == 4.0


def test_an_invalid_reference_polygon_does_not_abort_the_table() -> None:
    reference = _reference()
    x = ORIGIN_X + 600.0
    bow_tie = Polygon([(x, ORIGIN_Y), (x + 10, ORIGIN_Y + 10), (x + 10, ORIGIN_Y), (x, ORIGIN_Y + 10)])
    assert not bow_tie.is_valid
    broken = gpd.GeoDataFrame(
        {"storeys": [7.0], "use_code": ["1100"], "material_code": ["1"], "geometry": [bow_tie]}, crs=CRS
    )
    reference = pd.concat([reference, broken], ignore_index=True)

    table = _table(reference)

    assert table.loc["2", "bma_storeys"] == 2.0
    assert len(table) == 5


def test_height_never_makes_a_refuge_with_a_reference() -> None:
    table = _table(_reference())

    assert not table["refuge_verified"].any()
    assert (table["refuge_status"] == "not_a_refuge").all()


def test_without_a_reference_the_table_is_exactly_as_before() -> None:
    table = _table(None).reset_index()

    assert list(table.columns) == [
        "osm_id", "building_id", "osm_type", "footprint_m2", "footprint_source", "use_class",
        "is_residential_candidate", "height_m", "height_levels", "height_source",
        "height_confidence", "height_metres_per_level", "centre_x", "centre_y",
        "osm_shelter_tag", "refuge_status", "refuge_verified", "refuge_capacity",
        "refuge_operator", "refuge_accessible", "refuge_reviewed_at", "building_version",
        "geometry", "amenity", "building",
    ]
    assert table["height_source"].tolist() == [
        "osm_height", "osm_building_levels", "unknown", "unknown", "osm_building_levels",
    ]
    assert table["height_levels"].tolist()[:2] == [40.0, 3.0]


def test_height_coverage_counts_reference_storeys_only_when_a_reference_was_given() -> None:
    with_reference = buildings.height_coverage(_table(_reference()).reset_index())
    without = buildings.height_coverage(_table(None).reset_index())

    assert with_reference["derived_from_bma_storeys"] == 2  # footprints 2 and 3
    assert with_reference["tagged_height"] == 1
    assert with_reference["derived_from_levels"] == 1
    assert with_reference["unknown_height"] == 1
    assert with_reference["coverage_share"] == pytest.approx(0.8)
    # No reference: the report keeps the keys it has always had.
    assert set(without) == {
        "buildings", "tagged_height", "derived_from_levels", "unknown_height",
        "coverage_share", "metres_per_level", "metres_per_level_source",
    }
    assert without["unknown_height"] == 2


def test_height_check_accepts_reference_storeys_and_still_rejects_an_unknown_label() -> None:
    table = _table(_reference()).reset_index()

    assert validate.check_building_heights(table).passed

    table.loc[0, "height_source"] = "made_up_source"
    assert not validate.check_building_heights(table).passed


# --------------------------------------------------------------------------
# agreement between reference storeys and OSM levels
# --------------------------------------------------------------------------


def test_storey_agreement_is_reported_by_osm_level_band() -> None:
    table = pd.DataFrame(
        {
            "bma_storeys": [2.0, 2.0, 3.0, 5.0, 1.0, np.nan, 30.0],
            "osm_levels": [2.0, 3.0, 3.0, 8.0, np.nan, 4.0, 25.0],
        }
    )

    report = buildings.storey_agreement(table)

    # Five footprints carry both values; differences are 0, -1, 0, -3, +5.
    assert report["compared"] == 5
    assert report["exact_share"] == pytest.approx(0.4)
    assert report["within_one_share"] == pytest.approx(0.6)
    assert report["mean_difference"] == pytest.approx(0.2)
    bands = {band["osm_levels"]: band for band in report["bands"]}
    assert list(bands) == ["2", "3", "8-22", "23+"]  # empty bands are left out
    assert bands["3"] == {
        "osm_levels": "3", "compared": 2, "exact_share": 0.5, "within_one_share": 1.0, "mean_difference": -0.5,
    }
    assert bands["8-22"]["mean_difference"] == pytest.approx(-3.0)
    assert bands["23+"]["within_one_share"] == 0.0


def test_storey_agreement_bands_account_for_every_compared_footprint() -> None:
    """OSM levels can be 0 or a half level; none may drop out of the bands."""
    table = pd.DataFrame({"bma_storeys": [2.0, 3.0, 1.0, 4.0], "osm_levels": [2.5, 4.5, 0.0, 7.9]})

    report = buildings.storey_agreement(table)

    bands = {band["osm_levels"]: band["compared"] for band in report["bands"]}
    assert report["compared"] == 4
    assert sum(bands.values()) == 4
    assert bands == {"under 1": 1, "2": 1, "4": 1, "5-7": 1}


def test_storey_agreement_without_a_reference_compares_nothing() -> None:
    report = buildings.storey_agreement(pd.DataFrame({"height_levels": [2.0]}))

    assert report == {"compared": 0, "bands": []}
