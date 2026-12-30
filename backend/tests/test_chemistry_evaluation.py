from __future__ import annotations

import json
from pathlib import Path

from app.services.chemistry.evaluation import (
    EvalSample,
    Prediction,
    evaluate_candidate_detection,
    evaluate_chemistry_dataset,
    evaluate_ocsr,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC_MANIFEST = REPO_ROOT / "examples" / "evaluation" / "manifest.jsonl"
ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
ALANINE = "C[C@H](N)C(=O)O"


def _chemical_samples() -> list[EvalSample]:
    return [
        EvalSample(id="aspirin", kind="chemical", expected_smiles=ASPIRIN),
        EvalSample(id="alanine", kind="chemical", expected_smiles=ALANINE),
        EvalSample(id="ibuprofen", kind="chemical", expected_smiles="CC(C)Cc1ccc(cc1)C(C)C(=O)O"),
    ]


def test_ocsr_metrics_use_layered_inchikey_matching_not_smiles_equality():
    samples = _chemical_samples()
    predictions = {
        # Different SMILES string, same molecule (connectivity + exact match).
        "aspirin": Prediction(id="aspirin", predicted_smiles="O=C(C)Oc1ccccc1C(=O)O"),
        # Same connectivity, stereochemistry omitted -> connectivity match, stereo mismatch.
        "alanine": Prediction(id="alanine", predicted_smiles="CC(N)C(=O)O"),
        # Wrong molecule.
        "ibuprofen": Prediction(id="ibuprofen", predicted_smiles="CCO"),
    }
    report = evaluate_ocsr(samples, predictions)
    metrics = report["metrics"]
    counts = report["counts"]
    assert counts["total"] == 3
    assert counts["predicted_parseable"] == 3
    assert counts["connectivity_match"] == 2
    assert counts["exact_match"] == 1
    assert counts["stereo_mismatch_among_connectivity_matches"] == 1
    assert counts["chiral_expected"] == 1
    assert counts["chiral_exact_match"] == 0
    assert metrics["rdkit_parse_rate"] == 1.0
    assert metrics["connectivity_accuracy"] == round(2 / 3, 4)
    assert metrics["exact_inchikey_accuracy"] == round(1 / 3, 4)
    assert metrics["stereo_accuracy_among_connectivity_matches"] == 0.5
    assert metrics["chiral_exact_accuracy"] == 0.0

    rows = {row["id"]: row for row in report["samples"]}
    assert rows["aspirin"]["exact_match"] is True
    assert rows["alanine"]["connectivity_match"] is True
    assert rows["alanine"]["exact_match"] is False
    assert rows["alanine"]["stereo_mismatch"] is True
    assert rows["ibuprofen"]["connectivity_match"] is False


def test_invalid_or_missing_predictions_lower_parse_rate_without_crashing():
    samples = _chemical_samples()
    predictions = {
        "aspirin": Prediction(id="aspirin", predicted_smiles="C1CC", warnings=["bad"]),
        "alanine": Prediction(id="alanine", predicted_smiles=None),
    }
    report = evaluate_ocsr(samples, predictions)
    assert report["counts"]["with_prediction"] == 2
    assert report["counts"]["predicted_parseable"] == 0
    assert report["metrics"]["rdkit_parse_rate"] == 0.0
    assert report["metrics"]["connectivity_accuracy"] == 0.0
    rows = {row["id"]: row for row in report["samples"]}
    assert rows["aspirin"]["predicted_valid"] is False
    assert rows["ibuprofen"]["predicted_smiles"] is None


def test_candidate_detection_metrics_on_synthetic_dataset():
    samples = [
        EvalSample(
            id="chem",
            kind="chemical",
            image=str(REPO_ROOT / "examples/evaluation/images/aspirin.png"),
        ),
        EvalSample(
            id="neg",
            kind="non_chemical",
            image=str(REPO_ROOT / "examples/evaluation/images/gradient_photo.png"),
        ),
        EvalSample(
            id="chart",
            kind="non_chemical",
            image=str(REPO_ROOT / "examples/evaluation/images/bar_chart.png"),
        ),
        EvalSample(id="missing", kind="chemical", image="/nonexistent/image.png"),
    ]
    report = evaluate_candidate_detection(samples)
    counts = report["counts"]
    assert counts == {
        "total": 3,
        "true_positive": 1,
        "false_positive": 0,
        "true_negative": 2,
        "false_negative": 0,
    }
    assert report["metrics"]["precision"] == 1.0
    assert report["metrics"]["recall"] == 1.0
    assert report["metrics"]["f1"] == 1.0
    assert report["false_positives"] == []
    assert report["false_negatives"] == []


def test_synthetic_manifest_is_complete_and_evaluable(tmp_path):
    lines = [
        json.loads(line)
        for line in SYNTHETIC_MANIFEST.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) == 12
    assert all(entry["license"] == "CC0-1.0" for entry in lines)
    for entry in lines:
        assert (SYNTHETIC_MANIFEST.parent / entry["image"]).exists()
    predictions_path = tmp_path / "predictions.jsonl"
    predictions = []
    for entry in lines:
        if entry["kind"] == "chemical":
            predictions.append(
                {"id": entry["id"], "predicted_smiles": entry["expected_smiles"]}
            )
    predictions_path.write_text(
        "\n".join(json.dumps(item) for item in predictions) + "\n", encoding="utf-8"
    )
    report = evaluate_chemistry_dataset(SYNTHETIC_MANIFEST, predictions_path=predictions_path)
    assert report["ocsr"]["metrics"]["exact_inchikey_accuracy"] == 1.0
    assert report["ocsr"]["metrics"]["connectivity_accuracy"] == 1.0
    assert report["ocsr"]["metrics"]["rdkit_parse_rate"] == 1.0
    assert report["candidate_detection"]["metrics"]["recall"] == 1.0
    assert report["candidate_detection"]["metrics"]["precision"] == 1.0
