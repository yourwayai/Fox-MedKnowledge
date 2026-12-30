# Open-Access Literature Baseline Report

- Generated: 2026-12-30T05:49:30.521707+00:00
- Manifest: `docs/evaluation/open-oa-corpus.yaml`
- Parser: `pdfplumber-0.11.11` (render DPI 108)
- Documents: 12 (failed: 0), pages: 210

## Aggregate Signals

| Metric | Value |
| --- | --- |
| Parse time P50 / P95 / max (s) | 1.6342 / 2.2143 / 2.3509 |
| Peak RSS P50 / P95 / max (MB) | 249.45 / 277.845 / 280.1 |
| Parser-detected two-column pages | 110 / 210 |
| Block-heuristic multi-column pages | 101 / 210 (48.1%) |
| Adjacent column-interleave pairs | 143 |
| Raster assets extracted | 327 |
| Chemical candidates detected | 111 |
| Documents with zero raster assets | none |
| Documents with zero candidates | plosone-tcm-database-2011 |
| Invalid/out-of-page bboxes | 0 |
| Empty-text pages | 0 |

## Per-Document Results

| Article | Pages | Time (s) | Peak RSS (MB) | Blocks | Chars | Assets | Candidates | Multi-col pages | Interleave pairs | Bbox invalid |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mdpi-docking-2015 | 38 | 2.1026 | 254.0 | 716 | 105134 | 22 | 15 | 0 | 0 | 0 |
| mdpi-curcumin-2014 | 22 | 1.4359 | 222.9 | 544 | 69672 | 21 | 17 | 1 | 8 | 0 |
| mdpi-secondary-metabolites-2018 | 26 | 1.8841 | 263.0 | 685 | 72461 | 65 | 61 | 5 | 0 | 0 |
| frontiers-liposomes-2015 | 13 | 1.5056 | 246.0 | 427 | 79038 | 2 | 2 | 10 | 4 | 0 |
| frontiers-3d-models-2018 | 14 | 1.6527 | 252.9 | 478 | 87776 | 3 | 1 | 9 | 3 | 0 |
| frontiers-heavy-metals-2021 | 19 | 1.6157 | 280.1 | 565 | 109299 | 5 | 3 | 13 | 4 | 0 |
| frontiers-osteoporosis-2026 | 15 | 2.3509 | 276.0 | 374 | 92453 | 4 | 1 | 10 | 0 | 0 |
| plosone-tcm-database-2011 | 5 | 0.3507 | 150.6 | 123 | 16968 | 10 | 0 | 3 | 3 | 0 |
| natcomms-oridonin-2018 | 12 | 1.3375 | 201.6 | 779 | 54583 | 50 | 2 | 10 | 34 | 0 |
| natcomms-ganoderma-2015 | 19 | 1.9241 | 255.4 | 1277 | 88170 | 66 | 2 | 16 | 27 | 0 |
| natcomms-phd1-2020 | 15 | 2.0941 | 245.6 | 993 | 80714 | 53 | 3 | 14 | 39 | 0 |
| natcomms-spike-2020 | 12 | 1.3786 | 223.7 | 489 | 58697 | 26 | 4 | 10 | 21 | 0 |

## Candidate Detection Labels

No manual labels supplied yet. Candidate crops/keys are listed in the JSON report and `open-oa-candidates.jsonl` for manual review (precision/recall require labels).

## Signals for v0.2.0 Prioritization

- Zero/low raster assets in some documents point to vector-drawn figures/structures that `pdfplumber.images` does not extract; this is a primary candidate-detection gap.
- Multi-column interleave pairs flag pages where block order may alternate between columns; sample those pages for reading-order review.
- Peak RSS and parse time identify long reviews that stress the worker; consider pypdfium2 fast pre-scan/page rendering if needed.
- Invalid bbox count is an automatic ADR-0002 sanity check; visual fit still requires manual spot checks.
