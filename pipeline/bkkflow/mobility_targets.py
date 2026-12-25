"""Mobility targets computed from household travel-survey tables.

A target is evidence about one thing the mobility model assumes: how many trips
a person makes, who makes a trip for each purpose, when trips start, how long
people stay, how far and by what mode they travel, and what vehicle access and
travel ability they have. Each target is a tidy row that says which survey it
came from, how it was weighted and how many people are behind it.

Targets are evidence, not parameters. Nothing here changes a model prior, and
no interval is given: people are clustered in households and weighted, so a
difference between two rows is not a tested difference.

Disclosure rule, applied to one table at a time and across the tables that
describe the same trips:

* a cell with fewer people than the project's minimum reported count shows
  neither its value nor its count;
* a share is also hidden when the people *not* in it are that few;
* where cells are shares of one total, hidden cells must together hold at
  least the minimum, so further cells are hidden until they do. Among modes
  the extra cell is another vehicle mode, never walking, because the
  walk-or-vehicle split publishes the walking share separately;
* distance statistics for a mode are hidden whenever that mode's share is;
* the 5th and 95th percentiles need five times the minimum, since with few
  people behind them they are one person's own value;
* a category nobody is in has no row at all.

This blunts subtraction between the published tables. It is not a proof against
every comparison of overlapping tables, which is one reason the table stays
private.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .util import REPO_ROOT, read_json

COLUMNS = ("target", "survey", "weighting", "group", "statistic", "value", "respondents", "suppressed")

#: Trip distance bands in kilometres: (label, from, below). 0.5 km is the floor
#: of the 2021 survey and 1.2 km is the model's walking threshold.
DISTANCE_BANDS = (
    ("0-0.5", 0.0, 0.5),
    ("0.5-1.2", 0.5, 1.2),
    ("1.2-2", 1.2, 2.0),
    ("2-5", 2.0, 5.0),
    ("5-10", 5.0, 10.0),
    ("10-20", 10.0, 20.0),
    ("20+", 20.0, np.inf),
)
SHORT_TRIP_KM = 0.5
MODEL_WALK_THRESHOLD_KM = 1.2
QUANTILES = (("p25", 0.25), ("p50", 0.50), ("p75", 0.75))
TAIL_QUANTILES = (("p05", 0.05), ("p95", 0.95))
#: Tail quantiles need this many times the minimum count.
TAIL_FACTOR = 5
#: Statistics on clock times count a day from this hour, so the small hours
#: belong to the evening before and do not drag a mean toward noon.
DAY_START_HOUR = 3

PRIVATE_MODES = ("car", "motorcycle")


def minimum_reported_count() -> int:
    """The project's privacy floor for any reported count."""
    return int(read_json(REPO_ROOT / "config" / "population.json")["privacy"]["minimum_reported_count"])


def _weighted_quantile(values: np.ndarray, weights: np.ndarray, quantile: float) -> float:
    """The lowest value at which the cumulative weight reaches ``quantile``."""
    order = np.argsort(values, kind="stable")
    cumulative = np.cumsum(weights[order]) / weights.sum()
    return float(values[order][np.searchsorted(cumulative, quantile, side="left").clip(max=len(values) - 1)])


def _side(mode: str) -> str:
    """Which side of the walk-or-vehicle split a mode group is on."""
    return {"walk_cycle": "walk", "unknown": "unknown"}.get(mode, "vehicle")


class _Cells:
    """Collects target cells before suppression is applied."""

    def __init__(self, minimum_count: int) -> None:
        self.minimum_count = minimum_count
        self.rows: list[dict[str, Any]] = []

    def add(
        self, target: str, group: str, statistic: str, value: float, respondents: int,
        *, partition: str | None = None, side: str | None = None, link: str | None = None,
        others: int | None = None,
    ) -> None:
        self.rows.append(
            {
                "target": target, "group": group, "statistic": statistic, "value": float(value),
                "respondents": int(respondents), "partition": partition, "side": side, "link": link,
                "others": others,
            }
        )

    def shares(
        self, target: str, frame: pd.DataFrame, by: str, label: str, *, partition: str,
        prefix: str = "", sides: bool = False, link: str | None = None,
    ) -> None:
        """Shares of one total, one cell per category of ``by``. ``frame`` holds person_id and _w."""
        frame = frame[frame[by].notna()]
        total = frame["_w"].sum()
        if total <= 0:
            return
        for category, members in frame.groupby(by, sort=True):
            self.add(
                target, f"{prefix}{label}={category}", "share", members["_w"].sum() / total,
                members["person_id"].nunique(), partition=partition,
                side=_side(str(category)) if sides else None,
                link=f"{link}:{category}" if link else None,
            )

    def spread(
        self, target: str, group: str, values: pd.Series, weights: pd.Series, persons: pd.Series,
        *, link: str | None = None,
    ) -> None:
        """Mean, standard deviation and quantiles of one group of values."""
        keep = values.notna() & weights.notna()
        v, w = values[keep].to_numpy(dtype="float64"), weights[keep].to_numpy(dtype="float64")
        if len(v) == 0 or w.sum() <= 0:
            return
        respondents = int(persons[keep].nunique())
        mean = float(np.average(v, weights=w))
        self.add(target, group, "mean", mean, respondents, link=link)
        self.add(target, group, "sd", float(np.sqrt(np.average((v - mean) ** 2, weights=w))), respondents, link=link)
        quantiles = QUANTILES + (TAIL_QUANTILES if respondents >= TAIL_FACTOR * self.minimum_count else ())
        for name, quantile in quantiles:
            self.add(target, group, name, _weighted_quantile(v, w, quantile), respondents, link=link)


def _suppress(rows: list[dict[str, Any]], minimum_count: int) -> pd.DataFrame:
    columns = ["target", "group", "statistic", "value", "respondents", "partition", "side", "link", "others"]
    table = pd.DataFrame(rows, columns=columns)
    too_few_others = table["others"].notna() & (table["others"] > 0) & (table["others"] < minimum_count)
    table["suppressed"] = (table["respondents"] < minimum_count) | too_few_others

    for _, cells in table[table["partition"].notna()].groupby("partition"):
        hidden = cells["suppressed"].copy()
        # Hide further cells until the hidden ones together hold enough people,
        # or a lone hidden count is the total minus the rest.
        while hidden.any() and not hidden.all() and (
            hidden.sum() == 1 or cells.loc[hidden, "respondents"].sum() < minimum_count
        ):
            visible = cells[~hidden]
            hidden_sides = set(cells.loc[hidden, "side"].dropna())
            same_side = visible[visible["side"].isin(hidden_sides)] if hidden_sides else visible.iloc[0:0]
            pool = same_side if len(same_side) else visible
            hidden[pool["respondents"].idxmin()] = True
        table.loc[hidden[hidden].index, "suppressed"] = True

    # Rows that describe the same group of trips are hidden together.
    linked = table[table["link"].notna()]
    hidden_links = set(linked.loc[linked["suppressed"], "link"])
    table.loc[table["link"].isin(hidden_links), "suppressed"] = True

    table["value"] = table["value"].where(~table["suppressed"])
    table["respondents"] = table["respondents"].astype("float64").where(~table["suppressed"])
    return table.drop(columns=["partition", "side", "link", "others"])


def _trip_rate(cells: _Cells, people: pd.DataFrame, journeys: pd.DataFrame, suffix: str) -> None:
    """Trips per person and the share who made none, for one set of trips."""
    population = people["_w"].sum()
    cells.add(f"trips_per_person_day{suffix}", "all", "mean", journeys["_w"].sum() / population, people["person_id"].nunique())
    travelled = people["person_id"].isin(set(journeys["person_id"]))
    made_trip = np.where(travelled, "yes", "no")
    cells.shares(
        f"trip_making{suffix}", people.assign(made_trip=made_trip), "made_trip", "made_trip",
        partition=f"trip_making{suffix}",
    )


def build_targets(
    persons: pd.DataFrame,
    trips: pd.DataFrame,
    *,
    weights: pd.Series | None = None,
    weighting: str = "unweighted",
    minimum_count: int | None = None,
) -> pd.DataFrame:
    """Compute every target for one survey.

    ``weights`` maps person_id to a weight. A person with no weight is outside
    the weighting frame and is left out of the table. Respondent counts are
    always numbers of people, never sums of weights.
    """
    minimum_count = minimum_reported_count() if minimum_count is None else minimum_count
    people = persons.copy()
    people["_w"] = 1.0 if weights is None else people["person_id"].map(weights)
    people = people[people["_w"].notna() & (people["_w"] > 0)]
    if people.empty:
        return pd.DataFrame(columns=list(COLUMNS))
    known_access = people["household_car"].notna() & people["household_motorcycle"].notna()
    people["access"] = np.where(
        ~known_access, None,
        np.where(people["household_car"] == True, "car",  # noqa: E712 - object column of True/False/None
                 np.where(people["household_motorcycle"] == True, "motorcycle_only", "none")),  # noqa: E712
    )
    journeys = trips.merge(people[["person_id", "_w", "access"]], on="person_id", how="inner")
    cells = _Cells(minimum_count)
    population = people["_w"].sum()
    everyone = int(people["person_id"].nunique())

    # ---- how many trips, and who makes none; again for trips over 500 m only,
    #      which is all one of the surveys recorded
    _trip_rate(cells, people, journeys, "")
    _trip_rate(cells, people, journeys[journeys["distance_km"] > SHORT_TRIP_KM], "_over_500m")

    # ---- who makes at least one trip for each purpose (home is the way back, not a purpose)
    for purpose, group in journeys[journeys["purpose_common"] != "home"].groupby("purpose_common", sort=True):
        takers = group.drop_duplicates("person_id")
        cells.add(
            "participation", f"purpose={purpose}", "share", takers["_w"].sum() / population, len(takers),
            others=everyone - len(takers),
        )

    # ---- when trips start
    timed = journeys[journeys["depart_s"].notna()].copy()
    timed["hour"] = (timed["depart_s"] // 3600).astype(int)
    day_hour = timed["depart_s"] / 3600.0
    timed["day_hour"] = day_hour.where(day_hour >= DAY_START_HOUR, day_hour + 24.0)
    for purpose, group in timed.groupby("purpose_common", sort=True):
        cells.spread("departure_hour", f"purpose={purpose}", group["day_hour"], group["_w"], group["person_id"])
        cells.shares(
            "departure_hour_share", group, "hour", "hour",
            partition=f"departure:{purpose}", prefix=f"purpose={purpose};",
        )

    # ---- how long people stay: from arriving somewhere to setting off again
    ordered = journeys.sort_values(["person_id", "trip_no"], kind="stable")
    next_departure = ordered.groupby("person_id")["depart_s"].shift(-1)
    stays = ordered.assign(stay_s=next_departure - ordered["arrive_s"])
    stays = stays[(stays["purpose_common"] != "home") & (stays["stay_s"] > 0)]
    for purpose, group in stays.groupby("purpose_common", sort=True):
        cells.spread("stay_duration_s", f"purpose={purpose}", group["stay_s"], group["_w"], group["person_id"])

    # ---- how far, and by what
    cells.shares("mode_share", journeys, "mode", "mode", partition="mode_share", sides=True, link="mode")
    measured = journeys[journeys["distance_km"].notna() & (journeys["distance_km"] >= 0)].copy()
    for mode, group in measured.groupby("mode", sort=True):
        cells.spread(
            "trip_distance_km", f"mode={mode}", group["distance_km"], group["_w"], group["person_id"],
            link=f"mode:{mode}",
        )
    # The model's own split: walking or cycling against everything else.
    measured["split"] = np.where(
        measured["mode"] == "walk_cycle", "walk_cycle", np.where(measured["mode"] == "unknown", "unknown", "vehicle")
    )
    for label, low, high in DISTANCE_BANDS:
        band = measured[(measured["distance_km"] >= low) & (measured["distance_km"] < high)]
        cells.shares(
            "walk_or_vehicle_by_distance", band, "split", "split",
            partition=f"split:{label}", prefix=f"distance_km={label};",
        )
    # Beyond the model's walking threshold: what do people use, given what the household owns?
    longer = measured[(measured["distance_km"] >= MODEL_WALK_THRESHOLD_KM) & measured["access"].notna()].copy()
    longer["use"] = np.where(
        longer["mode"] == "walk_cycle", "walk_cycle",
        np.where(longer["mode"].isin(PRIVATE_MODES), "private_vehicle",
                 np.where(longer["mode"] == "unknown", "unknown", "public_or_hired")),
    )
    for access, group in longer.groupby("access", sort=True):
        cells.shares(
            "long_trip_mode_by_access", group, "use", "mode",
            partition=f"long:{access}", prefix=f"access={access};", sides=True,
        )

    # ---- what people have and can do
    cells.shares("vehicle_access", people, "access", "access", partition="vehicle_access")
    cells.shares("travel_ability", people, "travel_ability", "ability", partition="travel_ability")
    for column, period in (("weekly_trips_before_covid", "before_covid"), ("weekly_trips_during_covid", "during_covid")):
        cells.shares(
            "weekly_trips", people, column, "trips", partition=f"weekly:{period}", prefix=f"period={period};",
        )

    table = _suppress(cells.rows, minimum_count)
    table.insert(1, "survey", str(persons["survey"].iloc[0]) if len(persons) else "")
    table.insert(2, "weighting", weighting)
    return table[list(COLUMNS)]
