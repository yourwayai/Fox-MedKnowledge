#!/usr/bin/env python3
"""Generate the small synthetic evaluation set committed under examples/evaluation.

All samples are generated locally (no third-party images): chemical depictions
are rendered from public SMILES strings with RDKit (Cairo backend when
available), and non-chemical negatives are drawn with Pillow. The synthetic set
validates the evaluation harness and the heuristic candidate detector; real
open-licensed PDFs can be added to the same manifest format later.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw

CHEMICAL_SAMPLES = [
    ("aspirin", "CC(=O)Oc1ccccc1C(=O)O"),
    ("alanine", "C[C@H](N)C(=O)O"),
    ("caffeine", "Cn1cnc2c1c(=O)n(C)c(=O)n2C"),
    ("ibuprofen", "CC(C)Cc1ccc(cc1)C(C)C(=O)O"),
    ("paracetamol", "CC(=O)Nc1ccc(O)cc1"),
    ("glucose", "OC[C@H]1OC(O)[C@H](O)[C@@H](O)[C@@H]1O"),
]


def _save_png(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")


def _render_molecule(smiles: str) -> tuple[bytes, str]:
    try:
        from rdkit import Chem, rdBase
        from rdkit.Chem.Draw import rdMolDraw2D

        with rdBase.BlockLogs():
            mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            raise ValueError("invalid SMILES")
        drawer = rdMolDraw2D.MolDraw2DCairo(360, 280)
        drawer.drawOptions().setBackgroundColour((1.0, 1.0, 1.0, 1.0))
        with rdBase.BlockLogs():
            rdMolDraw2D.PrepareAndDrawMolecule(drawer, mol)
        drawer.FinishDrawing()
        return drawer.GetDrawingText(), "synthetic-rdkit-cairo"
    except Exception:
        # Fallback: simple Pillow line drawing (candidate detection only; the
        # ground-truth SMILES still refers to the intended molecule).
        image = Image.new("RGB", (360, 280), "white")
        draw = ImageDraw.Draw(image)
        cx, cy, radius = 150, 140, 55
        points = [
            (
                cx + radius * math.cos(math.radians(60 * i)),
                cy + radius * math.sin(math.radians(60 * i)),
            )
            for i in range(6)
        ]
        draw.line(points + [points[0]], fill="black", width=3)
        draw.line([points[0], (255, 85)], fill="black", width=3)
        draw.line([(255, 85), (310, 115)], fill="black", width=3)
        draw.text((280, 70), "OH", fill="black")
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue(), "synthetic-pillow-fallback"


def _negatives() -> dict[str, Image.Image]:
    negatives: dict[str, Image.Image] = {}

    frame = Image.new("RGB", (320, 240), "white")
    ImageDraw.Draw(frame).rectangle([16, 16, 304, 224], outline="black", width=4)
    negatives["border_frame"] = frame

    gradient = Image.new("RGB", (320, 240))
    pixels = gradient.load()
    for y in range(240):
        for x in range(320):
            blue = int(120 + 100 * math.sin(x / 14))
            pixels[x, y] = (int(255 * x / 320), int(255 * y / 240), blue)
    negatives["gradient_photo"] = gradient

    negatives["solid_gray"] = Image.new("RGB", (320, 240), (90, 95, 100))

    random.seed(42)
    noise = Image.new("L", (320, 240))
    noise.putdata([random.randint(0, 255) for _ in range(320 * 240)])
    negatives["noise"] = noise.convert("RGB")

    chart = Image.new("RGB", (360, 260), "white")
    draw = ImageDraw.Draw(chart)
    draw.line([(50, 30), (50, 210), (320, 210)], fill="black", width=2)
    for index, height in enumerate((70, 120, 45, 150, 95)):
        x0 = 75 + index * 45
        draw.rectangle([x0, 210 - height, x0 + 28, 210], outline="black", width=2)
        draw.line([(x0, 210 - height), (x0 + 28, 210 - height)], fill="black", width=2)
    draw.text((150, 225), "Treatment groups", fill="black")
    negatives["bar_chart"] = chart

    table = Image.new("RGB", (360, 220), "white")
    draw = ImageDraw.Draw(table)
    for row in range(5):
        y = 30 + row * 36
        draw.line([(30, y), (330, y)], fill="black", width=1)
    for column in range(6):
        x = 30 + column * 60
        draw.line([(x, 30), (x, 174)], fill="black", width=1)
    for row in range(4):
        for column in range(5):
            draw.text((38 + column * 60, 40 + row * 36), f"{row}.{column}", fill="black")
    negatives["table_grid"] = table

    return negatives


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "examples" / "evaluation",
    )
    args = parser.parse_args()
    out_dir: Path = args.out_dir
    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    entries: list[dict] = []
    for sample_id, smiles in CHEMICAL_SAMPLES:
        png, generator = _render_molecule(smiles)
        (images_dir / f"{sample_id}.png").write_bytes(png)
        entries.append(
            {
                "id": sample_id,
                "kind": "chemical",
                "image": f"images/{sample_id}.png",
                "expected_smiles": smiles,
                "source": generator,
                "license": "CC0-1.0",
                "notes": "Synthetic structure depiction generated for harness/detector testing.",
            }
        )
    for sample_id, image in _negatives().items():
        _save_png(image, images_dir / f"{sample_id}.png")
        entries.append(
            {
                "id": sample_id,
                "kind": "non_chemical",
                "image": f"images/{sample_id}.png",
                "expected_smiles": None,
                "source": "synthetic-pillow",
                "license": "CC0-1.0",
                "notes": "Synthetic negative sample (known false-positive risk for charts/tables).",
            }
        )
    manifest = out_dir / "manifest.jsonl"
    manifest.write_text(
        "\n".join(json.dumps(entry, ensure_ascii=False) for entry in entries) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(entries)} samples to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
