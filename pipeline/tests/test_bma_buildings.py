"""Tests for staging the BMA building footprints and storeys.

The source ships polygons without attributes and an attribute table in another
row order, so the join is by location and footprint area. Every fixture here is
made up; no real building record is used.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bkkflow.sources import bma_buildings  # noqa: E402


# --------------------------------------------------------------------------
# storey cleaning
# --------------------------------------------------------------------------


def test_clean_storeys_keeps_one_to_one_hundred_and_nulls_the_rest() -> None:
    raw = pd.Series([1, 2, 0, 9998, 100, 101, None, 88])

    storeys, counts = bma_buildings.clean_storeys(raw)

    assert storeys.tolist()[:2] == [1.0, 2.0]
    assert storeys.isna().tolist() == [False, False, True, True, False, True, True, False]
    assert storeys.iloc[4] == 100.0 and storeys.iloc[7] == 88.0
    assert counts == {"usable": 4, "zero": 1, "out_of_range": 2, "missing": 1}


def test_clean_storeys_never_invents_a_value_for_text() -> None:
    storeys, counts = bma_buildings.clean_storeys(pd.Series(["3", "n/a", ""]))

    assert storeys.iloc[0] == 3.0
    assert storeys.iloc[1:].isna().all()
    assert counts == {"usable": 1, "zero": 0, "out_of_range": 0, "missing": 2}


# --------------------------------------------------------------------------
# joining polygons to the attribute table
# --------------------------------------------------------------------------

import geopandas as gpd  # noqa: E402
from shapely.geometry import Polygon, box  # noqa: E402

CRS = "EPSG:32647"

# An L-shaped footprint: its centroid lies outside the shape, as happens with
# real concave buildings. Area = 20 x 2 + 2 x 18 = 76 m2.
L_SHAPE = Polygon([(40, 0), (60, 0), (60, 2), (42, 2), (42, 20), (40, 20)])


def _polygons() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        geometry=[
            box(0, 0, 10, 10),  # 0: square, 100 m2
            box(20, 0, 30, 5),  # 1: rectangle, 50 m2
            L_SHAPE,  # 2: concave, 76 m2
            box(100, 100, 104, 104),  # 3: no table row describes it
        ],
        crs=CRS,
    )


def _table() -> pd.DataFrame:
    """Rows in a different order from the polygons, as in the source."""
    centroid = L_SHAPE.centroid
    return pd.DataFrame(
        [
            # the concave building: coordinate is the centroid, outside the shape
            {"BL_NSTOREY": 4, "BL_USE": "4120", "BL_MATL": "1", "BL_DISTRIC": "c", "Shape_Area": 76.0, "xcoord": centroid.x, "ycoord": centroid.y},
            # the rectangle
            {"BL_NSTOREY": 2, "BL_USE": "1100", "BL_MATL": "2", "BL_DISTRIC": "b", "Shape_Area": 50.0, "xcoord": 25.0, "ycoord": 2.5},
            # sits inside the square but describes some other footprint (area differs)
            {"BL_NSTOREY": 9, "BL_USE": "9998", "BL_MATL": "9", "BL_DISTRIC": "x", "Shape_Area": 55.0, "xcoord": 5.0, "ycoord": 5.0},
            # the square
            {"BL_NSTOREY": 1, "BL_USE": "1100", "BL_MATL": "1", "BL_DISTRIC": "a", "Shape_Area": 100.0, "xcoord": 5.0, "ycoord": 5.0},
        ]
    )


def test_join_matches_by_location_and_area_not_by_row_order() -> None:
    joined, report = bma_buildings.join_polygons_to_table(_polygons(), _table())

    by_area = joined.set_index("footprint_m2")
    assert by_area.loc[100.0, "storeys"] == 1.0
    assert by_area.loc[50.0, "storeys"] == 2.0
    assert by_area.loc[76.0, "storeys"] == 4.0
    assert by_area.loc[76.0, "use_code"] == "4120"
    assert len(joined) == 3
    assert str(joined.crs) == CRS


def test_join_recovers_a_concave_building_whose_coordinate_falls_outside_it() -> None:
    assert not L_SHAPE.contains(L_SHAPE.centroid)  # the fixture really is the hard case

    joined, report = bma_buildings.join_polygons_to_table(_polygons(), _table())

    concave = joined[joined["footprint_m2"] == 76.0].iloc[0]
    assert concave["join_method"] == "near"
    assert report["matched_inside"] == 2
    assert report["matched_near"] == 1


def test_join_reports_what_it_could_not_match() -> None:
    joined, report = bma_buildings.join_polygons_to_table(_polygons(), _table())

    assert report["polygons"] == 4
    assert report["table_rows"] == 4
    assert report["rows_matched"] == 3
    assert report["rows_unmatched"] == 1  # the 55 m2 row describes no polygon here
    assert report["polygons_without_row"] == 1
    assert report["buildings"] == 3
    assert 9.0 not in joined["storeys"].tolist()


def test_rows_sharing_a_polygon_keep_storeys_only_when_they_agree() -> None:
    table = _table()
    square = table[table["Shape_Area"] == 100.0]
    rectangle = table[table["Shape_Area"] == 50.0]
    agreeing = square.copy()  # same storeys as the first square row
    conflicting = rectangle.assign(BL_NSTOREY=7)  # disagrees with the first rectangle row
    table = pd.concat([table, agreeing, conflicting], ignore_index=True)

    joined, report = bma_buildings.join_polygons_to_table(_polygons(), table)

    by_area = joined.set_index("footprint_m2")
    assert len(joined) == 3
    assert by_area.loc[100.0, "storeys"] == 1.0
    assert pd.isna(by_area.loc[50.0, "storeys"])  # 2 against 7: unknown, not a guess
    assert report["rows_sharing_a_polygon"] == 4
    assert report["polygons_with_conflicting_storeys"] == 1
    # The storey counts describe the buildings written, so the conflict is not "usable".
    assert report["storeys"]["usable"] == 2
    assert report["storeys"]["conflicting"] == 1


def test_join_sets_code_values_aside_as_unknown_storeys() -> None:
    table = _table()
    table.loc[table["Shape_Area"] == 100.0, "BL_NSTOREY"] = 9998

    joined, report = bma_buildings.join_polygons_to_table(_polygons(), table)

    square = joined[joined["footprint_m2"] == 100.0].iloc[0]
    assert pd.isna(square["storeys"])
    assert square["storeys_raw"] == 9998
    assert report["storeys"]["out_of_range"] == 1


def test_near_match_goes_to_the_nearest_same_area_building_not_the_first() -> None:
    """Identical neighbouring buildings: each row belongs to the one it sits beside."""
    twin = Polygon([(x + 30, y) for x, y in L_SHAPE.exterior.coords])
    polygons = gpd.GeoDataFrame(geometry=[L_SHAPE, twin], crs=CRS)
    rows = []
    for shape, storeys in ((twin, 5), (L_SHAPE, 2)):  # table order reversed from polygon order
        rows.append({"BL_NSTOREY": storeys, "BL_USE": "1100", "BL_MATL": "1", "Shape_Area": 76.0,
                     "xcoord": shape.centroid.x, "ycoord": shape.centroid.y})

    joined, report = bma_buildings.join_polygons_to_table(polygons, pd.DataFrame(rows))

    by_x = joined.assign(x=joined.geometry.bounds["minx"]).set_index("x")
    assert by_x.loc[40.0, "storeys"] == 2.0
    assert by_x.loc[70.0, "storeys"] == 5.0
    assert report["polygons_with_conflicting_storeys"] == 0
    assert report["rows_with_several_near_candidates"] == 2


def test_a_row_without_a_usable_coordinate_is_counted_not_fatal() -> None:
    table = _table()
    table["xcoord"] = table["xcoord"].astype(object)
    table.loc[table["Shape_Area"] == 50.0, "xcoord"] = "not a number"

    joined, report = bma_buildings.join_polygons_to_table(_polygons(), table)

    assert report["rows_without_coordinates"] == 1
    assert 50.0 not in joined["footprint_m2"].tolist()
    assert len(joined) == 2


def test_a_code_column_never_carries_free_text() -> None:
    """A row shifted by a stray comma can put a name or address in a code column."""
    table = _table()
    table.loc[table["Shape_Area"] == 100.0, "BL_USE"] = "12 Secret Road"
    table.loc[table["Shape_Area"] == 50.0, "BL_MATL"] = "SecretName"

    joined, report = bma_buildings.join_polygons_to_table(_polygons(), table)

    by_area = joined.set_index("footprint_m2")
    assert by_area.loc[100.0, "use_code"] is None
    assert by_area.loc[50.0, "material_code"] is None
    assert by_area.loc[76.0, "use_code"] == "4120"  # a real code is kept
    assert report["invalid_codes"] == {"use_code": 1, "material_code": 1}
    assert "Secret" not in joined.drop(columns="geometry").to_csv()


# --------------------------------------------------------------------------
# staging: only the allowed columns, behind the usable gate, with provenance
# --------------------------------------------------------------------------

from bkkflow.sources.registry import LicenceGateError, SourceRegistry  # noqa: E402
from bkkflow.util import read_json, sha256_file  # noqa: E402

IDENTIFYING_FIELDS = (
    "BL_NAME", "BL_SUBNAME", "BL_HOUSENU", "BL_VILLNUM", "BL_VILLAGE",
    "BL_ROAD", "BL_SOI", "BL_POSTCOD", "BL_ADDRESS",
)


def _pins(polygons_path: Path, table_path: Path) -> dict[str, str]:
    return {
        "polygons": sha256_file(polygons_path),
        "polygons_shx": sha256_file(polygons_path.with_suffix(".shx")),
        "polygons_prj": sha256_file(polygons_path.with_suffix(".prj")),
        "table": sha256_file(table_path),
    }


def _registry(status: str = "permitted", pins: dict[str, str] | None = None) -> SourceRegistry:
    payload = _registry_payload(status)
    if pins is not None:
        payload["sources"][0]["input_sha256"] = pins
    return SourceRegistry(payload)


def _stage(tmp_path: Path, *, status: str = "permitted") -> tuple[Path, SourceRegistry, Path, Path]:
    """Stage the made-up source with a registry that pins exactly those files."""
    polygons_path, table_path = _write_source(tmp_path)
    registry = _registry(status, _pins(polygons_path, table_path))
    out_dir = tmp_path / "staged"
    bma_buildings.stage(polygons_path=polygons_path, table_path=table_path, out_dir=out_dir, registry=registry)
    return out_dir, registry, polygons_path, table_path


def _write_source(folder: Path) -> tuple[Path, Path]:
    """A made-up source: attribute-free polygons and a table with extra fields."""
    polygons_path = folder / "polygons.shp"
    _polygons().to_file(polygons_path)
    table = _table()
    table.insert(0, "OBJECTID", [7, 7, 8, 9])  # repeats, as in the source
    for field in IDENTIFYING_FIELDS:
        table[field] = "SECRET-" + field
    table_path = folder / "table.csv"
    table.to_csv(table_path, index=False, encoding="utf-8-sig")
    return polygons_path, table_path


def test_the_column_list_holds_no_identifying_field() -> None:
    assert set(bma_buildings.TABLE_COLUMNS) == {
        "BL_NSTOREY", "BL_USE", "BL_MATL", "Shape_Area", "xcoord", "ycoord",
    }
    assert not set(bma_buildings.TABLE_COLUMNS) & set(IDENTIFYING_FIELDS)


def test_read_table_never_loads_names_or_addresses(tmp_path: Path) -> None:
    _, table_path = _write_source(tmp_path)

    table = bma_buildings.read_table(table_path)

    assert list(table.columns) == list(bma_buildings.TABLE_COLUMNS)
    assert "SECRET" not in table.to_csv()
    assert table["BL_USE"].tolist() == ["4120", "1100", "9998", "1100"]  # codes stay text


def test_read_polygons_asks_the_reader_for_geometry_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Attributes beside the polygons (a .dbf) must never be materialised."""
    polygons_path = tmp_path / "with_names.shp"
    _polygons().assign(BL_NAME="SECRET-NAME").to_file(polygons_path)
    asked: dict = {}
    real = bma_buildings.pyogrio.read_dataframe

    def spy(path, **kwargs):
        asked.update(kwargs)
        return real(path, **kwargs)

    monkeypatch.setattr(bma_buildings.pyogrio, "read_dataframe", spy)

    polygons = bma_buildings.read_polygons(polygons_path)

    assert asked["columns"] == []
    assert list(polygons.columns) == ["geometry"]
    assert len(polygons) == 4


def test_stage_refuses_polygons_in_another_crs(tmp_path: Path) -> None:
    """A swapped .prj would move every building; the source is EPSG:32647."""
    polygons_path = tmp_path / "polygons.shp"
    _polygons().set_crs("EPSG:3857", allow_override=True).to_file(polygons_path)
    table_path = tmp_path / "table.csv"
    _table().to_csv(table_path, index=False, encoding="utf-8-sig")

    with pytest.raises(ValueError, match="EPSG:32647"):
        bma_buildings.stage(
            polygons_path=polygons_path, table_path=table_path, out_dir=tmp_path / "staged",
            registry=_registry(pins=_pins(polygons_path, table_path)),
        )


def test_stage_refuses_a_registry_that_does_not_pin_every_input(tmp_path: Path) -> None:
    polygons_path, table_path = _write_source(tmp_path)
    partial = {"polygons": sha256_file(polygons_path)}

    for pins in (None, partial):
        with pytest.raises(ValueError, match="must pin"):
            bma_buildings.stage(
                polygons_path=polygons_path, table_path=table_path, out_dir=tmp_path / "staged",
                registry=_registry(pins=pins),
            )
    assert not (tmp_path / "staged" / "buildings.parquet").exists()


def test_stage_refuses_a_changed_projection_file(tmp_path: Path) -> None:
    polygons_path, table_path = _write_source(tmp_path)
    pins = _pins(polygons_path, table_path)
    with open(polygons_path.with_suffix(".prj"), "a", encoding="utf-8") as handle:
        handle.write(" ")

    with pytest.raises(ValueError, match="different files"):
        bma_buildings.stage(
            polygons_path=polygons_path, table_path=table_path, out_dir=tmp_path / "staged",
            registry=_registry(pins=pins),
        )


def test_stage_writes_the_reference_and_its_provenance(tmp_path: Path) -> None:
    out_dir, registry, polygons_path, table_path = _stage(tmp_path)
    provenance = read_json(out_dir / "provenance.json")

    staged = gpd.read_parquet(out_dir / "buildings.parquet")
    assert len(staged) == 3
    assert sorted(staged["storeys"].tolist()) == [1.0, 2.0, 4.0]
    assert not [column for column in staged.columns if column.startswith("BL_")]
    assert "SECRET" not in staged.drop(columns="geometry").to_csv()

    saved = read_json(out_dir / "provenance.json")
    assert saved == provenance
    assert saved["source_id"] == bma_buildings.SOURCE_ID
    assert saved["status"] == "permitted"
    assert "No written licence on file" in saved["licence_snapshot"]
    assert saved["permission_basis"] == "Made-up fixture permission."
    assert saved["inputs"]["polygons"]["sha256"] == sha256_file(polygons_path)
    assert saved["inputs"]["polygons_prj"]["sha256"] == sha256_file(polygons_path.with_suffix(".prj"))
    assert saved["inputs"]["polygons_shx"]["sha256"] == sha256_file(polygons_path.with_suffix(".shx"))
    assert saved["inputs"]["table"]["sha256"] == sha256_file(table_path)
    assert "district" not in staged.columns
    assert saved["inputs"]["table"]["file"] == "table.csv"  # a name, never a machine path
    assert saved["output"]["sha256"] == sha256_file(out_dir / "buildings.parquet")
    assert saved["output"]["rows"] == 3
    assert saved["join"]["polygons_without_row"] == 1
    assert saved["columns_read"] == list(bma_buildings.TABLE_COLUMNS)
    assert str(tmp_path) not in (out_dir / "provenance.json").read_text(encoding="utf-8")


@pytest.mark.parametrize("status", ["verify", "rejected"])
def test_stage_refuses_a_source_the_registry_does_not_allow(tmp_path: Path, status: str) -> None:
    polygons_path, table_path = _write_source(tmp_path)
    out_dir = tmp_path / "staged"

    with pytest.raises(LicenceGateError):
        bma_buildings.stage(
            polygons_path=polygons_path, table_path=table_path, out_dir=out_dir,
            registry=_registry(status, _pins(polygons_path, table_path)),
        )

    assert not (out_dir / "buildings.parquet").exists()


def test_load_staged_returns_the_reference_with_its_provenance(tmp_path: Path) -> None:
    out_dir, _, _, _ = _stage(tmp_path)

    reference, provenance = bma_buildings.load_staged(out_dir)

    assert len(reference) == 3
    assert reference.crs.to_epsg() == 32647
    assert provenance["output"]["rows"] == 3
    assert provenance["output"]["crs"] == CRS


def test_load_staged_rejects_a_file_changed_after_staging(tmp_path: Path) -> None:
    out_dir, _, _, _ = _stage(tmp_path)
    with open(out_dir / "buildings.parquet", "ab") as handle:
        handle.write(b"tampered")

    with pytest.raises(ValueError, match="changed since it was staged"):
        bma_buildings.load_staged(out_dir)


def test_load_staged_says_when_nothing_is_staged(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="stage_bma_buildings"):
        bma_buildings.load_staged(tmp_path / "missing")


def test_command_line_stages_the_files_the_registry_allows(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import stage_bma_buildings

    polygons_path, table_path = _write_source(tmp_path)
    out_dir = tmp_path / "staged"
    pinned = _registry(pins=_pins(polygons_path, table_path))  # a registry for the made-up files
    monkeypatch.setattr(bma_buildings, "load_registry", lambda: pinned)

    code = stage_bma_buildings.main(
        ["--polygons", str(polygons_path), "--table", str(table_path), "--out-dir", str(out_dir)]
    )

    assert code == 0
    assert '"rows": 3' in capsys.readouterr().out
    assert (out_dir / "buildings.parquet").is_file()


def test_command_line_refuses_files_the_project_registry_does_not_pin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import stage_bma_buildings

    polygons_path, table_path = _write_source(tmp_path)
    out_dir = tmp_path / "staged"

    code = stage_bma_buildings.main(
        ["--polygons", str(polygons_path), "--table", str(table_path), "--out-dir", str(out_dir)]
    )

    assert code == 1
    assert "different files" in capsys.readouterr().err
    assert not (out_dir / "buildings.parquet").exists()


def test_command_line_reports_a_missing_file_without_a_traceback(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import stage_bma_buildings

    code = stage_bma_buildings.main(
        ["--polygons", str(tmp_path / "none.shp"), "--table", str(tmp_path / "none.csv"), "--out-dir", str(tmp_path / "o")]
    )

    assert code == 1
    assert "staging failed" in capsys.readouterr().err


# --------------------------------------------------------------------------
# handing the staged reference to a run
# --------------------------------------------------------------------------


def _staged(tmp_path: Path) -> tuple[Path, SourceRegistry]:
    """Stage the made-up source and return the registry that pins its files."""
    out_dir, registry, _, _ = _stage(tmp_path)
    return out_dir, registry


def _registry_payload(status: str) -> dict:
    return {
        "registry_version": "test",
        "country": "Thailand",
        "sources": [
            {
                "source_id": bma_buildings.SOURCE_ID,
                "agency": "Test agency",
                "licence": "No written licence on file",
                "attribution": "Test agency",
                "permission_basis": "Made-up fixture permission.",
                "status": status,
            }
        ],
    }


def test_a_run_configuration_names_the_storey_source_or_none() -> None:
    assert bma_buildings.configured_source_id({"building_storeys": {"source_id": "x"}}) == "x"
    assert bma_buildings.configured_source_id({"aoi": {}}) is None
    assert bma_buildings.configured_source_id({"building_storeys": None}) is None


def test_reference_for_run_returns_storeys_and_a_manifest_entry(tmp_path: Path) -> None:
    staged_dir, registry = _staged(tmp_path)

    reference, entry = bma_buildings.reference_for_run(
        bma_buildings.SOURCE_ID, registry=registry, staged_dir=staged_dir
    )

    assert sorted(reference["storeys"].tolist()) == [1.0, 2.0, 4.0]
    assert {"storeys", "use_code", "material_code", "geometry"} <= set(reference.columns)
    assert set(entry) == {"source_id", "retrieved_at", "content_sha256", "licence_snapshot", "request_parameters"}
    assert entry["source_id"] == bma_buildings.SOURCE_ID
    assert entry["content_sha256"] == sha256_file(staged_dir / "buildings.parquet")
    assert "No written licence on file" in entry["licence_snapshot"]
    assert entry["request_parameters"]["role"] == "building_storeys"
    assert entry["request_parameters"]["permission_basis"] == "Made-up fixture permission."


def test_reference_for_run_refuses_a_reference_staged_from_other_files(tmp_path: Path) -> None:
    staged_dir, _ = _staged(tmp_path)
    other = {"polygons": "a" * 64, "polygons_shx": "c" * 64, "polygons_prj": "d" * 64, "table": "b" * 64}

    with pytest.raises(ValueError, match="different files"):
        bma_buildings.reference_for_run(
            bma_buildings.SOURCE_ID, registry=_registry(pins=other), staged_dir=staged_dir
        )


def test_reference_for_run_needs_the_registry_to_pin_the_input_files(tmp_path: Path) -> None:
    staged_dir, _ = _staged(tmp_path)

    for pins in (None, {"polygons": "a" * 64, "table": "b" * 64}):
        with pytest.raises(ValueError, match="must pin"):
            bma_buildings.reference_for_run(
                bma_buildings.SOURCE_ID, registry=_registry(pins=pins), staged_dir=staged_dir
            )


def test_reference_for_run_refuses_an_unknown_or_disallowed_source(tmp_path: Path) -> None:
    staged_dir, registry = _staged(tmp_path)

    with pytest.raises(ValueError, match="not a building storey source"):
        bma_buildings.reference_for_run("osm-thailand-geofabrik", registry=registry, staged_dir=staged_dir)
    with pytest.raises(LicenceGateError):
        bma_buildings.reference_for_run(
            bma_buildings.SOURCE_ID, registry=_registry("verify"), staged_dir=staged_dir
        )


def test_resolve_for_run_gives_nothing_unless_the_configuration_names_the_source(tmp_path: Path) -> None:
    staged_dir, registry = _staged(tmp_path)

    assert bma_buildings.resolve_for_run({"aoi": {}}, registry=registry, staged_dir=staged_dir) == (None, None)

    reference, version = bma_buildings.resolve_for_run(
        {"building_storeys": {"source_id": bma_buildings.SOURCE_ID}}, registry=registry, staged_dir=staged_dir
    )
    assert len(reference) == 3
    assert version["source_id"] == bma_buildings.SOURCE_ID


def test_run_statistics_name_the_source_as_permitted_never_approved(tmp_path: Path) -> None:
    staged_dir, registry = _staged(tmp_path)
    _, version = bma_buildings.reference_for_run(bma_buildings.SOURCE_ID, registry=registry, staged_dir=staged_dir)

    assert bma_buildings.stats_source_entry(version, registry=registry) == {
        "source_id": bma_buildings.SOURCE_ID,
        "licence": "No written licence on file",
        "status": "permitted",
    }


def test_the_project_registry_pins_the_two_bma_input_files() -> None:
    from bkkflow.sources.registry import load_registry

    pins = load_registry().get(bma_buildings.SOURCE_ID).raw["input_sha256"]

    assert set(pins) == {"polygons", "polygons_shx", "polygons_prj", "table"}
    assert all(len(value) == 64 for value in pins.values())
