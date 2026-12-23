"""Tests for post-stratifying survey respondents to population totals.

Made-up people and made-up population. One province, worked by hand:

    men    5-14: 0 people, pop 100      15-24: 3 people, pop 300
           25-44: 2 people, pop 400     45-59: 1 person, pop 200     60+: 2 people, pop 200
    women  nobody answered; population 500 across the bands

With a minimum of 2 people per cell: nobody answered for men 5-14, so those 100
are uncovered and nobody stands for them; 45-59 has one man, too few, and joins
60+ (3 people for 400). No woman answered, so all 500 women are uncovered.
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

    assert weights.loc[[0, 1, 2]].tolist() == pytest.approx([100.0] * 3)  # 15-24 only: not stretched over 5-14
    assert weights.loc[[3, 4]].tolist() == pytest.approx([200.0, 200.0])  # 25-44 stands alone
    assert weights.loc[[5, 6, 7]].tolist() == pytest.approx([400 / 3] * 3)  # 45-59 joined 60+
    assert weights.sum() == pytest.approx(1100.0)


def test_people_outside_the_frame_get_no_weight_and_are_counted() -> None:
    weights, report = sw.post_stratify(_people(), _margins(), minimum_cell=2)

    assert not set(weights.index) & {100, 101, 102}
    assert report["persons_weighted"] == 8
    assert report["persons_outside_frame"] == {
        "age_under_5_or_missing": 1, "sex_missing": 1, "province_without_population": 1,
    }


def test_merged_and_uncovered_cells_are_reported_never_imputed() -> None:
    _, report = sw.post_stratify(_people(), _margins(), minimum_cell=2)

    # A thin band joins the next band that has people. The report names the cell, with no count.
    assert report["merged_cells"] == [{"province_code": 10, "sex": "male", "age_bands": ["45-59", "60+"]}]
    # A band nobody answered for is uncovered. It is never folded into a neighbour.
    uncovered = report["uncovered_cells"]
    assert {"province_code": 10, "sex": "male", "age_bands": ["5-14"], "population": 100.0} in uncovered
    assert sum(cell["population"] for cell in uncovered) == pytest.approx(600.0)  # and all 500 women
    assert {cell["sex"] for cell in uncovered} == {"male", "female"}
    assert report["population_total"] == pytest.approx(1700.0)
    assert report["population_covered"] == pytest.approx(1100.0)
    assert report["coverage_share"] == pytest.approx(1100 / 1700, abs=1e-4)


def test_effective_sample_size_shows_what_the_weights_cost() -> None:
    _, report = sw.post_stratify(_people(), _margins(), minimum_cell=2)

    # (sum w)^2 / sum w^2 = 1100^2 / (3 * 100^2 + 2 * 200^2 + 3 * (400/3)^2)
    expected = 1100**2 / (3 * 100**2 + 2 * 200**2 + 3 * (400 / 3) ** 2)
    assert report["effective_sample_size"] == pytest.approx(expected, abs=1e-2)
    assert report["effective_sample_size"] < report["persons_weighted"]
    # A weight divided into the public population gives a cell's count, so no weight is reported.
    assert not [key for key in report if "weight" in key and key != "persons_weighted"]


def test_a_group_still_too_small_after_merging_gets_no_weight() -> None:
    """One person cannot stand for a whole province, and their weight would give their cell away."""
    people = _people().iloc[[3]]  # one man aged 30 is everyone
    margins = _margins()[lambda m: m["sex"] == "male"]

    weights, report = sw.post_stratify(people, margins, minimum_cell=2)

    assert weights.empty
    assert report["thin_cells"] == [{"province_code": 10, "sex": "male", "age_bands": ["25-44"], "population": 400.0}]
    assert report["persons_weighted"] == 0
    assert report["persons_in_thin_cells"] == 1
    assert report["population_covered"] == pytest.approx(0.0)


def test_margins_must_be_complete_and_positive() -> None:
    broken = _margins().drop(columns="population")
    with pytest.raises(ValueError, match="population"):
        sw.post_stratify(_people(), broken)
    negative = _margins().assign(population=-1)
    with pytest.raises(ValueError, match="negative"):
        sw.post_stratify(_people(), negative)
    mislabelled = _margins().replace({"age_band": {"60+": "60 plus"}})
    with pytest.raises(ValueError, match="age band"):
        sw.post_stratify(_people(), mislabelled)


# --------------------------------------------------------------------------
# margins without a sex split, and margins built from the WorldPop age rasters
# --------------------------------------------------------------------------


def test_margins_for_both_sexes_together_weight_by_province_and_age_only() -> None:
    """The staged WorldPop rasters give age bands for both sexes together."""
    people = _people().assign(sex=["male", "female"] * 4 + ["male", "male", None])
    margins = _margins().groupby(["province_code", "age_band"], as_index=False)["population"].sum().assign(sex="all")

    weights, report = sw.post_stratify(people, margins, minimum_cell=2)

    # 15-24: three people for 400. 45-59 joins 60+: three for 300 + 300. Nobody answered for 5-14.
    # 25-44 holds 500 people and three respondents: persons 3 and 4, and person 102,
    # whose sex was not recorded but is not needed here.
    assert weights.loc[[0, 1, 2]].tolist() == pytest.approx([400 / 3] * 3)
    assert weights.loc[[3, 4, 102]].tolist() == pytest.approx([500 / 3] * 3)
    assert weights.loc[[5, 6, 7]].tolist() == pytest.approx([200.0] * 3)
    assert report["stratified_by_sex"] is False
    assert report["persons_outside_frame"]["sex_missing"] == 0
    assert report["uncovered_cells"] == [
        {"province_code": 10, "sex": "all", "age_bands": ["5-14"], "population": 200.0},
    ]


def test_margins_with_a_sex_split_say_so() -> None:
    _, report = sw.post_stratify(_people(), _margins(), minimum_cell=2)

    assert report["stratified_by_sex"] is True


def test_worldpop_five_year_bands_fold_into_the_weighting_bands() -> None:
    totals = pd.DataFrame(
        {
            "province_code": [10] * 6,
            "band_code": ["00", "01", "05", "10", "15", "60"],
            "population": [9.0, 30.0, 40.0, 60.0, 70.0, 80.0],
        }
    )

    margins = sw.margins_from_age_band_totals(totals)

    by_band = margins.set_index("age_band")["population"]
    assert by_band["5-14"] == pytest.approx(100.0)  # 5-9 and 10-14
    assert by_band["15-24"] == pytest.approx(70.0)
    assert by_band["60+"] == pytest.approx(80.0)
    assert by_band.sum() == pytest.approx(250.0)  # the under-fives are outside the frame
    assert margins["sex"].unique().tolist() == ["all"]
    assert margins["province_code"].unique().tolist() == [10]


def test_province_totals_are_summed_from_the_age_rasters(tmp_path: Path) -> None:
    import geopandas as gpd
    from shapely.geometry import box

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from bkkflow.sources import population_age
    from test_pilot_publication import _write_synthetic_age_rasters

    # The stand-in rasters are 8 x 8 cells of 0.0008333 degrees from (100.4990, 13.7220).
    # Band "30" holds 100 + 5 x column; band "05" holds 40 + 2 x row; most others are zero.
    raster_dir = _write_synthetic_age_rasters(tmp_path / "agesex")
    cell = 0.0008333
    west_half = box(100.4990, 13.7220 - 8 * cell, 100.4990 + 4 * cell, 13.7220)
    everything = box(100.4990, 13.7220 - 8 * cell, 100.4990 + 8 * cell, 13.7220)
    provinces = gpd.GeoDataFrame({"province_code": [10, 11]}, geometry=[west_half, everything], crs="EPSG:4326")

    totals = population_age.province_band_totals(raster_dir, provinces)

    lookup = totals.set_index(["province_code", "band_code"])["population"]
    # columns 0..3, eight rows each: 8 x (100 + 105 + 110 + 115)
    assert lookup[(10, "30")] == pytest.approx(8 * (100 + 105 + 110 + 115))
    # all 64 cells: 8 x sum(100 + 5c for c in 0..7)
    assert lookup[(11, "30")] == pytest.approx(8 * sum(100 + 5 * c for c in range(8)))
    # rows 0..7, eight columns each: 8 x sum(40 + 2r)
    assert lookup[(11, "05")] == pytest.approx(8 * sum(40 + 2 * r for r in range(8)))
    assert lookup[(11, "20")] == pytest.approx(0.0)
    assert len(totals) == 2 * len(population_age.BAND_CODES)


def test_province_codes_are_read_from_the_iso_tag() -> None:
    from bkkflow.sources import population_age

    assert population_age.province_code_from_tags('"ISO3166-2"=>"TH-10","name:en"=>"Bangkok"') == 10
    assert population_age.province_code_from_tags('"name:en"=>"Somewhere"') is None
    assert population_age.province_code_from_tags(None) is None
    assert population_age.province_code_from_tags('"ISO3166-2"=>"LA-VT"') is None
