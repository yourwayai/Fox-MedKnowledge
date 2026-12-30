from __future__ import annotations

import uuid

from app.adapters.ocsr.base import OCSRResult
from app.models import ChemicalStructure
from app.services.chemistry.candidate_detector import CandidateDecision
from app.services.chemistry.sanity import (
    MAX_SANITY_SMILES_LENGTH,
    build_context_text,
    check_structure_sanity,
)
from app.services.chemistry.structures import (
    build_structure_draft,
    correct_structure_smiles,
    revalidate_structure,
)

# Real DECIMER 3.0.0 outputs from the open-access crop evaluation (2026-12-30).
CURCUMIN_CU_SMILES = "COC1=CC(=CC=C1O)/C=C/C(=C/C(=O)/C=C/C2=CC=C(C(=C2)OC)O)/O.[Cu]"
CURCUMIN_WILDCARD_SMILES = "COC1=CC(=CC=C1O)/C=C/C(=C/C(=O)CC(C2=CC=C(C(=C2)OC)O)*)/O"
CURCUMIN_TRIANION_SMILES = "COC1=CC(=CC=C1[O-])/C=C/C(=C/C(=O)/C=C/C2=CC=C(C(=C2)OC)[O-])/[O-]"
PHENOXYL_RADICAL_SMILES = "[O]c1cc(/C=C/C(=O)CC(=O)/C=C/c2cc(OC)c(O)cc2)ccc1OC"
SILICATE_OLIGOMER_SMILES = (
    "COc1cc(/C=C/C(=O)/C=C(/C=C/c2ccc(O)c(OC)c2)O[Si]2([O-])O[Si]([O-])"
    "(OC(=C\\C(=O)/C=C/c3ccc(O)c(OC)c3)/C=C/c3ccc(O)c(OC)c3)O[Si]3([O-])"
    "O[Si]([O-])(O2)O[Si]2([O-])O[Si]([O-])(OC(=C\\C(=O)/C=C/c4ccc(O)c(OC)c4)"
    "/C=C/c4ccc(O)c(OC)c4)O[Si]([O-])(OC(=C\\C(=O)/C=C/c4ccc(O)c(OC)c4)"
    "/C=C/c4ccc(O)c(OC)c4)O[Si]([O-])(O2)O3)ccc1O"
)
CISPLATIN = "N[Pt](N)(Cl)Cl"
ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"


def _codes(report) -> dict[str, str]:
    return {finding.code: finding.severity for finding in report.findings}


class _FakeProvider:
    name = "fake-ocsr"

    def __init__(self, raw_smiles: str, *, score: float | None = None) -> None:
        self.raw_smiles = raw_smiles
        self.score = score

    def is_available(self) -> bool:
        return True

    def recognize(self, image_bytes: bytes) -> OCSRResult:  # noqa: ARG002
        return OCSRResult(
            raw_smiles=self.raw_smiles,
            engine=self.name,
            engine_version="0.1",
            score=self.score,
        )


def _decision() -> CandidateDecision:
    return CandidateDecision(
        is_candidate=True,
        score=0.9,
        reasons=["line_drawing_on_light_background"],
        metrics={},
    )


def _structure(raw_smiles: str | None) -> ChemicalStructure:
    return ChemicalStructure(
        id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        page_id=uuid.uuid4(),
        asset_id=uuid.uuid4(),
        ocsr_engine="decimer",
        raw_smiles=raw_smiles,
        corrected_smiles=None,
        validation_status="valid",
        validation_details={},
        user_corrected=False,
    )


def test_clean_structures_produce_no_findings():
    for smiles in (ASPIRIN, "C[C@H](N)C(=O)O", "Cn1cnc2c1c(=O)n(C)c(=O)n2C"):
        report = check_structure_sanity(smiles)
        assert report.checked is True
        assert report.findings == []
        assert report.warnings == []
        assert report.requires_review is False


def test_invalid_smiles_is_left_to_the_rdkit_validator():
    report = check_structure_sanity("C1CC")
    assert report.checked is False
    assert report.findings == []
    assert report.requires_review is False
    assert check_structure_sanity(None).checked is False


def test_hallucinated_copper_without_context_requires_review():
    # Regression: DECIMER invented ".[Cu]" on a curcumin crop (p6:a2).
    report = check_structure_sanity(CURCUMIN_CU_SMILES, context_text="Scheme 3. Curcumin radical")
    assert report.requires_review is True
    finding = next(item for item in report.findings if item.code == "metal_atom")
    assert finding.severity == "review"
    assert finding.details == {"element": "Cu", "mentioned": False}
    assert "Cu" in finding.message
    assert any("Metal atom Cu" in warning for warning in report.warnings)
    # "Curcumin" must not be treated as mentioning copper.
    assert report.requires_review is True


def test_metal_mentioned_in_text_is_only_a_warning():
    by_name = check_structure_sanity(
        CISPLATIN, context_text="Figure 2. Structure of cisplatin (a platinum drug)."
    )
    assert _codes(by_name) == {"metal_atom": "warning"}
    assert by_name.requires_review is False
    by_symbol = check_structure_sanity(
        CURCUMIN_CU_SMILES, context_text="Cu(II) complex of curcumin"
    )
    assert _codes(by_symbol) == {"metal_atom": "warning"}
    assert by_symbol.requires_review is False
    # No context at all counts as "not mentioned".
    assert check_structure_sanity(CISPLATIN).requires_review is True


def test_wildcard_placeholder_requires_review():
    # Regression: DECIMER returned a dummy "*" atom for the protein adduct (p8:a0).
    report = check_structure_sanity(CURCUMIN_WILDCARD_SMILES, context_text="Scheme 4.")
    assert report.requires_review is True
    finding = next(item for item in report.findings if item.code == "wildcard_atom")
    assert finding.severity == "review"
    assert finding.details == {"wildcard_count": 1}


def test_radical_electrons_are_flagged_for_review():
    report = check_structure_sanity(PHENOXYL_RADICAL_SMILES)
    finding = next(item for item in report.findings if item.code == "radical_electron")
    assert finding.severity == "review"
    assert report.requires_review is True


def test_charge_severity_scales_with_magnitude():
    # A trianion (real curcumin Scheme 2 crop) is a warning, not a review blocker.
    trianion = check_structure_sanity(CURCUMIN_TRIANION_SMILES)
    assert _codes(trianion) == {"charged_species": "warning"}
    assert trianion.requires_review is False
    # The -8 silicate oligomer hallucination (p12:a0) is review-level.
    oligomer = check_structure_sanity(SILICATE_OLIGOMER_SMILES)
    assert _codes(oligomer) == {"charged_species": "review"}
    assert oligomer.requires_review is True
    finding = next(item for item in oligomer.findings if item.code == "charged_species")
    assert finding.details == {"net_charge": -8}


def test_unusually_long_smiles_requires_review():
    report = check_structure_sanity("C" * (MAX_SANITY_SMILES_LENGTH + 50))
    assert _codes(report) == {"long_smiles": "review"}
    assert report.requires_review is True


def test_build_context_text_merges_caption_and_page_text():
    assert build_context_text(None, None) is None
    assert build_context_text("  ", "") is None
    assert build_context_text("Figure 1. Copper complex", "page body") == (
        "Figure 1. Copper complex\npage body"
    )


def test_structure_draft_escalates_review_for_suspicious_ocsr_output():
    draft = build_structure_draft(
        page_number=1,
        asset_id=uuid.uuid4(),
        image_png=b"png",
        decision=_decision(),
        provider=_FakeProvider(CURCUMIN_CU_SMILES),
        context_text="Scheme 3. Curcumin radical chemistry",
    )
    assert draft.validation_status == "needs_review"
    assert draft.validation_details["sanity"]["requires_review"] is True
    assert any("Metal atom Cu" in warning for warning in draft.validation_details["warnings"])
    assert any(
        finding["code"] == "metal_atom"
        for finding in draft.validation_details["sanity"]["findings"]
    )

    # When the caption/page text mentions the metal, the structure stays valid.
    mentioned = build_structure_draft(
        page_number=1,
        asset_id=uuid.uuid4(),
        image_png=b"png",
        decision=_decision(),
        provider=_FakeProvider(CISPLATIN),
        context_text="Figure 1. Cisplatin structure",
    )
    assert mentioned.validation_status == "valid"
    assert mentioned.validation_details["sanity"]["requires_review"] is False
    assert mentioned.validation_details["sanity"]["findings"][0]["severity"] == "warning"


def test_revalidate_escalates_raw_output_but_trusts_user_corrections():
    structure = _structure(CURCUMIN_CU_SMILES)
    revalidate_structure(structure, context_text="Scheme 3. Curcumin")
    assert structure.validation_status == "needs_review"
    assert structure.validation_details["sanity"]["requires_review"] is True

    # A user correction is recorded with sanity findings but not forced to needs_review.
    correct_structure_smiles(
        structure,
        smiles=CURCUMIN_CU_SMILES,
        note="manual",
        context_text="Scheme 3. Curcumin",
    )
    assert structure.user_corrected is True
    assert structure.validation_status == "uncertain"
    assert structure.validation_details["sanity"]["requires_review"] is True

    # Fixing the SMILES clears the sanity findings and warnings.
    correct_structure_smiles(structure, smiles=ASPIRIN, context_text="Scheme 3. Curcumin")
    assert structure.validation_status == "valid"
    assert structure.validation_details["sanity"]["findings"] == []
    assert not any("Metal atom" in warning for warning in structure.validation_details["warnings"])
