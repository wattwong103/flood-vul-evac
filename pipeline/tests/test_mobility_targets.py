"""Tests for mobility targets computed from travel-survey tables.

The people and trips here are made up and small enough to work by hand.
Most tests set the minimum count to 1 to check values; suppression has its
own tests.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bkkflow import mobility_targets as mt  # noqa: E402
from bkkflow.sources.travel_survey import PURPOSE_COMMON  # noqa: E402

H = 3600


def _people() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "survey": "made_up",
            "person_id": [0, 1, 2, 3, 4, 5],
            "province_code": [10, 10, 11, 11, 10, 12],
            "age": [30.0, 41.0, 12.0, 67.0, 35.0, 80.0],
            "sex": ["male", "female", "female", "male", "female", "male"],
            "household_car": [True, False, False, False, True, False],
            "household_motorcycle": [False, True, False, False, True, True],
            "travel_ability": ["unaided", "unaided", "unaided", "needs_help", "unaided", "cannot_travel"],
            "weekly_trips_before_covid": ["9-12", "9-12", "9-12", "5-8", "13-16", "0-4"],
            "weekly_trips_during_covid": ["9-12", "5-8", "5-8", "0-4", "9-12", "0-4"],
            "zero_trip": [False, False, False, False, False, True],
        }
    )


def _trip(person: int, no: int, purpose: str, depart_h: float, arrive_h: float, mode: str, km: float) -> dict:
    return {
        "survey": "made_up", "person_id": person, "trip_no": no, "purpose": purpose,
        "purpose_common": PURPOSE_COMMON[purpose], "mode": mode,
        "depart_s": depart_h * H, "arrive_s": arrive_h * H,
        "travel_min": (arrive_h - depart_h) * 60, "distance_km": km,
    }


def _trips() -> pd.DataFrame:
    return pd.DataFrame(
        [
            _trip(0, 1, "work", 7.0, 7.5, "car", 10), _trip(0, 2, "home", 17.0, 17.5, "car", 10),
            _trip(1, 1, "work", 8.0, 8.5, "motorcycle", 4), _trip(1, 2, "home", 18.0, 18.5, "motorcycle", 4),
            _trip(2, 1, "education", 7.0, 7.25, "walk_cycle", 0.8), _trip(2, 2, "home", 15.0, 15.25, "walk_cycle", 0.8),
            _trip(3, 1, "personal_errands", 10.0, 10.5, "bus_van", 3), _trip(3, 2, "home", 12.0, 12.5, "bus_van", 3),
            _trip(4, 1, "work", 7.0, 7.75, "car", 10), _trip(4, 2, "shopping_social", 12.0, 12.25, "car", 1.5),
            _trip(4, 3, "home", 18.0, 18.75, "car", 10),
        ]
    )


def _value(table: pd.DataFrame, target: str, statistic: str, group: str = "all") -> float:
    row = table[(table["target"] == target) & (table["statistic"] == statistic) & (table["group"] == group)]
    assert len(row) == 1, f"{target} / {statistic} / {group}: {len(row)} rows"
    return row["value"].iloc[0]


def _targets(**kwargs) -> pd.DataFrame:
    kwargs.setdefault("minimum_count", 1)
    return mt.build_targets(_people(), _trips(), **kwargs)


def test_every_row_says_what_it_is_and_how_many_people_are_behind_it() -> None:
    table = _targets()

    assert list(table.columns) == [
        "target", "survey", "weighting", "group", "statistic", "value", "respondents", "suppressed",
    ]
    assert table["survey"].unique().tolist() == ["made_up"]
    assert table["weighting"].unique().tolist() == ["unweighted"]
    assert table["respondents"].notna().all() and not table["suppressed"].any()


def test_trip_rate_counts_people_who_made_no_trip() -> None:
    table = _targets()

    assert _value(table, "trips_per_person_day", "mean") == pytest.approx(11 / 6)
    assert _value(table, "trip_making", "share", "made_trip=no") == pytest.approx(1 / 6)
    assert _value(table, "trip_making", "share", "made_trip=yes") == pytest.approx(5 / 6)


def test_participation_is_the_share_of_people_with_at_least_one_trip_for_the_purpose() -> None:
    table = _targets()

    assert _value(table, "participation", "share", "purpose=work") == pytest.approx(3 / 6)
    assert _value(table, "participation", "share", "purpose=education") == pytest.approx(1 / 6)
    assert _value(table, "participation", "share", "purpose=other") == pytest.approx(2 / 6)
    assert table[(table["target"] == "participation") & (table["group"] == "purpose=home")].empty


def test_departure_time_is_reported_by_purpose() -> None:
    table = _targets()

    # work trips leave at 7, 8 and 7 o'clock
    assert _value(table, "departure_hour", "mean", "purpose=work") == pytest.approx(22 / 3)
    assert _value(table, "departure_hour_share", "share", "purpose=work;hour=7") == pytest.approx(2 / 3)
    assert _value(table, "departure_hour_share", "share", "purpose=work;hour=8") == pytest.approx(1 / 3)


def test_time_at_the_destination_uses_out_and_back_days_only() -> None:
    table = _targets()

    # person 0: 07:30 to 17:00 = 9.5 h; person 1: 08:30 to 18:00 = 9.5 h. Person 4 made three trips.
    assert _value(table, "stay_duration_s", "mean", "purpose=work") == pytest.approx(9.5 * H)
    row = table[(table["target"] == "stay_duration_s") & (table["group"] == "purpose=work") & (table["statistic"] == "mean")]
    assert row["respondents"].iloc[0] == 2


def test_mode_share_is_reported_within_each_distance_band() -> None:
    table = _targets()

    assert _value(table, "mode_share_by_distance", "share", "distance_km=0-1;mode=walk_cycle") == pytest.approx(1.0)
    assert _value(table, "mode_share_by_distance", "share", "distance_km=2-5;mode=motorcycle") == pytest.approx(0.5)
    assert _value(table, "mode_share_by_distance", "share", "distance_km=2-5;mode=bus_van") == pytest.approx(0.5)
    # The model's own split: walking or cycling against everything else.
    assert _value(table, "walk_or_vehicle_by_distance", "share", "distance_km=0-1;split=walk_cycle") == pytest.approx(1.0)
    assert _value(table, "walk_or_vehicle_by_distance", "share", "distance_km=10-20;split=vehicle") == pytest.approx(1.0)
    # A category nobody is in has no row; it is not reported as a zero with a count.
    assert table[table["group"] == "distance_km=0-1;split=vehicle"].empty


def test_trip_distance_is_reported_by_mode() -> None:
    table = _targets()

    # car trips: 1.5, 10, 10, 10, 10 km
    assert _value(table, "trip_distance_km", "p50", "mode=car") == pytest.approx(10.0)
    assert _value(table, "trip_distance_km", "mean", "mode=car") == pytest.approx(8.3)


def test_vehicle_access_and_travel_ability_are_shares_of_people() -> None:
    table = _targets()

    assert _value(table, "vehicle_access", "share", "access=car") == pytest.approx(2 / 6)
    assert _value(table, "vehicle_access", "share", "access=motorcycle_only") == pytest.approx(2 / 6)
    assert _value(table, "vehicle_access", "share", "access=none") == pytest.approx(2 / 6)
    assert _value(table, "travel_ability", "share", "ability=unaided") == pytest.approx(4 / 6)
    assert _value(table, "travel_ability", "share", "ability=cannot_travel") == pytest.approx(1 / 6)
    assert _value(table, "weekly_trips", "share", "period=during_covid;trips=0-4") == pytest.approx(2 / 6)
    assert _value(table, "weekly_trips", "share", "period=before_covid;trips=9-12") == pytest.approx(3 / 6)


def test_a_survey_that_did_not_ask_gets_no_rows_for_that_target() -> None:
    people = _people().assign(travel_ability=None, weekly_trips_before_covid=None, weekly_trips_during_covid=None)

    table = mt.build_targets(people, _trips(), minimum_count=1)

    assert table[table["target"].isin(["travel_ability", "weekly_trips"])].empty


def test_weights_change_the_values_but_not_the_respondent_counts() -> None:
    weights = pd.Series([2.0, 1.0, 1.0, 1.0, 1.0, 1.0], index=_people()["person_id"])

    table = _targets(weights=weights, weighting="post_stratified")

    assert table["weighting"].unique().tolist() == ["post_stratified"]
    # person 0 (two trips) now counts twice: (2*2 + 2 + 2 + 2 + 3) / 7
    assert _value(table, "trips_per_person_day", "mean") == pytest.approx(13 / 7)
    assert _value(table, "participation", "share", "purpose=work") == pytest.approx(4 / 7)
    row = table[(table["target"] == "participation") & (table["group"] == "purpose=work")]
    assert row["respondents"].iloc[0] == 3  # still three people


def test_people_without_a_weight_are_left_out_of_a_weighted_table() -> None:
    weights = pd.Series([1.0, 1.0, 1.0, 1.0, 1.0], index=[0, 1, 2, 3, 4])  # person 5 is outside the frame

    table = _targets(weights=weights, weighting="post_stratified")

    assert _value(table, "trips_per_person_day", "mean") == pytest.approx(11 / 5)
    assert _value(table, "trip_making", "share", "made_trip=yes") == pytest.approx(1.0)
    assert table[table["group"] == "made_trip=no"].empty


# --------------------------------------------------------------------------
# suppression
# --------------------------------------------------------------------------


def test_a_cell_with_too_few_people_shows_neither_its_value_nor_its_count() -> None:
    table = _targets(minimum_count=3)

    education = table[(table["target"] == "participation") & (table["group"] == "purpose=education")].iloc[0]
    assert education["suppressed"]
    assert pd.isna(education["value"]) and pd.isna(education["respondents"])
    work = table[(table["target"] == "participation") & (table["group"] == "purpose=work")].iloc[0]
    assert not work["suppressed"] and work["respondents"] == 3


def test_a_lone_suppressed_share_takes_the_next_smallest_with_it() -> None:
    """Shares of one total: if only one is hidden, subtraction would reveal it."""
    people = pd.concat([_people()] * 2, ignore_index=True).assign(person_id=range(12))
    people["travel_ability"] = ["unaided"] * 7 + ["needs_help"] * 4 + ["cannot_travel"]
    trips = _trips().iloc[0:0]

    table = mt.build_targets(people, trips, minimum_count=2)

    ability = table[table["target"] == "travel_ability"].set_index("group")
    assert ability.loc["ability=cannot_travel", "suppressed"]  # 1 person
    assert ability.loc["ability=needs_help", "suppressed"]  # 4 people: hidden to protect the 1
    assert not ability.loc["ability=unaided", "suppressed"]
    assert ability.loc["ability=unaided", "respondents"] == 7


def test_the_default_minimum_is_the_project_privacy_setting() -> None:
    assert mt.minimum_reported_count() == 20

    table = mt.build_targets(_people(), _trips())  # six people: nothing can be shown

    assert table["suppressed"].all()
    assert table["value"].isna().all() and table["respondents"].isna().all()
