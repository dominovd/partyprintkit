#!/usr/bin/env python3
"""Checks for every calendar PDF the engine builds.

Dates and holidays are read back from the PDF text and compared with an
independent source: weekday arithmetic from datetime and the `holidays`
package. The engine's own holiday rules are never consulted here.
"""

from __future__ import annotations

import calendar
import json
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parents[1])

import holidays as oracle_lib  # noqa: E402
import pdfplumber  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from engine.core import ENGINE, OUT_LAYOUT, OUT_PDF, PAPERS, load_yaml  # noqa: E402
from engine import snapshots  # noqa: E402
from engine.publish import render  # noqa: E402

PT_PER_MM = 72 / 25.4
MARGIN_MM = 15
MONTHS = list(calendar.month_name)[1:]
SHORT = list(calendar.month_abbr)[1:]
WEEKDAYS_SUN = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

# label printed on the sheet -> name in the `holidays` package
ORACLE_NAME = {
    "New Year's Day": "New Year's Day",
    "MLK Jr. Day": "Martin Luther King Jr. Day",
    "Valentine's Day": "Valentine's Day",
    "Presidents' Day": "Washington's Birthday",
    "St. Patrick's Day": "Saint Patrick's Day",
    "Easter": "Easter Sunday",
    "Mother's Day": "Mother's Day",
    "Memorial Day": "Memorial Day",
    "Juneteenth": "Juneteenth National Independence Day",
    "Father's Day": "Father's Day",
    "Independence Day": "Independence Day",
    "Labor Day": "Labor Day",
    "Columbus Day": "Columbus Day",
    "Halloween": "Halloween",
    "Veterans Day": "Veterans Day",
    "Thanksgiving": "Thanksgiving Day",
    "Christmas Eve": "Christmas Eve",
    "Christmas Day": "Christmas Day",
    "New Year's Eve": "New Year's Eve",
}

failures: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        failures.append(msg)


def oracle(year: int) -> dict[str, date]:
    out = {}
    for d, names in oracle_lib.US(years=year, categories=("public", "unofficial")).items():
        for n in names.split("; "):
            if "(observed)" not in n:
                out[n] = d
    return {label: out[name] for label, name in ORACLE_NAME.items()}


def sun_col(d: date) -> int:
    return (d.weekday() + 1) % 7  # Sunday = 0


# -- generic sheet checks --------------------------------------------------

def check_sheet(path: Path, paper: str, landscape: bool, pages: int) -> None:
    w, h = PAPERS[paper]
    if landscape:
        w, h = h, w
    reader = PdfReader(str(path))
    check(len(reader.pages) == pages, f"{path.name}: {len(reader.pages)} pages, expected {pages}")
    fonts = set()
    for page in reader.pages:
        box = page.mediabox
        pw, ph = float(box.width) / PT_PER_MM, float(box.height) / PT_PER_MM
        check(abs(pw - w) <= 0.5 and abs(ph - h) <= 0.5, f"{path.name}: page {pw:.1f}x{ph:.1f} mm")
        for f in (page.get("/Resources") or {}).get("/Font", {}).values():
            f = f.get_object()
            base = str(f.get("/BaseFont", ""))
            fonts.add(base)
            desc = f.get("/FontDescriptor") or (f.get("/DescendantFonts") or [None])[0]
            if desc is not None and "/FontDescriptor" in desc.get_object():
                desc = desc.get_object()["/FontDescriptor"]
            desc = desc.get_object() if desc is not None else {}
            check(any(k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3")),
                  f"{path.name}: font {base} not embedded")
            check("+" in base, f"{path.name}: font {base} not subset")
    check(len(fonts) == 2, f"{path.name}: font subsets {sorted(fonts)}")

    margin = MARGIN_MM * PT_PER_MM
    tol = 0.8
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            for obj in page.chars + page.lines + page.curves + page.rects:
                inside = (obj["x0"] >= margin - tol and obj["x1"] <= page.width - margin + tol
                          and obj["top"] >= margin - tol and obj["bottom"] <= page.height - margin + tol)
                if not inside:
                    check(False, f"{path.name} p{page.page_number}: object inside the 15 mm margin "
                                 f"at {obj['x0']:.0f},{obj['top']:.0f}")
                    break
            sizes = [c["size"] for c in page.chars if not c["text"].isspace()]
            check(min(sizes) >= 7.99, f"{path.name} p{page.page_number}: text below 8 pt")

    layout = OUT_LAYOUT / (path.stem + ".json")
    check(layout.exists(), f"{path.name}: no layout report")
    if layout.exists():
        report = json.loads(layout.read_text())
        check(len(report["pages"]) == pages, f"{path.name}: layout report pages")


def ink_coverage(path: Path, page: int) -> float:
    img = render(path, page, dpi=40).convert("L")
    hist = img.histogram()
    return sum(hist[:245]) / (img.width * img.height)


# -- month pages ----------------------------------------------------------

def words(page):
    return page.extract_words(keep_blank_chars=True, extra_attrs=["size", "fontname"])


def check_month_page(path: Path, page, year: int, month: int, truth: dict[str, date]) -> None:
    ws = words(page)
    tag = f"{path.name} p{page.page_number} {MONTHS[month - 1]}"
    heads = {w["text"]: w for w in ws if w["text"] in WEEKDAYS_SUN and w["size"] > 8.5}
    check(len(heads) == 7, f"{tag}: weekday header {sorted(heads)}")
    if len(heads) != 7:
        return
    centers = [(heads[n]["x0"] + heads[n]["x1"]) / 2 for n in WEEKDAYS_SUN]
    span = centers[1] - centers[0]
    col_left = [c - span / 2 for c in centers]

    def col_of(x0: float) -> int:
        return max(i for i, left in enumerate(col_left) if x0 >= left - 1)

    days = [w for w in ws if w["text"].isdigit() and w["size"] >= 9.9 and w["top"] > heads["Sunday"]["bottom"]]
    found = defaultdict(list)
    for w in days:
        found[int(w["text"])].append(w)
    n = calendar.monthrange(year, month)[1]
    check(sorted(found) == list(range(1, n + 1)) and all(len(v) == 1 for v in found.values()),
          f"{tag}: day numbers {sorted(found)}")
    tops = sorted({round(w["top"]) for w in days})
    for d, (w,) in ((d, v) for d, v in found.items() if len(v) == 1):
        dt = date(year, month, d)
        check(col_of(w["x0"]) == sun_col(dt), f"{tag}: {d} in column {col_of(w['x0'])}, is {dt:%A}")
        first = sun_col(date(year, month, 1))
        check(tops.index(round(w["top"])) == (first + d - 1) // 7, f"{tag}: {d} in wrong week row")

    row_h = (tops[1] - tops[0]) if len(tops) > 1 else 100
    labels = [w for w in ws if w["text"] in ORACLE_NAME]
    printed = {}
    for lab in labels:
        cands = [w for w in days if col_of(w["x0"]) == col_of(lab["x0"]) and 0 < lab["top"] - w["top"] < row_h]
        check(len(cands) == 1, f"{tag}: label {lab['text']} not inside one day cell")
        if len(cands) == 1:
            printed[lab["text"]] = date(year, month, int(cands[0]["text"]))
    expected = {k: v for k, v in truth.items() if v.month == month}
    check(printed == expected, f"{tag}: holidays {printed} != oracle {expected}")


# -- year page --------------------------------------------------------------

def check_year_page(path: Path, page, year: int, truth: dict[str, date]) -> None:
    ws = words(page)
    tag = f"{path.name}"
    titles = {w["text"]: w for w in ws if w["text"] in MONTHS and w["size"] >= 7.9 and "Bold" in w["fontname"]}
    check(len(titles) == 12, f"{tag}: mini month titles {sorted(titles)}")
    if len(titles) != 12:
        return
    xs = sorted({round(t["x0"]) for t in titles.values()})
    block_w = xs[1] - xs[0]
    list_head = next(w for w in ws if w["text"] == f"{year} holidays")
    digits = [w for w in ws if w["text"].isdigit() and w["size"] < 9 and w["top"] < list_head["top"]
              and w["text"] != str(year)]
    cells: dict[date, dict] = {}
    for m, name in enumerate(MONTHS, 1):
        t = titles[name]
        below = [o["top"] for o in titles.values() if abs(o["x0"] - t["x0"]) < 2 and o["top"] > t["top"] + 1]
        bottom = min(below) if below else list_head["top"]
        region = lambda w: t["x0"] - 2 <= w["x0"] < t["x0"] + block_w - 4 and t["bottom"] < w["top"] < bottom  # noqa: E731
        initials = sorted([w for w in ws if len(w["text"]) == 1 and w["text"] in "SMTWF" and region(w)],
                          key=lambda w: w["x0"])[:7]
        check("".join(w["text"] for w in initials) == "SMTWTFS", f"{tag} {name}: initials")
        if len(initials) != 7:
            continue
        cx = [(w["x0"] + w["x1"]) / 2 for w in initials]
        ds = [w for w in digits if region(w) and w["top"] > initials[0]["bottom"]]
        nums = sorted(int(w["text"]) for w in ds)
        n = calendar.monthrange(year, m)[1]
        check(nums == list(range(1, n + 1)), f"{tag} {name}: days {nums}")
        tops = sorted({round(w["top"]) for w in ds})
        first = sun_col(date(year, m, 1))
        for w in ds:
            d = date(year, m, int(w["text"]))
            col = min(range(7), key=lambda i: abs(cx[i] - (w["x0"] + w["x1"]) / 2))
            check(col == sun_col(d), f"{tag} {name}: {d.day} under wrong weekday")
            check(tops.index(round(w["top"])) == (first + d.day - 1) // 7, f"{tag} {name}: {d.day} wrong row")
            cells[d] = w

    grid_top = min(t["top"] for t in titles.values())
    rings = [c for c in page.curves if abs(c["width"] - c["height"]) < 0.5 and c["width"] < 6 * PT_PER_MM
             and grid_top < c["top"] < list_head["top"]]
    ringed = set()
    for r in rings:
        rx, ry = (r["x0"] + r["x1"]) / 2, (r["top"] + r["bottom"]) / 2
        d = min(cells, key=lambda k: ((cells[k]["x0"] + cells[k]["x1"]) / 2 - rx) ** 2
                + ((cells[k]["top"] + cells[k]["bottom"]) / 2 - ry) ** 2)
        ringed.add(d)
    check(ringed == set(truth.values()), f"{tag}: ringed dates differ from oracle "
                                         f"{sorted(ringed ^ set(truth.values()))}")

    pattern = re.compile(r"^(" + "|".join(SHORT) + r") (\d{1,2})\s+(.+)$")
    listed = {}
    for w in ws:
        m = pattern.match(w["text"])
        if m and w["top"] > list_head["top"]:
            listed[m.group(3)] = date(year, SHORT.index(m.group(1)) + 1, int(m.group(2)))
    check(listed == truth, f"{tag}: holiday list differs from oracle "
                           f"{ {k: v for k, v in listed.items() if truth.get(k) != v} }")


def main() -> None:
    approve = "--approve" in sys.argv
    for spec_path in sorted((ENGINE / "specs").glob("*.yaml")):
        spec = load_yaml(spec_path)
        if spec["artifact"] != "calendar":
            continue
        year = spec["year"]
        truth = oracle(year)
        o = spec["outputs"]
        for design in spec["designs"]:
            for paper in spec["papers"]:
                yp = OUT_PDF / o["year"]["file"].format(design=design, paper=paper)
                mp = OUT_PDF / o["months"]["file"].format(design=design, paper=paper)
                check_sheet(yp, paper, False, 1)
                check_sheet(mp, paper, True, 12)
                with pdfplumber.open(str(yp)) as pdf:
                    check_year_page(yp, pdf.pages[0], year, truth)
                with pdfplumber.open(str(mp)) as pdf:
                    for i, page in enumerate(pdf.pages):
                        check_month_page(mp, page, year, i + 1, truth)
                for m in range(1, 13):
                    sp = OUT_PDF / o["month"]["file"].format(month=MONTHS[m - 1].lower(), design=design, paper=paper)
                    check_sheet(sp, paper, True, 1)
                    with pdfplumber.open(str(sp)) as pdf:
                        check_month_page(sp, pdf.pages[0], year, m, truth)
                cov = max(ink_coverage(yp, 1), ink_coverage(mp, 1))
                check(cov <= 0.40, f"{yp.name}: ink coverage {cov:.0%} over 40%")
                for path, pages in (() if "--no-snapshots" in sys.argv else ((yp, 1), (mp, 12))):
                    for p in range(1, pages + 1):
                        err = snapshots.compare(path, p, approve)
                        if err:
                            failures.append(err)
    if failures:
        print("\n".join(f"FAIL {f}" for f in failures[:60]))
        print(f"{len(failures)} failure(s)")
        sys.exit(1)
    print("calendar: all checks passed")


if __name__ == "__main__":
    main()
