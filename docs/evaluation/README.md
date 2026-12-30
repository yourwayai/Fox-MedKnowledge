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
  (with `source`: `raster` or `vector`) for manual labeling
  (`--crops-dir /tmp/crops` also exports PNG crops)
- `docs/evaluation/open-oa-candidate-labels.yaml` — manual labels for all 111
  candidates; pass with `--labels` to compute precision, per-source precision,
  split quality and OCSR-usable crops
- `docs/evaluation/reports/candidate-label-audit.md` — label audit, recall spot
  check, residual reading-order sampling and the v0.2.1 bracket-stroke fix
- `docs/evaluation/ocsr-references.yaml` + `backend/scripts/evaluate_ocsr_crops.py`
  — real-crop OCSR evaluation (optional `ocsr-decimer` extra); outputs
  `reports/ocsr-decimer-predictions.jsonl`, `reports/ocsr-decimer-summary.json`
  and the analysis in `reports/ocsr-real-crops-decimer.md`

Each document is parsed in a fresh subprocess with production parser settings
(`pdfplumber` + `pypdfium2`, render DPI 108, timeout 120 s, max 300 pages,
`page.flush_cache()`), so wall time and peak RSS are measured per document.

## Current baseline (column-aware order + vector extraction + label audit)

| Metric | Legacy (y/x order, raster only) | Current |
| --- | --- | --- |
| Parser-detected two-column pages | 0 / 210 | **116 / 210** |
| Block-heuristic column-interleave pairs | 1623 | **50 (-96.9%)** |
| Raster + vector assets extracted | 245 | **327 (245 raster + 82 vector)** |
| Chemical candidates (heuristic) | 90 | **113** |
| Candidate precision (113 labeled) | — | **76.1% (86 TP / 27 FP)** |
| Precision by source | — | **raster 76.7% (69/90), vector 73.9% (17/23)** |
| OCSR-usable crops (`single` + `good_split`) | — | **74 / 113 (65.5%)** |
| `mdpi-curcumin-2014` assets / candidates | 0 / 0 | **21 / 19** |
| Invalid/out-of-page bboxes | 0 | **0** |
| Empty-text pages | 0 | **0** |
| Parse time P50 / P95 / max | 1.44 / 1.98 / 2.14 s | **1.60 / 2.36 / 2.39 s** |
| Peak RSS P50 / P95 / max | 217 / 258 / 264 MB | **249 / 277 / 280 MB** |

`page.flush_cache()` reduced peak RSS by 10–22% on long reviews (e.g. 38-page
MDPI review 320.7 → 251.4 MB). Full tables:
[`reports/open-oa-baseline.md`](reports/open-oa-baseline.md),
[`reports/column-order-before-after.md`](reports/column-order-before-after.md)
and the label audit
[`reports/candidate-label-audit.md`](reports/candidate-label-audit.md).

## What the real-data evaluation changed in v0.2.0 priorities

1. **Column-aware reading order (implemented, refined).** `pdfplumber.extract_text_lines()`
   merges left/right column words on the same baseline into wide lines, hiding
   gutters; word-level gutter detection + column-major ordering cut interleave
   pairs from 1623 to 50 (-96.9%) while leaving single-column MDPI block counts
   unchanged. Follow-up sampling fixed 3 misclassified Methods pages (dense
   `min_span` 0.07 + central gutter band) and excluded normal column switches
   from the interleave metric.
2. **Vector figure extraction (implemented, labeled).** `pdfplumber.images` only
   yields raster XObjects, so vector-drawn chemical structures (curcumin review
   22 pages: 0 assets) were invisible. Clustering vector primitives + atom-label
   expansion + 216 DPI crops raised curcumin to 21 assets / 19 candidates; all
   113 candidates are manually labeled: vector precision 73.9% (17/23) vs
   raster 76.7% (69/90), and 11 of 17 vector TPs are **good splits** of
   multi-compound schemes into single molecules.
3. **Candidate false positives (measured, thresholds kept).** FP categories:
   schematic 7, mixed_figure 5, pathway 4, photo 3, decorative 2, plot 2,
   other 2, bar_chart 1, partial_molecule 1. Most FPs come from biology figures
   in papers with few structures. Recall spot check on curcumin scheme pages:
   14/14 structures detected (100%), 12/14 OCSR-usable. The 2 crops missed in
   v0.2.0 (vector crops with square brackets rejected by
   `dominant_axis_or_table_lines`) are recovered by the v0.2.1 bracket-stroke
   exception (all long vertical strokes must be ``[``/``]`` serif strokes;
   corpus check: 111 → 113 candidates, 0 lost, 0 new false positives; 220
   axis-only rejections → 218).
4. **Real-crop OCSR evaluation (done, DECIMER 3.0.0).** On the 74 OCSR-usable
   crops (59 raster + 15 vector): RDKit-valid 73/74 (98.6%), reference exact
   5/6, latency mean 1.76 s / P50 1.01 s, peak RSS 1463 MB. Vector
   `good_split` 9/11 correct (including 3 charge states and a protein adduct as
   wildcard; the recovered `p5:a0` enol curcumin matches exactly, `p4:a1` boron
   complex is plausible); raster visual sample 9/12 correct. 216 DPI vector
   crops are not dramatically more accurate than 108 DPI raster crops on these
   samples — the value of vector extraction is coverage (0 → 21 assets in the
   curcumin review) and single-molecule isolation. Errors are chemistry-specific
   (hallucinated `[Cu]`, lost radical, degenerate output on labelled metal
   complexes) → post-OCSR sanity checks, optional `--profile ocsr-decimer`
   sidecar with warmup, and notes editing/export are implemented.

## Manual candidate labeling

1. Export crops: `python scripts/evaluate_open_corpus.py --crops-dir /tmp/oa-crops`.
2. Label candidates (`is_chemical`, `category`, `split`, optional `note`); the
   completed labels live in `open-oa-candidate-labels.yaml`
   (`labels.example.yaml` shows the schema). Per-document
   `expected_chemical_count` is optional for structure-level recall.
3. Re-run with `--labels docs/evaluation/open-oa-candidate-labels.yaml` to
   compute precision, per-source precision, false-positive categories, split
   quality and `ocsr_usable` (TP with `single`/`good_split`).

```bash
cd backend
python scripts/evaluate_open_corpus.py \
    --labels ../docs/evaluation/open-oa-candidate-labels.yaml
```

## Real-crop OCSR evaluation (optional DECIMER extra)

```bash
cd backend
# with a Python environment that has the optional extra installed
pip install -e ".[ocsr-decimer]"
python scripts/evaluate_ocsr_crops.py \
    --references ../docs/evaluation/ocsr-references.yaml
```

The script skips non-chemical / `multi_panel` / `bad_split` crops, writes
per-crop predictions (raw SMILES, canonical SMILES, formula, InChIKey,
reference match, latency) and a summary by `source` and `split`. The core
backend environment does not need DECIMER installed.
