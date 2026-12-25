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


def _row(table: pd.DataFrame, target: str, group: str, statistic: str = "share") -> pd.Series:
    rows = table[(table["target"] == target) & (table["group"] == group) & (table["statistic"] == statistic)]
    assert len(rows) == 1, f"{target} / {group}: {len(rows)} rows"
    return rows.iloc[0]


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


def test_trip_rate_is_also_given_for_trips_over_500_m_so_the_surveys_compare() -> None:
    """One survey recorded no trip of 500 m or less; the other is cut the same way beside its full rate."""
    trips = _trips()
    trips.loc[trips["person_id"] == 2, "distance_km"] = 0.3  # the pupil's two short walks

    table = mt.build_targets(_people(), trips, minimum_count=1)

    assert _value(table, "trips_per_person_day", "mean") == pytest.approx(11 / 6)
    assert _value(table, "trips_per_person_day_over_500m", "mean") == pytest.approx(9 / 6)
    assert _value(table, "trip_making_over_500m", "share", "made_trip=no") == pytest.approx(2 / 6)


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


def test_departure_statistics_treat_the_small_hours_as_the_end_of_the_day() -> None:
    """A day runs from 03:00, so 23:00 and 01:00 average to midnight, not to noon."""
    trips = pd.DataFrame([_trip(0, 1, "work", 23.0, 23.5, "car", 5), _trip(1, 1, "work", 1.0, 1.5, "car", 5)])

    table = mt.build_targets(_people(), trips, minimum_count=1)

    assert _value(table, "departure_hour", "mean", "purpose=work") == pytest.approx(24.0)
    assert _value(table, "departure_hour", "sd", "purpose=work") == pytest.approx(1.0)
    assert _value(table, "departure_hour_share", "share", "purpose=work;hour=1") == pytest.approx(0.5)  # clock hour


def test_time_at_a_destination_runs_from_arriving_to_the_next_departure() -> None:
    table = _targets()

    # work: person 0 07:30-17:00 (9.5 h), person 1 08:30-18:00 (9.5 h), person 4 07:45-12:00 (4.25 h)
    assert _value(table, "stay_duration_s", "mean", "purpose=work") == pytest.approx((9.5 + 9.5 + 4.25) / 3 * H)
    assert _row(table, "stay_duration_s", "purpose=work", "mean")["respondents"] == 3
    # other: person 3 10:30-12:00 (1.5 h), person 4 12:15-18:00 (5.75 h)
    assert _value(table, "stay_duration_s", "mean", "purpose=other") == pytest.approx((1.5 + 5.75) / 2 * H)
    assert table[(table["target"] == "stay_duration_s") & (table["group"] == "purpose=home")].empty


def test_mode_share_and_the_walk_or_vehicle_split() -> None:
    table = _targets()

    # eleven trips: five by car, two each by motorcycle, bus and on foot
    assert _value(table, "mode_share", "share", "mode=car") == pytest.approx(5 / 11)
    assert _value(table, "mode_share", "share", "mode=walk_cycle") == pytest.approx(2 / 11)
    # The model's own split, with its 1.2 km threshold as a band edge.
    assert _value(table, "walk_or_vehicle_by_distance", "share", "distance_km=0.5-1.2;split=walk_cycle") == pytest.approx(1.0)
    assert _value(table, "walk_or_vehicle_by_distance", "share", "distance_km=1.2-2;split=vehicle") == pytest.approx(1.0)
    assert _value(table, "walk_or_vehicle_by_distance", "share", "distance_km=10-20;split=vehicle") == pytest.approx(1.0)
    # A category nobody is in has no row; it is not reported as a zero with a count.
    assert table[table["group"] == "distance_km=0.5-1.2;split=vehicle"].empty
    assert table[table["target"] == "mode_share_by_distance"].empty  # the detailed table is gone


def test_longer_trips_are_split_by_what_the_household_owns() -> None:
    """The model sends people without a vehicle on foot at any distance; this is the evidence on that."""
    table = _targets()

    # Trips of 1.2 km or more. Car households: five car trips. Motorcycle-only: two motorcycle trips.
    # No vehicle: person 3's two bus trips (person 2's walks are under 1.2 km).
    assert _value(table, "long_trip_mode_by_access", "share", "access=car;mode=private_vehicle") == pytest.approx(1.0)
    assert _value(table, "long_trip_mode_by_access", "share", "access=motorcycle_only;mode=private_vehicle") == pytest.approx(1.0)
    assert _value(table, "long_trip_mode_by_access", "share", "access=none;mode=public_or_hired") == pytest.approx(1.0)


def test_trip_distance_is_reported_by_mode() -> None:
    table = _targets()

    # car trips: 1.5, 10, 10, 10, 10 km
    assert _value(table, "trip_distance_km", "p50", "mode=car") == pytest.approx(10.0)
    assert _value(table, "trip_distance_km", "mean", "mode=car") == pytest.approx(8.3)


def test_tail_quantiles_need_a_larger_group_than_other_statistics() -> None:
    """With few people behind it, a 5th or 95th percentile is one person's own value."""
    small = _targets(minimum_count=2)  # tails need 5 x 2 = 10 people; no group here has more than five
    assert small[small["statistic"].isin(["p05", "p95"])].empty
    assert not small[small["statistic"] == "p50"].empty

    people = pd.concat([_people()] * 2, ignore_index=True).assign(person_id=range(12))
    trips = pd.DataFrame([_trip(i, 1, "work", 7.0, 7.5, "car", float(i + 1)) for i in range(12)])
    larger = mt.build_targets(people, trips, minimum_count=2)  # tails need 5 x 2 = 10 people

    assert _value(larger, "trip_distance_km", "p95", "mode=car") == pytest.approx(12.0)


def test_vehicle_access_and_travel_ability_are_shares_of_people() -> None:
    table = _targets()

    assert _value(table, "vehicle_access", "share", "access=car") == pytest.approx(2 / 6)
    assert _value(table, "vehicle_access", "share", "access=motorcycle_only") == pytest.approx(2 / 6)
    assert _value(table, "vehicle_access", "share", "access=none") == pytest.approx(2 / 6)
    assert _value(table, "travel_ability", "share", "ability=unaided") == pytest.approx(4 / 6)
    assert _value(table, "travel_ability", "share", "ability=cannot_travel") == pytest.approx(1 / 6)
    assert _value(table, "weekly_trips", "share", "period=during_covid;trips=0-4") == pytest.approx(2 / 6)
    assert _value(table, "weekly_trips", "share", "period=before_covid;trips=9-12") == pytest.approx(3 / 6)


def test_an_unknown_ownership_answer_is_left_out_not_counted_as_no_vehicle() -> None:
    people = _people()
    people["household_car"] = people["household_car"].astype(object)
    people.loc[2, "household_car"] = None  # one of the two "no vehicle" people did not answer

    table = mt.build_targets(people, _trips(), minimum_count=1)

    assert _value(table, "vehicle_access", "share", "access=none") == pytest.approx(1 / 5)
    assert _value(table, "vehicle_access", "share", "access=car") == pytest.approx(2 / 5)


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
    assert _row(table, "participation", "purpose=work")["respondents"] == 3  # still three people


def test_people_without_a_weight_are_left_out_of_a_weighted_table() -> None:
    weights = pd.Series([1.0, 1.0, 1.0, 1.0, 1.0], index=[0, 1, 2, 3, 4])  # person 5 is outside the frame

    table = _targets(weights=weights, weighting="post_stratified")

    assert _value(table, "trips_per_person_day", "mean") == pytest.approx(11 / 5)
    assert _value(table, "trip_making", "share", "made_trip=yes") == pytest.approx(1.0)
    assert table[table["group"] == "made_trip=no"].empty


# --------------------------------------------------------------------------
# suppression
# --------------------------------------------------------------------------


def _one_trip_each(counts: dict[str, int], km: float = 3.0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """People who each make one trip of the same length, by the given modes."""
    modes = [mode for mode, count in counts.items() for _ in range(count)]
    people = pd.DataFrame(
        {
            "survey": "made_up", "person_id": range(len(modes)), "province_code": 10, "age": 30.0, "sex": "male",
            "household_car": True, "household_motorcycle": False, "travel_ability": None,
            "weekly_trips_before_covid": None, "weekly_trips_during_covid": None, "zero_trip": False,
        }
    )
    trips = pd.DataFrame([_trip(i, 1, "work", 7.0, 7.5, mode, km) for i, mode in enumerate(modes)])
    return people, trips


def test_a_cell_with_too_few_people_shows_neither_its_value_nor_its_count() -> None:
    table = _targets(minimum_count=3)

    education = _row(table, "participation", "purpose=education")
    assert education["suppressed"]
    assert pd.isna(education["value"]) and pd.isna(education["respondents"])
    work = _row(table, "participation", "purpose=work")
    assert not work["suppressed"] and work["respondents"] == 3


def test_a_share_is_hidden_when_the_people_not_in_it_are_too_few() -> None:
    """Nearly everyone took part: the few who did not are as exposed as a small cell."""
    people, trips = _one_trip_each({"car": 10})
    trips.loc[9, "purpose"], trips.loc[9, "purpose_common"] = "education", "education"

    table = mt.build_targets(people, trips, minimum_count=3)

    work = _row(table, "participation", "purpose=work")  # nine of ten: the one left over is a cell of 1
    assert work["suppressed"] and pd.isna(work["value"])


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


def test_hidden_shares_together_must_hold_enough_people() -> None:
    """Two hidden cells of one person each total two; the visible shares would give that away."""
    people = pd.concat([_people()] * 6, ignore_index=True).assign(person_id=range(36))
    people["travel_ability"] = ["unaided"] * 24 + ["needs_help"] * 10 + ["cannot_travel"] + ["other_answer"]

    table = mt.build_targets(people, _trips().iloc[0:0], minimum_count=3)

    ability = table[table["target"] == "travel_ability"].set_index("group")
    assert ability.loc["ability=cannot_travel", "suppressed"] and ability.loc["ability=other_answer", "suppressed"]
    assert ability.loc["ability=needs_help", "suppressed"]  # joins them: 1 + 1 is still under 3
    assert not ability.loc["ability=unaided", "suppressed"]


def test_the_two_mode_tables_do_not_give_away_a_hidden_mode() -> None:
    """The reviewers' case: car 100, on foot 22, rail 5, all in one distance band.

    Rail is hidden. Its partner must be another vehicle mode, never walking:
    the walk-or-vehicle split publishes the walking share, and with car also
    published, subtraction would give rail back.
    """
    people, trips = _one_trip_each({"car": 100, "walk_cycle": 22, "rail": 5})

    table = mt.build_targets(people, trips, minimum_count=20)

    modes = table[table["target"] == "mode_share"].set_index("group")
    assert modes.loc["mode=rail", "suppressed"]
    assert modes.loc["mode=car", "suppressed"]  # the partner is on the vehicle side
    assert not modes.loc["mode=walk_cycle", "suppressed"]
    split = table[table["target"] == "walk_or_vehicle_by_distance"].set_index("group")
    assert split.loc["distance_km=2-5;split=walk_cycle", "value"] == pytest.approx(22 / 127)
    assert split.loc["distance_km=2-5;split=vehicle", "value"] == pytest.approx(105 / 127)
    # What can be derived is car + rail together (105 people), never rail alone.
    distance = table[(table["target"] == "trip_distance_km") & (table["statistic"] == "mean")].set_index("group")
    assert distance.loc["mode=rail", "suppressed"] and distance.loc["mode=car", "suppressed"]


def test_the_default_minimum_is_the_project_privacy_setting() -> None:
    assert mt.minimum_reported_count() == 20

    table = mt.build_targets(_people(), _trips())  # six people: nothing can be shown

    assert table["suppressed"].all()
    assert table["value"].isna().all() and table["respondents"].isna().all()
