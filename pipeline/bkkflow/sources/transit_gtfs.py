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

#: A shape whose points outnumber its distinct positions by more than this is
#: going round the same loop again and again. The Namtang feed has one such
#: shape, a circular bus route drawn about two hundred times over; left as it
#: is, it adds thousands of kilometres of route that does not exist. An
#: ordinary out-and-back shape visits a position at most twice.
REPEATED_LAP_RATIO = 3.0

#: GTFS ``route_type`` -> mode group. The feed codes the BTS Skytrain as 0.
MODES = {0: "light_rail", 1: "metro", 2: "rail", 3: "bus", 4: "ferry"}
OTHER_MODE = "other"


def read_feed(path: str | Path) -> dict[str, pd.DataFrame]:
    """Read the needed tables of a GTFS zip into memory, as text columns."""
    feed: dict[str, pd.DataFrame] = {}
    with zipfile.ZipFile(path) as archive:
        members = {info.filename: info for info in archive.infolist()}
        for table, columns in {**REQUIRED_TABLES, **OPTIONAL_TABLES}.items():
            info = members.get(f"{table}.txt")  # an exact top-level name, never a path
            if info is None:
                if table in REQUIRED_TABLES:
                    raise ValueError(f"the GTFS feed has no {table}.txt at its top level")
                continue
            if info.file_size > MAX_TABLE_BYTES:
                raise ValueError(f"{table}.txt is larger than a transit feed table can be; refusing to read it")
            with archive.open(info) as handle:
                frame = pd.read_csv(handle, dtype=str, encoding="utf-8-sig")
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


def _cut_repeated_laps(points: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Cut a shape that repeats its loop down to one lap, closed back to its start.

    ``points`` is sorted by shape and sequence. Only a shape whose points
    outnumber its distinct positions by more than ``REPEATED_LAP_RATIO`` is
    touched; the first visit to each position is kept, in order.
    """
    position = points["lon"].round(7).astype(str) + "," + points["lat"].round(7).astype(str)
    by_shape = position.groupby(points["shape_id"])
    repeated = by_shape.size() / by_shape.nunique() > REPEATED_LAP_RATIO
    looping = set(repeated[repeated].index)
    if not looping:
        return points, 0
    in_loop = points["shape_id"].isin(looping)
    first_visits = points[in_loop][~position[in_loop].groupby(points.loc[in_loop, "shape_id"]).transform(
        lambda values: values.duplicated()
    )]
    closing = first_visits.groupby("shape_id").head(1).copy()
    closing["sequence"] = first_visits.groupby("shape_id")["sequence"].max().reindex(closing["shape_id"]).to_numpy() + 1
    trimmed = pd.concat([points[~in_loop], first_visits, closing], ignore_index=True)
    return trimmed.sort_values(["shape_id", "sequence"], kind="stable"), len(looping)


def build_shapes(feed: dict[str, pd.DataFrame]) -> tuple[gpd.GeoDataFrame, dict[str, int]]:
    """One line per shape, with the routes and mode that run on it. Shapes no trip uses are left out."""
    points = feed["shapes"].copy()
    points["sequence"] = pd.to_numeric(points["shape_pt_sequence"], errors="coerce")
    points["lon"] = pd.to_numeric(points["shape_pt_lon"], errors="coerce")
    points["lat"] = pd.to_numeric(points["shape_pt_lat"], errors="coerce")
    points = points.dropna(subset=["sequence", "lon", "lat"]).sort_values(["shape_id", "sequence"], kind="stable")
    sizes = points.groupby("shape_id").size()
    too_short = int((sizes < 2).sum())
    points = points[points["shape_id"].isin(sizes[sizes >= 2].index)]
    points, laps_cut = _cut_repeated_laps(points)
    shape_ids, starts = np.unique(points["shape_id"].to_numpy(), return_index=True)
    lines = shapely.linestrings(
        points[["lon", "lat"]].to_numpy(), indices=np.repeat(np.arange(len(shape_ids)), np.diff([*starts, len(points)]))
    )
    used = (
        feed["trips"].dropna(subset=["shape_id"]).drop_duplicates(["shape_id", "route_id"])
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
        "shapes_cut_to_one_lap": laps_cut,
    }
    return frame[["shape_id", "route_ids", "agencies", "mode", "geometry"]].reset_index(drop=True), report


def _file_record(path: Path) -> dict[str, Any]:
    return {"file": path.name, "sha256": sha256_file(path), "bytes": path.stat().st_size}


def _check_pin(source: Any, record: dict[str, Any]) -> None:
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
    _check_pin(source, record)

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
    for name, path in paths.items():
        if sha256_file(path) != (provenance.get("outputs", {}).get(name) or {}).get("sha256"):
            raise ValueError(f"the staged transit {name} file has changed since it was staged")
    return gpd.read_parquet(paths["stops"]), gpd.read_parquet(paths["shapes"]), provenance
