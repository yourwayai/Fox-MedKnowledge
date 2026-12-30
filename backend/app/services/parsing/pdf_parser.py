"""PDF parsing with a permissive-license stack: pdfplumber (MIT) + pypdfium2 (BSD-3/Apache-2.0).

PyMuPDF (AGPL-3.0) is intentionally not bundled; see ADR-0003.
Coordinates follow ADR-0002: PDF points, top-left origin, ``[x0, y0, x1, y1]``,
in the final displayed orientation (pdfplumber accounts for page ``/Rotate``).
"""

from __future__ import annotations

import io
import re
import time
from dataclasses import dataclass, field
from typing import Any

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect
from PIL import Image

from app.services.parsing.errors import PdfParseError

PARSER_VERSION = f"pdfplumber-{pdfplumber.__version__}"
RENDER_MAX_DIMENSION = 2400
MIN_ASSET_SIZE_PT = 8.0
CAPTION_PATTERN = re.compile(
    r"^\s*(fig(?:ure)?\.?|scheme|chart|diagram|table|图|表|结构)\s*[\dA-Za-z一二三四五六七八九十]*\s*[.:：、\-]?",
    re.IGNORECASE,
)
MAX_CAPTION_CHARS = 300


@dataclass
class ParsedBlock:
    block_index: int
    block_type: str
    text_content: str
    bbox: list[float] | None
    section_path: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedAsset:
    asset_type: str
    bbox: list[float] | None
    caption: str | None
    image_png: bytes
    source_block_id: str | None = None


@dataclass
class ParsedPage:
    page_number: int
    width: float
    height: float
    text: str
    blocks: list[ParsedBlock]
    assets: list[ParsedAsset]
    preview_png: bytes
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedPdf:
    title: str | None
    page_count: int
    language: str
    pages: list[ParsedPage]
    metadata: dict[str, str] = field(default_factory=dict)
    parser_version: str = PARSER_VERSION


def _pil_to_png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _render_dpi(width: float, height: float, preferred_dpi: int) -> int:
    longest = max(width, height, 1.0)
    capped = 72.0 * RENDER_MAX_DIMENSION / longest
    return max(24, int(min(preferred_dpi, capped)))


def _clamp_bbox(
    x0: Any,
    top: Any,
    x1: Any,
    bottom: Any,
    width: float,
    height: float,
) -> list[float] | None:
    try:
        raw = [float(x0), float(top), float(x1), float(bottom)]
    except (TypeError, ValueError):
        return None
    if any(value != value for value in raw):  # NaN
        return None
    left = max(0.0, min(raw[0], width))
    upper = max(0.0, min(raw[1], height))
    right = max(0.0, min(raw[2], width))
    lower = max(0.0, min(raw[3], height))
    if right <= left or lower <= upper:
        return None
    return [round(left, 2), round(upper, 2), round(right, 2), round(lower, 2)]


def detect_language(text: str) -> str:
    cjk = sum(1 for ch in text if "\u3400" <= ch <= "\u9fff")
    latin = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    if cjk and latin:
        return "mixed"
    if cjk:
        return "zh"
    if latin:
        return "en"
    return "unknown"


def _extract_blocks(page: Any, width: float, height: float) -> list[ParsedBlock]:
    raw_lines = page.extract_text_lines(return_chars=False) or []
    lines: list[dict[str, Any]] = []
    for line in raw_lines:
        text = (line.get("text") or "").strip()
        if not text:
            continue
        bbox = _clamp_bbox(
            line.get("x0"), line.get("top"), line.get("x1"), line.get("bottom"), width, height
        )
        if bbox is None:
            continue
        lines.append({"text": text, "bbox": bbox})

    lines.sort(key=lambda item: (round(item["bbox"][1], 1), item["bbox"][0]))

    grouped: list[dict[str, Any]] = []
    for line in lines:
        bbox = line["bbox"]
        line_width = bbox[2] - bbox[0]
        line_height = max(bbox[3] - bbox[1], 1.0)
        horizontal = line_width >= line_height

        if grouped:
            current = grouped[-1]
            current_bbox = current["bbox"]
            gap = bbox[1] - current_bbox[3]
            same_left = abs(bbox[0] - current_bbox[0]) <= max(4.0, 0.15 * line_height)
            if (
                horizontal
                and current["horizontal"]
                and same_left
                and -2.0 <= gap <= 0.9 * line_height
            ):
                current["text"] = f"{current['text']}\n{line['text']}"
                current["bbox"] = [
                    min(current_bbox[0], bbox[0]),
                    min(current_bbox[1], bbox[1]),
                    max(current_bbox[2], bbox[2]),
                    max(current_bbox[3], bbox[3]),
                ]
                continue

        grouped.append({"text": line["text"], "bbox": list(bbox), "horizontal": horizontal})

    blocks: list[ParsedBlock] = []
    for index, item in enumerate(grouped):
        blocks.append(
            ParsedBlock(
                block_index=index,
                block_type="paragraph",
                text_content=item["text"],
                bbox=[round(value, 2) for value in item["bbox"]],
                section_path=[],
                metadata={},
            )
        )
    return blocks


def _bbox_overlap_ratio(first: list[float], second: list[float]) -> float:
    x0 = max(first[0], second[0])
    y0 = max(first[1], second[1])
    x1 = min(first[2], second[2])
    y1 = min(first[3], second[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    intersection = (x1 - x0) * (y1 - y0)
    smaller = min(
        (first[2] - first[0]) * (first[3] - first[1]),
        (second[2] - second[0]) * (second[3] - second[1]),
    )
    return intersection / smaller if smaller > 0 else 0.0


def _find_caption(bbox: list[float], blocks: list[ParsedBlock]) -> str | None:
    """Attach a nearby figure/scheme/table caption block when present."""
    best: tuple[float, str] | None = None
    asset_height = max(bbox[3] - bbox[1], 1.0)
    for block in blocks:
        if not block.bbox:
            continue
        text = (block.text_content or "").strip()
        if not text or not CAPTION_PATTERN.match(text):
            continue
        other = block.bbox
        horizontal_overlap = min(bbox[2], other[2]) - max(bbox[0], other[0])
        if horizontal_overlap <= 0:
            continue
        if other[1] >= bbox[3] - 2.0:
            gap = other[1] - bbox[3]
            limit = max(36.0, asset_height * 0.5)
        elif other[3] <= bbox[1] + 2.0:
            gap = bbox[1] - other[3]
            limit = max(24.0, asset_height * 0.35)
        else:
            continue
        if gap > limit:
            continue
        if best is None or gap < best[0]:
            best = (gap, text)
    if best is None:
        return None
    caption = " ".join(best[1].split())
    return caption[:MAX_CAPTION_CHARS] or None


def _extract_assets(
    page: Any,
    width: float,
    height: float,
    dpi: int,
    blocks: list[ParsedBlock] | None = None,
) -> list[ParsedAsset]:
    assets: list[ParsedAsset] = []
    for image in getattr(page, "images", None) or []:
        bbox = _clamp_bbox(
            image.get("x0"), image.get("top"), image.get("x1"), image.get("bottom"), width, height
        )
        if bbox is None:
            continue
        if (bbox[2] - bbox[0]) < MIN_ASSET_SIZE_PT or (bbox[3] - bbox[1]) < MIN_ASSET_SIZE_PT:
            continue
        # pdfplumber can report the same embedded image region more than once.
        if any(
            existing.bbox is not None and _bbox_overlap_ratio(existing.bbox, bbox) > 0.9
            for existing in assets
        ):
            continue
        try:
            cropped = (
                page.crop((bbox[0], bbox[1], bbox[2], bbox[3]))
                .to_image(resolution=dpi)
                .original
            )
            png = _pil_to_png(cropped)
        except Exception:  # noqa: BLE001 - a single bad image must not fail the document
            continue
        assets.append(
            ParsedAsset(
                asset_type="image",
                bbox=bbox,
                caption=_find_caption(bbox, blocks or []),
                image_png=png,
            )
        )
    return assets


def _render_preview(page: Any, dpi: int) -> bytes:
    try:
        image = page.to_image(resolution=dpi).original
        return _pil_to_png(image)
    except Exception as exc:  # noqa: BLE001
        raise PdfParseError("render_failed", "Failed to render PDF page previews.") from exc


def _parse_page(page: Any, page_number: int, preferred_dpi: int) -> ParsedPage:
    width = float(page.width)
    height = float(page.height)
    if width <= 0 or height <= 0:
        raise PdfParseError("invalid_pdf", "The PDF contains an invalid page size.")
    dpi = _render_dpi(width, height, preferred_dpi)
    try:
        text = page.extract_text() or ""
        blocks = _extract_blocks(page, width, height)
        assets = _extract_assets(page, width, height, dpi, blocks)
        preview_png = _render_preview(page, dpi)
    except PdfParseError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PdfParseError("invalid_pdf", "The PDF is corrupted or cannot be read.") from exc
    return ParsedPage(
        page_number=page_number,
        width=round(width, 2),
        height=round(height, 2),
        text=text,
        blocks=blocks,
        assets=assets,
        preview_png=preview_png,
        metadata={"parser": PARSER_VERSION, "rotation": int(getattr(page, "rotation", 0) or 0)},
    )


def parse_pdf_bytes(
    data: bytes,
    *,
    max_pages: int,
    timeout_seconds: int = 120,
    render_dpi: int = 108,
) -> ParsedPdf:
    if not data or not data.startswith(b"%PDF-"):
        raise PdfParseError("invalid_pdf", "The file is not a readable PDF.")

    deadline = time.monotonic() + timeout_seconds
    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except PDFPasswordIncorrect as exc:
        raise PdfParseError(
            "pdf_encrypted", "Encrypted or password-protected PDFs are not supported."
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise PdfParseError("invalid_pdf", "The file is not a readable PDF.") from exc

    try:
        page_count = len(pdf.pages)
        if page_count == 0:
            raise PdfParseError("invalid_pdf", "The PDF has no pages.")
        if page_count > max_pages:
            raise PdfParseError(
                "page_limit_exceeded",
                f"PDF exceeds the maximum allowed page count ({max_pages}).",
            )

        metadata = {
            str(key): str(value) for key, value in (pdf.metadata or {}).items() if value is not None
        }
        title = (metadata.get("Title") or "").strip() or None

        pages: list[ParsedPage] = []
        for index, page in enumerate(pdf.pages, start=1):
            if time.monotonic() > deadline:
                raise PdfParseError("timeout", "PDF parsing timed out.")
            pages.append(_parse_page(page, index, render_dpi))

        if time.monotonic() > deadline:
            raise PdfParseError("timeout", "PDF parsing timed out.")

        combined_text = "\n".join(page.text for page in pages)[:20000]
        return ParsedPdf(
            title=title,
            page_count=page_count,
            language=detect_language(combined_text),
            pages=pages,
            metadata=metadata,
        )
    finally:
        pdf.close()
