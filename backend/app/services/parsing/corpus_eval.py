"""Baseline analysis helpers for the open-access literature evaluation corpus.

The analysis is intentionally heuristic and transparent: it surfaces signals
(two-column interleaving, raster-asset extraction counts, candidate detector
hits, bbox sanity) for human review rather than claiming ground-truth accuracy
without labels.
"""

from __future__ import annotations

import statistics
from collections import Counter
from typing import Any

from app.services.chemistry.candidate_detector import classify_chemical_candidate
from app.services.parsing.pdf_parser import ParsedPdf


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 4)
    index = (len(ordered) - 1) * pct
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = index - lower
    value = ordered[lower] + (ordered[upper] - ordered[lower]) * fraction
    return round(value, 4)


def _block_side(bbox: list[float] | None, width: float) -> str:
    if not bbox or width <= 0:
        return "C"
    if bbox[2] <= width * 0.52:
        return "L"
    if bbox[0] >= width * 0.48:
        return "R"
    return "C"


def _bbox_is_valid(
    bbox: list[float] | None, width: float, height: float, tolerance: float = 1.0
) -> bool:
    if not bbox or len(bbox) != 4:
        return False
    x0, y0, x1, y1 = bbox
    if x1 <= x0 or y1 <= y0:
        return False
    return (
        x0 >= -tolerance
        and y0 >= -tolerance
        and x1 <= width + tolerance
        and y1 <= height + tolerance
    )


def analyze_parsed(
    parsed: ParsedPdf,
    *,
    article_id: str,
    crops_dir: str | None = None,
) -> dict[str, Any]:
    """Compute per-document signals from a parsed PDF (optional crop export only)."""
    from pathlib import Path

    total_blocks = 0
    total_chars = 0
    total_assets = 0
    candidates: list[dict[str, Any]] = []
    multi_column_pages = 0
    column_interleave_pairs = 0
    bbox_invalid = 0
    empty_text_pages = 0
    page_summaries: list[dict[str, Any]] = []

    for page in parsed.pages:
        blocks = page.blocks
        total_blocks += len(blocks)
        page_chars = sum(len(block.text_content or "") for block in blocks)
        total_chars += page_chars
        if page_chars == 0:
            empty_text_pages += 1

        left_boxes = [
            b.bbox
            for b in blocks
            if b.bbox and _block_side(b.bbox, page.width) == "L"
        ]
        right_boxes = [
            b.bbox
            for b in blocks
            if b.bbox and _block_side(b.bbox, page.width) == "R"
        ]
        center_count = sum(1 for b in blocks if _block_side(b.bbox, page.width) == "C")
        is_multi_column = False
        if len(left_boxes) >= 2 and len(right_boxes) >= 2:
            left_top = min(box[1] for box in left_boxes)
            left_bottom = max(box[3] for box in left_boxes)
            right_top = min(box[1] for box in right_boxes)
            right_bottom = max(box[3] for box in right_boxes)
            vertical_overlap = max(
                0.0, min(left_bottom, right_bottom) - max(left_top, right_top)
            )
            # A true two-column page has vertically overlapping side columns that
            # carry most of the blocks (not just a few side captions/labels).
            is_multi_column = (
                vertical_overlap >= 0.25 * page.height
                and len(left_boxes) + len(right_boxes) >= center_count
            )
        if is_multi_column:
            multi_column_pages += 1

        interleave = 0
        if is_multi_column:
            for prev, current in zip(blocks, blocks[1:], strict=False):
                prev_side = _block_side(prev.bbox, page.width)
                curr_side = _block_side(current.bbox, page.width)
                if prev_side not in {"L", "R"} or curr_side not in {"L", "R"}:
                    continue
                if prev_side == curr_side or not prev.bbox or not current.bbox:
                    continue
                prev_height = max(prev.bbox[3] - prev.bbox[1], 1.0)
                curr_height = max(current.bbox[3] - current.bbox[1], 1.0)
                if abs(current.bbox[1] - prev.bbox[1]) <= 1.5 * max(
                    prev_height, curr_height
                ):
                    interleave += 1
        column_interleave_pairs += interleave

        for block in blocks:
            if not _bbox_is_valid(block.bbox, page.width, page.height):
                bbox_invalid += 1
        for asset in page.assets:
            total_assets += 1
            if not _bbox_is_valid(asset.bbox, page.width, page.height):
                bbox_invalid += 1

        page_candidates = []
        for asset_index, asset in enumerate(page.assets):
            decision = classify_chemical_candidate(asset.image_png, asset.bbox)
            key = f"{article_id}:p{page.page_number}:a{asset_index}"
            if crops_dir:
                crop_dir = Path(crops_dir)
                crop_dir.mkdir(parents=True, exist_ok=True)
                (crop_dir / f"{key.replace(':', '_')}.png").write_bytes(asset.image_png)
            if decision.is_candidate:
                candidates.append(
                    {
                        "key": key,
                        "article_id": article_id,
                        "page_number": page.page_number,
                        "asset_index": asset_index,
                        "bbox": asset.bbox,
                        "caption": asset.caption,
                        "score": round(decision.score, 4),
                        "reasons": decision.reasons,
                        "metrics": {k: round(v, 4) for k, v in decision.metrics.items()},
                    }
                )
                page_candidates.append(key)
        page_summaries.append(
            {
                "page_number": page.page_number,
                "width": page.width,
                "height": page.height,
                "blocks": len(blocks),
                "chars": page_chars,
                "assets": len(page.assets),
                "multi_column": is_multi_column,
                "interleave_pairs": interleave,
                "candidate_keys": page_candidates,
            }
        )

    return {
        "article_id": article_id,
        "parser_version": parsed.parser_version,
        "title": parsed.title,
        "language": parsed.language,
        "page_count": parsed.page_count,
        "total_blocks": total_blocks,
        "total_chars": total_chars,
        "total_assets": total_assets,
        "candidate_count": len(candidates),
        "candidates": candidates,
        "multi_column_pages": multi_column_pages,
        "multi_column_page_ratio": round(multi_column_pages / max(parsed.page_count, 1), 4),
        "parser_two_column_pages": sum(
            1 for page in parsed.pages if page.metadata.get("layout") == "two_column"
        ),
        "column_interleave_pairs": column_interleave_pairs,
        "bbox_invalid_count": bbox_invalid,
        "empty_text_pages": empty_text_pages,
        "pages": page_summaries,
    }


def aggregate_metrics(documents: list[dict[str, Any]]) -> dict[str, Any]:
    times = [float(doc["parse_time_seconds"]) for doc in documents if "parse_time_seconds" in doc]
    rss = [float(doc["peak_rss_mb"]) for doc in documents if "peak_rss_mb" in doc]
    pages = [int(doc.get("page_count", 0)) for doc in documents]
    assets = [int(doc.get("total_assets", 0)) for doc in documents]
    candidates = [int(doc.get("candidate_count", 0)) for doc in documents]
    multi_pages = sum(int(doc.get("multi_column_pages", 0)) for doc in documents)
    total_pages = sum(pages)
    return {
        "documents": len(documents),
        "failed_documents": len([doc for doc in documents if doc.get("error")]),
        "total_pages": total_pages,
        "parse_time_seconds": {
            "p50": _percentile(times, 0.5),
            "p95": _percentile(times, 0.95),
            "max": round(max(times), 4) if times else None,
            "mean": round(statistics.mean(times), 4) if times else None,
        },
        "peak_rss_mb": {
            "p50": _percentile(rss, 0.5),
            "p95": _percentile(rss, 0.95),
            "max": round(max(rss), 1) if rss else None,
        },
        "total_assets": sum(assets),
        "documents_with_zero_assets": [
            d["article_id"] for d in documents if d.get("total_assets") == 0
        ],
        "total_candidates": sum(candidates),
        "documents_with_zero_candidates": [
            d["article_id"] for d in documents if d.get("candidate_count", 0) == 0
        ],
        "multi_column_pages": multi_pages,
        "multi_column_page_ratio": round(multi_pages / max(total_pages, 1), 4),
        "parser_two_column_pages": sum(
            int(doc.get("parser_two_column_pages", 0)) for doc in documents
        ),
        "column_interleave_pairs": sum(
            int(doc.get("column_interleave_pairs", 0)) for doc in documents
        ),
        "bbox_invalid_count": sum(int(doc.get("bbox_invalid_count", 0)) for doc in documents),
        "empty_text_pages": sum(int(doc.get("empty_text_pages", 0)) for doc in documents),
        "total_chars": sum(int(doc.get("total_chars", 0)) for doc in documents),
    }


def compute_candidate_label_metrics(
    candidates: list[dict[str, Any]], labels: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Compute precision/FP categories from manual labels (if provided).

    ``labels`` may be ``{"candidates": {key: {"is_chemical": bool, "category": str}},
    "documents": {article_id: {"expected_chemical_count": int}}}``.
    """
    if not labels:
        return None
    candidate_labels = labels.get("candidates") or {}
    if isinstance(candidate_labels, list):
        candidate_labels = {
            str(item["key"]): item
            for item in candidate_labels
            if isinstance(item, dict) and item.get("key")
        }
    labeled = [c for c in candidates if c["key"] in candidate_labels]
    true_positive = 0
    false_positive = 0
    false_positive_categories: Counter[str] = Counter()
    for candidate in labeled:
        label = candidate_labels[candidate["key"]]
        if label.get("is_chemical"):
            true_positive += 1
        else:
            false_positive += 1
            false_positive_categories[str(label.get("category") or "unknown")] += 1
    precision = (
        round(true_positive / (true_positive + false_positive), 4)
        if (true_positive + false_positive) > 0
        else None
    )
    expected_total = 0
    for doc_label in (labels.get("documents") or {}).values():
        if isinstance(doc_label, dict):
            expected_total += int(doc_label.get("expected_chemical_count") or 0)
    recall = round(true_positive / expected_total, 4) if expected_total > 0 else None
    return {
        "labeled_candidates": len(labeled),
        "total_candidates": len(candidates),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "precision": precision,
        "expected_chemical_total": expected_total or None,
        "recall": recall,
        "false_positive_categories": dict(false_positive_categories),
    }


def render_markdown(report: dict[str, Any]) -> str:
    """Render a concise human-readable baseline report."""
    agg = report["aggregates"]
    lines = [
        "# Open-Access Literature Baseline Report",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Manifest: `{report['manifest']}`",
        f"- Parser: `{report.get('environment', {}).get('parser_version', 'unknown')}` "
        f"(render DPI {report.get('environment', {}).get('render_dpi')})",
        f"- Documents: {agg['documents']} (failed: {agg['failed_documents']}), "
        f"pages: {agg['total_pages']}",
        "",
        "## Aggregate Signals",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Parse time P50 / P95 / max (s) | {agg['parse_time_seconds']['p50']} / "
        f"{agg['parse_time_seconds']['p95']} / {agg['parse_time_seconds']['max']} |",
        f"| Peak RSS P50 / P95 / max (MB) | {agg['peak_rss_mb']['p50']} / "
        f"{agg['peak_rss_mb']['p95']} / {agg['peak_rss_mb']['max']} |",
        f"| Parser-detected two-column pages | {agg.get('parser_two_column_pages', 0)} / "
        f"{agg['total_pages']} |",
        f"| Block-heuristic multi-column pages | {agg['multi_column_pages']} / "
        f"{agg['total_pages']} ({round(agg['multi_column_page_ratio'] * 100, 1)}%) |",
        f"| Adjacent column-interleave pairs | {agg['column_interleave_pairs']} |",
        f"| Raster assets extracted | {agg['total_assets']} |",
        f"| Chemical candidates detected | {agg['total_candidates']} |",
        "| Documents with zero raster assets | "
        f"{', '.join(agg['documents_with_zero_assets']) or 'none'} |",
        "| Documents with zero candidates | "
        f"{', '.join(agg['documents_with_zero_candidates']) or 'none'} |",
        f"| Invalid/out-of-page bboxes | {agg['bbox_invalid_count']} |",
        f"| Empty-text pages | {agg['empty_text_pages']} |",
        "",
        "## Per-Document Results",
        "",
        "| Article | Pages | Time (s) | Peak RSS (MB) | Blocks | Chars | Assets "
        "| Candidates | Multi-col pages | Interleave pairs | Bbox invalid |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for doc in report["documents"]:
        if doc.get("error"):
            lines.append(
                f"| {doc['article_id']} | - | - | - | - | - | - | - | - | - | "
                f"error: {doc['error']} |"
            )
            continue
        lines.append(
            f"| {doc['article_id']} | {doc['page_count']} | {doc['parse_time_seconds']} | "
            f"{doc['peak_rss_mb']} | {doc['total_blocks']} | {doc['total_chars']} | "
            f"{doc['total_assets']} | {doc['candidate_count']} | {doc['multi_column_pages']} | "
            f"{doc['column_interleave_pairs']} | {doc['bbox_invalid_count']} |"
        )
    labels = report.get("candidate_labels")
    lines += ["", "## Candidate Detection Labels", ""]
    if labels:
        lines += [
            f"- Labeled candidates: {labels['labeled_candidates']} / {labels['total_candidates']}",
            f"- Precision: {labels['precision']} "
            f"(TP={labels['true_positive']}, FP={labels['false_positive']})",
            f"- Recall: {labels['recall']} "
            f"(expected chemical total={labels['expected_chemical_total']})",
            f"- False-positive categories: {labels['false_positive_categories']}",
        ]
    else:
        lines.append(
            "No manual labels supplied yet. Candidate crops/keys are listed in the JSON report and "
            "`open-oa-candidates.jsonl` for manual review (precision/recall require labels)."
        )
    lines += [
        "",
        "## Signals for v0.2.0 Prioritization",
        "",
        "- Zero/low raster assets in some documents point to vector-drawn figures/structures that "
        "`pdfplumber.images` does not extract; this is a primary candidate-detection gap.",
        "- Multi-column interleave pairs flag pages where block order may alternate between "
        "columns; sample those pages for reading-order review.",
        "- Peak RSS and parse time identify long reviews that stress the worker; consider "
        "pypdfium2 fast pre-scan/page rendering if needed.",
        "- Invalid bbox count is an automatic ADR-0002 sanity check; visual fit still requires "
        "manual spot checks.",
        "",
    ]
    return "\n".join(lines)
