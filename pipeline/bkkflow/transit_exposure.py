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
its source 30 m resolution, through the same mask the road-connectivity
screening uses (``observed_evac.water_mask``). A stop is wet when the pixel
under it is water; "wet or adjacent" widens that to the nine pixels around it,
as a sensitivity, since a stop position and a 30 m pixel are both coarse. A
route shape is cut into 100 m pieces that follow the shape, each sampled every
25 m; wet length is the length the wet samples stand for, never "the whole
piece if any of it is wet". Yearly water includes rivers and canals, so ferry
piers are reported on their own row, and water present in every year (a
bridge, a canal crossing, a misplaced point) is reported apart from water
present in some years only.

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
#: Each piece is sampled at the middle of each quarter of its length, so on a
#: full piece the samples are 25 m apart (closer than a 30 m pixel is wide) and
#: each stands for a quarter of the piece. No sample is shared by two pieces.
SEGMENT_SAMPLES = 4
SAMPLE_FRACTIONS = tuple((step + 0.5) / SEGMENT_SAMPLES for step in range(SEGMENT_SAMPLES))
UNSERVED = "unserved"


def segment_shapes(
    shapes: gpd.GeoDataFrame, *, analysis_crs: str, length_m: float = SEGMENT_LENGTH_M
) -> gpd.GeoDataFrame:
    """Cut each route shape into pieces of ``length_m`` measured along the shape.

    A piece keeps the shape's own vertices between its two ends, so it follows
    every bend and its length is the distance travelled. The last piece of a
    shape is whatever remains.
    """
    projected = shapes.to_crs(analysis_crs)
    coordinates: list[np.ndarray] = []
    piece_index: list[np.ndarray] = []
    owners: list[np.ndarray] = []
    lengths: list[np.ndarray] = []
    pieces_so_far = 0
    for position, line in enumerate(projected.geometry.to_numpy()):
        xy = shapely.get_coordinates(line)
        along = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(xy[:, 0]), np.diff(xy[:, 1])))])
        total = float(along[-1])
        if total <= 0:
            continue
        cuts = np.append(np.arange(0.0, total, length_m), total)
        if len(cuts) > 2 and cuts[-1] - cuts[-2] < 1e-6:  # no sliver left by rounding
            cuts = np.delete(cuts, -2)
        count = len(cuts) - 1
        cut_xy = np.column_stack([np.interp(cuts, along, xy[:, 0]), np.interp(cuts, along, xy[:, 1])])
        # A vertex belongs to the piece it lies strictly inside; one on a cut is that cut.
        piece_of_vertex = np.clip(np.searchsorted(cuts, along, side="right") - 1, 0, count - 1)
        inner = (along > cuts[piece_of_vertex]) & (along < cuts[piece_of_vertex + 1])
        each = np.arange(count)
        piece = np.concatenate([each, piece_of_vertex[inner], each])
        distance = np.concatenate([cuts[:-1], along[inner], cuts[1:]])
        points = np.concatenate([cut_xy[:-1], xy[inner], cut_xy[1:]])
        order = np.lexsort((distance, piece))
        coordinates.append(points[order])
        piece_index.append(piece[order] + pieces_so_far)
        owners.append(np.full(count, position))
        lengths.append(np.diff(cuts))
        pieces_so_far += count
    if not coordinates:
        return gpd.GeoDataFrame({"shape_id": [], "mode": [], "length_m": []}, geometry=[], crs=analysis_crs)
    owner = np.concatenate(owners)
    return gpd.GeoDataFrame(
        {
            "shape_id": projected["shape_id"].to_numpy()[owner],
            "mode": projected["mode"].to_numpy()[owner],
            "length_m": np.concatenate(lengths),
        },
        geometry=shapely.linestrings(np.concatenate(coordinates), indices=np.concatenate(piece_index)),
        crs=analysis_crs,
    )


def _samples(lines: np.ndarray) -> list[np.ndarray]:
    """The sample points of each piece, along the piece itself."""
    return [shapely.line_interpolate_point(lines, fraction, normalized=True) for fraction in SAMPLE_FRACTIONS]


def _middles(lines: np.ndarray) -> np.ndarray:
    """The point halfway along each piece, which decides the area the piece belongs to."""
    return shapely.line_interpolate_point(lines, 0.5, normalized=True)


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
    """Add ``wet_share_<year>``, ``wet_<year>``, ``wet_share_every_year`` and ``in_area`` to route pieces.

    ``wet_share`` is the share of the piece's samples in water, so
    ``wet_share * length_m`` is the wet length. A piece belongs to the study
    area when its middle does; outside it every share is zero.
    """
    flagged = segments.copy()
    lines = flagged.geometry.to_numpy()
    in_area = np.asarray(_inside(area, _middles(lines)), dtype=bool)
    flagged["in_area"] = in_area
    samples = [(shapely.get_x(points), shapely.get_y(points)) for points in _samples(lines)]
    every_year = [np.ones(len(flagged), dtype=bool) for _ in samples]
    for year in years:
        masked = observed_evac.water_mask(year)
        wet_samples = np.zeros(len(flagged), dtype=int)
        for position, (xs, ys) in enumerate(samples):
            wet = _points_in_mask(xs, ys, flagged.crs, masked, reach=0) & in_area
            wet_samples += wet
            every_year[position] &= wet
        flagged[f"wet_share_{year}"] = wet_samples / SEGMENT_SAMPLES
        flagged[f"wet_{year}"] = wet_samples > 0
    flagged["wet_share_every_year"] = np.sum(every_year, axis=0) / SEGMENT_SAMPLES
    return flagged


def _by_mode(stops: pd.DataFrame) -> pd.DataFrame:
    """One row per stop and mode it serves; a stop no trip serves is its own group."""
    modes = stops["modes"].where(stops["modes"] != "", UNSERVED).str.split("|")
    return stops.assign(mode=modes).explode("mode")


def summarise_satellite(
    stops: gpd.GeoDataFrame, segments: gpd.GeoDataFrame, *, years: tuple[int, ...] = SATELLITE_YEARS
) -> list[dict[str, Any]]:
    """Stops and route length in observed water, by mode and year, inside the study area.

    A stop served by two modes counts under each. Route length is the summed
    length of the feed's shapes, so a street used by several shapes counts once
    per shape. Water present in every year is given apart from the rest: the
    ``_every_year`` and ``_not_every_year`` figures add up to the wet figure.
    """
    stop_rows = _by_mode(pd.DataFrame(stops.drop(columns="geometry"))[lambda frame: frame["in_area"]])
    segment_rows = pd.DataFrame(segments.drop(columns="geometry"))[lambda frame: frame["in_area"]]
    rows: list[dict[str, Any]] = []
    for mode in sorted(set(stop_rows["mode"]) | set(segment_rows["mode"])):
        of_stops = stop_rows[stop_rows["mode"] == mode]
        of_segments = segment_rows[segment_rows["mode"] == mode]
        km = float(of_segments["length_m"].sum()) / 1000.0
        km_every_year = float((of_segments["length_m"] * of_segments["wet_share_every_year"]).sum()) / 1000.0
        stops_every_year = int(of_stops["always_wet"].sum())
        for year in years:
            stops_wet = int(of_stops[f"wet_{year}"].sum())
            km_wet = float((of_segments["length_m"] * of_segments[f"wet_share_{year}"]).sum()) / 1000.0
            rows.append(
                {
                    "mode": mode,
                    "year": int(year),
                    "stops": int(len(of_stops)),
                    "stops_wet": stops_wet,
                    "stops_wet_share": round(stops_wet / len(of_stops), 4) if len(of_stops) else None,
                    "stops_wet_every_year": stops_every_year,
                    "stops_wet_not_every_year": stops_wet - stops_every_year,
                    "stops_wet_or_adjacent": int(of_stops[f"near_wet_{year}"].sum()),
                    "route_km": round(km, 3),
                    "route_km_wet": round(km_wet, 3),
                    "route_km_wet_share": round(km_wet / km, 4) if km else None,
                    "route_km_wet_every_year": round(km_every_year, 3),
                    "route_km_wet_not_every_year": round(km_wet - km_every_year, 3),
                    "shapes": int(of_segments["shape_id"].nunique()),
                    "shapes_touching_water": int(of_segments.loc[of_segments[f"wet_{year}"], "shape_id"].nunique()),
                }
            )
    return rows


def require_years(extents: pd.DataFrame, years: tuple[int, ...]) -> None:
    """Refuse a mapped layer that lacks a reported year.

    Without this a missing year would be reported as a year with nothing
    flooded, which is a different statement.
    """
    present = {int(year) for year in extents["year"]}
    missing = [year for year in years if year not in present]
    if missing:
        raise ValueError(f"the mapped flood extents hold no year {', '.join(map(str, missing))}")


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


def _mapped_wet_samples(
    area_ids: list[str | None], samples: list[np.ndarray], clipped_for_year: gpd.GeoDataFrame
) -> np.ndarray:
    """How many of each row's samples lie in its own area's extent for one year.

    ``clipped_for_year`` holds one year's extent per area, already cut to that
    area. A row is tested only against the extent of the area it belongs to.
    """
    wet = np.zeros(len(area_ids), dtype=int)
    areas = np.array(area_ids, dtype=object)
    for area_id, extent in zip(clipped_for_year["area_id"], clipped_for_year.geometry):
        members = np.flatnonzero(areas == area_id)
        if len(members):
            for points in samples:
                wet[members] += np.asarray(_inside(extent, points[members]), dtype=int)
    return wet


def _flags(area_ids: list[str | None], wet: np.ndarray) -> list[bool | None]:
    """True or False for something inside an area; None for anything outside every area."""
    return [None if area_id is None else bool(count) for area_id, count in zip(area_ids, wet)]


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
        wet = _mapped_wet_samples(area_ids, [points], clipped[clipped["year"] == year])
        flagged[f"mapped_wet_{year}"] = pd.Series(_flags(area_ids, wet), index=flagged.index, dtype=object)
    return flagged


def flag_mapped_segments(
    segments: gpd.GeoDataFrame, clipped: gpd.GeoDataFrame, areas: gpd.GeoDataFrame,
    *, years: tuple[int, ...] = MAPPED_YEARS,
) -> gpd.GeoDataFrame:
    """Add ``area_id``, ``mapped_wet_<year>`` and ``mapped_wet_share_<year>`` to route pieces.

    A piece belongs to the area its middle lies in. Its samples are tested
    against that area's extent only, so a sample that falls just outside the
    area reads dry: a small undercount at the boundary, and the price of never
    testing anything against an extent outside the areas. Outside every area
    the flag is None and the share is missing, not zero.
    """
    flagged = segments.to_crs(areas.crs).copy()
    lines = flagged.geometry.to_numpy()
    samples = _samples(lines)
    area_ids = _area_of(_middles(lines), areas)
    tested = np.array([area_id is not None for area_id in area_ids], dtype=bool)
    flagged["area_id"] = pd.Series(area_ids, index=flagged.index, dtype=object)
    for year in years:
        wet = _mapped_wet_samples(area_ids, samples, clipped[clipped["year"] == year])
        flagged[f"mapped_wet_{year}"] = pd.Series(_flags(area_ids, wet), index=flagged.index, dtype=object)
        flagged[f"mapped_wet_share_{year}"] = np.where(tested, wet / SEGMENT_SAMPLES, np.nan)
    return flagged


def summarise_mapped(
    stops: gpd.GeoDataFrame, segments: gpd.GeoDataFrame, *, years: tuple[int, ...] = MAPPED_YEARS
) -> list[dict[str, Any]]:
    """Stops and route length inside mapped flood extents, by pilot area, mode and year.

    Zero means outside the drawn extent, which is not the same as not flooded.
    """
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
                km_wet = float((of_segments["length_m"] * of_segments[f"mapped_wet_share_{year}"]).sum()) / 1000.0
                rows.append(
                    {
                        "area_id": area_id,
                        "mode": mode,
                        "year": int(year),
                        "stops": int(len(of_stops)),
                        "stops_wet": int((of_stops[f"mapped_wet_{year}"] == True).sum()),  # noqa: E712
                        "route_km": round(float(of_segments["length_m"].sum()) / 1000.0, 3),
                        "route_km_wet": round(km_wet, 3),
                    }
                )
    return rows
