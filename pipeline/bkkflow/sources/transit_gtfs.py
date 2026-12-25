"""A GTFS transit feed for Bangkok: stops and route shapes.

Registry status: ``permitted``. The feed comes from OTP's Namtang journey
planner and is not publicly downloadable; the project holds it under the
permission recorded in the registry, so this module asks ``require_usable``.

It is a network description, not a service forecast: 2019-2020 calendar, so
lines opened since are absent, and it says nothing about whether a station is
elevated, at grade or underground.

The zip is read in memory. Only the named tables at the top level of the
archive are opened; nothing is extracted to disk, so a member with a path in
its name can write nowhere.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from ..util import STAGED_DIR, ensure_dir, licence_snapshot_text, read_json, sha256_file, utc_now_iso, write_json
from .registry import SourceRegistry, load_registry

SOURCE_ID = "otp-namtang-gtfs-2019-2020"
STAGED_PATH = STAGED_DIR / "transit_gtfs"
STOPS_FILE = "stops.parquet"
SHAPES_FILE = "shapes.parquet"
PROVENANCE_FILE = "provenance.json"

#: Table -> the columns read from it. Required tables must be present.
REQUIRED_TABLES = {
    "stops": ("stop_id", "stop_name", "stop_lat", "stop_lon"),
    "routes": ("route_id", "agency_id", "route_type"),
    "trips": ("route_id", "trip_id", "shape_id"),
    "stop_times": ("trip_id", "stop_id"),
    "shapes": ("shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"),
}
OPTIONAL_TABLES = {
    "agency": ("agency_id", "agency_name"),
    "calendar": ("service_id", "start_date", "end_date"),
}
#: No table of a city feed is near this size; a larger member is refused unread.
MAX_TABLE_BYTES = 500_000_000

#: Only these ways of packing a member are read. Both expand in bounded steps,
#: so the size check below holds; other methods can expand without limit.
READABLE_COMPRESSION = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)

#: A shape whose points, once repeated records of one position are collapsed,
#: still outnumber its distinct positions by more than this is not one run of
#: a route. An out-and-back shape visits a position at most twice. The Namtang
#: feed has one such shape: 64,179 points over 302 positions, jumping between
#: them, about 7,000 km long for a 16 km bus route. No single line can be
#: recovered from it without inventing one, so it is left out and named.
BROKEN_SHAPE_RATIO = 3.0

#: GTFS ``route_type`` -> mode group. The feed codes the BTS Skytrain as 0.
MODES = {0: "light_rail", 1: "metro", 2: "rail", 3: "bus", 4: "ferry"}
OTHER_MODE = "other"


def read_feed(path: str | Path) -> dict[str, pd.DataFrame]:
    """Read the needed tables of a GTFS zip into memory, as text columns."""
    feed: dict[str, pd.DataFrame] = {}
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        for table, columns in {**REQUIRED_TABLES, **OPTIONAL_TABLES}.items():
            named = [info for info in infos if info.filename == f"{table}.txt"]  # an exact top-level name, never a path
            if not named:
                if table in REQUIRED_TABLES:
                    raise ValueError(f"the GTFS feed has no {table}.txt at its top level")
                continue
            if len(named) > 1:
                raise ValueError(f"the GTFS feed holds {table}.txt more than once")
            info = named[0]
            if info.compress_type not in READABLE_COMPRESSION:
                raise ValueError(f"{table}.txt is compressed by a method this reader does not open")
            if info.file_size > MAX_TABLE_BYTES:
                raise ValueError(f"{table}.txt is larger than a transit feed table can be; refusing to read it")
            with archive.open(info) as handle:
                # Every value stays text. "NA" and "null" are legal identifiers; an empty field is "".
                frame = pd.read_csv(handle, dtype=str, encoding="utf-8-sig", keep_default_na=False, na_filter=False)
            missing = [column for column in columns if column not in frame.columns]
            if missing and table in REQUIRED_TABLES:
                raise ValueError(f"{table}.txt lacks: {', '.join(missing)}")
            feed[table] = frame[[column for column in columns if column in frame.columns]]
    return feed


def _joined(values: pd.Series) -> str:
    return "|".join(sorted({str(value) for value in values if isinstance(value, str) and value}))


def _routes_with_modes(feed: dict[str, pd.DataFrame]) -> pd.DataFrame:
    routes = feed["routes"].copy()
    routes["mode"] = pd.to_numeric(routes["route_type"], errors="coerce").map(MODES).fillna(OTHER_MODE)
    return routes


def build_stops(feed: dict[str, pd.DataFrame]) -> tuple[gpd.GeoDataFrame, dict[str, int]]:
    """Stops with the modes and agencies that serve them. A stop with no position is counted and left out."""
    served = (
        feed["stop_times"].drop_duplicates(["trip_id", "stop_id"])
        .merge(feed["trips"][["trip_id", "route_id"]], on="trip_id")
        .merge(_routes_with_modes(feed)[["route_id", "agency_id", "mode"]], on="route_id")
        .groupby("stop_id")
        .agg(modes=("mode", _joined), agencies=("agency_id", _joined))
    )
    stops = feed["stops"].merge(served, left_on="stop_id", right_index=True, how="left")
    stops[["modes", "agencies"]] = stops[["modes", "agencies"]].fillna("")
    stops["served"] = stops["modes"] != ""
    lon = pd.to_numeric(stops["stop_lon"], errors="coerce")
    lat = pd.to_numeric(stops["stop_lat"], errors="coerce")
    placed = lon.between(-180, 180) & lat.between(-90, 90)
    frame = gpd.GeoDataFrame(
        stops.loc[placed, ["stop_id", "stop_name", "modes", "agencies", "served"]].reset_index(drop=True),
        geometry=gpd.points_from_xy(lon[placed], lat[placed]),
        crs="EPSG:4326",
    )
    return frame, {"stops_without_a_position": int((~placed).sum())}


def _usable_shape_points(points: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Collapse repeated records of one position, and leave out shapes that are not one run of a route.

    ``points`` is sorted by shape and sequence. Returns the points to draw and
    the ids of the shapes left out as broken (see ``BROKEN_SHAPE_RATIO``).
    """
    same_shape = points["shape_id"] == points["shape_id"].shift()
    repeat = same_shape & (points["lon"] == points["lon"].shift()) & (points["lat"] == points["lat"].shift())
    points = points[~repeat]
    position = points["lon"].astype(str) + "," + points["lat"].astype(str)
    by_shape = position.groupby(points["shape_id"])
    ratio = by_shape.size() / by_shape.nunique()
    broken = sorted(str(shape_id) for shape_id in ratio[ratio > BROKEN_SHAPE_RATIO].index)
    return points[~points["shape_id"].isin(broken)], broken


def build_shapes(feed: dict[str, pd.DataFrame]) -> tuple[gpd.GeoDataFrame, dict[str, Any]]:
    """One line per shape, with the routes and mode that run on it. Shapes no trip uses are left out."""
    points = feed["shapes"].copy()
    points["sequence"] = pd.to_numeric(points["shape_pt_sequence"], errors="coerce")
    points["lon"] = pd.to_numeric(points["shape_pt_lon"], errors="coerce")
    points["lat"] = pd.to_numeric(points["shape_pt_lat"], errors="coerce")
    points = points.dropna(subset=["sequence", "lon", "lat"]).sort_values(["shape_id", "sequence"], kind="stable")
    points, broken = _usable_shape_points(points)
    sizes = points.groupby("shape_id").size()
    too_short = int((sizes < 2).sum())
    points = points[points["shape_id"].isin(sizes[sizes >= 2].index)]
    shape_ids, starts = np.unique(points["shape_id"].to_numpy(), return_index=True)
    lines = shapely.linestrings(
        points[["lon", "lat"]].to_numpy(), indices=np.repeat(np.arange(len(shape_ids)), np.diff([*starts, len(points)]))
    )
    used = (
        feed["trips"][feed["trips"]["shape_id"] != ""].drop_duplicates(["shape_id", "route_id"])
        .merge(_routes_with_modes(feed)[["route_id", "agency_id", "mode"]], on="route_id")
        .groupby("shape_id")
        .agg(route_ids=("route_id", _joined), agencies=("agency_id", _joined), modes=("mode", _joined))
    )
    frame = gpd.GeoDataFrame({"shape_id": shape_ids}, geometry=lines, crs="EPSG:4326")
    frame = frame.merge(used, left_on="shape_id", right_index=True, how="inner")
    # A shape nearly always carries one mode; one that carries several is labelled as such.
    frame["mode"] = np.where(frame["modes"].str.contains("|", regex=False), "mixed", frame["modes"])
    report = {
        "shapes_with_fewer_than_two_points": too_short,
        "shapes_used_by_no_trip": int(len(shape_ids) - len(frame)),
        "shapes_left_out_as_broken": len(broken),
        "shape_ids_left_out_as_broken": broken,
        # A trip that names no shape, or only a broken one, adds nothing to route length.
        "trips_without_a_shape": int((feed["trips"]["shape_id"] == "").sum()),
        "trips_on_a_broken_shape": int(feed["trips"]["shape_id"].isin(broken).sum()),
    }
    return frame[["shape_id", "route_ids", "agencies", "mode", "geometry"]].reset_index(drop=True), report


def _file_record(path: Path) -> dict[str, Any]:
    return {"file": path.name, "sha256": sha256_file(path), "bytes": path.stat().st_size}


def check_pin(source: Any, record: dict[str, Any]) -> None:
    """Refuse a feed file other than the one the registry pins."""
    pins = source.raw.get("input_sha256") or {}
    if set(pins) != {"feed"}:
        raise ValueError(f"{source.source_id}: the registry must pin the feed in input_sha256")
    if pins["feed"] != record["sha256"]:
        raise ValueError("the GTFS feed is a different file from the one the registry records")


def stage(
    *, feed_path: str | Path, out_dir: str | Path | None = None, registry: SourceRegistry | None = None
) -> dict[str, Any]:
    """Check the feed against the registry, then write stops, shapes and their provenance."""
    source = (registry or load_registry()).require_usable([SOURCE_ID])[0]
    feed_path = Path(feed_path)
    record = _file_record(feed_path)
    check_pin(source, record)

    feed = read_feed(feed_path)
    stops, stop_report = build_stops(feed)
    shapes, shape_report = build_shapes(feed)
    target = ensure_dir(Path(out_dir or STAGED_PATH))
    stops.to_parquet(target / STOPS_FILE, index=False)
    shapes.to_parquet(target / SHAPES_FILE, index=False)

    calendar = feed.get("calendar")
    modes = stops.loc[stops["served"], "modes"].str.split("|").explode()
    provenance: dict[str, Any] = {
        "source_id": source.source_id,
        "status": source.status,
        "licence_snapshot": licence_snapshot_text(source.licence, source.raw.get("licence_url")),
        "permission_basis": source.raw.get("permission_basis", ""),
        "attribution": source.raw.get("attribution", ""),
        "staged_at": utc_now_iso(),
        "inputs": {"feed": record},
        "feed": {
            "agencies": int(len(feed["agency"])) if "agency" in feed else None,
            "routes": int(len(feed["routes"])),
            "stops": int(len(stops)),
            "stops_by_mode": {mode: int(count) for mode, count in modes.value_counts().sort_index().items()},
            "stops_served_by_no_trip": int((~stops["served"]).sum()),
            "shapes": int(len(shapes)),
            "shapes_by_mode": {mode: int(count) for mode, count in shapes["mode"].value_counts().sort_index().items()},
            "calendar": (
                {"start_date": str(calendar["start_date"].min()), "end_date": str(calendar["end_date"].max())}
                if calendar is not None and len(calendar) else None
            ),
            **stop_report,
            **shape_report,
        },
        "outputs": {
            "stops": _file_record(target / STOPS_FILE),
            "shapes": _file_record(target / SHAPES_FILE),
            "crs": "EPSG:4326",
        },
    }
    write_json(target / PROVENANCE_FILE, provenance)
    return provenance


def load_staged(out_dir: str | Path | None = None) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame, dict[str, Any]]:
    """Return staged stops, shapes and provenance, refusing files that no longer match their record."""
    target = Path(out_dir or STAGED_PATH)
    paths = {"stops": target / STOPS_FILE, "shapes": target / SHAPES_FILE}
    provenance_path = target / PROVENANCE_FILE
    if not provenance_path.is_file() or not all(path.is_file() for path in paths.values()):
        raise FileNotFoundError(
            f"no staged transit feed in {target.name}/; run pipeline/stage_transit_gtfs.py first"
        )
    provenance = read_json(provenance_path)
    if provenance.get("source_id") != SOURCE_ID:
        raise ValueError(f"the tables in {target.name}/ were staged from another source")
    for name, path in paths.items():
        if sha256_file(path) != (provenance.get("outputs", {}).get(name) or {}).get("sha256"):
            raise ValueError(f"the staged transit {name} file has changed since it was staged")
    return gpd.read_parquet(paths["stops"]), gpd.read_parquet(paths["shapes"]), provenance
