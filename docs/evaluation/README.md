# Open-Access Literature Baseline Evaluation (v0.2.0 planning input)

To decide `v0.2.0` priorities from real data instead of synthetic fixtures, this
directory holds a manifest of **12 CC BY 4.0** pharmacology / medicinal-chemistry
articles (210 pages): 3 single-column MDPI reviews and 9 two-column articles
(4 Frontiers, 1 PLOS ONE, 4 Nature Communications). **PDFs are never committed**
— only the manifest (`open-oa-corpus.yaml`) with metadata, license, URL, page
count and SHA-256 is tracked. The evaluation script downloads PDFs on demand into
the git-ignored `.cache/open-oa-corpus/` directory and verifies every SHA-256.

> **Corpus curation (2026-12-30):** the first 10-article draft mislabelled
> MDPI Molecules as two-column / Frontiers as single-column and included 4 MDPI
> "FOR PEER REVIEW" accepted-manuscript PDFs with duplicated overlapping text
> layers. Those were excluded/replaced with clean published PDFs, tags were
> corrected, and true two-column articles were added. See
> [`reports/column-order-before-after.md`](reports/column-order-before-after.md).

## Reproduce the baseline

```bash
cd backend
python scripts/evaluate_open_corpus.py   --manifest ../docs/evaluation/open-oa-corpus.yaml

# Before/after comparison modes:
python scripts/evaluate_open_corpus.py --legacy-order --legacy-vectors   --json-out /tmp/legacy.json --md-out /tmp/legacy.md --candidates-out /tmp/legacy.jsonl
python scripts/evaluate_open_corpus.py --legacy-vectors   --json-out /tmp/column.json --md-out /tmp/column.md --candidates-out /tmp/column.jsonl
```

Outputs:

- `docs/evaluation/reports/open-oa-baseline.json` — full per-document/per-page signals
- `docs/evaluation/reports/open-oa-baseline.md` — human-readable baseline report
- `docs/evaluation/reports/open-oa-candidates.jsonl` — 111 candidate crops metadata
  for manual labeling (`--crops-dir /tmp/crops` also exports PNG crops)

Each document is parsed in a fresh subprocess with production parser settings
(`pdfplumber` + `pypdfium2`, render DPI 108, timeout 120 s, max 300 pages,
`page.flush_cache()`), so wall time and peak RSS are measured per document.

## Current baseline (after column-aware order + vector extraction)

| Metric | Legacy (y/x order, raster only) | Current |
| --- | --- | --- |
| Parser-detected two-column pages | 0 / 210 | **110 / 210** |
| Block-heuristic column-interleave pairs | 1623 | **143 (-91.2%)** |
| Raster + vector assets extracted | 245 | **327** |
| Chemical candidates (heuristic) | 90 | **111** |
| `mdpi-curcumin-2014` assets / candidates | 0 / 0 | **21 / 17** |
| Invalid/out-of-page bboxes | 0 | **0** |
| Empty-text pages | 0 | **0** |
| Parse time P50 / P95 / max | 1.44 / 1.98 / 2.14 s | **1.63 / 2.21 / 2.35 s** |
| Peak RSS P50 / P95 / max | 217 / 258 / 264 MB | **249 / 278 / 280 MB** |

`page.flush_cache()` reduced peak RSS by 10–22% on long reviews (e.g. 38-page
MDPI review 320.7 → 251.4 MB). Full tables:
[`reports/open-oa-baseline.md`](reports/open-oa-baseline.md) and
[`reports/column-order-before-after.md`](reports/column-order-before-after.md).

## What the real-data evaluation changed in v0.2.0 priorities

1. **Column-aware reading order (implemented).** `pdfplumber.extract_text_lines()`
   merges left/right column words on the same baseline into wide lines, hiding
   gutters; word-level gutter detection + column-major ordering cut interleave
   pairs by 91% while leaving single-column MDPI block counts unchanged.
2. **Vector figure extraction (implemented, precision labeling pending).**
   `pdfplumber.images` only yields raster XObjects, so vector-drawn chemical
   structures (curcumin review 22 pages: 0 assets) were invisible. Clustering
   vector primitives + atom-label expansion + 216 DPI crops raised curcumin to
   21 assets / 17 candidates; manual labeling is needed to quantify precision.
3. **Candidate false positives + table handling (next).** 111 candidates need
   labels via `labels.example.yaml`; false-positive categories (bar chart /
   pathway / table / photo) will guide thresholds and table handling. Residual
   interleave pairs (143) need visual sampling of figure/table pages.
4. **Optional OCSR profile / notes editing** stay behind candidate labeling and
   vector recall validation.

## Manual candidate labeling

1. Export crops: `python scripts/evaluate_open_corpus.py --crops-dir /tmp/oa-crops`.
2. Copy `labels.example.yaml` to `labels.yaml`, label candidates (`is_chemical`,
   `category`) and optional per-document `expected_chemical_count` for recall.
3. Re-run with `--labels docs/evaluation/labels.yaml` to compute precision,
   recall and false-positive categories.
