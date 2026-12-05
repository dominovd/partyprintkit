#!/usr/bin/env python3
"""Apply reviewed DeepSeek edits. Decisions live in content/review-<date>.json:
{slug: {"<index>": "accept" | "reject" | {"replace": "..."} | {"sub": [[old, new], ...]}}}
An index missing from the decisions is rejected."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
decisions = json.loads(Path(sys.argv[1]).read_text())
for slug, dec in decisions.items():
    draft = json.loads((ROOT / "output/content-drafts" / f"{slug}.json").read_text())
    path = ROOT / draft["file"]
    src = path.read_text()
    applied = 0
    for i, e in enumerate(draft["edits"]):
        d = dec.get(str(i), "reject")
        if d == "reject" or e["find"] == e["replace"]:
            continue
        rep = e["replace"]
        if isinstance(d, dict) and "replace" in d:
            rep = d["replace"]
        if isinstance(d, dict) and "sub" in d:
            for old, new in d["sub"]:
                assert old in rep, (slug, i, old)
                rep = rep.replace(old, new)
        assert src.count(e["find"]) == 1, (slug, i, "find not unique", e["find"][:60])
        src = src.replace(e["find"], rep)
        applied += 1
    path.write_text(src)
    print(f"{slug}: {applied} applied")
