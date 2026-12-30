"""Fixed synthetic-sample regression baseline (S4-3).

Protects the core parse -> candidate-detection -> RDKit-validation chain and
the synthetic evaluation baseline from silent drift.
"""

from __future__ import annotations

import io
import math

from PIL import Image, ImageDraw

from app.services.chemistry.candidate_detector import classify_chemical_candidate
from app.services.chemistry.evaluation import evaluate_chemistry_dataset
from app.services.chemistry.validator import validate_smiles
from app.services.parsing.pdf_parser import parse_pdf_bytes
from tests.pdf_factory import build_pdf

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"


def _chemical_jpeg() -> bytes:
    image = Image.new("RGB", (440, 300), "white")
    draw = ImageDraw.Draw(image)
    cx, cy, radius = 170, 150, 62
    points = [
        (
            cx + radius * math.cos(math.radians(60 * i)),
            cy + radius * math.sin(math.radians(60 * i)),
        )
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


def _baseline_pdf() -> bytes:
    return build_pdf(
        title="Fox-MedKnowledge Regression Baseline",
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


def test_fixed_synthetic_pdf_parse_and_candidate_baseline():
    parsed = parse_pdf_bytes(_baseline_pdf(), max_pages=10, render_dpi=108)
    assert parsed.parser_version.startswith("pdfplumber-")
    assert parsed.page_count == 1
    assert parsed.title == "Fox-MedKnowledge Regression Baseline"
    page = parsed.pages[0]
    assert page.width == 300.0 and page.height == 400.0
    assert [block.text_content for block in page.blocks] == [
        "Aspirin (acetylsalicylic acid) is a common example.",
        "Figure 1. Synthetic chemical structure.",
    ]
    assert len(page.assets) == 1
    asset = page.assets[0]
    assert asset.bbox == [40.0, 120.0, 260.0, 270.0]
    assert asset.caption == "Figure 1. Synthetic chemical structure."
    assert page.preview_png.startswith(b"\x89PNG\r\n\x1a\n")

    decision = classify_chemical_candidate(asset.image_png, asset.bbox)
    assert decision.is_candidate is True
    assert decision.score >= 0.8
    assert "line_drawing_on_light_background" in decision.reasons


def test_aspirin_reference_descriptors_are_stable():
    validation = validate_smiles(ASPIRIN)
    assert validation.status == "valid"
    assert validation.canonical_smiles == ASPIRIN
    assert validation.molecular_formula == "C9H8O4"
    assert str(validation.molecular_weight) == "180.15900"
    assert validation.inchikey == "BSYNRYMUTXBXSQ-UHFFFAOYSA-N"


def test_synthetic_evaluation_baseline_metrics_are_stable():
    from pathlib import Path

    manifest = Path(__file__).resolve().parents[2] / "examples" / "evaluation" / "manifest.jsonl"
    report = evaluate_chemistry_dataset(manifest)
    candidate = report["candidate_detection"]["metrics"]
    assert candidate["precision"] == 1.0
    assert candidate["recall"] == 1.0
    assert candidate["f1"] == 1.0
    assert report["ocsr"]["counts"]["total"] == 6
