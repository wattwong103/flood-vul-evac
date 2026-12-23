"""Tests for reading the two OTP household travel surveys.

Every workbook here is made up. The fixtures put a marker string in the
address and place-name columns so a reader that requests them is caught.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bkkflow.sources import travel_survey  # noqa: E402

MARKER = "SECRET-ADDRESS"


# --------------------------------------------------------------------------
# made-up 2021 workbook
# --------------------------------------------------------------------------


def _btds_row(person: dict, trip: dict | None) -> dict:
    row = {
        "HH_ID": person["hh"], "Date": "2021-11-01", "HH.ProvinceCode": person["province"],
        "HH.AmphoeCode": 1001, "HH.TambolCode": 100101, "HH.Type": 1, "HH.Member": 3,
        "T.Gender": person["gender"], "T.Age": person["age"], "T.Occupation": 2,
        "T.TravelAblility": person["ability"], "T.HasPC": person["car"], "T.HasMC": person["motorcycle"],
        "T.TripTotal": person["total"], "T.TripBeforeCOVID": person.get("before", 3),
        "T.TripPresent": person.get("present", 2), "T.TripNo": 0 if trip is None else trip["no"],
    }
    if trip is not None:
        row.update({
            "T.Obj": trip["obj"], "T.OriginAddress": MARKER, "T.DestAddress": MARKER,
            "T.TimeDeparture": trip["depart"], "T.TimeArrival": trip["arrive"],
            "T.TravelTime": trip["minutes"], "T.Distance": trip["km"], "T.MainMode": trip["mode"],
        })
    return row


def _write_btds(path: Path) -> Path:
    commuter = {"hh": 1, "province": 10, "gender": 1, "age": 30, "ability": 1, "car": 1, "motorcycle": 0, "total": 2}
    pupil = {"hh": 1, "province": 11, "gender": 2, "age": 12, "ability": 1, "car": 0, "motorcycle": 1, "total": 2}
    elder = {"hh": 2, "province": 10, "gender": 2, "age": 70, "ability": 2, "car": 0, "motorcycle": 0, "total": 3}
    at_home = {"hh": 3, "province": 12, "gender": 1, "age": 45, "ability": 3, "car": 1, "motorcycle": 1, "total": 0}
    t = dt.time
    trips = [
        _btds_row(commuter, {"no": 1, "obj": 1, "depart": t(7, 30), "arrive": t(8, 15), "minutes": 45, "km": 12, "mode": 2}),
        _btds_row(commuter, {"no": 2, "obj": 5, "depart": t(17, 30), "arrive": t(18, 20), "minutes": 50, "km": 12, "mode": 2}),
        _btds_row(pupil, {"no": 1, "obj": 2, "depart": t(7, 0), "arrive": t(7, 20), "minutes": 20, "km": 3, "mode": 5}),
        _btds_row(pupil, {"no": 2, "obj": 5, "depart": t(15, 30), "arrive": t(15, 50), "minutes": 20, "km": 3, "mode": 5}),
        _btds_row(elder, {"no": 1, "obj": 3, "depart": t(10, 0), "arrive": t(10, 20), "minutes": 20, "km": 2, "mode": 9}),
        _btds_row(elder, {"no": 2, "obj": 4, "depart": t(11, 0), "arrive": t(11, 15), "minutes": 15, "km": 0.8, "mode": 1}),
        _btds_row(elder, {"no": 3, "obj": 5, "depart": t(12, 0), "arrive": t(12, 30), "minutes": 30, "km": 2.5, "mode": 9}),
    ]
    with pd.ExcelWriter(path) as writer:
        pd.DataFrame(trips).to_excel(writer, sheet_name="Data_clean", index=False)
        pd.DataFrame([_btds_row(at_home, None)]).to_excel(writer, sheet_name="Data_0trips", index=False)
    return path


def test_btds_reader_builds_people_and_trips(tmp_path: Path) -> None:
    survey = travel_survey.read_btds_2021(_write_btds(tmp_path / "btds.xlsx"))

    people, trips = survey.persons, survey.trips
    assert len(people) == 4 and len(trips) == 7
    assert people["survey"].unique().tolist() == ["btds_2021"]
    assert people["province_code"].tolist() == [10, 11, 10, 12]
    assert people["sex"].tolist() == ["male", "female", "female", "male"]
    assert people["age"].tolist() == [30.0, 12.0, 70.0, 45.0]
    assert people["zero_trip"].tolist() == [False, False, False, True]
    assert people["household_car"].tolist() == [True, False, False, True]
    assert people["household_motorcycle"].tolist() == [False, True, False, True]
    assert people["travel_ability"].tolist() == ["unaided", "unaided", "needs_help", "cannot_travel"]
    assert survey.report["person_blocks_not_starting_at_trip_1"] == 0
    # Each trip belongs to the person whose block it sits in.
    assert trips["person_id"].tolist() == [0, 0, 1, 1, 2, 2, 2]
    assert trips["purpose"].tolist() == [
        "work", "home", "education", "home", "shopping_social", "personal_errands", "home",
    ]
    assert trips["mode"].tolist() == [
        "car", "car", "motorcycle", "motorcycle", "bus_van", "walk_cycle", "bus_van",
    ]
    assert trips["depart_s"].iloc[0] == 7 * 3600 + 30 * 60
    assert trips["arrive_s"].iloc[0] == 8 * 3600 + 15 * 60
    assert trips["distance_km"].iloc[5] == pytest.approx(0.8)


def test_btds_reader_requests_only_the_allowed_columns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _write_btds(tmp_path / "btds.xlsx")
    asked: list[list[str]] = []
    real = pd.read_excel

    def spy(*args, **kwargs):
        asked.append(list(kwargs["usecols"]))
        return real(*args, **kwargs)

    monkeypatch.setattr(travel_survey.pd, "read_excel", spy)
    survey = travel_survey.read_btds_2021(path)

    requested = {column for columns in asked for column in columns}
    assert requested <= set(travel_survey.BTDS_PERSON_COLUMNS) | set(travel_survey.BTDS_TRIP_COLUMNS)
    assert not [column for column in requested if "Address" in column]
    assert "HH_ID" not in requested  # a household identifier is not needed and is not read
    assert MARKER not in survey.persons.to_csv() + survey.trips.to_csv()


def test_btds_reader_counts_codes_it_cannot_map(tmp_path: Path) -> None:
    path = tmp_path / "btds.xlsx"
    _write_btds(path)
    frames = pd.read_excel(path, sheet_name=None)
    frames["Data_clean"].loc[0, "T.Obj"] = 9  # not a purpose in the codebook
    frames["Data_clean"].loc[4, "T.MainMode"] = 99
    with pd.ExcelWriter(path) as writer:
        for name, frame in frames.items():
            frame.to_excel(writer, sheet_name=name, index=False)

    survey = travel_survey.read_btds_2021(path)

    assert survey.report["unmapped_purpose_codes"] == 1
    assert survey.report["unmapped_mode_codes"] == 1
    assert survey.trips["purpose"].iloc[0] == "unknown"
    assert survey.trips["mode"].iloc[4] == "unknown"
    assert len(survey.trips) == 7  # counted, not dropped


def _rewrite_btds(path: Path, change) -> None:
    frames = pd.read_excel(path, sheet_name=None)
    change(frames)
    with pd.ExcelWriter(path) as writer:
        for name, frame in frames.items():
            frame.to_excel(writer, sheet_name=name, index=False)


def test_btds_reader_does_not_merge_two_people_when_a_first_trip_row_is_missing(tmp_path: Path) -> None:
    path = _write_btds(tmp_path / "btds.xlsx")
    # Drop the pupil's first trip: their rows now start at trip 2, straight after the commuter's trip 2.
    _rewrite_btds(path, lambda frames: frames.update(Data_clean=frames["Data_clean"].drop(index=2).reset_index(drop=True)))

    survey = travel_survey.read_btds_2021(path)

    assert len(survey.persons) == 4  # still four people, not three
    assert survey.trips["person_id"].tolist() == [0, 0, 1, 2, 2, 2]
    assert survey.persons["age"].tolist()[:3] == [30.0, 12.0, 70.0]
    assert survey.report["person_blocks_not_starting_at_trip_1"] == 1


def test_a_blank_ownership_answer_stays_unknown_in_both_surveys(tmp_path: Path) -> None:
    path = _write_btds(tmp_path / "btds.xlsx")

    def blank(frames):
        frames["Data_clean"]["T.HasPC"] = frames["Data_clean"]["T.HasPC"].astype(object)
        frames["Data_clean"].loc[[0, 1], "T.HasPC"] = None

    _rewrite_btds(path, blank)

    people = travel_survey.read_btds_2021(path).persons

    assert people["household_car"].iloc[0] is None  # not "no car"
    assert people["household_car"].iloc[1] is False


def test_clock_times_are_read_whichever_way_the_cell_holds_them() -> None:
    assert travel_survey._seconds(dt.time(7, 30)) == 27000.0
    assert travel_survey._seconds(dt.datetime(2021, 11, 1, 7, 30)) == 27000.0
    assert travel_survey._seconds("07:30") == 27000.0
    assert travel_survey._seconds(0.5) == 43200.0  # an unformatted cell: half a day
    for unusable in (None, float("nan"), "about nine", "25:00", "\u00b2:00", 1.5, -0.1):
        assert pd.isna(travel_survey._seconds(unusable))


# --------------------------------------------------------------------------
# made-up 2017 workbook: five header rows, then trip legs by position
# --------------------------------------------------------------------------


def _hts_row(**cells) -> list:
    """A 76-column row; keys are 1-based column numbers written as c<N>."""
    row: list = [None] * 76
    for key, value in cells.items():
        row[int(key[1:]) - 1] = value
    # identifying columns always carry the marker, so requesting them shows
    for column in (9, 10, 11, 51, 52, 53):
        row[column - 1] = MARKER
    return row


def _write_hts(path: Path) -> Path:
    t = dt.time
    data = [
        # household 1 (Bangkok, one car), person 1: out to work and home, with a walking leg in between
        _hts_row(c1=1, c12=10, c26=1, c27=1, c28=0, c37=1, c38=40, c42=1, c43=1,
                 c44=t(7, 0), c45=t(7, 40), c65=1, c66=11, c67=5, c68=0.3),  # first leg: a short walk
        _hts_row(c1=2, c65=2, c66=1, c67=35, c68=9.7),  # second leg of the same trip: by car
        _hts_row(c1=3, c42=2, c43=6, c44=t(17, 0), c45=t(17, 45), c65=1, c66=1, c67=45, c68=10),
        # household 1, person 2: to school and home
        _hts_row(c1=4, c37=2, c38=9, c42=1, c43=2, c44=t(7, 10), c45=t(7, 30), c65=1, c66=14, c67=20, c68=4),
        _hts_row(c1=5, c42=2, c43=6, c44=t(15, 30), c45=t(15, 55), c65=1, c66=14, c67=25, c68=4),
        # household 2 (Pathum Thani, no vehicle), person 1 did not travel
        _hts_row(c1=6, c12=13, c26=2, c27=0, c28=0, c37=2, c38=66, c42=1, c43=0, c65=1),
    ]
    pd.DataFrame(_hts_header() + data).to_excel(path, sheet_name="Part 1 and Part 2", header=False, index=False)
    return path


def _hts_header() -> list[list]:
    """Five header rows; the fifth holds the workbook's short column codes."""
    header = [["header"] * 76 for _ in range(5)]
    for position, code in travel_survey.HTS_2017_HEADER_CODES.items():
        header[4][position - 1] = code
    return header


def test_hts_reader_carries_household_and_person_fields_down_to_each_trip(tmp_path: Path) -> None:
    survey = travel_survey.read_hts_2017(_write_hts(tmp_path / "hts.xlsx"))

    people, trips = survey.persons, survey.trips
    assert len(people) == 3 and len(trips) == 4  # the walking leg and the no-travel row are not trips
    assert people["survey"].unique().tolist() == ["hts_2017"]
    assert people["province_code"].tolist() == [10, 10, 13]
    assert people["sex"].tolist() == ["male", "female", "female"]
    assert people["age"].tolist() == [40.0, 9.0, 66.0]
    assert people["household_car"].tolist() == [True, True, False]
    assert people["household_motorcycle"].tolist() == [False, False, False]
    assert people["zero_trip"].tolist() == [False, False, True]
    assert people["travel_ability"].isna().all()  # the 2017 survey did not ask
    assert trips["person_id"].tolist() == [0, 0, 1, 1]
    assert trips["purpose"].tolist() == ["work", "home", "education", "home"]
    assert trips["depart_s"].tolist() == [25200, 61200, 25800, 55800]
    assert survey.report["trip_legs_not_counted_as_trips"] == 1


def test_hts_legs_are_folded_into_their_trip(tmp_path: Path) -> None:
    """A trip that starts with a 0.3 km walk and continues 9.7 km by car is a 10 km car trip."""
    survey = travel_survey.read_hts_2017(_write_hts(tmp_path / "hts.xlsx"))

    first = survey.trips.iloc[0]
    assert first["mode"] == "car"  # the mode of its longest leg, not of its first
    assert first["distance_km"] == pytest.approx(10.0)
    assert first["travel_min"] == pytest.approx(40.0)
    assert survey.trips["mode"].tolist() == ["car", "car", "bus_van", "bus_van"]
    assert survey.report["trips_with_further_legs"] == 1


def test_hts_reader_refuses_a_workbook_with_another_column_layout(tmp_path: Path) -> None:
    """Columns are read by position, so a shifted layout could put an address where age is expected."""
    path = tmp_path / "shifted.xlsx"
    header = _hts_header()
    header[4][37], header[4][8] = header[4][8], header[4][37]  # age and address swapped
    pd.DataFrame(header + [_hts_row(c12=10)]).to_excel(path, header=False, index=False)

    with pytest.raises(ValueError, match="column layout") as error:
        travel_survey.read_hts_2017(path)
    assert MARKER not in str(error.value)


def test_hts_household_with_a_blank_province_does_not_inherit_the_one_above(tmp_path: Path) -> None:
    path = tmp_path / "hts.xlsx"
    t = dt.time
    data = [
        _hts_row(c12=10, c26=1, c27=1, c28=0, c37=1, c38=40, c42=1, c43=1, c44=t(7, 0), c45=t(7, 40), c65=1, c66=1, c67=40, c68=10),
        # a second household: province left blank, no car, one motorcycle
        _hts_row(c26=1, c27=0, c28=1, c37=2, c38=33, c42=1, c43=1, c44=t(8, 0), c45=t(8, 30), c65=1, c66=3, c67=30, c68=6),
    ]
    pd.DataFrame(_hts_header() + data).to_excel(path, header=False, index=False)

    people = travel_survey.read_hts_2017(path).persons

    assert len(people) == 2
    assert pd.isna(people["province_code"].iloc[1])
    assert people["household_car"].tolist() == [True, False]
    assert people["household_motorcycle"].tolist() == [False, True]


def test_hts_trip_with_a_blank_purpose_is_kept_as_unknown(tmp_path: Path) -> None:
    path = tmp_path / "hts.xlsx"
    t = dt.time
    data = [_hts_row(c12=10, c26=1, c27=1, c28=0, c37=1, c38=40, c42=1, c44=t(7, 0), c45=t(7, 40), c65=1, c66=1, c67=40, c68=10)]
    pd.DataFrame(_hts_header() + data).to_excel(path, header=False, index=False)

    survey = travel_survey.read_hts_2017(path)

    assert survey.trips["purpose"].tolist() == ["unknown"]
    assert survey.persons["zero_trip"].tolist() == [False]  # they travelled; only the purpose is missing
    assert survey.report["unmapped_purpose_codes"] == 1


def test_hts_reader_requests_only_the_allowed_positions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _write_hts(tmp_path / "hts.xlsx")
    asked: list[list[int]] = []
    real = pd.read_excel

    def spy(*args, **kwargs):
        asked.append(list(kwargs["usecols"]))
        return real(*args, **kwargs)

    monkeypatch.setattr(travel_survey.pd, "read_excel", spy)
    survey = travel_survey.read_hts_2017(path)

    requested = {position + 1 for positions in asked for position in positions}  # back to 1-based
    assert requested == set(travel_survey.HTS_2017_COLUMNS)
    # address, soi, road, place name; the record, supervisor and household identifiers;
    # and the member number within the household
    assert not requested & {1, 4, 5, 9, 10, 11, 18, 35, 51, 52, 53}
    assert MARKER not in survey.persons.to_csv() + survey.trips.to_csv()


def test_both_readers_give_the_same_columns() -> None:
    assert travel_survey.PERSON_FIELDS == (
        "survey", "person_id", "province_code", "age", "sex", "household_car",
        "household_motorcycle", "travel_ability", "weekly_trips_before_covid",
        "weekly_trips_during_covid", "zero_trip",
    )
    assert travel_survey.TRIP_FIELDS == (
        "survey", "person_id", "trip_no", "purpose", "purpose_common", "mode",
        "depart_s", "arrive_s", "travel_min", "distance_km",
    )


def test_purposes_from_both_surveys_share_a_common_grouping(tmp_path: Path) -> None:
    btds = travel_survey.read_btds_2021(_write_btds(tmp_path / "btds.xlsx"))
    hts = travel_survey.read_hts_2017(_write_hts(tmp_path / "hts.xlsx"))

    # 2021 separates shopping/social from errands; 2017 does not. Both fold into "other".
    assert btds.trips["purpose_common"].tolist() == ["work", "home", "education", "home", "other", "other", "home"]
    assert hts.trips["purpose_common"].tolist() == ["work", "home", "education", "home"]
    assert set(travel_survey.PURPOSE_COMMON.values()) == {"work", "education", "other", "home"}
