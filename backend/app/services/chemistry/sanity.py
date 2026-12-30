"""Post-OCSR structure sanity checks.

RDKit sanitisation only proves a SMILES string is syntactically valid. Real
DECIMER outputs on open-access crops showed chemistry-level failures that RDKit
happily accepts (e.g. an invented ``[Cu]`` counter-ion, wildcard ``*``
placeholders, dropped radicals, highly charged silicate oligomers). These checks
inspect the parsed molecule and return structured findings; review-level
findings force ``needs_review`` so the UI asks the user to compare against the
source crop.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from rdkit import Chem, rdBase

MAX_SANITY_SMILES_LENGTH = 600
HIGH_CHARGE_REVIEW_THRESHOLD = 4

# Metallic elements (alkali, alkaline earth, transition, post-transition,
# lanthanides, actinides). Metalloids such as B/Si/As are handled separately.
METALS = frozenset(
    {
        "Li",
        "Na",
        "K",
        "Rb",
        "Cs",
        "Fr",
        "Be",
        "Mg",
        "Ca",
        "Sr",
        "Ba",
        "Ra",
        "Sc",
        "Ti",
        "V",
        "Cr",
        "Mn",
        "Fe",
        "Co",
        "Ni",
        "Cu",
        "Zn",
        "Y",
        "Zr",
        "Nb",
        "Mo",
        "Tc",
        "Ru",
        "Rh",
        "Pd",
        "Ag",
        "Cd",
        "Hf",
        "Ta",
        "W",
        "Re",
        "Os",
        "Ir",
        "Pt",
        "Au",
        "Hg",
        "Al",
        "Ga",
        "In",
        "Sn",
        "Tl",
        "Pb",
        "Bi",
        "La",
        "Ce",
        "Pr",
        "Nd",
        "Pm",
        "Sm",
        "Eu",
        "Gd",
        "Tb",
        "Dy",
        "Ho",
        "Er",
        "Tm",
        "Yb",
        "Lu",
        "Ac",
        "Th",
        "Pa",
        "U",
        "Np",
        "Pu",
        "Am",
        "Cm",
    }
)

# Elements expected in ordinary organic / medicinal-chemistry structures.
COMMON_ELEMENTS = frozenset({"H", "C", "N", "O", "S", "P", "F", "Cl", "Br", "I", "B", "Si"})

METAL_NAMES: dict[str, tuple[str, ...]] = {
    "Li": ("lithium",),
    "Na": ("sodium",),
    "K": ("potassium",),
    "Mg": ("magnesium",),
    "Ca": ("calcium",),
    "Mn": ("manganese",),
    "Fe": ("iron",),
    "Co": ("cobalt",),
    "Ni": ("nickel",),
    "Cu": ("copper",),
    "Zn": ("zinc",),
    "Ga": ("gallium",),
    "Sr": ("strontium",),
    "Ag": ("silver",),
    "Cd": ("cadmium",),
    "Sn": ("tin",),
    "Ba": ("barium",),
    "Pt": ("platinum", "cisplatin", "carboplatin", "oxaliplatin"),
    "Au": ("gold",),
    "Hg": ("mercury",),
    "Pb": ("lead",),
    "Al": ("aluminium", "aluminum"),
    "Ru": ("ruthenium",),
    "Rh": ("rhodium",),
    "Pd": ("palladium",),
    "Gd": ("gadolinium",),
    "Tc": ("technetium",),
    "Bi": ("bismuth",),
    "Ti": ("titanium",),
    "Cr": ("chromium",),
    "As": ("arsenic",),
}

# Two-letter symbols that are also common English words ("In addition", "Be",
# "He", "At", "No", "As", ...): require the element name in free text.
AMBIGUOUS_SYMBOLS = frozenset({"In", "La", "Os", "Be", "He", "At", "No", "Am", "As"})

MAX_CONTEXT_CHARS = 4000


@dataclass(frozen=True)
class SanityFinding:
    code: str
    severity: str  # info | warning | review
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "details": dict(self.details),
        }


@dataclass
class SanityReport:
    findings: list[SanityFinding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    requires_review: bool = False
    checked: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "checked": self.checked,
            "requires_review": self.requires_review,
            "findings": [finding.to_dict() for finding in self.findings],
        }


def build_context_text(caption: str | None, page_text: str | None) -> str | None:
    """Combine caption and page text used to judge whether a metal is expected."""
    parts = [part.strip() for part in (caption, page_text) if part and part.strip()]
    if not parts:
        return None
    return "\n".join(parts)[:MAX_CONTEXT_CHARS]


def _element_mentioned(symbol: str, context_text: str | None) -> bool:
    if not context_text:
        return False
    if symbol not in AMBIGUOUS_SYMBOLS:
        pattern = re.compile(rf"(?<![A-Za-z]){re.escape(symbol)}(?![a-z])")
        if pattern.search(context_text):
            return True
    for name in METAL_NAMES.get(symbol, ()):
        if re.search(rf"\b{re.escape(name)}\b", context_text, re.IGNORECASE):
            return True
    return False


def check_structure_sanity(smiles: str | None, *, context_text: str | None = None) -> SanityReport:
    """Inspect a parsed SMILES for chemistry-level OCSR failure modes."""
    raw = (smiles or "").strip()
    if not raw:
        return SanityReport()
    try:
        with rdBase.BlockLogs():
            mol = Chem.MolFromSmiles(raw, sanitize=True)
    except Exception:  # noqa: BLE001 - RDKit can raise on pathological input
        mol = None
    if mol is None or mol.GetNumAtoms() == 0:
        # Invalid SMILES is reported by the RDKit validator; nothing to inspect.
        return SanityReport()

    findings: list[SanityFinding] = []
    with rdBase.BlockLogs():
        symbols = Counter(atom.GetSymbol() for atom in mol.GetAtoms() if atom.GetAtomicNum() > 0)
        metals = sorted(symbol for symbol in symbols if symbol in METALS)
        for symbol in metals:
            mentioned = _element_mentioned(symbol, context_text)
            names = METAL_NAMES.get(symbol, ())
            hint = f" ({', '.join(names)})" if names else ""
            if mentioned:
                findings.append(
                    SanityFinding(
                        code="metal_atom",
                        severity="warning",
                        message=(
                            f"Metal atom {symbol}{hint} detected; the caption/page text "
                            "mentions it, but verify the coordination environment against "
                            "the source figure."
                        ),
                        details={"element": symbol, "mentioned": True},
                    )
                )
            else:
                findings.append(
                    SanityFinding(
                        code="metal_atom",
                        severity="review",
                        message=(
                            f"Metal atom {symbol}{hint} detected but not mentioned in the "
                            "caption or page text; OCSR engines can invent counter-ions or "
                            "metals — verify against the source figure."
                        ),
                        details={"element": symbol, "mentioned": False},
                    )
                )

        wildcard_count = sum(1 for atom in mol.GetAtoms() if atom.GetAtomicNum() == 0)
        if wildcard_count:
            findings.append(
                SanityFinding(
                    code="wildcard_atom",
                    severity="review",
                    message=(
                        "Placeholder/wildcard atom (*) detected; the predicted structure "
                        "is incomplete (e.g. protein/polymer attachment or R-group) — "
                        "verify against the source figure."
                    ),
                    details={"wildcard_count": wildcard_count},
                )
            )

        # Unpaired electrons on metal atoms are valence bookkeeping, not organic radicals.
        radical_atoms = [
            atom.GetSymbol()
            for atom in mol.GetAtoms()
            if atom.GetNumRadicalElectrons() > 0 and atom.GetSymbol() not in METALS
        ]
        if radical_atoms:
            findings.append(
                SanityFinding(
                    code="radical_electron",
                    severity="review",
                    message=(
                        f"Radical electron(s) detected on {', '.join(sorted(set(radical_atoms)))}; "
                        "OCSR engines often drop or invent radicals — verify the radical/"
                        "charge state against the source figure."
                    ),
                    details={"radical_atoms": len(radical_atoms)},
                )
            )

        net_charge = sum(atom.GetFormalCharge() for atom in mol.GetAtoms())
        if net_charge != 0:
            high_charge = abs(net_charge) >= HIGH_CHARGE_REVIEW_THRESHOLD
            findings.append(
                SanityFinding(
                    code="charged_species",
                    severity="review" if high_charge else "warning",
                    message=(
                        f"Net formal charge {net_charge:+d}; verify the protonation/"
                        "ionisation state shown in the figure."
                        + (
                            " Such a high charge is unusual for a small molecule and often "
                            "indicates a salt/counter-ion or polymer hallucination."
                            if high_charge
                            else ""
                        )
                    ),
                    details={"net_charge": net_charge},
                )
            )

        uncommon = sorted(
            symbol for symbol in symbols if symbol not in COMMON_ELEMENTS and symbol not in METALS
        )
        if uncommon:
            findings.append(
                SanityFinding(
                    code="uncommon_element",
                    severity="warning",
                    message=(
                        f"Uncommon element(s) detected ({', '.join(uncommon)}); verify "
                        "against the source figure."
                    ),
                    details={"elements": uncommon},
                )
            )

    if len(raw) > MAX_SANITY_SMILES_LENGTH:
        findings.append(
            SanityFinding(
                code="long_smiles",
                severity="review",
                message=(
                    f"SMILES is unusually long ({len(raw)} characters); the OCSR output "
                    "may be a degenerate or polymeric structure — verify against the "
                    "source figure."
                ),
                details={"length": len(raw)},
            )
        )

    warnings = [finding.message for finding in findings]
    requires_review = any(finding.severity == "review" for finding in findings)
    return SanityReport(
        findings=findings,
        warnings=warnings,
        requires_review=requires_review,
        checked=True,
    )
