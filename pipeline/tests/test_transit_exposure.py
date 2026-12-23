"""Tests for transit stops and route shapes against observed flood water.

Everything is made up and laid out in metres (EPSG:32647) so it can be worked
by hand:

* a satellite water mask of 30 m pixels with one wet column, a "canal" running
  north-south at x = 663300..663330;
* two pilot areas, and a mapped flood extent that covers part of one pilot and
  reaches well outside both.
"""

from __future__ import annotations

import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from rasterio.transform import from_origin
from shapely.geometry import LineString, Point, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bkkflow import observed_evac, transit_exposure as te  # noqa: E402

CRS = "EPSG:32647"
X0, Y_TOP = 663000.0, 1517300.0
Y = 1517150.0  # a row through the middle of the mask


def _mask(wet_years: tuple[int, ...] = (2011,)):
    """A 10-row by 20-column mask. Column 10 is water in the given years only."""

    def water_mask(year: int):
        mask = np.zeros((10, 20), dtype=bool)
        if year in wet_years:
            mask[:, 10] = True
        return mask, from_origin(X0, Y_TOP, 30.0, 30.0), CRS

    return water_mask


def _stops() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {
            "stop_id": ["in_canal", "beside_canal", "dry", "off_the_map", "pier"],
            "modes": ["bus", "bus|metro", "metro", "bus", "ferry"],
            "served": True,
        },
        geometry=[
            Point(X0 + 315, Y),  # column 10: water
            Point(X0 + 285, Y),  # column 9: dry, next to water
            Point(X0 + 100, Y),  # column 3: dry, nowhere near
            Point(X0 + 5000, Y),  # outside the mask and the study area
            Point(X0 + 320, Y - 60),  # column 10: a pier stands in water by design
        ],
        crs=CRS,
    )


def _shapes() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"shape_id": ["crossing", "dry_street"], "mode": ["bus", "metro"], "route_ids": ["R1", "R2"]},
        geometry=[
            LineString([(X0, Y), (X0 + 600, Y)]),  # 600 m, crosses the canal
            LineString([(X0, Y + 60), (X0 + 250, Y + 60)]),  # 250 m, stops short of it
        ],
        crs=CRS,
    )


AREA = box(X0 - 100, Y_TOP - 400, X0 + 700, Y_TOP + 100)  # the study area; excludes "off_the_map"


def test_shapes_are_cut_into_hundred_metre_segments() -> None:
    segments = te.segment_shapes(_shapes(), analysis_crs=CRS)

    crossing = segments[segments["shape_id"] == "crossing"]
    assert len(crossing) == 6 and crossing["length_m"].tolist() == pytest.approx([100.0] * 6)
    street = segments[segments["shape_id"] == "dry_street"]
    assert street["length_m"].tolist() == pytest.approx([100.0, 100.0, 50.0])  # the remainder is kept
    assert segments["mode"].unique().tolist() == ["bus", "metro"]
    assert segments["length_m"].sum() == pytest.approx(850.0)


def test_a_stop_is_wet_when_the_pixel_under_it_is_water(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(observed_evac, "water_mask", _mask())

    stops = te.flag_satellite_stops(_stops(), years=(2011, 2012), area=AREA, analysis_crs=CRS).set_index("stop_id")

    assert stops["wet_2011"].to_dict() == {
        "in_canal": True, "beside_canal": False, "dry": False, "off_the_map": False, "pier": True,
    }
    # The sensitivity: any of the nine pixels around the stop.
    assert stops["near_wet_2011"].to_dict() == {
        "in_canal": True, "beside_canal": True, "dry": False, "off_the_map": False, "pier": True,
    }
    assert not stops["wet_2012"].any()  # a dry year
    assert stops["in_area"].to_dict()["off_the_map"] is False


def test_route_segments_are_tested_along_their_length(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(observed_evac, "water_mask", _mask())
    segments = te.segment_shapes(_shapes(), analysis_crs=CRS)

    flagged = te.flag_satellite_segments(segments, years=(2011,), area=AREA)

    crossing = flagged[flagged["shape_id"] == "crossing"]
    # Segments run 0-100, 100-200, ... The canal is at 300-330: the third segment ends in it
    # and the fourth starts in it. Each is tested at its start, middle and end.
    assert crossing["wet_2011"].tolist() == [False, False, True, True, False, False]
    assert not flagged[flagged["shape_id"] == "dry_street"]["wet_2011"].any()


def test_summary_counts_stops_and_route_length_by_mode_and_year(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(observed_evac, "water_mask", _mask())
    stops = te.flag_satellite_stops(_stops(), years=(2011, 2012), area=AREA, analysis_crs=CRS)
    segments = te.flag_satellite_segments(te.segment_shapes(_shapes(), analysis_crs=CRS), years=(2011, 2012), area=AREA)

    rows = pd.DataFrame(te.summarise_satellite(stops, segments, years=(2011, 2012)))
    row = rows.set_index(["mode", "year"])

    # Bus: "in_canal" and "beside_canal" are inside the area; "off_the_map" is not counted.
    assert row.loc[("bus", 2011), ["stops", "stops_wet", "stops_wet_or_adjacent"]].tolist() == [2, 1, 2]
    assert row.loc[("bus", 2011), "stops_wet_share"] == pytest.approx(0.5)
    assert row.loc[("bus", 2011), ["route_km", "route_km_wet"]].tolist() == pytest.approx([0.6, 0.2])
    assert row.loc[("bus", 2011), ["shapes", "shapes_with_a_wet_segment"]].tolist() == [1, 1]
    # A stop served by two modes counts under each.
    assert row.loc[("metro", 2011), ["stops", "stops_wet", "stops_wet_or_adjacent"]].tolist() == [2, 0, 1]
    assert row.loc[("metro", 2011), "route_km_wet"] == pytest.approx(0.0)
    # Piers stand in water by design, so ferry is its own row and is never mixed in.
    assert row.loc[("ferry", 2011), ["stops", "stops_wet"]].tolist() == [1, 1]
    assert row.loc[("bus", 2012), "stops_wet"] == 0


def test_stops_wet_in_every_year_are_set_apart_as_permanent_water(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(observed_evac, "water_mask", _mask(wet_years=(2011, 2012)))

    stops = te.flag_satellite_stops(_stops(), years=(2011, 2012), area=AREA, analysis_crs=CRS).set_index("stop_id")

    assert stops["always_wet"].to_dict()["in_canal"] is True  # water in both years: not a flood
    assert stops["always_wet"].to_dict()["dry"] is False
    counts = te.always_wet_by_mode(stops.reset_index())
    assert counts == {"bus": 1, "ferry": 1}


# --------------------------------------------------------------------------
# mapped flood extents, inside the pilot areas only
# --------------------------------------------------------------------------

PILOTS = gpd.GeoDataFrame(
    {"area_id": ["pilot_west", "pilot_east"]},
    geometry=[box(X0, Y - 100, X0 + 200, Y + 100), box(X0 + 400, Y - 100, X0 + 600, Y + 100)],
    crs=CRS,
)
#: The 2011 extent covers the eastern half of pilot_west, the gap between the pilots, and far beyond.
EXTENTS = gpd.GeoDataFrame(
    {"year": [2011, 2010]},
    geometry=[box(X0 + 100, Y - 500, X0 + 390, Y + 500), box(X0 + 450, Y - 50, X0 + 550, Y + 50)],
    crs=CRS,
)


def test_mapped_extents_are_cut_to_the_pilot_areas_before_anything_is_tested() -> None:
    clipped = te.clip_extents_to_areas(EXTENTS, PILOTS)

    pilots = PILOTS.geometry.union_all()
    assert clipped.geometry.union_all().difference(pilots).area == pytest.approx(0.0)
    by = clipped.set_index(["area_id", "year"])
    # 2011 inside pilot_west: x 100..200 by y +-100 = 100 m x 200 m
    assert by.loc[("pilot_west", 2011)].geometry.area == pytest.approx(20000.0)
    assert ("pilot_east", 2011) not in by.index  # the 2011 extent stops at x = 390, short of pilot_east
    assert by.loc[("pilot_east", 2010)].geometry.area == pytest.approx(10000.0)


def test_a_stop_outside_the_pilots_is_never_tested_against_a_mapped_extent() -> None:
    """The mapped 2011 extent outside the pilot areas is held out (BKK-053 D1)."""
    stops = gpd.GeoDataFrame(
        {"stop_id": ["west_wet", "west_dry", "between_pilots", "east"], "modes": "bus", "served": True},
        geometry=[
            Point(X0 + 150, Y),  # in pilot_west, inside the 2011 extent
            Point(X0 + 50, Y),  # in pilot_west, outside it
            Point(X0 + 300, Y),  # inside the 2011 extent, in no pilot
            Point(X0 + 500, Y),  # in pilot_east, inside the 2010 extent only
        ],
        crs=CRS,
    )

    flagged = te.flag_mapped_stops(stops, te.clip_extents_to_areas(EXTENTS, PILOTS), PILOTS, years=(2010, 2011))

    by = flagged.set_index("stop_id")
    assert by["area_id"].to_dict() == {
        "west_wet": "pilot_west", "west_dry": "pilot_west", "between_pilots": None, "east": "pilot_east",
    }
    assert by.loc["west_wet", "mapped_wet_2011"] is True and by.loc["west_dry", "mapped_wet_2011"] is False
    assert by.loc["between_pilots", "mapped_wet_2011"] is None  # not False: it was not tested
    assert by.loc["between_pilots", "mapped_wet_2010"] is None
    assert by.loc["east", "mapped_wet_2010"] is True and by.loc["east", "mapped_wet_2011"] is False


def test_mapped_summary_reports_each_pilot_and_year(monkeypatch: pytest.MonkeyPatch) -> None:
    clipped = te.clip_extents_to_areas(EXTENTS, PILOTS)
    stops = gpd.GeoDataFrame(
        {"stop_id": ["a", "b", "c"], "modes": ["bus", "bus", "metro"], "served": True},
        geometry=[Point(X0 + 150, Y), Point(X0 + 50, Y), Point(X0 + 500, Y)],
        crs=CRS,
    )
    segments = te.segment_shapes(_shapes(), analysis_crs=CRS)

    flagged_stops = te.flag_mapped_stops(stops, clipped, PILOTS, years=(2010, 2011))
    flagged_segments = te.flag_mapped_segments(segments, clipped, PILOTS, years=(2010, 2011))
    rows = pd.DataFrame(te.summarise_mapped(flagged_stops, flagged_segments, years=(2010, 2011)))
    row = rows.set_index(["area_id", "mode", "year"])

    assert row.loc[("pilot_west", "bus", 2011), ["stops", "stops_wet"]].tolist() == [2, 1]
    # The crossing's first two segments (0-100, 100-200) have their middles in pilot_west.
    # The 2011 extent starts at x = 100: the first ends on it and the second lies in it.
    assert row.loc[("pilot_west", "bus", 2011), ["route_km", "route_km_wet"]].tolist() == pytest.approx([0.2, 0.2])
    assert row.loc[("pilot_east", "metro", 2010), ["stops", "stops_wet"]].tolist() == [1, 1]
    assert row.loc[("pilot_west", "bus", 2010), "stops_wet"] == 0
    assert set(rows["area_id"]) == {"pilot_west", "pilot_east"}  # nothing is reported outside the pilots
