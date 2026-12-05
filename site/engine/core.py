"""Layout engine: sheets measured in millimetres, checked while they are drawn.

Every piece of content goes through Sheet.text() or Sheet.slot(). Both refuse
to draw outside the printable area, shrink text only down to the minimum size
the spec allows, and record the box they used. At the end of each page the
recorded boxes are checked for overlap. A layout that does not fit raises
LayoutError and the build stops: a bad sheet never reaches downloads/.

Coordinates: millimetres, origin bottom-left, like the PDF itself.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import yaml
from reportlab.graphics import renderPDF
from reportlab.lib.colors import HexColor
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ENGINE = Path(__file__).resolve().parent
SITE = ENGINE.parent
ROOT = SITE.parent
OUT_PDF = ROOT / "output" / "pdf"
OUT_LAYOUT = ROOT / "output" / "layout"
GRAPHICS = SITE / "graphics"

PAPERS = {"a4": (210.0, 297.0), "letter": (215.9, 279.4)}
PAPER_LABEL = {"a4": "A4", "letter": "US Letter"}
MARGIN = 15.0          # PRODUCT.md section 7, check 5
MIN_TEXT_PT = 8.0      # PRODUCT.md section 7: nothing below 8 pt
LINE = 1.18            # line height as a multiple of font size

REGULAR = "PPK-LiberationSans-Regular"
BOLD = "PPK-LiberationSans-Bold"

FONT_CANDIDATES = (
    SITE / "scripts" / "fonts",
    Path("/Users/denis/.cache/codex-runtimes/codex-primary-runtime/dependencies/"
         "node/node_modules/pdfjs-dist/standard_fonts"),
    Path("/usr/share/fonts/truetype/liberation"),
    Path("/usr/share/fonts/truetype/liberation2"),
    Path("/Library/Fonts"),
)

PT = 25.4 / 72  # mm per point


class LayoutError(Exception):
    pass


def load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def tokens() -> dict:
    return load_yaml(ENGINE / "designs.yaml")


_fonts_done = False


def register_fonts() -> None:
    global _fonts_done
    if _fonts_done:
        return
    for root in FONT_CANDIDATES:
        if (root / "LiberationSans-Regular.ttf").exists():
            pdfmetrics.registerFont(TTFont(REGULAR, str(root / "LiberationSans-Regular.ttf")))
            pdfmetrics.registerFont(TTFont(BOLD, str(root / "LiberationSans-Bold.ttf")))
            _fonts_done = True
            return
    raise SystemExit("LiberationSans-Regular.ttf not found in " + ", ".join(map(str, FONT_CANDIDATES)))


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def top(self) -> float:
        return self.y + self.h

    def inset(self, dx: float, dy: float | None = None) -> "Box":
        dy = dx if dy is None else dy
        return Box(self.x + dx, self.y + dy, self.w - 2 * dx, self.h - 2 * dy)

    def take_top(self, h: float) -> tuple["Box", "Box"]:
        """Split off a band of height h from the top. Returns (band, rest)."""
        if h > self.h + 1e-6:
            raise LayoutError(f"band {h:.1f} mm taller than box {self.h:.1f} mm")
        return Box(self.x, self.top - h, self.w, h), Box(self.x, self.y, self.w, self.h - h)

    def take_bottom(self, h: float) -> tuple["Box", "Box"]:
        if h > self.h + 1e-6:
            raise LayoutError(f"band {h:.1f} mm taller than box {self.h:.1f} mm")
        return Box(self.x, self.y, self.w, h), Box(self.x, self.y + h, self.w, self.h - h)

    def columns(self, n: int, gap: float = 0.0) -> list["Box"]:
        w = (self.w - gap * (n - 1)) / n
        return [Box(self.x + i * (w + gap), self.y, w, self.h) for i in range(n)]

    def rows(self, n: int, gap: float = 0.0) -> list["Box"]:
        """Top row first."""
        h = (self.h - gap * (n - 1)) / n
        return [Box(self.x, self.top - (i + 1) * h - i * gap, self.w, h) for i in range(n)]

    def centered(self, w: float, h: float) -> "Box":
        return Box(self.x + (self.w - w) / 2, self.y + (self.h - h) / 2, w, h)

    def contains(self, other: "Box", tol: float = 0.01) -> bool:
        return (other.x >= self.x - tol and other.y >= self.y - tol
                and other.right <= self.right + tol and other.top <= self.top + tol)

    def overlap(self, other: "Box") -> float:
        w = min(self.right, other.right) - max(self.x, other.x)
        h = min(self.top, other.top) - max(self.y, other.y)
        return w * h if w > 0 and h > 0 else 0.0

    def as_list(self) -> list[float]:
        return [round(v, 3) for v in (self.x, self.y, self.w, self.h)]


def text_width_mm(text: str, font: str, size: float) -> float:
    return pdfmetrics.stringWidth(text, font, size) * PT


def wrap(text: str, font: str, size: float, width: float, max_lines: int) -> list[str] | None:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if text_width_mm(trial, font, size) <= width:
            current = trial
            continue
        if not current:
            return None  # a single word wider than the box
        lines.append(current)
        current = word
        if text_width_mm(current, font, size) > width:
            return None
    if current:
        lines.append(current)
    return lines if len(lines) <= max_lines else None


class Sheet:
    """One PDF file. Pages are drawn in sequence; each page is checked on close."""

    def __init__(self, path: Path, paper: str, design: str, *, landscape: bool = False,
                 title: str, subject: str, keywords: str):
        register_fonts()
        self.path = path
        self.paper = paper
        self.landscape = landscape
        w, h = PAPERS[paper]
        if landscape:
            w, h = h, w
        self.width, self.height = w, h
        self.page_box = Box(0, 0, w, h)
        self.content = Box(MARGIN, MARGIN, w - 2 * MARGIN, h - 2 * MARGIN)
        t = tokens()
        self.design_id = design
        self.design = t["designs"][design]
        self.ink = HexColor(t["ink"])
        self.rule = HexColor(t["rule"])
        self.role = {k: HexColor(v) for k, v in self.design["roles"].items()}
        path.parent.mkdir(parents=True, exist_ok=True)
        self.c = canvas.Canvas(str(path), pagesize=(w * mm, h * mm), pageCompression=1,
                                 initialFontName=REGULAR, initialFontSize=8)
        self.c.setTitle(title)
        self.c.setSubject(subject)
        self.c.setKeywords(keywords)
        self.c.setAuthor("partyprintkit.com")
        self.c.setCreator("partyprintkit.com")
        self.pages: list[dict] = []
        self.zones: list[dict] = []

    # -- recording -------------------------------------------------------
    def zone(self, name: str, box: Box, kind: str = "content", **extra) -> None:
        if not self.content.contains(box):
            raise LayoutError(f"{self.path.name} p{len(self.pages) + 1}: '{name}' {box.as_list()} "
                              f"leaves the printable area {self.content.as_list()}")
        self.zones.append({"name": name, "kind": kind, "box": box.as_list(), **extra})

    def end_page(self) -> None:
        content = [z for z in self.zones if z["kind"] == "content"]
        for i, a in enumerate(content):
            ba = Box(*a["box"])
            for b in content[i + 1:]:
                if ba.overlap(Box(*b["box"])) > 0.01:
                    raise LayoutError(f"{self.path.name} p{len(self.pages) + 1}: "
                                      f"'{a['name']}' overlaps '{b['name']}'")
        self.pages.append({"zones": self.zones})
        self.zones = []
        self.c.showPage()

    def save(self) -> Path:
        if self.zones:
            self.end_page()
        self.c.save()
        OUT_LAYOUT.mkdir(parents=True, exist_ok=True)
        report = {
            "file": self.path.name, "paper": self.paper, "landscape": self.landscape,
            "design": self.design_id, "size_mm": [self.width, self.height],
            "margin_mm": MARGIN, "pages": self.pages,
        }
        (OUT_LAYOUT / (self.path.stem + ".json")).write_text(json.dumps(report, indent=1))
        return self.path

    # -- drawing ---------------------------------------------------------
    def text(self, name: str, text: str, box: Box, *, size: float, min_size: float = MIN_TEXT_PT,
             font: str = REGULAR, color=None, align: str = "left", valign: str = "top",
             max_lines: int = 1, record: bool = True) -> float:
        """Fit text into box, shrinking from size to min_size. Returns the size used."""
        if min_size < MIN_TEXT_PT:
            raise LayoutError(f"'{name}': min size {min_size} below {MIN_TEXT_PT} pt")
        s = size
        while s >= min_size - 1e-6:
            lines = wrap(text, font, s, box.w, max_lines)
            block_h = (len(lines) * s * LINE) * PT if lines else 0
            if lines and block_h <= box.h + 1e-6:
                break
            s -= 0.25
        else:
            raise LayoutError(f"{self.path.name}: '{name}' = {text!r} does not fit "
                              f"{box.w:.1f}x{box.h:.1f} mm at {min_size} pt")
        lead = s * LINE * PT
        if valign == "top":
            top = box.top
        elif valign == "middle":
            top = box.y + (box.h + block_h) / 2
        else:
            top = box.y + block_h
        c = self.c
        c.setFont(font, s)
        c.setFillColor(color or self.ink)
        used_w = 0.0
        for i, line in enumerate(lines):
            baseline = top - (i * lead) - s * 0.80 * PT - (lead - s * PT) / 2
            lw = text_width_mm(line, font, s)
            used_w = max(used_w, lw)
            if align == "left":
                c.drawString(box.x * mm, baseline * mm, line)
            elif align == "center":
                c.drawCentredString((box.x + box.w / 2) * mm, baseline * mm, line)
            else:
                c.drawRightString(box.right * mm, baseline * mm, line)
        if record:
            if align == "left":
                ux = box.x
            elif align == "center":
                ux = box.x + (box.w - used_w) / 2
            else:
                ux = box.right - used_w
            self.zone(name, Box(ux, top - block_h, used_w, block_h), text=text, size=s)
        return s

    def line(self, x1, y1, x2, y2, width_pt: float = 0.5, color=None) -> None:
        c = self.c
        c.setStrokeColor(color or self.rule)
        c.setLineWidth(width_pt)
        c.line(x1 * mm, y1 * mm, x2 * mm, y2 * mm)

    def frame(self, name: str, box: Box, width_pt: float = 0.5, color=None) -> None:
        c = self.c
        c.setStrokeColor(color or self.rule)
        c.setLineWidth(width_pt)
        c.rect(box.x * mm, box.y * mm, box.w * mm, box.h * mm, stroke=1, fill=0)
        self.zone(name, box, kind="container")

    def ring(self, cx: float, cy: float, r: float, color=None, width_pt: float = 0.8) -> None:
        c = self.c
        c.setStrokeColor(color or self.role["accent"])
        c.setLineWidth(width_pt)
        c.circle(cx * mm, cy * mm, r * mm, stroke=1, fill=0)

    def slot(self, name: str, slot_id: str, box: Box, seed: int = 0) -> str:
        """Graphic slot. Uses graphics/<design>/<slot_id>.svg when it exists,
        otherwise the design's built-in vector motif. Returns 'svg' or 'motif'."""
        svg = GRAPHICS / self.design_id / f"{slot_id}.svg"
        if svg.exists():
            from svglib.svglib import svg2rlg
            drawing = svg2rlg(str(svg))
            # renderPDF initializes a font even for text-free SVG drawings.
            # Keep that default embedded, like the rest of the calendar.
            drawing.initialFontName = REGULAR
            sx = box.w * mm / drawing.width
            sy = box.h * mm / drawing.height
            drawing.scale(sx, sy)
            drawing.width *= sx
            drawing.height *= sy
            renderPDF.draw(drawing, self.c, box.x * mm, box.y * mm)
            source = "svg"
        else:
            motif_band(self, box, seed)
            source = "motif"
        self.zone(name, box, slot=slot_id, source=source)
        return source

    def footer(self, label: str, page: int, total: int) -> None:
        band = Box(self.content.x, self.content.y, self.content.w, 4.5)
        self.text("footer", f"partyprintkit.com  |  print at 100% (Actual size)  |  {label}  |  {page}/{total}",
                  band, size=8, align="center", valign="bottom")


# -- built-in motifs: simple own vector forms (DESIGN.md section 6) ---------

def _triangle(c, x, y, s, color):
    p = c.beginPath(); p.moveTo(x * mm, y * mm); p.lineTo((x + s) * mm, y * mm)
    p.lineTo((x + s / 2) * mm, (y + s * 0.86) * mm); p.close()
    c.setFillColor(color); c.drawPath(p, fill=1, stroke=0)


def _diamond(c, x, y, s, color):
    p = c.beginPath(); p.moveTo(x * mm, (y + s / 2) * mm); p.lineTo((x + s / 2) * mm, (y + s) * mm)
    p.lineTo((x + s) * mm, (y + s / 2) * mm); p.lineTo((x + s / 2) * mm, y * mm); p.close()
    c.setFillColor(color); c.drawPath(p, fill=1, stroke=0)


def _leaf(c, x, y, s, color, flip):
    cx, cy = x + s / 2, y + s / 2
    a = math.radians(35 if flip else -35)
    def pt(px, py):
        dx, dy = px - cx, py - cy
        return ((cx + dx * math.cos(a) - dy * math.sin(a)) * mm, (cy + dx * math.sin(a) + dy * math.cos(a)) * mm)
    p = c.beginPath()
    p.moveTo(*pt(x, cy))
    p.curveTo(*pt(x + s * 0.3, y + s * 0.95), *pt(x + s * 0.7, y + s * 0.95), *pt(x + s, cy))
    p.curveTo(*pt(x + s * 0.7, y + s * 0.05), *pt(x + s * 0.3, y + s * 0.05), *pt(x, cy))
    p.close()
    c.setFillColor(color); c.drawPath(p, fill=1, stroke=0)


def motif_band(sheet: Sheet, box: Box, seed: int = 0) -> None:
    c = sheet.c
    colors = [sheet.role["primary"], sheet.role["accent"], sheet.role["support"]]
    kind = sheet.design["motif"]
    if kind == "rule":
        mid = box.y + box.h / 2
        sheet.line(box.x, mid + 0.8, box.right, mid + 0.8, 0.6, sheet.role["primary"])
        sheet.line(box.x, mid - 0.8, box.right, mid - 0.8, 0.6, sheet.role["primary"])
        s = min(box.h * 0.5, 4.0)
        c.setFillColor(HexColor("#FFFFFF"))
        c.rect((box.x + box.w / 2 - s) * mm, (mid - s / 2) * mm, 2 * s * mm, s * mm, stroke=0, fill=1)
        _diamond(c, box.x + box.w / 2 - s / 2, mid - s / 2, s, sheet.role["accent"])
        return
    s = min(box.h * 0.62, 6.0)
    step = s * 1.9
    n = max(1, int((box.w + step - s) // step))
    x0 = box.x + (box.w - ((n - 1) * step + s)) / 2
    y0 = box.y + (box.h - s) / 2
    for i in range(n):
        color = colors[(i + seed) % 3]
        x = x0 + i * step
        if kind == "leaf":
            _leaf(c, x, y0, s, color, (i + seed) % 2 == 0)
        else:
            (_triangle if (i + seed) % 2 == 0 else _diamond)(c, x, y0, s, color)
