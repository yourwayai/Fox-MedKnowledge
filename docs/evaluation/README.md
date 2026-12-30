# Open-Access Literature Baseline Evaluation (v0.2.0 planning input)

To decide `v0.2.0` priorities from real data instead of synthetic fixtures, this
directory holds a manifest of **10 CC-BY 4.0** pharmacology / medicinal-chemistry
review articles (6 MDPI two-column reviews + 4 Frontiers single-column reviews,
257 pages total) and the reproducible baseline evaluation harness.

**PDFs are never committed to this repository.** Only the manifest
(`open-oa-corpus.yaml`) with metadata, CC license, URL, page count and SHA-256
is tracked. The evaluation script downloads PDFs on demand into the
git-ignored `.cache/open-oa-corpus/` directory and verifies every SHA-256.

## Reproduce the baseline

```bash
cd backend
python scripts/evaluate_open_corpus.py \
  --manifest ../docs/evaluation/open-oa-corpus.yaml
```

Outputs:

- `docs/evaluation/reports/open-oa-baseline.json` — full per-document/per-page signals
- `docs/evaluation/reports/open-oa-baseline.md` — human-readable baseline report
- `docs/evaluation/reports/open-oa-candidates.jsonl` — 176 candidate crops metadata
  for manual labeling (`--crops-dir /tmp/crops` also exports PNG crops)

Each document is parsed in a fresh subprocess with the production parser
settings (`pdfplumber` + `pypdfium2`, render DPI 108, timeout 120 s, max 300
pages), so wall time and peak RSS are measured per document.

## Baseline results (2026-12-30, 10 documents / 257 pages)

| Metric | Result |
| --- | --- |
| Parse time P50 / P95 / max | **1.92 s / 9.25 s / 14.15 s** |
| Peak RSS P50 / P95 / max | **295.5 MB / 748.3 MB / 906.8 MB** |
| Raster assets extracted | 492 |
| Chemical candidates (heuristic) | 176 |
| Documents with 0 raster assets / 0 candidates | `mdpi-curcumin-2014` (22-page chemistry review) |
| Multi-column pages (heuristic) | 19 / 257 (7.4%) |
| Adjacent column-interleave pairs (heuristic) | 449 |
| Invalid/out-of-page bboxes | 0 |
| Empty-text pages | 0 |

Full table: [`reports/open-oa-baseline.md`](reports/open-oa-baseline.md).

## Top issues for v0.2.0 (ranked by student impact)

1. **Vector-drawn figures/structures are not extracted (highest).**
   `pdfplumber.images` only yields raster XObjects. The 22-page curcumin
   chemistry review produced **0 assets / 0 candidates**, and the four Frontiers
   articles produced only **1–4 assets each** despite many figures; MDPI
   articles vary from 6 to 266 assets. Chemical structures and pathway diagrams
   in modern reviews are frequently vector graphics, so candidate detection
   recall on real literature is currently close to zero for those figures.
   Direction: extract vector figure regions / page-region proposals (e.g.
   pypdfium2 page render + layout/drawing-object bbox clustering) before OCSR.

2. **Two-column reading order interleaves columns (high).**
   The parser sorts text lines by y then x, so two-column MDPI pages produce
   many adjacent left/right block switches with overlapping y positions
   (e.g. `mdpi-nitrogen-2020`: 50 pairs on 5 detected multi-column pages;
   `mdpi-flavonoids-2022`: 69 pairs on 4 pages). This directly harms paragraph
   coherence, chunking and RAG answer quality. Direction: per-page column
   detection + column-major reading order before paragraph grouping; validate
   against this corpus and manual page sampling.

3. **Candidate false positives and table handling need labels (medium-high).**
   All 176 heuristic candidates pass `line_drawing_on_light_background`; real
   diagrams/charts/tables are expected to inflate false positives, but precision
   and recall require manual labels. Direction: label a sample via
   `labels.example.yaml`, classify false positives (bar chart / pathway / table
   / photo), add table-region handling or stronger filtering. Also watch the
   long-review outlier (`mdpi-nitrogen-2020`: 42 pages, 14.1 s, 907 MB peak RSS,
   266 assets) — consider pypdfium2 pre-scan / asset rendering optimizations.

`bbox` sanity passed automatically (0 out-of-page/degenerate boxes), but visual
fit against ADR-0002 still needs a manual spot-check pass; use the page-level
JSON signals to pick pages.

## Manual candidate labeling

1. Export crops for review: `python scripts/evaluate_open_corpus.py --crops-dir /tmp/oa-crops`
   (crops are named from candidate keys in `open-oa-candidates.jsonl`).
2. Copy `labels.example.yaml` to `labels.yaml` and label candidates
   (`is_chemical`, `category`) plus optional per-document
   `expected_chemical_count` for recall.
3. Re-run with `--labels docs/evaluation/labels.yaml` to compute precision,
   recall and false-positive categories.

## Candidate next steps after the baseline

- Implement column-aware reading order and re-run this corpus (fast, affects
  every MDPI-style two-column paper and RAG quality).
- Prototype vector-figure/region extraction and measure asset/candidate recall
  on the curcumin and Frontiers papers.
- Label a ~50-candidate subset to quantify precision and false-positive
  categories before tuning thresholds.
- Then consider the optional `ocsr-decimer` profile and notes editing/export.
