"""Copy what a page links to into public/, and draw its vertical assets.

Only files listed under `publish` in the spec leave output/: an unlinked file
in downloads/ is defect H. Previews are rendered from the PDFs themselves, so
the picture on the page is the product the visitor downloads.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .core import FONT_CANDIDATES, OUT_PDF, SITE, tokens

DOWNLOADS = SITE / "public" / "downloads"
SOCIAL = SITE / "public" / "social"
PHOTOS = SITE / "src" / "assets" / "photos"
W, H = 1000, 1500


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "LiberationSans-Bold.ttf" if bold else "LiberationSans-Regular.ttf"
    for root in FONT_CANDIDATES:
        if (root / name).exists():
            return ImageFont.truetype(str(root / name), size=size)
    raise SystemExit(f"{name} not found")


def pdftoppm() -> str:
    for cand in ("/Users/denis/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/override/pdftoppm",
                 shutil.which("pdftoppm") or ""):
        if cand and Path(cand).exists():
            return cand
    return "pdftoppm"


def render(pdf: Path, page: int, dpi: int = 130) -> Image.Image:
    with tempfile.TemporaryDirectory(prefix="ppk-") as tmp:
        prefix = Path(tmp) / "p"
        subprocess.run([pdftoppm(), "-f", str(page), "-l", str(page), "-singlefile", "-png",
                        "-r", str(dpi), str(pdf), str(prefix)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return Image.open(prefix.with_suffix(".png")).convert("RGB").copy()


def card(image: Image.Image, width: int, height: int, angle: float = 0) -> Image.Image:
    image = image.copy()
    image.thumbnail((width, height), Image.Resampling.LANCZOS)
    pad, sp = 18, 24
    layer = Image.new("RGBA", (image.width + 2 * sp, image.height + 2 * sp))
    shadow = Image.new("RGBA", layer.size)
    ImageDraw.Draw(shadow).rounded_rectangle(
        (sp - pad, sp - pad, sp + image.width + pad, sp + image.height + pad), radius=14,
        fill=(24, 56, 58, 58))
    layer.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(13)))
    paper = Image.new("RGBA", (image.width + 2 * pad, image.height + 2 * pad), "white")
    paper.alpha_composite(image.convert("RGBA"), (pad, pad))
    layer.alpha_composite(paper, (sp - pad, sp - pad))
    if angle:
        layer = layer.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    return layer


def paste(canvas: Image.Image, layer: Image.Image, x: int, y: int) -> None:
    canvas.alpha_composite(layer, (int(x - layer.width / 2), int(y - layer.height / 2)))


def calendar_preview(year_pdf: Path, months_pdf: Path, spec: dict, design: str) -> Image.Image:
    t = tokens()
    roles = t["designs"][design]["roles"]
    accent, primary, ink = roles["accent"], roles["primary"], t["ink"]
    image = Image.new("RGBA", (W, H), t["paper_preview"])
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, W, 20), fill=primary)
    draw.text((70, 74), "FREE PRINTABLE · NO SIGN-UP", font=font(23, True), fill=accent)
    draw.text((70, 122), f"{spec['year']} Calendar", font=font(58, True), fill=ink)
    draw.text((72, 205), "Year on one page · 12 months · US holidays", font=font(27), fill=ink)
    draw.text((70, 1435), "partyprintkit.com", font=font(24, True), fill=ink)
    paste(image, card(render(year_pdf, 1), 470, 640, -3), 360, 690)
    paste(image, card(render(months_pdf, 2), 600, 460, 4), 620, 1130)
    return image


def publish(spec: dict) -> list[Path]:
    pub = spec["publish"]
    written: list[Path] = []
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    for design in pub["designs"]:
        files = {}
        for kind in pub["files"]:
            for paper in spec["papers"]:
                name = spec["outputs"][kind]["file"].format(design=design, paper=paper)
                shutil.copy2(OUT_PDF / name, DOWNLOADS / name)
                written.append(DOWNLOADS / name)
                files[(kind, paper)] = OUT_PDF / name
        if spec["artifact"] == "calendar":
            stem = f"{spec['id']}-{design}"
            img = calendar_preview(files[("year", "letter")], files[("months", "letter")], spec, design)
            png = DOWNLOADS / f"{stem}-1000x1500.png"
            img.convert("RGB").save(png, format="PNG", optimize=True)
            PHOTOS.mkdir(parents=True, exist_ok=True)
            img.convert("RGB").save(PHOTOS / f"sheet-{stem}.png", format="PNG", optimize=True)
            social = img.copy()
            d = ImageDraw.Draw(social)
            accent = tokens()["designs"][design]["roles"]["accent"]
            d.rounded_rectangle((650, 65, 930, 118), radius=26, fill=accent)
            d.text((690, 78), "SAVE & PRINT", font=font(19, True), fill="white")
            SOCIAL.mkdir(parents=True, exist_ok=True)
            social.convert("RGB").save(SOCIAL / f"{stem}-1000x1500.jpg", format="JPEG", quality=92, optimize=True)
            written += [png, SOCIAL / f"{stem}-1000x1500.jpg"]
    if spec["artifact"] == "calendar":
        import json
        from datetime import date
        from .holidays_us import holidays_for
        data_dir = SITE / "src" / "data" / "generated"
        data_dir.mkdir(parents=True, exist_ok=True)
        rows = [{"date": d.isoformat(), "label": label, "weekday": d.strftime("%A"),
                 "display": f"{d.strftime('%B')} {d.day}"}
                for d, labels in holidays_for(spec["holidays"], spec["year"]).items() for label in labels]
        (data_dir / f"{spec['id']}.json").write_text(json.dumps({"year": spec["year"], "holidays": rows}, indent=1))
    print(f"{spec['id']}: published {len(written)} files")
    return written
