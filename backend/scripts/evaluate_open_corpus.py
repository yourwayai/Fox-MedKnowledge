#!/usr/bin/env python3
"""Baseline evaluation over the open-access CC-BY literature corpus.

PDFs are downloaded on demand into the git-ignored cache directory (they are
never committed); SHA-256 hashes from the manifest are verified. Each document
is parsed in a fresh subprocess to measure wall time and peak RSS, then analysed
for two-column interleaving signals, raster asset/candidate counts and bbox
sanity. Optional manual labels can be supplied to compute candidate precision /
recall and false-positive categories.

Examples:
    cd backend
    python scripts/evaluate_open_corpus.py \
        --manifest ../docs/evaluation/open-oa-corpus.yaml

    python scripts/evaluate_open_corpus.py --labels ../docs/evaluation/labels.yaml
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import resource
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DEFAULT_MANIFEST = REPO_ROOT / "docs" / "evaluation" / "open-oa-corpus.yaml"
DEFAULT_OUT_DIR = REPO_ROOT / "docs" / "evaluation" / "reports"


def parse_one(args: argparse.Namespace) -> int:
    """Worker mode: parse a single PDF in this fresh process and print JSON."""
    from app.services.parsing.corpus_eval import analyze_parsed
    from app.services.parsing.pdf_parser import parse_pdf_bytes

    pdf_path = Path(args.parse_one)
    data = pdf_path.read_bytes()
    if getattr(args, "legacy_order", False):
        from app.services.parsing import pdf_parser

        pdf_parser._detect_column_gutter = lambda *_args, **_kwargs: None  # type: ignore[assignment]
    if getattr(args, "legacy_vectors", False):
        from app.services.parsing import pdf_parser

        pdf_parser._extract_vector_assets = (  # type: ignore[assignment]
            lambda *_args, **_kwargs: []
        )
    started = time.perf_counter()
    parsed = parse_pdf_bytes(
        data,
        max_pages=args.max_pages,
        timeout_seconds=args.timeout,
        render_dpi=args.render_dpi,
    )
    elapsed = time.perf_counter() - started
    max_rss_raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_rss_mb = max_rss_raw / (1024 * 1024) if sys.platform == "darwin" else max_rss_raw / 1024
    stats = analyze_parsed(parsed, article_id=args.article_id, crops_dir=args.crops_dir)
    stats["parse_time_seconds"] = round(elapsed, 4)
    stats["peak_rss_mb"] = round(peak_rss_mb, 1)
    stats["pdf_bytes"] = len(data)
    stats["source_path"] = str(pdf_path)
    print(json.dumps(stats, ensure_ascii=False))
    return 0


def load_manifest(path: Path) -> dict[str, Any]:
    import yaml

    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("articles"), list):
        raise ValueError(f"Invalid manifest: {path}")
    return payload


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_pdf(article: dict[str, Any], cache_dir: Path, user_agent: str) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{article['id']}.pdf"
    expected = (article.get("sha256") or "").strip().lower()
    if path.exists():
        if not expected or sha256_file(path) == expected:
            return path
        path.unlink()
    request = urllib.request.Request(
        article["pdf_url"],
        headers={"User-Agent": user_agent, "Accept": "application/pdf,*/*"},
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read()
    if not data.startswith(b"%PDF-"):
        raise ValueError(f"Downloaded content is not a PDF for {article['id']}")
    actual = hashlib.sha256(data).hexdigest()
    if expected and actual != expected:
        raise ValueError(
            f"SHA-256 mismatch for {article['id']}: expected {expected}, got {actual}"
        )
    temporary = path.with_suffix(".pdf.part")
    temporary.write_bytes(data)
    temporary.replace(path)
    return path


def evaluate_document(
    article: dict[str, Any],
    pdf_path: Path,
    *,
    render_dpi: int,
    timeout: int,
    max_pages: int,
    crops_dir: str | None,
    legacy_order: bool = False,
    legacy_vectors: bool = False,
) -> dict[str, Any]:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--parse-one",
        str(pdf_path),
        "--article-id",
        str(article["id"]),
        "--render-dpi",
        str(render_dpi),
        "--timeout",
        str(timeout),
        "--max-pages",
        str(max_pages),
    ]
    if crops_dir:
        command += ["--crops-dir", crops_dir]
    if legacy_order:
        command += ["--legacy-order"]
    if legacy_vectors:
        command += ["--legacy-vectors"]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout + 60)
    if completed.returncode != 0:
        raise RuntimeError(
            f"Parse worker failed for {article['id']} (exit {completed.returncode}): "
            f"{completed.stderr[-500:]}"
        )
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError(f"Parse worker produced no output for {article['id']}")
    stats = json.loads(lines[-1])
    stats.update(
        {
            "pmcid": article.get("pmcid"),
            "doi": article.get("doi"),
            "venue": article.get("venue"),
            "year": article.get("year"),
            "license": article.get("license"),
            "tags": article.get("tags", []),
            "sha256": article.get("sha256"),
        }
    )
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--cache-dir", type=Path, default=None)
    parser.add_argument("--labels", type=Path, default=None)
    parser.add_argument("--json-out", type=Path, default=DEFAULT_OUT_DIR / "open-oa-baseline.json")
    parser.add_argument("--md-out", type=Path, default=DEFAULT_OUT_DIR / "open-oa-baseline.md")
    parser.add_argument(
        "--candidates-out",
        type=Path,
        default=DEFAULT_OUT_DIR / "open-oa-candidates.jsonl",
    )
    parser.add_argument("--crops-dir", type=Path, default=None)
    parser.add_argument("--render-dpi", type=int, default=108)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--max-pages", type=int, default=300)
    parser.add_argument("--only", action="append", default=None, help="Limit to article id(s)")
    parser.add_argument(
        "--legacy-order",
        action="store_true",
        help="Disable column-aware reading order (for before/after comparisons)",
    )
    parser.add_argument(
        "--legacy-vectors",
        action="store_true",
        help="Disable vector figure extraction (for before/after comparisons)",
    )
    parser.add_argument("--parse-one", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--article-id", default="", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.parse_one:
        return parse_one(args)

    manifest_path = args.manifest.resolve()
    manifest = load_manifest(manifest_path)
    cache_dir = (
        args.cache_dir.resolve()
        if args.cache_dir
        else (REPO_ROOT / manifest.get("cache_dir", ".cache/open-oa-corpus")).resolve()
    )
    user_agent = manifest.get("user_agent") or (
        "FoxMedKnowledgeEval/0.2 (open-access literature baseline; "
        "+https://github.com/yourwayai/Fox-MedKnowledge)"
    )
    articles = manifest["articles"]
    if args.only:
        allowed = set(args.only)
        articles = [article for article in articles if article["id"] in allowed]

    documents: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    for article in articles:
        try:
            pdf_path = ensure_pdf(article, cache_dir, user_agent)
            stats = evaluate_document(
                article,
                pdf_path,
                render_dpi=args.render_dpi,
                timeout=args.timeout,
                max_pages=args.max_pages,
                crops_dir=str(args.crops_dir) if args.crops_dir else None,
                legacy_order=args.legacy_order,
                legacy_vectors=args.legacy_vectors,
            )
            candidates.extend(stats.pop("candidates", []))
            documents.append(stats)
            print(
                f"✓ {article['id']}: {stats['page_count']} pages, "
                f"{stats['parse_time_seconds']}s, {stats['peak_rss_mb']} MB, "
                f"{stats['total_blocks']} blocks, {stats['total_assets']} assets, "
                f"{stats['candidate_count']} candidates"
            )
        except Exception as exc:  # noqa: BLE001 - one bad paper must not abort the corpus
            documents.append({"article_id": article["id"], "error": str(exc)})
            print(f"✗ {article['id']}: {exc}", file=sys.stderr)

    from app.services.parsing.corpus_eval import (
        aggregate_metrics,
        compute_candidate_label_metrics,
        render_markdown,
    )

    labels_payload = None
    if args.labels:
        import yaml

        labels_payload = yaml.safe_load(args.labels.read_text(encoding="utf-8"))
    aggregates = aggregate_metrics(documents)
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "manifest": str(manifest_path.relative_to(REPO_ROOT))
        if manifest_path.is_relative_to(REPO_ROOT)
        else str(manifest_path),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "render_dpi": args.render_dpi,
            "parser_version": next(
                (doc.get("parser_version") for doc in documents if doc.get("parser_version")),
                None,
            ),
        },
        "aggregates": aggregates,
        "documents": documents,
        "candidate_labels": compute_candidate_label_metrics(candidates, labels_payload),
    }

    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    args.md_out.parent.mkdir(parents=True, exist_ok=True)
    args.md_out.write_text(render_markdown(report), encoding="utf-8")
    args.candidates_out.parent.mkdir(parents=True, exist_ok=True)
    args.candidates_out.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in candidates)
        + ("\n" if candidates else ""),
        encoding="utf-8",
    )
    print(
        f"\nWrote {args.json_out}, {args.md_out} and {args.candidates_out} "
        f"({aggregates['documents']} docs, {aggregates['total_pages']} pages)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
