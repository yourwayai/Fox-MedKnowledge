from __future__ import annotations

import io
import math
import random

from PIL import Image, ImageDraw

from app.services.chemistry.candidate_detector import classify_chemical_candidate


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _chemical_drawing() -> bytes:
    image = Image.new("RGB", (220, 170), "white")
    draw = ImageDraw.Draw(image)
    cx, cy, radius = 80, 80, 35
    points = [
        (cx + radius * math.cos(math.radians(60 * i)), cy + radius * math.sin(math.radians(60 * i)))
        for i in range(6)
    ]
    draw.line(points + [points[0]], fill="black", width=2)
    draw.line([points[0], (150, 45)], fill="black", width=2)
    draw.line([(150, 45), (185, 65)], fill="black", width=2)
    draw.line([points[2], (45, 145)], fill="black", width=2)
    draw.text((165, 35), "OH", fill="black")
    draw.text((15, 140), "N", fill="black")
    return _png(image)


def test_line_drawing_on_light_background_is_chemical_candidate():
    decision = classify_chemical_candidate(_chemical_drawing(), [0, 0, 220, 170])
    assert decision.is_candidate is True
    assert decision.score >= 0.5
    assert "line_drawing_on_light_background" in decision.reasons
    payload = decision.to_dict()
    assert payload["is_candidate"] is True
    assert 0 <= payload["score"] <= 1
    assert "ink_frac" in payload["metrics"]


def test_decorative_border_frame_is_not_candidate():
    image = Image.new("RGB", (120, 80), "white")
    ImageDraw.Draw(image).rectangle([10, 10, 110, 70], outline="black", width=3)
    decision = classify_chemical_candidate(_png(image), [0, 0, 120, 80])
    assert decision.is_candidate is False
    assert "ink_concentrated_at_border" in decision.reasons


def test_colorful_photo_and_solid_fill_are_rejected():
    gradient = Image.new("RGB", (200, 150))
    pixels = gradient.load()
    for y in range(150):
        for x in range(200):
            blue = int(128 + 100 * math.sin(x / 10))
            pixels[x, y] = (int(255 * x / 200), int(255 * y / 150), blue)
    photo = classify_chemical_candidate(_png(gradient), [0, 0, 200, 150])
    assert photo.is_candidate is False
    assert "likely_photograph_or_color_figure" in photo.reasons

    solid = classify_chemical_candidate(_png(Image.new("RGB", (200, 150), (80, 90, 100))), None)
    assert solid.is_candidate is False
    assert "too_dense" in solid.reasons

    random.seed(7)
    noise = Image.new("L", (200, 150))
    noise.putdata([random.randint(0, 255) for _ in range(200 * 150)])
    noisy = classify_chemical_candidate(_png(noise.convert("RGB")), None)
    assert noisy.is_candidate is False


def test_tiny_or_invalid_images_are_rejected():
    small = Image.new("RGB", (10, 10), "white")
    assert classify_chemical_candidate(_png(small), None).reasons == ["too_small"]
    assert classify_chemical_candidate(b"not an image").reasons == ["invalid_image"]
    assert "too_small" in classify_chemical_candidate(_chemical_drawing(), [0, 0, 4, 4]).reasons


def test_chart_axes_and_table_grid_lines_are_rejected():
    chart = Image.new("RGB", (360, 260), "white")
    draw = ImageDraw.Draw(chart)
    draw.line([(50, 30), (50, 210), (320, 210)], fill="black", width=2)
    for index, height in enumerate((70, 120, 45)):
        x0 = 75 + index * 45
        draw.rectangle([x0, 210 - height, x0 + 28, 210], outline="black", width=2)
    decision = classify_chemical_candidate(_png(chart), None)
    assert decision.is_candidate is False
    assert "dominant_axis_or_table_lines" in decision.reasons

    table = Image.new("RGB", (360, 220), "white")
    draw = ImageDraw.Draw(table)
    for row in range(5):
        draw.line([(30, 30 + row * 36), (330, 30 + row * 36)], fill="black", width=1)
    for column in range(6):
        draw.line([(30 + column * 60, 30), (30 + column * 60, 174)], fill="black", width=1)
    grid = classify_chemical_candidate(_png(table), None)
    assert grid.is_candidate is False
    assert "dominant_axis_or_table_lines" in grid.reasons


def test_square_bracket_annotated_structure_is_candidate():
    # Regression: Scheme crops with tall [ ] brackets were rejected by
    # dominant_axis_or_table_lines (curcumin p4:a1 boronate complex, p5:a0 enol form).
    image = Image.new("RGB", (360, 200), "white")
    draw = ImageDraw.Draw(image)
    # Left "[" bracket: tall vertical stroke + short serifs pointing right.
    draw.line([(20, 20), (20, 180)], fill="black", width=3)
    draw.line([(20, 20), (36, 20)], fill="black", width=3)
    draw.line([(20, 180), (36, 180)], fill="black", width=3)
    # Right "]" bracket: tall vertical stroke + short serifs pointing left.
    draw.line([(340, 20), (340, 180)], fill="black", width=3)
    draw.line([(340, 20), (324, 20)], fill="black", width=3)
    draw.line([(340, 180), (324, 180)], fill="black", width=3)
    # Inner "molecule": hexagon + bonds, short horizontal runs only.
    cx, cy, radius = 180, 100, 40
    points = [
        (cx + radius * math.cos(math.radians(60 * i)), cy + radius * math.sin(math.radians(60 * i)))
        for i in range(6)
    ]
    draw.line(points + [points[0]], fill="black", width=2)
    draw.line([points[0], (250, 45)], fill="black", width=2)
    draw.text((90, 85), "OH", fill="black")
    decision = classify_chemical_candidate(_png(image), [0, 0, 360, 200])
    assert decision.metrics["max_vertical_run_frac"] >= 0.55
    assert decision.metrics["bracket_vertical_lines"] == 1.0
    assert decision.is_candidate is True
    assert "dominant_axis_or_table_lines" not in decision.reasons


def test_non_bracket_long_vertical_lines_stay_rejected():
    # Same tall vertical strokes, but serifs only on one end (chart axis-like).
    axis = Image.new("RGB", (360, 200), "white")
    draw = ImageDraw.Draw(axis)
    draw.line([(20, 20), (20, 180)], fill="black", width=3)
    draw.line([(20, 180), (320, 180)], fill="black", width=3)
    for y in (60, 100, 140):
        draw.line([(20, y), (34, y)], fill="black", width=2)
    draw.line([(60, 160), (100, 80), (140, 130), (180, 60)], fill="black", width=2)
    decision = classify_chemical_candidate(_png(axis), [0, 0, 360, 200])
    assert decision.metrics["bracket_vertical_lines"] == 0.0
    assert decision.is_candidate is False
    assert "dominant_axis_or_table_lines" in decision.reasons

    # A bracket-like stroke plus a long horizontal table rule is still rejected.
    table = Image.new("RGB", (360, 200), "white")
    draw = ImageDraw.Draw(table)
    draw.line([(20, 20), (20, 180)], fill="black", width=3)
    draw.line([(20, 20), (36, 20)], fill="black", width=3)
    draw.line([(20, 180), (36, 180)], fill="black", width=3)
    draw.line([(20, 100), (340, 100)], fill="black", width=2)
    draw.line([(180, 40), (240, 90)], fill="black", width=2)
    grid = classify_chemical_candidate(_png(table), [0, 0, 360, 200])
    assert grid.metrics["bracket_vertical_lines"] == 0.0
    assert grid.is_candidate is False
    assert "dominant_axis_or_table_lines" in grid.reasons
