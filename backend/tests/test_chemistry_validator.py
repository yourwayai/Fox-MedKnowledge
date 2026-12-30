from __future__ import annotations

from decimal import Decimal

from app.services.chemistry.validator import (
    rdkit_version,
    render_svg,
    svg_cache_version,
    validate_smiles,
)

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
ALANINE = "C[C@H](N)C(=O)O"


def test_valid_smiles_computes_rdkit_descriptors():
    result = validate_smiles(ASPIRIN)
    assert result.status == "valid"
    assert result.valid is True
    assert result.canonical_smiles == ASPIRIN
    assert result.isomeric_smiles == ASPIRIN
    assert result.molecular_formula == "C9H8O4"
    assert result.molecular_weight == Decimal("180.15900")
    assert result.inchikey == "BSYNRYMUTXBXSQ-UHFFFAOYSA-N"
    assert result.inchi and result.inchi.startswith("InChI=1S/C9H8O4/")
    assert result.warnings == []
    assert result.details["rdkit_version"] == rdkit_version()
    assert result.details["fragments"] == 1
    assert result.details["has_stereochemistry"] is False


def test_stereochemistry_is_preserved_in_isomeric_smiles():
    result = validate_smiles(ALANINE)
    assert result.status == "valid"
    assert result.canonical_smiles == "CC(N)C(=O)O"
    assert result.isomeric_smiles == ALANINE
    assert result.details["has_stereochemistry"] is True
    assert result.inchikey == "QNAYBMKLOCPYGJ-REOHCLBHSA-N"


def test_invalid_smiles_is_reported_without_raising():
    for bad in ("C1CC", "not-a-smiles", "   "):
        result = validate_smiles(bad)
        assert result.status == "invalid"
        assert result.valid is False
        assert result.canonical_smiles is None
        assert result.warnings
    assert validate_smiles("C" * 2500).status == "invalid"


def test_salts_and_wildcards_are_marked_uncertain():
    salt = validate_smiles("CC(=O)[O-].[Na+]")
    assert salt.status == "uncertain"
    assert salt.valid is True
    assert salt.canonical_smiles == "CC(=O)[O-].[Na+]"
    assert salt.molecular_formula == "C2H3NaO2"
    assert salt.details["fragments"] == 2
    assert any("disconnected fragments" in warning for warning in salt.warnings)

    wildcard = validate_smiles("*c1ccccc1")
    assert wildcard.status == "uncertain"
    assert wildcard.valid is True
    assert wildcard.details["has_wildcard"] is True
    assert any("Wildcard/R-group" in warning for warning in wildcard.warnings)


def test_render_svg_produces_clean_vector_output_and_none_for_invalid():
    svg = render_svg(ASPIRIN, width=300, height=220)
    assert svg is not None
    assert svg.startswith("<svg")
    assert "<script" not in svg.lower()
    assert "width='300px'" in svg or "width=\"300px\"" in svg or "300" in svg
    assert render_svg("C1CC") is None
    assert render_svg("") is None
    assert render_svg(None) is None


def test_svg_cache_version_is_stable_and_smiles_specific():
    first = svg_cache_version(ASPIRIN)
    assert first == svg_cache_version(ASPIRIN)
    assert first != svg_cache_version(ALANINE)
    assert svg_cache_version(None) == "none"
