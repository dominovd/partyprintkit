"""Visual regression: each published page against its approved snapshot.

Snapshots live in engine/snapshots/ (small greyscale renders). A page that
drifts from its snapshot fails the test and leaves a side-by-side image in
output/review/ for a human look. `--approve` rewrites the snapshot.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops

from .core import ENGINE, ROOT
from .publish import render

SNAP = ENGINE / "snapshots"
REVIEW = ROOT / "output" / "review"
DPI = 36
MAX_CHANGED = 0.002   # share of pixels allowed to differ noticeably


def compare(pdf: Path, page: int, approve: bool) -> str | None:
    img = render(pdf, page, dpi=DPI).convert("L")
    snap = SNAP / f"{pdf.stem}-p{page:02d}.png"
    if approve or not snap.exists():
        if not approve:
            return f"{snap.name}: no approved snapshot (run with --approve after a visual check)"
        SNAP.mkdir(exist_ok=True)
        img.save(snap, optimize=True)
        return None
    ref = Image.open(snap).convert("L")
    if ref.size != img.size:
        return f"{snap.name}: size {img.size} != snapshot {ref.size}"
    diff = ImageChops.difference(img, ref).point(lambda v: 255 if v > 40 else 0)
    changed = diff.histogram()[255] / (img.width * img.height)
    if changed > MAX_CHANGED:
        REVIEW.mkdir(parents=True, exist_ok=True)
        side = Image.new("L", (img.width * 3 + 20, img.height), 200)
        side.paste(ref, (0, 0)); side.paste(img, (img.width + 10, 0)); side.paste(diff, (2 * img.width + 20, 0))
        out = REVIEW / f"{pdf.stem}-p{page:02d}.png"
        side.save(out)
        return f"{snap.name}: {changed:.2%} of pixels changed, see {out.relative_to(ROOT)}"
    return None
