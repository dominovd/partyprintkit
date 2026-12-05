#!/usr/bin/env python3
"""Check every SVG in site/graphics/ against the slot it fills.

Usage: python3 engine/lint_graphics.py [file.svg ...]

A file is accepted only if:
  * it sits at graphics/<design>/<slot>.svg for a slot declared in a spec;
  * width/height are given in mm and match the slot within 0.1 mm,
    and the viewBox has the same proportions;
  * it has no raster images, live text, filters, gradients or masks;
  * every fill and stroke colour belongs to the design palette (designs.yaml);
  * no stroke is thinner than 0.18 mm (0.5 pt) at print size;
  * svglib can render it (the PDF engine uses svglib).
Missing files are listed, not failed: the slot falls back to the built-in motif.
"""

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parents[1])

from engine.core import ENGINE, GRAPHICS, load_yaml, tokens  # noqa: E402

FORBIDDEN = {"image", "text", "tspan", "textPath", "foreignObject", "filter", "linearGradient",
             "radialGradient", "mask", "pattern", "use"}
MIN_STROKE_MM = 0.18   # PRODUCT.md section 5: nothing thinner than 0.5 pt
TOL_MM = 0.1
NAMED = {"white": "#FFFFFF", "black": "#000000"}


def expected_slots() -> dict[str, tuple[float, float]]:
    slots = {}
    for spec_path in (ENGINE / "specs").glob("*.yaml"):
        spec = load_yaml(spec_path)
        for name, size in (spec.get("slots") or {}).items():
            if name == "month-band":
                for m in range(1, 13):
                    slots[f"month-{m:02d}"] = (size["w"], size["h"])
            else:
                slots[name] = (size["w"], size["h"])
    return slots


def mm_value(raw: str | None) -> float | None:
    if not raw:
        return None
    m = re.fullmatch(r"\s*([0-9.]+)\s*mm\s*", raw)
    return float(m.group(1)) if m else None


def norm_color(v: str) -> str | None:
    v = v.strip()
    if v in ("none", "transparent", ""):
        return None
    v = NAMED.get(v.lower(), v)
    if re.fullmatch(r"#[0-9a-fA-F]{3}", v):
        v = "#" + "".join(ch * 2 for ch in v[1:])
    return v.upper()


def styles(el) -> dict[str, str]:
    out = {k: el.get(k) for k in ("fill", "stroke", "stroke-width", "stop-color") if el.get(k) is not None}
    for decl in (el.get("style") or "").split(";"):
        if ":" in decl:
            k, v = decl.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def transform_scale(raw: str | None) -> float:
    """Area scale factor of an SVG transform list, as a linear factor."""
    factor = 1.0
    for name, args in re.findall(r"(matrix|scale|rotate|translate|skewX|skewY)\s*\(([^)]*)\)", raw or ""):
        nums = [float(x) for x in re.split(r"[ ,]+", args.strip()) if x]
        if name == "scale":
            sx = nums[0]
            sy = nums[1] if len(nums) > 1 else sx
            factor *= abs(sx * sy) ** 0.5
        elif name == "matrix":
            a, b, c, d = nums[:4]
            factor *= abs(a * d - b * c) ** 0.5
    return factor


def walk(el, scale: float = 1.0):
    scale *= transform_scale(el.get("transform"))
    yield el, scale
    for child in el:
        yield from walk(child, scale)


def lint(path: Path, slots: dict, palettes: dict) -> list[str]:
    errs = []
    design, slot = path.parent.name, path.stem
    if design not in palettes:
        return [f"folder '{design}' is not a design ({', '.join(palettes)})"]
    if slot not in slots:
        return [f"'{slot}' is not a declared slot"]
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        return [f"not valid XML: {e}"]
    w, h = mm_value(root.get("width")), mm_value(root.get("height"))
    sw, sh = slots[slot]
    if w is None or h is None:
        errs.append(f"width/height must be in mm, got {root.get('width')!r} x {root.get('height')!r}")
    elif abs(w - sw) > TOL_MM or abs(h - sh) > TOL_MM:
        errs.append(f"size {w} x {h} mm, slot is {sw} x {sh} mm")
    vb = [float(x) for x in re.split(r"[ ,]+", (root.get("viewBox") or "").strip()) if x]
    scale = None
    if len(vb) != 4:
        errs.append("viewBox missing")
    else:
        if abs(vb[2] / vb[3] - sw / sh) > 0.002:
            errs.append(f"viewBox proportions {vb[2]}:{vb[3]} do not match {sw}:{sh}")
        scale = sw / vb[2]
    palette = {c.upper() for c in palettes[design]}
    bad_colors, thin = set(), set()
    for el, local in walk(root):
        tag = el.tag.split("}")[-1]
        if tag in FORBIDDEN:
            errs.append(f"<{tag}> not allowed")
        if tag == "style":
            errs.append("<style> block not allowed: put fill/stroke on the shapes")
        st = styles(el)
        for key in ("fill", "stroke", "stop-color"):
            if key in st:
                c = norm_color(st[key])
                if c and c not in palette:
                    bad_colors.add(st[key])
        if scale and "stroke-width" in st and norm_color(st.get("stroke", "none")):
            try:
                width_mm = float(re.sub(r"[a-z]+$", "", st["stroke-width"])) * scale * local
                if width_mm < MIN_STROKE_MM:
                    thin.add(round(width_mm, 3))
            except ValueError:
                errs.append(f"stroke-width {st['stroke-width']!r} not a number")
    if bad_colors:
        errs.append(f"colours outside the {design} palette: {sorted(bad_colors)}; allowed {sorted(palette)}")
    if thin:
        errs.append(f"strokes thinner than {MIN_STROKE_MM} mm at print size: {sorted(thin)}")
    if not errs:
        from svglib.svglib import svg2rlg
        if svg2rlg(str(path)) is None:
            errs.append("svglib cannot render it")
    return errs


def main() -> None:
    slots = expected_slots()
    palettes = {k: v["palette"] for k, v in tokens()["designs"].items()}
    files = [Path(a) for a in sys.argv[1:]] or sorted(GRAPHICS.glob("*/*.svg"))
    failed = 0
    for f in files:
        errs = lint(f.resolve(), slots, palettes)
        if errs:
            failed += 1
            print(f"FAIL {f.parent.name}/{f.name}")
            for e in errs:
                print(f"     {e}")
        else:
            print(f"ok   {f.parent.name}/{f.name}")
    if not sys.argv[1:]:
        missing = [f"{d}/{s}.svg" for d in palettes for s in sorted(slots)
                   if not (GRAPHICS / d / f"{s}.svg").exists()]
        if missing:
            print(f"{len(missing)} slot(s) without SVG use the built-in motif")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
