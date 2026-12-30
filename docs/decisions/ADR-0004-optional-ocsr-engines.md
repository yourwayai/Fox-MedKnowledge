# ADR-0004: Optional OCSR Engines (DECIMER / MolScribe) Isolation Policy

- **Status:** Accepted — isolation policy in effect; code and weight licenses verified 2026-12-30; engines remain disabled by default (opt-in extras only)
- **Date:** 2026-12-30

## Context

Sprint 3 adds chemical structure recognition. RDKit (BSD-3-Clause) is a light,
Apache-2.0-compatible core dependency and handles SMILES validation, descriptor
calculation and 2D SVG rendering. Real Optical Chemical Structure Recognition
(OCSR) engines are different: DECIMER (ONNX Runtime by default in 3.0.0, with
optional TensorFlow/PyTorch backends) and MolScribe (PyTorch) ship large
pretrained weights, and their code and weight licenses must be verified
separately before redistribution. Bundling either engine (or
its weights) into the core backend image would bloat the image, complicate
Linux native dependencies, and put the Apache-2.0 license position at risk.

## Decision

1. **The core backend image ships no OCSR engine and no model weights.** The
   default provider is `DisabledOCSRProvider` (`OCSR_ENGINE=disabled`), which
   reports capability unavailable and lets users enter/correct SMILES manually.
2. **OCSR adapters are import-safe and optional.** `app/adapters/ocsr/optional.py`
   imports the ML runtime only inside `recognize()`; packages live in optional
   extras (`ocsr-decimer==3.0.0`, `ocsr-molscribe` pinned to a git commit) and
   are never installed by the core `pip install .` used by `backend/Dockerfile`.
3. **Failure isolation.** PDF parsing always classifies candidates and creates
   structure rows. If an engine is missing, misconfigured or raises, the pipeline
   records a warning and `needs_review` instead of failing the parse job; low
   confidence scores are also flagged `needs_review`.
4. **Configuration:** `OCSR_ENGINE=disabled|decimer|molscribe|http`,
   `OCSR_MODEL_PATH` (local weights path, required by MolScribe),
   `OCSR_DEVICE=cpu|gpu`, and for the HTTP sidecar mode `OCSR_SIDECAR_URL`,
   `OCSR_SIDECAR_TOKEN` (optional shared token) and
   `OCSR_SIDECAR_TIMEOUT_SECONDS` (default 30 s). Weights are never downloaded
   automatically at runtime.
5. **License verification (completed 2026-12-30):**

   | Component | Code license | Weight license | Sources (checked 2026-12-30) |
   | --- | --- | --- | --- |
   | DECIMER (package `decimer==3.0.0`) | MIT (© 2021 Kohulan Rajan) | DECIMER 3 default/`v3`: **MIT**; `v2`: CC BY 4.0; `v3-nc`: CC BY-NC-SA 4.0 (non-commercial — do not enable in default/commercial deployments) | GitHub `Kohulan/DECIMER-Image_Transformer` (API `license: mit`, LICENSE file, default branch `master`, commit `028b1e4159d0b5dcf5b3696656ede76a128e2fd9` on 2026-12-30); PyPI `decimer` 3.0.0 metadata (`License: MIT`, Python >= 3.11, 2026-12-29); README license table and model download notes |
   | MolScribe | MIT (© 2022 Yujie Qian); PyPI `MolScribe==1.1.1` (2023-04-06) also MIT | MIT (HuggingFace model card `license: mit`) | GitHub `thomas0809/MolScribe` (API `license: mit`, LICENSE file, default branch `main`, commit `7296a30413eb55436702011efdff78131f66d162` on 2026-12-30); HuggingFace `yujieq/MolScribe` (`cardData.license: mit`, model sha `a0189776b7415b82795c7ee81eed311bf5c8724b`, checkpoints `swin_base_char_aux_1m*.pth`) |

   - DECIMER 3 model weights (~790 MB zip, ONNX runtime on CPU by default) are
     downloaded from Zenodo on first use and SHA-256 checked; `import DECIMER`
     downloads nothing. `decimer[tf]` is only needed for DECIMER 2 TensorFlow
     models; `decimer[torch]` enables the PyTorch backend.
   - MolScribe weights are not downloaded automatically: operators must fetch a
     checkpoint from HuggingFace and point `OCSR_MODEL_PATH` at it.
   - No model weights are committed to this repository or baked into images.
   - Transitive dependencies (ONNX Runtime / PyTorch / Pillow / RDKit etc.) must
     be reviewed again when bumping engine versions or building release images.
   - **Supply chain:** the MolScribe extra is pinned to the commit SHA above
     (no floating branch). `tool.hatch.metadata.allow-direct-references = true`
     is required for that VCS extra; if the backend is ever published to PyPI,
     remove the VCS extra from package metadata and document the install command
     in deployment docs instead (PyPI rejects direct VCS references in
     published metadata).
   - Only after these checks may an engine be promoted from opt-in/experimental
     to a supported default.
6. **Hardware guidance & measured CPU baseline:** see the benchmark section
   below. CPU inference works for single crops but a GPU is recommended for
   batch processing.
7. **Evaluation (S3-6):** the synthetic baseline and layered RDKit graph
   matching harness live in `examples/evaluation/` and
   `backend/app/services/chemistry/evaluation.py` (first-14-char InChIKey for
   connectivity, full 27-char InChIKey for stereo-exact matching, plus
   candidate-detection precision/recall). Plain SMILES string equality is never
   used.

## CPU Benchmark (measured 2026-12-30)

Environment: macOS arm64 (Apple Silicon), Python 3.12, `decimer==3.0.0`
(default ONNX Runtime CPU backend), input = RDKit-rendered aspirin 400×300 PNG
(`/tmp/aspirin_rdkit.png`, same rendering used for the synthetic evaluation set).

| Engine | Environment | Input | Result | Latency | Peak RSS |
| --- | --- | --- | --- | --- | --- |
| DECIMER 3.0.0 (default ONNX CPU) | macOS arm64, Python 3.12, CPU | RDKit aspirin 400×300 PNG, **first call** | `CC(=O)OC1=C(C=CC=C1)C(=O)O` | 447.5 s (includes one-time 749 MB `decimer_v3_onnx.zip` download from Zenodo at ~1.8 MB/s + model load + inference) | ~1.32 GB |
| DECIMER 3.0.0 via `DecimerOCSRProvider` | same, weights cached (fresh process) | RDKit aspirin 400×300 PNG | `CC(=O)OC1=C(C=CC=C1)C(=O)O` (engine_version `3.0.0`, no warnings) | 1.60 s | 1.37 GB |
| DECIMER 3.0.0 evaluation harness | same, 6 synthetic RDKit depictions | aspirin, alanine, caffeine, ibuprofen, paracetamol, glucose | RDKit parse 6/6; connectivity (InChIKey-14) 6/6; exact InChIKey-27 6/6 (both chiral samples exact) | 0.68–1.48 s per image | ~1.37 GB |
| MolScribe (main `7296a30`) | not measured in this environment | — | — | pending (checkpoint `swin_base_char_aux_1m.pth` ≈ 1.13 GB from HuggingFace + PyTorch install; expected heavier CPU inference than DECIMER) | pending |

Notes:
- DECIMER 3 weights are cached under `$PYSTOW_HOME/DECIMER-V3/`
  (`~/.data/DECIMER-V3/`); set `DECIMER_MODEL_DIR` to a pre-populated directory
  for offline deployments (the package then performs no network access).
  `import DECIMER` downloads nothing; only the first `predict_SMILES` call
  downloads/verifies the model.
- The 6/6 synthetic score reflects clean, RDKit-rendered depictions, not real
  scanned/pharmacopoeia PDFs; real-world accuracy still needs an open-licensed
  PDF evaluation set (add samples to `examples/evaluation/manifest.jsonl` after
  verifying their licenses).
- MolScribe weights should be fetched once into `OCSR_MODEL_PATH` before
  enabling; measure CPU latency/RSS on the deployment target before promoting
  it from experimental.

## Post-OCSR Sanity Checks (v0.2.0, 2026-12-30)

RDKit sanitisation only proves the SMILES is syntactically valid. On real
open-access crops DECIMER produced chemistry-level errors that RDKit accepts
(an invented `[Cu]` counter-ion, a wildcard `*` placeholder for a protein
adduct, a dropped phenoxyl radical, a -8 charged silicate oligomer). The
engine-agnostic post-check in `app/services/chemistry/sanity.py` runs after
RDKit on every OCSR result (and on revalidation) and returns structured
findings (`code`, `severity`, `message`) surfaced as `sanity_findings` in the
structures API and in the structure drawer:

- `metal_atom`: metal atom detected. If the asset caption or page text does not
  mention the element symbol/name, severity is `review` (forces `needs_review`);
  if mentioned, `warning`.
- `wildcard_atom`: placeholder `*` atom → `review` (incomplete structure).
- `radical_electron`: unpaired electrons on non-metal atoms → `review` (OCSR
  handling of radicals is unreliable; radical *loss* cannot be detected from
  the output alone).
- `charged_species`: net formal charge |q| ≥ 4 → `review`, 1–3 → `warning`.
- `uncommon_element`: elements outside common organic chemistry → `warning`.
- `long_smiles`: > 600 characters → `review` (degenerate/polymeric output).

`review` findings downgrade raw OCSR output from `valid`/`uncertain` to
`needs_review`; user corrections are trusted and only record findings as
warnings. No extra dependencies are required (RDKit only).

## HTTP Sidecar Profile (v0.2.0, 2026-12-30)

For self-hosted deployments the recommended way to enable DECIMER is the
optional Compose profile `ocsr-decimer`, not installing the ML extra into the
worker image:

- **Service:** `backend/Dockerfile.ocsr` builds a separate image with
  `pip install ".[ocsr-decimer]"` (Python 3.12, `libgomp1`/`libgl1` etc.) that
  runs `uvicorn app.ocsr_sidecar.app:app` (a tiny FastAPI app exposing
  `GET /health` with `model_loaded`, `POST /warmup` and `POST /recognize` with
  a base64 image, 8 MB cap and an optional `X-OCSR-Token` header). The model
  stays loaded between requests. A one-shot `ocsr-decimer-warmup` Compose
  service runs `python -m app.ocsr_sidecar.warmup` on startup so the ~3 min
  first-time weight download/load does not hit the worker's 30 s default
  timeout; `model_loaded` lets operators and scripts wait for readiness.
- **Worker side:** `OCSR_ENGINE=http` selects `HttpOCSRProvider`
  (`app/adapters/ocsr/http.py`), which posts crops to `OCSR_SIDECAR_URL` and
  converts timeouts/non-200/invalid JSON into `OCSRUnavailableError`, so the
  parse job degrades to `needs_review` instead of failing. `is_available()`
  only checks that the URL is configured and never blocks `/system`.
- **Resources:** measured peak RSS of the DECIMER process is ~1.5 GB; the
  Compose service sets `mem_limit: 4g` and documents a 3–4 GB budget. Weights
  (~790 MB zip, ~807 MB unpacked) download on first `/recognize` into the
  `ocsr_models` volume via `PYSTOW_HOME=/models` (`/models/DECIMER-V3/decimer_v3_onnx`);
  offline deployments pre-populate that folder or set `DECIMER_MODEL_DIR`
  (offline-only mode, never downloads). Verified on Linux x86_64: image
  ~1.2 GB, first call ~2 min 49 s including download, warm calls ~1.4–1.5 s.
  The default `api`/`worker` images stay free of TensorFlow/ONNX/RDKit-extra
  stacks.
- **CI policy:** the PR CI job runs only the protocol contract tests
  (`tests/test_ocsr_http.py`: mock HTTP server, timeout/503 degradation, token
  enforcement, sidecar app with a fake provider, and an in-process uvicorn
  round-trip). Building `Dockerfile.ocsr` is kept out of PR CI and lives in
  the manual/tag workflow `.github/workflows/ocsr-sidecar.yml`.

## Consequences

- The core image stays light and Apache-2.0 compatible; RDKit is the only core
  chemistry dependency.
- OCSR remains genuinely pluggable: enabling an engine is an explicit operator
  choice with its own dependency/license/hardware burden.
- Until an engine is installed and verified, the product still delivers a usable
  workflow: heuristic candidate pins → manual SMILES entry → RDKit validation,
  SVG preview and review drawer.
