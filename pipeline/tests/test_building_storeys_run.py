"""A pilot run that names the BMA storey source carries it end to end.

The source is opt-in: a run without ``building_storeys`` in its configuration
is covered by test_pilot_publication and must not change.
"""

from __future__ import annotations

import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bkkflow import runner  # noqa: E402
from bkkflow.sources import bma_buildings  # noqa: E402
from bkkflow.sources.registry import SourceRegistry  # noqa: E402
from bkkflow.util import DATA_DIR, read_json, sha256_file, write_json  # noqa: E402
from test_pilot_publication import pilot_inputs  # noqa: E402,F401  (pytest fixture)

PILOT = "khlong-san-district"


def _stage_reference(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """Reference buildings under the fixture pilot's footprints.

    One building under each of the first two footprints, and two buildings of
    unknown storeys (recorded as 0) side by side under the third.
    """
    first, second, third = (
        gpd.GeoSeries([box(x, 13.7201, x + 0.0001, 13.7202)], crs=4326).to_crs("EPSG:32647").iloc[0]
        for x in (100.500, 100.501, 100.502)
    )
    x0, y0, x1, y1 = third.bounds
    cut = x0 + 0.6 * (x1 - x0)
    shapes = gpd.GeoSeries([first, second, box(x0, y0, cut, y1), box(cut, y0, x1, y1)], crs="EPSG:32647")
    source = tmp_path / "bma_source"
    source.mkdir()
    gpd.GeoDataFrame(geometry=shapes).to_file(source / "polygons.shp")
    pd.DataFrame(
        {
            "BL_NSTOREY": [2, 5, 0, 0],
            "BL_USE": ["1100", "4120", "9998", "9998"],
            "BL_MATL": ["1", "2", "9", "9"],
            "Shape_Area": shapes.area.to_numpy(),
            "xcoord": shapes.centroid.x.to_numpy(),
            "ycoord": shapes.centroid.y.to_numpy(),
        }
    ).to_csv(source / "table.csv", index=False, encoding="utf-8-sig")
    staged = tmp_path / "staged_bma"
    pins = {
        "polygons": sha256_file(source / "polygons.shp"),
        "polygons_shx": sha256_file(source / "polygons.shx"),
        "polygons_prj": sha256_file(source / "polygons.prj"),
        "table": sha256_file(source / "table.csv"),
    }
    bma_buildings.stage(
        polygons_path=source / "polygons.shp", table_path=source / "table.csv",
        out_dir=staged, registry=_registry_pinning(pins),
    )
    return staged, pins


def _registry_pinning(pins: dict[str, str]) -> SourceRegistry:
    payload = read_json(DATA_DIR / "source-registry.json")
    for item in payload["sources"]:
        if item["source_id"] == bma_buildings.SOURCE_ID:
            item["input_sha256"] = pins
    return SourceRegistry(payload)


def _name_the_source(tmp_path: Path) -> None:
    config = tmp_path / "config" / "pilots" / f"{PILOT}.json"
    pilot = read_json(config)
    pilot["building_storeys"] = {"source_id": bma_buildings.SOURCE_ID}
    write_json(config, pilot)


def test_pilot_naming_the_storey_source_publishes_it(pilot_inputs, tmp_path, monkeypatch):  # noqa: F811
    staged, pins = _stage_reference(tmp_path)
    _name_the_source(tmp_path)
    monkeypatch.setattr(bma_buildings, "STAGED_PATH", staged)
    monkeypatch.setattr(runner, "load_registry", lambda: _registry_pinning(pins))

    result = runner.execute_run(pilot_id=PILOT, flood_enabled=False, max_agents=10)

    run = Path(result["run_dir"])
    assert result["validation_passed"]
    manifest = read_json(run / "manifest.json")
    assert runner.manifest_module.validate_manifest(manifest) == []
    versions = {source["source_id"]: source for source in manifest["source_versions"]}
    assert set(versions) == {
        "geofabrik-thailand-osm-20261009",
        "worldpop-global-2000-2020-tha-100m",
        bma_buildings.SOURCE_ID,
    }
    storeys = versions[bma_buildings.SOURCE_ID]
    assert storeys["content_sha256"] == sha256_file(staged / "buildings.parquet")
    assert storeys["request_parameters"]["role"] == "building_storeys"
    assert storeys["request_parameters"]["input_sha256"] == pins

    table = pd.read_parquet(run / "buildings.parquet").set_index("osm_id")
    assert table.loc["101", "bma_storeys"] == 2.0
    assert table.loc["102", "bma_storeys"] == 5.0
    assert pd.isna(table.loc["103", "bma_storeys"])  # the buildings there have unknown storeys
    # Run statistics never call the permitted source approved.
    statuses = {source["source_id"]: source["status"] for source in read_json(run / "stats.json")["sources"]}
    assert statuses == {
        "geofabrik-thailand-osm-20261009": "approved",
        "worldpop-global-2000-2020-tha-100m": "approved",
        bma_buildings.SOURCE_ID: "permitted",
    }
    # The fixture footprints carry a tagged height, which still outranks storeys.
    assert (table["height_source"] == "osm_height").all()
    warnings = " ".join(read_json(run / "run_state.json").get("warnings", []) + manifest.get("warnings", []))
    assert "BMA" in warnings and "3.0 m" in warnings


def test_pilot_refuses_a_reference_staged_from_other_files(pilot_inputs, tmp_path, monkeypatch):  # noqa: F811
    staged, _ = _stage_reference(tmp_path)
    _name_the_source(tmp_path)
    monkeypatch.setattr(bma_buildings, "STAGED_PATH", staged)
    monkeypatch.setattr(
        runner, "load_registry", lambda: _registry_pinning(
            {"polygons": "a" * 64, "polygons_shx": "c" * 64, "polygons_prj": "d" * 64, "table": "b" * 64}
        )
    )

    with pytest.raises(ValueError, match="different files"):
        runner.execute_run(pilot_id=PILOT, flood_enabled=False, max_agents=10)


def test_pilot_naming_the_source_fails_when_nothing_is_staged(pilot_inputs, tmp_path, monkeypatch):  # noqa: F811
    _name_the_source(tmp_path)
    monkeypatch.setattr(bma_buildings, "STAGED_PATH", tmp_path / "nothing_here")

    with pytest.raises(FileNotFoundError, match="stage_bma_buildings"):
        runner.execute_run(pilot_id=PILOT, flood_enabled=False, max_agents=10)


def test_city_run_takes_its_storey_reference_from_the_same_gate() -> None:
    import inspect

    from bkkflow import city_runner

    # The gate itself (resolve_for_run, stats_source_entry) is tested by behaviour in
    # test_bma_buildings. A whole city run needs the staged city inputs, so this
    # only checks the city run goes through that gate and uses what it returns.
    source = inspect.getsource(city_runner.execute_city_run)
    assert "bma_buildings.resolve_for_run(config, registry=load_registry())" in source
    assert "storey_reference=storey_reference" in source
    assert "source_versions.append(storey_version)" in source
    assert "bma_buildings.stats_source_entry(storey_version" in source


def test_agreement_build_reports_coverage_with_and_without_the_reference(tmp_path):
    import build_storey_agreement

    staged, pins = _stage_reference(tmp_path)
    curated = tmp_path / "curated_city"
    (curated / "city").mkdir(parents=True)
    (curated / "aoi").mkdir()
    gpd.GeoDataFrame(
        {"osm_id": ["101", "102", "103"], "building": ["yes"] * 3,
         "height": [None, None, None], "building:levels": ["2", "3", None]},
        geometry=[box(x, 13.7201, x + 0.0001, 13.7202) for x in (100.500, 100.501, 100.502)], crs=4326,
    ).to_parquet(curated / "city" / "buildings.parquet")
    gpd.GeoDataFrame(geometry=[box(100.4995, 13.7195, 100.5025, 13.7215)], crs=4326).to_parquet(
        curated / "aoi" / "bangkok-bma.parquet"
    )
    write_json(curated / "city" / "provenance.json", {"source_id": "made-up-osm", "content_sha256": "c" * 64})

    report = build_storey_agreement.build(
        curated_dir=curated, staged_dir=staged, registry=_registry_pinning(pins)
    )

    # Reference storeys are 2 and 5 under the first two footprints; OSM says 2 and 3.
    assert report["height_coverage_without_reference"]["coverage_share"] == pytest.approx(2 / 3, abs=1e-4)
    assert report["height_coverage_with_reference"]["derived_from_bma_storeys"] == 2
    assert report["height_coverage_with_reference"]["derived_from_levels"] == 0
    agreement = report["agreement_with_osm_levels"]
    assert agreement["compared"] == 2
    assert agreement["exact_share"] == 0.5
    assert agreement["mean_difference"] == pytest.approx(1.0)
    assert report["storey_source"]["source_id"] == bma_buildings.SOURCE_ID
    # The third footprint sits over two buildings of unknown storeys: several, but not differing.
    assert report["footprints_over_several_reference_buildings"] == 1
    assert report["of_those_with_differing_storeys"] == 0
    assert report["footprint_source"]["source_id"] == "made-up-osm"


# --------------------------------------------------------------------------
# which tracked configurations name the source (North, 24 December 2026)
# --------------------------------------------------------------------------

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


def test_the_city_configuration_names_the_bma_storey_source() -> None:
    from bkkflow.sources.registry import load_registry

    city = read_json(CONFIG_DIR / "pilot.city.json")

    assert bma_buildings.configured_source_id(city) == bma_buildings.SOURCE_ID
    assert city["building_storeys"]["decided_by"] == "North"
    # The source it names is usable through the permitted gate only, and is pinned.
    source = load_registry().get(bma_buildings.SOURCE_ID)
    assert source.is_usable and not source.is_approved
    assert set(source.raw["input_sha256"]) == set(bma_buildings.PINNED_INPUTS)


def test_no_pilot_configuration_names_a_storey_source() -> None:
    """The released pilot areas keep their inputs; only the city run was switched on."""
    pilots = [CONFIG_DIR / "pilot.json", *sorted((CONFIG_DIR / "pilots").glob("*.json"))]

    assert len(pilots) >= 5
    for path in pilots:
        assert bma_buildings.configured_source_id(read_json(path)) is None, path.name
