"""Tests for staging a GTFS transit feed.

The feed here is made up: one bus route, one metro line and one ferry, with a
stop served by two modes, a stop served by none, and a stop with no position.
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import geopandas as gpd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bkkflow.sources import transit_gtfs  # noqa: E402
from bkkflow.sources.registry import LicenceGateError, SourceRegistry  # noqa: E402
from bkkflow.util import read_json, sha256_file  # noqa: E402

TABLES = {
    "agency.txt": "agency_id,agency_name\nA,Bus Company\nB,Metro Company\nF,Ferry Company\n",
    "stops.txt": (
        "stop_id,stop_name,stop_lat,stop_lon\n"
        "S1,Interchange,13.7200,100.5000\n"
        "S2,Market,13.7250,100.5050\n"
        "S3,Central,13.7300,100.5100\n"
        "S4,Pier,13.7350,100.4950\n"
        "S5,Closed stop,13.7400,100.5200\n"
        "S6,No position,,100.5300\n"
    ),
    "routes.txt": (
        "route_id,agency_id,route_short_name,route_type\nR1,A,1,3\nR2,B,Blue,1\nR3,F,Boat,4\n"
    ),
    "trips.txt": "route_id,service_id,trip_id,shape_id\nR1,wk,T1,SH1\nR2,wk,T2,SH2\nR3,wk,T3,SH3\n",
    "stop_times.txt": (
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
        "T1,07:00:00,07:00:00,S1,1\nT1,07:10:00,07:10:00,S2,2\n"
        "T2,07:00:00,07:00:00,S3,1\nT2,07:05:00,07:05:00,S1,2\n"
        "T3,07:00:00,07:00:00,S4,1\n"
    ),
    "shapes.txt": (
        "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\n"
        "SH1,13.7200,100.5000,1\nSH1,13.7225,100.5025,2\nSH1,13.7250,100.5050,3\n"
        "SH2,13.7300,100.5100,2\nSH2,13.7200,100.5000,10\n"  # sequence numbers need not be consecutive
        "SH3,13.7350,100.4950,1\nSH3,13.7450,100.4950,2\n"
        "SH4,13.7000,100.5000,1\n"  # a single point is not a line
    ),
    "calendar.txt": "service_id,monday,start_date,end_date\nwk,1,20190101,20201231\n",
}


def _write_feed(path: Path, tables: dict[str, str] | None = None) -> Path:
    with zipfile.ZipFile(path, "w") as feed:
        for name, text in (tables or TABLES).items():
            feed.writestr(name, text)
    return path


def _registry(feed_path: Path, status: str = "permitted", pin: str | None = None) -> SourceRegistry:
    return SourceRegistry(
        {
            "registry_version": "test",
            "country": "Thailand",
            "sources": [
                {
                    "source_id": transit_gtfs.SOURCE_ID,
                    "agency": "Test agency",
                    "licence": "No written licence on file",
                    "attribution": "Test agency",
                    "permission_basis": "Made-up fixture permission.",
                    "status": status,
                    "input_sha256": {"feed": pin or sha256_file(feed_path)},
                }
            ],
        }
    )


def test_stops_carry_the_modes_that_serve_them(tmp_path: Path) -> None:
    feed = transit_gtfs.read_feed(_write_feed(tmp_path / "feed.zip"))

    stops, report = transit_gtfs.build_stops(feed)

    by_id = stops.set_index("stop_id")
    assert by_id.loc["S1", "modes"] == "bus|metro"  # a bus stop at a metro station
    assert by_id.loc["S2", "modes"] == "bus"
    assert by_id.loc["S3", "modes"] == "metro"
    assert by_id.loc["S4", "modes"] == "ferry"
    assert by_id.loc["S5", "modes"] == "" and not by_id.loc["S5", "served"]
    assert by_id.loc["S1", "agencies"] == "A|B"
    assert "S6" not in by_id.index and report["stops_without_a_position"] == 1
    assert stops.crs.to_epsg() == 4326
    assert (by_id.loc["S4"].geometry.x, by_id.loc["S4"].geometry.y) == pytest.approx((100.4950, 13.7350))


def test_shapes_become_one_line_each_with_the_mode_that_runs_on_them(tmp_path: Path) -> None:
    feed = transit_gtfs.read_feed(_write_feed(tmp_path / "feed.zip"))

    shapes, report = transit_gtfs.build_shapes(feed)

    by_id = shapes.set_index("shape_id")
    assert sorted(by_id.index) == ["SH1", "SH2", "SH3"]
    assert by_id["mode"].to_dict() == {"SH1": "bus", "SH2": "metro", "SH3": "ferry"}
    assert len(by_id.loc["SH1"].geometry.coords) == 3
    # points are ordered by sequence number, whatever the row order
    assert list(by_id.loc["SH2"].geometry.coords)[0] == pytest.approx((100.5100, 13.7300))
    assert report["shapes_with_fewer_than_two_points"] == 1
    assert by_id.loc["SH1", "route_ids"] == "R1"


def test_a_shape_that_repeats_its_loop_many_times_is_cut_to_one_lap(tmp_path: Path) -> None:
    """Found in the real feed: a circular bus route whose shape goes round its loop about 200 times."""
    corners = [(13.7000, 100.5000), (13.7000, 100.5100), (13.7100, 100.5100), (13.7100, 100.5000)]
    rows = [f"LOOP,{lat},{lon},{lap * 4 + i + 1}" for lap in range(5) for i, (lat, lon) in enumerate(corners)]
    tables = dict(TABLES)
    tables["shapes.txt"] = TABLES["shapes.txt"] + "\n".join(rows) + "\n"
    tables["trips.txt"] = TABLES["trips.txt"] + "R1,wk,T9,LOOP\n"
    feed = transit_gtfs.read_feed(_write_feed(tmp_path / "feed.zip", tables))

    shapes, report = transit_gtfs.build_shapes(feed)

    loop = shapes.set_index("shape_id").loc["LOOP"].geometry
    # one lap: the four corners in order, closed back to the start
    assert [(round(y, 4), round(x, 4)) for x, y in loop.coords] == [*corners, corners[0]]
    assert report["shapes_cut_to_one_lap"] == 1
    # An ordinary out-and-back shape visits each point at most twice and is left alone.
    assert len(shapes.set_index("shape_id").loc["SH1"].geometry.coords) == 3


def test_only_the_named_tables_at_the_top_of_the_zip_are_opened(tmp_path: Path) -> None:
    tables = dict(TABLES)
    tables["nested/stops.txt"] = "stop_id,stop_name,stop_lat,stop_lon\nX,Wrong,0,0\n"
    tables["../outside.txt"] = "should never be written anywhere"
    tables["fare_rules.txt"] = "not,needed\n"
    path = _write_feed(tmp_path / "feed.zip", tables)

    feed = transit_gtfs.read_feed(path)

    assert set(feed) == {"agency", "stops", "routes", "trips", "stop_times", "shapes", "calendar"}
    assert "X" not in feed["stops"]["stop_id"].tolist()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["feed.zip"]  # nothing was extracted


def test_a_feed_missing_a_required_table_is_refused(tmp_path: Path) -> None:
    tables = {name: text for name, text in TABLES.items() if name != "shapes.txt"}

    with pytest.raises(ValueError, match="shapes.txt"):
        transit_gtfs.read_feed(_write_feed(tmp_path / "feed.zip", tables))


def test_stage_writes_stops_shapes_and_provenance(tmp_path: Path) -> None:
    feed_path = _write_feed(tmp_path / "feed.zip")
    out_dir = tmp_path / "staged"

    provenance = transit_gtfs.stage(feed_path=feed_path, out_dir=out_dir, registry=_registry(feed_path))

    assert len(gpd.read_parquet(out_dir / "stops.parquet")) == 5
    assert len(gpd.read_parquet(out_dir / "shapes.parquet")) == 3
    assert read_json(out_dir / "provenance.json") == provenance
    assert provenance["source_id"] == transit_gtfs.SOURCE_ID and provenance["status"] == "permitted"
    assert provenance["inputs"]["feed"] == {
        "file": "feed.zip", "sha256": sha256_file(feed_path), "bytes": feed_path.stat().st_size,
    }
    assert provenance["feed"]["calendar"] == {"start_date": "20190101", "end_date": "20201231"}
    assert provenance["feed"]["stops"] == 5 and provenance["feed"]["stops_without_a_position"] == 1
    assert provenance["feed"]["stops_by_mode"] == {"bus": 2, "ferry": 1, "metro": 2}
    assert provenance["feed"]["stops_served_by_no_trip"] == 1
    assert provenance["outputs"]["stops"]["sha256"] == sha256_file(out_dir / "stops.parquet")
    assert str(tmp_path) not in (out_dir / "provenance.json").read_text(encoding="utf-8")


def test_stage_refuses_a_feed_other_than_the_registered_one(tmp_path: Path) -> None:
    feed_path = _write_feed(tmp_path / "feed.zip")
    out_dir = tmp_path / "staged"

    with pytest.raises(ValueError, match="different file"):
        transit_gtfs.stage(feed_path=feed_path, out_dir=out_dir, registry=_registry(feed_path, pin="a" * 64))
    with pytest.raises(LicenceGateError):
        transit_gtfs.stage(feed_path=feed_path, out_dir=out_dir, registry=_registry(feed_path, status="verify"))
    assert not out_dir.exists()


def test_load_staged_checks_both_files_against_their_record(tmp_path: Path) -> None:
    feed_path = _write_feed(tmp_path / "feed.zip")
    out_dir = tmp_path / "staged"
    transit_gtfs.stage(feed_path=feed_path, out_dir=out_dir, registry=_registry(feed_path))

    stops, shapes, provenance = transit_gtfs.load_staged(out_dir)
    assert len(stops) == 5 and len(shapes) == 3 and provenance["feed"]["shapes"] == 3

    with open(out_dir / "shapes.parquet", "ab") as handle:
        handle.write(b"tampered")
    with pytest.raises(ValueError, match="changed since it was staged"):
        transit_gtfs.load_staged(out_dir)
    with pytest.raises(FileNotFoundError, match="stage_transit_gtfs"):
        transit_gtfs.load_staged(tmp_path / "missing")


def test_the_project_registry_holds_the_feed_as_a_pinned_permitted_source() -> None:
    from bkkflow.sources.registry import load_registry

    source = load_registry().get(transit_gtfs.SOURCE_ID)

    assert source.status == "permitted" and not source.is_approved
    assert len(source.raw["input_sha256"]["feed"]) == 64
    assert "2026-12-24" in source.raw["permission_basis"]
