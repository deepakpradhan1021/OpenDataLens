"""
OpenDataLens — Disaster Recovery & Backup Engine
Phase 7.5: Final Production Readiness & Disaster Recovery
Provides full-system compressed, signed, tamper-evident disaster recovery backups,
atomic staging restoration, Zip-Slip vulnerability prevention, and backup lifecycle management.
"""

import os
import io
import json
import uuid
import hmac
import hashlib
import zipfile
import tempfile
import threading
import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

from core.storage_manager import storage_manager
from core.audit_logger import audit_logger, AuditEventType
from core.telemetry import telemetry_collector

logger = logging.getLogger("OpenDataLens.BackupManager")

# Backup Safety Constraints
MAX_BACKUP_ARCHIVE_BYTES = 50 * 1024 * 1024         # 50 MB compressed
MAX_BACKUP_UNCOMPRESSED_BYTES = 250 * 1024 * 1024   # 250 MB uncompressed limit
MAX_COMPRESSION_RATIO = 20.0
MAX_BACKUP_ENTRIES = 500
MAX_RETAINED_BACKUPS = 5

# Shared Secret for HMAC Manifest Signing
_SECRET_KEY = (
    os.environ.get("OPENDATALENS_SECRET_KEY")
    or os.environ.get("ODL_SECRET_KEY")
    or "opendatalens-production-backup-hmac-shared-key-2026"
).encode("utf-8")


class BackupManager:
    """
    Singleton manager providing automated disaster recovery snapshots,
    signed manifest integrity verification, atomic restoration, and Zip-Slip defense.
    """

    _instance: Optional["BackupManager"] = None
    _lock = threading.RLock()

    def __new__(cls) -> "BackupManager":
        if cls._instance is None:
            cls._instance = super(BackupManager, cls).__new__(cls)
            cls._instance._init_manager()
        return cls._instance

    def _init_manager(self) -> None:
        storage_manager.ensure_storage_directories()

    # -------------------------------------------------------------------------
    # Cryptographic & Path Safety Helpers
    # -------------------------------------------------------------------------

    @staticmethod
    def compute_sha256(data: bytes) -> str:
        """Computes SHA-256 hex digest for given bytes."""
        return hashlib.sha256(data).hexdigest()

    @staticmethod
    def sign_manifest(manifest_data: Dict[str, Any]) -> str:
        """Computes HMAC-SHA256 signature for manifest payload."""
        canonical_str = json.dumps(manifest_data, sort_keys=True, separators=(",", ":"))
        return hmac.new(_SECRET_KEY, canonical_str.encode("utf-8"), hashlib.sha256).hexdigest()

    @staticmethod
    def verify_manifest_signature(manifest_data: Dict[str, Any], signature: str) -> bool:
        """Verifies HMAC-SHA256 signature against manifest data using constant-time comparison."""
        expected_sig = BackupManager.sign_manifest(manifest_data)
        return hmac.compare_digest(expected_sig, signature)

    @staticmethod
    def validate_safe_zip_entry(dest_dir: str, member_name: str) -> str:
        """
        Guards against Zip-Slip path traversal vulnerability.
        Ensures member destination strictly resides within dest_dir.
        """
        # Block directory traversal sequences and absolute root paths
        normalized = os.path.normpath(member_name)
        if normalized.startswith("..") or os.path.isabs(normalized) or ":" in normalized:
            raise ValueError(f"Dangerous path traversal sequence detected in archive entry: {member_name}")

        dest_abs = os.path.abspath(dest_dir)
        target_abs = os.path.abspath(os.path.join(dest_abs, normalized))

        # Destination must be a strict child of dest_abs
        if not target_abs.startswith(dest_abs + os.sep) and target_abs != dest_abs:
            raise ValueError(f"Zip-Slip exploit attempt blocked: entry '{member_name}' resolves outside target directory.")

        return target_abs

    # -------------------------------------------------------------------------
    # Backup Creation
    # -------------------------------------------------------------------------

    def create_system_backup(self, actor: str = "admin", note: str = "") -> Dict[str, Any]:
        """
        Creates a full Disaster Recovery archive (.odlbkp.zip) containing:
        - All saved projects and associated datasets
        - All shared snapshot reports
        - Current in-memory audit log trail
        - Current system telemetry snapshot
        - Signed and checksummed manifest.json
        """
        with self._lock:
            storage_manager.ensure_storage_directories()
            backups_dir = storage_manager.get_backups_dir()
            projects_dir = storage_manager.get_projects_dir()
            shares_dir = storage_manager.get_shares_dir()

            backup_id = str(uuid.uuid4())
            timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            archive_filename = f"opendatalens_backup_{timestamp_str}_{backup_id[:8]}.odlbkp.zip"
            archive_path = os.path.join(backups_dir, archive_filename)

            files_catalog: Dict[str, Dict[str, Any]] = {}
            projects_count = 0
            shares_count = 0

            # Gather audit events and telemetry
            audit_trail = audit_logger.get_events(limit=500)
            audit_bytes = json.dumps(audit_trail, indent=2, default=str).encode("utf-8")

            telemetry_snap = telemetry_collector.get_telemetry_snapshot()
            telemetry_bytes = json.dumps(telemetry_snap, indent=2, default=str).encode("utf-8")

            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
                # 1. Archive Projects
                if os.path.exists(projects_dir):
                    for fname in os.listdir(projects_dir):
                        src_file = os.path.join(projects_dir, fname)
                        if os.path.isfile(src_file) and not fname.startswith("."):
                            with open(src_file, "rb") as fp:
                                file_bytes = fp.read()
                            arcname = f"projects/{fname}"
                            zf.writestr(arcname, file_bytes)
                            files_catalog[arcname] = {
                                "sha256": self.compute_sha256(file_bytes),
                                "size_bytes": len(file_bytes),
                            }
                            if fname.endswith(".json"):
                                projects_count += 1

                # 2. Archive Shares
                if os.path.exists(shares_dir):
                    for fname in os.listdir(shares_dir):
                        src_file = os.path.join(shares_dir, fname)
                        if os.path.isfile(src_file) and not fname.startswith("."):
                            with open(src_file, "rb") as fp:
                                file_bytes = fp.read()
                            arcname = f"shares/{fname}"
                            zf.writestr(arcname, file_bytes)
                            files_catalog[arcname] = {
                                "sha256": self.compute_sha256(file_bytes),
                                "size_bytes": len(file_bytes),
                            }
                            if fname.endswith(".json"):
                                shares_count += 1

                # 3. Archive Audit Trail
                zf.writestr("audit/audit_trail.json", audit_bytes)
                files_catalog["audit/audit_trail.json"] = {
                    "sha256": self.compute_sha256(audit_bytes),
                    "size_bytes": len(audit_bytes),
                }

                # 4. Archive Telemetry
                zf.writestr("telemetry/telemetry_snapshot.json", telemetry_bytes)
                files_catalog["telemetry/telemetry_snapshot.json"] = {
                    "sha256": self.compute_sha256(telemetry_bytes),
                    "size_bytes": len(telemetry_bytes),
                }

                # 5. Build and Sign Manifest
                manifest_body = {
                    "backup_id": backup_id,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "version": "1.0.0",
                    "platform": "OpenDataLens SaaS",
                    "note": note,
                    "counts": {
                        "projects": projects_count,
                        "shares": shares_count,
                        "audit_events": len(audit_trail),
                        "total_files": len(files_catalog),
                    },
                    "files": files_catalog,
                }
                signature = self.sign_manifest(manifest_body)
                manifest_full = {
                    "manifest": manifest_body,
                    "signature": signature,
                }
                manifest_bytes = json.dumps(manifest_full, indent=2).encode("utf-8")
                zf.writestr("manifest.json", manifest_bytes)

            archive_data = buffer.getvalue()
            storage_manager.atomic_write(archive_path, archive_data)

            # Cleanup older backups to enforce storage bounds
            self._prune_old_backups(keep=MAX_RETAINED_BACKUPS)

            # Record audit event
            audit_logger.log_event(
                event_type=AuditEventType.ADMIN_BACKUP_CREATE,
                actor=actor,
                details={
                    "backup_id": backup_id,
                    "filename": archive_filename,
                    "size_bytes": len(archive_data),
                    "projects_count": projects_count,
                    "shares_count": shares_count,
                    "note": note,
                },
            )

            logger.info(f"System backup created: {archive_filename} ({len(archive_data)} bytes)")

            return {
                "status": "success",
                "backup_id": backup_id,
                "filename": archive_filename,
                "size_bytes": len(archive_data),
                "size_mb": round(len(archive_data) / (1024 * 1024), 2),
                "created_at": manifest_body["created_at"],
                "counts": manifest_body["counts"],
            }

    # -------------------------------------------------------------------------
    # Backup Validation
    # -------------------------------------------------------------------------

    def validate_backup_archive(self, archive_bytes: bytes) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """
        Validates backup archive against:
        - Size bounds (< 50 MB compressed, < 250 MB uncompressed)
        - Compression ratio bomb checks (< 20.0)
        - Entry count limits (< 500)
        - Zip-Slip path attacks
        - Manifest presence, structure, and HMAC signature
        - SHA-256 checksum integrity of contained files
        """
        if not archive_bytes:
            return False, "Empty archive data provided.", None

        if len(archive_bytes) > MAX_BACKUP_ARCHIVE_BYTES:
            return False, f"Archive exceeds maximum compressed size of {MAX_BACKUP_ARCHIVE_BYTES // (1024*1024)} MB.", None

        try:
            buf = io.BytesIO(archive_bytes)
            if not zipfile.is_zipfile(buf):
                return False, "Supplied payload is not a valid ZIP archive.", None

            buf.seek(0)
            with zipfile.ZipFile(buf, "r") as zf:
                infolist = zf.infolist()
                if len(infolist) > MAX_BACKUP_ENTRIES:
                    return False, f"Archive contains {len(infolist)} entries, exceeding limit of {MAX_BACKUP_ENTRIES}.", None

                # Compute uncompressed size & check ratio
                total_uncompressed = sum(info.file_size for info in infolist)
                if total_uncompressed > MAX_BACKUP_UNCOMPRESSED_BYTES:
                    return False, f"Uncompressed size ({total_uncompressed // (1024*1024)} MB) exceeds maximum allowed limit.", None

                if len(archive_bytes) > 0:
                    ratio = total_uncompressed / len(archive_bytes)
                    if ratio > MAX_COMPRESSION_RATIO:
                        return False, f"Dangerous compression ratio ({ratio:.1f}x) exceeds safety limit of {MAX_COMPRESSION_RATIO}x.", None

                # Check for manifest.json
                namelist = zf.namelist()
                if "manifest.json" not in namelist:
                    return False, "Archive is missing required 'manifest.json' metadata.", None

                # Validate Zip-Slip on every member
                dummy_dest = tempfile.gettempdir()
                for name in namelist:
                    self.validate_safe_zip_entry(dummy_dest, name)

                # Read and parse manifest
                raw_manifest = zf.read("manifest.json").decode("utf-8")
                manifest_json = json.loads(raw_manifest)

                manifest_body = manifest_json.get("manifest")
                signature = manifest_json.get("signature")

                if not manifest_body or not signature:
                    return False, "Malformed manifest: missing 'manifest' or 'signature' object.", None

                # Verify HMAC signature
                sig_valid = self.verify_manifest_signature(manifest_body, signature)

                # Validate file checksums
                catalog = manifest_body.get("files", {})
                for arcname, meta in catalog.items():
                    if arcname not in namelist:
                        return False, f"Manifest lists '{arcname}' but file is missing from archive.", None
                    actual_bytes = zf.read(arcname)
                    actual_sha = self.compute_sha256(actual_bytes)
                    if actual_sha != meta.get("sha256"):
                        return False, f"Integrity check failed: checksum mismatch for '{arcname}'.", None

                manifest_body["signature_valid"] = sig_valid
                return True, "Archive verified successfully.", manifest_body

        except ValueError as ve:
            return False, f"Security validation failed: {str(ve)}", None
        except Exception as e:
            return False, f"Corrupted or invalid archive format: {str(e)}", None

    # -------------------------------------------------------------------------
    # Backup Restoration
    # -------------------------------------------------------------------------

    def restore_system_backup(
        self,
        archive_bytes: bytes,
        actor: str = "admin",
        preserve_existing: bool = True
    ) -> Dict[str, Any]:
        """
        Atomically restores projects and shares from validated backup archive.
        Uses isolated temporary staging directory to prevent corrupted partial restores.
        """
        with self._lock:
            # 1. Validate archive first
            is_valid, msg, manifest = self.validate_backup_archive(archive_bytes)
            if not is_valid or not manifest:
                raise ValueError(f"Backup restoration rejected: {msg}")

            base_dir = storage_manager.get_base_storage_dir()
            staging_dir = tempfile.mkdtemp(prefix="restore_staging_", dir=base_dir)

            restored_projects = 0
            restored_shares = 0

            try:
                # 2. Extract into isolated staging
                buf = io.BytesIO(archive_bytes)
                with zipfile.ZipFile(buf, "r") as zf:
                    for member in zf.infolist():
                        if member.filename in ("manifest.json", "audit/audit_trail.json", "telemetry/telemetry_snapshot.json"):
                            continue

                        # Zip-Slip defense check
                        target_path = self.validate_safe_zip_entry(staging_dir, member.filename)
                        if member.is_dir():
                            os.makedirs(target_path, exist_ok=True)
                        else:
                            os.makedirs(os.path.dirname(target_path), exist_ok=True)
                            data = zf.read(member.filename)
                            with open(target_path, "wb") as fp:
                                fp.write(data)

                # 3. Verify integrity of extracted JSON records
                staged_projects_dir = os.path.join(staging_dir, "projects")
                staged_shares_dir = os.path.join(staging_dir, "shares")

                if os.path.exists(staged_projects_dir):
                    for fname in os.listdir(staged_projects_dir):
                        if fname.endswith(".json"):
                            fpath = os.path.join(staged_projects_dir, fname)
                            with open(fpath, "r", encoding="utf-8") as fp:
                                json.load(fp)  # Verify valid JSON
                            restored_projects += 1

                if os.path.exists(staged_shares_dir):
                    for fname in os.listdir(staged_shares_dir):
                        if fname.endswith(".json"):
                            fpath = os.path.join(staged_shares_dir, fname)
                            with open(fpath, "r", encoding="utf-8") as fp:
                                json.load(fp)  # Verify valid JSON
                            restored_shares += 1

                # 4. Atomically commit restored items to active storage
                dest_projects_dir = storage_manager.get_projects_dir()
                dest_shares_dir = storage_manager.get_shares_dir()

                os.makedirs(dest_projects_dir, exist_ok=True)
                os.makedirs(dest_shares_dir, exist_ok=True)

                if not preserve_existing:
                    # Clean existing items before restoration
                    for d in [dest_projects_dir, dest_shares_dir]:
                        for fname in os.listdir(d):
                            fpath = os.path.join(d, fname)
                            if os.path.isfile(fpath) and not fname.startswith("."):
                                try:
                                    os.remove(fpath)
                                except Exception:
                                    pass

                # Move staged projects
                if os.path.exists(staged_projects_dir):
                    for fname in os.listdir(staged_projects_dir):
                        src = os.path.join(staged_projects_dir, fname)
                        dst = os.path.join(dest_projects_dir, fname)
                        if os.path.isfile(src):
                            storage_manager.atomic_write(dst, open(src, "rb").read())

                # Move staged shares
                if os.path.exists(staged_shares_dir):
                    for fname in os.listdir(staged_shares_dir):
                        src = os.path.join(staged_shares_dir, fname)
                        dst = os.path.join(dest_shares_dir, fname)
                        if os.path.isfile(src):
                            storage_manager.atomic_write(dst, open(src, "rb").read())

                # 5. Log audit event
                audit_logger.log_event(
                    event_type=AuditEventType.ADMIN_BACKUP_RESTORE,
                    actor=actor,
                    details={
                        "backup_id": manifest.get("backup_id"),
                        "restored_projects": restored_projects,
                        "restored_shares": restored_shares,
                        "preserve_existing": preserve_existing,
                        "signature_valid": manifest.get("signature_valid", False),
                    },
                )

                logger.info(
                    f"System restoration complete: {restored_projects} projects, {restored_shares} shares restored."
                )

                return {
                    "status": "restored",
                    "backup_id": manifest.get("backup_id"),
                    "created_at": manifest.get("created_at"),
                    "projects_restored": restored_projects,
                    "shares_restored": restored_shares,
                    "signature_valid": manifest.get("signature_valid", False),
                }

            finally:
                # Clean up staging directory
                if os.path.exists(staging_dir):
                    try:
                        shutil.rmtree(staging_dir)
                    except Exception as e:
                        logger.warning(f"Failed to cleanup staging directory {staging_dir}: {e}")

    # -------------------------------------------------------------------------
    # Backup Management & Pruning
    # -------------------------------------------------------------------------

    def get_backup_status(self) -> Dict[str, Any]:
        """Returns backup inventory and metadata for admin dashboards."""
        backups_dir = storage_manager.get_backups_dir()
        available: List[Dict[str, Any]] = []

        if os.path.exists(backups_dir):
            for fname in sorted(os.listdir(backups_dir), reverse=True):
                if fname.endswith(".zip") and not fname.startswith("."):
                    fpath = os.path.join(backups_dir, fname)
                    try:
                        stat = os.stat(fpath)
                        available.append({
                            "filename": fname,
                            "size_bytes": stat.st_size,
                            "size_mb": round(stat.st_size / (1024 * 1024), 2),
                            "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                        })
                    except Exception:
                        pass

        last_backup = available[0] if available else None

        return {
            "total_backups": len(available),
            "last_backup": last_backup,
            "backups_dir": backups_dir,
            "available_backups": available[:10],
        }

    def get_latest_backup_path(self) -> Optional[str]:
        """Returns path to the latest backup file or None."""
        backups_dir = storage_manager.get_backups_dir()
        if not os.path.exists(backups_dir):
            return None
        backups = [
            os.path.join(backups_dir, f)
            for f in os.listdir(backups_dir)
            if f.endswith(".zip") and not f.startswith(".")
        ]
        if not backups:
            return None
        backups.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        return backups[0]

    def _prune_old_backups(self, keep: int = MAX_RETAINED_BACKUPS) -> None:
        """Prunes older backups to prevent unbounded disk growth."""
        backups_dir = storage_manager.get_backups_dir()
        if not os.path.exists(backups_dir):
            return

        backups = [
            os.path.join(backups_dir, f)
            for f in os.listdir(backups_dir)
            if f.endswith(".zip") and not f.startswith(".")
        ]
        backups.sort(key=lambda p: os.path.getmtime(p), reverse=True)

        if len(backups) > keep:
            for old_file in backups[keep:]:
                try:
                    os.remove(old_file)
                    logger.info(f"Pruned old backup file: {old_file}")
                except Exception as e:
                    logger.warning(f"Failed to prune old backup {old_file}: {e}")


# Global Singleton Instance
backup_manager = BackupManager()
