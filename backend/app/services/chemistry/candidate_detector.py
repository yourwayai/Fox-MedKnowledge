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
BRACKET_ANALYSIS_MAX_SIDE = 480
WHITE_THRESHOLD = 235
INK_THRESHOLD = 180
EDGE_THRESHOLD = 60
COLORFUL_SPREAD = 45
SCORE_THRESHOLD = 0.5
LONG_RUN_FRAC = 0.55
BRACKET_MIN_SERIF_PX = 3
BRACKET_MAX_SERIF_FRAC = 0.25
BRACKET_MAX_OPPOSITE_PX = 2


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


def _serif_extent(
    gray_pixels: bytes, width: int, height: int, x: int, y: int, direction: int
) -> int:
    """Length of a horizontal ink tick leaving a vertical stroke end (1px gap allowed)."""
    max_extent = max(BRACKET_MIN_SERIF_PX, int(width * BRACKET_MAX_SERIF_FRAC))
    best = 0
    for dy in (-2, -1, 0, 1, 2):
        row_y = y + dy
        if row_y < 0 or row_y >= height:
            continue
        row = row_y * width
        cursor = x + direction
        step = 0
        gap = 0
        while 0 <= cursor < width and step < max_extent:
            if gray_pixels[row + cursor] <= INK_THRESHOLD:
                step += 1
                gap = 0
            else:
                gap += 1
                if gap > 1:
                    break
            cursor += direction
        best = max(best, step)
    return best


def _vertical_lines_are_brackets(gray_pixels: bytes, width: int, height: int) -> bool:
    """True when every long vertical stroke is a square-bracket stroke.

    A bracket stroke is a vertical run spanning >= 55% of the crop height with
    short horizontal serifs at both ends pointing the same way (``[`` or
    ``]``). Chemical Scheme annotations (e.g. boronate complexes, site brackets)
    produce such strokes; table rules and chart axes do not, so the global
    ``dominant_axis_or_table_lines`` rule stays intact for everything else.
    """
    if width <= 0 or height <= 0:
        return False
    runs: list[tuple[int, int, int]] = []
    for x in range(width):
        y = 0
        while y < height:
            if gray_pixels[y * width + x] <= INK_THRESHOLD:
                y0 = y
                while y < height and gray_pixels[y * width + x] <= INK_THRESHOLD:
                    y += 1
                if (y - y0) / height >= LONG_RUN_FRAC:
                    runs.append((x, y0, y - 1))
            else:
                y += 1
    if not runs:
        return False
    # Group adjacent columns that belong to the same (2-3 px wide) stroke.
    strokes: list[list[tuple[int, int, int]]] = []
    for run in sorted(runs):
        for stroke in strokes:
            last_x, last_y0, last_y1 = stroke[-1]
            if run[0] - last_x <= 2 and run[1] <= last_y1 + 3 and run[2] >= last_y0 - 3:
                stroke.append(run)
                break
        else:
            strokes.append([run])
    max_serif = max(BRACKET_MIN_SERIF_PX, int(width * BRACKET_MAX_SERIF_FRAC))
    for stroke in strokes:
        xs = [item[0] for item in stroke]
        xm = (min(xs) + max(xs)) // 2
        y0 = min(item[1] for item in stroke)
        y1 = max(item[2] for item in stroke)
        top_left = _serif_extent(gray_pixels, width, height, xm, y0, -1)
        top_right = _serif_extent(gray_pixels, width, height, xm, y0, 1)
        bot_left = _serif_extent(gray_pixels, width, height, xm, y1, -1)
        bot_right = _serif_extent(gray_pixels, width, height, xm, y1, 1)
        top_dir = 1 if top_right > top_left else -1
        bot_dir = 1 if bot_right > bot_left else -1
        if top_dir != bot_dir:
            return False
        top_main, top_opp = (top_right, top_left) if top_dir == 1 else (top_left, top_right)
        bot_main, bot_opp = (bot_right, bot_left) if bot_dir == 1 else (bot_left, bot_right)
        for main, opposite in ((top_main, top_opp), (bot_main, bot_opp)):
            if main < BRACKET_MIN_SERIF_PX or main > max_serif:
                return False
            if opposite > BRACKET_MAX_OPPOSITE_PX:
                return False
    return True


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
    bracket_source = image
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

    bracket_vertical_lines = False
    if (
        metrics["max_vertical_run_frac"] >= LONG_RUN_FRAC
        and metrics["max_horizontal_run_frac"] < LONG_RUN_FRAC
    ):
        # Serif geometry is checked on a larger copy: at the 160 px analysis
        # size short bracket serifs of wide crops shrink to 1-2 px.
        bracket_gray = bracket_source.convert("L")
        bw, bh = bracket_gray.size
        bracket_scale = min(1.0, BRACKET_ANALYSIS_MAX_SIDE / max(bw, bh))
        if bracket_scale < 1.0:
            bracket_gray = bracket_gray.resize(
                (max(1, round(bw * bracket_scale)), max(1, round(bh * bracket_scale))),
                Image.Resampling.BILINEAR,
            )
        bracket_vertical_lines = _vertical_lines_are_brackets(
            bracket_gray.tobytes(), bracket_gray.size[0], bracket_gray.size[1]
        )
    metrics["bracket_vertical_lines"] = 1.0 if bracket_vertical_lines else 0.0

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
    if metrics["max_horizontal_run_frac"] >= LONG_RUN_FRAC or (
        metrics["max_vertical_run_frac"] >= LONG_RUN_FRAC and not bracket_vertical_lines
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
