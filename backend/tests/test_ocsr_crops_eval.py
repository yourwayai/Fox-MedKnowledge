import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "evaluate_ocsr_crops.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("evaluate_ocsr_crops", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_summarize_buckets_by_source_and_split():
    module = _load_module()
    rows = [
        {
            "source": "raster",
            "split": "single",
            "elapsed_seconds": 1.0,
            "rdkit_valid": True,
            "raw_smiles": "CCO",
            "reference_inchikey": None,
        },
        {
            "source": "vector",
            "split": "good_split",
            "elapsed_seconds": 2.0,
            "rdkit_valid": True,
            "raw_smiles": "CC(=O)O",
            "reference_inchikey": "QTBSBXVTEAMEQO-UHFFFAOYSA-N",
            "reference_match_exact": True,
            "reference_match_connectivity": True,
        },
        {
            "source": "vector",
            "split": "single",
            "elapsed_seconds": 3.0,
            "rdkit_valid": False,
            "raw_smiles": None,
            "reference_inchikey": None,
        },
    ]
    summary = module._summarize(rows)
    assert summary["overall"]["crops"] == 3
    assert summary["overall"]["rdkit_valid"] == 2
    assert summary["overall"]["reference_exact_matches"] == 1
    assert summary["by_source"]["raster"]["rdkit_valid_rate"] == 1.0
    assert summary["by_source"]["vector"]["crops"] == 2
    assert summary["by_split"]["good_split"]["latency_seconds"]["mean"] == 2.0


def test_load_usable_filters_labels_splits_and_missing_crops(tmp_path):
    module = _load_module()
    candidates = tmp_path / "candidates.jsonl"
    labels = tmp_path / "labels.yaml"
    crops = tmp_path / "crops"
    crops.mkdir()
    candidates.write_text(
        "\n".join(
            [
                '{"key": "doc:p1:a0", "article_id": "doc", "page_number": 1, "source": "vector"}',
                '{"key": "doc:p1:a1", "article_id": "doc", "page_number": 1, "source": "raster"}',
                '{"key": "doc:p1:a2", "article_id": "doc", "page_number": 1, "source": "raster"}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    labels.write_text(
        "\n".join(
            [
                "candidates:",
                "  doc:p1:a0: {is_chemical: true, split: good_split}",
                "  doc:p1:a1: {is_chemical: true, split: bad_split}",
                "  doc:p1:a2: {is_chemical: true, split: single}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (crops / "doc_p1_a0.png").write_bytes(b"png")
    usable = module._load_usable(candidates, labels, crops)
    assert [item["key"] for item in usable] == ["doc:p1:a0"]
    assert usable[0]["split"] == "good_split"
