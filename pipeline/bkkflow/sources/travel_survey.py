"""Readers for the two OTP household travel surveys held by the project.

Registry status: ``verify``. The workbooks are person-level survey data with
no reuse terms on file. They may be read on the machine that holds them to
build aggregate mobility targets; no run reads them, and nothing derived from
them is committed until the terms are confirmed.

What is read, and what is not:

* **Read** - home province code, age, sex, household car and motorcycle
  ownership, travel ability (2021), weekly trip frequency (2021), and for each
  trip its purpose, main mode, departure and arrival time, duration and
  distance.
* **Never requested** - address, building, soi, road and place-name fields,
  and the record, supervisor and household identifiers. They are absent from
  the column lists below, so they never enter memory. Tests pin both lists.

Both readers return the same two tables, so every target is computed by one
piece of code. Workbooks are read in memory; no extract or cache is written.

Two things about the 2017 workbook are read off the blank questionnaire, not a
codebook sheet, and are assumptions until OTP's code list is seen: its mode
codes run down the form's columns (1 car driver ... 11 walk or cycle ... 15
other), and sex is coded 1 male, 2 female as in the 2021 codebook.
"""

from __future__ import annotations

import datetime as dt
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
    35: "member_no", 37: "gender", 38: "age",
    42: "trip_no", 43: "purpose_code", 44: "depart", 45: "arrive",
    65: "subtrip", 66: "mode_code", 67: "travel_min", 68: "distance_km",
}
HTS_2017_HEADER_ROWS = 5

#: 0 marks a person who did not travel; it is not a purpose.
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


@dataclass
class SurveyTables:
    """One survey as people and trips, with a count of everything set aside."""

    persons: pd.DataFrame
    trips: pd.DataFrame
    report: dict[str, Any] = field(default_factory=dict)


def _seconds(value: Any) -> float:
    """Seconds after midnight for a clock time, or NaN when there is none."""
    if isinstance(value, dt.datetime):
        value = value.time()
    if isinstance(value, dt.time):
        return float(value.hour * 3600 + value.minute * 60 + value.second)
    if isinstance(value, str):
        parts = value.strip().split(":")
        if len(parts) >= 2 and all(part.isdigit() for part in parts[:2]):
            hours, minutes = int(parts[0]), int(parts[1])
            if hours < 24 and minutes < 60:
                return float(hours * 3600 + minutes * 60)
    return float("nan")


def _mapped(codes: pd.Series, mapping: dict[int, str]) -> tuple[pd.Series, int]:
    """Map numeric codes to labels; an unknown code becomes "unknown" and is counted."""
    numeric = pd.to_numeric(codes, errors="coerce")
    labels = numeric.map(mapping)
    unmapped = labels.isna()
    return labels.where(~unmapped, "unknown"), int(unmapped.sum())


def _labels_or_none(codes: pd.Series, mapping: dict[int, str]) -> pd.Series:
    return pd.to_numeric(codes, errors="coerce").map(mapping).astype(object).where(lambda s: s.notna(), None)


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
    trip. No person number is given, so a person is the block of rows that
    starts at trip number 1.
    """
    trip_rows = pd.read_excel(
        path, sheet_name=BTDS_TRIP_SHEET, usecols=[*BTDS_PERSON_COLUMNS, *BTDS_TRIP_COLUMNS]
    )
    zero_rows = pd.read_excel(
        path, sheet_name=BTDS_ZERO_TRIP_SHEET, usecols=list(BTDS_PERSON_COLUMNS)
    ).dropna(how="all")

    trip_no = pd.to_numeric(trip_rows["T.TripNo"], errors="coerce")
    block = (trip_no == 1).cumsum()
    before_first_block = int((block == 0).sum())
    trip_rows = trip_rows[block > 0].copy()
    trip_rows["person_id"] = (block[block > 0] - 1).to_numpy()

    first_rows = trip_rows.drop_duplicates("person_id")
    zero_rows = zero_rows.assign(person_id=np.arange(len(zero_rows)) + len(first_rows))
    people = pd.concat([first_rows, zero_rows], ignore_index=True)
    persons = pd.DataFrame(
        {
            "person_id": people["person_id"].to_numpy(),
            "province_code": pd.to_numeric(people["HH.ProvinceCode"], errors="coerce").to_numpy(),
            "age": pd.to_numeric(people["T.Age"], errors="coerce").astype("float64").to_numpy(),
            "sex": _labels_or_none(people["T.Gender"], SEX).to_numpy(),
            "household_car": (pd.to_numeric(people["T.HasPC"], errors="coerce") == 1).to_numpy(),
            "household_motorcycle": (pd.to_numeric(people["T.HasMC"], errors="coerce") == 1).to_numpy(),
            "travel_ability": _labels_or_none(people["T.TravelAblility"], BTDS_TRAVEL_ABILITY).to_numpy(),
            "weekly_trips_before_covid": _labels_or_none(people["T.TripBeforeCOVID"], BTDS_WEEKLY_TRIPS).to_numpy(),
            "weekly_trips_during_covid": _labels_or_none(people["T.TripPresent"], BTDS_WEEKLY_TRIPS).to_numpy(),
        }
    )
    purpose, unmapped_purpose = _mapped(trip_rows["T.Obj"], BTDS_PURPOSE)
    mode, unmapped_mode = _mapped(trip_rows["T.MainMode"], BTDS_MODE)
    trips = pd.DataFrame(
        {
            "person_id": trip_rows["person_id"].to_numpy(),
            "trip_no": pd.to_numeric(trip_rows["T.TripNo"], errors="coerce").to_numpy(),
            "purpose": purpose.to_numpy(),
            "mode": mode.to_numpy(),
            "depart_s": trip_rows["T.TimeDeparture"].map(_seconds).to_numpy(dtype="float64"),
            "arrive_s": trip_rows["T.TimeArrival"].map(_seconds).to_numpy(dtype="float64"),
            "travel_min": pd.to_numeric(trip_rows["T.TravelTime"], errors="coerce").to_numpy(dtype="float64"),
            "distance_km": pd.to_numeric(trip_rows["T.Distance"], errors="coerce").to_numpy(dtype="float64"),
        }
    )
    report = {
        "unmapped_purpose_codes": unmapped_purpose,
        "unmapped_mode_codes": unmapped_mode,
        "trip_rows_before_any_first_trip": before_first_block,
        "trip_legs_not_counted_as_trips": 0,
    }
    return _finish(BTDS_2021, persons, trips, report)


def read_hts_2017(path: str | Path) -> SurveyTables:
    """Read the 2017 Household Travel Survey workbook.

    Its rows are trip legs. Household fields sit on a household's first row
    and person fields on a person's first row, so both are carried down. A row
    with no trip number is a further leg of the trip above it, and purpose 0
    marks a person who did not travel; neither is a trip.
    """
    positions = sorted(HTS_2017_COLUMNS)
    rows = pd.read_excel(
        path, sheet_name=0, header=None, skiprows=HTS_2017_HEADER_ROWS,
        usecols=[position - 1 for position in positions],
    )
    rows.columns = [HTS_2017_COLUMNS[position] for position in positions]
    rows = rows.reset_index(drop=True)

    person_start = rows["member_no"].notna()
    household_start = rows["hh_province"].notna()
    rows["person_id"] = person_start.cumsum() - 1
    rows["household_index"] = household_start.cumsum() - 1
    rows = rows[rows["person_id"] >= 0].copy()

    # Household values come from the household's first row only, so a blank
    # there stays blank and is never filled from the household above.
    households = rows[household_start.reindex(rows.index, fill_value=False)].set_index("household_index")
    first_rows = rows[person_start.reindex(rows.index, fill_value=False)]
    household_of = first_rows["household_index"]
    cars = pd.to_numeric(household_of.map(households["cars"]), errors="coerce")
    motorcycles = pd.to_numeric(household_of.map(households["motorcycles"]), errors="coerce")
    persons = pd.DataFrame(
        {
            "person_id": first_rows["person_id"].to_numpy(),
            "province_code": pd.to_numeric(household_of.map(households["hh_province"]), errors="coerce").to_numpy(),
            "age": pd.to_numeric(first_rows["age"], errors="coerce").astype("float64").to_numpy(),
            "sex": _labels_or_none(first_rows["gender"], SEX).to_numpy(),
            "household_car": (cars > 0).to_numpy(),
            "household_motorcycle": (motorcycles > 0).to_numpy(),
            "travel_ability": None,
            "weekly_trips_before_covid": None,
            "weekly_trips_during_covid": None,
        }
    )

    trip_no = pd.to_numeric(rows["trip_no"], errors="coerce")
    purpose_code = pd.to_numeric(rows["purpose_code"], errors="coerce")
    legs = int(trip_no.isna().sum())
    is_trip = trip_no.notna() & (purpose_code != 0) & purpose_code.notna()
    trip_rows = rows[is_trip]
    purpose, unmapped_purpose = _mapped(trip_rows["purpose_code"], HTS_PURPOSE)
    mode, unmapped_mode = _mapped(trip_rows["mode_code"], HTS_MODE)
    trips = pd.DataFrame(
        {
            "person_id": trip_rows["person_id"].to_numpy(),
            "trip_no": trip_no[is_trip].to_numpy(),
            "purpose": purpose.to_numpy(),
            "mode": mode.to_numpy(),
            "depart_s": trip_rows["depart"].map(_seconds).to_numpy(dtype="float64"),
            "arrive_s": trip_rows["arrive"].map(_seconds).to_numpy(dtype="float64"),
            "travel_min": pd.to_numeric(trip_rows["travel_min"], errors="coerce").to_numpy(dtype="float64"),
            "distance_km": pd.to_numeric(trip_rows["distance_km"], errors="coerce").to_numpy(dtype="float64"),
        }
    )
    report = {
        "unmapped_purpose_codes": unmapped_purpose,
        "unmapped_mode_codes": unmapped_mode,
        "trip_rows_before_any_first_trip": 0,
        "trip_legs_not_counted_as_trips": legs,
    }
    return _finish(HTS_2017, persons, trips, report)
