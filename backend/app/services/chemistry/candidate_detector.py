"""Heuristic chemical-structure candidate detector.

Sprint 3 intentionally avoids binding a heavy object-detection model into the
core image. Candidate crops come from the S1 ``document_assets`` extraction;
this module filters out obvious non-structure images (photos, solid fills,
banners, decorative frames) using cheap Pillow metrics so only plausible
line-drawing diagrams reach OCSR / the review UI.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Any

from PIL import Image, ImageFilter, UnidentifiedImageError

MIN_PIXEL_SIDE = 24
MIN_BBOX_SIDE_PT = 8.0
ANALYSIS_MAX_SIDE = 160
WHITE_THRESHOLD = 235
INK_THRESHOLD = 180
EDGE_THRESHOLD = 60
COLORFUL_SPREAD = 45
SCORE_THRESHOLD = 0.5


@dataclass
class CandidateDecision:
    is_candidate: bool
    score: float
    reasons: list[str] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_candidate": self.is_candidate,
            "score": round(self.score, 4),
            "reasons": list(self.reasons),
            "metrics": {key: round(value, 4) for key, value in self.metrics.items()},
        }


def _reject(reasons: list[str], metrics: dict[str, float], score: float = 0.0) -> CandidateDecision:
    return CandidateDecision(False, max(0.0, min(1.0, score)), reasons, metrics)


def classify_chemical_candidate(
    image_bytes: bytes,
    bbox: list[float] | None = None,
) -> CandidateDecision:
    """Classify a cropped image as ``chemical_candidate`` or generic ``image``."""
    if bbox is not None and len(bbox) == 4:
        if (bbox[2] - bbox[0]) < MIN_BBOX_SIDE_PT or (bbox[3] - bbox[1]) < MIN_BBOX_SIDE_PT:
            return _reject(
                ["too_small"],
                {"bbox_width": bbox[2] - bbox[0], "bbox_height": bbox[3] - bbox[1]},
            )

    try:
        with Image.open(io.BytesIO(image_bytes)) as opened:
            image = opened.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError):
        return _reject(["invalid_image"], {})

    original_width, original_height = image.size
    if original_width < MIN_PIXEL_SIDE or original_height < MIN_PIXEL_SIDE:
        return _reject(
            ["too_small"],
            {"width": float(original_width), "height": float(original_height)},
        )

    aspect = original_width / max(original_height, 1)
    scale = min(1.0, ANALYSIS_MAX_SIDE / max(original_width, original_height))
    if scale < 1.0:
        image = image.resize(
            (max(1, round(original_width * scale)), max(1, round(original_height * scale))),
            Image.Resampling.BILINEAR,
        )
    width, height = image.size

    rgb_bytes = image.tobytes()
    gray = image.convert("L")
    gray_pixels = gray.tobytes()
    total = max(len(gray_pixels), 1)

    white = sum(1 for value in gray_pixels if value >= WHITE_THRESHOLD)
    ink = sum(1 for value in gray_pixels if value <= INK_THRESHOLD)

    x0, x1 = int(width * 0.2), max(int(width * 0.8), int(width * 0.2) + 1)
    y0, y1 = int(height * 0.2), max(int(height * 0.8), int(height * 0.2) + 1)
    central_total = 0
    central_ink = 0
    for y in range(y0, min(y1, height)):
        row = y * width
        for x in range(x0, min(x1, width)):
            central_total += 1
            if gray_pixels[row + x] <= INK_THRESHOLD:
                central_ink += 1

    spread_sum = 0
    colorful = 0
    for index in range(0, len(rgb_bytes) - 2, 3):
        r = rgb_bytes[index]
        g = rgb_bytes[index + 1]
        b = rgb_bytes[index + 2]
        spread = max(r, g, b) - min(r, g, b)
        spread_sum += spread
        if spread > COLORFUL_SPREAD:
            colorful += 1

    max_h_run = 0
    for y in range(height):
        run = 0
        row = y * width
        for x in range(width):
            if gray_pixels[row + x] <= INK_THRESHOLD:
                run += 1
                if run > max_h_run:
                    max_h_run = run
            else:
                run = 0
    max_v_run = 0
    for x in range(width):
        run = 0
        for y in range(height):
            if gray_pixels[y * width + x] <= INK_THRESHOLD:
                run += 1
                if run > max_v_run:
                    max_v_run = run
            else:
                run = 0

    edge_image = gray.filter(ImageFilter.FIND_EDGES)
    edge_pixels = edge_image.tobytes()
    edge_count = 0
    edge_total = 0
    for y in range(1, max(height - 1, 1)):
        row = y * width
        for x in range(1, max(width - 1, 1)):
            edge_total += 1
            if edge_pixels[row + x] >= EDGE_THRESHOLD:
                edge_count += 1

    metrics = {
        "width": float(original_width),
        "height": float(original_height),
        "aspect": aspect,
        "white_frac": white / total,
        "ink_frac": ink / total,
        "central_ink_frac": central_ink / max(central_total, 1),
        "central_ink_ratio": central_ink / max(ink, 1),
        "edge_frac": edge_count / max(edge_total, 1),
        "mean_color_spread": spread_sum / total,
        "colorful_frac": colorful / total,
        "max_horizontal_run_frac": max_h_run / max(width, 1),
        "max_vertical_run_frac": max_v_run / max(height, 1),
    }

    reasons: list[str] = []
    if aspect < 0.2 or aspect > 5.0:
        reasons.append("extreme_aspect_ratio")
    if metrics["ink_frac"] < 0.008:
        reasons.append("too_little_ink")
    if metrics["ink_frac"] > 0.65:
        reasons.append("too_dense")
    if metrics["white_frac"] < 0.35:
        reasons.append("not_white_background")
    if metrics["colorful_frac"] > 0.18 or metrics["mean_color_spread"] > 32:
        reasons.append("likely_photograph_or_color_figure")
    if metrics["edge_frac"] > 0.45:
        reasons.append("too_many_edges")
    if metrics["central_ink_ratio"] < 0.15 or metrics["central_ink_frac"] < 0.002:
        reasons.append("ink_concentrated_at_border")
    if metrics["edge_frac"] < 0.004:
        reasons.append("no_line_structure")
    if (
        metrics["max_horizontal_run_frac"] >= 0.55
        or metrics["max_vertical_run_frac"] >= 0.55
    ):
        reasons.append("dominant_axis_or_table_lines")

    white_score = min(1.0, metrics["white_frac"] / 0.75)
    ink_score = max(0.0, 1.0 - abs(metrics["ink_frac"] - 0.12) / 0.25)
    edge_score = max(0.0, 1.0 - metrics["edge_frac"] / 0.35)
    color_score = max(0.0, 1.0 - metrics["mean_color_spread"] / 30)
    central_score = min(1.0, metrics["central_ink_ratio"] / 0.5)
    score = (
        0.25 * white_score
        + 0.20 * ink_score
        + 0.15 * edge_score
        + 0.20 * color_score
        + 0.20 * central_score
    )

    if reasons:
        return _reject(reasons, metrics, score)
    if score < SCORE_THRESHOLD:
        return _reject(["low_heuristic_score"], metrics, score)
    return CandidateDecision(True, score, ["line_drawing_on_light_background"], metrics)
