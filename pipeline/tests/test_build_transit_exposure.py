"""Test for the build that writes the transit flood-exposure report.

A made-up feed, a made-up satellite mask, one made-up study area with two
pilot areas inside it, and a mapped extent that reaches outside both pilots.
"""

from __future__ import annotations

import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from rasterio.transform import from_origin
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import build_transit_exposure as builder  # noqa: E402
from bkkflow import observed_evac  # noqa: E402
from bkkflow.sources import transit_gtfs  # noqa: E402
from bkkflow.util import read_json, sha256_file, write_json  # noqa: E402
from test_transit_gtfs import _registry, _write_feed  # noqa: E402

# The made-up feed sits around longitude 100.495-100.52, latitude 13.72-13.745.
WEST, SOUTH, EAST, NORTH = 100.49, 13.715, 100.525, 13.75
PILOTS = {"pilot-a": (100.495, 13.715, 100.503, 13.725), "pilot-b": (100.508, 13.728, 100.513, 13.733)}
#: 2011 covers all of pilot-a and far beyond; 2010 lies in pilot-b; 2006 touches neither pilot.
EXTENTS = {
    2011: (100.48, 13.70, 100.505, 13.76),
    2010: (100.509, 13.729, 100.512, 13.732),
    2006: (100.515, 13.74, 100.52, 13.745),
}


def _water_mask(year: int):
    """Water in 2011 only, in the western third of the study area (it holds the pier and the interchange)."""
    mask = np.zeros((35, 35), dtype=bool)
    if year == 2011:
        mask[:, :12] = True
    return mask, from_origin(WEST, NORTH, 0.001, 0.001), "EPSG:4326"


def _utm(bounds: tuple[float, float, float, float]):
    return gpd.GeoSeries([box(*bounds)], crs="EPSG:4326").to_crs("EPSG:32647")


def _inputs(tmp_path: Path, *, extents: dict | None = None, pilots: dict | None = None) -> dict[str, Path]:
    curated, configs = tmp_path / "curated", tmp_path / "config"
    (curated / "aoi").mkdir(parents=True)
    (curated / "city" / "mitrearth").mkdir(parents=True)
    configs.mkdir()
    gpd.GeoDataFrame(geometry=[box(WEST, SOUTH, EAST, NORTH)], crs="EPSG:4326").to_parquet(
        curated / "aoi" / "bangkok-bma.parquet"
    )
    for pilot, bounds in PILOTS.items():
        (curated / "pilots" / pilot).mkdir(parents=True)
        stored = (pilots or PILOTS)[pilot]
        gpd.GeoDataFrame(geometry=[box(*stored)], crs="EPSG:4326").to_parquet(
            curated / "pilots" / pilot / "aoi.parquet"
        )
        # The config records the area the pilot is meant to have.
        area_km2 = float(_utm(bounds).area.iloc[0]) / 1e6
        write_json(configs / f"{pilot}.json", {"aoi": {"aoi_id": pilot, "area_km2": area_km2}})
    rows = extents or EXTENTS
    pd.DataFrame(
        {
            "year": [float(year) for year in rows],
            "geometry_wkt": [_utm(bounds).to_wkt().iloc[0] for bounds in rows.values()],
        }
    ).to_parquet(curated / "city" / "mitrearth" / "flood_extent_gistda.parquet")
    return {"curated_dir": curated, "pilot_config_dir": configs}


def _build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **inputs) -> dict:
    feed_path = _write_feed(tmp_path / "feed.zip")
    registry = _registry(feed_path)
    transit_gtfs.stage(feed_path=feed_path, out_dir=tmp_path / "staged", registry=registry)
    monkeypatch.setattr(observed_evac, "water_mask", _water_mask)
    monkeypatch.setattr(builder, "_satellite_inputs", lambda years: {str(year): {"sha256": "e" * 64} for year in years})
    return builder.build(
        staged_dir=tmp_path / "staged", registry=registry, pilot_ids=tuple(PILOTS), **_inputs(tmp_path, **inputs)
    )


def test_build_reports_satellite_exposure_citywide_and_mapped_exposure_in_pilots(tmp_path, monkeypatch) -> None:
    report = _build(tmp_path, monkeypatch)

    satellite = pd.DataFrame(report["satellite_water"]["by_mode"]).set_index(["mode", "year"])
    # In 2011 the western third is water: the pier (S4, 100.495) and the interchange (S1, 100.500).
    assert satellite.loc[("ferry", 2011), ["stops", "stops_wet"]].tolist() == [1, 1]
    assert satellite.loc[("bus", 2011), ["stops", "stops_wet"]].tolist() == [2, 1]
    assert satellite.loc[("metro", 2011), ["stops", "stops_wet"]].tolist() == [2, 1]
    assert satellite.loc[("bus", 2012), "stops_wet"] == 0
    # Nothing here is wet in every year, so all of the 2011 water is "not every year".
    assert satellite.loc[("bus", 2011), ["stops_wet_every_year", "stops_wet_not_every_year"]].tolist() == [0, 1]
    assert satellite.loc[("bus", 2011), "route_km_wet"] > 0
    assert satellite.loc[("bus", 2011), "route_km_wet_not_every_year"] == satellite.loc[("bus", 2011), "route_km_wet"]
    assert report["satellite_water"]["years"] == [2010, 2011, 2012, 2020]
    # 35 rows by 12 wet columns in 2011, and no water in the other years
    assert report["satellite_water"]["water_pixels_in_study_area"] == {"2010": 0, "2011": 420, "2012": 0, "2020": 0}
    assert {"2011", "2020"} <= set(report["satellite_water"]["year_notes"])

    mapped = pd.DataFrame(report["mapped_extents_in_pilots"]["by_area_and_mode"])
    assert set(mapped["area_id"]) <= set(PILOTS)
    wet_2011 = mapped[(mapped["year"] == 2011)].groupby("area_id")["stops_wet"].sum()
    assert wet_2011["pilot-a"] >= 1  # the interchange is in pilot-a, inside the 2011 extent
    assert wet_2011.get("pilot-b", 0) == 0  # the extent does not reach pilot-b
    assert report["mapped_extents_in_pilots"]["held_out_rule"].startswith("BKK-053 D1")


def test_build_writes_a_tracked_summary_and_untracked_tables(tmp_path, monkeypatch) -> None:
    report = _build(tmp_path, monkeypatch)

    city = tmp_path / "curated" / "city"
    assert read_json(city / "transit_flood_exposure.json") == report
    stops = gpd.read_parquet(city / "transit" / "stops.parquet")
    segments = gpd.read_parquet(city / "transit" / "segments.parquet")
    assert {"wet_2011", "near_wet_2011", "always_wet", "area_id", "mapped_wet_2011"} <= set(stops.columns)
    assert {"wet_share_2011", "wet_share_every_year", "mapped_wet_share_2011", "length_m"} <= set(segments.columns)
    # Outside the pilots, the mapped flag is missing, not False.
    outside = stops[stops["area_id"].isna()]
    assert len(outside) and outside["mapped_wet_2011"].isna().all()
    text = (city / "transit_flood_exposure.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in text and "not a model of service disruption" in text


def test_the_report_names_every_input_by_its_hash(tmp_path, monkeypatch) -> None:
    report = _build(tmp_path, monkeypatch)

    curated, staged = tmp_path / "curated", tmp_path / "staged"
    assert report["source"]["source_id"] == transit_gtfs.SOURCE_ID
    assert report["source"]["feed_sha256"] == sha256_file(tmp_path / "feed.zip")
    inputs = report["inputs"]
    assert inputs["staged_tables"] == {
        "stops": sha256_file(staged / "stops.parquet"), "shapes": sha256_file(staged / "shapes.parquet"),
    }
    assert inputs["study_area"]["sha256"] == sha256_file(curated / "aoi" / "bangkok-bma.parquet")
    assert set(inputs["pilot_areas"]) == set(PILOTS)
    assert inputs["pilot_areas"]["pilot-a"]["sha256"] == sha256_file(curated / "pilots" / "pilot-a" / "aoi.parquet")
    assert inputs["satellite_tiles"]["2011"] == {"sha256": "e" * 64}
    assert len(inputs["mapped_extents"]["sha256"]) == 64 and inputs["mapped_extents"]["years"] == [2006, 2010, 2011]
    assert report["network"]["shapes_left_out_as_broken"] == 0


def test_build_refuses_a_staged_feed_the_registry_does_not_pin(tmp_path, monkeypatch) -> None:
    feed_path = _write_feed(tmp_path / "feed.zip")
    transit_gtfs.stage(feed_path=feed_path, out_dir=tmp_path / "staged", registry=_registry(feed_path))

    with pytest.raises(ValueError, match="different file"):
        builder.build(
            staged_dir=tmp_path / "staged", registry=_registry(feed_path, pin="a" * 64),
            pilot_ids=tuple(PILOTS), **_inputs(tmp_path),
        )


def test_build_refuses_a_pilot_area_that_is_not_the_one_its_config_records(tmp_path, monkeypatch) -> None:
    """The pilot areas are the boundary of the held-out data, so a wrong one must not pass quietly."""
    citywide = {**PILOTS, "pilot-a": (WEST, SOUTH, EAST, NORTH)}

    with pytest.raises(ValueError, match="pilot-a.*config records"):
        _build(tmp_path, monkeypatch, pilots=citywide)
    assert not (tmp_path / "curated" / "city" / "transit_flood_exposure.json").exists()


def test_build_refuses_mapped_extents_that_lack_a_reported_year(tmp_path, monkeypatch) -> None:
    with pytest.raises(ValueError, match="2006"):
        _build(tmp_path, monkeypatch, extents={2011: EXTENTS[2011], 2010: EXTENTS[2010]})


def test_the_default_pilots_are_the_four_the_hold_out_rule_names() -> None:
    from bkkflow import observed_extent

    assert builder.PILOT_IDS == observed_extent.PILOT_AOIS and len(builder.PILOT_IDS) == 4
