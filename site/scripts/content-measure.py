#!/usr/bin/env python3
"""Keyword placement on built pages, measured the way keyword-rules.md measures the top.

Text = <main> without the breadcrumb, scripts, styles and JSON-LD. Header and
footer are outside <main>. Counts are case-insensitive, hyphen equals space.

  python3 scripts/content-measure.py [DIST]                 table for every brief
  python3 scripts/content-measure.py DIST --save base.json   keep a baseline
  python3 scripts/content-measure.py DIST --check base.json  verify a rewrite:
      fails on H2 changes (DESIGN.md 14), research numbers in copy (DESIGN.md 10),
      long dashes, keyword above 20 per 1000, two keywords in one sentence
"""

from __future__ import annotations

import html as htmllib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BRIEFS = ROOT / "content" / "briefs-keywords.json"


def strip(fragment: str, blocks: bool = False) -> str:
    fragment = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", fragment, flags=re.S)
    if blocks:  # a heading, paragraph, list item or cell ends a sentence
        fragment = re.sub(r"</?(h[1-6]|p|li|td|th|summary|figcaption|strong|b|dt|dd|div)[^>]*>", " \u2029 ", fragment)
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"[ \t\n\r]+", " ", htmllib.unescape(fragment)).strip()


def kw_re(kw: str) -> re.Pattern:
    return re.compile(r"(?<![a-z0-9])" + re.escape(kw.lower()).replace(r"\ ", r"[ -]") + r"(?![a-z0-9])", re.I)


def measure(page_html: str, kw: str, variants: list[str]) -> dict:
    title = strip(re.search(r"<title>(.*?)</title>", page_html, re.S).group(1))
    main = re.search(r"<main[^>]*>(.*)</main>", page_html, re.S).group(1)
    main = re.sub(r'<nav class="crumbs".*?</nav>', " ", main, flags=re.S)
    text = strip(main)
    words = text.split()
    rx = kw_re(kw)
    exact = len(rx.findall(text))
    h1 = strip(re.search(r"<h1[^>]*>(.*?)</h1>", main, re.S).group(1))
    heads = [(lvl, strip(t)) for lvl, t in re.findall(r"<h([23])[^>]*>(.*?)</h\1>", main, re.S)]
    faq = [strip(q) for q in re.findall(r"<summary[^>]*>(.*?)</summary>", main, re.S)]
    allkw = [rx] + [kw_re(v) for v in variants]
    any_kw = lambda s: any(r.search(s) for r in allkw)  # noqa: E731
    first120 = " ".join(words[:120])
    sentences = [s for chunk in strip(main, blocks=True).split("\u2029")
                 for s in re.split(r"(?<=[.!?:])\s+", chunk) if s.strip()]
    return {
        "words": len(words),
        "exact": exact,
        "per1000": round(exact / max(len(words), 1) * 1000, 1),
        "variants": sum(len(kw_re(v).findall(text)) for v in variants),
        "title": bool(rx.search(title)),
        "h1": bool(rx.search(h1)),
        "first120": len(rx.findall(first120)),
        "h2": [t for lvl, t in heads if lvl == "2"],
        "headings_with_kw": sum(1 for _, t in heads if any_kw(t)),
        "headings": len(heads),
        "faq_with_kw": sum(1 for q in faq if any_kw(q)),
        "faq": len(faq),
        "double_kw_sentences": [s[:90] for s in sentences if len(rx.findall(s)) > 1],
        "dashes": text.count("—") + text.count("–"),
        "research_words": re.findall(r"\b(search volume|KD|keyword difficulty|AI Overview|measured)\b", text),
    }


def main() -> None:
    args = sys.argv[1:]
    dist = Path(args[0]) if args and not args[0].startswith("--") else ROOT / "site" / "dist"
    briefs = json.loads(BRIEFS.read_text())
    out, fails = {}, []
    print(f"{'page':22} {'words':>5} {'kw':>3} {'/1000':>5} {'var':>3} T H1 {'120':>3} {'Hkw':>5} {'FAQkw':>5}")
    for slug, b in briefs.items():
        if not b.get("keyword"):
            continue
        page = dist / b["url"].strip("/") / "index.html" if b["url"] != "/" else dist / "index.html"
        m = measure(page.read_text(), b["keyword"], b.get("variants", []))
        out[slug] = m
        print(f"{slug:22} {m['words']:5} {m['exact']:3} {m['per1000']:5} {m['variants']:3} "
              f"{'y' if m['title'] else '-'} {'y ' if m['h1'] else '- '} {m['first120']:3} "
              f"{m['headings_with_kw']:2}/{m['headings']:<2} {m['faq_with_kw']:2}/{m['faq']:<2}")
    if "--save" in args:
        Path(args[args.index("--save") + 1]).write_text(json.dumps(out, indent=1))
    if "--check" in args:
        base = json.loads(Path(args[args.index("--check") + 1]).read_text())
        for slug, m in out.items():
            if base.get(slug):
                it = iter(m["h2"])
                if not all(h in it for h in base[slug]["h2"]):  # old H2 kept, in order; new cards may add H2
                    fails.append(f"{slug}: H2 changed {base[slug]['h2']} -> {m['h2']}")
            if m["per1000"] > 20:
                fails.append(f"{slug}: keyword {m['per1000']} per 1000, ceiling 20")
            if m["double_kw_sentences"]:
                fails.append(f"{slug}: keyword twice in one sentence: {m['double_kw_sentences'][:2]}")
            if m["dashes"]:
                fails.append(f"{slug}: {m['dashes']} long/en dashes")
            if m["research_words"]:
                fails.append(f"{slug}: research words in copy {m['research_words']}")
        print("\n".join("FAIL " + f for f in fails) or "check passed")
        sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
