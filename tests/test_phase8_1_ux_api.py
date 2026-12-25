"""
Phase 8.1 API UX Contract Tests:
Ensures fresh-session empty queries return clean HTTP 200 states when `allow_empty=true`
while preserving strict backward-compatible 404 defaults.
"""

from fastapi.testclient import TestClient
from backend.api.main import app

client = TestClient(app)


def test_active_dataset_allow_empty_preserves_default_404():
    sid = "sess_empty_8_1_check_0001"
    r404 = client.get("/api/datasets/active", params={"session_id": sid})
    assert r404.status_code == 404

    r200 = client.get("/api/datasets/active", params={"session_id": sid, "allow_empty": True})
    assert r200.status_code == 200
    body = r200.json()
    assert body["active"] is False
    assert body["records"] == []


def test_model_comparison_allow_empty_preserves_default_404():
    sid = "sess_empty_8_1_check_0002"
    r404 = client.get("/api/evaluation/comparison", params={"session_id": sid})
    assert r404.status_code == 404

    r200 = client.get("/api/evaluation/comparison", params={"session_id": sid, "allow_empty": True})
    assert r200.status_code == 200
    body = r200.json()
    assert body["has_models"] is False
    assert body["scoreboard"] == []
    assert body["champion"] is None
