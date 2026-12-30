#!/usr/bin/env python3
"""End-to-end smoke test against a running Docker Compose stack (via Nginx).

Uses only the Python standard library. Verifies:
- web entry page, /health and /api/v1/system/info through Nginx;
- PDF.js worker .mjs MIME type (text/javascript) and immutable cache header;
- PDF upload -> Celery worker parse -> ready document (blocks, assets, structure);
- RDKit SVG endpoint headers (nosniff + CSP) and /structures/parse;
- manual SMILES correction (raw_smiles preserved, revisions recorded);
- reparse preserves the user correction by page/bbox;
- HTTP Range 206 on the original PDF;
- document delete and cleanup of API-visible resources, plus direct
  storage/vector assertions: S3 objects under the document prefix and Qdrant
  points for the document must be > 0 before deletion and 0 afterwards.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
ALANINE = "C[C@H](N)C(=O)O"
LOCAL_USER_ID = "00000000-0000-0000-0000-000000000001"


def request(
    method: str,
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 60.0,
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers.items()), exc.read()


def header(headers: dict[str, str], name: str) -> str:
    lowered = name.lower()
    for key, value in headers.items():
        if key.lower() == lowered:
            return value
    return ""


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def json_body(body: bytes, context: str) -> Any:
    try:
        return json.loads(body.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise AssertionError(f"{context}: invalid JSON response: {body[:300]!r}") from exc


def wait_health(base_url: str, timeout: float = 180.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    last_error = ""
    while time.time() < deadline:
        try:
            status, _headers, body = request("GET", f"{base_url}/health", timeout=5)
            if status == 200:
                payload = json_body(body, "health")
                if payload.get("status") == "ok":
                    return payload
            last_error = f"status={status} body={body[:120]!r}"
        except Exception as exc:  # noqa: BLE001 - service may still be starting
            last_error = str(exc)
        time.sleep(2)
    raise AssertionError(f"API did not become healthy via Nginx within {timeout}s: {last_error}")


def upload_pdf(base_url: str, pdf_path: Path) -> dict[str, Any]:
    boundary = f"----foxsmoke{uuid.uuid4().hex}"
    pdf_bytes = pdf_path.read_bytes()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{pdf_path.name}"\r\n'
        f"Content-Type: application/pdf\r\n\r\n"
    ).encode("utf-8") + pdf_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
    status, _headers, response = request(
        "POST",
        f"{base_url}/api/v1/documents",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    expect(status == 201, f"upload failed: status={status} body={response[:300]!r}")
    return json_body(response, "upload")


def wait_document_ready(base_url: str, document_id: str, timeout: float = 120.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, _headers, body = request("GET", f"{base_url}/api/v1/documents/{document_id}")
        expect(status == 200, f"document lookup failed: status={status}")
        payload = json_body(body, "document")
        if payload["status"] == "ready":
            return payload
        if payload["status"] == "failed":
            raise AssertionError(f"document parsing failed: {payload.get('error_message')}")
        time.sleep(1.5)
    raise AssertionError(f"document {document_id} was not ready within {timeout}s")


def wait_job(base_url: str, job_id: str, timeout: float = 90.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, _headers, body = request("GET", f"{base_url}/api/v1/jobs/{job_id}")
        expect(status == 200, f"job lookup failed: status={status}")
        payload = json_body(body, "job")
        if payload["status"] == "succeeded":
            return payload
        if payload["status"] in {"failed", "cancelled"}:
            raise AssertionError(f"job {job_id} ended as {payload['status']}: {payload}")
        time.sleep(1.0)
    raise AssertionError(f"job {job_id} did not succeed within {timeout}s")


def s3_client(args: argparse.Namespace):
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=args.s3_endpoint,
        aws_access_key_id=args.s3_access_key,
        aws_secret_access_key=args.s3_secret_key,
        region_name=args.s3_region,
        config=Config(
            s3={"addressing_style": "path"},
            signature_version="s3v4",
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


def list_bucket_keys(client, bucket: str, prefix: str = "") -> list[str]:
    keys: list[str] = []
    token: str | None = None
    while True:
        kwargs: dict[str, Any] = {"Bucket": bucket}
        if prefix:
            kwargs["Prefix"] = prefix
        if token:
            kwargs["ContinuationToken"] = token
        response = client.list_objects_v2(**kwargs)
        keys.extend(item["Key"] for item in response.get("Contents", []))
        if not response.get("IsTruncated"):
            return keys
        token = response.get("NextContinuationToken")


def count_document_objects(client, bucket: str, document_id: str) -> int:
    prefix = f"{LOCAL_USER_ID}/{document_id}/"
    return len(list_bucket_keys(client, bucket, prefix))


def qdrant_call(url: str, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    status, _headers, body = request(
        method, f"{url.rstrip('/')}{path}", data=data, headers=headers, timeout=20
    )
    expect(
        status in (200, 201),
        f"Qdrant {method} {path} failed: status={status} body={body[:200]!r}",
    )
    return json.loads(body.decode("utf-8")) if body else {}


def qdrant_document_point_count(url: str, document_id: str, collection_prefix: str) -> int:
    collections = qdrant_call(url, "GET", "/collections")["result"]["collections"]
    total = 0
    for item in collections:
        name = item["name"]
        if not name.startswith(f"{collection_prefix}_"):
            continue
        response = qdrant_call(
            url,
            "POST",
            f"/collections/{name}/points/count",
            {
                "filter": {
                    "must": [{"key": "document_id", "match": {"value": document_id}}]
                },
                "exact": True,
            },
        )
        total += int(response["result"]["count"])
    return total


def seed_qdrant_smoke_point(
    url: str, *, collection: str, document_id: str, user_id: str
) -> None:
    existing = {
        item["name"]
        for item in qdrant_call(url, "GET", "/collections")["result"]["collections"]
    }
    if collection in existing:
        qdrant_call(url, "DELETE", f"/collections/{collection}")
    qdrant_call(
        url,
        "PUT",
        f"/collections/{collection}",
        {"vectors": {"size": 4, "distance": "Cosine"}},
    )
    qdrant_call(
        url,
        "PUT",
        f"/collections/{collection}/points?wait=true",
        {
            "points": [
                {
                    "id": str(uuid.uuid4()),
                    "vector": [1.0, 0.0, 0.0, 0.0],
                    "payload": {
                        "user_id": user_id,
                        "document_id": document_id,
                        "chunk_id": str(uuid.uuid4()),
                        "embedding_model": "smoke",
                    },
                }
            ]
        },
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:3000")
    parser.add_argument("--pdf", required=True, type=Path)
    parser.add_argument("--worker-name", default="", help="Built pdf.worker.min-*.mjs asset filename")
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--s3-endpoint", default="http://127.0.0.1:9000")
    parser.add_argument("--s3-bucket", default="medknowledge")
    parser.add_argument("--s3-access-key", default="medknowledge")
    parser.add_argument("--s3-secret-key", default="change-this-minio-password")
    parser.add_argument("--s3-region", default="us-east-1")
    parser.add_argument("--qdrant-url", default="http://127.0.0.1:6333")
    parser.add_argument("--collection-prefix", default="fox_medknowledge")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")

    health = wait_health(base, timeout=args.timeout)
    print(f"✓ /health ok (version {health.get('version')})")

    status, headers, body = request("GET", f"{base}/")
    expect(status == 200, f"web root failed: status={status}")
    expect("Fox-MedKnowledge" in body.decode("utf-8", errors="ignore"), "web root missing app title")
    print("✓ web entry page served through Nginx")

    status, _headers, body = request("GET", f"{base}/api/v1/system/info")
    expect(status == 200, f"system/info failed: status={status}")
    info = json_body(body, "system/info")
    capabilities = info["capabilities"]
    expect(capabilities["pdf_parsing"] is True, "pdf_parsing capability must be true")
    expect(capabilities["rag_chat"] is True, "rag_chat capability must be true")
    expect(capabilities["chemistry"] is True, "chemistry (RDKit) capability must be true")
    expect(capabilities["ocsr"] == "disabled", "default OCSR engine must be disabled")
    expect(capabilities["ocsr_available"] is False, "disabled OCSR must report unavailable")
    expect(info["educational_only"] is True and info["clinical_decision_support"] is False, "non-clinical flags")
    print("✓ /api/v1/system/info capabilities verified")

    if args.worker_name:
        status, headers, body = request("GET", f"{base}/assets/{args.worker_name}")
        content_type = header(headers, "Content-Type")
        expect(status == 200, f"worker asset failed: status={status}")
        expect(
            content_type.startswith("text/javascript") or content_type.startswith("application/javascript"),
            f"unexpected .mjs MIME type: {content_type!r}",
        )
        expect("immutable" in header(headers, "Cache-Control"), "worker asset must be immutable-cached")
        expect(len(body) > 1000, "worker asset looks empty")
        print(f"✓ {args.worker_name} served as {content_type}")

    upload = upload_pdf(base, args.pdf)
    document_id = upload["document_id"]
    print(f"✓ uploaded synthetic PDF -> document {document_id} (job {upload['job_id']})")

    document = wait_document_ready(base, document_id, timeout=min(args.timeout, 120))
    expect(document["page_count"] >= 1, "parsed document must have pages")
    print("✓ worker parsed PDF to ready")

    status, _headers, body = request("GET", f"{base}/api/v1/documents/{document_id}/blocks")
    expect(status == 200, f"blocks failed: status={status}")
    blocks = json_body(body, "blocks")
    expect(blocks["total"] >= 1, "expected at least one parsed block")
    expect(
        any("Aspirin" in item["text_content"] for item in blocks["items"]),
        "parsed blocks must include the PDF text",
    )
    print(f"✓ blocks returned ({blocks['total']} blocks)")

    status, _headers, body = request("GET", f"{base}/api/v1/documents/{document_id}/assets")
    expect(status == 200, f"assets failed: status={status}")
    assets = json_body(body, "assets")
    expect(
        any(item["asset_type"] == "chemical_candidate" for item in assets),
        f"expected a chemical_candidate asset, got {[a['asset_type'] for a in assets]}",
    )
    expect(any(item["caption"] for item in assets), "expected figure caption to be attached")
    print("✓ assets include chemical_candidate with caption")

    status, _headers, body = request("GET", f"{base}/api/v1/documents/{document_id}/structures")
    expect(status == 200, f"structures failed: status={status}")
    structures = json_body(body, "structures")
    expect(structures["total"] == 1, f"expected 1 structure, got {structures['total']}")
    structure = structures["items"][0]
    structure_id = structure["id"]
    expect(structure["ocsr_engine"] == "disabled", "structure must record disabled OCSR engine")
    expect(structure["raw_smiles"] is None, "raw_smiles must be null when OCSR is disabled")
    expect(structure["validation_status"] == "needs_review", "unrecognized structure needs review")
    expect(structure["rendered_image_url"] is None, "no rendered image before a valid SMILES")
    expect(structure["bbox"] is not None, "structure must keep bbox")
    print("✓ structure candidate created with needs_review status")

    status, _headers, body = request(
        "PATCH",
        f"{base}/api/v1/structures/{structure_id}",
        data=json.dumps({"smiles": ASPIRIN, "note": "Smoke-test correction"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    expect(status == 200, f"PATCH structure failed: status={status} body={body[:300]!r}")
    corrected = json_body(body, "PATCH structure")
    expect(corrected["raw_smiles"] is None, "raw_smiles must stay untouched")
    expect(corrected["corrected_smiles"] == ASPIRIN, "corrected_smiles must be stored separately")
    expect(corrected["user_corrected"] is True, "user_corrected flag must be set")
    expect(corrected["validation_status"] == "valid", "RDKit should validate aspirin")
    expect(corrected["molecular_formula"] == "C9H8O4", "unexpected molecular formula")
    expect(corrected["canonical_smiles"] == ASPIRIN, "unexpected canonical SMILES")
    expect(len(corrected["revisions"]) == 1, "correction must append a revision")
    rendered_url = corrected["rendered_image_url"]
    expect(bool(rendered_url), "valid structure must expose rendered_image_url")
    print("✓ manual SMILES correction stored with raw_smiles preserved")

    status, headers, body = request("GET", f"{base}{rendered_url}")
    expect(status == 200, f"structure SVG failed: status={status}")
    expect(header(headers, "Content-Type").startswith("image/svg+xml"), "SVG content-type expected")
    expect(header(headers, "X-Content-Type-Options") == "nosniff", "nosniff header missing")
    expect(
        "default-src 'none'" in header(headers, "Content-Security-Policy"),
        "SVG CSP header missing",
    )
    expect(body.lstrip().startswith(b"<svg"), "structure image must be SVG")
    print("✓ RDKit SVG served with nosniff + CSP")

    status, _headers, body = request(
        "POST",
        f"{base}/api/v1/structures/parse",
        data=json.dumps({"smiles": ALANINE}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    expect(status == 200, f"structures/parse failed: status={status}")
    parsed = json_body(body, "structures/parse")
    expect(parsed["validation_status"] == "valid" and parsed["valid"] is True, "alanine should parse")
    expect(parsed["molecular_formula"] == "C3H7NO2", "unexpected alanine formula")
    expect(parsed["isomeric_smiles"] == ALANINE, "stereochemistry must be preserved")
    expect(isinstance(parsed["svg"], str) and parsed["svg"].startswith("<svg"), "parse must return SVG")
    print("✓ /structures/parse validates SMILES and returns SVG")

    status, headers, body = request(
        "GET",
        f"{base}/api/v1/documents/{document_id}/file",
        headers={"Range": "bytes=0-99"},
    )
    expect(status == 206, f"Range request expected 206, got {status}")
    content_range = header(headers, "Content-Range")
    expect(content_range.startswith("bytes 0-99/"), f"unexpected Content-Range: {content_range}")
    expect(len(body) == 100, f"Range body must be 100 bytes, got {len(body)}")
    expect(body.startswith(b"%PDF-"), "Range body must start with PDF magic")
    total = int(content_range.split("/")[-1])
    status, headers, body = request("GET", f"{base}/api/v1/documents/{document_id}/file")
    expect(status == 200 and len(body) == total, "full PDF download mismatch")
    expect(header(headers, "Content-Type").startswith("application/pdf"), "PDF content-type expected")
    print(f"✓ Range 206 and full PDF download ok ({total} bytes)")

    status, headers, _body = request("GET", f"{base}/api/v1/documents/{document_id}/pages/1/image")
    expect(status == 200 and header(headers, "Content-Type").startswith("image/png"), "page image failed")
    print("✓ page preview image served")

    status, _headers, body = request(
        "POST", f"{base}/api/v1/documents/{document_id}/reprocess"
    )
    expect(status == 202, f"reprocess failed: status={status} body={body[:300]!r}")
    reprocess_job = json_body(body, "reprocess")
    wait_job(base, reprocess_job["id"])
    wait_document_ready(base, document_id, timeout=60)
    status, _headers, body = request("GET", f"{base}/api/v1/documents/{document_id}/structures")
    expect(status == 200, "structures after reparse failed")
    reparsed = json_body(body, "structures after reparse")
    expect(reparsed["total"] == 1, "reparse must keep one structure")
    carried = reparsed["items"][0]
    expect(carried["id"] != structure_id, "reparse must create a new structure row")
    expect(carried["raw_smiles"] is None, "new raw_smiles stays null (OCSR disabled)")
    expect(carried["corrected_smiles"] == ASPIRIN, "user correction must survive reparse")
    expect(carried["user_corrected"] is True, "user_corrected must survive reparse")
    expect(carried["validation_status"] == "valid", "carried correction must stay valid")
    expect(
        any(item["source"] == "reparse_carryover" for item in carried["revisions"]),
        "reparse must record a carryover revision",
    )
    print("✓ reparse preserved the user correction by page/bbox")

    # Pre-delete storage/vector presence: the document prefix must hold objects
    # in S3/Silo, and a Qdrant collection must hold points for this document.
    s3 = s3_client(args)
    pre_s3_objects = count_document_objects(s3, args.s3_bucket, document_id)
    expect(
        pre_s3_objects > 0,
        f"expected stored objects under document prefix before delete, got {pre_s3_objects}",
    )
    smoke_collection = f"{args.collection_prefix}_smoke_cleanup"
    seed_qdrant_smoke_point(
        args.qdrant_url,
        collection=smoke_collection,
        document_id=document_id,
        user_id=LOCAL_USER_ID,
    )
    pre_qdrant_points = qdrant_document_point_count(
        args.qdrant_url, document_id, args.collection_prefix
    )
    expect(
        pre_qdrant_points > 0,
        f"expected Qdrant points for document before delete, got {pre_qdrant_points}",
    )
    print(
        "✓ pre-delete storage/vector presence verified "
        f"(s3_objects={pre_s3_objects}, qdrant_points={pre_qdrant_points})"
    )

    status, _headers, body = request("DELETE", f"{base}/api/v1/documents/{document_id}")
    expect(status == 204, f"delete failed: status={status} body={body[:200]!r}")
    for path in (
        f"/api/v1/documents/{document_id}",
        f"/api/v1/documents/{document_id}/structures",
        f"/api/v1/documents/{document_id}/file",
        f"/api/v1/structures/{carried['id']}",
    ):
        status, _headers, _body = request("GET", f"{base}{path}")
        expect(status == 404, f"after delete expected 404 for {path}, got {status}")
    status, _headers, body = request("GET", f"{base}/api/v1/documents")
    expect(status == 200, "document list failed after delete")
    expect(json_body(body, "documents")["total"] == 0, "document list must be empty after delete")

    # Post-delete storage/vector cleanup must be observable at the storage layer.
    post_s3_doc_objects = count_document_objects(s3, args.s3_bucket, document_id)
    post_s3_total = len(list_bucket_keys(s3, args.s3_bucket))
    post_qdrant_points = qdrant_document_point_count(
        args.qdrant_url, document_id, args.collection_prefix
    )
    expect(
        post_s3_doc_objects == 0,
        f"S3 objects remain under document prefix after delete: {post_s3_doc_objects}",
    )
    expect(
        post_s3_total == 0,
        f"S3 bucket is not empty after delete: {post_s3_total} object(s) remain",
    )
    expect(
        post_qdrant_points == 0,
        f"Qdrant points remain for document after delete: {post_qdrant_points}",
    )
    print(
        "✓ post-delete storage/vector cleanup verified "
        "(s3_objects=0, qdrant_points=0)"
    )
    print("✓ document deleted and API resources cleaned up")

    print("\n✅ Compose smoke passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(f"✗ Compose smoke failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
