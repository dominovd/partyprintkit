#!/usr/bin/env python3
"""Build every spec in engine/specs/. Usage: python3 engine/build.py [spec-id ...]"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parents[1])  # site/, not engine/

from engine import calendar_sheets as calendar_artifact  # noqa: E402
from engine.core import ENGINE, LayoutError, load_yaml  # noqa: E402

ARTIFACTS = {"calendar": calendar_artifact.build}


def specs(selected: list[str]) -> list[dict]:
    out = []
    for path in sorted((ENGINE / "specs").glob("*.yaml")):
        spec = load_yaml(path)
        if not selected or spec["id"] in selected:
            out.append(spec)
    return out


def main() -> None:
    built = []
    for spec in specs([a for a in sys.argv[1:] if not a.startswith("--")]):
        try:
            built += ARTIFACTS[spec["artifact"]](spec)
        except LayoutError as err:
            print(f"LAYOUT FAIL {spec['id']}: {err}")
            sys.exit(1)
        print(f"{spec['id']}: {len(built)} PDF")
    if "--no-publish" not in sys.argv:
        from engine.publish import publish
        for spec in specs([a for a in sys.argv[1:] if not a.startswith("--")]):
            publish(spec)


if __name__ == "__main__":
    main()
