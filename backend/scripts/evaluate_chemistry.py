#!/usr/bin/env python3
"""CLI wrapper for the chemistry evaluation harness.

Examples:
    python scripts/evaluate_chemistry.py \
        --manifest ../examples/evaluation/manifest.jsonl \
        --predictions ../examples/evaluation/predictions/example.jsonl

    # Run the configured optional OCSR engine (disabled by default):
    OCSR_ENGINE=decimer python scripts/evaluate_chemistry.py \
        --manifest ../examples/evaluation/manifest.jsonl --run-engine
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.chemistry.evaluation import evaluate_chemistry_dataset  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate candidate detection and OCSR accuracy.")
    parser.add_argument("--manifest", required=True, type=Path, help="Evaluation manifest JSONL")
    parser.add_argument("--predictions", type=Path, default=None, help="Predictions JSONL")
    parser.add_argument(
        "--run-engine",
        action="store_true",
        help="Run the configured OCSRProvider on manifest images instead of reading predictions",
    )
    parser.add_argument("--json-out", type=Path, default=None, help="Write the full report as JSON")
    parser.add_argument(
        "--no-candidates",
        action="store_true",
        help="Skip candidate-detection metrics",
    )
    args = parser.parse_args()

    report = evaluate_chemistry_dataset(
        args.manifest.resolve(),
        predictions_path=args.predictions.resolve() if args.predictions else None,
        run_engine=args.run_engine,
        include_candidates=not args.no_candidates,
    )
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    ocsr = report["ocsr"]
    print("OCSR metrics:")
    print(json.dumps(ocsr["metrics"], indent=2))
    print("OCSR counts:", json.dumps(ocsr["counts"]))
    if "candidate_detection" in report:
        candidate = report["candidate_detection"]
        print("\nCandidate detection metrics:")
        print(json.dumps(candidate["metrics"], indent=2))
        print("Candidate counts:", json.dumps(candidate["counts"]))
        if candidate["false_positives"]:
            print("False positives:", ", ".join(candidate["false_positives"]))
        if candidate["false_negatives"]:
            print("False negatives:", ", ".join(candidate["false_negatives"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
