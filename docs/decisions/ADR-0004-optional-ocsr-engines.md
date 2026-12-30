# ADR-0004: Optional OCSR Engines (DECIMER / MolScribe) Isolation Policy

- **Status:** Proposed — isolation policy accepted; engines disabled by default and license verification still pending before any enablement
- **Date:** 2026-12-30

## Context

Sprint 3 adds chemical structure recognition. RDKit (BSD-3-Clause) is a light,
Apache-2.0-compatible core dependency and handles SMILES validation, descriptor
calculation and 2D SVG rendering. Real Optical Chemical Structure Recognition
(OCSR) engines are different: DECIMER is tied to TensorFlow and MolScribe to
PyTorch, both ship large pretrained weights, and their code and weight licenses
must be verified separately before redistribution. Bundling either engine (or
its weights) into the core backend image would bloat the image, complicate
Linux native dependencies, and put the Apache-2.0 license position at risk.

## Decision

1. **The core backend image ships no OCSR engine and no model weights.** The
   default provider is `DisabledOCSRProvider` (`OCSR_ENGINE=disabled`), which
   reports capability unavailable and lets users enter/correct SMILES manually.
2. **OCSR adapters are import-safe and optional.** `app/adapters/ocsr/optional.py`
   imports TensorFlow/PyTorch-backed packages only inside `recognize()`; packages
   live in optional extras (`ocsr-decimer`, `ocsr-molscribe`) and are never
   installed by the core `pip install .` used by `backend/Dockerfile`.
3. **Failure isolation.** PDF parsing always classifies candidates and creates
   structure rows. If an engine is missing, misconfigured or raises, the pipeline
   records a warning and `needs_review` instead of failing the parse job; low
   confidence scores are also flagged `needs_review`.
4. **Configuration:** `OCSR_ENGINE=disabled|decimer|molscribe`,
   `OCSR_MODEL_PATH` (local weights path, required by MolScribe) and
   `OCSR_DEVICE=cpu|gpu`. Weights are never downloaded automatically at runtime.
5. **License verification checklist (must be completed before enabling or
   distributing an engine):**
   - DECIMER: verify the code repository license and the pretrained weight
     license/terms, plus TensorFlow and transitive dependencies; record findings
     here and in `THIRD_PARTY_LICENSES/`.
   - MolScribe: verify the code repository license and pretrained weight
     license/terms, plus PyTorch and transitive dependencies; record findings
     here and in `THIRD_PARTY_LICENSES/`.
   - Confirm no weights are committed to the repository or baked into images.
   - Only then change an engine from experimental/disabled to a supported option.
6. **Hardware guidance:** CPU inference is possible for single crops but slow
   and memory-hungry for batch processing; a GPU is recommended when processing
   many figures. Document image/model size and memory needs in deployment docs
   once measured.
7. **Evaluation (S3-6, second segment):** build a small evaluation set from
   clearly licensed/open or synthetic samples and score OCSR with RDKit
   normalized molecular graph matching (InChIKey / canonical graph comparison)
   with stereochemistry reported separately — never plain SMILES string equality.
   The current wrappers have not yet been validated against real weights.

## Consequences

- The core image stays light and Apache-2.0 compatible; RDKit is the only core
  chemistry dependency.
- OCSR remains genuinely pluggable: enabling an engine is an explicit operator
  choice with its own dependency/license/hardware burden.
- Until an engine is installed and verified, the product still delivers a usable
  workflow: heuristic candidate pins → manual SMILES entry → RDKit validation,
  SVG preview and review drawer.
