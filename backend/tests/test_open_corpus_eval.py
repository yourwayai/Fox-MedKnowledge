from __future__ import annotations

import re
from pathlib import Path

import yaml

from app.services.parsing.corpus_eval import (
    aggregate_metrics,
    analyze_parsed,
    compute_candidate_label_metrics,
    render_markdown,
)
from app.services.parsing.pdf_parser import ParsedBlock, ParsedPage, ParsedPdf

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST = REPO_ROOT / "docs" / "evaluation" / "open-oa-corpus.yaml"


def test_open_access_manifest_is_cc_by_and_has_verifiable_hashes():
    payload = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    articles = payload["articles"]
    assert len(articles) == 12
    assert "CC BY" in payload["license_policy"]
    ids = [article["id"] for article in articles]
    assert len(set(ids)) == len(ids)
    for article in articles:
        assert "CC BY" in article["license"]
        assert re.fullmatch(r"[0-9a-f]{64}", article["sha256"])
        assert article["pages"] > 0
        assert article["pdf_url"].startswith("https://")
        assert article["pmcid"].startswith("PMC")
        assert article["doi"]
        assert article["tags"]
    assert payload["cache_dir"].startswith(".cache/")
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "/.cache/" in gitignore


def _block(index: int, bbox: list[float], text: str = "text") -> ParsedBlock:
    return ParsedBlock(
        block_index=index,
        block_type="paragraph",
        text_content=text,
        bbox=bbox,
        section_path=[],
        metadata={},
    )


def _page(number: int, blocks: list[ParsedBlock]) -> ParsedPage:
    return ParsedPage(
        page_number=number,
        width=600.0,
        height=800.0,
        text="\n".join(block.text_content for block in blocks),
        blocks=blocks,
        assets=[],
        preview_png=b"\x89PNG\r\n\x1a\n",
        metadata={},
    )


def test_two_column_heuristic_flags_interleaved_columns_but_not_single_column():
    two_col_blocks = [
        _block(0, [50, 100, 280, 115]),
        _block(1, [330, 102, 560, 117]),
        _block(2, [50, 200, 280, 215]),
        _block(3, [330, 202, 560, 217]),
        _block(4, [50, 300, 280, 315]),
        _block(5, [330, 302, 560, 317]),
    ]
    single_col_blocks = [
        _block(0, [50, 100, 560, 118]),
        _block(1, [50, 140, 560, 158]),
        _block(2, [50, 180, 560, 198]),
        _block(3, [50, 220, 560, 238]),
    ]
    parsed = ParsedPdf(
        title="Heuristic test",
        page_count=2,
        language="en",
        pages=[_page(1, two_col_blocks), _page(2, single_col_blocks)],
    )
    stats = analyze_parsed(parsed, article_id="test-doc")
    assert stats["page_count"] == 2
    assert stats["multi_column_pages"] == 1
    assert stats["pages"][0]["multi_column"] is True
    assert stats["pages"][0]["interleave_pairs"] >= 2
    assert stats["pages"][1]["multi_column"] is False
    assert stats["pages"][1]["interleave_pairs"] == 0
    assert stats["bbox_invalid_count"] == 0
    assert stats["empty_text_pages"] == 0
    assert stats["total_blocks"] == 10


def test_candidate_label_metrics_compute_precision_recall_and_categories():
    candidates = [
        {"key": "doc:p1:a0", "source": "raster"},
        {"key": "doc:p1:a1", "source": "raster"},
        {"key": "doc:p2:a0", "source": "vector"},
        {"key": "doc:p2:a1", "source": "vector"},
    ]
    labels = {
        "candidates": {
            "doc:p1:a0": {"is_chemical": True, "category": "chemical", "split": "single"},
            "doc:p1:a1": {"is_chemical": False, "category": "bar_chart"},
            "doc:p2:a0": {"is_chemical": False, "category": "table"},
            "doc:p2:a1": {"is_chemical": False, "category": "bar_chart"},
        },
        "documents": {"doc": {"expected_chemical_count": 2}},
    }
    metrics = compute_candidate_label_metrics(candidates, labels)
    assert metrics is not None
    assert metrics["labeled_candidates"] == 4
    assert metrics["true_positive"] == 1
    assert metrics["false_positive"] == 3
    assert metrics["precision"] == 0.25
    assert metrics["recall"] == 0.5
    assert metrics["false_positive_categories"] == {"bar_chart": 2, "table": 1}
    assert metrics["by_source"]["raster"] == {
        "labeled": 2,
        "true_positive": 1,
        "false_positive": 1,
        "precision": 0.5,
        "false_positive_categories": {"bar_chart": 1},
    }
    assert metrics["by_source"]["vector"]["precision"] == 0.0
    assert metrics["split_quality"] == {"single": 1}
    assert metrics["ocsr_usable"] == 1
    assert metrics["ocsr_usable_precision"] == 0.25
    assert compute_candidate_label_metrics(candidates, None) is None


def test_candidate_label_metrics_exclude_bad_splits_from_ocsr_usable():
    candidates = [
        {"key": "doc:p1:a0"},
        {"key": "doc:p1:a1"},
        {"key": "doc:p1:a2"},
    ]
    labels = {
        "candidates": {
            "doc:p1:a0": {"is_chemical": True, "category": "chemical", "split": "good_split"},
            "doc:p1:a1": {"is_chemical": True, "category": "chemical", "split": "bad_split"},
            "doc:p1:a2": {"is_chemical": True, "category": "chemical", "split": "multi_panel"},
        }
    }
    metrics = compute_candidate_label_metrics(candidates, labels)
    assert metrics is not None
    assert metrics["precision"] == 1.0
    assert metrics["split_quality"] == {
        "good_split": 1,
        "bad_split": 1,
        "multi_panel": 1,
    }
    # Only single + good_split crops are usable as-is by a single-molecule OCSR engine.
    assert metrics["ocsr_usable"] == 1
    assert metrics["ocsr_usable_precision"] == 0.3333
    # Candidates without an explicit source default to raster.
    assert metrics["by_source"]["raster"]["labeled"] == 3


def test_aggregate_and_markdown_report_render():
    documents = [
        {
            "article_id": "doc-a",
            "page_count": 10,
            "parse_time_seconds": 2.0,
            "peak_rss_mb": 200.0,
            "total_blocks": 100,
            "total_chars": 5000,
            "total_assets": 10,
            "candidate_count": 2,
            "multi_column_pages": 3,
            "column_interleave_pairs": 5,
            "bbox_invalid_count": 0,
            "empty_text_pages": 0,
        },
        {
            "article_id": "doc-b",
            "page_count": 20,
            "parse_time_seconds": 4.0,
            "peak_rss_mb": 300.0,
            "total_blocks": 200,
            "total_chars": 9000,
            "total_assets": 0,
            "candidate_count": 0,
            "multi_column_pages": 0,
            "column_interleave_pairs": 0,
            "bbox_invalid_count": 1,
            "empty_text_pages": 0,
        },
    ]
    aggregates = aggregate_metrics(documents)
    assert aggregates["documents"] == 2
    assert aggregates["total_pages"] == 30
    assert aggregates["parse_time_seconds"]["max"] == 4.0
    assert aggregates["peak_rss_mb"]["max"] == 300.0
    assert aggregates["documents_with_zero_assets"] == ["doc-b"]
    assert aggregates["bbox_invalid_count"] == 1
    report = {
        "generated_at": "2026-12-30T00:00:00+00:00",
        "manifest": "docs/evaluation/open-oa-corpus.yaml",
        "environment": {"parser_version": "pdfplumber-test", "render_dpi": 108},
        "aggregates": aggregates,
        "documents": documents,
        "candidate_labels": None,
    }
    markdown = render_markdown(report)
    assert "# Open-Access Literature Baseline Report" in markdown
    assert "doc-a" in markdown and "doc-b" in markdown
    assert "No manual labels supplied yet" in markdown
    assert "Peak RSS P50 / P95 / max (MB)" in markdown
