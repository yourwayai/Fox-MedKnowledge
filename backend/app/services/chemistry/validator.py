"""RDKit-backed SMILES validation, descriptor calculation and 2D SVG rendering.

RDKit is BSD-3-Clause (Apache-2.0 compatible) and part of the core chemical
loop. Rendering uses ``MolDraw2DSVG`` (pure vector output) so the backend image
does not need Cairo/X11 system libraries.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from rdkit import Chem, rdBase
from rdkit.Chem import Descriptors, rdMolDescriptors
from rdkit.Chem.Draw import rdMolDraw2D

MAX_SMILES_LENGTH = 2000
DEFAULT_SVG_WIDTH = 260
DEFAULT_SVG_HEIGHT = 200
MIN_SVG_SIZE = 120
MAX_SVG_SIZE = 800

_RDKIT_VERSION = Chem.rdBase.rdkitVersion


@dataclass
class ChemistryValidation:
    """Result of parsing/sanitizing a SMILES string with RDKit."""

    status: str  # valid | invalid | uncertain
    valid: bool
    smiles: str
    canonical_smiles: str | None = None
    isomeric_smiles: str | None = None
    inchi: str | None = None
    inchikey: str | None = None
    molecular_formula: str | None = None
    molecular_weight: Decimal | None = None
    warnings: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "valid": self.valid,
            "smiles": self.smiles,
            "canonical_smiles": self.canonical_smiles,
            "isomeric_smiles": self.isomeric_smiles,
            "inchi": self.inchi,
            "inchikey": self.inchikey,
            "molecular_formula": self.molecular_formula,
            "molecular_weight": (
                float(self.molecular_weight) if self.molecular_weight is not None else None
            ),
            "warnings": list(self.warnings),
            "details": dict(self.details),
        }


def _invalid(smiles: str, warning: str) -> ChemistryValidation:
    return ChemistryValidation(
        status="invalid",
        valid=False,
        smiles=smiles,
        warnings=[warning],
        details={"rdkit_version": _RDKIT_VERSION, "warnings": [warning]},
    )


def validate_smiles(smiles: str | None) -> ChemistryValidation:
    """Parse a SMILES string and compute RDKit descriptors.

    Status layering:
    - ``valid``: parsed and sanitized without caveats;
    - ``uncertain``: parsed, but contains disconnected fragments, wildcard /
      R-group atoms or other features outside the v0.1 accuracy scope;
    - ``invalid``: empty, too long or unparseable by RDKit.
    """
    raw = (smiles or "").strip()
    if not raw:
        return _invalid(raw, "SMILES is empty.")
    if len(raw) > MAX_SMILES_LENGTH:
        return _invalid(
            raw, f"SMILES exceeds the maximum length of {MAX_SMILES_LENGTH} characters."
        )

    try:
        with rdBase.BlockLogs():
            mol = Chem.MolFromSmiles(raw, sanitize=True)
    except Exception:  # noqa: BLE001 - RDKit can raise on pathological input
        mol = None
    if mol is None or mol.GetNumAtoms() == 0:
        return _invalid(raw, "RDKit could not parse or sanitize this SMILES.")

    warnings: list[str] = []
    with rdBase.BlockLogs():
        canonical = Chem.MolToSmiles(mol, canonical=True, isomericSmiles=False)
        isomeric = Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)
        formula = rdMolDescriptors.CalcMolFormula(mol)
        weight = Decimal(f"{Descriptors.MolWt(mol):.5f}")
        inchi: str | None = None
        inchikey: str | None = None
        try:
            inchi = Chem.MolToInchi(mol) or None
            if inchi:
                inchikey = Chem.InchiToInchiKey(inchi) or None
        except Exception:  # noqa: BLE001 - InChI generation is best-effort
            inchi = None
            inchikey = None
        fragments = len(Chem.GetMolFrags(mol))
        has_wildcard = any(atom.GetAtomicNum() == 0 for atom in mol.GetAtoms())
        has_stereochemistry = canonical != isomeric

    if fragments > 1:
        warnings.append(
            "Multiple disconnected fragments detected (salt, mixture or counter-ion); "
            "formula and weight refer to the whole input."
        )
    if has_wildcard:
        warnings.append(
            "Wildcard/R-group atoms (*) detected; Markush structures are outside the v0.1 "
            "accuracy scope."
        )
    if inchi is None:
        warnings.append("InChI/InChIKey could not be generated for this structure.")

    status = "uncertain" if warnings else "valid"
    details = {
        "rdkit_version": _RDKIT_VERSION,
        "warnings": warnings,
        "fragments": fragments,
        "atom_count": mol.GetNumAtoms(),
        "has_stereochemistry": has_stereochemistry,
        "has_wildcard": has_wildcard,
    }
    return ChemistryValidation(
        status=status,
        valid=True,
        smiles=raw,
        canonical_smiles=canonical,
        isomeric_smiles=isomeric,
        inchi=inchi,
        inchikey=inchikey,
        molecular_formula=formula,
        molecular_weight=weight,
        warnings=warnings,
        details=details,
    )


def render_svg(
    smiles: str | None,
    *,
    width: int = DEFAULT_SVG_WIDTH,
    height: int = DEFAULT_SVG_HEIGHT,
) -> str | None:
    """Render a SMILES string to a standalone SVG document, or ``None`` if invalid."""
    raw = (smiles or "").strip()
    if not raw:
        return None
    try:
        with rdBase.BlockLogs():
            mol = Chem.MolFromSmiles(raw, sanitize=True)
    except Exception:  # noqa: BLE001
        mol = None
    if mol is None or mol.GetNumAtoms() == 0:
        return None

    width = max(MIN_SVG_SIZE, min(MAX_SVG_SIZE, int(width)))
    height = max(MIN_SVG_SIZE, min(MAX_SVG_SIZE, int(height)))
    drawer = rdMolDraw2D.MolDraw2DSVG(width, height)
    try:
        drawer.drawOptions().setBackgroundColour((1.0, 1.0, 1.0, 1.0))
        with rdBase.BlockLogs():
            rdMolDraw2D.PrepareAndDrawMolecule(drawer, mol)
        drawer.FinishDrawing()
        svg = drawer.GetDrawingText()
    except Exception:  # noqa: BLE001 - rendering must never crash the API
        return None
    # Strip the XML prolog (RDKit declares iso-8859-1) and return a clean UTF-8 SVG.
    start = svg.find("<svg")
    return svg[start:] if start != -1 else svg


def svg_cache_version(smiles: str | None) -> str:
    """Short deterministic version token for cache-busting rendered SVG URLs."""
    if not smiles:
        return "none"
    return hashlib.sha1(smiles.strip().encode("utf-8")).hexdigest()[:10]


def rdkit_version() -> str:
    return _RDKIT_VERSION
