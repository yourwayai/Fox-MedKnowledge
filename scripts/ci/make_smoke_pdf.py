#!/usr/bin/env python3
"""Build a synthetic PDF (text + chemical figure + caption) for compose smoke tests.

Only Pillow is required. The chemical drawing is intentionally a simple
line-art hexagon on white so the heuristic candidate detector accepts it; the
structure then exercises the manual SMILES correction path (OCSR is disabled in
the default self-hosted stack).
"""

from __future__ import annotations

import argparse
import io
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from tests.pdf_factory import build_pdf  # noqa: E402


def _chemical_jpeg() -> bytes:
    image = Image.new("RGB", (440, 300), "white")
    draw = ImageDraw.Draw(image)
    cx, cy, radius = 170, 150, 62
    points = [
        (cx + radius * math.cos(math.radians(60 * i)), cy + radius * math.sin(math.radians(60 * i)))
        for i in range(6)
    ]
    draw.line(points + [points[0]], fill="black", width=3)
    draw.line([points[0], (300, 90)], fill="black", width=3)
    draw.line([(300, 90), (370, 130)], fill="black", width=3)
    draw.line([points[2], (85, 260)], fill="black", width=3)
    draw.text((335, 75), "OH", fill="black")
    draw.text((35, 250), "N", fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


def build_smoke_pdf() -> bytes:
    return build_pdf(
        title="Fox-MedKnowledge Smoke Paper",
        pages=[
            {
                "page_size": (300, 400),
                "lines": [
                    {
                        "text": "Aspirin (acetylsalicylic acid) is a common example.",
                        "x": 40,
                        "y": 360,
                        "font_size": 12,
                    },
                    {
                        "text": "Figure 1. Synthetic chemical structure.",
                        "x": 40,
                        "y": 92,
                        "font_size": 10,
                    },
                ],
                "image": _chemical_jpeg(),
                "image_rect": [40, 130, 220, 150],
            }
        ],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(build_smoke_pdf())
    print(f"Wrote smoke PDF to {args.output} ({args.output.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
