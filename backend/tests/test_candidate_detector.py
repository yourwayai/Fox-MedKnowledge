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
