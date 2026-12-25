"""Post-stratification weights for household travel-survey respondents.

Neither survey carries expansion weights, so a raw sample share is not a
population share. Targets are reported twice: as the raw sample gives them,
and re-weighted so each province and age band (and sex, when the population
margins are split by sex) counts in proportion to its population.

A person's weight is their cell's population divided by the people in the
cell. What the weighting does with a cell it cannot weight well is reported,
not hidden:

* an age band nobody answered for is listed as uncovered. It is never folded
  into a neighbour, so nobody's weight is stretched to stand for it;
* an age band with too few respondents joins the next band that has people,
  and the merge is listed. People in a merged cell share one weight, so the
  merge does not correct the age mix inside it;
* a group still too small after merging gets no weight at all and is listed
  as thin: a handful of people cannot stand for a province, and their weight
  divided into the public population would give their number away;
* the effective sample size says what the unequal weights cost. It does not
  allow for people being sampled in households.

No weight and no count below the minimum is reported.

Weighting corrects the sample's age, sex and province mix. It does not correct
anything else: household vehicle ownership, and so the vehicle-access, mode and
distance targets, may carry the sample's lean in both the raw and the
re-weighted column.
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

#: (label, from, below). Neither survey covers children under five.
AGE_BANDS = (
    ("5-14", 5, 15),
    ("15-24", 15, 25),
    ("25-44", 25, 45),
    ("45-59", 45, 60),
    ("60+", 60, math.inf),
)
MARGIN_COLUMNS = ("province_code", "age_band", "sex", "population")

#: The sex value of a population margin that is not split by sex.
BOTH_SEXES = "all"

#: WorldPop five-year band codes that make up each weighting band. The codes
#: "00" (under one) and "01" (one to four) are outside the frame.
WORLDPOP_BANDS = {
    "5-14": ("05", "10"),
    "15-24": ("15", "20"),
    "25-44": ("25", "30", "35", "40"),
    "45-59": ("45", "50", "55"),
    "60+": ("60", "65", "70", "75", "80", "85", "90"),
}


def age_band(age: Any) -> str | None:
    """The age band for an age in years, or None outside the weighting frame."""
    try:
        years = float(age)
    except (TypeError, ValueError):
        return None
    if math.isnan(years):
        return None
    for label, low, high in AGE_BANDS:
        if low <= years < high:
            return label
    return None


def _merge_thin_bands(counts: list[int], minimum_cell: int) -> list[list[int]]:
    """Group the age bands that have respondents so each group holds ``minimum_cell`` people.

    Bands nobody answered for are left out entirely. The rest are taken in
    order and joined to the next until the group is large enough. A last group
    left too small joins the one before it.
    """
    groups: list[list[int]] = []
    current: list[int] = []
    for index, count in enumerate(counts):
        if count == 0:
            continue
        current.append(index)
        if sum(counts[i] for i in current) >= minimum_cell:
            groups.append(current)
            current = []
    if current:
        if groups:
            groups[-1].extend(current)
        else:
            groups.append(current)
    return groups


def margins_from_age_band_totals(totals: pd.DataFrame) -> pd.DataFrame:
    """Fold province totals by WorldPop band code into weighting margins for both sexes."""
    band_of = {code: label for label, codes in WORLDPOP_BANDS.items() for code in codes}
    framed = totals.assign(age_band=totals["band_code"].astype(str).map(band_of)).dropna(subset=["age_band"])
    margins = framed.groupby(["province_code", "age_band"], as_index=False)["population"].sum()
    return margins.assign(sex=BOTH_SEXES)[list(MARGIN_COLUMNS)]


def post_stratify(
    persons: pd.DataFrame, margins: pd.DataFrame, *, minimum_cell: int = 20
) -> tuple[pd.Series, dict[str, Any]]:
    """Return a weight for each person in the frame, indexed by person_id, and a report.

    ``margins`` holds one row per province, age band and sex with its
    population. A person with no age band, no recorded sex, or a home province
    absent from ``margins`` is outside the frame, gets no weight and is counted.

    Margins whose sex is ``"all"`` are not split by sex. People are then
    weighted by province and age band only, and a missing sex does not matter.
    """
    missing = [column for column in MARGIN_COLUMNS if column not in margins.columns]
    if missing:
        raise ValueError(f"population margins lack: {', '.join(missing)}")
    if (pd.to_numeric(margins["population"], errors="coerce") < 0).any():
        raise ValueError("population margins hold a negative population")
    labels = [label for label, _, _ in AGE_BANDS]
    unknown_bands = sorted(set(margins["age_band"].astype(str)) - set(labels))
    if unknown_bands:
        raise ValueError(f"population margins hold an unknown age band: {', '.join(unknown_bands)}")
    population = (
        margins.assign(population=pd.to_numeric(margins["population"], errors="coerce").fillna(0.0))
        .groupby(["province_code", "sex", "age_band"])["population"].sum()
    )
    provinces = set(margins["province_code"].unique())
    by_sex = set(margins["sex"].unique()) != {BOTH_SEXES}
    sexes = ("male", "female") if by_sex else (BOTH_SEXES,)

    people = persons[["person_id", "province_code", "age", "sex"]].copy()
    if not by_sex:
        people["sex"] = BOTH_SEXES
    people["age_band"] = people["age"].map(age_band)
    no_age = people["age_band"].isna()
    no_sex = ~no_age & ~people["sex"].isin(sexes)
    no_province = ~no_age & ~no_sex & ~people["province_code"].isin(provinces)
    frame = people[~no_age & ~no_sex & ~no_province]
    respondents = frame.groupby(["province_code", "sex", "age_band"]).size()

    weights: dict[Any, float] = {}
    merged: list[dict[str, Any]] = []
    uncovered: list[dict[str, Any]] = []
    thin: list[dict[str, Any]] = []
    people_in_thin_cells = 0
    covered_population = 0.0
    for province in sorted(provinces):
        for sex in sexes:
            counts = [int(respondents.get((province, sex, label), 0)) for label in labels]
            totals = [float(population.get((province, sex, label), 0.0)) for label in labels]
            where = {"province_code": int(province), "sex": sex}
            for index, label in enumerate(labels):
                if counts[index] == 0 and totals[index] > 0:
                    uncovered.append({**where, "age_bands": [label], "population": totals[index]})
            for group in _merge_thin_bands(counts, minimum_cell):
                bands = [labels[i] for i in group]
                people_in_group = sum(counts[i] for i in group)
                population_in_group = sum(totals[i] for i in group)
                if people_in_group < minimum_cell:
                    thin.append({**where, "age_bands": bands, "population": population_in_group})
                    people_in_thin_cells += people_in_group
                    continue
                if len(group) > 1:
                    merged.append({**where, "age_bands": bands})
                covered_population += population_in_group
                members = frame[
                    (frame["province_code"] == province) & (frame["sex"] == sex) & frame["age_band"].isin(bands)
                ]
                weight = population_in_group / people_in_group
                weights.update(dict.fromkeys(members["person_id"].tolist(), weight))

    series = pd.Series(weights, dtype="float64").rename("weight")
    series.index.name = "person_id"
    total = float(population.sum())
    squared = float((series**2).sum())
    report: dict[str, Any] = {
        "method": "post-stratification by home province, sex and age band"
        if by_sex else "post-stratification by home province and age band",
        "stratified_by_sex": by_sex,
        "age_bands": labels,
        "minimum_cell": int(minimum_cell),
        "persons_weighted": int(len(series)),
        "persons_in_thin_cells": people_in_thin_cells,
        "persons_outside_frame": {
            "age_under_5_or_missing": int(no_age.sum()),
            "sex_missing": int(no_sex.sum()),
            "province_without_population": int(no_province.sum()),
        },
        "population_total": total,
        "population_covered": covered_population,
        "coverage_share": round(covered_population / total, 4) if total else None,
        "merged_cells": merged,
        "uncovered_cells": uncovered,
        "thin_cells": thin,
        "effective_sample_size": round(float(series.sum()) ** 2 / squared, 2) if squared else 0.0,
    }
    return series, report
