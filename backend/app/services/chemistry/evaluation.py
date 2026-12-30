"""Evaluation harness for chemical candidate detection and OCSR accuracy.

Matching is deliberately layered and never uses raw SMILES string equality:
- connectivity accuracy compares the first 14 characters of the RDKit InChIKey
  (molecular skeleton, ignoring stereochemistry);
- exact accuracy compares the full 27-character InChIKey (includes stereo);
- stereo mismatches are reported separately among connectivity matches and on
  expected-chiral molecules;
- RDKit parse success rates are reported for predictions and ground truth.

The candidate-detection section reports precision/recall/F1 and lists false
positives/negatives so heuristic thresholds can be tuned against real PDFs.
"""

from __future__ import annotations

import json
import resource
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.adapters.ocsr.base import OCSRProvider
from app.services.chemistry.candidate_detector import classify_chemical_candidate
from app.services.chemistry.validator import validate_smiles


@dataclass
class EvalSample:
    id: str
    kind: str  # "chemical" | "non_chemical"
    image: str | None = None
    expected_smiles: str | None = None
    source: str | None = None
    license: str | None = None
    notes: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "image": self.image,
            "expected_smiles": self.expected_smiles,
            "source": self.source,
            "license": self.license,
            "notes": self.notes,
        }


@dataclass
class Prediction:
    id: str
    predicted_smiles: str | None
    engine: str | None = None
    engine_version: str | None = None
    elapsed_seconds: float | None = None
    max_rss_mb: float | None = None
    warnings: list[str] = field(default_factory=list)


def load_manifest(manifest_path: Path) -> list[EvalSample]:
    base = manifest_path.parent
    samples: list[EvalSample] = []
    for line_number, raw in enumerate(manifest_path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON on line {line_number} of {manifest_path}") from exc
        image = payload.get("image")
        if image and not Path(image).is_absolute():
            payload["image"] = str((base / image).resolve())
        samples.append(
            EvalSample(
                id=str(payload["id"]),
                kind=str(payload.get("kind") or "chemical"),
                image=payload.get("image"),
                expected_smiles=payload.get("expected_smiles"),
                source=payload.get("source"),
                license=payload.get("license"),
                notes=payload.get("notes"),
            )
        )
    return samples


def load_predictions(predictions_path: Path) -> dict[str, Prediction]:
    predictions: dict[str, Prediction] = {}
    for line_number, raw in enumerate(
        predictions_path.read_text(encoding="utf-8").splitlines(), 1
    ):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON on line {line_number} of {predictions_path}") from exc
        prediction = Prediction(
            id=str(payload["id"]),
            predicted_smiles=payload.get("predicted_smiles") or payload.get("smiles"),
            engine=payload.get("engine"),
            engine_version=payload.get("engine_version"),
            elapsed_seconds=payload.get("elapsed_seconds"),
            max_rss_mb=payload.get("max_rss_mb"),
            warnings=[str(item) for item in payload.get("warnings") or []],
        )
        predictions[prediction.id] = prediction
    return predictions


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def evaluate_ocsr(
    samples: list[EvalSample],
    predictions: dict[str, Prediction] | None = None,
) -> dict[str, Any]:
    """Score predicted SMILES against expected SMILES using RDKit InChIKeys."""
    predictions = predictions or {}
    chemical_samples = [sample for sample in samples if sample.kind == "chemical"]
    rows: list[dict[str, Any]] = []
    counts = {
        "total": len(chemical_samples),
        "with_prediction": 0,
        "predicted_parseable": 0,
        "expected_parseable": 0,
        "connectivity_match": 0,
        "exact_match": 0,
        "stereo_mismatch_among_connectivity_matches": 0,
        "chiral_expected": 0,
        "chiral_exact_match": 0,
    }

    for sample in chemical_samples:
        expected = validate_smiles(sample.expected_smiles)
        prediction = predictions.get(sample.id)
        predicted_raw = (prediction.predicted_smiles if prediction else None) or None
        predicted = validate_smiles(predicted_raw) if predicted_raw else None

        expected_key = expected.inchikey if expected.valid else None
        predicted_key = predicted.inchikey if predicted and predicted.valid else None
        connectivity_match = bool(
            expected_key and predicted_key and expected_key[:14] == predicted_key[:14]
        )
        exact_match = bool(expected_key and predicted_key and expected_key == predicted_key)
        stereo_mismatch = connectivity_match and not exact_match
        expected_chiral = bool(expected.details.get("has_stereochemistry"))

        if expected.valid:
            counts["expected_parseable"] += 1
        if prediction is not None:
            counts["with_prediction"] += 1
        if predicted is not None and predicted.valid:
            counts["predicted_parseable"] += 1
        if connectivity_match:
            counts["connectivity_match"] += 1
        if exact_match:
            counts["exact_match"] += 1
        if stereo_mismatch:
            counts["stereo_mismatch_among_connectivity_matches"] += 1
        if expected_chiral:
            counts["chiral_expected"] += 1
            if exact_match:
                counts["chiral_exact_match"] += 1

        rows.append(
            {
                "id": sample.id,
                "expected_smiles": sample.expected_smiles,
                "predicted_smiles": predicted_raw,
                "expected_inchikey": expected_key,
                "predicted_inchikey": predicted_key,
                "expected_chiral": expected_chiral,
                "predicted_valid": bool(predicted and predicted.valid),
                "connectivity_match": connectivity_match,
                "exact_match": exact_match,
                "stereo_mismatch": stereo_mismatch,
                "warnings": predicted.warnings if predicted else [],
                "elapsed_seconds": prediction.elapsed_seconds if prediction else None,
            }
        )

    return {
        "counts": counts,
        "metrics": {
            "rdkit_parse_rate": _ratio(counts["predicted_parseable"], counts["total"]),
            "expected_parse_rate": _ratio(counts["expected_parseable"], counts["total"]),
            "connectivity_accuracy": _ratio(counts["connectivity_match"], counts["total"]),
            "exact_inchikey_accuracy": _ratio(counts["exact_match"], counts["total"]),
            "stereo_accuracy_among_connectivity_matches": _ratio(
                counts["exact_match"], counts["connectivity_match"]
            ),
            "chiral_exact_accuracy": _ratio(
                counts["chiral_exact_match"], counts["chiral_expected"]
            ),
        },
        "samples": rows,
    }


def evaluate_candidate_detection(samples: list[EvalSample]) -> dict[str, Any]:
    """Score the heuristic candidate detector on labelled chemical/non-chemical images."""
    labelled = [
        sample
        for sample in samples
        if sample.kind in {"chemical", "non_chemical"} and sample.image
    ]
    true_positive = false_positive = true_negative = false_negative = 0
    rows: list[dict[str, Any]] = []
    for sample in labelled:
        path = Path(sample.image or "")
        if not path.exists():
            rows.append({"id": sample.id, "kind": sample.kind, "error": "image_not_found"})
            continue
        decision = classify_chemical_candidate(path.read_bytes())
        expected = sample.kind == "chemical"
        predicted = decision.is_candidate
        if expected and predicted:
            true_positive += 1
        elif not expected and predicted:
            false_positive += 1
        elif not expected and not predicted:
            true_negative += 1
        else:
            false_negative += 1
        rows.append(
            {
                "id": sample.id,
                "kind": sample.kind,
                "expected_candidate": expected,
                "predicted_candidate": predicted,
                "correct": expected == predicted,
                "score": round(decision.score, 4),
                "reasons": decision.reasons,
            }
        )

    total = len([row for row in rows if "error" not in row])
    precision = _ratio(true_positive, true_positive + false_positive)
    recall = _ratio(true_positive, true_positive + false_negative)
    f1 = (
        round(2 * precision * recall / (precision + recall), 4)
        if precision is not None and recall is not None and (precision + recall) > 0
        else None
    )
    return {
        "counts": {
            "total": total,
            "true_positive": true_positive,
            "false_positive": false_positive,
            "true_negative": true_negative,
            "false_negative": false_negative,
        },
        "metrics": {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "accuracy": _ratio(true_positive + true_negative, total),
            "specificity": _ratio(true_negative, true_negative + false_positive),
        },
        "false_positives": [
            row["id"]
            for row in rows
            if row.get("kind") == "non_chemical" and row.get("predicted_candidate")
        ],
        "false_negatives": [
            row["id"]
            for row in rows
            if row.get("kind") == "chemical" and row.get("predicted_candidate") is False
        ],
        "samples": rows,
    }


def run_engine_predictions(
    samples: list[EvalSample], provider: OCSRProvider
) -> tuple[dict[str, Prediction], dict[str, Any]]:
    """Run an OCSR provider over chemical samples and measure per-image time/memory."""
    predictions: dict[str, Prediction] = {}
    for sample in samples:
        if sample.kind != "chemical" or not sample.image:
            continue
        path = Path(sample.image)
        started = time.perf_counter()
        try:
            result = provider.recognize(path.read_bytes())
            elapsed = time.perf_counter() - started
            max_rss_raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            # ru_maxrss is bytes on macOS and KiB on Linux.
            max_rss_mb = (
                max_rss_raw / (1024 * 1024) if sys.platform == "darwin" else max_rss_raw / 1024
            )
            predictions[sample.id] = Prediction(
                id=sample.id,
                predicted_smiles=result.raw_smiles,
                engine=result.engine,
                engine_version=result.engine_version,
                elapsed_seconds=round(elapsed, 4),
                max_rss_mb=round(max_rss_mb, 1),
                warnings=list(result.warnings),
            )
        except Exception as exc:  # noqa: BLE001 - optional engine errors are evaluation data
            elapsed = time.perf_counter() - started
            predictions[sample.id] = Prediction(
                id=sample.id,
                predicted_smiles=None,
                engine=provider.name,
                elapsed_seconds=round(elapsed, 4),
                warnings=[str(exc)],
            )
    return predictions, {
        "engine": provider.name,
        "available": provider.is_available(),
    }


def evaluate_chemistry_dataset(
    manifest_path: Path,
    *,
    predictions_path: Path | None = None,
    run_engine: bool = False,
    provider: OCSRProvider | None = None,
    include_candidates: bool = True,
) -> dict[str, Any]:
    samples = load_manifest(manifest_path)
    engine_info: dict[str, Any] = {}
    if predictions_path is not None:
        predictions = load_predictions(predictions_path)
        engine_info = {"source": "predictions_file", "path": str(predictions_path)}
    elif run_engine:
        if provider is None:
            from app.adapters.ocsr.factory import build_ocsr_provider

            provider = build_ocsr_provider()
        predictions, engine_info = run_engine_predictions(samples, provider)
    else:
        predictions = {}
        engine_info = {"source": "none"}

    report: dict[str, Any] = {
        "manifest": str(manifest_path),
        "engine": engine_info,
        "ocsr": evaluate_ocsr(samples, predictions),
    }
    if include_candidates:
        report["candidate_detection"] = evaluate_candidate_detection(samples)
    return report
