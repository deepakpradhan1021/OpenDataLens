"""
OpenDataLens — Phase 7.4 Advanced Monitoring & Audit Logging Test Suite
Verifies:
1. Operational metrics enhancements (rolling RPM, error rate percentages, last health check).
2. Structured JSON logging, contextual request injection, log injection defense, and secret scrubbing.
3. Structured audit logging engine (event schema, metadata sanitization, session masking, bounded buffer).
4. Audit querying, filtering (event type, outcome, actor), pagination, and buffer clearing.
5. Admin authentication protections on /api/admin/audit-logs and /api/admin/audit-logs/clear.
6. End-to-end audit event emissions on dataset, project, report, share, and session mutations.
7. Resilience: monitoring and audit failures never break application workflows.
"""

import os
import json
import logging
import pytest
from fastapi.testclient import TestClient

from backend.api.main import app
from core.telemetry import telemetry_collector
from core.audit_logger import audit_logger, AuditEventType, AUDIT_BUFFER_MAX_SIZE
from backend.api.logging_config import (
    StructuredJsonFormatter,
    mask_session_id,
    sanitize_message_text,
    sanitize_dict_fields,
)

client = TestClient(app)

TEST_ADMIN_KEY = "test_opendatalens_secret_admin_key_2026"


@pytest.fixture(autouse=True)
def setup_environment(monkeypatch):
    """Ensure consistent test environment with configured admin key."""
    monkeypatch.setenv("OPENDATALENS_ADMIN_KEY", TEST_ADMIN_KEY)
    monkeypatch.setenv("ENVIRONMENT", "test")
    telemetry_collector.reset_metrics()
    audit_logger.clear_events()


# ==============================================================================
# 1. OPERATIONAL MONITORING ENHANCEMENTS
# ==============================================================================

def test_operational_monitoring_error_rates_and_rolling_rpm():
    """Verify calculation of rolling RPM and explicit 4xx/5xx/total error rates."""
    telemetry_collector.reset_metrics()

    # Simulate 10 successful requests, 2 client errors (400, 404), and 1 server error (500)
    for _ in range(10):
        telemetry_collector.record_request("/api/test", 200, 15.0)
    telemetry_collector.record_request("/api/test", 400, 20.0)
    telemetry_collector.record_request("/api/test", 404, 25.0)
    telemetry_collector.record_request("/api/test", 500, 50.0)

    snapshot = telemetry_collector.get_telemetry_snapshot()
    reqs = snapshot["requests"]

    assert reqs["total"] == 13
    assert reqs["status_distribution"]["2xx"] == 10
    assert reqs["status_distribution"]["4xx"] == 2
    assert reqs["status_distribution"]["5xx"] == 1

    # Error rates
    err_rates = reqs["error_rates"]
    assert err_rates["4xx_percent"] == round((2 / 13) * 100.0, 2)
    assert err_rates["5xx_percent"] == round((1 / 13) * 100.0, 2)
    assert err_rates["total_percent"] == round((3 / 13) * 100.0, 2)

    # Rolling RPM should reflect recent requests
    assert reqs["rolling_requests_per_minute"] == 13


def test_last_health_check_tracking():
    """Verify that calling /api/health records the last successful health check timestamp."""
    snapshot_before = telemetry_collector.get_telemetry_snapshot()
    assert snapshot_before["system"]["last_health_check"] is None

    resp = client.get("/api/health")
    assert resp.status_code == 200

    snapshot_after = telemetry_collector.get_telemetry_snapshot()
    assert snapshot_after["system"]["last_health_check"] is not None
    assert "T" in snapshot_after["system"]["last_health_check"]


def test_active_sessions_in_telemetry_snapshot():
    """Verify that active session counts appear in telemetry snapshot."""
    snapshot = telemetry_collector.get_telemetry_snapshot()
    assert "active_sessions" in snapshot["system"]
    assert isinstance(snapshot["system"]["active_sessions"], int)


# ==============================================================================
# 2. STRUCTURED LOGGING & SECURITY SANITIZATION
# ==============================================================================

def test_structured_json_formatter_valid_json():
    """Verify StructuredJsonFormatter outputs single-line valid JSON with required fields."""
    formatter = StructuredJsonFormatter(environment="test")
    record = logging.LogRecord(
        name="OpenDataLens.Test",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="API operation completed successfully",
        args=(),
        exc_info=None,
    )
    record.request_id = "req-12345"
    record.http_method = "POST"
    record.route = "/api/datasets/upload"
    record.status_code = 200
    record.duration_ms = 45.67
    record.session_ref = "sess_abcdef1234567890"

    formatted = formatter.format(record)
    assert "\n" not in formatted

    parsed = json.loads(formatted)
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "OpenDataLens.Test"
    assert parsed["request_id"] == "req-12345"
    assert parsed["method"] == "POST"
    assert parsed["route"] == "/api/datasets/upload"
    assert parsed["status_code"] == 200
    assert parsed["duration_ms"] == 45.67
    assert parsed["session_ref"].startswith("sess_a")
    assert parsed["environment"] == "test"


def test_log_injection_sanitization():
    """Verify that CR/LF characters are sanitized to prevent log forging (CWE-117)."""
    malicious = "User input\r\n2026-11-23 [CRITICAL] Injected Fake Admin Event"
    cleaned = sanitize_message_text(malicious)
    assert "\r" not in cleaned
    assert "\n" not in cleaned


def test_sensitive_credential_scrubbing():
    """Verify that passwords, bearer tokens, and admin keys are scrubbed."""
    # Inline bearer token scrubbing
    text_with_token = "Authorization header: Bearer eyJhbGciOiJIUzI1NiJ9.secretpayload.sig"
    scrubbed_text = sanitize_message_text(text_with_token)
    assert "secretpayload" not in scrubbed_text
    assert "Bearer [REDACTED]" in scrubbed_text

    # Dictionary key scrubbing
    raw_dict = {
        "dataset_name": "sales.csv",
        "rows": 100,
        "password": "SuperSecretPassword123",
        "admin_key": "top_secret_admin_key",
        "nested": {
            "token": "api_token_xyz",
            "safe_metric": 42
        }
    }
    sanitized = sanitize_dict_fields(raw_dict)
    assert sanitized["password"] == "[REDACTED]"
    assert sanitized["admin_key"] == "[REDACTED]"
    assert sanitized["nested"]["token"] == "[REDACTED]"
    assert sanitized["nested"]["safe_metric"] == 42
    assert sanitized["dataset_name"] == "sales.csv"


def test_mask_session_id():
    """Verify session ID masking."""
    assert mask_session_id(None) is None
    assert mask_session_id("") is None
    assert mask_session_id("short") == "sess_***"
    masked = mask_session_id("sess_1234567890abcdef")
    assert masked == "sess_1...cdef"
    assert "1234567890" not in masked


# ==============================================================================
# 3. STRUCTURED AUDIT LOGGING ENGINE
# ==============================================================================

def test_audit_event_recording_and_schema():
    """Verify audit_logger.record_event creates compliant event records."""
    audit_logger.clear_events()

    evt = audit_logger.record_event(
        event_type=AuditEventType.DATASET_UPLOAD,
        actor_category="guest_session",
        action="Uploaded dataset 'iris.csv'",
        target_resource="ds_iris_01",
        outcome="success",
        session_id="sess_abcdef9876543210",
        request_id="req-9988",
        metadata={"rows": 150, "cols": 4, "format": "csv"},
    )

    assert evt is not None
    assert "event_id" in evt
    assert "timestamp" in evt
    assert evt["event_type"] == "dataset_upload"
    assert evt["actor_category"] == "guest_session"
    assert evt["session_ref"].startswith("sess_a")
    assert evt["outcome"] == "success"
    assert evt["metadata"]["rows"] == 150


def test_audit_log_querying_filtering_and_pagination():
    """Verify filtering by event_type, outcome, actor_category, and pagination."""
    audit_logger._buffer.clear()

    # Record 5 distinct events
    audit_logger.record_event("dataset_upload", "guest_session", "Upload 1", outcome="success")
    audit_logger.record_event("dataset_upload", "guest_session", "Upload 2", outcome="failure")
    audit_logger.record_event("report_generate", "guest_session", "Report 1", outcome="success")
    audit_logger.record_event("admin_auth_failed", "admin", "Admin attempt", outcome="failure")
    audit_logger.record_event("session_start", "guest_session", "Session start", outcome="success")

    # Filter by event_type
    events, total = audit_logger.get_events(event_type="dataset_upload")
    assert total == 2
    assert len(events) == 2
    assert all(e["event_type"] == "dataset_upload" for e in events)

    # Filter by outcome
    events, total = audit_logger.get_events(outcome="failure")
    assert total == 2
    assert all(e["outcome"] == "failure" for e in events)

    # Filter by actor_category
    events, total = audit_logger.get_events(actor_category="admin")
    assert total == 1
    assert events[0]["actor_category"] == "admin"

    # Test pagination
    events_p1, _ = audit_logger.get_events(limit=2, offset=0)
    events_p2, _ = audit_logger.get_events(limit=2, offset=2)
    assert len(events_p1) == 2
    assert len(events_p2) == 2
    assert events_p1[0]["event_id"] != events_p2[0]["event_id"]


def test_audit_log_bounded_buffer():
    """Verify that the audit buffer respects maximum capacity and does not grow unbounded."""
    audit_logger.clear_events()
    max_size = AUDIT_BUFFER_MAX_SIZE

    # Push max_size + 20 events
    for i in range(max_size + 20):
        audit_logger.record_event("test_event", "system", f"Action {i}", outcome="success")

    summary = audit_logger.get_audit_summary()
    assert summary["total_events"] == max_size


def test_audit_log_clear():
    """Verify clearing the audit log prunes all previous records and logs clearing action."""
    audit_logger.record_event("test_event", "system", "Action before clear")
    audit_logger.clear_events()

    events, total = audit_logger.get_events()
    assert total == 1
    assert events[0]["event_type"] == AuditEventType.ADMIN_AUDIT_CLEAR


# ==============================================================================
# 4. ADMIN AUDIT ENDPOINTS & SECURITY
# ==============================================================================

def test_admin_audit_logs_unauthorized_rejection():
    """Verify that unauthenticated access to /api/admin/audit-logs is rejected with 401."""
    resp = client.get("/api/admin/audit-logs")
    assert resp.status_code == 401


def test_admin_audit_logs_authenticated_access():
    """Verify authenticated access to /api/admin/audit-logs with valid X-Admin-Key."""
    audit_logger.record_event("dataset_upload", "guest_session", "Audit access test", outcome="success")

    resp = client.get("/api/admin/audit-logs", headers={"X-Admin-Key": TEST_ADMIN_KEY})
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "ok"
    assert "events" in data
    assert "total" in data
    assert "summary" in data
    assert data["total"] >= 1


def test_admin_audit_logs_clear_endpoint():
    """Verify POST /api/admin/audit-logs/clear prunes the buffer when authorized."""
    # Unauthorized
    resp_unauth = client.post("/api/admin/audit-logs/clear")
    assert resp_unauth.status_code == 401

    # Authorized
    resp_auth = client.post("/api/admin/audit-logs/clear", headers={"X-Admin-Key": TEST_ADMIN_KEY})
    assert resp_auth.status_code == 200
    assert resp_auth.json()["status"] == "cleared"

    # Check buffer now only has clearing event
    events, total = audit_logger.get_events()
    assert total == 1
    assert events[0]["event_type"] == AuditEventType.ADMIN_AUDIT_CLEAR


def test_admin_telemetry_snapshot_includes_audit_summary():
    """Verify that /api/admin/telemetry includes audit_summary."""
    resp = client.get("/api/admin/telemetry", headers={"X-Admin-Key": TEST_ADMIN_KEY})
    assert resp.status_code == 200
    data = resp.json()
    assert "audit_summary" in data
    assert "total_events" in data["audit_summary"]


# ==============================================================================
# 5. END-TO-END OPERATIONAL LIFECYCLE AUDIT EMISSION
# ==============================================================================

def test_admin_auth_failed_and_success_audit_emissions():
    """Verify that failed and successful admin logins emit auditable events."""
    audit_logger.clear_events()

    # 1. Failed admin verify
    client.get("/api/admin/verify", headers={"X-Admin-Key": "wrong_password"})
    events_fail, _ = audit_logger.get_events(event_type=AuditEventType.ADMIN_AUTH_FAILED)
    assert len(events_fail) >= 1
    assert events_fail[0]["outcome"] == "failure"

    # 2. Successful admin verify
    client.get("/api/admin/verify", headers={"X-Admin-Key": TEST_ADMIN_KEY})
    events_succ, _ = audit_logger.get_events(event_type=AuditEventType.ADMIN_AUTH_SUCCESS)
    assert len(events_succ) >= 1
    assert events_succ[0]["outcome"] == "success"


def test_dataset_upload_and_delete_audit_emissions():
    """Verify that dataset upload and workspace clear emit audit records."""
    audit_logger.clear_events()

    csv_content = b"feature1,feature2,target\n1.0,2.0,0\n3.0,4.0,1\n"
    files = {"file": ("test_audit_dataset.csv", csv_content, "text/csv")}
    resp = client.post("/api/datasets/upload-file", files=files, data={"session_id": "test_sess_01"})
    assert resp.status_code == 200

    events, total = audit_logger.get_events(event_type=AuditEventType.DATASET_UPLOAD)
    assert total >= 1
    assert events[0]["outcome"] == "success"
    assert events[0]["metadata"]["filename"] == "test_audit_dataset.csv"

    # Clear workspace
    resp_clear = client.post("/api/datasets/clear-workspace?session_id=test_sess_01")
    assert resp_clear.status_code == 200
    events_del, _ = audit_logger.get_events(event_type=AuditEventType.DATASET_DELETE)
    assert len(events_del) >= 1
