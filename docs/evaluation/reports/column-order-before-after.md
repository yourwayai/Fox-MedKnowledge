# Column-Aware Reading Order + Vector Extraction: Before / After (2026-12-30)

Corpus: curated `docs/evaluation/open-oa-corpus.yaml` — 12 CC BY 4.0 articles,
210 pages (3 single-column MDPI reviews + 9 two-column articles: 4 Frontiers,
1 PLOS ONE, 4 Nature Communications). PDFs are downloaded on demand and not
committed. All modes use production parser settings (render DPI 108, timeout
120 s, max 300 pages, `page.flush_cache()` enabled).

> **Corpus investigation before implementation:** the original 10-article
> manifest mislabelled MDPI Molecules as two-column and Frontiers as
> single-column, and included 4 MDPI "FOR PEER REVIEW" accepted-manuscript
> PDFs with duplicated overlapping text layers. The 19/257 (7.4%) two-column
> count was therefore wrong for two reasons: (1) `extract_text_lines()` merges
> left/right column text on the same baseline into wide lines, hiding gutters
> from a block-level heuristic; (2) several corpus PDFs were not clean published
> versions. The curated 12-article corpus excludes peer-review proofs, fixes
> tags and adds true two-column articles.

## Aggregate comparison

| Mode | Parser two-column pages | Block-heuristic interleave pairs | Assets | Candidates | Invalid bbox | Parse time P50/P95/max (s) | Peak RSS P50/P95/max (MB) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Legacy (y/x order, raster only) | 0 / 210 | 1623 | 245 | 90 | 0 | 1.44 / 1.98 / 2.14 | 217 / 258 / 264 |
| + Column-aware reading order | **110 / 210** | **143 (-91.2%)** | 245 | 90 | 0 | 1.54 / 2.15 / 2.20 | 217 / 257 / 262 |
| + Vector figure extraction (final) | 110 / 210 | 143 | **327 (+82)** | **111 (+21)** | 0 | 1.63 / 2.21 / 2.35 | 249 / 278 / 280 |

## Per-document results (legacy → final)

| Article | Layout | Blocks (legacy→column) | Interleave pairs (legacy→column) | Assets (legacy→final) | Candidates (legacy→final) |
| --- | --- | --- | --- | --- | --- |
| mdpi-docking-2015 | single-column | 716 → 716 | 0 → 0 | 22 → 22 | 15 → 15 |
| mdpi-curcumin-2014 | single-column | 544 → 544 | 8 → 8 | **0 → 21** | **0 → 17** |
| mdpi-secondary-metabolites-2018 | single-column | 608 → 685 | 4 → 0 | 64 → 65 | 61 → 61 |
| frontiers-liposomes-2015 | two-column | 291 → 427 | 4 → 4 | 1 → 2 | 1 → 2 |
| frontiers-3d-models-2018 | two-column | 383 → 478 | 79 → 3 | 2 → 3 | 1 → 1 |
| frontiers-heavy-metals-2021 | two-column | 411 → 565 | 0 → 4 | 4 → 5 | 3 → 3 |
| frontiers-osteoporosis-2026 | two-column | 591 → 374 | 239 → 0 | 1 → 4 | 1 → 1 |
| plosone-tcm-database-2011 | two-column | 79 → 123 | 0 → 3 | 9 → 10 | 0 → 0 |
| natcomms-oridonin-2018 | two-column | 903 → 779 | 240 → 34 | 48 → 50 | 2 → 2 |
| natcomms-ganoderma-2015 | two-column | 1435 → 1277 | 483 → 27 | 62 → 66 | 2 → 2 |
| natcomms-phd1-2020 | two-column | 1183 → 993 | 275 → 39 | 24 → 53 | 0 → 3 |
| natcomms-spike-2020 | two-column | 976 → 489 | 291 → 21 | 8 → 26 | 4 → 4 |

### Column-aware reading order notes

- Gutter detection operates on **word boxes** (not `extract_text_lines()`),
  requires a persistent whitespace gap (≥6 pt) across ≥2–4 clean horizontal
  bands, and treats full-width titles/captions/large raster figures as band
  separators; running headers/footers stay spanning at the page edges.
- Blocks are ordered **left column top→bottom, then right column top→bottom**
  within each band between spanning separators.
- Single-column regression: `mdpi-docking-2015` and `mdpi-curcumin-2014` have
  identical block counts before/after (716 / 544) and are not detected as
  two-column; all existing parser/pipeline tests pass.
- Remaining 143 interleave pairs come mostly from figure-label/table pages in
  Nature Communications and small figure pages; they need visual sampling
  before further tuning (heuristic counts adjacent left/right blocks with
  overlapping y).

## `page.flush_cache()` memory check

Measured in fresh subprocesses (render DPI 108, column-aware parser):

| Article | Peak RSS without flush | Peak RSS with flush | Change |
| --- | --- | --- | --- |
| mdpi-docking-2015 (38 pages) | 320.7 MB | 251.4 MB | **-21.6%** |
| mdpi-secondary-metabolites-2018 (26 pages) | 288.1 MB | 259.2 MB | -10.0% |
| natcomms-ganoderma-2015 (19 pages) | 265.5 MB | 221.3 MB | -16.7% |

`page.flush_cache()` is now called after every parsed page.

## Vector figure extraction notes

- Zero heavy ML: `pdfplumber` vector primitives (`lines`/`rects`/`curves`) are
  filtered (long table rules/axes/borders and large filled blocks removed),
  clustered by bbox proximity, expanded to nearby atom-like labels
  (`O/N/OH/CH3/Cl/R1...`), and rendered via the existing pdfplumber/pypdfium2
  crop pipeline at 216 DPI (capped by `RENDER_MAX_DIMENSION`).
- `mdpi-curcumin-2014` went from **0 assets / 0 candidates** to **21 assets /
  17 candidates** across 8 pages; inspected crops (e.g. Scheme 1, Figure 1
  curcumin–metal complex) are crisp vector renderings with readable atom labels.
- Other articles gained modest assets (`natcomms-phd1-2020` 24→53,
  `natcomms-spike-2020` 8→26); false-positive labeling is still required before
  claiming precision.
- Mean parse time increased from 1.49 s to 1.64 s (+~0.14 s/doc) and peak RSS
  from 262 MB to 280 MB due to vector crops; still well within worker limits.

## Remaining work for v0.2.0

1. Manually label a candidate subset (`labels.example.yaml`) to compute
   precision/recall and false-positive categories for the 111 candidates.
2. Inspect remaining interleave pairs and vector-cluster splits (some schemes
   split into separate molecule crops; captions can be shared).
3. Only after candidate recall/precision is measured, evaluate the optional
   `--profile ocsr-decimer` sidecar and notes editing/export.

## Follow-up (candidate label audit, same day)

After labeling all 111 candidates and sampling residual pages (see
[`candidate-label-audit.md`](candidate-label-audit.md)):

- Interleave metric now ignores the normal "last left block → first right
  block" column switch (143 → 113).
- Dense-page gutter `min_span` lowered from 0.15 to 0.07 × height and gutter
  search restricted to the central 0.40–0.60 × width band. This fixed 3
  misclassified Nature Communications Methods pages (phd1 p13, oridonin p10,
  ganoderma p10) and corrected 1 false two-column first page (osteoporosis p1);
  4 Frontiers pages with two-column body text were newly detected correctly.
- Final baseline: **116 / 210** two-column pages, **50** interleave pairs
  (-96.9% vs legacy 1623), 7134 blocks, single-column MDPI block counts
  unchanged (docking 716, curcumin 544, secondary metabolites 685). The
  remaining 50 pairs are figure-panel/atom-label artefacts; body-text order was
  verified correct on all sampled pages.
- The earlier "remaining 143 pairs" and "110 / 210" figures above are kept as
  the `a59e624` snapshot; use the numbers in this addendum for the current
  baseline.
