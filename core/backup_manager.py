"""
OpenDataLens — Disaster Recovery & Backup Engine
Phase 7.5.2: Production Closure — Enforced Creation Limits, Self-Validation,
Truthful Transactional Rollback, Incident Preservation & Lifecycle Tracking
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
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple, Set, Iterator
import pandas as pd

from core.storage_manager import storage_manager
from core.audit_logger import audit_logger, AuditEventType
from core.telemetry import telemetry_collector

logger = logging.getLogger("OpenDataLens.BackupManager")

# Shared Backup Safety Constraints (enforced uniformly across creation, validation, upload, restore)
MAX_BACKUP_ARCHIVE_BYTES = 50 * 1024 * 1024          # 50 MB compressed
MAX_BACKUP_UNCOMPRESSED_BYTES = 250 * 1024 * 1024    # 250 MB uncompressed limit
MAX_MANIFEST_BYTES = 10 * 1024 * 1024                # 10 MB manifest JSON limit
MAX_COMPRESSION_RATIO = 20.0
COMPRESSION_RATIO_ENFORCEMENT_MIN_BYTES = 64 * 1024  # Enforce ratio checks above 64 KB decompressed
MAX_BACKUP_ENTRIES = 500
MAX_RETAINED_BACKUPS = 5
MIN_SIGNING_KEY_BYTES = 32
MIN_HEX_SIGNING_KEY_CHARS = 64
STREAM_CHUNK_SIZE = 65536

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
_SAFE_INCIDENT_ID_RE = re.compile(r"^inc_[a-f0-9]{12}$")


class BackupConfigurationError(RuntimeError):
    """Raised when backup signing key configuration is missing or cryptographically insufficient."""


class BackupCreationLimitError(ValueError):
    """Raised when backup contents or generated archive violate safety bounds or self-validation."""


class BackupRestoreError(RuntimeError):
    """
    Raised when transactional restoration fails, carrying explicit, truthful rollback outcome
    and recovery incident metadata.
    """

    def __init__(
        self,
        message: str,
        *,
        recovery_status: str,
        recovery_required: bool,
        incident_id: str,
        next_action: str,
        rollback_errors_count: int = 0,
    ):
        super().__init__(message)
        self.recovery_status = recovery_status
        self.recovery_required = recovery_required
        self.incident_id = incident_id
        self.next_action = next_action
        self.rollback_errors_count = rollback_errors_count


class BackupManager:
    """
    Singleton manager providing bounded streaming disaster recovery snapshots,
    fail-closed HMAC manifest verification, strict archive validation, and
    transactional two-phase restoration with truthful rollback & incident preservation.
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
        self._active_restore_filenames: Set[str] = set()
        self._last_successful_backup: Optional[Dict[str, Any]] = None
        self._last_backup_validation: Optional[Dict[str, Any]] = None
        self._last_backup_failure: Optional[Dict[str, Any]] = None
        self._recent_failures: deque = deque(maxlen=10)
        self._latest_restoration: Optional[Dict[str, Any]] = None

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
            if len(raw) < MIN_HEX_SIGNING_KEY_CHARS:
                return False, "weak_length"
        else:
            if len(raw_bytes) < MIN_SIGNING_KEY_BYTES:
                return False, "weak_length"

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

        if "\\" in member_name or member_name.startswith("/") or ":" in member_name:
            raise ValueError(f"Dangerous path traversal sequence detected in archive entry: {member_name}")

        segments = member_name.split("/")
        for seg in segments:
            if not seg or seg in (".", "..") or seg.startswith("."):
                raise ValueError(f"Dangerous path traversal sequence detected in archive entry: {member_name}")

        dest_abs = os.path.abspath(dest_dir)
        target_abs = os.path.abspath(os.path.join(dest_abs, *segments))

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
                chunk = fp.read(STREAM_CHUNK_SIZE)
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
    def _stream_verify_entry(
        zf: zipfile.ZipFile,
        zinfo: zipfile.ZipInfo,
        expected_sha256: str,
        expected_size_bytes: int,
        remaining_total_bytes: int,
        compressed_archive_size: int,
        cumulative_uncompressed_so_far: int,
    ) -> int:
        """
        Streams a ZIP entry incrementally to verify SHA-256 checksum, byte length, and decompression
        bomb limits without allocating a duplicate uncompressed buffer for large files.
        Returns actual decompressed byte length.
        """
        hasher = hashlib.sha256()
        entry_read = 0
        with zf.open(zinfo, "r") as fp:
            while True:
                chunk = fp.read(STREAM_CHUNK_SIZE)
                if not chunk:
                    break
                entry_read += len(chunk)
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
                hasher.update(chunk)

        if entry_read != expected_size_bytes:
            raise ValueError(f"Integrity check failed: size mismatch for '{zinfo.filename}'.")
        if not hmac.compare_digest(hasher.hexdigest(), expected_sha256):
            raise ValueError(f"Integrity check failed: checksum mismatch for '{zinfo.filename}'.")
        return entry_read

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
    # Lifecycle & Retention Helpers
    # -------------------------------------------------------------------------

    @contextmanager
    def protect_archive(self, filename: Optional[str]) -> Iterator[None]:
        """Prevents retention pruning from removing a backup currently being restored or downloaded."""
        if not filename:
            yield
            return
        with self._lock:
            self._active_restore_filenames.add(filename)
        try:
            yield
        finally:
            with self._lock:
                self._active_restore_filenames.discard(filename)

    def _record_backup_failure(self, stage: str, reason: str, actor: str, backup_id: Optional[str] = None) -> None:
        """Records bounded, sanitized backup creation failure telemetry without exposing secrets."""
        clean_reason = str(reason).replace("\r", " ").replace("\n", " ")[:240]
        failure_rec = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "stage": stage,
            "reason": clean_reason,
            "backup_id": backup_id,
        }
        self._last_backup_failure = failure_rec
        self._recent_failures.appendleft(failure_rec)
        telemetry_collector.increment_event("backup_failures")
        audit_logger.log_event(
            event_type=AuditEventType.ADMIN_BACKUP_CREATE,
            actor=actor,
            outcome="failure",
            details={
                "stage": stage,
                "reason": clean_reason,
                "backup_id": backup_id,
            },
        )

    # -------------------------------------------------------------------------
    # Backup Creation (Preflight + Streaming Temp File + Self-Validation)
    # -------------------------------------------------------------------------

    def _preflight_backup_contents(
        self,
        projects_dir: str,
        shares_dir: str,
        backups_dir: str,
        audit_bytes: bytes,
        telemetry_bytes: bytes,
    ) -> Tuple[List[Tuple[str, str, int]], List[Tuple[str, str, int]], int]:
        """
        Inspects candidate backup sources prior to opening an archive:
        - Enforces allowed file policy
        - Counts total entries (including audit, telemetry, manifest) against MAX_BACKUP_ENTRIES
        - Sums uncompressed bytes against MAX_BACKUP_UNCOMPRESSED_BYTES
        - Checks available disk capacity before writing
        """
        project_sources: List[Tuple[str, str, int]] = []
        share_sources: List[Tuple[str, str, int]] = []
        total_uncompressed = len(audit_bytes) + len(telemetry_bytes)

        if len(audit_bytes) > MAX_BACKUP_UNCOMPRESSED_BYTES or len(telemetry_bytes) > MAX_BACKUP_UNCOMPRESSED_BYTES:
            raise BackupCreationLimitError("Audit or telemetry payload exceeds maximum uncompressed limit.")

        if os.path.exists(projects_dir):
            for fname in sorted(os.listdir(projects_dir)):
                src_file = os.path.join(projects_dir, fname)
                arcname = f"projects/{fname}"
                if (
                    os.path.isfile(src_file)
                    and not fname.startswith(".")
                    and self._is_allowed_archive_entry(arcname)
                ):
                    fsize = os.path.getsize(src_file)
                    project_sources.append((fname, src_file, fsize))
                    total_uncompressed += fsize

        if os.path.exists(shares_dir):
            for fname in sorted(os.listdir(shares_dir)):
                src_file = os.path.join(shares_dir, fname)
                arcname = f"shares/{fname}"
                if (
                    os.path.isfile(src_file)
                    and not fname.startswith(".")
                    and self._is_allowed_archive_entry(arcname)
                ):
                    fsize = os.path.getsize(src_file)
                    share_sources.append((fname, src_file, fsize))
                    total_uncompressed += fsize

        # +3 for audit/audit_trail.json, telemetry/telemetry_snapshot.json, manifest.json
        total_entries = len(project_sources) + len(share_sources) + 3
        if total_entries > MAX_BACKUP_ENTRIES:
            raise BackupCreationLimitError(
                f"Backup preflight failed: {total_entries} entries exceeds maximum limit of {MAX_BACKUP_ENTRIES}."
            )

        # Reserve conservative manifest overhead in preflight budget
        estimated_manifest_bytes = min(MAX_MANIFEST_BYTES, total_entries * 256 + 1024)
        if total_uncompressed + estimated_manifest_bytes > MAX_BACKUP_UNCOMPRESSED_BYTES:
            raise BackupCreationLimitError(
                f"Backup preflight failed: total uncompressed size exceeds {MAX_BACKUP_UNCOMPRESSED_BYTES // (1024*1024)} MB limit."
            )

        free_bytes = storage_manager.get_free_disk_bytes(backups_dir)
        if free_bytes is not None and free_bytes < 64 * 1024:
            raise BackupCreationLimitError(
                "Backup preflight failed: critically low free disk space (< 64 KB)."
            )

        return project_sources, share_sources, total_uncompressed

    @staticmethod
    def _stream_file_into_zip(
        zf: zipfile.ZipFile,
        src_path: str,
        arcname: str,
        cumulative_so_far: int,
    ) -> Tuple[str, int]:
        """
        Streams an individual file from disk into the ZIP archive in 64 KB chunks while
        computing SHA-256 and enforcing running MAX_BACKUP_UNCOMPRESSED_BYTES bounds.
        """
        hasher = hashlib.sha256()
        file_bytes_written = 0
        with open(src_path, "rb") as src_fp, zf.open(arcname, "w") as dst_fp:
            while True:
                chunk = src_fp.read(STREAM_CHUNK_SIZE)
                if not chunk:
                    break
                file_bytes_written += len(chunk)
                if cumulative_so_far + file_bytes_written > MAX_BACKUP_UNCOMPRESSED_BYTES:
                    raise BackupCreationLimitError(
                        f"Backup creation aborted: cumulative uncompressed size exceeds {MAX_BACKUP_UNCOMPRESSED_BYTES // (1024*1024)} MB."
                    )
                hasher.update(chunk)
                dst_fp.write(chunk)
        return hasher.hexdigest(), file_bytes_written

    def create_system_backup(self, actor: str = "admin", note: str = "") -> Dict[str, Any]:
        """
        Creates a full Disaster Recovery archive (.odlbkp.zip) via:
          1. Fail-closed signing key verification
          2. Content preflight (entry count, uncompressed size, disk space)
          3. Bounded chunked streaming into a temporary file on disk (low memory footprint)
          4. Compressed size & ratio checks after ZIP finalization
          5. Full validator self-verification BEFORE promotion
          6. Atomic same-filesystem promotion + post-validation retention pruning
        Existing valid backups remain intact if any step fails.
        """
        with self._lock:
            self._require_signing_key()

            storage_manager.ensure_storage_directories()
            backups_dir = storage_manager.get_backups_dir()
            projects_dir = storage_manager.get_projects_dir()
            shares_dir = storage_manager.get_shares_dir()

            backup_id = str(uuid.uuid4())
            timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            archive_filename = f"opendatalens_backup_{timestamp_str}_{backup_id[:8]}.odlbkp.zip"
            archive_path = os.path.join(backups_dir, archive_filename)
            temp_archive_path: Optional[str] = None

            try:
                audit_trail = audit_logger.export_events()
                audit_bytes = json.dumps(audit_trail, indent=2, default=str).encode("utf-8")

                telemetry_snap = telemetry_collector.export_backup_snapshot()
                telemetry_bytes = json.dumps(telemetry_snap, indent=2, default=str).encode("utf-8")

                project_sources, share_sources, _ = self._preflight_backup_contents(
                    projects_dir=projects_dir,
                    shares_dir=shares_dir,
                    backups_dir=backups_dir,
                    audit_bytes=audit_bytes,
                    telemetry_bytes=telemetry_bytes,
                )

                # Create temp archive directly inside backups_dir for same-filesystem atomic rename
                with tempfile.NamedTemporaryFile(
                    dir=backups_dir,
                    prefix=".tmp_backup_",
                    suffix=".odlbkp.zip",
                    delete=False,
                ) as tf:
                    temp_archive_path = tf.name

                files_catalog: Dict[str, Dict[str, Any]] = {}
                projects_count = 0
                shares_count = 0
                cumulative_uncompressed = 0
                entries_written = 0

                with zipfile.ZipFile(temp_archive_path, "w", zipfile.ZIP_DEFLATED) as zf:
                    # 1. Stream Projects & datasets
                    for fname, src_file, _ in project_sources:
                        entries_written += 1
                        if entries_written + 3 > MAX_BACKUP_ENTRIES:
                            raise BackupCreationLimitError(
                                f"Entry limit ({MAX_BACKUP_ENTRIES}) exceeded during backup creation."
                            )
                        arcname = f"projects/{fname}"
                        sha256_hex, size_written = self._stream_file_into_zip(
                            zf, src_file, arcname, cumulative_uncompressed
                        )
                        cumulative_uncompressed += size_written
                        files_catalog[arcname] = {
                            "sha256": sha256_hex,
                            "size_bytes": size_written,
                        }
                        if fname.endswith(".json"):
                            projects_count += 1

                    # 2. Stream Shares
                    for fname, src_file, _ in share_sources:
                        entries_written += 1
                        if entries_written + 3 > MAX_BACKUP_ENTRIES:
                            raise BackupCreationLimitError(
                                f"Entry limit ({MAX_BACKUP_ENTRIES}) exceeded during backup creation."
                            )
                        arcname = f"shares/{fname}"
                        sha256_hex, size_written = self._stream_file_into_zip(
                            zf, src_file, arcname, cumulative_uncompressed
                        )
                        cumulative_uncompressed += size_written
                        files_catalog[arcname] = {
                            "sha256": sha256_hex,
                            "size_bytes": size_written,
                        }
                        if fname.endswith(".json"):
                            shares_count += 1

                    # 3. Write Audit Trail
                    if cumulative_uncompressed + len(audit_bytes) > MAX_BACKUP_UNCOMPRESSED_BYTES:
                        raise BackupCreationLimitError("Audit payload causes uncompressed archive limit overflow.")
                    zf.writestr("audit/audit_trail.json", audit_bytes)
                    cumulative_uncompressed += len(audit_bytes)
                    files_catalog["audit/audit_trail.json"] = {
                        "sha256": self.compute_sha256(audit_bytes),
                        "size_bytes": len(audit_bytes),
                    }

                    # 4. Write Telemetry Snapshot
                    if cumulative_uncompressed + len(telemetry_bytes) > MAX_BACKUP_UNCOMPRESSED_BYTES:
                        raise BackupCreationLimitError("Telemetry payload causes uncompressed archive limit overflow.")
                    zf.writestr("telemetry/telemetry_snapshot.json", telemetry_bytes)
                    cumulative_uncompressed += len(telemetry_bytes)
                    files_catalog["telemetry/telemetry_snapshot.json"] = {
                        "sha256": self.compute_sha256(telemetry_bytes),
                        "size_bytes": len(telemetry_bytes),
                    }

                    # 5. Build, Size-Check, and Sign Manifest
                    clean_note = str(note or "").replace("\r", " ").replace("\n", " ").strip()[:200]
                    created_at_iso = datetime.now(timezone.utc).isoformat()
                    manifest_body = {
                        "backup_id": backup_id,
                        "created_at": created_at_iso,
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
                    if len(manifest_bytes) > MAX_MANIFEST_BYTES:
                        raise BackupCreationLimitError(
                            f"Backup manifest exceeds maximum allowed size ({MAX_MANIFEST_BYTES // (1024*1024)} MB)."
                        )
                    if cumulative_uncompressed + len(manifest_bytes) > MAX_BACKUP_UNCOMPRESSED_BYTES:
                        raise BackupCreationLimitError("Manifest causes uncompressed archive limit overflow.")
                    zf.writestr("manifest.json", manifest_bytes)
                    cumulative_uncompressed += len(manifest_bytes)

                # 6. Enforce compressed-size and compression-ratio limits after ZIP finalization
                compressed_size = os.path.getsize(temp_archive_path)
                if compressed_size > MAX_BACKUP_ARCHIVE_BYTES:
                    raise BackupCreationLimitError(
                        f"Generated backup exceeds maximum compressed size of {MAX_BACKUP_ARCHIVE_BYTES // (1024*1024)} MB."
                    )

                if (
                    cumulative_uncompressed > COMPRESSION_RATIO_ENFORCEMENT_MIN_BYTES
                    and compressed_size > 0
                    and (cumulative_uncompressed / compressed_size) > MAX_COMPRESSION_RATIO
                ):
                    ratio = cumulative_uncompressed / compressed_size
                    raise BackupCreationLimitError(
                        f"Generated backup compression ratio ({ratio:.1f}x) exceeds {MAX_COMPRESSION_RATIO}x validator limit."
                    )

                # 7. Run strict self-validation using exact restoration validator before promoting
                is_valid, val_msg, _ = self.validate_backup_archive_file(temp_archive_path)
                self._last_backup_validation = {
                    "status": "passed" if is_valid else "failed",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "message": val_msg,
                    "backup_id": backup_id,
                }
                if not is_valid:
                    raise BackupCreationLimitError(f"Backup failed self-validation prior to promotion: {val_msg}")

                # 8. Atomically promote validated temp archive to final destination
                os.replace(temp_archive_path, archive_path)
                temp_archive_path = None

                # 9. Prune older backups ONLY AFTER validation & atomic commit succeeded
                self._prune_old_backups(keep=MAX_RETAINED_BACKUPS, protected_filenames={archive_filename})

                result_summary = {
                    "status": "success",
                    "backup_id": backup_id,
                    "filename": archive_filename,
                    "size_bytes": compressed_size,
                    "size_mb": round(compressed_size / (1024 * 1024), 2),
                    "created_at": created_at_iso,
                    "validated": True,
                    "counts": manifest_body["counts"],
                }
                self._last_successful_backup = dict(result_summary)

                audit_logger.log_event(
                    event_type=AuditEventType.ADMIN_BACKUP_CREATE,
                    actor=actor,
                    outcome="success",
                    details={
                        "backup_id": backup_id,
                        "filename": archive_filename,
                        "size_bytes": compressed_size,
                        "projects_count": projects_count,
                        "shares_count": shares_count,
                        "audit_events_count": len(audit_trail),
                        "validated": True,
                        "note": clean_note,
                    },
                )

                logger.info(f"Validated system backup created: {archive_filename} ({compressed_size} bytes)")
                return result_summary

            except BackupConfigurationError:
                raise
            except Exception as exc:
                self._record_backup_failure(
                    stage="creation" if not isinstance(exc, BackupCreationLimitError) else "preflight_or_validation",
                    reason=str(exc),
                    actor=actor,
                    backup_id=backup_id,
                )
                raise
            finally:
                if temp_archive_path and os.path.exists(temp_archive_path):
                    try:
                        os.remove(temp_archive_path)
                    except Exception as cleanup_exc:
                        logger.warning(f"Failed to remove temporary backup file {temp_archive_path}: {cleanup_exc}")

    # -------------------------------------------------------------------------
    # Strict Archive Validation (Fail-Closed, Supports Both Bytes & File)
    # -------------------------------------------------------------------------

    def _validate_zipfile(self, zf: zipfile.ZipFile, compressed_size: int) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Core archive validator shared identically across creation self-checks and restoration."""
        infolist = zf.infolist()
        if len(infolist) == 0:
            return False, "Archive is empty and contains no entries.", None
        if len(infolist) > MAX_BACKUP_ENTRIES:
            return False, f"Archive contains {len(infolist)} entries, exceeding limit of {MAX_BACKUP_ENTRIES}.", None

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
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                return False, f"Symbolic link entry '{name}' is forbidden in backup archive.", None

            lower_name = name.lower()
            if lower_name in seen_names:
                return False, f"Duplicate ZIP entry '{name}' detected.", None
            seen_names.add(lower_name)

            self.validate_safe_zip_entry(dummy_dest, name)
            if not self._is_allowed_archive_entry(name):
                return False, f"Unexpected or disallowed archive entry '{name}'.", None

            declared_uncompressed += max(0, info.file_size)
            info_by_name[name] = info

        if declared_uncompressed > MAX_BACKUP_UNCOMPRESSED_BYTES:
            return False, "Archive declared uncompressed size exceeds maximum allowed limit.", None

        if "manifest.json" not in info_by_name:
            return False, "Archive is missing required 'manifest.json' metadata.", None

        cumulative_uncompressed = 0
        manifest_bytes = self._read_entry_bounded(
            zf=zf,
            zinfo=info_by_name["manifest.json"],
            max_entry_bytes=MAX_MANIFEST_BYTES,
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

        if not self.verify_manifest_signature(manifest_body, signature):
            return (
                False,
                "Archive integrity verification failed: invalid, forged, or untrusted HMAC signature.",
                None,
            )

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

        for arcname, meta in catalog.items():
            remaining = MAX_BACKUP_UNCOMPRESSED_BYTES - cumulative_uncompressed
            verified_len = self._stream_verify_entry(
                zf=zf,
                zinfo=info_by_name[arcname],
                expected_sha256=meta["sha256"],
                expected_size_bytes=meta["size_bytes"],
                remaining_total_bytes=remaining,
                compressed_archive_size=compressed_size,
                cumulative_uncompressed_so_far=cumulative_uncompressed,
            )
            cumulative_uncompressed += verified_len

        manifest_verified = dict(manifest_body)
        manifest_verified["signature_valid"] = True
        return True, "Archive verified successfully.", manifest_verified

    def validate_backup_archive_file(self, archive_path: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Validates an archive file directly from disk using bounded streaming I/O."""
        try:
            self._require_signing_key()
        except BackupConfigurationError as bce:
            return False, str(bce), None

        if not archive_path or not os.path.exists(archive_path):
            return False, "Backup archive file does not exist.", None

        compressed_size = os.path.getsize(archive_path)
        if compressed_size == 0:
            return False, "Empty archive data provided.", None
        if compressed_size > MAX_BACKUP_ARCHIVE_BYTES:
            return False, f"Archive exceeds maximum compressed size of {MAX_BACKUP_ARCHIVE_BYTES // (1024*1024)} MB.", None

        try:
            if not zipfile.is_zipfile(archive_path):
                return False, "Supplied payload is not a valid ZIP archive.", None
            with zipfile.ZipFile(archive_path, "r") as zf:
                return self._validate_zipfile(zf, compressed_size)
        except ValueError as ve:
            return False, f"Security validation failed: {str(ve)}", None
        except Exception as e:
            return False, f"Corrupted or invalid archive format: {str(e)}", None

    def validate_backup_archive(self, archive_bytes: bytes) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Strictly validates an in-memory backup archive payload (fail-closed)."""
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
                return self._validate_zipfile(zf, compressed_size)
        except ValueError as ve:
            return False, f"Security validation failed: {str(ve)}", None
        except Exception as e:
            return False, f"Corrupted or invalid archive format: {str(e)}", None

    # -------------------------------------------------------------------------
    # Transactional Backup Restoration & Truthful Rollback
    # -------------------------------------------------------------------------

    @staticmethod
    def _snapshot_directory(src_dir: str, snapshot_dir: str, allowed_exts: Set[str]) -> List[str]:
        """Copies existing eligible files from src_dir into snapshot_dir for rollback."""
        os.makedirs(snapshot_dir, exist_ok=True)
        captured: List[str] = []
        if not os.path.exists(src_dir):
            return captured
        for fname in sorted(os.listdir(src_dir)):
            ext = os.path.splitext(fname)[1].lower()
            src_path = os.path.join(src_dir, fname)
            if os.path.isfile(src_path) and not fname.startswith(".") and ext in allowed_exts:
                shutil.copy2(src_path, os.path.join(snapshot_dir, fname))
                captured.append(fname)
        return captured

    @staticmethod
    def _rollback_directory(dest_dir: str, snapshot_dir: str, allowed_exts: Set[str]) -> List[str]:
        """
        Restores dest_dir back to pre-transaction state captured in snapshot_dir.
        Never swallows errors: returns a list of failure descriptions if any step fails.
        """
        errors: List[str] = []
        try:
            os.makedirs(dest_dir, exist_ok=True)
        except Exception as exc:
            errors.append(f"directory_init_failed:{type(exc).__name__}")
            return errors

        try:
            snapshot_files = set(os.listdir(snapshot_dir)) if os.path.exists(snapshot_dir) else set()
        except Exception as exc:
            errors.append(f"snapshot_read_failed:{type(exc).__name__}")
            return errors

        # 1. Remove newly introduced files not present before transaction
        try:
            current_entries = list(os.listdir(dest_dir))
        except Exception as exc:
            errors.append(f"dest_list_failed:{type(exc).__name__}")
            current_entries = []

        for fname in current_entries:
            ext = os.path.splitext(fname)[1].lower()
            fpath = os.path.join(dest_dir, fname)
            if os.path.isfile(fpath) and not fname.startswith(".") and ext in allowed_exts:
                if fname not in snapshot_files:
                    try:
                        os.remove(fpath)
                    except Exception as exc:
                        errors.append(f"remove_added_failed:{fname}:{type(exc).__name__}")

        # 2. Restore original snapshot files
        for fname in sorted(snapshot_files):
            src_path = os.path.join(snapshot_dir, fname)
            dst_path = os.path.join(dest_dir, fname)
            if os.path.isfile(src_path):
                try:
                    with open(src_path, "rb") as fp:
                        data = fp.read()
                    storage_manager.atomic_write(dst_path, data)
                    if not os.path.exists(dst_path) or os.path.getsize(dst_path) != len(data):
                        errors.append(f"verify_size_failed:{fname}")
                except Exception as exc:
                    errors.append(f"restore_original_failed:{fname}:{type(exc).__name__}")

        return errors

    @staticmethod
    def _preserve_recovery_snapshot(
        rollback_dir: str,
        incident_id: str,
        backup_id: Optional[str],
        error_count: int,
        next_action: str,
    ) -> Optional[str]:
        """
        Preserves the pre-transaction rollback snapshot outside temp staging so administrators
        can recover when automated rollback fails or is incomplete.
        Returns destination incident dir or None if preservation itself failed.
        """
        incidents_root = storage_manager.get_recovery_incidents_dir()
        os.makedirs(incidents_root, exist_ok=True)
        incident_dir = os.path.join(incidents_root, incident_id)
        if os.path.exists(incident_dir):
            shutil.rmtree(incident_dir, ignore_errors=True)
        try:
            shutil.move(rollback_dir, incident_dir)
        except Exception:
            try:
                shutil.copytree(rollback_dir, incident_dir)
            except Exception as copy_exc:
                logger.critical(f"Failed to preserve recovery snapshot for incident {incident_id}: {copy_exc}")
                return None

        meta = {
            "incident_id": incident_id,
            "backup_id": backup_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "recovery_status": "restore_failed_rollback_incomplete",
            "recovery_required": True,
            "rollback_errors_count": error_count,
            "next_action": next_action,
            "resolved": False,
        }
        try:
            storage_manager.atomic_write(
                os.path.join(incident_dir, "incident.json"),
                json.dumps(meta, indent=2),
            )
        except Exception as meta_exc:
            logger.warning(f"Saved recovery snapshot for {incident_id} without metadata file: {meta_exc}")

        return incident_dir

    def restore_system_backup_file(
        self,
        archive_path: str,
        actor: str = "admin",
        preserve_existing: bool = True,
    ) -> Dict[str, Any]:
        """
        Transactionally restores projects (+ datasets), shares, audit trail, and telemetry
        directly from an archive file on disk without duplicating archive bytes in memory.
        """
        with self._lock:
            self._require_signing_key()

            is_valid, msg, manifest = self.validate_backup_archive_file(archive_path)
            if not is_valid or not manifest or not manifest.get("signature_valid"):
                raise ValueError(f"Backup restoration rejected: {msg}")

            storage_manager.ensure_storage_directories()
            base_dir = storage_manager.get_base_storage_dir()
            staging_root = tempfile.mkdtemp(prefix="restore_staging_", dir=base_dir)
            extract_dir = os.path.join(staging_root, "extracted")
            rollback_dir = os.path.join(staging_root, "rollback")
            os.makedirs(extract_dir, exist_ok=True)
            os.makedirs(rollback_dir, exist_ok=True)

            preserve_rollback_dir_on_exit = False
            staged_project_files: Dict[str, str] = {}
            staged_share_files: Dict[str, str] = {}
            staged_audit_records: Optional[List[Dict[str, Any]]] = None
            staged_telemetry_snap: Optional[Dict[str, Any]] = None

            restored_projects = 0
            restored_project_datasets = 0
            restored_shares = 0

            try:
                # 1. Extract into isolated staging via chunked streaming
                compressed_size = os.path.getsize(archive_path)
                cumulative_uncompressed = 0
                with zipfile.ZipFile(archive_path, "r") as zf:
                    for member in zf.infolist():
                        if member.filename == "manifest.json":
                            continue
                        target_path = self.validate_safe_zip_entry(extract_dir, member.filename)
                        os.makedirs(os.path.dirname(target_path), exist_ok=True)
                        entry_written = 0
                        with zf.open(member, "r") as src_fp, open(target_path, "wb") as dst_fp:
                            while True:
                                chunk = src_fp.read(STREAM_CHUNK_SIZE)
                                if not chunk:
                                    break
                                entry_written += len(chunk)
                                new_total = cumulative_uncompressed + entry_written
                                if new_total > MAX_BACKUP_UNCOMPRESSED_BYTES:
                                    raise ValueError("Uncompressed limit exceeded during extraction.")
                                dst_fp.write(chunk)
                        cumulative_uncompressed += entry_written

                # 2. Validate ALL staged payloads BEFORE touching live storage or singletons
                staged_projects_dir = os.path.join(extract_dir, "projects")
                staged_shares_dir = os.path.join(extract_dir, "shares")
                staged_project_json_stems: Set[str] = set()
                staged_dataset_files: List[Tuple[str, str, str]] = []

                if os.path.exists(staged_projects_dir):
                    for fname in sorted(os.listdir(staged_projects_dir)):
                        fpath = os.path.join(staged_projects_dir, fname)
                        if not os.path.isfile(fpath):
                            continue
                        ext = os.path.splitext(fname)[1].lower()
                        stem = os.path.splitext(fname)[0]
                        if ext == ".json":
                            with open(fpath, "r", encoding="utf-8") as fp:
                                proj_obj = json.load(fp)
                            if not isinstance(proj_obj, dict) or not proj_obj.get("id"):
                                raise ValueError(f"Invalid project payload in '{fname}': missing object or id.")
                            staged_project_json_stems.add(stem)
                            staged_project_files[fname] = fpath
                            restored_projects += 1
                        elif ext in (".parquet", ".csv"):
                            staged_dataset_files.append((fname, ext, fpath))
                            staged_project_files[fname] = fpath
                            restored_project_datasets += 1
                        else:
                            raise ValueError(f"Forbidden file type in staged projects: '{fname}'.")

                    for df_fname, df_ext, df_fpath in staged_dataset_files:
                        df_stem = os.path.splitext(df_fname)[0]
                        if df_stem not in staged_project_json_stems:
                            raise ValueError(f"Orphan dataset file '{df_fname}' without corresponding project JSON.")
                        if df_ext == ".parquet":
                            pd.read_parquet(df_fpath)
                        else:
                            pd.read_csv(df_fpath)

                if os.path.exists(staged_shares_dir):
                    for fname in sorted(os.listdir(staged_shares_dir)):
                        fpath = os.path.join(staged_shares_dir, fname)
                        if not os.path.isfile(fpath):
                            continue
                        if not fname.endswith(".json"):
                            raise ValueError(f"Forbidden file type in staged shares: '{fname}'.")
                        with open(fpath, "r", encoding="utf-8") as fp:
                            share_obj = json.load(fp)
                        if not isinstance(share_obj, dict) or not share_obj.get("token"):
                            raise ValueError(f"Invalid share payload in '{fname}': missing object or token.")
                        staged_share_files[fname] = fpath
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

                # 3. Capture Pre-Commit Rollback Snapshots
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

                # 4. Transactional Commit Phase
                audit_restored_count = 0
                telemetry_restored = False
                telemetry_details: Dict[str, Any] = {}

                try:
                    # 4a. Write staged project files atomically
                    for fname, src_fpath in staged_project_files.items():
                        dst = os.path.join(dest_projects_dir, fname)
                        with open(src_fpath, "rb") as sfp:
                            storage_manager.atomic_write(dst, sfp.read())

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

                    # 4b. Write staged share files atomically
                    for fname, src_fpath in staged_share_files.items():
                        dst = os.path.join(dest_shares_dir, fname)
                        with open(src_fpath, "rb") as sfp:
                            storage_manager.atomic_write(dst, sfp.read())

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

                    # 4c. Restore Audit Log Events
                    if staged_audit_records is not None:
                        audit_res = audit_logger.restore_events(
                            staged_audit_records,
                            preserve_existing=preserve_existing,
                        )
                        audit_restored_count = audit_res.get("restored_count", 0)

                    # 4d. Restore Telemetry Snapshot
                    if staged_telemetry_snap is not None:
                        telemetry_details = telemetry_collector.restore_telemetry_snapshot(
                            staged_telemetry_snap,
                            preserve_existing=preserve_existing,
                        )
                        telemetry_restored = bool(telemetry_details.get("telemetry_restored", False))

                except Exception as commit_exc:
                    incident_id = f"inc_{uuid.uuid4().hex[:12]}"
                    logger.error(
                        f"Commit failed during restoration (incident={incident_id}): {type(commit_exc).__name__}"
                    )

                    rollback_errors: List[str] = []
                    rollback_errors.extend(
                        [f"projects:{e}" for e in self._rollback_directory(dest_projects_dir, rollback_projects_dir, {".json", ".parquet", ".csv"})]
                    )
                    rollback_errors.extend(
                        [f"shares:{e}" for e in self._rollback_directory(dest_shares_dir, rollback_shares_dir, {".json"})]
                    )

                    try:
                        audit_logger.restore_state(audit_rollback_snapshot)
                    except Exception as arb_exc:
                        rollback_errors.append(f"audit_rollback_failed:{type(arb_exc).__name__}")

                    try:
                        telemetry_collector.restore_state(telemetry_rollback_snapshot)
                    except Exception as trb_exc:
                        rollback_errors.append(f"telemetry_rollback_failed:{type(trb_exc).__name__}")

                    if not rollback_errors:
                        recovery_status = "restore_failed_rollback_succeeded"
                        recovery_required = False
                        next_action = (
                            "Pre-restoration state was verified intact via rollback. "
                            "Check storage health before retrying restoration."
                        )
                        audit_logger.log_event(
                            event_type=AuditEventType.ADMIN_BACKUP_RESTORE,
                            actor=actor,
                            outcome="failure",
                            details={
                                "backup_id": manifest.get("backup_id"),
                                "incident_id": incident_id,
                                "recovery_status": recovery_status,
                                "recovery_required": False,
                                "commit_error": type(commit_exc).__name__,
                            },
                        )
                        self._latest_restoration = {
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "backup_id": manifest.get("backup_id"),
                            "recovery_status": recovery_status,
                            "recovery_required": False,
                            "incident_id": incident_id,
                            "next_action": next_action,
                        }
                        raise BackupRestoreError(
                            f"Transactional restoration failed and was rolled back cleanly (incident {incident_id}): {commit_exc}",
                            recovery_status=recovery_status,
                            recovery_required=False,
                            incident_id=incident_id,
                            next_action=next_action,
                            rollback_errors_count=0,
                        ) from commit_exc

                    # Incomplete rollback -> CRITICAL state! Preserve recovery snapshot!
                    recovery_status = "restore_failed_rollback_incomplete"
                    recovery_required = True
                    next_action = (
                        f"CRITICAL: Automated rollback failed ({len(rollback_errors)} step(s)). "
                        f"Pre-restore recovery snapshot preserved as incident '{incident_id}'. "
                        "Inspect disk space/permissions, restore from the preserved snapshot or verified backup, "
                        "and resolve the incident in Admin -> Disaster Recovery."
                    )
                    preserved_path = self._preserve_recovery_snapshot(
                        rollback_dir=rollback_dir,
                        incident_id=incident_id,
                        backup_id=manifest.get("backup_id"),
                        error_count=len(rollback_errors),
                        next_action=next_action,
                    )
                    if preserved_path is None:
                        # Last resort: keep staging_root intact on disk so rollback snapshot is never destroyed!
                        preserve_rollback_dir_on_exit = True

                    logger.critical(
                        f"CRITICAL RECOVERY REQUIRED: Incomplete rollback for incident={incident_id} "
                        f"rollback_errors={len(rollback_errors)}"
                    )
                    audit_logger.log_event(
                        event_type=AuditEventType.ADMIN_BACKUP_RESTORE,
                        actor=actor,
                        outcome="failure",
                        details={
                            "backup_id": manifest.get("backup_id"),
                            "incident_id": incident_id,
                            "recovery_status": recovery_status,
                            "recovery_required": True,
                            "rollback_errors_count": len(rollback_errors),
                            "next_action": next_action,
                        },
                    )
                    self._latest_restoration = {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "backup_id": manifest.get("backup_id"),
                        "recovery_status": recovery_status,
                        "recovery_required": True,
                        "incident_id": incident_id,
                        "rollback_errors_count": len(rollback_errors),
                        "next_action": next_action,
                    }
                    raise BackupRestoreError(
                        f"CRITICAL: Restoration failed AND rollback was incomplete (incident {incident_id}). Administrator intervention required.",
                        recovery_status=recovery_status,
                        recovery_required=True,
                        incident_id=incident_id,
                        next_action=next_action,
                        rollback_errors_count=len(rollback_errors),
                    ) from commit_exc

                # 5. Record Success & Return Truthful Status
                restored_at = datetime.now(timezone.utc).isoformat()
                audit_logger.log_event(
                    event_type=AuditEventType.ADMIN_BACKUP_RESTORE,
                    actor=actor,
                    outcome="success",
                    details={
                        "backup_id": manifest.get("backup_id"),
                        "recovery_status": "restore_succeeded",
                        "recovery_required": False,
                        "restored_projects": restored_projects,
                        "restored_project_datasets": restored_project_datasets,
                        "restored_shares": restored_shares,
                        "restored_audit_events": audit_restored_count,
                        "telemetry_restored": telemetry_restored,
                        "preserve_existing": preserve_existing,
                        "signature_valid": True,
                    },
                )

                response_payload = {
                    "status": "restored",
                    "recovery_status": "restore_succeeded",
                    "rollback_status": "not_needed",
                    "recovery_required": False,
                    "backup_id": manifest.get("backup_id"),
                    "created_at": manifest.get("created_at"),
                    "restored_at": restored_at,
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
                self._latest_restoration = dict(response_payload)

                logger.info(
                    f"Transactional restoration complete: {restored_projects} projects, "
                    f"{restored_shares} shares, {audit_restored_count} audit events restored "
                    f"(telemetry_restored={telemetry_restored})."
                )
                return response_payload

            finally:
                if not preserve_rollback_dir_on_exit and os.path.exists(staging_root):
                    try:
                        shutil.rmtree(staging_root)
                    except Exception as e:
                        logger.warning(f"Failed to cleanup staging directory: {type(e).__name__}")

    def restore_system_backup(
        self,
        archive_bytes: bytes,
        actor: str = "admin",
        preserve_existing: bool = True,
    ) -> Dict[str, Any]:
        """
        Transactionally restores projects (+ datasets), shares, audit trail, and telemetry
        from an in-memory archive bytes payload (streaming through a temporary disk file).
        """
        self._require_signing_key()
        is_valid, msg, _ = self.validate_backup_archive(archive_bytes)
        if not is_valid:
            raise ValueError(f"Backup restoration rejected: {msg}")

        storage_manager.ensure_storage_directories()
        backups_dir = storage_manager.get_backups_dir()
        temp_path: Optional[str] = None
        try:
            with tempfile.NamedTemporaryFile(dir=backups_dir, prefix=".tmp_upload_", suffix=".zip", delete=False) as tf:
                tf.write(archive_bytes)
                temp_path = tf.name
            return self.restore_system_backup_file(
                archive_path=temp_path,
                actor=actor,
                preserve_existing=preserve_existing,
            )
        finally:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except Exception:
                    pass

    # -------------------------------------------------------------------------
    # Recovery Incident Visibility & Controlled Admin Cleanup
    # -------------------------------------------------------------------------

    def get_recovery_incidents(self, include_resolved: bool = False) -> List[Dict[str, Any]]:
        """Lists preserved recovery incident snapshots safely without exposing raw paths or secrets."""
        incidents_root = storage_manager.get_recovery_incidents_dir()
        results: List[Dict[str, Any]] = []
        if not os.path.exists(incidents_root):
            return results

        for entry in sorted(os.listdir(incidents_root), reverse=True):
            if not _SAFE_INCIDENT_ID_RE.match(entry):
                continue
            inc_dir = os.path.join(incidents_root, entry)
            meta_file = os.path.join(inc_dir, "incident.json")
            if not os.path.isdir(inc_dir) or not os.path.exists(meta_file):
                continue
            try:
                with open(meta_file, "r", encoding="utf-8") as fp:
                    meta = json.load(fp)
                is_resolved = bool(meta.get("resolved", False))
                if not include_resolved and is_resolved:
                    continue
                results.append({
                    "incident_id": meta.get("incident_id", entry),
                    "backup_id": meta.get("backup_id"),
                    "created_at": meta.get("created_at"),
                    "recovery_status": meta.get("recovery_status", "restore_failed_rollback_incomplete"),
                    "recovery_required": not is_resolved,
                    "rollback_errors_count": meta.get("rollback_errors_count", 0),
                    "next_action": meta.get("next_action"),
                    "resolved": is_resolved,
                    "resolved_at": meta.get("resolved_at"),
                })
            except Exception:
                continue
        return results

    def resolve_recovery_incident(
        self,
        incident_id: str,
        cleanup_snapshot: bool = True,
        actor: str = "admin",
    ) -> Dict[str, Any]:
        """
        Controlled administrator resolution for an incomplete-rollback incident.
        Only deletes preserved recovery snapshots when explicitly confirmed resolved.
        """
        if not incident_id or not _SAFE_INCIDENT_ID_RE.match(incident_id.strip()):
            raise ValueError("Invalid incident ID format.")

        clean_id = incident_id.strip()
        incidents_root = storage_manager.get_recovery_incidents_dir()
        inc_dir = os.path.join(incidents_root, clean_id)
        meta_file = os.path.join(inc_dir, "incident.json")

        if not os.path.isdir(inc_dir) or not os.path.exists(meta_file):
            raise FileNotFoundError(f"Recovery incident '{clean_id}' not found.")

        with open(meta_file, "r", encoding="utf-8") as fp:
            meta = json.load(fp)

        resolved_at = datetime.now(timezone.utc).isoformat()
        if cleanup_snapshot:
            shutil.rmtree(inc_dir)
            snapshot_deleted = True
        else:
            meta["resolved"] = True
            meta["recovery_required"] = False
            meta["resolved_at"] = resolved_at
            meta["resolved_by"] = actor
            storage_manager.atomic_write(meta_file, json.dumps(meta, indent=2))
            snapshot_deleted = False

        if self._latest_restoration and self._latest_restoration.get("incident_id") == clean_id:
            self._latest_restoration["recovery_required"] = False
            self._latest_restoration["resolved_at"] = resolved_at

        audit_logger.log_event(
            event_type=AuditEventType.ADMIN_BACKUP_RESTORE,
            actor=actor,
            outcome="success",
            details={
                "incident_id": clean_id,
                "action": "recovery_incident_resolved",
                "snapshot_deleted": snapshot_deleted,
            },
        )
        return {
            "status": "resolved",
            "incident_id": clean_id,
            "resolved_at": resolved_at,
            "snapshot_deleted": snapshot_deleted,
        }

    def cleanup_old_resolved_incidents(self, max_age_days: int = 30) -> int:
        """
        Controlled cleanup helper that ONLY removes explicitly resolved incident artifacts
        older than max_age_days. NEVER removes unresolved recovery snapshots.
        """
        incidents_root = storage_manager.get_recovery_incidents_dir()
        if not os.path.exists(incidents_root):
            return 0
        now_ts = datetime.now(timezone.utc).timestamp()
        max_age_sec = max(1, max_age_days) * 86400
        cleaned = 0

        for entry in os.listdir(incidents_root):
            if not _SAFE_INCIDENT_ID_RE.match(entry):
                continue
            inc_dir = os.path.join(incidents_root, entry)
            meta_file = os.path.join(inc_dir, "incident.json")
            if not os.path.isdir(inc_dir) or not os.path.exists(meta_file):
                continue
            try:
                with open(meta_file, "r", encoding="utf-8") as fp:
                    meta = json.load(fp)
                if not meta.get("resolved", False):
                    continue  # NEVER auto-delete unresolved incidents
                resolved_ts_str = meta.get("resolved_at") or meta.get("created_at")
                cleaned_ts = resolved_ts_str[:-1] + "+00:00" if resolved_ts_str.endswith("Z") else resolved_ts_str
                dt = datetime.fromisoformat(cleaned_ts)
                if (now_ts - dt.timestamp()) >= max_age_sec:
                    shutil.rmtree(inc_dir)
                    cleaned += 1
            except Exception:
                continue
        return cleaned

    # -------------------------------------------------------------------------
    # Backup Management & Pruning
    # -------------------------------------------------------------------------

    def get_backup_status(self) -> Dict[str, Any]:
        """Returns comprehensive backup inventory, lifecycle telemetry, and incident status."""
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
        unresolved_incidents = self.get_recovery_incidents(include_resolved=False)

        return {
            "total_backups": len(available),
            "last_backup": last_backup,
            "available_backups": available[:10],
            "signing_configured": signing_configured,
            "signing_status": signing_status,
            "backup_enabled": signing_configured,
            "canonical_secret_env": CANONICAL_SECRET_ENV_VAR,
            "last_successful_backup": self._last_successful_backup,
            "last_backup_validation": self._last_backup_validation,
            "last_backup_failure": self._last_backup_failure,
            "recent_failures": list(self._recent_failures),
            "latest_restoration": self._latest_restoration,
            "unresolved_recovery_incidents": unresolved_incidents,
            "recovery_required": len(unresolved_incidents) > 0,
            "retention_policy": {
                "max_retained_backups": MAX_RETAINED_BACKUPS,
                "protects_latest_valid": True,
                "protects_active_restore": True,
                "max_compressed_mb": MAX_BACKUP_ARCHIVE_BYTES // (1024 * 1024),
                "max_uncompressed_mb": MAX_BACKUP_UNCOMPRESSED_BYTES // (1024 * 1024),
                "max_entries": MAX_BACKUP_ENTRIES,
                "max_compression_ratio": MAX_COMPRESSION_RATIO,
            },
            "scheduled_backups_enabled": False,
            "schedule_mode": "manual_on_demand",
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

    def _prune_old_backups(
        self,
        keep: int = MAX_RETAINED_BACKUPS,
        protected_filenames: Optional[Set[str]] = None,
    ) -> None:
        """
        Prunes older backups safely to prevent unbounded disk growth.
        Never deletes the newest valid backup or any archive currently locked in restoration/download.
        """
        backups_dir = storage_manager.get_backups_dir()
        if not os.path.exists(backups_dir):
            return

        backups = [
            os.path.join(backups_dir, f)
            for f in os.listdir(backups_dir)
            if f.endswith(".zip") and not f.startswith(".")
        ]
        backups.sort(key=lambda p: os.path.getmtime(p), reverse=True)

        if len(backups) <= keep:
            return

        protected = set(protected_filenames or set()) | set(self._active_restore_filenames)
        # Always protect newest valid backup at index 0
        if backups:
            protected.add(os.path.basename(backups[0]))

        for old_file in backups[keep:]:
            if os.path.basename(old_file) in protected:
                continue
            try:
                os.remove(old_file)
                logger.info(f"Pruned old backup file: {os.path.basename(old_file)}")
            except Exception as e:
                logger.warning(f"Failed to prune old backup: {type(e).__name__}")


# Global Singleton Instance
backup_manager = BackupManager()
