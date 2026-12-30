# Open-Access Literature Baseline Report

- Generated: 2026-12-30T05:25:44.156097+00:00
- Manifest: `docs/evaluation/open-oa-corpus.yaml`
- Parser: `pdfplumber-0.11.11` (render DPI 108)
- Documents: 10 (failed: 0), pages: 257

## Aggregate Signals

| Metric | Value |
| --- | --- |
| Parse time P50 / P95 / max (s) | 1.9177 / 9.2475 / 14.149 |
| Peak RSS P50 / P95 / max (MB) | 295.5 / 748.31 / 906.8 |
| Multi-column pages | 19 / 257 (7.4%) |
| Adjacent column-interleave pairs | 449 |
| Raster assets extracted | 492 |
| Chemical candidates detected | 176 |
| Documents with zero raster assets | mdpi-curcumin-2014 |
| Documents with zero candidates | mdpi-curcumin-2014 |
| Invalid/out-of-page bboxes | 0 |
| Empty-text pages | 0 |

## Per-Document Results

| Article | Pages | Time (s) | Peak RSS (MB) | Blocks | Chars | Assets | Candidates | Multi-col pages | Interleave pairs | Bbox invalid |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mdpi-docking-2015 | 38 | 1.8463 | 324.6 | 716 | 105134 | 22 | 15 | 0 | 0 | 0 |
| mdpi-flavonoids-2021 | 16 | 1.9891 | 232.5 | 462 | 61725 | 120 | 11 | 0 | 0 | 0 |
| mdpi-nitrogen-2020 | 42 | 14.149 | 906.8 | 5204 | 219564 | 266 | 90 | 5 | 50 | 0 |
| mdpi-flavonoids-2022 | 24 | 3.2568 | 349.1 | 989 | 98338 | 70 | 53 | 4 | 69 | 0 |
| mdpi-curcumin-2014 | 22 | 1.019 | 231.9 | 544 | 69672 | 0 | 0 | 1 | 8 | 0 |
| mdpi-antibiotics-2023 | 54 | 3.1679 | 554.6 | 1238 | 222387 | 6 | 1 | 0 | 0 | 0 |
| frontiers-liposomes-2015 | 13 | 1.356 | 245.7 | 291 | 79174 | 1 | 1 | 1 | 4 | 0 |
| frontiers-3d-models-2018 | 14 | 1.487 | 256.5 | 383 | 87871 | 2 | 1 | 1 | 79 | 0 |
| frontiers-heavy-metals-2021 | 19 | 1.408 | 294.2 | 411 | 109453 | 4 | 3 | 0 | 0 | 0 |
| frontiers-osteoporosis-2026 | 15 | 2.0591 | 296.8 | 591 | 92236 | 1 | 1 | 7 | 239 | 0 |

## Candidate Detection Labels

No manual labels supplied yet. Candidate crops/keys are listed in the JSON report and `open-oa-candidates.jsonl` for manual review (precision/recall require labels).

## Signals for v0.2.0 Prioritization

- Zero/low raster assets in some documents point to vector-drawn figures/structures that `pdfplumber.images` does not extract; this is a primary candidate-detection gap.
- Multi-column interleave pairs flag pages where block order may alternate between columns; sample those pages for reading-order review.
- Peak RSS and parse time identify long reviews that stress the worker; consider pypdfium2 fast pre-scan/page rendering if needed.
- Invalid bbox count is an automatic ADR-0002 sanity check; visual fit still requires manual spot checks.
