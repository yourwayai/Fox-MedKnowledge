# Real-Crop OCSR Evaluation with DECIMER 3.0.0 (2026-12-30, v0.2.0; updated for v0.2.1)

First OCSR run on **real paper crops** instead of synthetic RDKit depictions:
the candidates labeled `is_chemical: true` with `split` in `{single, good_split}`
(see [`candidate-label-audit.md`](candidate-label-audit.md)), i.e. the
single-molecule crops a single-molecule OCSR engine can consume as-is.

- Engine: DECIMER 3.0.0 (`DecimerOCSRProvider`, default ONNX Runtime CPU backend),
  run in a separate Python 3.12 environment (`ocsr-decimer` extra; the core
  backend environment does not install it).
- Host: macOS arm64 (Apple Silicon), Python 3.12.13, CPU.
- Inputs: **74 crops** = 59 raster (`single`, mostly
  `mdpi-secondary-metabolites-2018` + 2 oridonin) + 15 vector (11 `good_split`
  from curcumin Schemes 1–4 + 4 `single` curcumin complexes/conjugates).
  Raster crops were rendered at page render DPI 108; vector cluster crops at
  216 DPI. (v0.2.0 evaluated 72 crops; the v0.2.1 bracket-stroke rule adds
  `p5:a0` enol curcumin and `p4:a1` boron complex.)
- Command: `python scripts/evaluate_ocsr_crops.py --references ../docs/evaluation/ocsr-references.yaml`
  (run with the OCSR-capable Python). Outputs:
  `ocsr-decimer-predictions.jsonl` (per-crop raw SMILES, canonical SMILES,
  formula, InChIKey, reference match, latency) and `ocsr-decimer-summary.json`.

## Aggregate results

| Scope | Crops | RDKit-valid | Empty | Reference exact | Latency mean / P50 / max (s) |
| --- | --- | --- | --- | --- | --- |
| All usable crops | 74 | **73 (98.6%)** | 0 | **5 / 6** | 1.76 / 1.01 / 9.89 |
| `raster` | 59 | 59 (100%) | 0 | — (no references yet) | 1.80 / 0.99 / 9.89 |
| `vector` | 15 | 14 (93.3%) | 0 | 5 / 6 | 1.62 / 1.03 / 5.87 |
| `single` | 63 | 62 (98.4%) | 0 | — | 1.86 / 0.99 / 9.89 |
| `good_split` (vector) | 11 | 11 (100%) | 0 | 5 / 6 | 1.19 / 1.02 / 3.27 |

Peak RSS of the DECIMER process: **1463 MB** (model load + 74 crops).
One invalid prediction: `mdpi-curcumin-2014:p10:a1` (mixed-ligand curcumin:metal
complex with L1–L4 labels) — DECIMER returned a degenerate repeated SMILES
string that RDKit cannot parse.

References: `docs/evaluation/ocsr-references.yaml` holds 6 unambiguous
structures from curcumin Schemes 1–4 (enol curcumin incl. `p5:a0`, keto
curcumin, acetylacetone); matching is full-InChIKey exact (standard InChI does
**not** merge keto/enol curcumin, so the reference SMILES must match the
tautomer drawn in the crop). 5/6 match exactly; the miss is `p6:a2` (enol
curcumin + hallucinated `[Cu]`, formula `C21H20CuO6`).

## Vector crops: 216 DPI cluster crops (15 crops, visually verified)

| Key | Split | Drawn structure (Scheme) | DECIMER result | Verdict |
| --- | --- | --- | --- | --- |
| `p4:a0` | good_split | enol curcumin (Scheme 1) | enol curcumin, InChIKey exact | correct |
| `p4:a1` | single | boron–acetylacetonate complex in brackets (Scheme 1, v0.2.1) | `CC1=CC(=[O+][B-]2(O1)OC(=CC(=[O+]2)C)C)C`, `C10H14BO4+` | plausible (dative O+–B− complex; charge state unverified) |
| `p4:a2` | good_split | 2,4-pentanedione (Scheme 1) | `CC(=O)CC(C)=O`, exact | correct |
| `p5:a0` | good_split | enol curcumin (Scheme 2, v0.2.1) | enol curcumin, exact | correct |
| `p5:a1` | good_split | curcumin monoanion (Scheme 2) | monoanion, `C21H19O6-` | correct |
| `p5:a2` | good_split | curcumin dianion (Scheme 2) | dianion, `C21H18O6-2` | correct |
| `p5:a3` | good_split | keto curcumin (Scheme 2) | keto curcumin, exact | correct |
| `p5:a4` | good_split | curcumin trianion (Scheme 2) | trianion, `C21H17O6-3` | correct |
| `p6:a2` | good_split | enol curcumin (Scheme 3) | enol curcumin **+ `[Cu]`** | wrong (hallucinated Cu) |
| `p6:a3` | good_split | curcumin phenoxyl radical (Scheme 3) | neutral keto curcumin | wrong (radical lost) |
| `p8:a0` | good_split | curcumin–protein Michael adduct (Scheme 4) | adduct with wildcard `*` at the protein bond, `C21H21*O6` | correct representation (dummy atom; no InChIKey) |
| `p8:a1` | good_split | enol curcumin (Scheme 4) | enol curcumin, exact | correct |
| `p10:a0` | single | 2:1 curcumin:metal complex | bis-curcumin complex with `*` metal site, `C42H40*O12` | plausible (dummy metal) |
| `p10:a1` | single | mixed-ligand curcumin:metal complex | degenerate SMILES → RDKit invalid | wrong |
| `p12:a0` | single | curcumin–silica nanoparticle conjugate | speculative `C84H76O42Si8-8` silicate oligomer | unverifiable / dubious |

**Vector `good_split` score: 9/11 correct** (including the protein adduct with a
wildcard attachment atom; 5/6 reference matches exact). The 2 errors are
chemistry-specific, not resolution-related: an invented counter-ion/metal and a
dropped radical. Single-molecule vector crops with explicit metal labels
(`p10:a1`), boron dative-bond complexes (`p4:a1`) or polymer/silica schematics
(`p12:a0`) are outside what DECIMER handles cleanly; a "chemistry sanity check"
(e.g. flag predictions that add metals or dummy atoms, or drop unpaired-electron/
charge information) is more valuable than higher DPI. The v0.2.1 bracket-stroke
rule recovered both previously missed crops: `p5:a0` is recognized exactly and
`p4:a1` yields a plausible dative-bond boron complex.

## Raster crops: visual accuracy sample (12 of 59)

All 59 raster crops produced RDKit-valid SMILES, so validity is **not** an
accuracy proxy. A 12-crop evenly spaced sample (11 secondary-metabolite
structures + oridonin) was compared side by side with RDKit renderings of the
predicted SMILES:

| Verdict | Count | Keys / notes |
| --- | --- | --- |
| correct | 9 | `p8:a0` (caffeic acid), `p8:a5`, `p10:a3`, `p11:a1` (acyclic terpene), `p13:a3`, `p13:a9` (betaine), `p16:a2` (flavonoid diglycoside), `p16:a7` (trichlorothiobenzamide), `natcomms-oridonin-2018:p3:a0` (oridonin) |
| wrong | 3 | `p5:a0` (flavonoid glycoside → unrelated sugar-acid ester), `p6:a4` (quinoline/lactone → extra fused benzene), `p17:a1` (limonene-like terpene → hydroxylated tert-butyl ring) |

Sample accuracy **9/12 (75%)**, 95% CI roughly 47–92% at n=12 — directionally
similar to the vector `good_split` result (9/11), not worse.

## What this means for the vector-vs-raster question

- The headline hypothesis ("216 DPI vector crops are much more accurate than
  ordinary bitmaps") is **not supported**: on these real crops both sources
  give roughly 75–82% correct structures on small samples, and RDKit validity
  is ~99% for both.
- The real value of vector extraction is **coverage and single-molecule
  isolation**: it found 21 assets / 19 candidates / 17 TP / 11 clean
  single-molecule crops in a 22-page review with **zero** raster assets, where
  DECIMER then recovered 9/11 molecules (including tautomers, three charge
  states, and a protein adduct as a wildcard structure).
- Remaining OCSR error modes on real crops: hallucinated fragments/metals,
  lost radicals/charges, and degenerate outputs on labelled complexes; these
  should drive a post-OCSR sanity filter and UI `needs_review` hints rather
  than more preprocessing.

## Limitations

- Only 6 crops have unambiguous reference SMILES (all vector); raster accuracy
  is a 12-crop visual sample, not a full ground-truth benchmark.
- Raster crops are at 108 DPI (evaluation render DPI); production workers may
  render at a different DPI, so absolute raster accuracy may shift slightly.
- MolScribe was not run (checkpoint not fetched in this environment).
- This evaluation used the local optional environment; the Docker Compose
  `--profile ocsr-decimer` sidecar (`OCSR_ENGINE=http`) was added afterwards.
  Its protocol is covered by `tests/test_ocsr_http.py`; the Linux x86_64 image
  (`backend/Dockerfile.ocsr`) was later built and run on a Docker host: image
  ~1.2 GB, `/health` OK, first `/recognize` ~2 min 49 s including the ~790 MB
  weight download, warm calls 1.4–1.5 s returning the enol curcumin SMILES.

## Next steps

1. Expand the reference set (paper compound tables) to replace the visual
   sample with a measured raster accuracy figure, and benchmark MolScribe
   against DECIMER (double-engine disagreement → `needs_review`).
2. Fix the 2 remaining `bad_split` vector crops (Scheme 3 crop boundaries).
3. Optional: `--profile ocr-*` sidecar for scanned documents; multi-document
   knowledge bases / AI-generated study cards.
