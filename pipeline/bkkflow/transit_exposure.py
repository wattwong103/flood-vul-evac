"""Transit stops and route shapes against observed flood water.

This says where the transit network stood relative to water that was observed
or mapped. It is a statement about location, and nothing more:

* it is not a model of service disruption or closure;
* the feed does not say whether a line is elevated, at grade or underground,
  so a wet pixel under an elevated station and under a street-level bus stop
  are counted alike;
* the network is that of the feed's calendar, not today's.

Two kinds of evidence are used, and they are never mixed.

**Satellite water, citywide.** The JRC yearly surface-water classification at
its source 30 m resolution, through the same mask and the same line sampling
the road-connectivity screening uses (``observed_evac``). A stop is wet when
the pixel under it is water; "wet or adjacent" widens that to the nine pixels
around it, since a stop position and a 30 m pixel are both coarse. Yearly water
includes rivers and canals, so ferry piers are reported on their own row and
stops wet in every year are counted apart: that is permanent water or a
misplaced point, not flooding.

**Mapped flood extents, inside the pilot areas only.** The mapped event
extents are cut to the pilot areas before anything is tested against them.
The 2011 extent outside the pilots is held out for the future hydraulic model
(BKK-053 D1); a stop or segment outside every pilot is never tested and
carries no flag at all.
"""

from __future__ import annotations

from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from pyproj import Transformer
from rasterio.transform import rowcol

from . import observed_evac

SATELLITE_YEARS = (2010, 2011, 2012, 2020)
MAPPED_YEARS = (2006, 2010, 2011)
SEGMENT_LENGTH_M = 100.0
#: Each segment is tested at its start, middle and end.
SEGMENT_SAMPLES = 3
UNSERVED = "unserved"


def segment_shapes(
    shapes: gpd.GeoDataFrame, *, analysis_crs: str, length_m: float = SEGMENT_LENGTH_M
) -> gpd.GeoDataFrame:
    """Cut each route shape into straight pieces of ``length_m`` along its length.

    A piece joins two points on the shape, so on a bend it is a chord; at 100 m
    the difference is small. The last piece of a shape is whatever remains.
    """
    projected = shapes.to_crs(analysis_crs)
    pieces: list[np.ndarray] = []
    owners: list[np.ndarray] = []
    lengths: list[np.ndarray] = []
    for position, line in enumerate(projected.geometry.to_numpy()):
        total = float(line.length)
        if total <= 0:
            continue
        cuts = np.append(np.arange(0.0, total, length_m), total)
        points = shapely.get_coordinates(shapely.line_interpolate_point(line, cuts))
        pieces.append(np.stack([points[:-1], points[1:]], axis=1))
        owners.append(np.full(len(cuts) - 1, position))
        lengths.append(np.diff(cuts))
    if not pieces:
        return gpd.GeoDataFrame({"shape_id": [], "mode": [], "length_m": []}, geometry=[], crs=analysis_crs)
    owner = np.concatenate(owners)
    frame = gpd.GeoDataFrame(
        {
            "shape_id": projected["shape_id"].to_numpy()[owner],
            "mode": projected["mode"].to_numpy()[owner],
            "length_m": np.concatenate(lengths),
        },
        geometry=shapely.linestrings(np.concatenate(pieces)),
        crs=analysis_crs,
    )
    return frame


def _inside(polygon: Any, points: np.ndarray) -> np.ndarray:
    """Which points lie in or on the polygon.

    The polygon is prepared first. Unprepared, a boundary of a few thousand
    vertices tested against half a million points takes minutes; prepared, it
    takes a fraction of a second.
    """
    shapely.prepare(polygon)
    return shapely.intersects(polygon, points)


def _points_in_mask(xs: np.ndarray, ys: np.ndarray, source_crs: Any, masked: Any, reach: int) -> np.ndarray:
    """Whether the mask is water within ``reach`` pixels of each point."""
    mask, transform, mask_crs = masked
    mask_x, mask_y = Transformer.from_crs(source_crs, mask_crs, always_xy=True).transform(xs, ys)
    rows, cols = rowcol(transform, mask_x, mask_y)
    rows, cols = np.asarray(rows, dtype="int64"), np.asarray(cols, dtype="int64")
    wet = np.zeros(len(xs), dtype=bool)
    for row_step in range(-reach, reach + 1):
        for col_step in range(-reach, reach + 1):
            r, c = rows + row_step, cols + col_step
            inside = (r >= 0) & (r < mask.shape[0]) & (c >= 0) & (c < mask.shape[1])
            wet[inside] |= mask[r[inside], c[inside]]
    return wet


def flag_satellite_stops(
    stops: gpd.GeoDataFrame, *, years: tuple[int, ...] = SATELLITE_YEARS, area: Any, analysis_crs: str
) -> gpd.GeoDataFrame:
    """Add ``wet_<year>``, ``near_wet_<year>``, ``in_area`` and ``always_wet`` to the stops.

    ``area`` is the study area as a geometry in the analysis CRS. A stop
    outside it is flagged dry and left out of every summary.
    """
    flagged = stops.to_crs(analysis_crs).copy()
    xs, ys = flagged.geometry.x.to_numpy(), flagged.geometry.y.to_numpy()
    flagged["in_area"] = [bool(value) for value in _inside(area, flagged.geometry.to_numpy())]
    for year in years:
        masked = observed_evac.water_mask(year)
        flagged[f"wet_{year}"] = _points_in_mask(xs, ys, analysis_crs, masked, reach=0) & flagged["in_area"]
        flagged[f"near_wet_{year}"] = _points_in_mask(xs, ys, analysis_crs, masked, reach=1) & flagged["in_area"]
    flagged["always_wet"] = flagged[[f"wet_{year}" for year in years]].all(axis=1)
    return flagged


def flag_satellite_segments(
    segments: gpd.GeoDataFrame, *, years: tuple[int, ...] = SATELLITE_YEARS, area: Any
) -> gpd.GeoDataFrame:
    """Add ``wet_<year>`` and ``in_area`` to route segments, using the road screening's line sampling."""
    flagged = segments.copy()
    middles = shapely.line_interpolate_point(flagged.geometry.to_numpy(), 0.5, normalized=True)
    flagged["in_area"] = _inside(area, middles)
    for year in years:
        wet = observed_evac.edges_in_water(flagged, year, samples_per_edge=SEGMENT_SAMPLES)
        flagged[f"wet_{year}"] = wet & flagged["in_area"].to_numpy()
    return flagged


def _by_mode(stops: pd.DataFrame) -> pd.DataFrame:
    """One row per stop and mode it serves; a stop no trip serves is its own group."""
    modes = stops["modes"].where(stops["modes"] != "", UNSERVED).str.split("|")
    return stops.assign(mode=modes).explode("mode")


def summarise_satellite(
    stops: gpd.GeoDataFrame, segments: gpd.GeoDataFrame, *, years: tuple[int, ...] = SATELLITE_YEARS
) -> list[dict[str, Any]]:
    """Stops and route length in observed water, by mode and year, inside the study area.

    A stop served by two modes counts under each. Route length is the length of
    the feed's service shapes, so a street used by several routes counts once
    per shape.
    """
    stop_rows = _by_mode(pd.DataFrame(stops.drop(columns="geometry"))[lambda frame: frame["in_area"]])
    segment_rows = pd.DataFrame(segments.drop(columns="geometry"))[lambda frame: frame["in_area"]]
    rows: list[dict[str, Any]] = []
    for mode in sorted(set(stop_rows["mode"]) | set(segment_rows["mode"])):
        of_stops = stop_rows[stop_rows["mode"] == mode]
        of_segments = segment_rows[segment_rows["mode"] == mode]
        for year in years:
            wet_segments = of_segments[of_segments[f"wet_{year}"]]
            stops_wet = int(of_stops[f"wet_{year}"].sum())
            km = float(of_segments["length_m"].sum()) / 1000.0
            km_wet = float(wet_segments["length_m"].sum()) / 1000.0
            rows.append(
                {
                    "mode": mode,
                    "year": int(year),
                    "stops": int(len(of_stops)),
                    "stops_wet": stops_wet,
                    "stops_wet_share": round(stops_wet / len(of_stops), 4) if len(of_stops) else None,
                    "stops_wet_or_adjacent": int(of_stops[f"near_wet_{year}"].sum()),
                    "route_km": round(km, 3),
                    "route_km_wet": round(km_wet, 3),
                    "route_km_wet_share": round(km_wet / km, 4) if km else None,
                    "shapes": int(of_segments["shape_id"].nunique()),
                    "shapes_with_a_wet_segment": int(wet_segments["shape_id"].nunique()),
                }
            )
    return rows


def always_wet_by_mode(stops: pd.DataFrame) -> dict[str, int]:
    """Stops in water in every year, by mode: permanent water or a misplaced point, not flooding."""
    rows = _by_mode(pd.DataFrame(stops).drop(columns="geometry", errors="ignore"))
    counts = rows[rows["always_wet"] & rows["in_area"]].groupby("mode").size()
    return {str(mode): int(count) for mode, count in counts.sort_index().items()}


def clip_extents_to_areas(extents: gpd.GeoDataFrame, areas: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """The mapped extent of each year inside each area, and nothing outside any area.

    Everything downstream tests against this result, so no part of a mapped
    extent that lies outside the areas can influence a flag.
    """
    extents = extents.to_crs(areas.crs)
    records: list[dict[str, Any]] = []
    for area_id, area in zip(areas["area_id"], areas.geometry):
        for year, group in extents.groupby("year", sort=True):
            inside = shapely.intersection(shapely.union_all(shapely.make_valid(group.geometry.to_numpy())), area)
            if not inside.is_empty and inside.area > 0:
                records.append({"area_id": area_id, "year": int(year), "geometry": inside})
    return gpd.GeoDataFrame(records, columns=["area_id", "year", "geometry"], geometry="geometry", crs=areas.crs)


def _area_of(points: np.ndarray, areas: gpd.GeoDataFrame) -> list[str | None]:
    """The area each point lies in, or None."""
    area_ids: list[str | None] = [None] * len(points)
    for area_id, area in zip(areas["area_id"], areas.geometry):
        for position in np.flatnonzero(_inside(area, points)):
            area_ids[position] = area_id
    return area_ids


def _mapped_flags(
    area_ids: list[str | None], samples: list[np.ndarray], clipped_for_year: gpd.GeoDataFrame
) -> list[bool | None]:
    """True or False for something inside an area; None for anything outside every area.

    ``clipped_for_year`` holds one year's extent per area, already cut to that area.
    """
    flags: list[bool | None] = [None if area_id is None else False for area_id in area_ids]
    areas = np.array(area_ids, dtype=object)
    for area_id, extent in zip(clipped_for_year["area_id"], clipped_for_year.geometry):
        # Only what lies in this area is tested against this area's extent.
        members = np.flatnonzero(areas == area_id)
        if not len(members):
            continue
        wet = np.zeros(len(members), dtype=bool)
        for points in samples:
            wet |= _inside(extent, points[members])
        for position in members[wet]:
            flags[position] = True
    return flags


def flag_mapped_stops(
    stops: gpd.GeoDataFrame, clipped: gpd.GeoDataFrame, areas: gpd.GeoDataFrame,
    *, years: tuple[int, ...] = MAPPED_YEARS,
) -> gpd.GeoDataFrame:
    """Add ``area_id`` and ``mapped_wet_<year>`` to the stops. Outside every area both are None."""
    flagged = stops.to_crs(areas.crs).copy()
    points = flagged.geometry.to_numpy()
    area_ids = _area_of(points, areas)
    flagged["area_id"] = pd.Series(area_ids, index=flagged.index, dtype=object)
    for year in years:
        flags = _mapped_flags(area_ids, [points], clipped[clipped["year"] == year])
        flagged[f"mapped_wet_{year}"] = pd.Series(flags, index=flagged.index, dtype=object)
    return flagged


def flag_mapped_segments(
    segments: gpd.GeoDataFrame, clipped: gpd.GeoDataFrame, areas: gpd.GeoDataFrame,
    *, years: tuple[int, ...] = MAPPED_YEARS,
) -> gpd.GeoDataFrame:
    """Add ``area_id`` (by the segment's middle) and ``mapped_wet_<year>`` to route segments."""
    flagged = segments.to_crs(areas.crs).copy()
    lines = flagged.geometry.to_numpy()
    samples = [
        shapely.line_interpolate_point(lines, fraction, normalized=True)
        for fraction in np.linspace(0.0, 1.0, SEGMENT_SAMPLES)
    ]
    area_ids = _area_of(samples[SEGMENT_SAMPLES // 2], areas)
    flagged["area_id"] = pd.Series(area_ids, index=flagged.index, dtype=object)
    for year in years:
        flags = _mapped_flags(area_ids, samples, clipped[clipped["year"] == year])
        flagged[f"mapped_wet_{year}"] = pd.Series(flags, index=flagged.index, dtype=object)
    return flagged


def summarise_mapped(
    stops: gpd.GeoDataFrame, segments: gpd.GeoDataFrame, *, years: tuple[int, ...] = MAPPED_YEARS
) -> list[dict[str, Any]]:
    """Stops and route length inside mapped flood extents, by pilot area, mode and year."""
    stop_rows = _by_mode(pd.DataFrame(stops.drop(columns="geometry"))[lambda frame: frame["area_id"].notna()])
    segment_rows = pd.DataFrame(segments.drop(columns="geometry"))[lambda frame: frame["area_id"].notna()]
    rows: list[dict[str, Any]] = []
    for area_id in sorted(set(stop_rows["area_id"]) | set(segment_rows["area_id"])):
        area_stops = stop_rows[stop_rows["area_id"] == area_id]
        area_segments = segment_rows[segment_rows["area_id"] == area_id]
        for mode in sorted(set(area_stops["mode"]) | set(area_segments["mode"])):
            of_stops = area_stops[area_stops["mode"] == mode]
            of_segments = area_segments[area_segments["mode"] == mode]
            for year in years:
                wet = of_segments[of_segments[f"mapped_wet_{year}"] == True]  # noqa: E712 - object column
                rows.append(
                    {
                        "area_id": area_id,
                        "mode": mode,
                        "year": int(year),
                        "stops": int(len(of_stops)),
                        "stops_wet": int((of_stops[f"mapped_wet_{year}"] == True).sum()),  # noqa: E712
                        "route_km": round(float(of_segments["length_m"].sum()) / 1000.0, 3),
                        "route_km_wet": round(float(wet["length_m"].sum()) / 1000.0, 3),
                    }
                )
    return rows
