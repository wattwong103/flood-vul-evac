"""Tests for the builder that writes the private mobility-targets table.

It reads the two made-up workbooks from test_travel_survey. The table it
writes is private until the surveys' terms are confirmed, so the builder must
refuse to write inside a git work tree.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import build_mobility_targets as builder  # noqa: E402
from bkkflow.util import read_json, sha256_file  # noqa: E402
from test_travel_survey import MARKER, _write_btds, _write_hts  # noqa: E402


def _margins(path: Path) -> Path:
    rows = [
        {"province_code": province, "age_band": band, "sex": "all", "population": 1000}
        for province in (10, 11, 12, 13)
        for band in ("5-14", "15-24", "25-44", "45-59", "60+")
    ]
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def _build(tmp_path: Path, **kwargs):
    kwargs.setdefault("btds_2021", _write_btds(tmp_path / "btds.xlsx"))
    kwargs.setdefault("hts_2017", _write_hts(tmp_path / "hts.xlsx"))
    kwargs.setdefault("population", _margins(tmp_path / "margins.csv"))
    kwargs.setdefault("out_dir", tmp_path / "private")
    kwargs.setdefault("minimum_count", 1)
    kwargs.setdefault("minimum_cell", 1)
    return builder.build(**kwargs)


def test_builder_writes_both_surveys_unweighted_and_reweighted(tmp_path: Path) -> None:
    provenance = _build(tmp_path)

    out = tmp_path / "private"
    table = pd.read_csv(out / "mobility_targets.csv")
    assert set(table["survey"]) == {"btds_2021", "hts_2017"}
    assert set(table["weighting"]) == {"unweighted", "post_stratified"}
    # the 2021 fixture: 4 people, 7 trips
    rate = table[(table["survey"] == "btds_2021") & (table["weighting"] == "unweighted")
                 & (table["target"] == "trips_per_person_day")]
    assert rate["value"].iloc[0] == pytest.approx(7 / 4)
    assert read_json(out / "mobility_targets.json")["rows"] == len(table)
    assert read_json(out / "mobility_targets.provenance.json") == provenance
    # Each row carries what a reader must know before using a number from that survey.
    caveat = table.drop_duplicates("survey").set_index("survey")["caveat"]
    assert "500 m" in caveat["btds_2021"] and "pandemic" in caveat["btds_2021"]
    assert "last working day" in caveat["hts_2017"]


def test_raw_and_reweighted_tables_describe_the_same_people(tmp_path: Path) -> None:
    """If the raw table held people the weighted one left out, their difference would isolate them."""
    margins = pd.read_csv(_margins(tmp_path / "all_provinces.csv"))
    margins[margins["province_code"] != 12].to_csv(tmp_path / "no_province_12.csv", index=False)

    provenance = _build(tmp_path, population=tmp_path / "no_province_12.csv", hts_2017=None)

    table = pd.read_csv(tmp_path / "private" / "mobility_targets.csv")
    rate = table[table["target"] == "trips_per_person_day"].set_index("weighting")
    # The person in province 12 is outside the frame: three people and seven trips in both tables.
    assert rate.loc["unweighted", "value"] == pytest.approx(7 / 3)
    assert rate.loc["unweighted", "respondents"] == rate.loc["post_stratified", "respondents"] == 3
    assert provenance["weighting"]["btds_2021"]["persons_outside_frame"]["province_without_population"] == 1
    assert "same people" in provenance["frame"]


def test_provenance_masks_every_count_under_the_floor(tmp_path: Path) -> None:
    provenance = _build(tmp_path, minimum_count=20)

    def numbers(value):
        if isinstance(value, dict):
            return [n for v in value.values() for n in numbers(v)]
        if isinstance(value, list):
            return [n for v in value for n in numbers(v)]
        return [value] if isinstance(value, int) and not isinstance(value, bool) else []

    small = [n for section in ("readers", "weighting") for n in numbers(provenance[section]) if 0 < n < 20]
    assert small == []  # the fixtures hold a handful of people; none of their counts may show
    assert provenance["weighting"]["btds_2021"]["effective_sample_size"] == "under 20"  # it tracks the count
    assert provenance["readers"]["btds_2021"]["persons"] == "under 20"
    # Only counts of people are masked. A share or a population is not a count of respondents.
    # four people in four of the twenty population cells of 1,000
    assert provenance["weighting"]["btds_2021"]["coverage_share"] == pytest.approx(0.2)
    assert provenance["weighting"]["btds_2021"]["population_total"] == pytest.approx(20000.0)
    assert provenance["readers"]["btds_2021"]["unmapped_mode_codes"] == 0  # a zero identifies nobody


def test_provenance_names_the_inputs_without_machine_paths(tmp_path: Path) -> None:
    provenance = _build(tmp_path)

    inputs = provenance["inputs"]
    assert inputs["btds_2021"] == {
        "file": "btds.xlsx", "sha256": sha256_file(tmp_path / "btds.xlsx"), "source_id": "otp-btds-2021",
        "registry_status": "verify",
    }
    assert inputs["hts_2017"]["source_id"] == "otp-hts-2017"
    assert inputs["population"]["file"] == "margins.csv"
    assert provenance["minimum_reported_count"] == 1
    assert provenance["readers"]["btds_2021"]["persons"] == 4
    assert provenance["readers"]["hts_2017"]["trips_with_further_legs"] == 1
    assert provenance["weighting"]["btds_2021"]["stratified_by_sex"] is False
    assert provenance["suppressed_cells"] == 0
    text = (tmp_path / "private" / "mobility_targets.provenance.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in text and str(tmp_path).replace("\\", "/") not in text


def test_no_address_reaches_any_output_file(tmp_path: Path) -> None:
    _build(tmp_path)

    for path in (tmp_path / "private").iterdir():
        assert MARKER not in path.read_text(encoding="utf-8"), path.name


def test_the_project_floor_applies_unless_a_test_lowers_it(tmp_path: Path) -> None:
    provenance = builder.build(
        btds_2021=_write_btds(tmp_path / "btds.xlsx"), hts_2017=None, population=None,
        out_dir=tmp_path / "private",
    )

    table = pd.read_csv(tmp_path / "private" / "mobility_targets.csv")
    assert provenance["minimum_reported_count"] == 20
    assert table["suppressed"].all() and table["value"].isna().all()  # four made-up people
    assert provenance["suppressed_cells"] == len(table)


def test_without_population_margins_only_unweighted_targets_are_written(tmp_path: Path) -> None:
    provenance = _build(tmp_path, population=None)

    table = pd.read_csv(tmp_path / "private" / "mobility_targets.csv")
    assert set(table["weighting"]) == {"unweighted"}
    assert provenance["weighting"] == "not computed: no population margins were given"


def test_builder_refuses_a_directory_under_a_repository_even_when_git_cannot_say(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git can refuse to answer (a "dubious ownership" error on a synced drive). That is not a no."""
    marked = tmp_path / "marked"
    (marked / ".git").mkdir(parents=True)  # a repository marker git itself would not accept
    with pytest.raises(ValueError, match="inside a git work tree"):
        _build(tmp_path, out_dir=marked / "out")

    def git_cannot_tell(*args, **kwargs):
        return subprocess.CompletedProcess(args, 128, stdout="", stderr="fatal: detected dubious ownership in repository")

    monkeypatch.setattr(builder.subprocess, "run", git_cannot_tell)
    with pytest.raises(RuntimeError, match="could not tell"):
        _build(tmp_path, out_dir=tmp_path / "elsewhere")
    assert not (tmp_path / "elsewhere").exists()


def test_builder_refuses_an_output_file_that_is_a_link(tmp_path: Path) -> None:
    out = tmp_path / "private"
    out.mkdir()
    elsewhere = tmp_path / "elsewhere.csv"
    elsewhere.write_text("", encoding="utf-8")
    try:
        (out / "mobility_targets.csv").symlink_to(elsewhere)
    except OSError:
        pytest.skip("this account cannot create symbolic links")

    with pytest.raises(ValueError, match="is a link"):
        _build(tmp_path, out_dir=out)
    assert elsewhere.read_text(encoding="utf-8") == ""


def test_builder_refuses_to_write_inside_a_git_work_tree(tmp_path: Path) -> None:
    repo = tmp_path / "some_repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)

    with pytest.raises(ValueError, match="inside a git work tree"):
        _build(tmp_path, out_dir=repo / "outputs" / "targets")

    assert not (repo / "outputs").exists()


def test_command_line_reports_a_refusal_and_never_prints_target_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    btds = _write_btds(tmp_path / "btds.xlsx")
    repo = tmp_path / "some_repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)

    refused = builder.main(["--btds-2021", str(btds), "--out-dir", str(repo)])
    written = builder.main(["--btds-2021", str(btds), "--out-dir", str(tmp_path / "private")])

    captured = capsys.readouterr()
    assert refused == 1 and "inside a git work tree" in captured.err
    assert written == 0
    # Rows and suppressed cells only. People and trips would give the trip rate by division.
    assert "rows" in captured.out and "trips_per_person_day" not in captured.out
    assert "persons" not in captured.out and "trips" not in captured.out


def test_at_least_one_survey_is_needed(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="at least one survey"):
        builder.build(btds_2021=None, hts_2017=None, population=None, out_dir=tmp_path / "private")


def test_the_project_registry_lists_both_surveys_as_verify_only() -> None:
    from bkkflow.sources.registry import LicenceGateError, load_registry

    registry = load_registry()
    for source_id in ("otp-hts-2017", "otp-btds-2021"):
        assert registry.get(source_id).status == "verify"
        with pytest.raises(LicenceGateError):  # so no run can read them
            registry.require_approved([source_id])
