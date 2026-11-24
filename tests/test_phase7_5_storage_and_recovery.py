"""
OpenDataLens — Automated Test Suite for Phase 7.5
Tests StorageManager resilience, BackupManager disaster recovery engine,
Zip-Slip protection, atomic staging restore, admin DR endpoints, and security headers.
"""

import os
import io
import json
import uuid
import zipfile
import pytest
from fastapi.testclient import TestClient

from backend.api.main import app
from core.storage_manager import storage_manager, StorageManager
from core.backup_manager import backup_manager, BackupManager
from core.audit_logger import audit_logger, AuditEventType
from core.project_store import save_project, get_project
from core.share_store import create_share_link, get_shared_report
from backend.api.session_store import store

TEST_ADMIN_KEY = "test-phase7-5-admin-secret-key-32chars"


@pytest.fixture(autouse=True)
def setup_test_env(monkeypatch, tmp_path):
    """Isolates storage directories and configures test admin key."""
    test_storage = tmp_path / "test_storage"
    monkeypatch.setenv("OPENDATALENS_STORAGE_DIR", str(test_storage))
    monkeypatch.setenv("OPENDATALENS_PROJECTS_DIR", str(test_storage / "projects"))
    monkeypatch.setenv("OPENDATALENS_SHARES_DIR", str(test_storage / "shares"))
    monkeypatch.setenv("OPENDATALENS_BACKUPS_DIR", str(test_storage / "backups"))
    monkeypatch.setenv("OPENDATALENS_ADMIN_KEY", TEST_ADMIN_KEY)
    monkeypatch.setenv("ENVIRONMENT", "testing")

    # Clear rate limit and audit buffer for clean isolation
    audit_logger._buffer.clear()
    storage_manager.ensure_storage_directories()


@pytest.fixture
def client():
    return TestClient(app)


# -----------------------------------------------------------------------------
# 1. StorageManager Unit Tests
# -----------------------------------------------------------------------------

def test_storage_manager_directory_resolution():
    base = storage_manager.get_base_storage_dir()
    proj = storage_manager.get_projects_dir()
    shares = storage_manager.get_shares_dir()
    backups = storage_manager.get_backups_dir()

    assert os.path.exists(base)
    assert os.path.exists(proj)
    assert os.path.exists(shares)
    assert os.path.exists(backups)


def test_storage_manager_health_check():
    health = storage_manager.check_storage_health()
    assert health["status"] in ("healthy", "degraded")
    assert health["writable"] is True
    assert health["disk"]["total_mb"] > 0
    assert health["disk"]["free_mb"] > 0
    assert "projects" in health["counts"]
    assert "shares" in health["counts"]
    assert "backups" in health["counts"]


def test_storage_manager_atomic_write(tmp_path):
    target = tmp_path / "test_atomic.txt"
    storage_manager.atomic_write(str(target), "hello world atomic")

    assert os.path.exists(target)
    with open(target, "r", encoding="utf-8") as f:
        assert f.read() == "hello world atomic"


# -----------------------------------------------------------------------------
# 2. BackupManager Unit & Security Tests
# -----------------------------------------------------------------------------

def test_backup_manager_create_and_validate_backup():
    # 1. Create a synthetic project
    session_id = "test-session-dr-12345"
    session = store.get_or_create_session(session_id)
    session["metadata"] = {"name": "TestDS", "total_rows": 100, "total_columns": 5}
    session["clean_history"] = [{"step": 1, "action": "remove_nulls"}]
    proj = save_project(session_id=session_id, name="DR Test Project")
    assert proj["id"] is not None

    # 2. Create a system backup
    res = backup_manager.create_system_backup(actor="test_admin", note="DR Unit Test")
    assert res["status"] == "success"
    assert res["backup_id"] is not None
    assert res["size_bytes"] > 0
    assert res["counts"]["projects"] >= 1

    # 3. Read archive bytes and validate
    backup_path = os.path.join(storage_manager.get_backups_dir(), res["filename"])
    assert os.path.exists(backup_path)
    with open(backup_path, "rb") as f:
        archive_bytes = f.read()

    is_valid, msg, manifest = backup_manager.validate_backup_archive(archive_bytes)
    assert is_valid is True
    assert manifest is not None
    assert manifest["backup_id"] == res["backup_id"]
    assert manifest["signature_valid"] is True
    assert len(manifest["files"]) > 0


def test_backup_manager_zip_slip_rejection():
    # Attempt extraction of dangerous paths
    dest = storage_manager.get_base_storage_dir()

    with pytest.raises(ValueError, match="path traversal sequence|Zip-Slip exploit"):
        backup_manager.validate_safe_zip_entry(dest, "../../etc/passwd")

    with pytest.raises(ValueError, match="path traversal sequence|Zip-Slip exploit"):
        backup_manager.validate_safe_zip_entry(dest, "../../../Windows/System32/calc.exe")

    with pytest.raises(ValueError, match="path traversal sequence|Zip-Slip exploit"):
        backup_manager.validate_safe_zip_entry(dest, "/absolute/path/override")


def test_backup_manager_corrupted_archive_validation():
    # Empty bytes
    valid, msg, _ = backup_manager.validate_backup_archive(b"")
    assert valid is False

    # Random non-zip bytes
    valid, msg, _ = backup_manager.validate_backup_archive(b"this is definitely not a zip file content")
    assert valid is False

    # Zip missing manifest.json
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("test.txt", "content")
    valid, msg, _ = backup_manager.validate_backup_archive(buf.getvalue())
    assert valid is False
    assert "manifest.json" in msg


def test_backup_manager_restore_system_backup():
    # 1. Create a project
    session_id = "session-dr-pre-restore-1"
    session = store.get_or_create_session(session_id)
    session["metadata"] = {"name": "PreRestoreDS", "total_rows": 50, "total_columns": 3}
    proj = save_project(session_id=session_id, name="Pre-Restore Project")
    proj_id = proj["id"]

    # 2. Create backup archive
    res = backup_manager.create_system_backup(actor="test_admin")
    backup_path = os.path.join(storage_manager.get_backups_dir(), res["filename"])
    with open(backup_path, "rb") as f:
        archive_bytes = f.read()

    # 3. Simulate disaster (wipe out projects directory)
    projects_dir = storage_manager.get_projects_dir()
    for fname in os.listdir(projects_dir):
        os.remove(os.path.join(projects_dir, fname))

    assert get_project(proj_id, session_id="session-dr-pre-restore-1") is None

    # 4. Perform atomic restore
    restore_res = backup_manager.restore_system_backup(archive_bytes, actor="test_admin_restore")
    assert restore_res["status"] == "restored"
    assert restore_res["projects_restored"] >= 1

    # 5. Verify project is restored and fully queryable
    restored_proj = get_project(proj_id, session_id="session-dr-pre-restore-1")
    assert restored_proj is not None
    assert restored_proj["name"] == "Pre-Restore Project"


# -----------------------------------------------------------------------------
# 3. Admin DR API Endpoints Tests
# -----------------------------------------------------------------------------

def test_admin_storage_health_endpoint(client):
    # Unauthenticated -> 401
    res_unauth = client.get("/api/admin/storage/health")
    assert res_unauth.status_code == 401

    # Authenticated -> 200
    res = client.get("/api/admin/storage/health", headers={"X-Admin-Key": TEST_ADMIN_KEY})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] in ("healthy", "degraded")
    assert data["writable"] is True


def test_admin_backup_lifecycle_endpoints(client):
    headers = {"X-Admin-Key": TEST_ADMIN_KEY}

    # 1. Check backup status
    status_res = client.get("/api/admin/backup/status", headers=headers)
    assert status_res.status_code == 200
    assert "total_backups" in status_res.json()

    # 2. Create backup snapshot
    create_res = client.post("/api/admin/backup/create?note=EndpointTest", headers=headers)
    assert create_res.status_code == 200
    create_data = create_res.json()
    assert create_data["status"] == "success"
    assert create_data["filename"].endswith(".zip")

    # 3. Download backup archive
    dl_res = client.get("/api/admin/backup/download", headers=headers)
    assert dl_res.status_code == 200
    assert dl_res.headers["content-type"] == "application/zip"
    archive_bytes = dl_res.content
    assert len(archive_bytes) > 0

    # 4. Restore backup from uploaded archive
    files = {"file": ("test_backup.zip", archive_bytes, "application/zip")}
    restore_res = client.post("/api/admin/backup/restore?preserve_existing=true", headers=headers, files=files)
    assert restore_res.status_code == 200
    restore_data = restore_res.json()
    assert restore_data["status"] == "restored"

    # 5. Verify audit log contains ADMIN_BACKUP_CREATE and ADMIN_BACKUP_RESTORE
    audit_res = client.get("/api/admin/audit-logs", headers=headers)
    assert audit_res.status_code == 200
    events = [e["event_type"] for e in audit_res.json()["events"]]
    assert AuditEventType.ADMIN_BACKUP_CREATE in events
    assert AuditEventType.ADMIN_BACKUP_RESTORE in events


# -----------------------------------------------------------------------------
# 4. Security Headers Middleware Tests
# -----------------------------------------------------------------------------

def test_security_headers_middleware(client):
    res = client.get("/api/health")
    assert res.status_code == 200

    # Verify security headers
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"
    assert res.headers.get("X-XSS-Protection") == "1; mode=block"
    assert res.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "camera=()" in res.headers.get("Permissions-Policy", "")


def test_health_endpoint_storage_fields(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert "storage_status" in data
    assert "storage_free_mb" in data
    assert "total_backups" in data
    assert data["storage_status"] in ("healthy", "degraded", "operational")
