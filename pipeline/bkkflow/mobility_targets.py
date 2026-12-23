"""Mobility targets computed from household travel-survey tables.

A target is evidence about one thing the mobility model assumes: how many trips
a person makes, who makes a trip for each purpose, when trips start, how long
people stay, how far and by what mode they travel, and what vehicle access and
travel ability they have. Each target is a tidy row that says which survey it
came from, how it was weighted and how many people are behind it.

Targets are evidence, not parameters. Nothing here changes a model prior.

Disclosure rule: a cell with fewer people than the project's minimum reported
count shows neither its value nor its count. Where the cells are shares of one
total and exactly one would be hidden, the next smallest is hidden too, because
the hidden count could otherwise be found by subtraction. A category nobody is
in has no row at all.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .util import REPO_ROOT, read_json

COLUMNS = ("target", "survey", "weighting", "group", "statistic", "value", "respondents", "suppressed")

#: Trip distance bands in kilometres: (label, from, below).
DISTANCE_BANDS = (
    ("0-1", 0.0, 1.0),
    ("1-2", 1.0, 2.0),
    ("2-5", 2.0, 5.0),
    ("5-10", 5.0, 10.0),
    ("10-20", 10.0, 20.0),
    ("20+", 20.0, np.inf),
)
QUANTILES = (("p05", 0.05), ("p25", 0.25), ("p50", 0.50), ("p75", 0.75), ("p95", 0.95))


def minimum_reported_count() -> int:
    """The project's privacy floor for any reported count."""
    return int(read_json(REPO_ROOT / "config" / "population.json")["privacy"]["minimum_reported_count"])


def _weighted_quantile(values: np.ndarray, weights: np.ndarray, quantile: float) -> float:
    """The lowest value at which the cumulative weight reaches ``quantile``."""
    order = np.argsort(values, kind="stable")
    cumulative = np.cumsum(weights[order]) / weights.sum()
    return float(values[order][np.searchsorted(cumulative, quantile, side="left").clip(max=len(values) - 1)])


class _Cells:
    """Collects target cells before suppression is applied."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def add(
        self, target: str, group: str, statistic: str, value: float, respondents: int,
        *, partition: str | None = None,
    ) -> None:
        self.rows.append(
            {
                "target": target, "group": group, "statistic": statistic, "value": float(value),
                "respondents": int(respondents), "partition": partition,
            }
        )

    def shares(self, target: str, frame: pd.DataFrame, by: str, label: str, *, partition: str, prefix: str = "") -> None:
        """Shares of one total, one cell per category of ``by``. ``frame`` holds person_id and _w."""
        frame = frame[frame[by].notna()]
        total = frame["_w"].sum()
        if total <= 0:
            return
        for category, members in frame.groupby(by, sort=True):
            self.add(
                target, f"{prefix}{label}={category}", "share", members["_w"].sum() / total,
                members["person_id"].nunique(), partition=partition,
            )

    def spread(self, target: str, group: str, values: pd.Series, weights: pd.Series, persons: pd.Series) -> None:
        """Mean, standard deviation and quantiles of one group of values."""
        keep = values.notna() & weights.notna()
        v, w = values[keep].to_numpy(dtype="float64"), weights[keep].to_numpy(dtype="float64")
        if len(v) == 0 or w.sum() <= 0:
            return
        respondents = int(persons[keep].nunique())
        mean = float(np.average(v, weights=w))
        self.add(target, group, "mean", mean, respondents)
        self.add(target, group, "sd", float(np.sqrt(np.average((v - mean) ** 2, weights=w))), respondents)
        for name, quantile in QUANTILES:
            self.add(target, group, name, _weighted_quantile(v, w, quantile), respondents)


def _suppress(rows: list[dict[str, Any]], minimum_count: int) -> pd.DataFrame:
    table = pd.DataFrame(rows, columns=["target", "group", "statistic", "value", "respondents", "partition"])
    table["suppressed"] = table["respondents"] < minimum_count
    for _, cells in table[table["partition"].notna()].groupby("partition"):
        hidden = cells["suppressed"]
        if hidden.sum() == 1 and (~hidden).sum() >= 1:
            # Hide the next smallest too, or the lone hidden count is the total minus the rest.
            table.loc[cells.loc[~hidden, "respondents"].idxmin(), "suppressed"] = True
    table["value"] = table["value"].where(~table["suppressed"])
    table["respondents"] = table["respondents"].astype("float64").where(~table["suppressed"])
    return table.drop(columns="partition")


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
    the weighting frame and is left out of the weighted table. Respondent
    counts are always numbers of people, never sums of weights.
    """
    minimum_count = minimum_reported_count() if minimum_count is None else minimum_count
    people = persons.copy()
    people["_w"] = 1.0 if weights is None else people["person_id"].map(weights)
    people = people[people["_w"].notna() & (people["_w"] > 0)]
    journeys = trips.merge(people[["person_id", "_w"]], on="person_id", how="inner")
    cells = _Cells()
    population = people["_w"].sum()
    if population <= 0:
        return pd.DataFrame(columns=list(COLUMNS))
    everyone = int(people["person_id"].nunique())

    # ---- how many trips, and who makes none
    cells.add("trips_per_person_day", "all", "mean", journeys["_w"].sum() / population, everyone)
    made_trip = np.where(people["zero_trip"], "no", "yes")
    cells.shares("trip_making", people.assign(made_trip=made_trip), "made_trip", "made_trip", partition="trip_making")

    # ---- who makes at least one trip for each purpose (home is the way back, not a purpose)
    for purpose, group in journeys[journeys["purpose_common"] != "home"].groupby("purpose_common", sort=True):
        takers = group.drop_duplicates("person_id")
        cells.add("participation", f"purpose={purpose}", "share", takers["_w"].sum() / population, len(takers))

    # ---- when trips start
    timed = journeys[journeys["depart_s"].notna()].copy()
    timed["hour"] = (timed["depart_s"] // 3600).astype(int)
    for purpose, group in timed.groupby("purpose_common", sort=True):
        cells.spread("departure_hour", f"purpose={purpose}", group["depart_s"] / 3600.0, group["_w"], group["person_id"])
        cells.shares(
            "departure_hour_share", group, "hour", "hour",
            partition=f"departure:{purpose}", prefix=f"purpose={purpose};",
        )

    # ---- how long people stay: out-and-back days, from arriving to leaving for home
    per_person = journeys.groupby("person_id")["trip_no"].transform("size")
    pairs = journeys[per_person == 2].sort_values(["person_id", "trip_no"])
    out, back = pairs.groupby("person_id").nth(0), pairs.groupby("person_id").nth(1)
    out, back = out.set_index("person_id"), back.set_index("person_id")
    stays = out.assign(stay_s=back["depart_s"] - out["arrive_s"], back_purpose=back["purpose_common"])
    stays = stays[(stays["back_purpose"] == "home") & (stays["stay_s"] > 0)].reset_index()
    for purpose, group in stays.groupby("purpose_common", sort=True):
        cells.spread("stay_duration_s", f"purpose={purpose}", group["stay_s"], group["_w"], group["person_id"])

    # ---- how far, and by what
    measured = journeys[journeys["distance_km"].notna() & (journeys["distance_km"] >= 0)].copy()
    for mode, group in measured.groupby("mode", sort=True):
        cells.spread("trip_distance_km", f"mode={mode}", group["distance_km"], group["_w"], group["person_id"])
    for label, low, high in DISTANCE_BANDS:
        band = measured[(measured["distance_km"] >= low) & (measured["distance_km"] < high)]
        if band.empty:
            continue
        cells.shares(
            "mode_share_by_distance", band, "mode", "mode",
            partition=f"mode:{label}", prefix=f"distance_km={label};",
        )
        # The model's own split: walking or cycling against everything else.
        known = band[band["mode"] != "unknown"]
        split = np.where(known["mode"] == "walk_cycle", "walk_cycle", "vehicle")
        cells.shares(
            "walk_or_vehicle_by_distance", known.assign(split=split), "split", "split",
            partition=f"split:{label}", prefix=f"distance_km={label};",
        )

    # ---- what people have and can do
    access = np.where(
        people["household_car"], "car", np.where(people["household_motorcycle"], "motorcycle_only", "none")
    )
    cells.shares("vehicle_access", people.assign(access=access), "access", "access", partition="vehicle_access")
    cells.shares("travel_ability", people, "travel_ability", "ability", partition="travel_ability")
    for column, period in (("weekly_trips_before_covid", "before_covid"), ("weekly_trips_during_covid", "during_covid")):
        cells.shares(
            "weekly_trips", people, column, "trips", partition=f"weekly:{period}", prefix=f"period={period};",
        )

    table = _suppress(cells.rows, minimum_count)
    table.insert(1, "survey", str(persons["survey"].iloc[0]) if len(persons) else "")
    table.insert(2, "weighting", weighting)
    return table[list(COLUMNS)]
