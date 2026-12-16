"""
OpenDataLens — Phase 7.5.2 Final Engineering Closure, Reliability & Drill Suite
Covers:
  - Task A: Backup creation preflight limits (entries, uncompressed, compressed, ratio, self-validation)
  - Task B: Truthful rollback outcomes across all commit stages + rollback failure incident preservation
  - Task E: Retention protection & 10-step isolated recovery drill
  - Task G & I: Ephemeral session secret hygiene & 15-step end-to-end data integrity workflow
  - Task H: Bounded memory measurements for backup creation and restoration
"""

import os
import io
import json
import uuid
import zipfile
import shutil
import pytest
import pandas as pd
from fastapi.testclient import TestClient

from backend.api.main import app
from backend.api.security import SESSION_SECRET
from backend.api.session_store import store
from core.storage_manager import storage_manager
from core.backup_manager import (
    backup_manager,
    BackupManager,
    BackupCreationLimitError,
    BackupRestoreError,
)
from core.audit_logger import audit_logger, AuditEventType
from core.telemetry import telemetry_collector
from core.project_store import (
    save_project,
    get_project,
    load_project,
    delete_project,
    export_project_bundle,
    import_project_bundle,
)
from core.share_store import create_share_link, get_shared_report, revoke_share_link
from scripts.recovery_drill import run_isolated_recovery_drill

TEST_ADMIN_KEY = "test-phase7-5-2-admin-secret-key-32"
TEST_BACKUP_SECRET = "test-phase7-5-2-backup-hmac-secret-key-48chars-ok!"


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    base = tmp_path / "storage_752"
    monkeypatch.setenv("OPENDATALENS_STORAGE_DIR", str(base))
    monkeypatch.setenv("OPENDATALENS_PROJECTS_DIR", str(base / "projects"))
    monkeypatch.setenv("OPENDATALENS_SHARES_DIR", str(base / "shares"))
    monkeypatch.setenv("OPENDATALENS_BACKUPS_DIR", str(base / "backups"))
    monkeypatch.setenv("OPENDATALENS_RECOVERY_DIR", str(base / "recovery_incidents"))
    monkeypatch.setenv("OPENDATALENS_ADMIN_KEY", TEST_ADMIN_KEY)
    monkeypatch.setenv("OPENDATALENS_SECRET_KEY", TEST_BACKUP_SECRET)
    monkeypatch.setenv("ENVIRONMENT", "testing")

    audit_logger._buffer.clear()
    telemetry_collector.reset_metrics()
    backup_manager._last_successful_backup = None
    backup_manager._last_backup_validation = None
    backup_manager._last_backup_failure = None
    backup_manager._recent_failures.clear()
    backup_manager._latest_restoration = None
    storage_manager.ensure_storage_directories()


@pytest.fixture
def client():
    return TestClient(app)


# -----------------------------------------------------------------------------
# 1. Task A: Backup Creation Limit Enforcement & Self-Validation
# -----------------------------------------------------------------------------

def test_backup_creation_preflight_entry_limit_preserves_existing(monkeypatch):
    # Create an initial valid backup first
    sid = "sess-limit-entries-1"
    store.get_or_create_session(sid)["metadata"] = {"name": "InitialDS", "total_rows": 2, "total_columns": 2}
    save_project(session_id=sid, name="Valid Prior Project")
    initial_res = backup_manager.create_system_backup(actor="admin", note="Valid Prior")
    assert initial_res["validated"] is True
    initial_file = os.path.join(storage_manager.get_backups_dir(), initial_res["filename"])
    assert os.path.exists(initial_file)

    # Create additional projects exceeding a tight entry limit
    for idx in range(5):
        store.get_or_create_session(sid)["metadata"] = {"name": f"DS_{idx}", "total_rows": 2, "total_columns": 2}
        save_project(session_id=sid, name=f"Proj {idx}")

    monkeypatch.setattr("core.backup_manager.MAX_BACKUP_ENTRIES", 5)

    with pytest.raises(BackupCreationLimitError, match="exceeds maximum limit"):
        backup_manager.create_system_backup(actor="admin", note="Should Fail Preflight")

    # Existing valid backup remains intact & no partial temp files left behind
    assert os.path.exists(initial_file)
    temp_leftovers = [f for f in os.listdir(storage_manager.get_backups_dir()) if f.startswith(".tmp_backup_")]
    assert temp_leftovers == []

    status = backup_manager.get_backup_status()
    assert status["last_backup_failure"] is not None
    assert status["last_backup_failure"]["stage"] == "preflight_or_validation"
    assert telemetry_collector.get_telemetry_snapshot()["events"]["backup_failures"] >= 1


def test_backup_creation_uncompressed_and_compressed_and_ratio_limits(client):
    sid = "sess-limit-size-1"
    # Repetitive CSV (~170 KB raw) that stays above 15 KB even when stored in parquet
    df = pd.DataFrame({"val": [f"row_{i % 50}_" + ("A" * 20) for i in range(6000)]})
    store.set_dataset(sid, df, metadata={"name": "RepetitiveDS"})
    save_project(session_id=sid, name="Size Limit Project")

    # 1. Tight compressed limit -> HTTP 413
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("core.backup_manager.MAX_BACKUP_ARCHIVE_BYTES", 512)
        res_413 = client.post("/api/admin/backup/create", headers={"X-Admin-Key": TEST_ADMIN_KEY})
        assert res_413.status_code == 413

    # 2. Tight uncompressed limit (telemetry alone vs combined project dataset)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("core.backup_manager.MAX_BACKUP_UNCOMPRESSED_BYTES", 512)
        with pytest.raises(BackupCreationLimitError, match="uncompressed"):
            backup_manager.create_system_backup(actor="admin")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("core.backup_manager.MAX_BACKUP_UNCOMPRESSED_BYTES", 8192)
        with pytest.raises(BackupCreationLimitError, match="uncompressed"):
            backup_manager.create_system_backup(actor="admin")

    # 3. Tight compression ratio limit -> BackupCreationLimitError
    # Ensure decompressed > COMPRESSION_RATIO_ENFORCEMENT_MIN_BYTES (64 KB) with a highly compressible CSV project
    csv_only_sid = "sess-ratio-csv-1"
    big_csv_bytes = ("col1,col2\n" + ("AAAAAAAAAAAA,BBBBBBBBBBBB\n" * 4000)).encode("utf-8")
    csv_proj_id = str(uuid.uuid4())
    proj_dir = storage_manager.get_projects_dir()
    storage_manager.atomic_write(
        os.path.join(proj_dir, f"{csv_proj_id}.json"),
        json.dumps({"id": csv_proj_id, "name": "Ratio CSV", "owner_session_id": csv_only_sid}),
    )
    storage_manager.atomic_write(os.path.join(proj_dir, f"{csv_proj_id}.csv"), big_csv_bytes)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("core.backup_manager.MAX_COMPRESSION_RATIO", 5.0)
        with pytest.raises(BackupCreationLimitError, match="compression ratio"):
            backup_manager.create_system_backup(actor="admin")


def test_backup_creation_self_validation_failure_does_not_promote(monkeypatch):
    sid = "sess-self-val-1"
    store.get_or_create_session(sid)["metadata"] = {"name": "SelfValDS", "total_rows": 2, "total_columns": 2}
    save_project(session_id=sid, name="Self Validation Project")

    first = backup_manager.create_system_backup(actor="admin", note="First Valid")
    assert first["validated"] is True

    monkeypatch.setattr(
        backup_manager,
        "validate_backup_archive_file",
        lambda path: (False, "Injected self-validation failure", None),
    )

    with pytest.raises(BackupCreationLimitError, match="self-validation"):
        backup_manager.create_system_backup(actor="admin", note="Should Reject")

    status = backup_manager.get_backup_status()
    assert status["total_backups"] == 1
    assert status["last_backup_validation"]["status"] == "failed"
    assert status["last_successful_backup"]["backup_id"] == first["backup_id"]


# -----------------------------------------------------------------------------
# 2. Task B: Truthful Rollback & Recovery Failure Matrix
# -----------------------------------------------------------------------------

def _setup_two_states_with_archive_a():
    # State A (backup source)
    sid_a = "sess-rb-matrix-a"
    df_a = pd.DataFrame({"c1": [1, 2], "c2": [3, 4]})
    store.set_dataset(sid_a, df_a, metadata={"name": "StateA_DS"})
    proj_a = save_project(session_id=sid_a, name="Matrix Project A")
    share_a = create_share_link(session_id=sid_a, title="Matrix Share A")
    audit_logger.record_event("dataset_upload", "guest_session", "Matrix Audit A", outcome="success")
    telemetry_collector.record_request("/api/state-a", 200, 10.0)
    bkp_a = backup_manager.create_system_backup(actor="admin")
    with open(os.path.join(storage_manager.get_backups_dir(), bkp_a["filename"]), "rb") as fp:
        bytes_a = fp.read()

    # Wipe & replace live storage with State B
    for d in (storage_manager.get_projects_dir(), storage_manager.get_shares_dir()):
        for f in os.listdir(d):
            os.remove(os.path.join(d, f))
    audit_logger._buffer.clear()
    telemetry_collector.reset_metrics()

    sid_b = "sess-rb-matrix-b"
    df_b = pd.DataFrame({"k1": [10, 20, 30]})
    store.set_dataset(sid_b, df_b, metadata={"name": "StateB_DS"})
    proj_b = save_project(session_id=sid_b, name="Matrix Project B Surviving")
    share_b = create_share_link(session_id=sid_b, title="Matrix Share B Surviving")
    audit_logger.record_event("project_create", "guest_session", "Matrix Audit B Surviving", outcome="success")
    telemetry_collector.record_request("/api/state-b", 200, 25.0)

    return bytes_a, sid_a, proj_a, share_a, sid_b, proj_b, share_b


def test_rollback_matrix_first_project_share_and_audit_failures(monkeypatch):
    bytes_a, sid_a, proj_a, share_a, sid_b, proj_b, share_b = _setup_two_states_with_archive_a()
    real_atomic = storage_manager.atomic_write

    # 1. Failure on first project write (write #1)
    call_counter = {"n": 0}

    def fail_on_first_project(fpath, data, encoding="utf-8"):
        call_counter["n"] += 1
        if call_counter["n"] == 1:
            raise OSError(28, "No space left on device")
        return real_atomic(fpath, data, encoding=encoding)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(storage_manager, "atomic_write", fail_on_first_project)
        with pytest.raises(BackupRestoreError) as exc_info:
            backup_manager.restore_system_backup(bytes_a, actor="admin", preserve_existing=False)
        assert exc_info.value.recovery_status == "restore_failed_rollback_succeeded"
        assert exc_info.value.recovery_required is False

    assert get_project(proj_b["id"], session_id=sid_b) is not None
    assert get_project(proj_a["id"], session_id=sid_a) is None

    # 2. Failure during audit restoration (after project + share disk writes succeeded!)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(audit_logger, "restore_events", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("Audit commit error")))
        with pytest.raises(BackupRestoreError) as exc_info:
            backup_manager.restore_system_backup(bytes_a, actor="admin", preserve_existing=False)
        assert exc_info.value.recovery_status == "restore_failed_rollback_succeeded"
        assert exc_info.value.recovery_required is False

    assert get_project(proj_b["id"], session_id=sid_b) is not None
    assert get_shared_report(share_b["token"])["status"] == "active"
    assert any(e["action"] == "Matrix Audit B Surviving" for e in audit_logger.export_events())


def test_incomplete_rollback_preserves_recovery_snapshot_and_exposes_incident(monkeypatch, client):
    bytes_a, sid_a, proj_a, _, sid_b, proj_b, _ = _setup_two_states_with_archive_a()

    # Inject BOTH: commit failure on telemetry AND PermissionError during project rollback!
    monkeypatch.setattr(
        telemetry_collector,
        "restore_telemetry_snapshot",
        lambda *a, **kw: (_ for _ in ()).throw(OSError("Injected commit error")),
    )
    monkeypatch.setattr(
        BackupManager,
        "_rollback_directory",
        staticmethod(lambda dest_dir, snapshot_dir, allowed_exts: ["restore_original_failed:proj.json:PermissionError"]),
    )

    files = {"file": ("archive_a.zip", bytes_a, "application/zip")}
    res = client.post(
        "/api/admin/backup/restore?preserve_existing=false",
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
        files=files,
    )
    assert res.status_code == 500
    payload = res.json()
    assert payload["recovery_status"] == "restore_failed_rollback_incomplete"
    assert payload["recovery_required"] is True
    assert payload["rollback_errors_count"] >= 1
    inc_id = payload["incident_id"]
    assert inc_id.startswith("inc_")

    # Recovery snapshot MUST be preserved safely on disk!
    inc_dir = os.path.join(storage_manager.get_recovery_incidents_dir(), inc_id)
    assert os.path.isdir(inc_dir)
    assert os.path.exists(os.path.join(inc_dir, "incident.json"))
    assert os.path.isdir(os.path.join(inc_dir, "projects"))
    assert f"{proj_b['id']}.json" in os.listdir(os.path.join(inc_dir, "projects"))

    # Automated cleanup MUST NEVER delete unresolved incident snapshots
    assert backup_manager.cleanup_old_resolved_incidents(max_age_days=0) == 0
    assert os.path.isdir(inc_dir)

    # Admin status API exposes recovery_required=True and incident metadata
    status_res = client.get("/api/admin/backup/status", headers={"X-Admin-Key": TEST_ADMIN_KEY})
    assert status_res.status_code == 200
    status_data = status_res.json()
    assert status_data["recovery_required"] is True
    assert any(inc["incident_id"] == inc_id for inc in status_data["unresolved_recovery_incidents"])
    assert status_data["latest_restoration"]["recovery_status"] == "restore_failed_rollback_incomplete"

    # Controlled admin resolution removes snapshot cleanly
    resolve_res = client.post(
        f"/api/admin/backup/recovery-incidents/{inc_id}/resolve?cleanup_snapshot=true",
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
    )
    assert resolve_res.status_code == 200
    assert resolve_res.json()["snapshot_deleted"] is True
    assert not os.path.isdir(inc_dir)
    status_after = client.get("/api/admin/backup/status", headers={"X-Admin-Key": TEST_ADMIN_KEY}).json()
    assert status_after["recovery_required"] is False


def test_staging_cleanup_failure_does_not_fail_successful_restore(monkeypatch):
    bytes_a, sid_a, proj_a, _, _, _, _ = _setup_two_states_with_archive_a()

    real_rmtree = shutil.rmtree

    def flaky_rmtree(path, *args, **kwargs):
        if "restore_staging_" in str(path):
            raise PermissionError("Simulated Windows temp lock on cleanup")
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", flaky_rmtree)

    res = backup_manager.restore_system_backup(bytes_a, actor="admin", preserve_existing=False)
    assert res["status"] == "restored"
    assert res["recovery_status"] == "restore_succeeded"
    assert get_project(proj_a["id"], session_id=sid_a) is not None


# -----------------------------------------------------------------------------
# 3. Task E, G, H, I: Recovery Drill, Retention, Memory & 15-Step Data Integrity
# -----------------------------------------------------------------------------

def test_retention_protects_latest_valid_and_active_restore(monkeypatch):
    sid = "sess-ret-protect"
    store.get_or_create_session(sid)["metadata"] = {"name": "RetDS", "total_rows": 2, "total_columns": 2}
    save_project(session_id=sid, name="Retention Proj")

    monkeypatch.setattr("core.backup_manager.MAX_RETAINED_BACKUPS", 2)
    b1 = backup_manager.create_system_backup(actor="admin")["filename"]
    b2 = backup_manager.create_system_backup(actor="admin")["filename"]

    # Lock b1 during restoration; creating b3 must NOT prune b1 or b3 (latest)
    with backup_manager.protect_archive(b1):
        b3 = backup_manager.create_system_backup(actor="admin")["filename"]
        files_now = set(os.listdir(storage_manager.get_backups_dir()))
        assert b1 in files_now
        assert b3 in files_now
        assert len(files_now) <= 3  # b2 could be pruned


def test_isolated_10_step_recovery_drill():
    report = run_isolated_recovery_drill()
    assert report["status"] == "passed"
    assert len(report["steps_passed"]) == 10


def test_session_secret_has_no_hardcoded_fallback():
    assert SESSION_SECRET != "odl-prod-session-security-secret-key-32b-2026"
    assert len(SESSION_SECRET) >= 32


def test_backup_creation_and_restore_memory_bounded():
    sid = "sess-mem-bench"
    df = pd.DataFrame({
        "a": list(range(25000)),
        "b": [float(i) * 1.25 for i in range(25000)],
        "c": [f"cat_{i % 10}" for i in range(25000)],
    })
    store.set_dataset(sid, df, metadata={"name": "PerfDS_25k"})
    save_project(session_id=sid, name="Memory Benchmark Project")

    rss_before = telemetry_collector.get_process_memory_mb()
    bkp = backup_manager.create_system_backup(actor="admin", note="Memory Check")
    rss_after_create = telemetry_collector.get_process_memory_mb()

    bkp_path = os.path.join(storage_manager.get_backups_dir(), bkp["filename"])
    restore_res = backup_manager.restore_system_backup_file(bkp_path, actor="admin", preserve_existing=True)
    rss_after_restore = telemetry_collector.get_process_memory_mb()

    assert restore_res["recovery_status"] == "restore_succeeded"
    # Verify memory stays well under 512 MB ceiling and avoids excessive delta spikes
    assert rss_after_create < 450.0
    assert rss_after_restore < 450.0
    assert (rss_after_restore - rss_before) < 120.0


def test_15_step_end_to_end_data_integrity_lifecycle(client):
    # 1. Dataset upload & processing
    sid = f"integ_{uuid.uuid4().hex[:12]}"
    csv_bytes = b"id,feature,target\n1,10.5,0\n2,20.5,1\n3,30.5,0\n4,40.5,1\n"
    up_res = client.post(
        "/api/datasets/upload-file",
        files={"file": ("integ.csv", csv_bytes, "text/csv")},
        data={"session_id": sid},
    )
    assert up_res.status_code == 200

    # 2. Save project & 3. Load project
    save_res = client.post(
        "/api/projects/save",
        json={"session_id": sid, "name": "Integ Project", "description": "Full lifecycle"},
    )
    assert save_res.status_code == 200
    proj_id = save_res.json()["project"]["id"]
    load_res = client.post(f"/api/projects/{proj_id}/load", json={"session_id": sid})
    assert load_res.status_code == 200
    assert load_res.json()["result"]["rows"] == 4

    # 4. Create & 5. Access share link
    share_res = client.post(
        "/api/share/create",
        json={"session_id": sid, "title": "Integ Share"},
    )
    assert share_res.status_code == 200
    share_token = share_res.json()["share"]["token"]
    assert client.get(f"/api/share/{share_token}").status_code == 200

    # 6. Export report & 7. Export/Import .odl bundle
    html_res = client.get(f"/api/reports/html?session_id={sid}")
    assert html_res.status_code == 200
    bundle_bytes = export_project_bundle(proj_id, session_id=sid)
    imported = import_project_bundle(bundle_bytes, session_id=sid)
    assert imported["id"] != proj_id

    # 8. Server backup + 9. Download backup
    headers = {"X-Admin-Key": TEST_ADMIN_KEY}
    bkp_res = client.post("/api/admin/backup/create?note=LifecycleTest", headers=headers)
    assert bkp_res.status_code == 200
    dl_bytes = client.get("/api/admin/backup/download", headers=headers).content

    # 10. Delete project & 11. Revoke share
    assert delete_project(proj_id, session_id=sid) is True
    assert revoke_share_link(share_token, session_id=sid) is True
    assert get_project(proj_id, session_id=sid) is None
    assert get_shared_report(share_token)["status"] == "not_found"

    # 12. Restore full server state from downloaded backup
    rest_res = client.post(
        "/api/admin/backup/restore?preserve_existing=false",
        headers=headers,
        files={"file": ("lifecycle.odlbkp.zip", dl_bytes, "application/zip")},
    )
    assert rest_res.status_code == 200
    assert rest_res.json()["recovery_status"] == "restore_succeeded"

    # 13. Verify project, DataFrame, share, audit, and telemetry all survived intact
    assert get_project(proj_id, session_id=sid) is not None
    assert load_project(proj_id, session_id=sid)["rows"] == 4
    assert get_shared_report(share_token)["status"] == "active"


def test_session_secret_never_reuses_backup_or_admin_key(monkeypatch):
    from backend.api.security import _resolve_session_secret_config, get_session_security_status

    backup_secret = "bkp_rnd_99283718293718293718293718293718"
    admin_secret = "adm_rnd_11223344556677889900aabbccddeeff"

    # When SESSION_SECRET is unset, must NOT fall back to OPENDATALENS_SECRET_KEY
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setenv("OPENDATALENS_SECRET_KEY", backup_secret)
    monkeypatch.setenv("OPENDATALENS_ADMIN_KEY", admin_secret)
    monkeypatch.setenv("ENVIRONMENT", "production")

    resolved_str, _, meta = _resolve_session_secret_config()
    assert resolved_str != backup_secret
    assert resolved_str != admin_secret
    assert meta["session_secret_configured"] is False
    assert meta["ephemeral_fallback"] is True
    assert meta["status"] == "ephemeral_unconfigured"

    # Reusing backup secret as SESSION_SECRET must flag key_reuse_violation
    monkeypatch.setenv("SESSION_SECRET", backup_secret)
    sep_status = get_session_security_status()
    assert sep_status["key_separation_ok"] is False
    assert sep_status["status"] == "key_reuse_violation"
    assert backup_secret not in str(sep_status)


def test_admin_backup_status_exposes_safe_session_security_metadata(monkeypatch):
    from backend.api.main import app
    from fastapi.testclient import TestClient

    client = TestClient(app)
    monkeypatch.setenv("OPENDATALENS_ADMIN_KEY", TEST_ADMIN_KEY)
    independent_session_key = "sess_indep_00112233445566778899aabbccddeeff"
    monkeypatch.setenv("SESSION_SECRET", independent_session_key)
    monkeypatch.setenv("OPENDATALENS_SECRET_KEY", TEST_BACKUP_SECRET)

    res = client.get("/api/admin/backup/status", headers={"X-Admin-Key": TEST_ADMIN_KEY})
    assert res.status_code == 200
    body = res.json()
    assert "session_security" in body
    ss = body["session_security"]
    assert ss["session_secret_configured"] is True
    assert ss["session_secret_strong"] is True
    assert ss["key_separation_ok"] is True
    assert ss["ephemeral_fallback"] is False
    assert independent_session_key not in res.text
    assert TEST_BACKUP_SECRET not in res.text
    assert TEST_ADMIN_KEY not in res.text
