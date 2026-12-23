from datetime import UTC, datetime

import pytest

from order_functions.generate_report import ISTANBUL, report_window


def utc(*args):
    return datetime(*args, tzinfo=UTC)


@pytest.mark.parametrize(
    ("reference", "start", "end"),
    [
        (utc(2026, 12, 25, 10, 6), utc(2026, 12, 25, 10, 0), utc(2026, 12, 25, 10, 5)),
        # Exactly on a boundary: the window that has just ended.
        (utc(2026, 12, 25, 10, 5), utc(2026, 12, 25, 10, 0), utc(2026, 12, 25, 10, 5)),
        (utc(2026, 12, 25, 10, 4, 59, 999999), utc(2026, 12, 25, 9, 55), utc(2026, 12, 25, 10, 0)),
        (utc(2026, 12, 25, 0, 1), utc(2026, 12, 24, 23, 55), utc(2026, 12, 25, 0, 0)),
    ],
)
def test_five_minute_window(reference, start, end):
    assert report_window("FIVE_MINUTES", reference) == (start, end)


def test_five_minute_windows_have_no_gap_or_overlap():
    first = report_window("FIVE_MINUTES", utc(2026, 12, 25, 10, 6))
    second = report_window("FIVE_MINUTES", utc(2026, 12, 25, 10, 11))
    assert first[1] == second[0]


@pytest.mark.parametrize(
    "reference",
    [
        datetime(2026, 12, 25, 0, 5, tzinfo=ISTANBUL),
        utc(2026, 12, 24, 21, 5),  # The same moment in UTC, where it is still 24 December.
        datetime(2026, 12, 25, 0, 0, tzinfo=ISTANBUL),
        datetime(2026, 12, 25, 23, 59, tzinfo=ISTANBUL),
    ],
)
def test_daily_window_is_the_previous_istanbul_day(reference):
    # 24 December in Istanbul (UTC+3).
    assert report_window("DAILY", reference) == (
        utc(2026, 12, 23, 21, 0),
        utc(2026, 12, 24, 21, 0),
    )


def test_daily_window_one_minute_before_midnight():
    reference = datetime(2026, 12, 24, 23, 59, tzinfo=ISTANBUL)
    assert report_window("DAILY", reference)[1] == utc(2026, 12, 23, 21, 0)
