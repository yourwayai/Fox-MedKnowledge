from __future__ import annotations

import io
import uuid

from PIL import Image, ImageDraw
from sqlalchemy import func, select

from app.models import ChemicalStructure, Document, DocumentAsset, DocumentPage, User
from app.services.chemistry.validator import validate_smiles
from app.services.users import ensure_local_user

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
ALANINE = "C[C@H](N)C(=O)O"


def _crop_png() -> bytes:
    image = Image.new("RGB", (120, 80), "white")
    ImageDraw.Draw(image).rectangle([10, 10, 110, 70], outline="black", width=3)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _seed_structure(
    api_ctx,
    *,
    raw_smiles: str | None = ASPIRIN,
    engine: str = "disabled",
    engine_version: str | None = None,
    owner_id: uuid.UUID | None = None,
):
    session = api_ctx.session_factory()
    try:
        if owner_id is None:
            user = ensure_local_user(session)
        else:
            user = session.get(User, owner_id)
            assert user is not None
        document_id = uuid.uuid4()
        page_id = uuid.uuid4()
        asset_id = uuid.uuid4()
        structure_id = uuid.uuid4()
        document = Document(
            id=document_id,
            user_id=user.id,
            filename="chem.pdf",
            file_size=128,
            sha256=uuid.uuid4().hex * 2,
            storage_key=f"{user.id}/{document_id}/original.pdf",
            status="ready",
            page_count=1,
        )
        page = DocumentPage(
            id=page_id,
            document_id=document_id,
            page_number=1,
            width=300,
            height=400,
        )
        asset_key = f"{user.id}/{document_id}/assets/{asset_id}.png"
        api_ctx.storage.put_bytes(asset_key, _crop_png(), "image/png")
        asset = DocumentAsset(
            id=asset_id,
            document_id=document_id,
            page_id=page_id,
            asset_type="chemical_candidate",
            storage_key=asset_key,
            bbox=[20, 30, 220, 180],
            caption="Figure 1. Aspirin",
        )
        validation = validate_smiles(raw_smiles) if raw_smiles else None
        structure = ChemicalStructure(
            id=structure_id,
            document_id=document_id,
            page_id=page_id,
            asset_id=asset_id,
            ocsr_engine=engine,
            engine_version=engine_version,
            raw_smiles=raw_smiles,
            canonical_smiles=validation.canonical_smiles if validation else None,
            isomeric_smiles=validation.isomeric_smiles if validation else None,
            inchi=validation.inchi if validation else None,
            inchikey=validation.inchikey if validation else None,
            molecular_formula=validation.molecular_formula if validation else None,
            molecular_weight=validation.molecular_weight if validation else None,
            validation_status=validation.status if validation else "needs_review",
            validation_details={
                "warnings": validation.warnings if validation else [],
                "revisions": [],
            },
            user_corrected=False,
        )
        session.add_all([document, page, asset])
        session.flush()
        session.add(structure)
        session.commit()
        return document_id, structure_id
    finally:
        session.close()


def test_list_detail_and_image_for_document_structures(api_ctx):
    document_id, structure_id = _seed_structure(
        api_ctx, engine="decimer", engine_version="2.0.0"
    )
    listing = api_ctx.client.get(f"/api/v1/documents/{document_id}/structures")
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["id"] == str(structure_id)
    assert item["page_number"] == 1
    assert item["bbox"] == [20, 30, 220, 180]
    assert item["caption"] == "Figure 1. Aspirin"
    assert item["ocsr_engine"] == "decimer"
    assert item["engine_version"] == "2.0.0"
    assert item["raw_smiles"] == ASPIRIN
    assert item["effective_smiles"] == ASPIRIN
    assert item["corrected_smiles"] is None
    assert item["molecular_formula"] == "C9H8O4"
    assert item["molecular_weight"] == 180.159
    assert item["validation_status"] == "valid"
    assert item["user_corrected"] is False
    assert item["asset_image_url"] == (
        f"/api/v1/documents/{document_id}/assets/{item['asset_id']}/image"
    )
    assert item["rendered_image_url"].startswith(f"/api/v1/structures/{structure_id}/image?v=")

    detail = api_ctx.client.get(f"/api/v1/structures/{structure_id}")
    assert detail.status_code == 200
    assert detail.json()["canonical_smiles"] == ASPIRIN

    crop = api_ctx.client.get(item["asset_image_url"])
    assert crop.status_code == 200
    assert crop.headers["content-type"] == "image/png"

    image = api_ctx.client.get(f"/api/v1/structures/{structure_id}/image")
    assert image.status_code == 200
    assert image.headers["content-type"].startswith("image/svg+xml")
    assert image.headers["x-content-type-options"] == "nosniff"
    assert image.headers["content-security-policy"] == (
        "default-src 'none'; style-src 'unsafe-inline'"
    )
    assert image.text.startswith("<svg")
    assert "<script" not in image.text.lower()


def test_patch_correction_preserves_raw_smiles_and_records_revision(api_ctx):
    document_id, structure_id = _seed_structure(api_ctx, engine="disabled")
    response = api_ctx.client.patch(
        f"/api/v1/structures/{structure_id}",
        json={"smiles": ALANINE, "note": "Corrected stereochemistry after checking the figure."},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["raw_smiles"] == ASPIRIN
    assert body["corrected_smiles"] == ALANINE
    assert body["effective_smiles"] == ALANINE
    assert body["canonical_smiles"] == "CC(N)C(=O)O"
    assert body["isomeric_smiles"] == ALANINE
    assert body["user_corrected"] is True
    assert body["validation_status"] == "valid"
    assert body["molecular_formula"] == "C3H7NO2"
    assert len(body["revisions"]) == 1
    assert body["revisions"][0]["smiles"] == ALANINE
    assert body["revisions"][0]["note"] == "Corrected stereochemistry after checking the figure."
    assert body["revisions"][0]["source"] == "user_correction"
    assert body["rendered_image_url"].startswith(f"/api/v1/structures/{structure_id}/image?v=")

    # The raw OCSR evidence is never overwritten by user corrections.
    again = api_ctx.client.get(f"/api/v1/structures/{structure_id}").json()
    assert again["raw_smiles"] == ASPIRIN
    assert again["corrected_smiles"] == ALANINE

    # A second correction appends to the audit trail.
    second = api_ctx.client.patch(
        f"/api/v1/structures/{structure_id}", json={"smiles": ASPIRIN}
    )
    assert second.status_code == 200
    assert [item["smiles"] for item in second.json()["revisions"]] == [ALANINE, ASPIRIN]

    # Invalid corrections are rejected without touching the stored structure.
    rejected = api_ctx.client.patch(
        f"/api/v1/structures/{structure_id}", json={"smiles": "C1CC"}
    )
    assert rejected.status_code == 422
    assert "RDKit could not parse" in rejected.json()["detail"]
    stored = api_ctx.client.get(f"/api/v1/structures/{structure_id}").json()
    assert stored["corrected_smiles"] == ASPIRIN
    assert len(stored["revisions"]) == 2

    # Parsed-but-uncertain input is accepted with warnings.
    uncertain = api_ctx.client.patch(
        f"/api/v1/structures/{structure_id}", json={"smiles": "CC(=O)[O-].[Na+]"}
    )
    assert uncertain.status_code == 200
    assert uncertain.json()["validation_status"] == "uncertain"
    assert uncertain.json()["warnings"]


def test_validate_endpoint_recomputes_rdkit_fields(api_ctx):
    _document_id, structure_id = _seed_structure(api_ctx, raw_smiles=None)
    session = api_ctx.session_factory()
    try:
        structure = session.get(ChemicalStructure, structure_id)
        assert structure is not None
        assert structure.validation_status == "needs_review"
    finally:
        session.close()

    assert api_ctx.client.get(f"/api/v1/structures/{structure_id}/image").status_code == 404

    validated = api_ctx.client.post(f"/api/v1/structures/{structure_id}/validate")
    assert validated.status_code == 200
    body = validated.json()
    assert body["validation_status"] == "needs_review"
    assert any("No SMILES is available" in warning for warning in body["warnings"])
    assert body["rendered_image_url"] is None

    # Once corrected, revalidation keeps the structure valid and records RDKit metadata.
    api_ctx.client.patch(f"/api/v1/structures/{structure_id}", json={"smiles": ASPIRIN})
    revalidated = api_ctx.client.post(f"/api/v1/structures/{structure_id}/validate")
    assert revalidated.status_code == 200
    assert revalidated.json()["validation_status"] == "valid"
    assert revalidated.json()["molecular_formula"] == "C9H8O4"
    assert api_ctx.client.get(f"/api/v1/structures/{structure_id}/image").status_code == 200


def test_parse_endpoint_validates_user_smiles_without_persisting(api_ctx):
    valid = api_ctx.client.post("/api/v1/structures/parse", json={"smiles": ASPIRIN})
    assert valid.status_code == 200
    body = valid.json()
    assert body["validation_status"] == "valid"
    assert body["valid"] is True
    assert body["canonical_smiles"] == ASPIRIN
    assert body["molecular_formula"] == "C9H8O4"
    assert body["molecular_weight"] == 180.159
    assert body["inchikey"] == "BSYNRYMUTXBXSQ-UHFFFAOYSA-N"
    assert body["svg"] and body["svg"].startswith("<svg")
    assert body["rdkit_version"]

    invalid = api_ctx.client.post("/api/v1/structures/parse", json={"smiles": "C1CC"})
    assert invalid.status_code == 200
    invalid_body = invalid.json()
    assert invalid_body["validation_status"] == "invalid"
    assert invalid_body["valid"] is False
    assert invalid_body["svg"] is None
    assert invalid_body["warnings"]

    uncertain = api_ctx.client.post("/api/v1/structures/parse", json={"smiles": "*c1ccccc1"})
    assert uncertain.status_code == 200
    assert uncertain.json()["validation_status"] == "uncertain"
    assert any("Wildcard" in warning for warning in uncertain.json()["warnings"])

    blank = api_ctx.client.post("/api/v1/structures/parse", json={"smiles": "   "})
    assert blank.status_code == 422
    assert (
        api_ctx.client.post("/api/v1/structures/parse", json={"smiles": "C" * 2500}).status_code
        == 422
    )

    session = api_ctx.session_factory()
    try:
        assert session.scalar(select(func.count()).select_from(ChemicalStructure)) == 0
    finally:
        session.close()


def test_structure_endpoints_enforce_ownership_and_document_delete_cascades(api_ctx):
    other_id = uuid.uuid4()
    session = api_ctx.session_factory()
    try:
        session.add(User(id=other_id, display_name="Other User", email="other@example.com"))
        session.commit()
    finally:
        session.close()
    other_document_id, other_structure_id = _seed_structure(api_ctx, owner_id=other_id)
    foreign_list = api_ctx.client.get(f"/api/v1/documents/{other_document_id}/structures")
    assert foreign_list.status_code == 404
    assert api_ctx.client.get(f"/api/v1/structures/{other_structure_id}").status_code == 404
    assert api_ctx.client.get(f"/api/v1/structures/{other_structure_id}/image").status_code == 404
    assert (
        api_ctx.client.post(f"/api/v1/structures/{other_structure_id}/validate").status_code == 404
    )
    assert (
        api_ctx.client.patch(
            f"/api/v1/structures/{other_structure_id}", json={"smiles": ALANINE}
        ).status_code
        == 404
    )

    document_id, structure_id = _seed_structure(api_ctx)
    assert api_ctx.client.delete(f"/api/v1/documents/{document_id}").status_code == 204
    assert api_ctx.client.get(f"/api/v1/structures/{structure_id}").status_code == 404
    session = api_ctx.session_factory()
    try:
        assert session.get(ChemicalStructure, structure_id) is None
        assert session.get(ChemicalStructure, other_structure_id) is not None
    finally:
        session.close()
    assert api_ctx.client.get(f"/api/v1/documents/{document_id}/structures").status_code == 404


def test_document_without_candidates_returns_empty_structure_list(api_ctx):
    document_id, _structure_id = _seed_structure(api_ctx)
    session = api_ctx.session_factory()
    try:
        structure = session.scalar(select(ChemicalStructure))
        assert structure is not None
        session.delete(structure)
        session.commit()
    finally:
        session.close()
    response = api_ctx.client.get(f"/api/v1/documents/{document_id}/structures")
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0}


def test_validate_endpoint_reports_sanity_findings_and_clears_them_after_correction(api_ctx):
    document_id, structure_id = _seed_structure(
        api_ctx,
        raw_smiles=(
            "COC1=CC(=CC=C1O)/C=C/C(=C/C(=O)/C=C/C2=CC=C(C(=C2)OC)O)/O.[Cu]"
        ),
        engine="decimer",
    )
    validated = api_ctx.client.post(f"/api/v1/structures/{structure_id}/validate")
    assert validated.status_code == 200
    body = validated.json()
    # The seeded caption ("Figure 1. Aspirin") does not mention copper, so the
    # hallucinated [Cu] forces needs_review with a structured finding.
    assert body["validation_status"] == "needs_review"
    assert any(
        finding["code"] == "metal_atom" and finding["severity"] == "review"
        for finding in body["sanity_findings"]
    )
    assert any("Metal atom Cu" in warning for warning in body["warnings"])

    corrected = api_ctx.client.patch(
        f"/api/v1/structures/{structure_id}", json={"smiles": ASPIRIN}
    )
    assert corrected.status_code == 200
    corrected_body = corrected.json()
    assert corrected_body["validation_status"] == "valid"
    assert corrected_body["sanity_findings"] == []
    assert not any("Metal atom" in warning for warning in corrected_body["warnings"])
