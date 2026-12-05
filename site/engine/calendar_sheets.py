"""Calendar artifact: year on one page, and month pages."""

from __future__ import annotations

import calendar as cal
from datetime import date
from pathlib import Path

from .core import BOLD, OUT_PDF, PAPER_LABEL, REGULAR, Box, Sheet
from .holidays_us import holidays_for

MONTHS = list(cal.month_name)[1:]
SHORT = list(cal.month_abbr)[1:]


def weeks(year: int, month: int, week_start: str) -> list[list[int]]:
    first = 6 if week_start == "sunday" else 0
    return cal.Calendar(firstweekday=first).monthdayscalendar(year, month)


def weekday_names(week_start: str) -> list[str]:
    names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return names[-1:] + names[:-1] if week_start == "sunday" else names


def mini_month(sheet: Sheet, tag: str, box: Box, year: int, month: int, spec: dict,
               marks: dict[date, list[str]], title_size_key: str = "mini_title",
               with_year: bool = False) -> None:
    t = spec["type"]
    title_h = 5.0
    title_box, rest = box.take_top(title_h)
    label = f"{MONTHS[month - 1]} {year}" if with_year else MONTHS[month - 1]
    sheet.text(f"{tag}-title", label, title_box, font=BOLD, size=t[title_size_key]["size"],
               min_size=t[title_size_key]["min"], color=sheet.role["primary"], valign="middle")
    initials_box, grid = rest.take_top(3.8)
    names = weekday_names(spec["week_start"])
    for i, col in enumerate(initials_box.columns(7)):
        sheet.text(f"{tag}-wd{i}", names[i][0], col, font=BOLD, size=t["mini_day"]["size"],
                   min_size=t["mini_day"]["min"], align="center", valign="middle")
    rows = grid.rows(6)
    for r, week in enumerate(weeks(year, month, spec["week_start"])):
        cols = rows[r].columns(7)
        for i, day in enumerate(week):
            if not day:
                continue
            cell = cols[i]
            d = date(year, month, day)
            sheet.text(f"{tag}-d{day}", str(day), cell, size=t["mini_day"]["size"],
                       min_size=t["mini_day"]["min"], align="center", valign="middle")
            if d in marks:
                r_ring = min(cell.w, cell.h) / 2 - 0.25
                sheet.ring(cell.x + cell.w / 2, cell.y + cell.h / 2, r_ring, width_pt=0.7)


def build_year(spec: dict, design: str, paper: str) -> Path:
    o = spec["outputs"]["year"]
    year = spec["year"]
    t = spec["type"]
    path = OUT_PDF / o["file"].format(design=design, paper=paper)
    s = Sheet(path, paper, design, title=f"{o['title']} - {PAPER_LABEL[paper]}",
              subject=o["subject"], keywords=o["keywords"].format(design=design))
    marks = holidays_for(spec["holidays"], year)
    box = s.content

    s.footer(f"{year} calendar", 1, 1)
    _, box = box.take_bottom(7.5)

    slot = spec["slots"]["year-band"]
    band_row, box = box.take_top(slot["h"])
    s.slot("year-band", "year-band", band_row.centered(slot["w"], slot["h"]))
    _, box = box.take_top(3)

    title_row, box = box.take_top(15)
    left, right = title_row.columns(2)
    s.text("year-title", str(year), left, font=BOLD, size=t["year_title"]["size"],
           min_size=t["year_title"]["min"], valign="middle")
    s.text("year-subtitle", "Calendar with US holidays", right, size=t["year_subtitle"]["size"],
           min_size=t["year_subtitle"]["min"], align="right", valign="middle")
    _, box = box.take_top(4)

    # Holiday list at the bottom: heading + 3 columns.
    items = [(d, label) for d, labels in marks.items() for label in labels]
    per_col = -(-len(items) // 3)
    line_h = 3.9
    list_h = 5 + per_col * line_h
    list_box, box = box.take_bottom(list_h)
    _, box = box.take_bottom(5)
    head, lines = list_box.take_top(5)
    s.text("holidays-head", f"{year} holidays", head, font=BOLD, size=9, min_size=8,
           color=s.role["primary"], valign="top")
    for ci, col in enumerate(lines.columns(3, gap=4)):
        for ri, (d, label) in enumerate(items[ci * per_col:(ci + 1) * per_col]):
            row = Box(col.x, col.top - (ri + 1) * line_h, col.w, line_h)
            s.text(f"holiday-{d.isoformat()}-{label}", f"{SHORT[d.month - 1]} {d.day}  {label}", row,
                   size=t["holiday_list"]["size"], min_size=t["holiday_list"]["min"], valign="middle")

    for r, row in enumerate(box.rows(4, gap=5)):
        for c, cell in enumerate(row.columns(3, gap=7)):
            m = r * 3 + c + 1
            mini_month(s, f"m{m:02d}", cell, year, m, spec, marks)
    s.end_page()
    return s.save()


def month_page(s: Sheet, spec: dict, year: int, month: int, marks: dict[date, list[str]],
               page: int, total: int, label: str) -> None:
    t = spec["type"]
    box = s.content
    s.footer(label, page, total)
    _, box = box.take_bottom(7)

    header, box = box.take_top(30)
    title_box = Box(header.x, header.y, 62, header.h)
    name_box, year_box = title_box.take_top(14)
    s.text("month-title", MONTHS[month - 1], name_box, font=BOLD, size=t["month_title"]["size"],
           min_size=t["month_title"]["min"], valign="top")
    year_box, _ = year_box.take_top(7)
    s.text("month-year", str(year), year_box, font=BOLD, size=t["month_year"]["size"],
           min_size=t["month_year"]["min"], color=s.role["accent"], valign="top")

    minis_w = 2 * 37 + 5
    minis = Box(header.right - minis_w, header.y, minis_w, header.h)
    prev_y, prev_m = (year - 1, 12) if month == 1 else (year, month - 1)
    next_y, next_m = (year + 1, 1) if month == 12 else (year, month + 1)
    left, right = minis.columns(2, gap=5)
    mini_month(s, "prev", left, prev_y, prev_m, spec, {}, with_year=True)
    mini_month(s, "next", right, next_y, next_m, spec, {}, with_year=True)

    slot = spec["slots"]["month-band"]
    middle = Box(title_box.right, header.y, minis.x - title_box.right, header.h)
    s.slot("month-band", f"month-{month:02d}", middle.centered(slot["w"], slot["h"]), seed=month)
    _, box = box.take_top(3)

    names = weekday_names(spec["week_start"])
    wd_row, grid = box.take_top(7)
    for i, col in enumerate(wd_row.columns(7)):
        s.text(f"wd-{names[i]}", names[i], col, font=BOLD, size=t["weekday"]["size"],
               min_size=t["weekday"]["min"], color=s.role["primary"], align="center", valign="middle")

    month_weeks = weeks(year, month, spec["week_start"])
    for r, row in enumerate(grid.rows(len(month_weeks))):
        for i, cell in enumerate(row.columns(7)):
            s.frame(f"cell-{r}-{i}", cell)
            day = month_weeks[r][i]
            if not day:
                continue
            d = date(year, month, day)
            inner = cell.inset(1.6)
            num_box, rest = inner.take_top(6)
            is_holiday = d in marks
            s.text(f"day-{day}", str(day), num_box, font=BOLD, size=t["day_number"]["size"],
                   min_size=t["day_number"]["min"],
                   color=s.role["accent"] if is_holiday else None, valign="top")
            for k, label in enumerate(marks.get(d, [])):
                lb = Box(inner.x, inner.y + k * 4, inner.w, 4)
                s.text(f"holiday-{day}-{k}", label, lb, size=t["holiday_label"]["size"],
                       min_size=t["holiday_label"]["min"], color=s.role["primary"], valign="bottom")
    s.end_page()


def build_months(spec: dict, design: str, paper: str) -> Path:
    o = spec["outputs"]["months"]
    year = spec["year"]
    path = OUT_PDF / o["file"].format(design=design, paper=paper)
    s = Sheet(path, paper, design, landscape=True, title=f"{o['title']} - {PAPER_LABEL[paper]}",
              subject=o["subject"], keywords=o["keywords"].format(design=design))
    marks = holidays_for(spec["holidays"], year)
    for m in range(1, 13):
        month_page(s, spec, year, m, marks, m, 12, f"{year} monthly calendar")
    return s.save()


def build_month(spec: dict, design: str, paper: str, month: int) -> Path:
    o = spec["outputs"]["month"]
    year = spec["year"]
    name = MONTHS[month - 1]
    path = OUT_PDF / o["file"].format(month=name.lower(), design=design, paper=paper)
    s = Sheet(path, paper, design, landscape=True,
              title=f"{o['title'].format(Month=name)} - {PAPER_LABEL[paper]}",
              subject=o["subject"].format(Month=name),
              keywords=o["keywords"].format(month=name.lower(), design=design))
    month_page(s, spec, year, month, holidays_for(spec["holidays"], year), 1, 1, f"{name} {year}")
    return s.save()


def build(spec: dict) -> list[Path]:
    out = []
    for design in spec["designs"]:
        for paper in spec["papers"]:
            out.append(build_year(spec, design, paper))
            out.append(build_months(spec, design, paper))
            for m in range(1, 13):
                out.append(build_month(spec, design, paper, m))
    return out
