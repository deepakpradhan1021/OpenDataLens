"""
OpenDataLens — Automated Test Suite for Phase 7.5 & 7.5.1
Tests StorageManager durability classification, BackupManager HMAC security (fail-closed),
strict archive validation (Zip-Slip, duplicates, unexpected files, checksums, zip bombs),
complete restoration (projects, datasets, shares, audit logs, telemetry), transactional
two-phase rollback, admin DR endpoints, and security headers.
"""

import os
import io
import json
import hmac
import hashlib
import secrets
import zipfile
import pytest
import pandas as pd
from fastapi.testclient import TestClient

from backend.api.main import app
from core.storage_manager import storage_manager
from core.backup_manager import (
    backup_manager,
    BackupManager,
    BackupConfigurationError,
    MAX_BACKUP_ARCHIVE_BYTES,
)
from core.audit_logger import audit_logger, AuditEventType
from core.telemetry import telemetry_collector
from core.project_store import save_project, get_project, load_project
from core.share_store import create_share_link, get_shared_report
from backend.api.session_store import store

TEST_ADMIN_KEY = "test-phase7-5-admin-secret-key-32chars"
TEST_BACKUP_SECRET = "test-phase7-5-1-backup-hmac-secret-key-48chars-xyz!"
LEAKED_LEGACY_KEY = "opendatalens-production-backup-hmac-shared-key-2026"


@pytest.fixture(autouse=True)
def setup_test_env(monkeypatch, tmp_path):
    """Isolates storage directories and configures test admin + backup signing keys."""
    test_storage = tmp_path / "test_storage"
    monkeypatch.setenv("OPENDATALENS_STORAGE_DIR", str(test_storage))
    monkeypatch.setenv("OPENDATALENS_PROJECTS_DIR", str(test_storage / "projects"))
    monkeypatch.setenv("OPENDATALENS_SHARES_DIR", str(test_storage / "shares"))
    monkeypatch.setenv("OPENDATALENS_BACKUPS_DIR", str(test_storage / "backups"))
    monkeypatch.setenv("OPENDATALENS_ADMIN_KEY", TEST_ADMIN_KEY)
    monkeypatch.setenv("OPENDATALENS_SECRET_KEY", TEST_BACKUP_SECRET)
    monkeypatch.delenv("OPENDATALENS_VERIFIED_PERSISTENT_STORAGE", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv("RENDER_SERVICE_ID", raising=False)
    monkeypatch.delenv("RENDER_INSTANCE_ID", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "testing")

    audit_logger._buffer.clear()
    telemetry_collector.reset_metrics()
    storage_manager.ensure_storage_directories()


@pytest.fixture
def client():
    return TestClient(app)


def _build_custom_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _sign_payload(manifest_body: dict, secret_str: str) -> str:
    canonical = json.dumps(manifest_body, sort_keys=True, separators=(",", ":"))
    return hmac.new(secret_str.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


# -----------------------------------------------------------------------------
# 1. StorageManager Unit & Durability Classification Tests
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


def test_storage_mount_classification_truthful(monkeypatch, tmp_path):
    # 1. Custom dir configured WITHOUT restart verification -> configured_unverified (never persistent_volume)
    health_unverified = storage_manager.check_storage_health()
    assert health_unverified["mount_type"] == "configured_unverified"
    assert health_unverified["durability_verified"] is False
    assert "NOT been verified" in health_unverified["durability_note"]

    # 2. Render runtime detection using realistic srv-* service ID and missing OPENDATALENS_STORAGE_DIR
    monkeypatch.delenv("OPENDATALENS_STORAGE_DIR", raising=False)
    monkeypatch.delenv("OPENDATALENS_PROJECTS_DIR", raising=False)
    monkeypatch.delenv("OPENDATALENS_SHARES_DIR", raising=False)
    monkeypatch.delenv("OPENDATALENS_BACKUPS_DIR", raising=False)
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-abc123xyz")
    health_render = storage_manager.check_storage_health()
    assert health_render["is_render_runtime"] is True
    assert health_render["mount_type"] == "ephemeral_container"
    assert health_render["durability_verified"] is False

    # 3. Verified persistent mount when explicitly attested
    verified_dir = tmp_path / "verified_disk"
    monkeypatch.setenv("OPENDATALENS_STORAGE_DIR", str(verified_dir))
    monkeypatch.setenv("OPENDATALENS_VERIFIED_PERSISTENT_STORAGE", "true")
    health_verified = storage_manager.check_storage_health()
    assert health_verified["mount_type"] == "verified_persistent"
    assert health_verified["durability_verified"] is True

    # 4. Separate directory override detection
    separate_proj = tmp_path / "external_projects_mount"
    monkeypatch.setenv("OPENDATALENS_PROJECTS_DIR", str(separate_proj))
    assert storage_manager.has_separate_dir_overrides() is True


# -----------------------------------------------------------------------------
# 2. Backup HMAC Security (Fail-Closed & Key Strength)
# -----------------------------------------------------------------------------

def test_hmac_missing_secret_fails_closed(monkeypatch, client):
    monkeypatch.delenv("OPENDATALENS_SECRET_KEY", raising=False)

    configured, reason = backup_manager.get_signing_key_status()
    assert configured is False
    assert reason == "missing"

    with pytest.raises(BackupConfigurationError, match="OPENDATALENS_SECRET_KEY"):
        backup_manager.create_system_backup(actor="admin")

    valid, msg, manifest = backup_manager.validate_backup_archive(b"PK\x03\x04dummy")
    assert valid is False
    assert "OPENDATALENS_SECRET_KEY" in msg
    assert manifest is None

    with pytest.raises(BackupConfigurationError):
        backup_manager.restore_system_backup(b"PK\x03\x04dummy", actor="admin")

    # Application stays operational even when backup signing key is unconfigured
    health_res = client.get("/api/health")
    assert health_res.status_code == 200

    headers = {"X-Admin-Key": TEST_ADMIN_KEY}
    status_res = client.get("/api/admin/backup/status", headers=headers)
    assert status_res.status_code == 200
    assert status_res.json()["signing_configured"] is False
    assert status_res.json()["backup_enabled"] is False

    create_res = client.post("/api/admin/backup/create", headers=headers)
    assert create_res.status_code == 503

    restore_res = client.post(
        "/api/admin/backup/restore",
        headers=headers,
        files={"file": ("bkp.zip", b"dummy", "application/zip")},
    )
    assert restore_res.status_code == 503


def test_hmac_weak_and_compromised_keys_rejected(monkeypatch):
    # 1. Exposed legacy fallback key must always be rejected
    monkeypatch.setenv("OPENDATALENS_SECRET_KEY", LEAKED_LEGACY_KEY)
    ok, reason = backup_manager.get_signing_key_status()
    assert ok is False
    assert reason == "compromised_default"

    # 2. Too short (< 32 bytes)
    monkeypatch.setenv("OPENDATALENS_SECRET_KEY", "short_key_123")
    ok, reason = backup_manager.get_signing_key_status()
    assert ok is False
    assert reason == "weak_length"

    # 3. Pure 32-hex chars (only 16 random bytes -> insufficient)
    monkeypatch.setenv("OPENDATALENS_SECRET_KEY", secrets.token_hex(16))
    ok, reason = backup_manager.get_signing_key_status()
    assert ok is False
    assert reason == "weak_length"

    # 4. Low-entropy repeated string (non-hex and 64-char hex)
    monkeypatch.setenv("OPENDATALENS_SECRET_KEY", "X" * 48)
    ok, reason = backup_manager.get_signing_key_status()
    assert ok is False
    assert reason == "weak_entropy"

    monkeypatch.setenv("OPENDATALENS_SECRET_KEY", "A" * 64)
    ok, reason = backup_manager.get_signing_key_status()
    assert ok is False
    assert reason == "weak_entropy"

    # 5. Strong 32-byte hex (64 hex chars) and urlsafe base64 keys pass
    monkeypatch.setenv("OPENDATALENS_SECRET_KEY", secrets.token_hex(32))
    ok, reason = backup_manager.get_signing_key_status()
    assert ok is True
    assert reason == "configured"

    monkeypatch.setenv("OPENDATALENS_SECRET_KEY", secrets.token_urlsafe(32))
    ok, reason = backup_manager.get_signing_key_status()
    assert ok is True
    assert reason == "configured"


def test_hmac_invalid_modified_missing_and_forged_signatures_rejected():
    # Create a real valid backup first
    res = backup_manager.create_system_backup(actor="admin", note="ValidBackup")
    backup_path = os.path.join(storage_manager.get_backups_dir(), res["filename"])
    with open(backup_path, "rb") as f:
        valid_bytes = f.read()

    # Read archive contents
    with zipfile.ZipFile(io.BytesIO(valid_bytes), "r") as zf:
        entries = {name: zf.read(name) for name in zf.namelist()}

    manifest_full = json.loads(entries["manifest.json"].decode("utf-8"))
    manifest_body = manifest_full["manifest"]
    valid_sig = manifest_full["signature"]

    # 1. Invalid / flipped signature character
    tampered_sig = ("0" if valid_sig[0] != "0" else "1") + valid_sig[1:]
    bad_sig_entries = dict(entries)
    bad_sig_entries["manifest.json"] = json.dumps({"manifest": manifest_body, "signature": tampered_sig}).encode("utf-8")
    ok, msg, m = backup_manager.validate_backup_archive(_build_custom_zip(bad_sig_entries))
    assert ok is False
    assert m is None
    assert "signature" in msg.lower()
    assert TEST_BACKUP_SECRET not in msg

    # 2. Missing signature
    no_sig_entries = dict(entries)
    no_sig_entries["manifest.json"] = json.dumps({"manifest": manifest_body}).encode("utf-8")
    ok, msg, _ = backup_manager.validate_backup_archive(_build_custom_zip(no_sig_entries))
    assert ok is False

    # 3. Malformed signature (short/non-hex)
    malformed_sig_entries = dict(entries)
    malformed_sig_entries["manifest.json"] = json.dumps({"manifest": manifest_body, "signature": "not-a-valid-hex-sig"}).encode("utf-8")
    ok, msg, _ = backup_manager.validate_backup_archive(_build_custom_zip(malformed_sig_entries))
    assert ok is False

    # 4. Modified manifest without re-signing
    mod_manifest = dict(manifest_body)
    mod_manifest["note"] = "attacker modified note"
    mod_entries = dict(entries)
    mod_entries["manifest.json"] = json.dumps({"manifest": mod_manifest, "signature": valid_sig}).encode("utf-8")
    ok, msg, _ = backup_manager.validate_backup_archive(_build_custom_zip(mod_entries))
    assert ok is False
    assert "signature" in msg.lower()

    # 5. Legacy leaked fallback-signed archive MUST be rejected (no legacy bypass)
    legacy_sig = _sign_payload(manifest_body, LEAKED_LEGACY_KEY)
    forged_entries = dict(entries)
    forged_entries["manifest.json"] = json.dumps({"manifest": manifest_body, "signature": legacy_sig}).encode("utf-8")
    forged_zip = _build_custom_zip(forged_entries)
    ok, msg, _ = backup_manager.validate_backup_archive(forged_zip)
    assert ok is False
    with pytest.raises(ValueError, match="rejected"):
        backup_manager.restore_system_backup(forged_zip, actor="attacker")


# -----------------------------------------------------------------------------
# 3. Strict Archive Security & Validation Tests
# -----------------------------------------------------------------------------

def test_backup_manager_create_and_validate_backup():
    session_id = "test-session-dr-12345"
    session = store.get_or_create_session(session_id)
    session["metadata"] = {"name": "TestDS", "total_rows": 100, "total_columns": 5}
    session["clean_history"] = [{"step": 1, "action": "remove_nulls"}]
    proj = save_project(session_id=session_id, name="DR Test Project")
    assert proj["id"] is not None

    res = backup_manager.create_system_backup(actor="test_admin", note="DR Unit Test")
    assert res["status"] == "success"
    assert res["backup_id"] is not None
    assert res["size_bytes"] > 0
    assert res["counts"]["projects"] >= 1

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
    dest = storage_manager.get_base_storage_dir()

    for evil_path in (
        "../../etc/passwd",
        "../../../Windows/System32/calc.exe",
        "..\\..\\evil.json",
        "/absolute/path/override",
        "C:\\Windows\\system.ini",
        "projects/bad\x00name.json",
        "projects/.hidden.json",
    ):
        with pytest.raises(ValueError):
            backup_manager.validate_safe_zip_entry(dest, evil_path)


def test_backup_manager_corrupted_archive_validation():
    valid, msg, _ = backup_manager.validate_backup_archive(b"")
    assert valid is False

    valid, msg, _ = backup_manager.validate_backup_archive(b"this is definitely not a zip file content")
    assert valid is False

    # Zip with disallowed file or missing manifest
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("audit/audit_trail.json", "[]")
    valid, msg, _ = backup_manager.validate_backup_archive(buf.getvalue())
    assert valid is False
    assert "manifest.json" in msg


def test_archive_security_checksum_unexpected_duplicate_and_bomb():
    # Prepare signed base archive
    session_id = "test-sec-archive-1"
    session = store.get_or_create_session(session_id)
    session["metadata"] = {"name": "SecDS", "total_rows": 10, "total_columns": 2}
    save_project(session_id=session_id, name="Security Proj")

    res = backup_manager.create_system_backup(actor="admin")
    backup_path = os.path.join(storage_manager.get_backups_dir(), res["filename"])
    with open(backup_path, "rb") as f:
        valid_bytes = f.read()

    with zipfile.ZipFile(io.BytesIO(valid_bytes), "r") as zf:
        entries = {name: zf.read(name) for name in zf.namelist()}

    manifest_full = json.loads(entries["manifest.json"].decode("utf-8"))
    manifest_body = manifest_full["manifest"]
    proj_arcname = next(k for k in manifest_body["files"] if k.startswith("projects/"))

    # 1. Checksum mismatch even with re-signed stale hash
    tampered_entries = dict(entries)
    tampered_entries[proj_arcname] = b'{"tampered": true}'
    ok, msg, _ = backup_manager.validate_backup_archive(_build_custom_zip(tampered_entries))
    assert ok is False

    # 2. Unexpected unsigned extra file added alongside valid signed manifest
    extra_entries = dict(entries)
    extra_entries["projects/12345678-1234-1234-1234-123456789012.json"] = b'{"id": "12345678-1234-1234-1234-123456789012"}'
    ok, msg, _ = backup_manager.validate_backup_archive(_build_custom_zip(extra_entries))
    assert ok is False
    assert "unexpected" in msg.lower()

    # 3. Forbidden file extension even inside ZIP
    evil_ext_entries = dict(entries)
    evil_ext_entries["projects/malicious.py"] = b"import os; os.system('id')"
    ok, msg, _ = backup_manager.validate_backup_archive(_build_custom_zip(evil_ext_entries))
    assert ok is False
    assert "unexpected" in msg.lower() or "disallowed" in msg.lower()

    # 4. Duplicate ZIP entry rejection
    dup_buf = io.BytesIO()
    with zipfile.ZipFile(dup_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for k, v in entries.items():
            zf.writestr(k, v)
        zf.writestr(proj_arcname, entries[proj_arcname])
    ok, msg, _ = backup_manager.validate_backup_archive(dup_buf.getvalue())
    assert ok is False
    assert "duplicate" in msg.lower()

    # 5. Encrypted ZIP entry rejection (mark central directory entry flag_bits after writestr)
    enc_buf = io.BytesIO()
    with zipfile.ZipFile(enc_buf, "w") as zf:
        zf.writestr("audit/audit_trail.json", b"[]")
        zf.infolist()[-1].flag_bits |= 0x1
        zf.writestr("manifest.json", entries["manifest.json"])
    ok, msg, _ = backup_manager.validate_backup_archive(enc_buf.getvalue())
    assert ok is False
    assert "encrypted" in msg.lower()

    # 6. Symlink ZIP entry rejection
    sym_buf = io.BytesIO()
    with zipfile.ZipFile(sym_buf, "w") as zf:
        zi = zipfile.ZipInfo("shares/symlink_share.json")
        zi.external_attr = 0o120777 << 16
        zf.writestr(zi, b"/etc/passwd")
        zf.writestr("manifest.json", entries["manifest.json"])
    ok, msg, _ = backup_manager.validate_backup_archive(sym_buf.getvalue())
    assert ok is False
    assert "symbolic link" in msg.lower()

    # 7. Decompression bomb defense (highly compressible 2 MB zeros compressed to ~2 KB -> ratio ~1000x)
    bomb_data = b'{"id": "12345678-1234-1234-1234-123456789012", "pad": "' + (b"0" * (2 * 1024 * 1024)) + b'"}'
    bomb_catalog = {
        "projects/12345678-1234-1234-1234-123456789012.json": {
            "sha256": BackupManager.compute_sha256(bomb_data),
            "size_bytes": len(bomb_data),
        }
    }
    bomb_manifest = {
        "backup_id": "bomb-test-1",
        "created_at": "2026-12-15T20:00:00+00:00",
        "version": "1.0.0",
        "counts": {"total_files": 1},
        "files": bomb_catalog,
    }
    bomb_zip = _build_custom_zip({
        "projects/12345678-1234-1234-1234-123456789012.json": bomb_data,
        "manifest.json": json.dumps({
            "manifest": bomb_manifest,
            "signature": _sign_payload(bomb_manifest, TEST_BACKUP_SECRET),
        }).encode("utf-8"),
    })
    ok, msg, _ = backup_manager.validate_backup_archive(bomb_zip)
    assert ok is False
    assert "compression ratio" in msg.lower() or "bomb" in msg.lower()


# -----------------------------------------------------------------------------
# 4. Complete Restoration & Preserve/Replace Modes Tests
# -----------------------------------------------------------------------------

def test_backup_manager_restore_system_backup():
    session_id = "session-dr-pre-restore-1"
    session = store.get_or_create_session(session_id)
    session["metadata"] = {"name": "PreRestoreDS", "total_rows": 50, "total_columns": 3}
    proj = save_project(session_id=session_id, name="Pre-Restore Project")
    proj_id = proj["id"]

    res = backup_manager.create_system_backup(actor="test_admin")
    backup_path = os.path.join(storage_manager.get_backups_dir(), res["filename"])
    with open(backup_path, "rb") as f:
        archive_bytes = f.read()

    projects_dir = storage_manager.get_projects_dir()
    for fname in os.listdir(projects_dir):
        os.remove(os.path.join(projects_dir, fname))

    assert get_project(proj_id, session_id="session-dr-pre-restore-1") is None

    restore_res = backup_manager.restore_system_backup(archive_bytes, actor="test_admin_restore")
    assert restore_res["status"] == "restored"
    assert restore_res["projects_restored"] >= 1

    restored_proj = get_project(proj_id, session_id="session-dr-pre-restore-1")
    assert restored_proj is not None
    assert restored_proj["name"] == "Pre-Restore Project"


def test_complete_restoration_projects_datasets_shares_audit_telemetry():
    # 1. Populate Project + DataFrame, Share, Audit Events (>100 limit regression check!), and Telemetry
    sid = "session-complete-dr-01"
    df = pd.DataFrame({"age": [21, 34, 45], "score": [88.5, 92.0, 76.5], "target": [1, 1, 0]})
    store.set_dataset(sid, df, metadata={"name": "CompleteDS"})
    proj = save_project(session_id=sid, name="Complete DR Project")
    proj_id = proj["id"]

    share = create_share_link(session_id=sid, title="DR Share Snapshot")
    share_token = share["token"]

    # Record 125 audit events to verify export_events is NOT truncated at 100
    for i in range(125):
        audit_logger.record_event(
            event_type=AuditEventType.DATASET_UPLOAD,
            actor_category="guest_session",
            action=f"Audit event #{i}",
            session_id=sid,
            outcome="success",
        )

    # Record telemetry state
    telemetry_collector.record_request("/api/datasets/upload", 200, 42.5)
    telemetry_collector.record_request("/api/datasets/upload", 400, 12.5)
    telemetry_collector.increment_event("upload_failures")
    telemetry_collector.record_health_check()

    # 2. Create backup
    res = backup_manager.create_system_backup(actor="admin", note="Complete State")
    assert res["counts"]["audit_events"] == 125
    backup_path = os.path.join(storage_manager.get_backups_dir(), res["filename"])
    with open(backup_path, "rb") as f:
        archive_bytes = f.read()

    # 3. Wipe all local storage AND in-memory singletons + session dataset
    for d in (storage_manager.get_projects_dir(), storage_manager.get_shares_dir()):
        for fname in os.listdir(d):
            os.remove(os.path.join(d, fname))
    audit_logger._buffer.clear()
    telemetry_collector.reset_metrics()

    # 4. Restore completely with preserve_existing=False
    restore_res = backup_manager.restore_system_backup(archive_bytes, actor="admin", preserve_existing=False)
    assert restore_res["status"] == "restored"
    assert restore_res["projects_restored"] == 1
    assert restore_res["project_datasets_restored"] == 1
    assert restore_res["shares_restored"] == 1
    assert restore_res["audit_events_restored"] == 125
    assert restore_res["telemetry_restored"] is True
    assert restore_res["rollback_protected"] is True

    # 5. Verify Project + DataFrame loads cleanly into a fresh session with matching owner
    fresh_load = load_project(proj_id, session_id=sid)
    assert fresh_load["rows"] == 3
    assert fresh_load["columns"] == 3

    # 6. Verify Share link restored cleanly
    restored_share = get_shared_report(share_token)
    assert restored_share["status"] == "active"
    assert restored_share["title"] == "DR Share Snapshot"

    # 7. Verify all 125 original audit events (+ 2 backup lifecycle events from create/restore)
    exported = audit_logger.export_events()
    assert len(exported) >= 126
    actions = [e["action"] for e in exported]
    assert "Audit event #0" in actions
    assert "Audit event #124" in actions
    # Verify chronological order strictly preserved
    timestamps = [e["timestamp"] for e in exported]
    assert timestamps == sorted(timestamps)

    # 8. Verify Telemetry restored accurately
    snap = telemetry_collector.get_telemetry_snapshot()
    assert snap["requests"]["total"] == 2
    assert snap["requests"]["status_distribution"]["2xx"] == 1
    assert snap["requests"]["status_distribution"]["4xx"] == 1
    assert snap["events"]["upload_failures"] == 1
    assert snap["system"]["last_health_check"] is not None
    assert snap["latency"]["count"] == 2


def test_restore_preserve_vs_replace_modes():
    # Create State A
    sid_a = "session-mode-a-0001"
    store.get_or_create_session(sid_a)["metadata"] = {"name": "DS_A", "total_rows": 5, "total_columns": 2}
    proj_a = save_project(session_id=sid_a, name="Project A")
    share_a = create_share_link(session_id=sid_a, title="Share A")
    evt_a = audit_logger.record_event("dataset_upload", "guest_session", "Event State A", outcome="success")

    res_a = backup_manager.create_system_backup(actor="admin", note="State A")
    with open(os.path.join(storage_manager.get_backups_dir(), res_a["filename"]), "rb") as f:
        bytes_a = f.read()

    # Move into State B (add Project B, Share B, Event B)
    sid_b = "session-mode-b-0002"
    store.get_or_create_session(sid_b)["metadata"] = {"name": "DS_B", "total_rows": 8, "total_columns": 2}
    proj_b = save_project(session_id=sid_b, name="Project B")
    share_b = create_share_link(session_id=sid_b, title="Share B")
    audit_logger.record_event("project_create", "guest_session", "Event State B", outcome="success")

    # 1. Merge / Preserve existing mode
    backup_manager.restore_system_backup(bytes_a, actor="admin", preserve_existing=True)
    assert get_project(proj_a["id"], session_id=sid_a) is not None
    assert get_project(proj_b["id"], session_id=sid_b) is not None
    assert get_shared_report(share_a["token"])["status"] == "active"
    assert get_shared_report(share_b["token"])["status"] == "active"
    # Verify Event A was not duplicated
    events_now = audit_logger.export_events()
    assert sum(1 for e in events_now if e["event_id"] == evt_a["event_id"]) == 1
    assert any(e["action"] == "Event State B" for e in events_now)

    # 2. Replace existing mode
    backup_manager.restore_system_backup(bytes_a, actor="admin", preserve_existing=False)
    assert get_project(proj_a["id"], session_id=sid_a) is not None
    assert get_project(proj_b["id"], session_id=sid_b) is None
    assert get_shared_report(share_a["token"])["status"] == "active"
    assert get_shared_report(share_b["token"])["status"] == "not_found"
    events_replaced = audit_logger.export_events()
    assert not any(e["action"] == "Event State B" for e in events_replaced)


def test_restore_handles_missing_optional_components_safely():
    # Minimal signed backup containing only a project JSON (no audit/telemetry entries)
    pid = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    proj_bytes = json.dumps({"id": pid, "name": "Minimal Proj", "owner_session_id": "sess_min_1234"}).encode("utf-8")
    arcname = f"projects/{pid}.json"
    catalog = {
        arcname: {
            "sha256": BackupManager.compute_sha256(proj_bytes),
            "size_bytes": len(proj_bytes),
        }
    }
    manifest_body = {
        "backup_id": "minimal-1",
        "created_at": "2026-12-15T20:00:00+00:00",
        "version": "1.0.0",
        "counts": {"projects": 1, "shares": 0, "audit_events": 0, "total_files": 1},
        "files": catalog,
    }
    minimal_zip = _build_custom_zip({
        arcname: proj_bytes,
        "manifest.json": json.dumps({
            "manifest": manifest_body,
            "signature": _sign_payload(manifest_body, TEST_BACKUP_SECRET),
        }).encode("utf-8"),
    })

    res = backup_manager.restore_system_backup(minimal_zip, actor="admin", preserve_existing=True)
    assert res["status"] == "restored"
    assert res["projects_restored"] == 1
    assert res["audit_events_restored"] == 0
    assert res["telemetry_restored"] is False


# -----------------------------------------------------------------------------
# 5. Transactional Rollback & Failure Injection Tests
# -----------------------------------------------------------------------------

def test_transactional_restore_rollback_on_commit_failure(monkeypatch):
    # 1. Create State A backup
    sid_a = "session-rb-a-0001"
    store.get_or_create_session(sid_a)["metadata"] = {"name": "DS_A", "total_rows": 5, "total_columns": 2}
    proj_a = save_project(session_id=sid_a, name="Project A")
    audit_logger.record_event("dataset_upload", "guest_session", "Audit A", outcome="success")
    res_a = backup_manager.create_system_backup(actor="admin")
    with open(os.path.join(storage_manager.get_backups_dir(), res_a["filename"]), "rb") as f:
        bytes_a = f.read()

    # 2. Switch live storage completely to State B
    projects_dir = storage_manager.get_projects_dir()
    for fname in os.listdir(projects_dir):
        os.remove(os.path.join(projects_dir, fname))
    audit_logger._buffer.clear()
    telemetry_collector.reset_metrics()

    sid_b = "session-rb-b-0002"
    store.get_or_create_session(sid_b)["metadata"] = {"name": "DS_B", "total_rows": 9, "total_columns": 3}
    proj_b = save_project(session_id=sid_b, name="Project B Surviving")
    share_b = create_share_link(session_id=sid_b, title="Share B Surviving")
    audit_logger.record_event("project_create", "guest_session", "Audit B Surviving", outcome="success")
    telemetry_collector.record_request("/api/live", 200, 11.0)

    # 3. Inject failure midway through commit (when restoring telemetry)
    def failing_telemetry_restore(*args, **kwargs):
        raise OSError("Injected mid-commit disk/telemetry failure")

    monkeypatch.setattr(telemetry_collector, "restore_telemetry_snapshot", failing_telemetry_restore)

    # 4. Attempt destructive replacement restore -> must fail cleanly and roll back everything to State B
    with pytest.raises(RuntimeError, match="rolled back"):
        backup_manager.restore_system_backup(bytes_a, actor="admin", preserve_existing=False)

    # Verify State B projects, shares, audit logs, and telemetry are completely intact!
    assert get_project(proj_b["id"], session_id=sid_b) is not None
    assert get_project(proj_a["id"], session_id=sid_a) is None
    assert get_shared_report(share_b["token"])["status"] == "active"

    audit_actions = [e["action"] for e in audit_logger.export_events()]
    assert "Audit B Surviving" in audit_actions
    assert "Audit A" not in audit_actions
    assert telemetry_collector.get_telemetry_snapshot()["requests"]["total"] == 1

    # Verify staging temp dir was cleaned up
    base_dir = storage_manager.get_base_storage_dir()
    leftover_staging = [d for d in os.listdir(base_dir) if d.startswith("restore_staging_")]
    assert leftover_staging == []


def test_transactional_restore_rollback_on_disk_write_failure(monkeypatch):
    # 1. Create State A with project + share
    sid_a = "session-disk-rb-a1"
    store.get_or_create_session(sid_a)["metadata"] = {"name": "DiskA", "total_rows": 4, "total_columns": 2}
    proj_a = save_project(session_id=sid_a, name="Disk Project A")
    share_a = create_share_link(session_id=sid_a, title="Disk Share A")
    res_a = backup_manager.create_system_backup(actor="admin")
    with open(os.path.join(storage_manager.get_backups_dir(), res_a["filename"]), "rb") as f:
        bytes_a = f.read()

    # 2. Wipe and set up State B on disk
    for d in (storage_manager.get_projects_dir(), storage_manager.get_shares_dir()):
        for fname in os.listdir(d):
            os.remove(os.path.join(d, fname))

    sid_b = "session-disk-rb-b2"
    store.get_or_create_session(sid_b)["metadata"] = {"name": "DiskB", "total_rows": 7, "total_columns": 2}
    proj_b = save_project(session_id=sid_b, name="Disk Project B")
    share_b = create_share_link(session_id=sid_b, title="Disk Share B")

    # 3. Inject failure on the 2nd atomic_write call (during share commit, after project commit succeeded!)
    real_atomic_write = storage_manager.atomic_write
    write_calls = {"count": 0}

    def flaky_atomic_write(filepath: str, data, encoding: str = "utf-8"):
        write_calls["count"] += 1
        if write_calls["count"] == 2:
            raise OSError(28, "No space left on device")
        return real_atomic_write(filepath, data, encoding=encoding)

    monkeypatch.setattr(storage_manager, "atomic_write", flaky_atomic_write)

    with pytest.raises(RuntimeError, match="rolled back"):
        backup_manager.restore_system_backup(bytes_a, actor="admin", preserve_existing=False)

    # Restore real atomic_write for verification (rollback already completed before raising or used monkeypatched for non-2nd calls)
    monkeypatch.setattr(storage_manager, "atomic_write", real_atomic_write)

    # Verify State B project & share remain intact and State A was cleanly reverted
    assert get_project(proj_b["id"], session_id=sid_b) is not None
    assert get_project(proj_a["id"], session_id=sid_a) is None
    assert get_shared_report(share_b["token"])["status"] == "active"
    assert get_shared_report(share_a["token"])["status"] == "not_found"


# -----------------------------------------------------------------------------
# 6. Admin DR API Endpoints & Security Review Tests
# -----------------------------------------------------------------------------

def test_admin_storage_health_endpoint(client):
    res_unauth = client.get("/api/admin/storage/health")
    assert res_unauth.status_code == 401

    res = client.get("/api/admin/storage/health", headers={"X-Admin-Key": TEST_ADMIN_KEY})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] in ("healthy", "degraded")
    assert data["writable"] is True
    assert data["mount_type"] in ("ephemeral_container", "configured_unverified", "verified_persistent")


def test_admin_backup_lifecycle_endpoints(client):
    headers = {"X-Admin-Key": TEST_ADMIN_KEY}

    # Unauthenticated download & restore rejected cleanly
    assert client.get("/api/admin/backup/download").status_code == 401
    assert client.post("/api/admin/backup/restore", files={"file": ("x.zip", b"abc", "application/zip")}).status_code == 401

    # 1. Check backup status (never leaks secret)
    status_res = client.get("/api/admin/backup/status", headers=headers)
    assert status_res.status_code == 200
    status_data = status_res.json()
    assert status_data["signing_configured"] is True
    assert TEST_BACKUP_SECRET not in status_res.text

    # 2. Create backup snapshot
    create_res = client.post("/api/admin/backup/create?note=EndpointTest", headers=headers)
    assert create_res.status_code == 200
    create_data = create_res.json()
    assert create_data["status"] == "success"
    assert create_data["filename"].endswith(".zip")

    # 3. Download backup archive (+ Zip-Slip path traversal rejection on download)
    bad_dl = client.get("/api/admin/backup/download?filename=../../etc/passwd", headers=headers)
    assert bad_dl.status_code == 400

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
    assert restore_data["signature_valid"] is True
    assert "audit_events_restored" in restore_data
    assert "telemetry_restored" in restore_data

    # 5. Tampered archive rejection on endpoint logs failure audit event & returns 400
    bad_files = {"file": ("bad.zip", b"corrupt-non-zip-data", "application/zip")}
    bad_restore = client.post("/api/admin/backup/restore", headers=headers, files=bad_files)
    assert bad_restore.status_code == 400

    # 6. Oversized upload protection (> MAX_BACKUP_ARCHIVE_BYTES) -> HTTP 413
    monkeypatch_limit = pytest.MonkeyPatch()
    monkeypatch_limit.setattr("backend.api.routes.admin.MAX_BACKUP_ARCHIVE_BYTES", 1024)
    try:
        big_files = {"file": ("too_big.zip", b"0" * 2048, "application/zip")}
        big_res = client.post("/api/admin/backup/restore", headers=headers, files=big_files)
        assert big_res.status_code == 413
    finally:
        monkeypatch_limit.undo()

    # 7. Verify audit log contains create + restore success + restore failure
    audit_res = client.get("/api/admin/audit-logs", headers=headers)
    assert audit_res.status_code == 200
    events = audit_res.json()["events"]
    assert any(e["event_type"] == AuditEventType.ADMIN_BACKUP_CREATE and e["outcome"] == "success" for e in events)
    assert any(e["event_type"] == AuditEventType.ADMIN_BACKUP_RESTORE and e["outcome"] == "success" for e in events)
    assert any(e["event_type"] == AuditEventType.ADMIN_BACKUP_RESTORE and e["outcome"] == "failure" for e in events)


# -----------------------------------------------------------------------------
# 7. Security Headers Middleware & Health Endpoint Tests
# -----------------------------------------------------------------------------

def test_security_headers_middleware(client):
    res = client.get("/api/health")
    assert res.status_code == 200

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
    assert TEST_BACKUP_SECRET not in res.text
    assert TEST_ADMIN_KEY not in res.text
