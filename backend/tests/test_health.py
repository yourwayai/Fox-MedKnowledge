from fastapi.testclient import TestClient

from app.main import app


def test_health_endpoint():
    client = TestClient(app)
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert "version" in body


def test_system_info_marks_non_clinical():
    client = TestClient(app)
    res = client.get("/api/v1/system/info")
    assert res.status_code == 200
    body = res.json()
    assert body["educational_only"] is True
    assert body["clinical_decision_support"] is False
    assert body["capabilities"]["pdf_parsing"] is True
    assert body["capabilities"]["rag_chat"] is True
    assert body["capabilities"]["chemistry"] is True
    assert body["capabilities"]["ocsr"] == "disabled"
    assert body["capabilities"]["ocsr_available"] is False


def test_system_providers():
    client = TestClient(app)
    res = client.get("/api/v1/system/providers")
    assert res.status_code == 200
    providers = {p["id"]: p for p in res.json()["providers"]}
    assert "openai-compatible" in providers
    assert providers["openai-compatible"]["implemented"] is True
    assert providers["anthropic"]["implemented"] is False
