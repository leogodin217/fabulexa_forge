"""The approved forms of a date, a time and a length of time, and every place of
a config and of the command line that takes one (docs/architecture/written-times.md)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import TYPE_CHECKING

import pytest

from fabulexa_forge.cli import main
from fabulexa_forge.config.loader import (
    load_corrupt_config,
    load_export_config,
    load_stream_config,
)
from fabulexa_forge.errors import ConfigError
from fabulexa_forge.written_time import (
    CLOCK_TIME,
    DAY,
    LOCAL_TIME,
    OFFSET_TIME,
    read_base_date,
    read_length_option,
    read_range_bound,
    read_written,
    read_zone,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import ExportConfig

_EVERY_FORM = (DAY, LOCAL_TIME, OFFSET_TIME, CLOCK_TIME)
_NEW_YORK_WINTER = timezone(timedelta(hours=-5))

_REFUSED_DATES = [
    "2026-1-5",
    "2021-8-10 9:05:00",
    "20260105",
    "20260105T090500",
    "2026-01-05T09",
    "2026-01-05T24:00",
    "2026-01-05T09:60",
    "2026-01-05_09:00",
    "2026-01-05t09:00",
    "2026-01-05T09:00+05:99",
    "2026-01-05T09:00:00.1234567",
    "2026-W02-1",
    "2026-02-30",
    "0001-01-01",
    "9999-12-31",
    "05/01/2026",
    "now",
    "12:30:00",
    "12.5",
    "true",
]
"""None is a date for `base_date`; YAML makes a date, a number or a truth value
of several, and Pydantic took a number as seconds since 1970."""


class TestForms:
    @pytest.mark.parametrize(
        ("text", "value"),
        [
            ("2026-01-05", date(2026, 1, 5)),
            ("2026-01-05T09:00", datetime(2026, 1, 5, 9)),
            ("2026-01-05 09:00:30", datetime(2026, 1, 5, 9, 0, 30)),
            ("2026-01-05T09:00:00.5", datetime(2026, 1, 5, 9, 0, 0, 500_000)),
            ("2026-01-05T09:00Z", datetime(2026, 1, 5, 9, tzinfo=timezone.utc)),
            (
                "2026-01-05 09:00-05:00",
                datetime(2026, 1, 5, 9, tzinfo=_NEW_YORK_WINTER),
            ),
            ("09:05", time(9, 5)),
        ],
    )
    def test_an_approved_form_reads(self, text: str, value: object) -> None:
        assert read_written(text, _EVERY_FORM) == value

    @pytest.mark.parametrize(
        ("text", "refusal"),
        [
            (
                "2026-01-05T09:00Z",
                "'2026-01-05T09:00Z' is a time with an offset, which this place does"
                " not take; write a day (2026-01-05) or a time without an offset"
                " (2026-01-05T09:00)",
            ),
            (
                "2026-02-30",
                "'2026-02-30' does not exist (day is out of range for month); write a"
                " day (2026-01-05) or a time without an offset (2026-01-05T09:00)",
            ),
            (
                "2026-1-5",
                "'2026-1-5' is not a date or a time as forge reads one; write a day"
                " (2026-01-05) or a time without an offset (2026-01-05T09:00)",
            ),
        ],
    )
    def test_a_refusal_gives_the_text_and_the_forms_of_the_place(
        self, text: str, refusal: str
    ) -> None:
        with pytest.raises(ValueError) as caught:
            read_base_date(text)
        assert str(caught.value) == refusal

    @pytest.mark.parametrize(
        "name", ["", "America", "/etc/localtime", "../UTC", "localtime", "UTC+5"]
    )
    def test_a_name_that_is_no_zone_is_refused(self, name: str) -> None:
        """A path, a folder and the machine's own zone among them."""
        with pytest.raises(ValueError, match="unknown IANA timezone"):
            read_zone(name)

    @pytest.mark.parametrize("text", ["-5", "0", "2026-01-05", "2026-01-05T09:00Z"])
    def test_a_range_bound_is_a_moment_or_a_number(self, text: str) -> None:
        assert read_range_bound(text) == text

    @pytest.mark.parametrize(
        "text", ["nan", "inf", "1e3", "1_0", " 5", "٣", "30d", "9" * 400]
    )
    def test_a_length_option_is_plain_digits(self, text: str) -> None:
        for fraction in (True, False):
            with pytest.raises(ValueError, match="number of seconds, in digits"):
                read_length_option(text, "seconds", fraction=fraction)
        assert read_length_option(".5", "seconds", fraction=True) == 0.5


_EXPORT = """\
title: T
mode: dimensional
dimensional:
  tables:
    - name: people
      role: dim
      scd: type1
      source: {grain: records, kind: person}
      key: [id]
      columns: [{name: id, from: record_id}]
"""
_BASE = "title: T\nmode: base\n"
_STREAM = "content: state-changes\nstreams: [{name: people, kind: person}]\n"
_CORRUPT = "seed: 1\noperations:\n"


def _export(tmp_path: Path, block: str, head: str = _EXPORT) -> ExportConfig:
    """The export config of `head` and one more block."""
    path = tmp_path / "config.yaml"
    path.write_text(f"{head}{block}\n", encoding="utf-8")
    return load_export_config(path)


class TestConfigDates:
    @pytest.mark.parametrize(
        "text", ["2026-01-05", "2026-01-05 00:00:00", "2026-01-05T00:00"]
    )
    @pytest.mark.parametrize("quote", ["", '"'])
    def test_a_base_date_reads_alike_with_and_without_quotes(
        self, tmp_path: Path, text: str, quote: str
    ) -> None:
        config = _export(tmp_path, f"rebase: {{base_date: {quote}{text}{quote}}}")
        assert config.rebase is not None
        assert config.rebase.base_date == datetime(2026, 1, 5)
        again = type(config).model_validate(config.model_dump(mode="json"))
        assert again.rebase == config.rebase

    @pytest.mark.parametrize("text", _REFUSED_DATES)
    @pytest.mark.parametrize("quote", ["", '"'])
    def test_every_other_base_date_is_refused_when_the_config_is_read(
        self, tmp_path: Path, text: str, quote: str
    ) -> None:
        """With its place and its text, whatever YAML makes of it."""
        with pytest.raises(ConfigError) as caught:
            _export(tmp_path, f"rebase: {{base_date: {quote}{text}{quote}}}")
        message = str(caught.value)
        assert "rebase.base_date\n" in message
        shown = "True" if text == "true" and not quote else text
        assert f"{shown}" in message.split("Value error, ")[1].split("; write a")[0]

    def test_a_stream_config_holds_the_same_rule(self, tmp_path: Path) -> None:
        path = tmp_path / "stream.yaml"
        path.write_text(f"{_STREAM}rebase: {{base_date: 20260105}}\n", "utf-8")
        with pytest.raises(ConfigError, match=r"the number 20260105 .*write a day"):
            load_stream_config(path)

    def test_an_unknown_zone_is_refused_when_the_config_is_read(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ConfigError, match="'Mars/Olympus'; write a zone's name"):
            _export(tmp_path, "rebase: {timezone: Mars/Olympus}")

    def test_a_calendar_bound_is_a_day_with_or_without_quotes(
        self, tmp_path: Path
    ) -> None:
        config = _export(
            tmp_path, 'date_dimension: {from: 2026-01-05, to: "9999-12-31"}'
        )
        assert config.date_dimension is not None
        assert config.date_dimension.from_ == date(2026, 1, 5)
        with pytest.raises(
            ConfigError,
            match=r"without an offset, which this place does not take; write a day",
        ):
            _export(
                tmp_path, "date_dimension: {from: 2026-01-05 09:00:00, to: 2026-02-01}"
            )

    def test_an_unquoted_date_where_a_text_belongs_says_to_quote_it(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ConfigError, match="If a text is meant, write '2026-01-05'"):
            _export(tmp_path, "", _EXPORT.replace("title: T", "title: 2026-01-05"))


_NANOSECONDS = r"write a whole number of nanoseconds"
_NO_LENGTHS = ["1:00:00", '"3600"', "8.64e+13", "true", "2026-01-05", "30d"]
"""The first four load as numbers when YAML and Pydantic are left to it."""


class TestConfigLengths:
    @pytest.mark.parametrize("text", _NO_LENGTHS)
    def test_a_cadence_and_a_slice_are_whole_numbers(
        self, tmp_path: Path, text: str
    ) -> None:
        with pytest.raises(ConfigError, match=_NANOSECONDS):
            _export(tmp_path, f"incremental: {{sim_period_ns: {text}}}")
        with pytest.raises(ConfigError, match=_NANOSECONDS):
            _export(tmp_path, f"base: {{slice_at: {text}}}", _BASE)

    @pytest.mark.parametrize("text", ["1:00:00", '"2.5"', ".inf", "true"])
    def test_an_idle_cap_is_a_number_of_seconds(
        self, tmp_path: Path, text: str
    ) -> None:
        path = tmp_path / "stream.yaml"
        clock = f"clock: {{mode: realtime, speed: 60, idle_cap_seconds: {text}}}\n"
        path.write_text(_STREAM + clock, encoding="utf-8")
        with pytest.raises(ConfigError, match="write a number of seconds"):
            load_stream_config(path)

    @pytest.mark.parametrize("text", ["1:00:00", '"3600"', "true"])
    def test_a_corrupter_width_and_offset_are_numbers(
        self, tmp_path: Path, text: str
    ) -> None:
        path = tmp_path / "corrupt.yaml"
        width = (
            "  - kind: null_cells\n"
            "    target: {table: records__person, columns: [prop__name]}\n"
            "    amount: {rate: 0.5}\n"
            "    placement: {kind: clustered_temporal, column: created_sim_time,"
            f" clusters: 1, width: {text}}}\n"
        )
        offset = (
            "  - kind: shift_sim_time\n"
            "    target: {table: history}\n"
            "    amount: {rate: 0.5}\n"
            "    shift: {kind: offset, distribution:"
            f" {{shape: uniform, low: {text}, high: 7200}}}}\n"
        )
        for operation, place in ((width, "width"), (offset, "low: ")):
            path.write_text(_CORRUPT + operation, encoding="utf-8")
            with pytest.raises(ConfigError, match=r"number of nanoseconds") as caught:
                load_corrupt_config(path)
            assert place in str(caught.value)
            path.write_text(_CORRUPT + operation.replace(text, "3600"), "utf-8")
            load_corrupt_config(path)


@pytest.mark.parametrize(
    ("argv", "refusal"),
    [
        (["export", "--fmt=csv", "--base-date=20260105"], "write a day (2026-01-05)"),
        (["export", "--fmt=csv", "--base-date=2026-W02-1"], "'2026-W02-1' is not"),
        (["export", "--fmt=csv", "--timezone=Mars"], "'Mars'; write a zone's name"),
        (["export", "--fmt=csv", "--from=2026-1-5"], "'2026-1-5' is not a date"),
        (["export", "--fmt=csv", "--to=1e3"], "a whole number of nanoseconds"),
        (["stream", "--fmt=jsonl", "--sink=stdout", "--idle-cap=nan"], "of seconds"),
        (["stream", "--fmt=jsonl", "--sink=stdout", "--base-date=5"], "write a day"),
        (["mixer", "--fmt=jsonl", "--tick=inf"], "of seconds"),
        (["mixer", "--fmt=jsonl", "--window=1_0"], "of milliseconds"),
        (["mixer", "--fmt=jsonl", "--base-date=now"], "write a day"),
    ],
)
def test_an_option_is_refused_before_anything_is_opened(
    capsys: pytest.CaptureFixture[str], argv: list[str], refusal: str
) -> None:
    """Exit 2, naming the option; neither the emit nor the config exists."""
    places = ["no-emit", "no-config.yaml"] + (["out"] if argv[0] == "export" else [])
    assert main([*argv, *places]) == 2
    error = capsys.readouterr().err
    assert f"argument {argv[-1].split('=')[0]}: " in error
    assert refusal in error
