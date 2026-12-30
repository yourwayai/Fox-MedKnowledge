# Candidate Label Audit + Residual Reading-Order Check (2026-12-30, v0.2.0; updated for v0.2.1)

Follow-up to commit `a59e624` (column-aware reading order, vector figure
extraction, `flush_cache()`). Scope:

1. label **all candidates** in `open-oa-candidates.jsonl` (111 in v0.2.0; the
   v0.2.1 bracket-stroke rule recovers 2 previously rejected curcumin crops →
   **113 / 113** labeled) → precision by source and false-positive categories;
2. distinguish **good splits** (one complete molecule isolated from a
   multi-compound scheme) from **bad splits** (truncated molecule/neighbour);
3. spot-check **recall** on the scheme pages of `mdpi-curcumin-2014` and
   **residual interleave pairs** on sampled pages;
4. only apply threshold changes that are clearly justified by the data.

Corpus: 12 CC BY 4.0 articles / 210 pages. Labels:
[`docs/evaluation/open-oa-candidate-labels.yaml`](../open-oa-candidate-labels.yaml)
(113/113 candidates). Crops were exported with `--crops-dir` (raster crops at
render DPI, vector clusters at 216 DPI) and reviewed visually.

## 1. Label taxonomy

| Field | Values |
| --- | --- |
| `is_chemical` | `true` = 2D small-molecule structure drawing (TP for the structure-region detector) |
| `category` (TP) | `chemical` |
| `category` (FP) | `pathway`, `schematic`, `mixed_figure`, `bar_chart`, `plot`, `photo`, `decorative`, `partial_molecule`, `other` |
| `split` | `single` (one complete molecule), `good_split` (one complete molecule isolated from a multi-compound scheme), `multi_panel` (several complete molecules in one crop), `bad_split` (truncated molecule/neighbour inside the crop), `none` (FP) |

`ocsr_usable` = TP with `split` in `{single, good_split}` (what a
single-molecule OCSR engine can consume as-is).

Candidates now carry a `source` field (`raster` / `vector`) from
`ParsedAsset.source`; the evaluation report computes precision and FP
categories per source, split quality, and `ocsr_usable`.

## 2. Precision (all 113 candidates labeled)

| Scope | Labeled | TP | FP | Precision |
| --- | --- | --- | --- | --- |
| All candidates | 113 | 86 | 27 | **76.1%** |
| `raster` (embedded image XObjects) | 90 | 69 | 21 | **76.7%** |
| `vector` (clustered vector primitives, 216 DPI) | 23 | 17 | 6 | **73.9%** |
| OCSR-usable (`single` + `good_split`) | 113 | 74 | 39 | **65.5%** |

The 27 false positives are unchanged from the v0.2.0 audit: the v0.2.1
bracket-stroke rule adds exactly the 2 known curcumin misses (`p4:a1` boron
complex, `p5:a0` enol curcumin) and no other asset (verified over all 327
corpus assets: 111 → 113 accepted, 0 lost, 0 new false positives).

### False-positive categories

| Category | Total | raster | vector | Typical example |
| --- | --- | --- | --- | --- |
| `schematic` | 7 | 5 | 2 | liposome classification, tumour spheroid, PLD disease diagram, TCM infographic, micelle cartoon |
| `mixed_figure` | 5 | 5 | 0 | protein/3D rendering panel beside small-molecule structures (docking paper) |
| `pathway` | 4 | 4 | 0 | SBDD / SBVS workflows, biosynthesis scheme with many tiny structures |
| `photo` | 3 | 3 | 0 | H&E histology, western blots |
| `decorative` | 2 | 1 | 1 | MDPI logo, CrossMark logo |
| `plot` | 2 | 2 | 0 | flow-cytometry scatter panels |
| `other` | 2 | 0 | 2 | clipped significance-bar / legend fragments |
| `bar_chart` | 1 | 1 | 0 | multi-panel bar charts + microscopy |
| `partial_molecule` | 1 | 0 | 1 | clipped Scheme 2 text/arrow column |
| **Total** | **27** | **21** | **6** | |

### Precision per article

| Article | Candidates | TP | FP | Precision | FP categories |
| --- | --- | --- | --- | --- | --- |
| mdpi-secondary-metabolites-2018 | 61 | 59 | 2 | 96.7% | decorative 1, pathway 1 |
| mdpi-curcumin-2014 (vector) | 19 | 17 | 2 | 89.5% | partial_molecule 1, schematic 1 |
| mdpi-docking-2015 | 15 | 8 | 7 | 53.3% | mixed_figure 5, pathway 2 |
| natcomms-oridonin-2018 | 2 | 2 | 0 | 100% | — |
| frontiers-liposomes-2015 | 2 | 0 | 2 | 0% | decorative 1, schematic 1 |
| frontiers-heavy-metals-2021 | 3 | 0 | 3 | 0% | schematic 2, pathway 1 |
| natcomms-phd1-2020 (vector) | 3 | 0 | 3 | 0% | schematic 1, other 2 |
| natcomms-spike-2020 | 4 | 0 | 4 | 0% | plot 2, photo 1, bar_chart 1 |
| natcomms-ganoderma-2015 | 2 | 0 | 2 | 0% | photo 2 |
| frontiers-3d-models-2018 | 1 | 0 | 1 | 0% | schematic 1 |
| frontiers-osteoporosis-2026 | 1 | 0 | 1 | 0% | schematic 1 |

Takeaway: the detector is strong on structure-heavy reviews (secondary
metabolites 96.7%, curcumin vector 88.2%) and weak on papers where structures
are rare and figures are mostly biology schematics/charts/blots (all 22 FP
outside those two articles). The docking paper's "mixed figure" pattern
(protein cartoon + a few structures in one crop) is the main structural FP.

## 3. Split quality (vector clustering behaviour)

| Split | Count | Notes |
| --- | --- | --- |
| `single` | 63 | 59 raster + 4 vector (curcumin metal complexes / nanoparticle conjugate + `p4:a1` boron complex) |
| `good_split` | 11 | all vector: curcumin Scheme 1 (2), Scheme 2 (5 incl. `p5:a0` enol form), Scheme 3 (2), Scheme 4 (2) — each crop is one complete molecule isolated from a multi-compound scheme, sharing the Scheme caption |
| `multi_panel` | 10 | 8 raster docking figures (2–3 complete analogues per crop) + 2 raster grids (~20 terpenoids / many alkaloids in one figure) |
| `bad_split` | 2 | curcumin Scheme 3 `p6:a0` / `p6:a1`: each crop contains one complete radical **plus** the clipped top of the next stacked radical |

This confirms the working hypothesis: vector clustering **does** split
multi-molecule schemes into single-molecule 216 DPI crops (11 good splits, all
in the zero-raster-asset curcumin paper), and should not be merged back into
whole-scheme crops. `multi_panel` raster crops are the opposite case: several
complete molecules in one bitmap, which would need sub-splitting before OCSR.

Bad splits (2/21 vector candidates) are a crop-boundary defect: the cluster
bbox ends inside the neighbouring structure. They are left as-is this round so
the 10 good splits are not put at risk; a future fix should trim cluster bboxes
at whitespace/arrow boundaries rather than grow cluster radius.

## 4. Recall spot check — `mdpi-curcumin-2014` scheme pages

Structure-level count from page renders (4 pages, 14 structures):

| Page | Scheme | Structures visible | TP candidate crops | Usable (`single`/`good_split`) | Missed (FN) |
| --- | --- | --- | --- | --- | --- |
| p4 | Scheme 1 (Pabon synthesis) | 3 (acetylacetone, boron complex, curcumin) | 3 | 3 | 0 |
| p5 | Scheme 2 (tautomers/anions) | 5 (enol, keto, 3 anions) | 5 | 5 | 0 (+ 1 partial FP `a5`) |
| p6 | Scheme 3 (phenoxyl radicals) | 4 (curcumin + 3 radicals) | 4 | 2 | 0, but 2 `bad_split` crops |
| p8 | Scheme 4 (Michael adducts) | 2 | 2 | 2 | 0 |
| **Total** | | **14** | **14 (100%)** | **12 (85.7%)** | **0** |

In v0.2.0 both misses were vector crops containing **square brackets**
(boron complex `[ ... ]`, enol form with `[H3CO...]`/`[OCH3...]` site
brackets), producing `max_vertical_run_frac` 0.96 / 0.655 and hitting the
candidate detector's `dominant_axis_or_table_lines` rule. Corpus-wide, that
rule rejects 220 assets and only these 2 are chemical structures, so the global
threshold was kept.

**v0.2.1 fix:** `_vertical_lines_are_brackets()` in `candidate_detector.py`
now allows a long vertical run (≥ 55% of crop height, horizontal run still
< 55%) only when **every** such stroke is a square-bracket stroke: short
horizontal serifs (3 px … 25% of width) at both ends pointing the same way
(``[`` or ``]``), measured on a 480 px copy so small serifs survive. The global
`dominant_axis_or_table_lines` rule is unchanged for everything else. Corpus
check on all 327 assets: accepted candidates 111 → **113** (exactly `p4:a1` and
`p5:a0`), 0 lost, 0 new false positives; 220 axis-only rejections → 218.

Other curcumin figure pages (p10 complexes, p12 nanoparticle conjugate, p13/p14
nanoparticle schematics) were checked: the two real structures on p10 are
detected; p13/p14 rejected assets are colour nanoparticle schematics (correct
rejections).

## 5. Residual interleave pairs and gutter refinement

Two changes were made after sampling the 143 residual pairs from `a59e624`:

1. **Metric fix (`corpus_eval.py`).** A single `L→R` switch where no further
   same-side block follows is the normal "end of left column → top of right
   column" transition, not interleaving. Excluding it reduced the count
   **143 → 113** without touching the parser.
2. **Gutter detection fix (`pdf_parser.py`).** Three dense Nature
   Communications Methods pages (`natcomms-phd1-2020` p13,
   `natcomms-oridonin-2018` p10, `natcomms-ganoderma-2015` p10) were still
   classified `single_column`: their columns are not line-aligned, so clean
   12 pt bands are sparse and the dense-page `min_span` (0.15 × height)
   rejected an otherwise unambiguous gutter (phd1 p13 had 9 clean bands,
   oridonin p10 had 5). Dense `min_span` is now **0.07 × height** and the
   gutter search is restricted to the **central band 0.40–0.60 × width** (a
   table column gap at 0.35 × width on
   `mdpi-secondary-metabolites-2018` p17 had produced a false gutter when
   `min_span` alone was lowered).

| State | Parser two-column pages | Interleave pairs | Blocks |
| --- | --- | --- | --- |
| `a59e624` baseline | 110 / 210 | 143 | 7450 |
| + column-switch-aware metric | 110 / 210 | 113 | 7450 |
| + dense `min_span` 0.07 + central gutter search | **116 / 210** | **50** | **7134** |

Pages whose layout flipped (all verified by reading-order dump):

| Article | Page | Before → After | Effect |
| --- | --- | --- | --- |
| natcomms-phd1-2020 | 13 | single → two-column | Methods text now left-column-then-right; interleave 19 → 0; blocks 993 → 768 |
| natcomms-oridonin-2018 | 10 | single → two-column | Methods text ordered; interleave 21 → 0 |
| natcomms-ganoderma-2015 | 10 | single → two-column | body text ordered; interleave 12 → 0 |
| frontiers-liposomes-2015 | 13 | single → two-column | reference list ordered L→R |
| frontiers-3d-models-2018 | 3, 5 | single → two-column | two-column body text under full-width figure ordered L→R |
| frontiers-heavy-metals-2021 | 11 | single → two-column | two-column body text ordered L→R |
| frontiers-osteoporosis-2026 | 1 | two-column → single-column | title/abstract page was a false positive; now single-column |

Single-column regression unchanged: `mdpi-docking-2015` 716 blocks,
`mdpi-curcumin-2014` 544, `mdpi-secondary-metabolites-2018` 685 (identical to
the `a59e624` baseline), and no page of those three articles is classified
two-column.

### What the remaining 50 pairs are (sampled: oridonin p3/p7, ganoderma p3,
phd1 p3, spike p3, curcumin p5)

- Prose order was verified correct on every sampled page (all left-column
  prose blocks precede right-column prose blocks; full-width headers/captions
  stay spanning).
- Residual pairs come from **figure-panel label blocks** (chart axis ticks,
  gel-lane labels, significance asterisks, panel letters) that the block
  heuristic assigns L/R by x position inside multi-panel figures, plus
  **atom-label blocks in a full-width scheme** (`mdpi-curcumin-2014` p5, which
  the parser correctly classifies `single_column` but the block heuristic sees
  as multi-column).
- These are figure-content artefacts, not body-text reading-order errors. No
  further parser change is justified for the last ~50 pairs; they are recorded
  here as a known heuristic limitation.

## 6. Decisions

- **Keep** candidate detector thresholds and vector cluster parameters
  unchanged (global loosening would trade 2 FN for ~218 FP).
- **Adopted** the two low-risk fixes above (metric column-switch awareness;
  dense gutter `min_span` 0.07 + central gutter band), with the parser test
  suite and single-column regression green.
- **Next (done, see [`ocsr-real-crops-decimer.md`](ocsr-real-crops-decimer.md)):**
  DECIMER 3.0.0 was run on the 72 OCSR-usable crops (59 raster + 13 vector,
  10 of them `good_split` from Schemes 1–4): RDKit-valid 71/72, reference exact
  4/5, vector `good_split` 8/10 correct, raster visual sample 9/12 correct,
  latency mean 1.78 s, peak RSS 1540 MB. Remaining work: fix the 2 `bad_split`
  bbox trims and the bracket-induced 2 FN if a larger benchmark shows they
  matter; add the optional `--profile ocsr-decimer` sidecar and a post-OCSR
  sanity check.
