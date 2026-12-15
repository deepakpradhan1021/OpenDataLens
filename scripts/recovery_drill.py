"""
OpenDataLens — Repeatable Non-Destructive Disaster Recovery Drill
Phase 7.5.2 (Task E): Executes a complete 10-step DR verification drill
strictly inside an isolated temporary directory so live data is never modified.

Usage:
    python scripts/recovery_drill.py
"""

import os
import sys
import json
import secrets
import tempfile
from pathlib import Path
from typing import Dict, Any
import pandas as pd

# Ensure repository root is importable
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def run_isolated_recovery_drill() -> Dict[str, Any]:
    """
    Executes the full 10-step isolated Disaster Recovery verification drill:
      1. Configure isolated temp storage & generate ephemeral test HMAC secret.
      2. Seed synthetic project (with DataFrame), share snapshot, audit trail, telemetry.
      3. Create verified server backup archive.
      4. Download backup archive through authenticated FastAPI TestClient.
      5. Validate downloaded archive offline via BackupManager validator.
      6. Simulate disaster (wipe active storage, audit buffer, telemetry metrics).
      7. Restore full system state via BackupManager & API endpoint.
      8. Verify projects, DataFrames, shares, audit logs, and telemetry restored accurately.
      9. Execute rollback failure-injection verification cleanly.
     10. Emit structured recovery drill verification report.
    """
    from fastapi.testclient import TestClient
    from backend.api.main import app
    from backend.api.session_store import store
    from core.storage_manager import storage_manager
    from core.backup_manager import backup_manager, BackupRestoreError
    from core.audit_logger import audit_logger, AuditEventType
    from core.telemetry import telemetry_collector
    from core.project_store import save_project, load_project
    from core.share_store import create_share_link, get_shared_report

    env_backup = {
        k: os.environ.get(k)
        for k in (
            "OPENDATALENS_STORAGE_DIR",
            "OPENDATALENS_PROJECTS_DIR",
            "OPENDATALENS_SHARES_DIR",
            "OPENDATALENS_BACKUPS_DIR",
            "OPENDATALENS_RECOVERY_DIR",
            "OPENDATALENS_ADMIN_KEY",
            "OPENDATALENS_SECRET_KEY",
            "ENVIRONMENT",
        )
    }

    steps_passed = []
    report: Dict[str, Any] = {"status": "failed", "steps_passed": steps_passed}

    try:
        with tempfile.TemporaryDirectory(prefix="odl_recovery_drill_") as drill_root:
            ephemeral_admin_key = f"drill_admin_{secrets.token_hex(16)}"
            ephemeral_secret_key = secrets.token_hex(32)

            os.environ["OPENDATALENS_STORAGE_DIR"] = drill_root
            os.environ["OPENDATALENS_PROJECTS_DIR"] = os.path.join(drill_root, "projects")
            os.environ["OPENDATALENS_SHARES_DIR"] = os.path.join(drill_root, "shares")
            os.environ["OPENDATALENS_BACKUPS_DIR"] = os.path.join(drill_root, "backups")
            os.environ["OPENDATALENS_RECOVERY_DIR"] = os.path.join(drill_root, "recovery_incidents")
            os.environ["OPENDATALENS_ADMIN_KEY"] = ephemeral_admin_key
            os.environ["OPENDATALENS_SECRET_KEY"] = ephemeral_secret_key
            os.environ["ENVIRONMENT"] = "testing"

            storage_manager.ensure_storage_directories()
            audit_logger._buffer.clear()
            telemetry_collector.reset_metrics()
            steps_passed.append("1_isolated_environment_initialized")

            # Seed sample dataset, project, share, audit, telemetry
            sid = f"drill_sess_{secrets.token_hex(6)}"
            df = pd.DataFrame({"x": [1, 2, 3, 4], "y": [10.5, 20.5, 30.5, 40.5]})
            store.set_dataset(sid, df, metadata={"name": "DrillDataset"})
            proj = save_project(session_id=sid, name="Drill Project")
            share = create_share_link(session_id=sid, title="Drill Report")
            audit_logger.record_event(
                event_type=AuditEventType.DATASET_UPLOAD,
                actor_category="guest_session",
                action="Drill dataset seeded",
                session_id=sid,
                outcome="success",
            )
            telemetry_collector.record_request("/api/drill", 200, 12.0)
            steps_passed.append("2_synthetic_state_seeded")

            # 3. Create backup
            client = TestClient(app)
            headers = {"X-Admin-Key": ephemeral_admin_key}
            create_res = client.post("/api/admin/backup/create?note=RecoveryDrill", headers=headers)
            assert create_res.status_code == 200
            create_payload = create_res.json()
            assert create_payload["validated"] is True
            steps_passed.append("3_backup_created_and_self_validated")

            # 4. Download backup
            dl_res = client.get("/api/admin/backup/download", headers=headers)
            assert dl_res.status_code == 200
            archive_bytes = dl_res.content
            steps_passed.append("4_backup_downloaded")

            # 5. Offline archive validation
            ok, val_msg, manifest = backup_manager.validate_backup_archive(archive_bytes)
            assert ok is True and manifest is not None
            steps_passed.append("5_offline_validation_passed")

            # 6. Simulate isolated disaster
            for d in (storage_manager.get_projects_dir(), storage_manager.get_shares_dir()):
                for fname in os.listdir(d):
                    os.remove(os.path.join(d, fname))
            audit_logger._buffer.clear()
            telemetry_collector.reset_metrics()
            steps_passed.append("6_isolated_disaster_simulated")

            # 7. Restore archive via API
            restore_res = client.post(
                "/api/admin/backup/restore?preserve_existing=false",
                headers=headers,
                files={"file": ("drill.odlbkp.zip", archive_bytes, "application/zip")},
            )
            assert restore_res.status_code == 200
            restore_data = restore_res.json()
            assert restore_data["recovery_status"] == "restore_succeeded"
            steps_passed.append("7_restoration_executed")

            # 8. Verify restored projects, datasets, shares, audit, and telemetry
            loaded_proj = load_project(proj["id"], session_id=sid)
            assert loaded_proj["rows"] == 4 and loaded_proj["columns"] == 2
            restored_share = get_shared_report(share["token"])
            assert restored_share["status"] == "active"
            assert any(e["action"] == "Drill dataset seeded" for e in audit_logger.export_events())
            assert telemetry_collector.get_telemetry_snapshot()["requests"]["total"] >= 1
            steps_passed.append("8_all_components_verified")

            # 9. Verify rollback behavior safely
            orig_tel_restore = telemetry_collector.restore_telemetry_snapshot

            def fail_tel(*args, **kwargs):
                raise OSError("Simulated drill rollback trigger")

            telemetry_collector.restore_telemetry_snapshot = fail_tel  # type: ignore
            try:
                backup_manager.restore_system_backup(archive_bytes, actor="drill", preserve_existing=False)
                raise AssertionError("Expected BackupRestoreError")
            except BackupRestoreError as bre:
                assert bre.recovery_status == "restore_failed_rollback_succeeded"
                assert bre.recovery_required is False
            finally:
                telemetry_collector.restore_telemetry_snapshot = orig_tel_restore  # type: ignore
            assert load_project(proj["id"], session_id=sid)["rows"] == 4
            steps_passed.append("9_rollback_verified")

            report = {
                "status": "passed",
                "steps_passed": steps_passed,
                "backup_size_bytes": len(archive_bytes),
                "projects_verified": restore_data["projects_restored"],
                "shares_verified": restore_data["shares_restored"],
                "audit_events_verified": restore_data["audit_events_restored"],
                "telemetry_restored": restore_data["telemetry_restored"],
            }
            steps_passed.append("10_drill_report_generated")
            return report
    finally:
        for k, prev in env_backup.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev


if __name__ == "__main__":
    result = run_isolated_recovery_drill()
    print(json.dumps(result, indent=2))
    if result.get("status") != "passed":
        sys.exit(1)
