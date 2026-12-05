"""US holidays and celebration days, computed from rules.

Deliberately independent of the `holidays` package: the tests use that package
as the oracle, so the PDF is checked against a second implementation rather
than against itself.
"""

from __future__ import annotations

from datetime import date, timedelta

MON, TUE, WED, THU, FRI, SAT, SUN = range(7)


def nth(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def last(year: int, month: int, weekday: int) -> date:
    d = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def easter(year: int) -> date:
    """Anonymous Gregorian algorithm (Meeus/Jones/Butcher)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


# label printed on the sheet, rule
RULES = {
    "us-celebrations": [
        ("New Year's Day", lambda y: date(y, 1, 1)),
        ("MLK Jr. Day", lambda y: nth(y, 1, MON, 3)),
        ("Valentine's Day", lambda y: date(y, 2, 14)),
        ("Presidents' Day", lambda y: nth(y, 2, MON, 3)),
        ("St. Patrick's Day", lambda y: date(y, 3, 17)),
        ("Easter", easter),
        ("Mother's Day", lambda y: nth(y, 5, SUN, 2)),
        ("Memorial Day", lambda y: last(y, 5, MON)),
        ("Juneteenth", lambda y: date(y, 6, 19)),
        ("Father's Day", lambda y: nth(y, 6, SUN, 3)),
        ("Independence Day", lambda y: date(y, 7, 4)),
        ("Labor Day", lambda y: nth(y, 9, MON, 1)),
        ("Columbus Day", lambda y: nth(y, 10, MON, 2)),
        ("Halloween", lambda y: date(y, 10, 31)),
        ("Veterans Day", lambda y: date(y, 11, 11)),
        ("Thanksgiving", lambda y: nth(y, 11, THU, 4)),
        ("Christmas Eve", lambda y: date(y, 12, 24)),
        ("Christmas Day", lambda y: date(y, 12, 25)),
        ("New Year's Eve", lambda y: date(y, 12, 31)),
    ],
}


def holidays_for(set_name: str, year: int) -> dict[date, list[str]]:
    out: dict[date, list[str]] = {}
    for label, rule in RULES[set_name]:
        out.setdefault(rule(year), []).append(label)
    return dict(sorted(out.items()))
