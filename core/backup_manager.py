"""
OpenDataLens — Disaster Recovery & Backup Engine
Phase 7.5.1: Hardened HMAC Signing, Strict Archive Validation & Transactional Restoration
Provides full-system compressed, signed, tamper-evident disaster recovery backups,
transactional two-phase staging restoration with rollback, Zip-Slip defense, and
complete restoration of projects, shares, audit logs, and operational telemetry.
"""

import os
import io
import re
import json
import uuid
import hmac
import shutil
import hashlib
import zipfile
import tempfile
import threading
import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple, Set
import pandas as pd

from core.storage_manager import storage_manager
from core.audit_logger import audit_logger, AuditEventType
from core.telemetry import telemetry_collector

logger = logging.getLogger("OpenDataLens.BackupManager")

# Backup Safety Constraints
MAX_BACKUP_ARCHIVE_BYTES = 50 * 1024 * 1024         # 50 MB compressed
MAX_BACKUP_UNCOMPRESSED_BYTES = 250 * 1024 * 1024   # 250 MB uncompressed limit
MAX_COMPRESSION_RATIO = 20.0
COMPRESSION_RATIO_ENFORCEMENT_MIN_BYTES = 64 * 1024 # Enforce ratio checks above 64 KB decompressed
MAX_BACKUP_ENTRIES = 500
MAX_RETAINED_BACKUPS = 5
MIN_SIGNING_KEY_BYTES = 32
MIN_HEX_SIGNING_KEY_CHARS = 64

# Canonical Environment Variable Name for Backup Signing
CANONICAL_SECRET_ENV_VAR = "OPENDATALENS_SECRET_KEY"

# Known leaked/fallback/placeholder values that MUST always be rejected
_COMPROMISED_OR_PLACEHOLDER_KEYS: Set[str] = {
    "opendatalens-production-backup-hmac-shared-key-2026",
    "odl-prod-session-security-secret-key-32b-2026",
    "your_cryptographically_secure_random_session_secret_32_bytes",
    "your_secure_admin_key_here",
    "changeme",
    "default-secret",
}

_HEX_KEY_RE = re.compile(r"^[0-9a-fA-F]+$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_SAFE_PROJECT_FILE_RE = re.compile(r"^projects/([a-f0-9-]{8,64})\.(json|parquet|csv)$")
_SAFE_SHARE_FILE_RE = re.compile(r"^shares/([a-zA-Z0-9_-]{8,128})\.json$")


class BackupConfigurationError(RuntimeError):
    """Raised when backup signing key configuration is missing or cryptographically insufficient."""


class BackupManager:
    """
    Singleton manager providing automated disaster recovery snapshots,
    fail-closed HMAC manifest verification, strict archive validation, and
    transactional two-phase restoration with rollback.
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
    # Signing Key Configuration & Fail-Closed Security
    # -------------------------------------------------------------------------

    @staticmethod
    def get_signing_key_status() -> Tuple[bool, str]:
        """
        Inspects OPENDATALENS_SECRET_KEY dynamically without ever exposing its value.
        Requires at least 32 random bytes (64 chars if hex) and rejects leaked/trivial keys.
        Returns: (is_valid, safe_status_code)
          safe_status_code: 'configured' | 'missing' | 'compromised_default' | 'weak_length' | 'weak_entropy'
        """
        raw = os.environ.get(CANONICAL_SECRET_ENV_VAR, "").strip()
        if not raw:
            return False, "missing"

        lower_raw = raw.lower()
        if lower_raw in _COMPROMISED_OR_PLACEHOLDER_KEYS or any(
            marker in lower_raw for marker in ("your_cryptographically_secure", "placeholder", "changeme")
        ):
            return False, "compromised_default"

        raw_bytes = raw.encode("utf-8")
        if _HEX_KEY_RE.match(raw):
            # Pure hexadecimal encodes 4 bits per char -> 32 random bytes = 64 hex chars
            if len(raw) < MIN_HEX_SIGNING_KEY_CHARS:
                return False, "weak_length"
        else:
            if len(raw_bytes) < MIN_SIGNING_KEY_BYTES:
                return False, "weak_length"

        # Entropy sanity check: prevent repeated characters or simplistic patterns
        if len(set(raw)) < 10:
            return False, "weak_entropy"

        if raw_bytes in (b"0123456789abcdef" * 4, b"abcdefghijklmnopqrstuvwxyz0123456789"):
            return False, "weak_entropy"

        return True, "configured"

    @classmethod
    def is_signing_configured(cls) -> bool:
        valid, _ = cls.get_signing_key_status()
        return valid

    @classmethod
    def _require_signing_key(cls) -> bytes:
        """
        Returns validated signing key bytes or raises BackupConfigurationError (fail-closed).
        Never logs or returns the secret value.
        """
        valid, reason = cls.get_signing_key_status()
        if not valid:
            raise BackupConfigurationError(
                f"Backup signing/verification is disabled ({reason}): "
                f"{CANONICAL_SECRET_ENV_VAR} must be configured with at least 32 random bytes."
            )
        return os.environ.get(CANONICAL_SECRET_ENV_VAR, "").strip().encode("utf-8")

    # -------------------------------------------------------------------------
    # Cryptographic & Path Safety Helpers
    # -------------------------------------------------------------------------

    @staticmethod
    def compute_sha256(data: bytes) -> str:
        """Computes SHA-256 hex digest for given bytes."""
        return hashlib.sha256(data).hexdigest()

    @classmethod
    def sign_manifest(cls, manifest_data: Dict[str, Any]) -> str:
        """Computes HMAC-SHA256 signature for manifest payload using configured key."""
        key_bytes = cls._require_signing_key()
        canonical_str = json.dumps(manifest_data, sort_keys=True, separators=(",", ":"))
        return hmac.new(key_bytes, canonical_str.encode("utf-8"), hashlib.sha256).hexdigest()

    @classmethod
    def verify_manifest_signature(cls, manifest_data: Dict[str, Any], signature: Any) -> bool:
        """
        Verifies HMAC-SHA256 signature against manifest data using constant-time comparison.
        Fails closed when signing key is missing/weak or signature is malformed.
        """
        if not isinstance(signature, str) or not _SHA256_HEX_RE.match(signature):
            return False
        try:
            expected_sig = cls.sign_manifest(manifest_data)
        except BackupConfigurationError:
            return False
        return hmac.compare_digest(expected_sig, signature)

    @staticmethod
    def validate_safe_zip_entry(dest_dir: str, member_name: str) -> str:
        """
        Guards against Zip-Slip path traversal vulnerability across POSIX & Windows.
        Ensures member destination strictly resides within dest_dir.
        """
        if not member_name or not isinstance(member_name, str) or "\x00" in member_name:
            raise ValueError("Invalid or empty archive entry name.")

        # Reject Windows separators, drive prefixes, and leading slashes upfront
        if "\\" in member_name or member_name.startswith("/") or ":" in member_name:
            raise ValueError(f"Dangerous path traversal sequence detected in archive entry: {member_name}")

        segments = member_name.split("/")
        for seg in segments:
            if not seg or seg in (".", "..") or seg.startswith("."):
                raise ValueError(f"Dangerous path traversal sequence detected in archive entry: {member_name}")

        dest_abs = os.path.abspath(dest_dir)
        target_abs = os.path.abspath(os.path.join(dest_abs, *segments))

        # Destination must be a strict descendant of dest_abs
        if os.path.commonpath([dest_abs, target_abs]) != dest_abs or target_abs == dest_abs:
            raise ValueError(f"Zip-Slip exploit attempt blocked: entry '{member_name}' resolves outside target directory.")

        return target_abs

    @staticmethod
    def _is_allowed_archive_entry(member_name: str) -> bool:
        """Restricts archive members strictly to known OpenDataLens backup layout & extensions."""
        if member_name in ("manifest.json", "audit/audit_trail.json", "telemetry/telemetry_snapshot.json"):
            return True
        if _SAFE_PROJECT_FILE_RE.match(member_name):
            return True
        if _SAFE_SHARE_FILE_RE.match(member_name):
            return True
        return False

    @staticmethod
    def _read_entry_bounded(
        zf: zipfile.ZipFile,
        zinfo: zipfile.ZipInfo,
        max_entry_bytes: int,
        remaining_total_bytes: int,
        compressed_archive_size: int,
        cumulative_uncompressed_so_far: int,
    ) -> bytes:
        """
        Reads a ZIP entry in chunks while actively enforcing uncompressed byte ceilings
        and compression ratio limits during actual stream decompression (prevents header spoofing).
        """
        buf = io.BytesIO()
        entry_read = 0
        with zf.open(zinfo, "r") as fp:
            while True:
                chunk = fp.read(65536)
                if not chunk:
                    break
                entry_read += len(chunk)
                if entry_read > max_entry_bytes:
                    raise ValueError(
                        f"Decompressed entry '{zinfo.filename}' exceeds maximum allowed entry limit."
                    )
                new_total = cumulative_uncompressed_so_far + entry_read
                if entry_read > remaining_total_bytes or new_total > MAX_BACKUP_UNCOMPRESSED_BYTES:
                    raise ValueError(
                        "Archive decompression bomb detected: total uncompressed size exceeds safety ceiling."
                    )
                if (
                    new_total > COMPRESSION_RATIO_ENFORCEMENT_MIN_BYTES
                    and compressed_archive_size > 0
                    and (new_total / compressed_archive_size) > MAX_COMPRESSION_RATIO
                ):
                    raise ValueError(
                        "Decompression bomb detected: actual compression ratio exceeds safety threshold."
                    )
                buf.write(chunk)
        return buf.getvalue()

    @staticmethod
    def _validate_manifest_structure(manifest_body: Any) -> Tuple[bool, str]:
        """Validates required manifest structure & field types before using its contents."""
        if not isinstance(manifest_body, dict):
            return False, "Malformed manifest: 'manifest' must be a JSON object."

        backup_id = manifest_body.get("backup_id")
        if not isinstance(backup_id, str) or not backup_id.strip():
            return False, "Malformed manifest: missing or invalid 'backup_id'."

        created_at = manifest_body.get("created_at")
        if not isinstance(created_at, str) or not created_at.strip():
            return False, "Malformed manifest: missing or invalid 'created_at'."
        try:
            cleaned_ts = created_at[:-1] + "+00:00" if created_at.endswith("Z") else created_at
            datetime.fromisoformat(cleaned_ts)
        except Exception:
            return False, "Malformed manifest: 'created_at' is not a valid ISO-8601 timestamp."

        version = manifest_body.get("version")
        if version != "1.0.0":
            return False, f"Unsupported backup manifest version: {version}."

        counts = manifest_body.get("counts")
        if not isinstance(counts, dict):
            return False, "Malformed manifest: missing 'counts' metadata object."

        catalog = manifest_body.get("files")
        if not isinstance(catalog, dict):
            return False, "Malformed manifest: missing 'files' catalog."

        for arcname, meta in catalog.items():
            if not isinstance(arcname, str) or not isinstance(meta, dict):
                return False, f"Malformed file catalog entry in manifest: '{arcname}'."
            sha = meta.get("sha256")
            size_b = meta.get("size_bytes")
            if not isinstance(sha, str) or not _SHA256_HEX_RE.match(sha):
                return False, f"Malformed SHA-256 digest for '{arcname}' in manifest."
            if not isinstance(size_b, int) or isinstance(size_b, bool) or size_b < 0:
                return False, f"Malformed size_bytes for '{arcname}' in manifest."

        if "total_files" in counts:
            if not isinstance(counts["total_files"], int) or counts["total_files"] != len(catalog):
                return False, "Malformed manifest: counts.total_files does not match file catalog length."

        return True, "ok"

    # -------------------------------------------------------------------------
    # Backup Creation
    # -------------------------------------------------------------------------

    def create_system_backup(self, actor: str = "admin", note: str = "") -> Dict[str, Any]:
        """
        Creates a full Disaster Recovery archive (.odlbkp.zip) containing:
        - All saved projects and associated datasets (.json, .parquet, .csv)
        - All shared snapshot reports (.json)
        - Complete in-memory audit log trail
        - Current sanitized operational telemetry snapshot
        - Signed and checksummed manifest.json
        Fails closed if OPENDATALENS_SECRET_KEY is missing or insufficient.
        """
        with self._lock:
            # Fail closed before doing any work if signing key is missing/weak
            self._require_signing_key()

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

            # Gather complete chronological audit trail via supported interface
            audit_trail = audit_logger.export_events()
            audit_bytes = json.dumps(audit_trail, indent=2, default=str).encode("utf-8")

            # Gather versioned telemetry snapshot via supported interface
            telemetry_snap = telemetry_collector.export_backup_snapshot()
            telemetry_bytes = json.dumps(telemetry_snap, indent=2, default=str).encode("utf-8")

            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
                # 1. Archive Projects & associated datasets
                if os.path.exists(projects_dir):
                    for fname in sorted(os.listdir(projects_dir)):
                        src_file = os.path.join(projects_dir, fname)
                        arcname = f"projects/{fname}"
                        if (
                            os.path.isfile(src_file)
                            and not fname.startswith(".")
                            and self._is_allowed_archive_entry(arcname)
                        ):
                            with open(src_file, "rb") as fp:
                                file_bytes = fp.read()
                            zf.writestr(arcname, file_bytes)
                            files_catalog[arcname] = {
                                "sha256": self.compute_sha256(file_bytes),
                                "size_bytes": len(file_bytes),
                            }
                            if fname.endswith(".json"):
                                projects_count += 1

                # 2. Archive Shares
                if os.path.exists(shares_dir):
                    for fname in sorted(os.listdir(shares_dir)):
                        src_file = os.path.join(shares_dir, fname)
                        arcname = f"shares/{fname}"
                        if (
                            os.path.isfile(src_file)
                            and not fname.startswith(".")
                            and self._is_allowed_archive_entry(arcname)
                        ):
                            with open(src_file, "rb") as fp:
                                file_bytes = fp.read()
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
                clean_note = str(note or "").replace("\r", " ").replace("\n", " ").strip()[:200]
                manifest_body = {
                    "backup_id": backup_id,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "version": "1.0.0",
                    "platform": "OpenDataLens SaaS",
                    "note": clean_note,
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
                    "audit_events_count": len(audit_trail),
                    "note": clean_note,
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
    # Strict Archive Validation (Fail-Closed)
    # -------------------------------------------------------------------------

    def validate_backup_archive(self, archive_bytes: bytes) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """
        Strictly validates backup archive (fail-closed):
        - Valid configured OPENDATALENS_SECRET_KEY (never uses fallback secret)
        - Size bounds (< 50 MB compressed, < 250 MB actual uncompressed)
        - Streaming decompression bomb checks (< 20.0 ratio above 64 KB)
        - Entry count limits (< 500), no duplicates, no symlinks, no encrypted entries, no dirs
        - Zip-Slip path safety and strict allowed entry/extension policy
        - Manifest structure validation & mandatory constant-time HMAC signature verification
        - Exact catalog consistency (no missing OR extra unexpected files)
        - SHA-256 & byte-length checksum verification of every file
        """
        # 1. Signing key must be configured cleanly
        try:
            self._require_signing_key()
        except BackupConfigurationError as bce:
            return False, str(bce), None

        if not archive_bytes:
            return False, "Empty archive data provided.", None

        compressed_size = len(archive_bytes)
        if compressed_size > MAX_BACKUP_ARCHIVE_BYTES:
            return False, f"Archive exceeds maximum compressed size of {MAX_BACKUP_ARCHIVE_BYTES // (1024*1024)} MB.", None

        try:
            buf = io.BytesIO(archive_bytes)
            if not zipfile.is_zipfile(buf):
                return False, "Supplied payload is not a valid ZIP archive.", None

            buf.seek(0)
            with zipfile.ZipFile(buf, "r") as zf:
                infolist = zf.infolist()
                if len(infolist) == 0:
                    return False, "Archive is empty and contains no entries.", None
                if len(infolist) > MAX_BACKUP_ENTRIES:
                    return False, f"Archive contains {len(infolist)} entries, exceeding limit of {MAX_BACKUP_ENTRIES}.", None

                # Inspect entries: duplicates, directories, encryption, symlinks, paths, allowed extensions
                seen_names: Set[str] = set()
                info_by_name: Dict[str, zipfile.ZipInfo] = {}
                dummy_dest = tempfile.gettempdir()
                declared_uncompressed = 0

                for info in infolist:
                    name = info.filename
                    if info.is_dir() or name.endswith("/"):
                        return False, f"Unexpected directory entry '{name}' in backup archive.", None
                    if info.flag_bits & 0x1:
                        return False, f"Encrypted archive entry '{name}' is not permitted.", None
                    # Reject POSIX symlinks (S_IFLNK = 0o120000)
                    unix_mode = (info.external_attr >> 16) & 0o170000
                    if unix_mode == 0o120000:
                        return False, f"Symbolic link entry '{name}' is forbidden in backup archive.", None

                    lower_name = name.lower()
                    if lower_name in seen_names:
                        return False, f"Duplicate ZIP entry '{name}' detected.", None
                    seen_names.add(lower_name)

                    # Zip-Slip & allowed path policy
                    self.validate_safe_zip_entry(dummy_dest, name)
                    if not self._is_allowed_archive_entry(name):
                        return False, f"Unexpected or disallowed archive entry '{name}'.", None

                    declared_uncompressed += max(0, info.file_size)
                    info_by_name[name] = info

                if declared_uncompressed > MAX_BACKUP_UNCOMPRESSED_BYTES:
                    return False, "Archive declared uncompressed size exceeds maximum allowed limit.", None

                if "manifest.json" not in info_by_name:
                    return False, "Archive is missing required 'manifest.json' metadata.", None

                # Bounded read of manifest.json
                cumulative_uncompressed = 0
                manifest_bytes = self._read_entry_bounded(
                    zf=zf,
                    zinfo=info_by_name["manifest.json"],
                    max_entry_bytes=10 * 1024 * 1024,
                    remaining_total_bytes=MAX_BACKUP_UNCOMPRESSED_BYTES,
                    compressed_archive_size=compressed_size,
                    cumulative_uncompressed_so_far=cumulative_uncompressed,
                )
                cumulative_uncompressed += len(manifest_bytes)

                try:
                    manifest_json = json.loads(manifest_bytes.decode("utf-8"))
                except Exception as exc:
                    return False, f"Malformed manifest JSON: {str(exc)}", None

                if not isinstance(manifest_json, dict):
                    return False, "Malformed manifest: root payload must be a JSON object.", None

                manifest_body = manifest_json.get("manifest")
                signature = manifest_json.get("signature")
                if manifest_body is None or not signature:
                    return False, "Malformed manifest: missing 'manifest' or 'signature' object.", None

                struct_ok, struct_err = self._validate_manifest_structure(manifest_body)
                if not struct_ok:
                    return False, struct_err, None

                # Verify HMAC signature BEFORE trusting catalog or extracting contents (FAIL CLOSED)
                if not self.verify_manifest_signature(manifest_body, signature):
                    return (
                        False,
                        "Archive integrity verification failed: invalid, forged, or untrusted HMAC signature.",
                        None,
                    )

                # Catalog consistency check: every non-manifest entry in archive MUST be in signed catalog
                catalog: Dict[str, Dict[str, Any]] = manifest_body["files"]
                archive_non_manifest_entries = set(info_by_name.keys()) - {"manifest.json"}
                catalog_entries = set(catalog.keys())

                missing_in_zip = catalog_entries - archive_non_manifest_entries
                if missing_in_zip:
                    first_missing = sorted(missing_in_zip)[0]
                    return False, f"Manifest lists '{first_missing}' but file is missing from archive.", None

                unexpected_in_zip = archive_non_manifest_entries - catalog_entries
                if unexpected_in_zip:
                    first_unexpected = sorted(unexpected_in_zip)[0]
                    return False, f"Archive contains unexpected unsigned entry '{first_unexpected}'.", None

                # Stream-verify every file against declared size, SHA-256, and compression bomb bounds
                for arcname, meta in catalog.items():
                    remaining = MAX_BACKUP_UNCOMPRESSED_BYTES - cumulative_uncompressed
                    actual_bytes = self._read_entry_bounded(
                        zf=zf,
                        zinfo=info_by_name[arcname],
                        max_entry_bytes=MAX_BACKUP_UNCOMPRESSED_BYTES,
                        remaining_total_bytes=remaining,
                        compressed_archive_size=compressed_size,
                        cumulative_uncompressed_so_far=cumulative_uncompressed,
                    )
                    cumulative_uncompressed += len(actual_bytes)

                    if len(actual_bytes) != meta["size_bytes"]:
                        return False, f"Integrity check failed: size mismatch for '{arcname}'.", None

                    actual_sha = self.compute_sha256(actual_bytes)
                    if not hmac.compare_digest(actual_sha, meta["sha256"]):
                        return False, f"Integrity check failed: checksum mismatch for '{arcname}'.", None

                manifest_verified = dict(manifest_body)
                manifest_verified["signature_valid"] = True
                return True, "Archive verified successfully.", manifest_verified

        except ValueError as ve:
            return False, f"Security validation failed: {str(ve)}", None
        except Exception as e:
            return False, f"Corrupted or invalid archive format: {str(e)}", None

    # -------------------------------------------------------------------------
    # Transactional Backup Restoration & Rollback
    # -------------------------------------------------------------------------

    @staticmethod
    def _snapshot_directory(src_dir: str, snapshot_dir: str, allowed_exts: Set[str]) -> List[str]:
        """Copies existing eligible files from src_dir into snapshot_dir for rollback."""
        os.makedirs(snapshot_dir, exist_ok=True)
        captured: List[str] = []
        if not os.path.exists(src_dir):
            return captured
        for fname in os.listdir(src_dir):
            ext = os.path.splitext(fname)[1].lower()
            src_path = os.path.join(src_dir, fname)
            if os.path.isfile(src_path) and not fname.startswith(".") and ext in allowed_exts:
                with open(src_path, "rb") as fp:
                    data = fp.read()
                with open(os.path.join(snapshot_dir, fname), "wb") as fp:
                    fp.write(data)
                captured.append(fname)
        return captured

    @staticmethod
    def _rollback_directory(dest_dir: str, snapshot_dir: str, allowed_exts: Set[str]) -> None:
        """Restores dest_dir back to exact pre-transaction state captured in snapshot_dir."""
        os.makedirs(dest_dir, exist_ok=True)
        snapshot_files = set(os.listdir(snapshot_dir)) if os.path.exists(snapshot_dir) else set()

        # Remove newly introduced or leftover files not in snapshot
        for fname in list(os.listdir(dest_dir)):
            ext = os.path.splitext(fname)[1].lower()
            fpath = os.path.join(dest_dir, fname)
            if os.path.isfile(fpath) and not fname.startswith(".") and ext in allowed_exts:
                if fname not in snapshot_files:
                    try:
                        os.remove(fpath)
                    except Exception as exc:
                        logger.error(f"Rollback failed to remove added file {fname}: {exc}")

        # Restore original snapshots
        for fname in snapshot_files:
            src_path = os.path.join(snapshot_dir, fname)
            dst_path = os.path.join(dest_dir, fname)
            if os.path.isfile(src_path):
                with open(src_path, "rb") as fp:
                    storage_manager.atomic_write(dst_path, fp.read())

    def restore_system_backup(
        self,
        archive_bytes: bytes,
        actor: str = "admin",
        preserve_existing: bool = True,
    ) -> Dict[str, Any]:
        """
        Transactionally restores projects (+ datasets), shares, audit trail, and telemetry
        from a verified backup archive.
        Phases:
          1. Fail-closed key, HMAC, checksum, Zip-Slip, & bomb validation.
          2. Extract all verified members into isolated temporary staging directory.
          3. Parse & validate all JSON, dataset, audit, and telemetry payloads in staging.
          4. Capture disk & in-memory rollback snapshots before modifying live state.
          5. Commit staged updates atomically; roll back all targets on any failure.
        """
        with self._lock:
            # Fail closed if signing key is missing/weak (raises BackupConfigurationError)
            self._require_signing_key()

            # 1. Full archive validation (including HMAC & SHA-256)
            is_valid, msg, manifest = self.validate_backup_archive(archive_bytes)
            if not is_valid or not manifest or not manifest.get("signature_valid"):
                raise ValueError(f"Backup restoration rejected: {msg}")

            storage_manager.ensure_storage_directories()
            base_dir = storage_manager.get_base_storage_dir()
            staging_root = tempfile.mkdtemp(prefix="restore_staging_", dir=base_dir)
            extract_dir = os.path.join(staging_root, "extracted")
            rollback_dir = os.path.join(staging_root, "rollback")
            os.makedirs(extract_dir, exist_ok=True)
            os.makedirs(rollback_dir, exist_ok=True)

            staged_project_files: Dict[str, bytes] = {}
            staged_share_files: Dict[str, bytes] = {}
            staged_audit_records: Optional[List[Dict[str, Any]]] = None
            staged_telemetry_snap: Optional[Dict[str, Any]] = None

            restored_projects = 0
            restored_project_datasets = 0
            restored_shares = 0

            try:
                # 2. Extract into isolated staging using bounded reads
                buf = io.BytesIO(archive_bytes)
                compressed_size = len(archive_bytes)
                cumulative_uncompressed = 0
                with zipfile.ZipFile(buf, "r") as zf:
                    for member in zf.infolist():
                        if member.filename == "manifest.json":
                            continue

                        target_path = self.validate_safe_zip_entry(extract_dir, member.filename)
                        remaining = MAX_BACKUP_UNCOMPRESSED_BYTES - cumulative_uncompressed
                        data = self._read_entry_bounded(
                            zf=zf,
                            zinfo=member,
                            max_entry_bytes=MAX_BACKUP_UNCOMPRESSED_BYTES,
                            remaining_total_bytes=remaining,
                            compressed_archive_size=compressed_size,
                            cumulative_uncompressed_so_far=cumulative_uncompressed,
                        )
                        cumulative_uncompressed += len(data)
                        os.makedirs(os.path.dirname(target_path), exist_ok=True)
                        with open(target_path, "wb") as fp:
                            fp.write(data)

                # 3. Validate staged payloads BEFORE touching live storage or memory
                staged_projects_dir = os.path.join(extract_dir, "projects")
                staged_shares_dir = os.path.join(extract_dir, "shares")
                staged_project_json_stems: Set[str] = set()
                staged_dataset_files: List[Tuple[str, str, bytes]] = []

                if os.path.exists(staged_projects_dir):
                    for fname in sorted(os.listdir(staged_projects_dir)):
                        fpath = os.path.join(staged_projects_dir, fname)
                        if not os.path.isfile(fpath):
                            continue
                        ext = os.path.splitext(fname)[1].lower()
                        stem = os.path.splitext(fname)[0]
                        with open(fpath, "rb") as fp:
                            raw_bytes = fp.read()

                        if ext == ".json":
                            proj_obj = json.loads(raw_bytes.decode("utf-8"))
                            if not isinstance(proj_obj, dict) or not proj_obj.get("id"):
                                raise ValueError(f"Invalid project payload in '{fname}': missing object or id.")
                            staged_project_json_stems.add(stem)
                            staged_project_files[fname] = raw_bytes
                            restored_projects += 1
                        elif ext in (".parquet", ".csv"):
                            staged_dataset_files.append((fname, ext, raw_bytes))
                            staged_project_files[fname] = raw_bytes
                            restored_project_datasets += 1
                        else:
                            raise ValueError(f"Forbidden file type in staged projects: '{fname}'.")

                    for df_fname, df_ext, df_bytes in staged_dataset_files:
                        df_stem = os.path.splitext(df_fname)[0]
                        if df_stem not in staged_project_json_stems:
                            raise ValueError(f"Orphan dataset file '{df_fname}' without corresponding project JSON.")
                        if df_ext == ".parquet":
                            pd.read_parquet(io.BytesIO(df_bytes))
                        else:
                            pd.read_csv(io.BytesIO(df_bytes))

                if os.path.exists(staged_shares_dir):
                    for fname in sorted(os.listdir(staged_shares_dir)):
                        fpath = os.path.join(staged_shares_dir, fname)
                        if not os.path.isfile(fpath):
                            continue
                        if not fname.endswith(".json"):
                            raise ValueError(f"Forbidden file type in staged shares: '{fname}'.")
                        with open(fpath, "rb") as fp:
                            raw_bytes = fp.read()
                        share_obj = json.loads(raw_bytes.decode("utf-8"))
                        if not isinstance(share_obj, dict) or not share_obj.get("token"):
                            raise ValueError(f"Invalid share payload in '{fname}': missing object or token.")
                        staged_share_files[fname] = raw_bytes
                        restored_shares += 1

                staged_audit_path = os.path.join(extract_dir, "audit", "audit_trail.json")
                if os.path.exists(staged_audit_path):
                    with open(staged_audit_path, "r", encoding="utf-8") as fp:
                        raw_audit = json.load(fp)
                    ok_audit, err_audit, validated_audit = audit_logger.validate_audit_records(raw_audit)
                    if not ok_audit:
                        raise ValueError(f"Invalid audit trail in backup: {err_audit}")
                    staged_audit_records = validated_audit

                staged_telemetry_path = os.path.join(extract_dir, "telemetry", "telemetry_snapshot.json")
                if os.path.exists(staged_telemetry_path):
                    with open(staged_telemetry_path, "r", encoding="utf-8") as fp:
                        raw_tel = json.load(fp)
                    ok_tel, err_tel = telemetry_collector.validate_telemetry_snapshot(raw_tel)
                    if not ok_tel:
                        raise ValueError(f"Invalid telemetry snapshot in backup: {err_tel}")
                    staged_telemetry_snap = raw_tel

                # 4. Prepare Rollback Snapshots before mutating live directories or singletons
                dest_projects_dir = storage_manager.get_projects_dir()
                dest_shares_dir = storage_manager.get_shares_dir()
                os.makedirs(dest_projects_dir, exist_ok=True)
                os.makedirs(dest_shares_dir, exist_ok=True)

                rollback_projects_dir = os.path.join(rollback_dir, "projects")
                rollback_shares_dir = os.path.join(rollback_dir, "shares")
                self._snapshot_directory(dest_projects_dir, rollback_projects_dir, {".json", ".parquet", ".csv"})
                self._snapshot_directory(dest_shares_dir, rollback_shares_dir, {".json"})

                audit_rollback_snapshot = audit_logger.snapshot_state()
                telemetry_rollback_snapshot = telemetry_collector.snapshot_state()
                separate_overrides = storage_manager.has_separate_dir_overrides()

                # 5. Transactional Commit Phase (write-then-prune + atomic rollback on any failure)
                audit_restored_count = 0
                telemetry_restored = False
                telemetry_details: Dict[str, Any] = {}

                try:
                    # 5a. Write staged project files atomically
                    for fname, raw_bytes in staged_project_files.items():
                        dst = os.path.join(dest_projects_dir, fname)
                        storage_manager.atomic_write(dst, raw_bytes)

                    if not preserve_existing:
                        for fname in list(os.listdir(dest_projects_dir)):
                            ext = os.path.splitext(fname)[1].lower()
                            fpath = os.path.join(dest_projects_dir, fname)
                            if (
                                os.path.isfile(fpath)
                                and not fname.startswith(".")
                                and ext in (".json", ".parquet", ".csv")
                                and fname not in staged_project_files
                            ):
                                os.remove(fpath)

                    # 5b. Write staged share files atomically
                    for fname, raw_bytes in staged_share_files.items():
                        dst = os.path.join(dest_shares_dir, fname)
                        storage_manager.atomic_write(dst, raw_bytes)

                    if not preserve_existing:
                        for fname in list(os.listdir(dest_shares_dir)):
                            fpath = os.path.join(dest_shares_dir, fname)
                            if (
                                os.path.isfile(fpath)
                                and not fname.startswith(".")
                                and fname.endswith(".json")
                                and fname not in staged_share_files
                            ):
                                os.remove(fpath)

                    # 5c. Restore Audit Log Events (if present in archive)
                    if staged_audit_records is not None:
                        audit_res = audit_logger.restore_events(
                            staged_audit_records,
                            preserve_existing=preserve_existing,
                        )
                        audit_restored_count = audit_res.get("restored_count", 0)

                    # 5d. Restore Telemetry Snapshot (if present in archive)
                    if staged_telemetry_snap is not None:
                        telemetry_details = telemetry_collector.restore_telemetry_snapshot(
                            staged_telemetry_snap,
                            preserve_existing=preserve_existing,
                        )
                        telemetry_restored = bool(telemetry_details.get("telemetry_restored", False))

                except Exception as commit_exc:
                    logger.error(f"Commit failed during backup restoration, executing rollback: {commit_exc}")
                    try:
                        self._rollback_directory(dest_projects_dir, rollback_projects_dir, {".json", ".parquet", ".csv"})
                        self._rollback_directory(dest_shares_dir, rollback_shares_dir, {".json"})
                        audit_logger.restore_state(audit_rollback_snapshot)
                        telemetry_collector.restore_state(telemetry_rollback_snapshot)
                    except Exception as rb_exc:
                        logger.critical(f"Rollback encountered secondary error: {rb_exc}")
                    raise RuntimeError(f"Transactional restoration failed and was rolled back: {commit_exc}") from commit_exc

                # 6. Log successful restore audit event (recorded after restore so it isn't overwritten)
                audit_logger.log_event(
                    event_type=AuditEventType.ADMIN_BACKUP_RESTORE,
                    actor=actor,
                    outcome="success",
                    details={
                        "backup_id": manifest.get("backup_id"),
                        "restored_projects": restored_projects,
                        "restored_project_datasets": restored_project_datasets,
                        "restored_shares": restored_shares,
                        "restored_audit_events": audit_restored_count,
                        "telemetry_restored": telemetry_restored,
                        "preserve_existing": preserve_existing,
                        "signature_valid": True,
                    },
                )

                logger.info(
                    f"Transactional restoration complete: {restored_projects} projects, "
                    f"{restored_shares} shares, {audit_restored_count} audit events restored "
                    f"(telemetry_restored={telemetry_restored})."
                )

                return {
                    "status": "restored",
                    "backup_id": manifest.get("backup_id"),
                    "created_at": manifest.get("created_at"),
                    "preserve_existing": preserve_existing,
                    "projects_restored": restored_projects,
                    "project_datasets_restored": restored_project_datasets,
                    "shares_restored": restored_shares,
                    "audit_events_restored": audit_restored_count,
                    "telemetry_restored": telemetry_restored,
                    "telemetry_details": telemetry_details,
                    "signature_valid": True,
                    "rollback_protected": True,
                    "atomicity_scope": (
                        "two_phase_rollback_cross_directory" if separate_overrides else "two_phase_rollback"
                    ),
                }

            finally:
                if os.path.exists(staging_root):
                    try:
                        shutil.rmtree(staging_root)
                    except Exception as e:
                        logger.warning(f"Failed to cleanup staging directory {staging_root}: {e}")

    # -------------------------------------------------------------------------
    # Backup Management & Pruning
    # -------------------------------------------------------------------------

    def get_backup_status(self) -> Dict[str, Any]:
        """Returns backup inventory, signing configuration status, and metadata for admin dashboards."""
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
        signing_configured, signing_status = self.get_signing_key_status()

        return {
            "total_backups": len(available),
            "last_backup": last_backup,
            "backups_dir": backups_dir,
            "available_backups": available[:10],
            "signing_configured": signing_configured,
            "signing_status": signing_status,
            "backup_enabled": signing_configured,
            "canonical_secret_env": CANONICAL_SECRET_ENV_VAR,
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
