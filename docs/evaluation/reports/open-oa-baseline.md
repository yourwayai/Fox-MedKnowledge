# Open-Access Literature Baseline Report

- Generated: 2026-12-30T09:26:00.703082+00:00
- Manifest: `docs/evaluation/open-oa-corpus.yaml`
- Parser: `pdfplumber-0.11.11` (render DPI 108)
- Documents: 12 (failed: 0), pages: 210

## Aggregate Signals

| Metric | Value |
| --- | --- |
| Parse time P50 / P95 / max (s) | 1.5178 / 2.1178 / 2.2228 |
| Peak RSS P50 / P95 / max (MB) | 249.35 / 277.38 / 279.8 |
| Parser-detected two-column pages | 116 / 210 |
| Block-heuristic multi-column pages | 103 / 210 (49.0%) |
| Adjacent column-interleave pairs | 50 |
| Raster assets extracted | 245 |
| Vector assets extracted | 82 |
| Chemical candidates detected | 113 |
| Documents with zero raster assets | none |
| Documents with zero candidates | plosone-tcm-database-2011 |
| Invalid/out-of-page bboxes | 0 |
| Empty-text pages | 0 |

## Per-Document Results

| Article | Pages | Time (s) | Peak RSS (MB) | Blocks | Chars | Assets | Candidates | Multi-col pages | Interleave pairs | Bbox invalid |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mdpi-docking-2015 | 38 | 1.9402 | 253.9 | 716 | 105134 | 22 | 15 | 0 | 0 | 0 |
| mdpi-curcumin-2014 | 22 | 1.2761 | 222.8 | 544 | 69672 | 21 | 19 | 1 | 7 | 0 |
| mdpi-secondary-metabolites-2018 | 26 | 1.7268 | 265.2 | 685 | 72461 | 65 | 61 | 5 | 0 | 0 |
| frontiers-liposomes-2015 | 13 | 1.4187 | 245.6 | 443 | 79022 | 2 | 2 | 11 | 0 | 0 |
| frontiers-3d-models-2018 | 14 | 1.5529 | 253.1 | 479 | 87775 | 3 | 1 | 9 | 0 | 0 |
| frontiers-heavy-metals-2021 | 19 | 1.4827 | 279.8 | 566 | 109298 | 5 | 3 | 14 | 0 | 0 |
| frontiers-osteoporosis-2026 | 15 | 2.2228 | 275.4 | 388 | 92439 | 4 | 1 | 10 | 0 | 0 |
| plosone-tcm-database-2011 | 5 | 0.3402 | 150.6 | 123 | 16968 | 10 | 0 | 3 | 2 | 0 |
| natcomms-oridonin-2018 | 12 | 1.2923 | 201.3 | 766 | 54596 | 50 | 2 | 10 | 8 | 0 |
| natcomms-ganoderma-2015 | 19 | 1.8451 | 255.1 | 1172 | 88275 | 66 | 2 | 16 | 11 | 0 |
| natcomms-phd1-2020 | 15 | 2.0319 | 245.1 | 768 | 80939 | 53 | 3 | 14 | 5 | 0 |
| natcomms-spike-2020 | 12 | 1.3376 | 223.9 | 484 | 58702 | 26 | 4 | 10 | 17 | 0 |

## Candidate Detection Labels

- Labeled candidates: 113 / 113
- Precision: 0.7611 (TP=86, FP=27)
- Recall: None (expected chemical total=None)
- False-positive categories: {'pathway': 4, 'mixed_figure': 5, 'partial_molecule': 1, 'schematic': 7, 'decorative': 2, 'photo': 3, 'other': 2, 'bar_chart': 1, 'plot': 2}
- OCSR-usable single-molecule crops (single + good_split): 74 (precision 0.6549)
- Split quality: {'multi_panel': 10, 'good_split': 11, 'single': 63, 'bad_split': 2}
- Source `raster`: 69/90 TP (precision 0.7667), FP categories {'pathway': 4, 'mixed_figure': 5, 'decorative': 1, 'schematic': 5, 'photo': 3, 'bar_chart': 1, 'plot': 2}
- Source `vector`: 17/23 TP (precision 0.7391), FP categories {'partial_molecule': 1, 'schematic': 2, 'decorative': 1, 'other': 2}

## Signals for v0.2.0 Prioritization

- Zero/low raster assets in some documents point to vector-drawn figures/structures that `pdfplumber.images` does not extract; this is a primary candidate-detection gap.
- Multi-column interleave pairs flag pages where block order may alternate between columns; sample those pages for reading-order review.
- Peak RSS and parse time identify long reviews that stress the worker; consider pypdfium2 fast pre-scan/page rendering if needed.
- Invalid bbox count is an automatic ADR-0002 sanity check; visual fit still requires manual spot checks.
