#!/usr/bin/env python3
"""Real-crop OCSR evaluation over the manually labeled open-access candidates.

Runs the optional OCSR provider (``OCSR_ENGINE=decimer`` via
``DecimerOCSRProvider``) on every candidate labeled ``is_chemical: true`` with
``split`` in ``{single, good_split}`` — i.e. the crops a single-molecule OCSR
engine can consume as-is — and records RDKit validity, canonical SMILES,
InChIKey and optional reference matching. The engine is optional: run this
script with a Python environment that has the ``ocsr-decimer`` extra installed
(``pip install -e ".[ocsr-decimer]"``); the core backend environment does not
need it.

Examples:
    cd backend
    python scripts/evaluate_ocsr_crops.py \
        --references ../docs/evaluation/ocsr-references.yaml
"""

from __future__ import annotations

import argparse
import json
import platform
import resource
import statistics
import sys
import time
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DEFAULT_CANDIDATES = REPO_ROOT / "docs" / "evaluation" / "reports" / "open-oa-candidates.jsonl"
DEFAULT_LABELS = REPO_ROOT / "docs" / "evaluation" / "open-oa-candidate-labels.yaml"
DEFAULT_CROPS_DIR = REPO_ROOT / ".cache" / "open-oa-crops"
DEFAULT_REFERENCES = REPO_ROOT / "docs" / "evaluation" / "ocsr-references.yaml"
DEFAULT_OUT_DIR = REPO_ROOT / "docs" / "evaluation" / "reports"


def _load_usable(candidates_path: Path, labels_path: Path, crops_dir: Path) -> list[dict[str, Any]]:
    import yaml

    candidates = [
        json.loads(line)
        for line in candidates_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    labels = yaml.safe_load(labels_path.read_text(encoding="utf-8")).get("candidates") or {}
    usable = []
    for candidate in candidates:
        label = labels.get(candidate["key"]) or {}
        if not label.get("is_chemical"):
            continue
        if label.get("split") not in {"single", "good_split"}:
            continue
        crop = crops_dir / f"{candidate['key'].replace(':', '_')}.png"
        if not crop.exists():
            continue
        usable.append({**candidate, "split": label.get("split"), "crop_path": str(crop)})
    return usable


def _rdkit_analyze(smiles: str | None) -> dict[str, Any]:
    from rdkit import Chem, RDLogger
    from rdkit.Chem import inchi, rdMolDescriptors

    RDLogger.DisableLog("rdApp.*")
    if not smiles:
        return {"rdkit_valid": False, "canonical_smiles": None, "inchikey": None, "formula": None}
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return {"rdkit_valid": False, "canonical_smiles": None, "inchikey": None, "formula": None}
    try:
        key = inchi.MolToInchiKey(mol)
    except Exception:  # noqa: BLE001 - InChI can fail on exotic structures
        key = None
    return {
        "rdkit_valid": True,
        "canonical_smiles": Chem.MolToSmiles(mol),
        "inchikey": key,
        "formula": rdMolDescriptors.CalcMolFormula(mol),
    }


def _reference_key(smiles: str) -> str | None:
    from rdkit import Chem, RDLogger
    from rdkit.Chem import inchi

    RDLogger.DisableLog("rdApp.*")
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    try:
        return inchi.MolToInchiKey(mol)
    except Exception:  # noqa: BLE001
        return None


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    index = (len(ordered) - 1) * pct
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    return round(ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower), 3)


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def bucket(items: list[dict[str, Any]]) -> dict[str, Any]:
        latencies = [float(item["elapsed_seconds"]) for item in items]
        return {
            "crops": len(items),
            "rdkit_valid": sum(1 for item in items if item["rdkit_valid"]),
            "rdkit_valid_rate": round(
                sum(1 for item in items if item["rdkit_valid"]) / len(items), 4
            )
            if items
            else None,
            "empty_prediction": sum(1 for item in items if not item["raw_smiles"]),
            "with_reference": sum(1 for item in items if item.get("reference_inchikey")),
            "reference_exact_matches": sum(
                1 for item in items if item.get("reference_match_exact")
            ),
            "reference_connectivity_matches": sum(
                1 for item in items if item.get("reference_match_connectivity")
            ),
            "latency_seconds": {
                "mean": round(statistics.mean(latencies), 3) if latencies else None,
                "p50": _percentile(latencies, 0.5),
                "max": round(max(latencies), 3) if latencies else None,
            },
        }

    summary: dict[str, Any] = {"overall": bucket(rows), "by_source": {}, "by_split": {}}
    for source in sorted({row["source"] for row in rows}):
        summary["by_source"][source] = bucket([row for row in rows if row["source"] == source])
    for split in sorted({row["split"] for row in rows}):
        summary["by_split"][split] = bucket([row for row in rows if row["split"] == split])
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    parser.add_argument("--crops-dir", type=Path, default=DEFAULT_CROPS_DIR)
    parser.add_argument("--references", type=Path, default=DEFAULT_REFERENCES)
    parser.add_argument(
        "--out", type=Path, default=DEFAULT_OUT_DIR / "ocsr-decimer-predictions.jsonl"
    )
    parser.add_argument(
        "--summary-out", type=Path, default=DEFAULT_OUT_DIR / "ocsr-decimer-summary.json"
    )
    parser.add_argument("--only-source", choices=["raster", "vector"], default=None)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    from app.adapters.ocsr.optional import DecimerOCSRProvider

    provider = DecimerOCSRProvider()
    if not provider.is_available():
        print(
            "DECIMER is not installed in this environment. Install the optional extra "
            '(`pip install -e ".[ocsr-decimer]"`) or run with an OCSR-capable Python.',
            file=sys.stderr,
        )
        return 2

    usable = _load_usable(args.candidates, args.labels, args.crops_dir)
    if args.only_source:
        usable = [item for item in usable if item["source"] == args.only_source]
    if args.limit:
        usable = usable[: args.limit]

    references: dict[str, str] = {}
    if args.references and args.references.exists():
        import yaml

        payload = yaml.safe_load(args.references.read_text(encoding="utf-8")) or {}
        references = {
            str(key): str(value) for key, value in (payload.get("references") or {}).items()
        }
    reference_keys = {key: _reference_key(smiles) for key, smiles in references.items()}

    rows: list[dict[str, Any]] = []
    engine_version: str | None = None
    for index, item in enumerate(usable, 1):
        image = Path(item["crop_path"]).read_bytes()
        started = time.perf_counter()
        error = None
        raw_smiles = None
        try:
            result = provider.recognize(image)
            raw_smiles = result.raw_smiles
            engine_version = result.engine_version
        except Exception as exc:  # noqa: BLE001 - one bad crop must not abort the run
            error = f"{type(exc).__name__}: {exc}"
            engine_version = provider._version()  # noqa: SLF001
        elapsed = time.perf_counter() - started
        analysis = _rdkit_analyze(raw_smiles)
        reference_key = reference_keys.get(item["key"])
        row = {
            "key": item["key"],
            "article_id": item["article_id"],
            "page_number": item["page_number"],
            "source": item["source"],
            "split": item["split"],
            "raw_smiles": raw_smiles,
            "error": error,
            "elapsed_seconds": round(elapsed, 3),
            **analysis,
            "reference_inchikey": reference_key,
            "reference_match_exact": bool(reference_key and analysis["inchikey"] == reference_key),
            "reference_match_connectivity": bool(
                reference_key
                and analysis["inchikey"]
                and analysis["inchikey"][:14] == reference_key[:14]
            ),
        }
        rows.append(row)
        status = "ok" if row["rdkit_valid"] else "invalid"
        print(
            f"[{index}/{len(usable)}] {item['key']} ({item['source']}/{item['split']}) "
            f"{elapsed:.2f}s {status} {raw_smiles or error or ''}"
        )

    max_rss_raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_rss_mb = (
        round(max_rss_raw / (1024 * 1024), 1)
        if sys.platform == "darwin"
        else round(max_rss_raw / 1024, 1)
    )
    summary = {
        "engine": "decimer",
        "engine_version": engine_version,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "peak_rss_mb": peak_rss_mb,
        },
        "references": references,
        **_summarize(rows),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + ("\n" if rows else ""),
        encoding="utf-8",
    )
    args.summary_out.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
