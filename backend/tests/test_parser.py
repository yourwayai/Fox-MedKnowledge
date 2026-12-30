from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw

from app.services.parsing.errors import PdfParseError
from app.services.parsing.pdf_parser import (
    PARSER_VERSION,
    detect_language,
    parse_pdf_bytes,
)
from tests.pdf_factory import build_pdf

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _image_pdf_bytes() -> bytes:
    image = Image.new("RGB", (120, 80), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([10, 10, 110, 70], outline="black", width=3)
    buffer = io.BytesIO()
    image.save(buffer, format="PDF")
    return buffer.getvalue()


def test_parse_unrotated_pdf_extracts_text_blocks_and_preview():
    data = build_pdf(
        title="Sample Title",
        pages=[
            {"page_size": (300, 400), "text": "Hello Fox", "x": 50, "y": 300},
            {"page_size": (300, 400), "text": "Second page", "x": 40, "y": 320},
        ],
    )

    parsed = parse_pdf_bytes(data, max_pages=10)

    assert parsed.page_count == 2
    assert parsed.title == "Sample Title"
    assert parsed.language == "en"
    assert parsed.parser_version == PARSER_VERSION
    assert len(parsed.pages) == 2

    page = parsed.pages[0]
    assert page.page_number == 1
    assert (page.width, page.height) == (300.0, 400.0)
    assert "Hello Fox" in page.text
    assert page.metadata == {"parser": PARSER_VERSION, "rotation": 0, "layout": "single_column"}

    assert len(page.blocks) == 1
    block = page.blocks[0]
    assert block.block_index == 0
    assert block.block_type == "paragraph"
    assert block.text_content == "Hello Fox"
    assert block.bbox == pytest.approx([50.0, 90.48, 100.68, 102.48], abs=0.05)
    assert block.section_path == []

    assert page.preview_png.startswith(PNG_MAGIC)
    with Image.open(io.BytesIO(page.preview_png)) as preview:
        assert preview.size == (450, 600)

    assert parsed.pages[1].text.strip() == "Second page"
    assert parsed.pages[1].blocks[0].bbox[0] == pytest.approx(40.0, abs=0.05)


@pytest.mark.parametrize("rotate", [90, 270])
def test_parse_rotated_pages_use_displayed_dimensions_and_top_left_bbox(rotate):
    data = build_pdf(
        pages=[{"page_size": (300, 400), "rotate": rotate, "text": "Hello Fox", "x": 50, "y": 300}]
    )

    parsed = parse_pdf_bytes(data, max_pages=10)

    page = parsed.pages[0]
    # /Rotate 90/270 swaps the displayed page dimensions (ADR-0002).
    assert (page.width, page.height) == (400.0, 300.0)
    assert page.metadata["rotation"] == rotate
    assert page.blocks

    for block in page.blocks:
        assert block.bbox is not None
        x0, y0, x1, y1 = block.bbox
        assert 0 <= x0 < x1 <= 400
        assert 0 <= y0 < y1 <= 300

    with Image.open(io.BytesIO(page.preview_png)) as preview:
        assert preview.size == (600, 450)

    if rotate == 90:
        # Rotated text sits near the right edge of the displayed 400x300 page,
        # matching the top-left coordinate system rather than the unrotated box.
        first = page.blocks[0]
        assert first.bbox == pytest.approx([297.52, 50.0, 309.52, 77.34], abs=0.05)
        assert first.text_content == "Hello"
        assert page.blocks[1].text_content == "Fox"


def test_parse_groups_close_lines_into_paragraph_blocks():
    data = build_pdf(
        pages=[
            {
                "page_size": (300, 400),
                "lines": [
                    {"text": "Line one", "x": 50, "y": 300},
                    {"text": "Line two", "x": 50, "y": 284},
                    {"text": "Far away", "x": 50, "y": 200},
                ],
            }
        ]
    )

    parsed = parse_pdf_bytes(data, max_pages=10)

    blocks = parsed.pages[0].blocks
    assert [block.block_index for block in blocks] == [0, 1]
    assert blocks[0].text_content == "Line one\nLine two"
    assert blocks[0].bbox[1] < blocks[0].bbox[3]
    assert blocks[0].bbox[3] <= blocks[1].bbox[1] + 0.1
    assert blocks[1].text_content == "Far away"


def test_parse_enforces_page_limit():
    data = build_pdf(pages=[{"text": "Page 1"}, {"text": "Page 2"}])

    with pytest.raises(PdfParseError) as excinfo:
        parse_pdf_bytes(data, max_pages=1)

    assert excinfo.value.code == "page_limit_exceeded"
    assert "maximum allowed page count (1)" in excinfo.value.message


@pytest.mark.parametrize("bad", [b"", b"not a pdf", b"%PDF-1.4\nthis is broken"])
def test_parse_rejects_invalid_bytes(bad):
    with pytest.raises(PdfParseError) as excinfo:
        parse_pdf_bytes(bad, max_pages=10)
    assert excinfo.value.code == "invalid_pdf"


def test_parse_extracts_image_assets_as_png_crops():
    parsed = parse_pdf_bytes(_image_pdf_bytes(), max_pages=10)

    page = parsed.pages[0]
    assert (page.width, page.height) == (120.0, 80.0)
    assert len(page.assets) == 1
    asset = page.assets[0]
    assert asset.asset_type == "image"
    assert asset.bbox == pytest.approx([0.0, 0.0, 120.0, 80.0], abs=0.05)
    assert asset.image_png.startswith(PNG_MAGIC)
    with Image.open(io.BytesIO(asset.image_png)) as crop:
        assert crop.size == (180, 120)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hello world", "en"),
        ("药学与临床医学", "zh"),
        ("Pharmacology 药理学", "mixed"),
        ("12345 ...", "unknown"),
    ],
)
def test_detect_language(text, expected):
    assert detect_language(text) == expected


def test_find_caption_prefers_nearby_figure_or_scheme_blocks():
    from app.services.parsing.pdf_parser import ParsedBlock, _bbox_overlap_ratio, _find_caption

    image_bbox = [40.0, 60.0, 260.0, 200.0]
    caption_block = ParsedBlock(
        block_index=0,
        block_type="paragraph",
        text_content="Figure 1. Synthesis of aspirin.",
        bbox=[40.0, 206.0, 260.0, 220.0],
    )
    far_block = ParsedBlock(
        block_index=1,
        block_type="paragraph",
        text_content="Scheme 2. Too far away.",
        bbox=[40.0, 320.0, 260.0, 334.0],
    )
    unrelated = ParsedBlock(
        block_index=2,
        block_type="paragraph",
        text_content="Body text without a caption prefix.",
        bbox=[40.0, 204.0, 260.0, 216.0],
    )
    assert _find_caption(image_bbox, [far_block, unrelated, caption_block]) == (
        "Figure 1. Synthesis of aspirin."
    )
    above = ParsedBlock(
        block_index=3,
        block_type="paragraph",
        text_content="表 2 化合物活性数据",
        bbox=[40.0, 40.0, 260.0, 54.0],
    )
    assert _find_caption(image_bbox, [above]) == "表 2 化合物活性数据"
    assert _find_caption(image_bbox, [unrelated, far_block]) is None

    assert _bbox_overlap_ratio([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert _bbox_overlap_ratio([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0


def test_build_pdf_with_embedded_jpeg_extracts_image_caption_and_text():
    import io

    from PIL import Image, ImageDraw

    from tests.pdf_factory import build_pdf

    image = Image.new("RGB", (220, 150), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([10, 10, 210, 140], outline="black", width=2)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    pdf_bytes = build_pdf(
        title="Figure Paper",
        pages=[
            {
                "page_size": (300, 400),
                "lines": [
                    {
                        "text": "Aspirin is a common example.",
                        "x": 40,
                        "y": 360,
                        "font_size": 12,
                    },
                    {
                        "text": "Figure 1. Synthetic figure caption.",
                        "x": 40,
                        "y": 92,
                        "font_size": 10,
                    },
                ],
                "image": buffer.getvalue(),
                "image_rect": [40, 130, 220, 150],
            }
        ],
    )
    parsed = parse_pdf_bytes(pdf_bytes, max_pages=10)
    page = parsed.pages[0]
    assert len(page.blocks) == 2
    assert len(page.assets) == 1
    asset = page.assets[0]
    assert asset.bbox == pytest.approx([40.0, 120.0, 260.0, 270.0], abs=0.6)
    assert asset.caption == "Figure 1. Synthetic figure caption."
    assert asset.image_png.startswith(b"\x89PNG\r\n\x1a\n")


def test_parse_maps_password_protected_pdf_to_encrypted_error(monkeypatch):
    from pdfminer.pdfdocument import PDFPasswordIncorrect

    from app.services.parsing import pdf_parser

    def fake_open(*_args, **_kwargs):
        raise PDFPasswordIncorrect("password required")

    monkeypatch.setattr(pdf_parser.pdfplumber, "open", fake_open)
    with pytest.raises(PdfParseError) as excinfo:
        parse_pdf_bytes(b"%PDF-1.7\nencrypted", max_pages=10)
    assert excinfo.value.code == "pdf_encrypted"
    assert "password" in excinfo.value.message.lower()
    assert "traceback" not in excinfo.value.message.lower()


def test_parse_orders_two_column_blocks_column_major_with_spanning_title():
    left_lines = [
        "Left column first line has words for testing.",
        "Left column second line has words for testing.",
        "Left column third line has words for testing.",
        "Left column fourth line has words for testing.",
        "Left column fifth line has words for testing.",
    ]
    right_lines = [
        "Right column first line has words for testing.",
        "Right column second line has words for testing.",
        "Right column third line has words for testing.",
        "Right column fourth line has words for testing.",
        "Right column fifth line has words for testing.",
    ]
    lines = [
        {
            "text": "A spanning full width title across both columns for detection",
            "x": 20,
            "y": 370,
            "font_size": 11,
        }
    ]
    for index, text in enumerate(left_lines):
        lines.append({"text": text, "x": 20, "y": 330 - index * 22, "font_size": 8})
    for index, text in enumerate(right_lines):
        lines.append({"text": text, "x": 280, "y": 330 - index * 22, "font_size": 8})
    data = build_pdf(pages=[{"page_size": (520, 400), "lines": lines}])
    parsed = parse_pdf_bytes(data, max_pages=10)
    page = parsed.pages[0]
    assert page.metadata["layout"] == "two_column"
    assert page.metadata["column_gutter"] is not None
    texts = [block.text_content for block in page.blocks]
    assert texts[0].startswith("A spanning full width title")
    left_index = next(i for i, text in enumerate(texts) if "Left column first line" in text)
    right_index = next(i for i, text in enumerate(texts) if "Right column first line" in text)
    left_last = next(i for i, text in enumerate(texts) if "Left column fifth line" in text)
    assert left_index < left_last < right_index


def test_parse_extracts_vector_structure_cluster_and_ignores_long_rules():
    # Hexagon + two bonds drawn as separate vector paths (PDF bottom-left coords)
    # with chemistry labels nearby, plus long table rules that must be ignored.
    vector_ops = "\n".join(
        [
            "0 0 0 RG 1.5 w",
            "60 220 m 100 245 l S",
            "100 245 m 140 220 l S",
            "140 220 m 140 170 l S",
            "140 170 m 100 145 l S",
            "100 145 m 60 170 l S",
            "60 170 m 60 220 l S",
            "140 220 m 175 240 l S",
            "100 145 m 70 120 l S",
            "10 300 m 290 300 l S",
            "10 280 m 290 280 l S",
            "10 300 m 10 280 l S",
            "290 300 m 290 280 l S",
        ]
    )
    lines = [
        {"text": "OH", "x": 170, "y": 232, "font_size": 9},
        {"text": "CH3", "x": 52, "y": 108, "font_size": 9},
        {"text": "A figure caption near the vector drawing.", "x": 50, "y": 60, "font_size": 9},
    ]
    data = build_pdf(
        pages=[
            {
                "page_size": (300, 400),
                "lines": lines,
                "extra_content": vector_ops,
            }
        ]
    )
    parsed = parse_pdf_bytes(data, max_pages=10)
    page = parsed.pages[0]
    vector_assets = [asset for asset in page.assets if asset.bbox and asset.bbox[1] < 330]
    assert vector_assets, "expected at least one vector structure crop"
    crop = max(
        vector_assets,
        key=lambda asset: (asset.bbox[2] - asset.bbox[0]) * (asset.bbox[3] - asset.bbox[1]),
    )
    assert crop.bbox[0] <= 60.0 and crop.bbox[2] >= 140.0
    assert crop.bbox[1] <= 155.0 and crop.bbox[3] >= 280.0
    # Long table rules (top of page) are not clustered into a vector asset.
    assert all(asset.bbox[3] > 280.0 or asset.bbox[1] < 270.0 for asset in vector_assets)
    assert crop.image_png.startswith(PNG_MAGIC)
