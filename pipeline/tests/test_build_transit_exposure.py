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
from bkkflow.util import read_json, write_json  # noqa: E402
from test_transit_gtfs import _registry, _write_feed  # noqa: E402

# The made-up feed sits around longitude 100.495-100.52, latitude 13.72-13.745.
WEST, SOUTH, EAST, NORTH = 100.49, 13.715, 100.525, 13.75


def _water_mask(year: int):
    """Water in 2011 only, in the western third of the study area (it holds the pier and the interchange)."""
    mask = np.zeros((35, 35), dtype=bool)
    if year == 2011:
        mask[:, :12] = True
    return mask, from_origin(WEST, NORTH, 0.001, 0.001), "EPSG:4326"


def _curated(tmp_path: Path) -> Path:
    curated = tmp_path / "curated"
    (curated / "aoi").mkdir(parents=True)
    (curated / "city" / "mitrearth").mkdir(parents=True)
    gpd.GeoDataFrame(geometry=[box(WEST, SOUTH, EAST, NORTH)], crs="EPSG:4326").to_parquet(
        curated / "aoi" / "bangkok-bma.parquet"
    )
    for pilot, bounds in (("pilot-a", (100.495, 13.715, 100.503, 13.725)), ("pilot-b", (100.508, 13.728, 100.513, 13.733))):
        (curated / "pilots" / pilot).mkdir(parents=True)
        gpd.GeoDataFrame(geometry=[box(*bounds)], crs="EPSG:4326").to_parquet(curated / "pilots" / pilot / "aoi.parquet")
    # A 2011 mapped extent over all of pilot-a and far beyond; nothing in pilot-b.
    extent = gpd.GeoSeries([box(100.48, 13.70, 100.505, 13.76)], crs="EPSG:4326").to_crs("EPSG:32647")
    pd.DataFrame({"year": [2011.0], "geometry_wkt": extent.to_wkt().to_numpy()}).to_parquet(
        curated / "city" / "mitrearth" / "flood_extent_gistda.parquet"
    )
    write_json(curated / "city" / "mitrearth" / "provenance.json", {"written_at": "2026-01-01T00:00:00+00:00"})
    return curated


def _build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    feed_path = _write_feed(tmp_path / "feed.zip")
    registry = _registry(feed_path)
    transit_gtfs.stage(feed_path=feed_path, out_dir=tmp_path / "staged", registry=registry)
    monkeypatch.setattr(observed_evac, "water_mask", _water_mask)
    monkeypatch.setattr(builder, "_satellite_inputs", lambda years: {str(year): {"sha256": "e" * 64} for year in years})
    return builder.build(
        staged_dir=tmp_path / "staged", curated_dir=_curated(tmp_path), registry=registry,
        pilot_ids=("pilot-a", "pilot-b"),
    )


def test_build_reports_satellite_exposure_citywide_and_mapped_exposure_in_pilots(tmp_path, monkeypatch) -> None:
    report = _build(tmp_path, monkeypatch)

    satellite = pd.DataFrame(report["satellite_water"]["by_mode"]).set_index(["mode", "year"])
    # In 2011 the western third is water: the pier (S4, 100.495) and the interchange (S1, 100.500).
    assert satellite.loc[("ferry", 2011), ["stops", "stops_wet"]].tolist() == [1, 1]
    assert satellite.loc[("bus", 2011), ["stops", "stops_wet"]].tolist() == [2, 1]
    assert satellite.loc[("metro", 2011), ["stops", "stops_wet"]].tolist() == [2, 1]
    assert satellite.loc[("bus", 2012), "stops_wet"] == 0
    assert satellite.loc[("bus", 2011), "route_km_wet"] > 0
    assert report["satellite_water"]["years"] == [2010, 2011, 2012, 2020]

    mapped = pd.DataFrame(report["mapped_extents_in_pilots"]["by_area_and_mode"])
    assert set(mapped["area_id"]) <= {"pilot-a", "pilot-b"}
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
    assert {"wet_2011", "mapped_wet_2011", "length_m"} <= set(segments.columns)
    # Outside the pilots, the mapped flag is missing, not False.
    outside = stops[stops["area_id"].isna()]
    assert len(outside) and outside["mapped_wet_2011"].isna().all()
    assert report["source"]["source_id"] == transit_gtfs.SOURCE_ID
    assert report["source"]["feed_sha256"] == read_json(tmp_path / "staged" / "provenance.json")["inputs"]["feed"]["sha256"]
    assert report["inputs"]["satellite_tiles"]["2011"] == {"sha256": "e" * 64}
    assert len(report["inputs"]["mapped_extents"]["sha256"]) == 64
    text = (city / "transit_flood_exposure.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in text and "not a model of service disruption" in text


def test_build_refuses_a_staged_feed_the_registry_does_not_pin(tmp_path, monkeypatch) -> None:
    feed_path = _write_feed(tmp_path / "feed.zip")
    transit_gtfs.stage(feed_path=feed_path, out_dir=tmp_path / "staged", registry=_registry(feed_path))

    with pytest.raises(ValueError, match="different file"):
        builder.build(
            staged_dir=tmp_path / "staged", curated_dir=_curated(tmp_path),
            registry=_registry(feed_path, pin="a" * 64), pilot_ids=("pilot-a",),
        )
