"""Homechart's repeat rules.

This follows the logic of Homechart's own web app, so Home Assistant shows an
event or task on the same days Homechart does.

A rule is a dict with these keys: separation (every N), day (1-31), month
(1-12), monthWeek (1-4, or -1 to -4 counted from the end), weekday (1 = Monday),
weekdays (list), end (last date) and count (number of times). Unused keys are 0,
null or missing.
"""
from __future__ import annotations

from calendar import monthrange
from collections.abc import Collection, Iterator
from datetime import date, timedelta
from typing import Any


def repeats(rule: dict[str, Any] | None) -> bool:
    """Return if a rule really repeats."""
    return bool(rule and _int(rule, "separation"))


def _int(rule: dict[str, Any], key: str) -> int:
    """Return a number from the rule, 0 when it is not used."""
    return rule.get(key) or 0


def _end(rule: dict[str, Any]) -> date | None:
    """Return the last date of a rule."""
    try:
        return date.fromisoformat(str(rule["end"])[:10]) if rule.get("end") else None
    except ValueError:
        return None


def _last_day(day: date) -> int:
    """Return the number of days in the month."""
    return monthrange(day.year, day.month)[1]


def _on_day(current: date, day: int) -> date:
    """Return the first date from current on that has this day of the month.

    Months that are too short use their last day.
    """
    wanted = max(1, min(day, _last_day(current)))
    if current.day <= wanted:
        return current.replace(day=wanted)
    # Homechart keeps the day that fits the month it started from
    return current.replace(day=_last_day(current)) + timedelta(days=wanted)


def _on_month_day(current: date, month: int, day: int) -> date:
    """Return the first date from current on that has this month and day."""
    found = _on_day(current, day)
    if found.month == month:
        return found
    return _on_day(date(found.year + (found.month > month), month, 1), day)


def _month_weekday(current: date, week: int, weekday: int) -> date:
    """Return, for example, the 2nd Tuesday of the month current is in."""
    last = _last_day(current)
    first = (weekday - current.replace(day=1).isoweekday()) % 7 + 1
    if week >= 0:
        day = first + (max(week, 1) - 1) * 7
        while day > last:
            day -= 7
        return current.replace(day=day)
    # Counted from the end. Homechart's weeks end the day before the last day,
    # so a weekday on the very last day of the month is not counted.
    first_week = -max(1, -((first - last) // 7))
    return current.replace(day=first + max(0, week - first_week) * 7)


def _on_month_weekday(current: date, week: int, weekday: int) -> date:
    """Return the matching weekday in this month, or in the next if it passed."""
    found = _month_weekday(current, week, weekday)
    if current.day > found.day:
        return _month_weekday(_on_day(current, 1), week, weekday)
    return found


def next_occurrence(current: date, rule: dict[str, Any]) -> date | None:
    """Return the date after current, or None when the rule has ended."""
    if not (separation := _int(rule, "separation")):
        return None

    day, month = _int(rule, "day"), _int(rule, "month")
    week, weekday = _int(rule, "monthWeek"), _int(rule, "weekday")
    weekdays = sorted(rule.get("weekdays") or [])
    one = timedelta(days=1)
    found = current

    if weekdays and not (day or month or week or weekday):
        # Every N weeks on these weekdays
        if later := [d for d in weekdays if d > current.isoweekday()]:
            found = current + timedelta(days=later[0] - current.isoweekday())
        else:
            monday = current - timedelta(days=current.isoweekday() - 1)
            found = monday + timedelta(days=7 * separation + weekdays[0] - 1)
    elif day and not (month or week or weekday or weekdays):
        # Every N months on this day
        for _ in range(separation):
            found = _on_day(found + one, day)
    elif week and weekday and not (day or month or weekdays):
        # Every N months on, for example, the 2nd Tuesday
        for _ in range(separation):
            found = _on_month_weekday(found + one, week, weekday)
    elif day and month and not (week or weekday or weekdays):
        # Every N years on this date
        for _ in range(separation):
            found = _on_month_day(found + one, month, day)
    elif month and week and weekday and not (day or weekdays):
        # Every N years on, for example, the 4th Thursday of November
        for _ in range(separation):
            year = found.year
            this_year = _month_weekday(date(year, month, 1), week, weekday)
            if this_year <= found:
                this_year = _month_weekday(date(year + 1, month, 1), week, weekday)
            found = this_year
    else:
        found = current + timedelta(days=separation)

    end = _end(rule)
    return None if end and found > end else found


def _first_pattern_date(start: date, rule: dict[str, Any]) -> date | None:
    """Return the date a monthly or yearly rule counts from.

    An event can start on a day that does not fit its own rule: "every 2 months
    on the 19th", starting on the 9th. Homechart then shows it on the 9th, and
    counts the 2 months from the 19th of that same month.
    """
    day, month = _int(rule, "day"), _int(rule, "month")
    week, weekday = _int(rule, "monthWeek"), _int(rule, "weekday")
    current = start.replace(day=1)

    if rule.get("weekdays") or not (day or (week and weekday)):
        return None  # Daily and weekly rules count from the start
    if day and not (week or weekday):
        return _on_month_day(current, month, day) if month else _on_day(current, day)
    if week and weekday and not day:
        if month:
            current = current.replace(
                year=current.year + (current.month > month), month=month
            )
        return _month_weekday(current, week, weekday)
    return None


def _series(start: date, rule: dict[str, Any]) -> Iterator[date]:
    """Yield all dates of a repeating event."""
    yield start
    current = _first_pattern_date(start, rule) or start
    end = _end(rule)
    while current and not (end and current > end):
        if current > start:
            yield current
        current = next_occurrence(current, rule)


def occurrences(
    start: date,
    rule: dict[str, Any] | None,
    first: date,
    last: date,
    skip: Collection[date] = (),
) -> Iterator[date]:
    """Yield the dates of an event from first up to and including last."""
    if not repeats(rule):
        if first <= start <= last:
            yield start
        return

    assert rule is not None
    count = _int(rule, "count")
    end = _end(rule)

    for number, current in enumerate(_series(start, rule), 1):
        if current > last or (end and current > end) or (count and number > count):
            return
        if current >= first and current not in skip:
            yield current


def next_due(
    current: date, start: date, not_before: date, rule: dict[str, Any]
) -> date | None:
    """Return the next due date after current, or None when it was the last."""
    count = _int(rule, "count")
    number = 1
    # With a count, Homechart counts from the start
    found: date | None = start if count else next_occurrence(current, rule)

    while found and found < not_before:
        found = next_occurrence(found, rule)
        number += 1

    return None if count and number > count else found
