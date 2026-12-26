"""Test the repeat rules against dates that Homechart's own web app gave."""
from datetime import date
import json
from pathlib import Path

import pytest

from custom_components.homechart.recurrence import (
    next_due,
    next_occurrence,
    occurrences,
)

CASES = json.loads((Path(__file__).parent / "homechart_dates.json").read_text())
day = date.fromisoformat


@pytest.mark.parametrize("kind", range(6))
def test_same_dates_as_homechart(kind: int) -> None:
    """Test all kinds: daily, weekly, 2 kinds of monthly, 2 kinds of yearly."""
    size = len(CASES) // 6 + 1
    for case in CASES[kind * size : (kind + 1) * size]:
        rule, start = case["rule"], day(case["start"])

        steps, current = [], start
        while current and len(steps) < 14:
            steps.append(current.isoformat())
            current = next_occurrence(current, rule)
        assert steps == case["steps"], case

        shown = occurrences(start, rule, day(case["first"]), day(case["last"]))
        assert [d.isoformat() for d in shown] == case["shown"], case

        due = next_due(start, start, day(case["not_before"]), rule)
        assert (due and due.isoformat()) == case["next_due"], case


def test_daily_for_years() -> None:
    """Test that an old daily event does not run out, v1.0.0 stopped at 365."""
    found = occurrences(
        date(2015, 1, 1), {"separation": 1}, date(2026, 12, 25), date(2026, 12, 27)
    )
    assert len(list(found)) == 3


def test_skipped_days_and_count() -> None:
    """Test days that are skipped, and a number of times."""
    rule = {"separation": 1, "count": 4}
    found = occurrences(
        date(2026, 1, 1), rule, date(2026, 1, 1), date(2026, 2, 1), {date(2026, 1, 2)}
    )
    assert list(found) == [date(2026, 1, 1), date(2026, 1, 3), date(2026, 1, 4)]
