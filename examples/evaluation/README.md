# Chemistry Evaluation Set (Synthetic Baseline)

This directory holds the first version of the chemistry evaluation set for
Fox-MedKnowledge. Every sample is **synthetic and generated locally** (no
third-party figures), licensed `CC0-1.0`:

- 6 chemical depictions rendered from public SMILES strings with RDKit
  (`images/aspirin.png`, `alanine.png`, `caffeine.png`, `ibuprofen.png`,
  `paracetamol.png`, `glucose.png`);
- 6 non-chemical negatives drawn with Pillow (`border_frame`, `gradient_photo`,
  `solid_gray`, `noise`, `bar_chart`, `table_grid`) to exercise false-positive
  management.

`manifest.jsonl` is the machine-readable ground truth:

```json
{"id": "aspirin", "kind": "chemical", "image": "images/aspirin.png", "expected_smiles": "CC(=O)Oc1ccccc1C(=O)O", "source": "synthetic-rdkit-cairo", "license": "CC0-1.0"}
```

Regenerate the synthetic set with:

```bash
cd backend
python scripts/generate_synthetic_eval_set.py
```

## Running the evaluation

Predictions can be supplied as JSONL (one object per sample):

```json
{"id": "aspirin", "predicted_smiles": "CC(=O)Oc1ccccc1C(=O)O", "engine": "decimer", "engine_version": "3.0.0"}
```

```bash
cd backend
python scripts/evaluate_chemistry.py \
  --manifest ../examples/evaluation/manifest.jsonl \
  --predictions /path/to/predictions.jsonl \
  --json-out /tmp/chemistry-eval.json

# Or run the configured optional OCSR engine (disabled by default; see ADR-0004):
OCSR_ENGINE=decimer python scripts/evaluate_chemistry.py \
  --manifest ../examples/evaluation/manifest.jsonl --run-engine
```

## Metrics (layered RDKit matching)

OCSR accuracy **never** uses raw SMILES string equality:

| Metric | Definition |
| --- | --- |
| `rdkit_parse_rate` | predicted SMILES parseable/sanitized by RDKit ÷ chemical samples |
| `connectivity_accuracy` | first 14 chars of InChIKey match (molecular skeleton, stereo ignored) ÷ chemical samples |
| `exact_inchikey_accuracy` | full 27-char InChIKey match (includes stereochemistry) ÷ chemical samples |
| `stereo_accuracy_among_connectivity_matches` | exact matches ÷ connectivity matches |
| `chiral_exact_accuracy` | exact matches ÷ samples whose expected molecule has stereochemistry |
| candidate `precision` / `recall` / `f1` | heuristic detector against `chemical` vs `non_chemical` labels |

The synthetic baseline currently scores precision 1.0 / recall 1.0 on candidate
detection after adding a dominant-axis/table-line rejection rule. Real
open-access figures (PMC / ChemRxiv pathways, bar charts, black-and-white
tables) are expected to produce some false positives; add them to the manifest
only after verifying their license (record `source` and `license`), then use the
reported false positives/negatives to tune thresholds. Real OCSR accuracy requires installing an optional engine and its weights (see
[ADR-0004](../../docs/decisions/ADR-0004-optional-ocsr-engines.md)). On
2026-12-30, DECIMER 3.0.0 (ONNX CPU, macOS arm64) scored RDKit parse 6/6,
connectivity 6/6 and exact InChIKey 6/6 on these synthetic depictions at
0.68–1.48 s per image; real scanned PDFs are expected to be harder.
