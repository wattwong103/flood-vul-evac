"""Readers for the two OTP household travel surveys held by the project.

Registry status: ``verify``. The workbooks are person-level survey data with
no reuse terms on file. They may be read on the machine that holds them to
build aggregate mobility targets; no run reads them, and nothing derived from
them is committed until the terms are confirmed.

What is requested from each workbook, and what is not:

* **Requested** - home province code, age, sex, household car and motorcycle
  ownership, travel ability (2021), weekly trip frequency (2021), and for each
  trip its purpose, mode, departure and arrival time, duration and distance.
* **Never requested** - address, building, soi, road and place-name fields,
  the record, supervisor and household identifiers, and the member number
  within the household. They are absent from the column lists below, so they
  reach no table this module returns. Tests pin both lists. (The spreadsheet
  library parses a whole sheet to find the requested columns; the guarantee is
  about what the reader hands on, not about what the parser touches.)

The 2017 workbook is read by column position, so before any data row is read
its short-code header row is checked at every requested position. A workbook
with another layout is refused, naming positions and never cell values.

Both readers return the same two tables, so every target is computed by one
piece of code. Workbooks are read in memory; no extract or cache is written.

Three things about the 2017 workbook are read off the blank questionnaire and
the file's structure, not an OTP code list, and are assumptions until that
list is seen:

* its mode codes run down the form's columns (1 car driver ... 11 walk or
  cycle ... 15 other);
* sex is coded 1 male, 2 female, as in the 2021 codebook;
* a row with no trip number is a further leg of the trip above it. A trip's
  distance and duration are summed over its legs, and its mode is that of its
  longest leg with a recorded distance.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

BTDS_2021 = "btds_2021"
HTS_2017 = "hts_2017"

PERSON_FIELDS = (
    "survey", "person_id", "province_code", "age", "sex", "household_car",
    "household_motorcycle", "travel_ability", "weekly_trips_before_covid",
    "weekly_trips_during_covid", "zero_trip",
)
TRIP_FIELDS = (
    "survey", "person_id", "trip_no", "purpose", "purpose_common", "mode",
    "depart_s", "arrive_s", "travel_min", "distance_km",
)

# ---- 2021 BTDS: columns by name ------------------------------------------------

BTDS_PERSON_COLUMNS = (
    "HH.ProvinceCode", "T.Gender", "T.Age", "T.TravelAblility", "T.HasPC", "T.HasMC",
    "T.TripBeforeCOVID", "T.TripPresent", "T.TripNo",
)
BTDS_TRIP_COLUMNS = (
    "T.Obj", "T.TimeDeparture", "T.TimeArrival", "T.TravelTime", "T.Distance", "T.MainMode",
)
BTDS_TRIP_SHEET = "Data_clean"
BTDS_ZERO_TRIP_SHEET = "Data_0trips"

BTDS_PURPOSE = {1: "work", 2: "education", 3: "shopping_social", 4: "personal_errands", 5: "home"}
BTDS_MODE = {
    1: "walk_cycle",
    2: "car", 3: "car",
    4: "motorcycle", 5: "motorcycle",
    6: "taxi_ride_hail", 12: "taxi_ride_hail", 13: "taxi_ride_hail",
    7: "rail", 16: "rail",
    8: "bus_van", 9: "bus_van", 10: "bus_van", 11: "bus_van", 14: "bus_van",
    15: "other",
}
BTDS_TRAVEL_ABILITY = {1: "unaided", 2: "needs_help", 3: "cannot_travel"}
#: Weekly trips, as the codebook bands them. 0 is not a codebook value and stays unknown.
BTDS_WEEKLY_TRIPS = {1: "0-4", 2: "5-8", 3: "9-12", 4: "13-16", 5: "17-20", 6: "over 20"}

# ---- 2017 HTS: columns by 1-based position ---------------------------------------

HTS_2017_COLUMNS = {
    12: "hh_province", 26: "has_vehicle", 27: "cars", 28: "motorcycles",
    37: "gender", 38: "age",
    42: "trip_no", 43: "purpose_code", 44: "depart", 45: "arrive",
    65: "subtrip", 66: "mode_code", 67: "travel_min", 68: "distance_km",
}
#: The workbook's own short code at each requested position, on its fifth header row.
HTS_2017_HEADER_CODES = {
    12: "HH_province", 26: "HH Vehown", 27: "PC Own", 28: "MC Own",
    37: "Gender", 38: "Age",
    42: "Trip", 43: "T.Obj", 44: "T:Depart", 45: "T:Arrrival",
    65: "subtrip", 66: "T.Mode", 67: "T.time", 68: "T.dist",
}
HTS_2017_HEADER_ROWS = 5
HTS_HOUSEHOLD_FIELDS = ("hh_province", "has_vehicle", "cars", "motorcycles")

#: 0 marks a person who did not travel; it is not a purpose.
HTS_NO_TRAVEL = 0
HTS_NO_VEHICLE = 2
HTS_PURPOSE = {1: "work", 2: "education", 3: "personal_business", 4: "work_business", 5: "escort", 6: "home"}
HTS_MODE = {
    1: "car", 2: "car",
    3: "motorcycle", 4: "motorcycle",
    5: "rail", 13: "rail",
    6: "bus_van", 7: "bus_van", 8: "bus_van", 14: "bus_van",
    9: "taxi_ride_hail", 10: "taxi_ride_hail",
    11: "walk_cycle",
    12: "other", 15: "other",
}

SEX = {1: "male", 2: "female"}

#: The grouping both surveys can be compared on. 2021 separates shopping and
#: social trips from errands and 2017 does not, so both fold into "other".
PURPOSE_COMMON = {
    "work": "work", "work_business": "work",
    "education": "education",
    "shopping_social": "other", "personal_errands": "other",
    "personal_business": "other", "escort": "other",
    "home": "home",
}

_CLOCK = re.compile(r"^([0-9]{1,2}):([0-9]{2})(?::[0-9]{2})?$")


@dataclass
class SurveyTables:
    """One survey as people and trips, with a count of everything set aside."""

    persons: pd.DataFrame
    trips: pd.DataFrame
    report: dict[str, Any] = field(default_factory=dict)


def _seconds(value: Any) -> float:
    """Seconds after midnight for a clock time, or NaN when there is none.

    A cell may hold a time, a date-time, "HH:MM" text, or an unformatted
    fraction of a day.
    """
    if isinstance(value, dt.datetime):
        value = value.time()
    if isinstance(value, dt.time):
        return float(value.hour * 3600 + value.minute * 60 + value.second)
    if isinstance(value, str):
        match = _CLOCK.match(value.strip())
        if match and int(match.group(1)) < 24 and int(match.group(2)) < 60:
            return float(int(match.group(1)) * 3600 + int(match.group(2)) * 60)
        return float("nan")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if not math.isnan(number) and 0.0 <= number < 1.0:
            return float(round(number * 86400))
    return float("nan")


def _clock_column(values: pd.Series) -> tuple[np.ndarray, int]:
    """Seconds for a column of clock cells, and how many filled cells could not be read."""
    seconds = values.map(_seconds).to_numpy(dtype="float64")
    return seconds, int((values.notna().to_numpy() & np.isnan(seconds)).sum())


def _mapped(codes: pd.Series, mapping: dict[int, str]) -> tuple[pd.Series, int]:
    """Map numeric codes to labels; a blank or unknown code becomes "unknown" and is counted."""
    numeric = pd.to_numeric(codes, errors="coerce")
    labels = numeric.map(mapping)
    unmapped = labels.isna()
    return labels.where(~unmapped, "unknown"), int(unmapped.sum())


def _labels_or_none(codes: pd.Series, mapping: dict[int, str]) -> pd.Series:
    return pd.to_numeric(codes, errors="coerce").map(mapping).astype(object).where(lambda s: s.notna(), None)


def _yes_no_unknown(yes: pd.Series, no: pd.Series) -> np.ndarray:
    """True, False, or None where the answer is neither: a blank is not a "no"."""
    return np.where(yes.to_numpy(), True, np.where(no.to_numpy(), False, None))


def _finish(survey: str, persons: pd.DataFrame, trips: pd.DataFrame, report: dict[str, Any]) -> SurveyTables:
    persons = persons.assign(survey=survey)
    trips = trips.assign(survey=survey)
    trips["purpose_common"] = trips["purpose"].map(PURPOSE_COMMON).fillna("unknown")
    travellers = set(trips["person_id"].unique())
    persons["zero_trip"] = ~persons["person_id"].isin(travellers)
    report.update({"persons": int(len(persons)), "trips": int(len(trips))})
    return SurveyTables(
        persons=persons[list(PERSON_FIELDS)].reset_index(drop=True),
        trips=trips[list(TRIP_FIELDS)].reset_index(drop=True),
        report=report,
    )


def read_btds_2021(path: str | Path) -> SurveyTables:
    """Read the 2021 Bangkok Travel Demand Survey workbook.

    One sheet holds a row per trip and the other a row per person who made no
    trip. No person number is given, so a person is a block of consecutive
    rows: a new block starts at trip number 1, wherever the trip number does
    not follow on from the row above, and wherever the person's own fields
    change. A block that does not start at trip 1 is kept and counted.
    """
    trip_rows = pd.read_excel(
        path, sheet_name=BTDS_TRIP_SHEET, usecols=[*BTDS_PERSON_COLUMNS, *BTDS_TRIP_COLUMNS]
    ).reset_index(drop=True)
    zero_rows = pd.read_excel(
        path, sheet_name=BTDS_ZERO_TRIP_SHEET, usecols=list(BTDS_PERSON_COLUMNS)
    ).dropna(how="all")

    trip_no = pd.to_numeric(trip_rows["T.TripNo"], errors="coerce")
    person_fields = [column for column in BTDS_PERSON_COLUMNS if column != "T.TripNo"]
    same_person = (
        trip_rows[person_fields].eq(trip_rows[person_fields].shift())
        | (trip_rows[person_fields].isna() & trip_rows[person_fields].shift().isna())
    ).all(axis=1)
    starts = (trip_no == 1) | (trip_no != trip_no.shift() + 1) | ~same_person
    trip_rows["person_id"] = starts.cumsum() - 1

    first_rows = trip_rows.drop_duplicates("person_id")
    blocks_off_one = int((pd.to_numeric(first_rows["T.TripNo"], errors="coerce") != 1).sum())
    zero_rows = zero_rows.assign(person_id=np.arange(len(zero_rows)) + len(first_rows))
    people = pd.concat([first_rows, zero_rows], ignore_index=True)
    has_car = pd.to_numeric(people["T.HasPC"], errors="coerce")
    has_motorcycle = pd.to_numeric(people["T.HasMC"], errors="coerce")
    persons = pd.DataFrame(
        {
            "person_id": people["person_id"].to_numpy(),
            "province_code": pd.to_numeric(people["HH.ProvinceCode"], errors="coerce").to_numpy(),
            "age": pd.to_numeric(people["T.Age"], errors="coerce").astype("float64").to_numpy(),
            "sex": _labels_or_none(people["T.Gender"], SEX).to_numpy(),
            "household_car": _yes_no_unknown(has_car == 1, has_car == 0),
            "household_motorcycle": _yes_no_unknown(has_motorcycle == 1, has_motorcycle == 0),
            "travel_ability": _labels_or_none(people["T.TravelAblility"], BTDS_TRAVEL_ABILITY).to_numpy(),
            "weekly_trips_before_covid": _labels_or_none(people["T.TripBeforeCOVID"], BTDS_WEEKLY_TRIPS).to_numpy(),
            "weekly_trips_during_covid": _labels_or_none(people["T.TripPresent"], BTDS_WEEKLY_TRIPS).to_numpy(),
        }
    )
    purpose, unmapped_purpose = _mapped(trip_rows["T.Obj"], BTDS_PURPOSE)
    mode, unmapped_mode = _mapped(trip_rows["T.MainMode"], BTDS_MODE)
    depart, unread_depart = _clock_column(trip_rows["T.TimeDeparture"])
    arrive, unread_arrive = _clock_column(trip_rows["T.TimeArrival"])
    trips = pd.DataFrame(
        {
            "person_id": trip_rows["person_id"].to_numpy(),
            "trip_no": trip_no.to_numpy(),
            "purpose": purpose.to_numpy(),
            "mode": mode.to_numpy(),
            "depart_s": depart,
            "arrive_s": arrive,
            "travel_min": pd.to_numeric(trip_rows["T.TravelTime"], errors="coerce").to_numpy(dtype="float64"),
            "distance_km": pd.to_numeric(trip_rows["T.Distance"], errors="coerce").to_numpy(dtype="float64"),
        }
    )
    report = {
        "unmapped_purpose_codes": unmapped_purpose,
        "unmapped_mode_codes": unmapped_mode,
        "unread_clock_times": unread_depart + unread_arrive,
        "person_blocks_not_starting_at_trip_1": blocks_off_one,
        "trip_legs_not_counted_as_trips": 0,
        "trips_with_further_legs": 0,
    }
    return _finish(BTDS_2021, persons, trips, report)


def _check_hts_layout(path: str | Path, positions: list[int]) -> None:
    """Refuse a workbook whose short-code header differs at any requested position."""
    header = pd.read_excel(
        path, sheet_name=0, header=None, skiprows=HTS_2017_HEADER_ROWS - 1, nrows=1,
        usecols=[position - 1 for position in positions],
    )
    found = [str(value).strip() for value in header.iloc[0].tolist()] if len(header) else []
    expected = [HTS_2017_HEADER_CODES[position] for position in positions]
    wrong = [position for position, have, want in zip(positions, found, expected) if have != want]
    if len(found) != len(expected) or wrong:
        raise ValueError(
            "the 2017 workbook does not have the expected column layout at positions "
            f"{wrong or positions}; it is read by position, so it is refused"
        )


def read_hts_2017(path: str | Path) -> SurveyTables:
    """Read the 2017 Household Travel Survey workbook.

    Its rows are trip legs. Household fields sit on a household's first row
    and person fields on a person's first row. A row with a trip number starts
    a trip; a row without one is a further leg of the trip above it. Purpose 0
    marks a person who did not travel and is not a trip.
    """
    positions = sorted(HTS_2017_COLUMNS)
    _check_hts_layout(path, positions)
    rows = pd.read_excel(
        path, sheet_name=0, header=None, skiprows=HTS_2017_HEADER_ROWS,
        usecols=[position - 1 for position in positions],
    )
    rows.columns = [HTS_2017_COLUMNS[position] for position in positions]
    rows = rows.reset_index(drop=True)
    for column in ("trip_no", "purpose_code", "mode_code", "travel_min", "distance_km"):
        rows[column] = pd.to_numeric(rows[column], errors="coerce")

    # A household starts where any household field is filled, so one whose
    # province was left blank still starts, with its province unknown.
    household_start = rows[list(HTS_HOUSEHOLD_FIELDS)].notna().any(axis=1)
    person_start = household_start | rows["gender"].notna() | rows["age"].notna()
    rows["person_id"] = person_start.cumsum() - 1
    rows["household_index"] = household_start.cumsum() - 1
    rows = rows[rows["person_id"] >= 0].copy()

    households = rows[household_start.reindex(rows.index, fill_value=False)].set_index("household_index")
    first_rows = rows[person_start.reindex(rows.index, fill_value=False)]
    household_of = first_rows["household_index"]
    cars = pd.to_numeric(household_of.map(households["cars"]), errors="coerce")
    motorcycles = pd.to_numeric(household_of.map(households["motorcycles"]), errors="coerce")
    no_vehicle = pd.to_numeric(household_of.map(households["has_vehicle"]), errors="coerce") == HTS_NO_VEHICLE
    persons = pd.DataFrame(
        {
            "person_id": first_rows["person_id"].to_numpy(),
            "province_code": pd.to_numeric(household_of.map(households["hh_province"]), errors="coerce").to_numpy(),
            "age": pd.to_numeric(first_rows["age"], errors="coerce").astype("float64").to_numpy(),
            "sex": _labels_or_none(first_rows["gender"], SEX).to_numpy(),
            "household_car": _yes_no_unknown(cars > 0, (cars == 0) | no_vehicle),
            "household_motorcycle": _yes_no_unknown(motorcycles > 0, (motorcycles == 0) | no_vehicle),
            "travel_ability": None,
            "weekly_trips_before_covid": None,
            "weekly_trips_during_covid": None,
        }
    )

    # A trip is a row with a trip number that is not the no-travel marker. A
    # blank purpose is still a trip; only its purpose is unknown.
    starts_trip = rows["trip_no"].notna() & (rows["purpose_code"] != HTS_NO_TRAVEL)
    no_travel = rows["trip_no"].notna() & (rows["purpose_code"] == HTS_NO_TRAVEL)
    rows["trip_index"] = (starts_trip | no_travel | person_start.reindex(rows.index, fill_value=False)).cumsum()
    is_leg = rows["trip_no"].isna()
    trip_of_leg = rows["trip_index"].where(rows["trip_index"].isin(rows.loc[starts_trip, "trip_index"]))
    legs = rows[is_leg & trip_of_leg.notna()]
    trip_rows = rows[starts_trip].set_index("trip_index")

    parts = pd.concat([rows[starts_trip], legs])
    totals = parts.groupby("trip_index")[["distance_km", "travel_min"]].sum(min_count=1)
    # The trip's mode is that of its longest leg with a recorded distance and
    # mode; the first row wins a tie and stands in when no leg has a distance.
    measured = parts[parts["distance_km"].notna() & parts["mode_code"].notna()]
    longest = measured.sort_values(["trip_index", "distance_km"], ascending=[True, False], kind="stable")
    main_mode = longest.drop_duplicates("trip_index").set_index("trip_index")["mode_code"]
    mode_code = main_mode.reindex(trip_rows.index).fillna(trip_rows["mode_code"])

    purpose, unmapped_purpose = _mapped(trip_rows["purpose_code"], HTS_PURPOSE)
    mode, unmapped_mode = _mapped(mode_code, HTS_MODE)
    depart, unread_depart = _clock_column(trip_rows["depart"])
    arrive, unread_arrive = _clock_column(trip_rows["arrive"])
    trips = pd.DataFrame(
        {
            "person_id": trip_rows["person_id"].to_numpy(),
            "trip_no": trip_rows["trip_no"].to_numpy(),
            "purpose": purpose.to_numpy(),
            "mode": mode.to_numpy(),
            "depart_s": depart,
            "arrive_s": arrive,
            "travel_min": totals["travel_min"].reindex(trip_rows.index).to_numpy(dtype="float64"),
            "distance_km": totals["distance_km"].reindex(trip_rows.index).to_numpy(dtype="float64"),
        }
    )
    report = {
        "unmapped_purpose_codes": unmapped_purpose,
        "unmapped_mode_codes": unmapped_mode,
        "unread_clock_times": unread_depart + unread_arrive,
        "person_blocks_not_starting_at_trip_1": 0,
        "trip_legs_not_counted_as_trips": int(is_leg.sum()),
        "trips_with_further_legs": int(legs["trip_index"].nunique()),
    }
    return _finish(HTS_2017, persons, trips, report)
