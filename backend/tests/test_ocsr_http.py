from __future__ import annotations

import base64
import json
import socket
import threading
import time
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from app.adapters.ocsr import HttpOCSRProvider, OCSRUnavailableError, build_ocsr_provider
from app.adapters.ocsr.base import OCSRResult
from app.core.config import Settings
from app.ocsr_sidecar import app as sidecar_module
from app.ocsr_sidecar.app import create_app
from app.ocsr_sidecar.warmup import run_warmup
from app.services.chemistry.candidate_detector import CandidateDecision
from app.services.chemistry.structures import build_structure_draft


class _MockSidecarHandler(BaseHTTPRequestHandler):
    mode = "ok"
    received: dict[str, object] = {}

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        type(self).received = {
            "path": self.path,
            "token": self.headers.get("X-OCSR-Token"),
            "body": body,
        }
        if self.mode == "ok":
            self._send(
                200,
                {
                    "raw_smiles": "CC(=O)Oc1ccccc1C(=O)O",
                    "engine": "decimer",
                    "engine_version": "3.0.0",
                    "score": 0.91,
                    "warnings": ["sidecar note"],
                },
            )
        elif self.mode == "http503":
            self._send(503, {"detail": "engine unavailable"})
        elif self.mode == "badjson":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"not-json")
        elif self.mode == "slow":
            time.sleep(1.5)
            self._send(200, {"raw_smiles": "CCO", "engine": "decimer"})

    def _send(self, code: int, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: object) -> None:  # noqa: ARG002 - silence test logs
        return


@pytest.fixture()
def mock_sidecar():
    _MockSidecarHandler.mode = "ok"
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockSidecarHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        yield f"http://{host}:{port}", _MockSidecarHandler
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class _FakeOCSR:
    name = "decimer"

    def __init__(self, *, error: Exception | None = None, available: bool = True) -> None:
        self.error = error
        self.available = available
        self.images: list[bytes] = []

    def is_available(self) -> bool:
        return self.available

    def recognize(self, image_bytes: bytes) -> OCSRResult:
        self.images.append(image_bytes)
        if self.error is not None:
            raise self.error
        return OCSRResult(
            raw_smiles="CC(=O)Oc1ccccc1C(=O)O",
            engine="decimer",
            engine_version="3.0.0",
            score=None,
            warnings=[],
        )


@contextmanager
def _run_uvicorn(app):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base_url}/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    else:
        raise RuntimeError("sidecar test server did not start")
    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_http_provider_posts_image_and_parses_response(mock_sidecar):
    base_url, handler = mock_sidecar
    provider = HttpOCSRProvider(base_url + "/", token="s3cret", timeout_seconds=5)
    assert provider.is_available() is True

    result = provider.recognize(b"png-bytes")

    assert result.raw_smiles == "CC(=O)Oc1ccccc1C(=O)O"
    assert result.engine == "decimer"
    assert result.engine_version == "3.0.0"
    assert result.score == 0.91
    assert result.warnings == ["sidecar note"]
    assert handler.received["path"] == "/recognize"
    assert handler.received["token"] == "s3cret"
    body = handler.received["body"]
    assert isinstance(body, dict)
    assert base64.b64decode(body["image_base64"]) == b"png-bytes"


def test_http_provider_maps_errors_to_unavailable(mock_sidecar):
    base_url, handler = mock_sidecar
    provider = HttpOCSRProvider(base_url, timeout_seconds=5)

    handler.mode = "http503"
    with pytest.raises(OCSRUnavailableError) as exc_info:
        provider.recognize(b"png")
    assert "HTTP 503" in exc_info.value.message

    handler.mode = "badjson"
    with pytest.raises(OCSRUnavailableError) as exc_info:
        provider.recognize(b"png")
    assert "invalid JSON" in exc_info.value.message

    handler.mode = "slow"
    slow = HttpOCSRProvider(base_url, timeout_seconds=1)
    with pytest.raises(OCSRUnavailableError) as exc_info:
        slow.recognize(b"png")
    assert "failed or timed out" in exc_info.value.message

    unconfigured = HttpOCSRProvider("")
    assert unconfigured.is_available() is False
    with pytest.raises(OCSRUnavailableError) as exc_info:
        unconfigured.recognize(b"png")
    assert "OCSR_SIDECAR_URL is not configured" in exc_info.value.message


def test_http_provider_failure_degrades_structure_draft(mock_sidecar):
    base_url, handler = mock_sidecar
    handler.mode = "http503"
    decision = CandidateDecision(
        is_candidate=True,
        score=0.9,
        reasons=["line_drawing_on_light_background"],
        metrics={},
    )
    draft = build_structure_draft(
        page_number=1,
        asset_id=uuid.uuid4(),
        image_png=b"png",
        decision=decision,
        provider=HttpOCSRProvider(base_url, timeout_seconds=5),
        context_text="Figure 1.",
    )
    assert draft.raw_smiles is None
    assert draft.validation_status == "needs_review"
    assert any("HTTP 503" in warning for warning in draft.validation_details["warnings"])


def test_factory_selects_http_provider():
    provider = build_ocsr_provider(
        Settings(
            ocsr_engine="http",
            ocsr_sidecar_url="http://ocsr-decimer:8000",
            ocsr_sidecar_token="tok",
            ocsr_sidecar_timeout_seconds=12,
        )
    )
    assert isinstance(provider, HttpOCSRProvider)
    assert provider.base_url == "http://ocsr-decimer:8000"
    assert provider.token == "tok"
    assert provider.timeout_seconds == 12
    assert provider.is_available() is True
    assert build_ocsr_provider(Settings(ocsr_engine="http")).is_available() is False
    # Empty .env placeholder must not break Settings parsing.
    assert Settings(ocsr_sidecar_timeout_seconds="").ocsr_sidecar_timeout_seconds == 30.0


def test_sidecar_app_health_and_recognize_roundtrip():
    fake = _FakeOCSR()
    client = TestClient(create_app(provider=fake, token=""))
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {
        "status": "ok",
        "engine": "decimer",
        "available": True,
        "model_loaded": False,
    }

    payload = {"image_base64": base64.b64encode(b"png-bytes").decode("ascii")}
    response = client.post("/recognize", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["raw_smiles"] == "CC(=O)Oc1ccccc1C(=O)O"
    assert body["engine"] == "decimer"
    assert body["engine_version"] == "3.0.0"
    assert fake.images == [b"png-bytes"]
    # A successful recognition proves the model is loaded.
    assert client.get("/health").json()["model_loaded"] is True


def test_sidecar_warmup_loads_model_and_marks_health():
    fake = _FakeOCSR()
    client = TestClient(create_app(provider=fake, token=""))
    assert client.get("/health").json()["model_loaded"] is False

    response = client.post("/warmup")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["model_loaded"] is True
    assert body["engine"] == "decimer"
    assert body["engine_version"] == "3.0.0"
    assert body["raw_smiles"] == "CC(=O)Oc1ccccc1C(=O)O"
    assert body["elapsed_seconds"] >= 0
    assert len(fake.images) == 1
    assert fake.images[0].startswith(b"\x89PNG")
    assert client.get("/health").json()["model_loaded"] is True


def test_sidecar_warmup_enforces_token_and_reports_failures():
    payload = {}
    client = TestClient(create_app(provider=_FakeOCSR(), token="s3cret"))
    assert client.post("/warmup", json=payload).status_code == 401
    assert (
        client.post("/warmup", headers={"X-OCSR-Token": "s3cret"}).status_code == 200
    )

    unavailable = TestClient(
        create_app(provider=_FakeOCSR(error=OCSRUnavailableError("decimer")), token="")
    )
    assert unavailable.post("/warmup").status_code == 503
    assert unavailable.get("/health").json()["model_loaded"] is False

    crashing = TestClient(create_app(provider=_FakeOCSR(error=RuntimeError("boom")), token=""))
    assert crashing.post("/warmup").status_code == 500
    assert crashing.get("/health").json()["model_loaded"] is False


def test_sidecar_app_rejects_bad_input_and_reports_engine_failures(monkeypatch):
    client = TestClient(create_app(provider=_FakeOCSR(), token=""))
    assert client.post("/recognize", json={"image_base64": "!!!"}).status_code == 400
    assert client.post("/recognize", json={"image_base64": ""}).status_code == 422

    monkeypatch.setattr(sidecar_module, "MAX_IMAGE_BYTES", 4)
    too_big = base64.b64encode(b"12345").decode("ascii")
    assert client.post("/recognize", json={"image_base64": too_big}).status_code == 413

    unavailable = TestClient(
        create_app(provider=_FakeOCSR(error=OCSRUnavailableError("decimer")), token="")
    )
    payload = {"image_base64": base64.b64encode(b"png").decode("ascii")}
    assert unavailable.post("/recognize", json=payload).status_code == 503

    crashing = TestClient(create_app(provider=_FakeOCSR(error=RuntimeError("boom")), token=""))
    assert crashing.post("/recognize", json=payload).status_code == 500


def test_sidecar_app_enforces_optional_token():
    client = TestClient(create_app(provider=_FakeOCSR(), token="s3cret"))
    payload = {"image_base64": base64.b64encode(b"png").decode("ascii")}
    assert client.post("/recognize", json=payload).status_code == 401
    assert (
        client.post("/recognize", json=payload, headers={"X-OCSR-Token": "wrong"}).status_code
        == 401
    )
    assert (
        client.post("/recognize", json=payload, headers={"X-OCSR-Token": "s3cret"}).status_code
        == 200
    )


def test_module_level_sidecar_app_starts_without_ml_dependencies():
    client = TestClient(sidecar_module.app)
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert "engine" in body and "available" in body
    assert body["model_loaded"] is False


def test_http_provider_and_sidecar_contract_end_to_end():
    fake = _FakeOCSR()
    with _run_uvicorn(create_app(provider=fake, token="tok")) as base_url:
        provider = HttpOCSRProvider(base_url, token="tok", timeout_seconds=10)
        result = provider.recognize(b"crop-png")
        assert httpx.get(f"{base_url}/health", timeout=5).json()["model_loaded"] is True
    assert result.raw_smiles == "CC(=O)Oc1ccccc1C(=O)O"
    assert result.engine == "decimer"
    assert result.engine_version == "3.0.0"
    assert fake.images == [b"crop-png"]

    # A second sidecar instance starts cold; the warmup CLI marks it loaded.
    fresh_fake = _FakeOCSR()
    with _run_uvicorn(create_app(provider=fresh_fake, token="tok")) as fresh_url:
        cold = httpx.get(f"{fresh_url}/health", timeout=5).json()
        assert cold["model_loaded"] is False
        warm = run_warmup(fresh_url, token="tok", timeout_seconds=30)
        assert warm["status"] == "ok"
        assert warm["model_loaded"] is True
        assert len(fresh_fake.images) == 1
        assert fresh_fake.images[0].startswith(b"\x89PNG")
        assert httpx.get(f"{fresh_url}/health", timeout=5).json()["model_loaded"] is True
