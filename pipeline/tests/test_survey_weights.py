"""Tests for post-stratifying survey respondents to population totals.

Made-up people and made-up population. One province, worked by hand:

    men    5-14: 0 people, pop 100      15-24: 3 people, pop 300
           25-44: 2 people, pop 400     45-59: 1 person, pop 200     60+: 2 people, pop 200
    women  nobody answered; population 500 across the bands

With a minimum of 2 people per cell, 5-14 joins 15-24 (3 people for 400) and
45-59 joins 60+ (3 people for 400).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bkkflow import survey_weights as sw  # noqa: E402


def _people() -> pd.DataFrame:
    ages = [16, 20, 24, 30, 40, 50, 61, 75]
    people = pd.DataFrame({"person_id": range(len(ages)), "province_code": 10, "age": ages, "sex": "male"})
    extra = pd.DataFrame(
        {
            "person_id": [100, 101, 102],
            "province_code": [10, 99, 10],
            "age": [3.0, 30.0, 30.0],  # under five; a province with no population row; no sex recorded
            "sex": ["male", "male", None],
        }
    )
    return pd.concat([people, extra], ignore_index=True)


def _margins() -> pd.DataFrame:
    rows = []
    for band, men, women in (("5-14", 100, 100), ("15-24", 300, 100), ("25-44", 400, 100), ("45-59", 200, 100), ("60+", 200, 100)):
        rows.append({"province_code": 10, "age_band": band, "sex": "male", "population": men})
        rows.append({"province_code": 10, "age_band": band, "sex": "female", "population": women})
    return pd.DataFrame(rows)


def test_age_bands_cover_five_and_over() -> None:
    assert [sw.age_band(age) for age in (5, 14.9, 15, 24, 25, 44, 45, 59, 60, 101)] == [
        "5-14", "5-14", "15-24", "15-24", "25-44", "25-44", "45-59", "45-59", "60+", "60+",
    ]
    assert sw.age_band(4.9) is None and sw.age_band(float("nan")) is None


def test_each_person_stands_for_their_cell_population_shared_equally() -> None:
    weights, _ = sw.post_stratify(_people(), _margins(), minimum_cell=2)

    assert weights.loc[[0, 1, 2]].tolist() == pytest.approx([400 / 3] * 3)  # 5-14 joined 15-24
    assert weights.loc[[3, 4]].tolist() == pytest.approx([200.0, 200.0])  # 25-44 stands alone
    assert weights.loc[[5, 6, 7]].tolist() == pytest.approx([400 / 3] * 3)  # 45-59 joined 60+
    assert weights.sum() == pytest.approx(1200.0)


def test_people_outside_the_frame_get_no_weight_and_are_counted() -> None:
    weights, report = sw.post_stratify(_people(), _margins(), minimum_cell=2)

    assert not set(weights.index) & {100, 101, 102}
    assert report["persons_weighted"] == 8
    assert report["persons_outside_frame"] == {
        "age_under_5_or_missing": 1, "sex_missing": 1, "province_without_population": 1,
    }


def test_merged_and_uncovered_cells_are_reported_never_imputed() -> None:
    _, report = sw.post_stratify(_people(), _margins(), minimum_cell=2)

    assert report["merged_cells"] == [
        {"province_code": 10, "sex": "male", "age_bands": ["5-14", "15-24"], "respondents": 3},
        {"province_code": 10, "sex": "male", "age_bands": ["45-59", "60+"], "respondents": 3},
    ]
    # No woman answered: that population is uncovered, and nobody's weight is stretched to cover it.
    assert report["uncovered_cells"] == [
        {"province_code": 10, "sex": "female", "age_bands": ["5-14", "15-24", "25-44", "45-59", "60+"], "population": 500.0},
    ]
    assert report["population_total"] == pytest.approx(1700.0)
    assert report["population_covered"] == pytest.approx(1200.0)
    assert report["coverage_share"] == pytest.approx(1200 / 1700, abs=1e-4)


def test_effective_sample_size_shows_what_the_weights_cost() -> None:
    _, report = sw.post_stratify(_people(), _margins(), minimum_cell=2)

    # (sum w)^2 / sum w^2 = 1200^2 / (6 * (400/3)^2 + 2 * 200^2)
    assert report["effective_sample_size"] == pytest.approx(1200**2 / (6 * (400 / 3) ** 2 + 2 * 200**2), abs=1e-2)
    assert report["effective_sample_size"] < report["persons_weighted"]
    assert report["largest_weight"] == pytest.approx(200.0)
    assert report["smallest_weight"] == pytest.approx(400 / 3, abs=1e-3)


def test_a_group_still_too_small_after_merging_is_weighted_and_flagged() -> None:
    people = _people().iloc[[3]]  # one man aged 30 is everyone
    margins = _margins()[lambda m: m["sex"] == "male"]

    weights, report = sw.post_stratify(people, margins, minimum_cell=2)

    assert weights.tolist() == pytest.approx([1200.0])
    assert report["thin_cells"] == [
        {"province_code": 10, "sex": "male", "age_bands": ["5-14", "15-24", "25-44", "45-59", "60+"], "respondents": 1},
    ]


def test_margins_must_be_complete_and_positive() -> None:
    broken = _margins().drop(columns="population")
    with pytest.raises(ValueError, match="population"):
        sw.post_stratify(_people(), broken)
    negative = _margins().assign(population=-1)
    with pytest.raises(ValueError, match="negative"):
        sw.post_stratify(_people(), negative)
