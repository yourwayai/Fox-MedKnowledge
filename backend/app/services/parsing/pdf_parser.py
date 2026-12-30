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
VECTOR_MIN_OBJECTS = 6
VECTOR_CLUSTER_PAD = 10.0
VECTOR_LABEL_PAD = 16.0
VECTOR_MIN_WIDTH = 24.0
VECTOR_MIN_HEIGHT = 20.0
VECTOR_ASSET_DPI = 216
MAX_VECTOR_CLUSTERS_PER_PAGE = 12
ELEMENT_PATTERN = (
    "Cl|Br|Si|Na|Li|Mg|Ca|Zn|Fe|Cu|Mn|Al|Ag|Au|Pt|Hg|Pb|H|B|C|N|O|F|P|S|I|K|R\\d?|X|Y|Z"
)
ATOM_LABEL_PATTERN = re.compile(rf"^(?:(?:{ELEMENT_PATTERN})\d*){{1,4}}[+-]?$")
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
    source: str = "raster"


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


COLUMN_BAND_HEIGHT = 12.0
COLUMN_MIN_GAP = 6.0


def _detect_column_gutter(
    words: list[dict[str, Any]], width: float, height: float
) -> float | None:
    """Detect a persistent two-column gutter from word boxes (returns x or None).

    A true gutter has multiple horizontal bands with words on both sides, no
    word crossing the gutter, and a clear whitespace gap (>= COLUMN_MIN_GAP).
    Full-width titles/captions/tables are tolerated as crossing bands.
    """
    total = len(words)
    if total < 60 or width <= 0 or height <= 0:
        return None
    # Pages with sparse text (e.g. a figure plus a few two-column lines) need a
    # slightly looser band threshold; dense text pages use stricter thresholds
    # to avoid false positives on single-column pages with tables/figures.
    sparse = total < 200
    min_clean = 2 if sparse else 4
    min_ratio = 0.6 if sparse else 0.45
    # Dense pages use a looser span: columns are not always line-aligned (e.g.
    # Nature Communications Methods pages), so clean bands can be sparse even
    # though the gutter is unambiguous.
    min_span = 0.04 if sparse else 0.07
    band_count = max(1, int(height / COLUMN_BAND_HEIGHT) + 1)
    best: tuple[float, float] | None = None
    # A real two-column gutter sits near the horizontal centre; searching only
    # the central band keeps table column gaps on the page edge from matching.
    start_x = int(0.40 * width)
    end_x = int(0.60 * width)
    for gutter in range(start_x, end_x + 1, 4):
        left = [w for w in words if w["x1"] <= gutter + 1.5]
        right = [w for w in words if w["x0"] >= gutter - 1.5]
        if len(left) < max(10, 0.12 * total) or len(right) < max(10, 0.12 * total):
            continue
        crossing = [
            w for w in words if w["x0"] < gutter - 1.5 and w["x1"] > gutter + 1.5
        ]
        if len(crossing) > 0.30 * total:
            continue
        left_bands: list[list[dict[str, Any]]] = [[] for _ in range(band_count)]
        right_bands: list[list[dict[str, Any]]] = [[] for _ in range(band_count)]
        cross_bands = [0] * band_count
        for word in words:
            band = int(((word["top"] + word["bottom"]) / 2.0) / COLUMN_BAND_HEIGHT)
            if band < 0 or band >= band_count:
                continue
            if word["x1"] <= gutter + 1.5:
                left_bands[band].append(word)
            elif word["x0"] >= gutter - 1.5:
                right_bands[band].append(word)
            else:
                cross_bands[band] += 1
        both_sides = 0
        clean = 0
        for band in range(band_count):
            if len(left_bands[band]) >= 2 and len(right_bands[band]) >= 2:
                both_sides += 1
                if cross_bands[band] == 0:
                    gap = min(w["x0"] for w in right_bands[band]) - max(
                        w["x1"] for w in left_bands[band]
                    )
                    if gap >= COLUMN_MIN_GAP:
                        clean += 1
        if both_sides < min_clean or clean < min_clean:
            continue
        if clean / both_sides < min_ratio:
            continue
        if clean * COLUMN_BAND_HEIGHT < min_span * height:
            continue
        score = (
            clean
            + 0.2 * min(len(left), len(right)) / max(len(left), len(right))
            - abs(gutter - width / 2.0) / max(width, 1.0)
        )
        if best is None or score > best[0]:
            best = (score, float(gutter))
    return best[1] if best else None


def _join_words(words: list[dict[str, Any]]) -> str:
    if not words:
        return ""
    parts = [words[0]["text"]]
    previous = words[0]
    for word in words[1:]:
        gap = word["x0"] - previous["x1"]
        last_char = previous["text"][-1:] if previous["text"] else ""
        first_char = word["text"][:1] if word["text"] else ""
        cjk_pair = bool(
            re.match(r"[\u3400-\u9fff]", last_char) or re.match(r"[\u3400-\u9fff]", first_char)
        )
        separator = "" if cjk_pair and gap < 1.5 else " "
        parts.append(f"{separator}{word['text']}")
        previous = word
    return "".join(parts).strip()


def _line_bbox(words: list[dict[str, Any]], width: float, height: float) -> list[float] | None:
    return _clamp_bbox(
        min(w["x0"] for w in words),
        min(w["top"] for w in words),
        max(w["x1"] for w in words),
        max(w["bottom"] for w in words),
        width,
        height,
    )


def _extract_column_lines(
    words: list[dict[str, Any]],
    gutter: float,
    width: float,
    height: float,
    spanning_regions: list[list[float]] | None = None,
) -> list[dict[str, Any]]:
    """Group words into visual lines, splitting lines at the gutter, then order
    column-major within horizontal bands separated by spanning (full-width) lines."""
    ordered_words = sorted(
        words,
        key=lambda w: ((w["top"] + w["bottom"]) / 2.0, w["x0"]),
    )
    visual_lines: list[dict[str, Any]] = []
    for word in ordered_words:
        center = (word["top"] + word["bottom"]) / 2.0
        word_height = max(word["bottom"] - word["top"], 1.0)
        placed = False
        for line in reversed(visual_lines[-4:]):
            if abs(center - line["center"]) <= max(2.0, 0.45 * min(word_height, line["height"])):
                line["words"].append(word)
                line["center"] = (line["center"] * line["count"] + center) / (line["count"] + 1)
                line["height"] = max(line["height"], word_height)
                line["count"] += 1
                placed = True
                break
        if not placed:
            visual_lines.append(
                {
                    "words": [word],
                    "center": center,
                    "height": word_height,
                    "count": 1,
                }
            )

    items: list[dict[str, Any]] = []
    for visual in visual_lines:
        line_words = sorted(visual["words"], key=lambda w: w["x0"])
        # Running headers/footers live in the top/bottom margins; keep them as
        # spanning lines so left/right header halves stay at the page edges.
        if visual["center"] < 0.08 * height or visual["center"] > 0.92 * height:
            bbox = _line_bbox(line_words, width, height)
            if bbox is not None:
                items.append({"text": _join_words(line_words), "bbox": bbox, "side": "S"})
            continue
        left = [w for w in line_words if w["x1"] <= gutter + 1.5]
        right = [w for w in line_words if w["x0"] >= gutter - 1.5]
        middle = [w for w in line_words if w not in left and w not in right]
        gap = None
        if left and right:
            gap = min(w["x0"] for w in right) - max(w["x1"] for w in left)
        is_spanning = bool(middle) or (bool(left) and bool(right) and (gap or 0.0) < COLUMN_MIN_GAP)
        if is_spanning:
            bbox = _line_bbox(line_words, width, height)
            if bbox is not None:
                items.append({"text": _join_words(line_words), "bbox": bbox, "side": "S"})
            continue
        for side, side_words in (("L", left), ("R", right)):
            if not side_words:
                continue
            bbox = _line_bbox(side_words, width, height)
            if bbox is not None:
                items.append({"text": _join_words(side_words), "bbox": bbox, "side": side})

    # Large raster figures spanning both columns act as horizontal separators:
    # columns above/below them stay in separate bands (e.g. captions below a
    # full-width figure come after both columns instead of inside the left one).
    for region in spanning_regions or []:
        top, bottom = region[1], region[3]
        items.append({"text": "", "bbox": [0.0, top, width, top], "side": "S"})
        items.append({"text": "", "bbox": [0.0, bottom, width, bottom], "side": "S"})

    ordered: list[dict[str, Any]] = []
    pending_left: list[dict[str, Any]] = []
    pending_right: list[dict[str, Any]] = []

    def flush() -> None:
        nonlocal pending_left, pending_right
        ordered.extend(sorted(pending_left, key=lambda item: (item["bbox"][1], item["bbox"][0])))
        ordered.extend(sorted(pending_right, key=lambda item: (item["bbox"][1], item["bbox"][0])))
        pending_left = []
        pending_right = []

    for item in sorted(items, key=lambda entry: (entry["bbox"][1], entry["bbox"][0])):
        if item["side"] == "S":
            flush()
            ordered.append(item)
        elif item["side"] == "L":
            pending_left.append(item)
        else:
            pending_right.append(item)
    flush()
    return [item for item in ordered if item.get("text")]


def _group_lines_to_blocks(lines: list[dict[str, Any]]) -> list[ParsedBlock]:
    grouped: list[dict[str, Any]] = []
    for line in lines:
        bbox = line["bbox"]
        line_width = bbox[2] - bbox[0]
        line_height = max(bbox[3] - bbox[1], 1.0)
        horizontal = line_width >= line_height
        side = line.get("side", "S")
        if grouped:
            current = grouped[-1]
            current_bbox = current["bbox"]
            gap = bbox[1] - current_bbox[3]
            same_left = abs(bbox[0] - current_bbox[0]) <= max(4.0, 0.15 * line_height)
            if (
                side == current.get("side", "S")
                and horizontal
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
        grouped.append(
            {
                "text": line["text"],
                "bbox": list(bbox),
                "horizontal": horizontal,
                "side": side,
            }
        )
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


def _extract_blocks(
    page: Any,
    width: float,
    height: float,
    layout_meta: dict[str, Any] | None = None,
) -> list[ParsedBlock]:
    # Word-level gutter detection enables column-aware reading order on
    # two-column pages; single-column pages keep the existing line extraction.
    words = page.extract_words() or []
    gutter = _detect_column_gutter(words, width, height)
    if gutter is not None:
        spanning_regions: list[list[float]] = []
        for image in getattr(page, "images", None) or []:
            image_bbox = _clamp_bbox(
                image.get("x0"),
                image.get("top"),
                image.get("x1"),
                image.get("bottom"),
                width,
                height,
            )
            if image_bbox is None:
                continue
            if (
                image_bbox[2] - image_bbox[0] >= 0.45 * width
                and image_bbox[3] - image_bbox[1] >= 30.0
            ):
                spanning_regions.append(image_bbox)
        lines = _extract_column_lines(
            words, gutter, width, height, spanning_regions=spanning_regions
        )
        if layout_meta is not None:
            layout_meta["layout"] = "two_column"
            layout_meta["column_gutter"] = round(gutter, 1)
        return _group_lines_to_blocks(lines)

    raw_lines = page.extract_text_lines(return_chars=False) or []
    lines = []
    for line in raw_lines:
        text = (line.get("text") or "").strip()
        if not text:
            continue
        bbox = _clamp_bbox(
            line.get("x0"), line.get("top"), line.get("x1"), line.get("bottom"), width, height
        )
        if bbox is None:
            continue
        lines.append({"text": text, "bbox": bbox, "side": "S"})

    lines.sort(key=lambda item: (round(item["bbox"][1], 1), item["bbox"][0]))
    if layout_meta is not None:
        layout_meta["layout"] = "single_column"
    return _group_lines_to_blocks(lines)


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


def _clamp_vector_bbox(
    x0: Any,
    top: Any,
    x1: Any,
    bottom: Any,
    width: float,
    height: float,
) -> list[float] | None:
    """Like _clamp_bbox, but keeps zero-width/height line segments (expanded to 0.5pt)."""
    try:
        raw = [float(x0), float(top), float(x1), float(bottom)]
    except (TypeError, ValueError):
        return None
    if any(value != value for value in raw):
        return None
    left, right = sorted((max(0.0, min(raw[0], width)), max(0.0, min(raw[2], width))))
    upper, lower = sorted((max(0.0, min(raw[1], height)), max(0.0, min(raw[3], height))))
    if right - left < 0.5:
        center = (left + right) / 2.0
        left = max(0.0, center - 0.25)
        right = min(width, center + 0.25)
    if lower - upper < 0.5:
        center = (upper + lower) / 2.0
        upper = max(0.0, center - 0.25)
        lower = min(height, center + 0.25)
    if right <= left or lower <= upper:
        return None
    return [round(left, 2), round(upper, 2), round(right, 2), round(lower, 2)]


def _collect_vector_objects(page: Any, width: float, height: float) -> list[dict[str, Any]]:
    """Collect short vector primitives that can form line-drawing figures.

    Long rules (page borders, table grids, chart axes) and large filled blocks
    are excluded so table/chart regions do not become vector figure clusters.
    """
    objects: list[dict[str, Any]] = []
    for kind, attr in (("line", "lines"), ("rect", "rects"), ("curve", "curves")):
        for item in getattr(page, attr, None) or []:
            bbox = _clamp_vector_bbox(
                item.get("x0"),
                item.get("top"),
                item.get("x1"),
                item.get("bottom"),
                width,
                height,
            )
            if bbox is None:
                continue
            object_width = bbox[2] - bbox[0]
            object_height = bbox[3] - bbox[1]
            if object_width > 0.45 * width or object_height > 0.35 * height:
                continue
            if kind == "rect" and item.get("fill"):
                if object_width * object_height > 0.01 * width * height:
                    continue
            objects.append({"bbox": bbox, "kind": kind, "filled": bool(item.get("fill"))})
    return objects


def _cluster_vector_objects(
    objects: list[dict[str, Any]], pad: float = VECTOR_CLUSTER_PAD
) -> list[list[dict[str, Any]]]:
    count = len(objects)
    if count == 0:
        return []
    parent = list(range(count))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(first: int, second: int) -> None:
        root_first, root_second = find(first), find(second)
        if root_first != root_second:
            parent[root_second] = root_first

    order = sorted(range(count), key=lambda index: objects[index]["bbox"][0])
    for position, index in enumerate(order):
        first = objects[index]["bbox"]
        for other_index in order[position + 1 :]:
            second = objects[other_index]["bbox"]
            if second[0] > first[2] + pad:
                break
            if (
                second[2] >= first[0] - pad
                and second[1] <= first[3] + pad
                and second[3] >= first[1] - pad
            ):
                union(index, other_index)

    clusters: dict[int, list[dict[str, Any]]] = {}
    for index, item in enumerate(objects):
        clusters.setdefault(find(index), []).append(item)
    return list(clusters.values())


def _atom_label_words(page: Any) -> list[dict[str, Any]]:
    labels: list[dict[str, Any]] = []
    for word in page.extract_words() or []:
        text = (word.get("text") or "").strip()
        if not text or len(text) > 5:
            continue
        if float(word.get("bottom", 0)) - float(word.get("top", 0)) > 18.0:
            continue
        if ATOM_LABEL_PATTERN.match(text):
            labels.append(word)
    return labels


def _vector_cluster_candidates(
    page: Any,
    width: float,
    height: float,
    *,
    atom_labels: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Return scored vector-figure clusters (bbox, object/label counts) for a page."""
    objects = _collect_vector_objects(page, width, height)
    if len(objects) < VECTOR_MIN_OBJECTS:
        return []
    labels = atom_labels if atom_labels is not None else _atom_label_words(page)
    clusters = _cluster_vector_objects(objects)
    candidates: list[dict[str, Any]] = []
    for cluster in clusters:
        bbox = [
            min(item["bbox"][0] for item in cluster),
            min(item["bbox"][1] for item in cluster),
            max(item["bbox"][2] for item in cluster),
            max(item["bbox"][3] for item in cluster),
        ]
        expanded = [
            max(0.0, bbox[0] - VECTOR_LABEL_PAD),
            max(0.0, bbox[1] - VECTOR_LABEL_PAD),
            min(width, bbox[2] + VECTOR_LABEL_PAD),
            min(height, bbox[3] + VECTOR_LABEL_PAD),
        ]
        cluster_labels = [
            word
            for word in labels
            if expanded[0] <= (word["x0"] + word["x1"]) / 2.0 <= expanded[2]
            and expanded[1] <= (word["top"] + word["bottom"]) / 2.0 <= expanded[3]
        ]
        if cluster_labels:
            bbox = [
                min(bbox[0], min(word["x0"] for word in cluster_labels)),
                min(bbox[1], min(word["top"] for word in cluster_labels)),
                max(bbox[2], max(word["x1"] for word in cluster_labels)),
                max(bbox[3], max(word["bottom"] for word in cluster_labels)),
            ]
        bbox = [
            max(0.0, bbox[0] - 5.0),
            max(0.0, bbox[1] - 5.0),
            min(width, bbox[2] + 5.0),
            min(height, bbox[3] + 5.0),
        ]
        cluster_width = bbox[2] - bbox[0]
        cluster_height = bbox[3] - bbox[1]
        if cluster_width < VECTOR_MIN_WIDTH or cluster_height < VECTOR_MIN_HEIGHT:
            continue
        if cluster_width > 0.92 * width or cluster_height > 0.70 * height:
            continue
        aspect = cluster_width / max(cluster_height, 1.0)
        if aspect < 0.12 or aspect > 8.0:
            continue
        object_count = len(cluster)
        filled_rects = sum(1 for item in cluster if item["kind"] == "rect" and item["filled"])
        label_count = len(cluster_labels)
        if filled_rects >= 3 and label_count == 0:
            continue
        if object_count < VECTOR_MIN_OBJECTS and not (object_count >= 4 and label_count >= 2):
            continue
        score = object_count + 3.0 * min(label_count, 6)
        candidates.append(
            {
                "bbox": [round(value, 2) for value in bbox],
                "score": score,
                "object_count": object_count,
                "label_count": label_count,
            }
        )
    candidates.sort(key=lambda item: item["score"], reverse=True)
    return candidates[:MAX_VECTOR_CLUSTERS_PER_PAGE]


def _extract_vector_assets(
    page: Any,
    width: float,
    height: float,
    blocks: list[ParsedBlock] | None = None,
    existing_assets: list[ParsedAsset] | None = None,
) -> list[ParsedAsset]:
    """Render clustered vector drawings (e.g. chemical schemes) as high-DPI PNG crops."""
    assets: list[ParsedAsset] = []
    existing = existing_assets or []
    atom_labels = _atom_label_words(page)
    for candidate in _vector_cluster_candidates(
        page, width, height, atom_labels=atom_labels
    ):
        bbox = candidate["bbox"]
        if any(
            asset.bbox is not None and _bbox_overlap_ratio(asset.bbox, bbox) > 0.35
            for asset in existing
        ):
            continue
        if any(
            asset.bbox is not None and _bbox_overlap_ratio(asset.bbox, bbox) > 0.5
            for asset in assets
        ):
            continue
        crop_dpi = _render_dpi(bbox[2] - bbox[0], bbox[3] - bbox[1], VECTOR_ASSET_DPI)
        try:
            cropped = (
                page.crop((bbox[0], bbox[1], bbox[2], bbox[3]))
                .to_image(resolution=crop_dpi)
                .original
            )
            png = _pil_to_png(cropped)
        except Exception:  # noqa: BLE001 - a single bad cluster must not fail the document
            continue
        assets.append(
            ParsedAsset(
                asset_type="image",
                bbox=bbox,
                caption=_find_caption(bbox, blocks or []),
                image_png=png,
                source="vector",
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
    layout_meta: dict[str, Any] = {}
    try:
        text = page.extract_text() or ""
        blocks = _extract_blocks(page, width, height, layout_meta)
        assets = _extract_assets(page, width, height, dpi, blocks)
        assets.extend(
            _extract_vector_assets(page, width, height, blocks, existing_assets=assets)
        )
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
        metadata={
            "parser": PARSER_VERSION,
            "rotation": int(getattr(page, "rotation", 0) or 0),
            "layout": layout_meta.get("layout", "single_column"),
            **(
                {"column_gutter": layout_meta["column_gutter"]}
                if "column_gutter" in layout_meta
                else {}
            ),
        },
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
            try:
                pages.append(_parse_page(page, index, render_dpi))
            finally:
                flush_cache = getattr(page, "flush_cache", None)
                if callable(flush_cache):
                    flush_cache()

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
