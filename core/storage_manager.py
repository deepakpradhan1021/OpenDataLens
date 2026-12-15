"""
OpenDataLens — Unified Persistent Storage & Filesystem Resiliency Manager
Phase 7.5: Final Production Readiness & Storage Reliability
Provides directory path resolution, storage health validation, disk usage probes,
atomic writes, and filesystem error handling for Render container & persistent disk environments.
"""

import os
import shutil
import tempfile
import errno
import logging
from typing import Dict, Any, Optional, Tuple

logger = logging.getLogger("OpenDataLens.StorageManager")

# Compute repository root (parent of 'core')
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Base storage directory (can be overridden via environment variable, e.g. on Render persistent disk mounts)
DEFAULT_STORAGE_DIR = os.path.join(_REPO_ROOT, "storage")
BASE_STORAGE_DIR = os.environ.get("OPENDATALENS_STORAGE_DIR", DEFAULT_STORAGE_DIR)

# Granular directory overrides for backward-compatibility
PROJECTS_DIR = os.environ.get(
    "OPENDATALENS_PROJECTS_DIR",
    os.path.join(BASE_STORAGE_DIR, "projects")
)
SHARES_DIR = os.environ.get(
    "OPENDATALENS_SHARES_DIR",
    os.path.join(BASE_STORAGE_DIR, "shares")
)
BACKUPS_DIR = os.environ.get(
    "OPENDATALENS_BACKUPS_DIR",
    os.path.join(BASE_STORAGE_DIR, "backups")
)

# Thresholds for storage health
LOW_DISK_SPACE_THRESHOLD_MB = 50.0   # Degraded warning threshold
CRITICAL_DISK_SPACE_THRESHOLD_MB = 5.0 # Critical threshold


class StorageManager:
    """
    Singleton manager providing thread-safe storage directory resolution,
    health inspection, atomic persistence, and filesystem error translation.
    """

    _instance: Optional["StorageManager"] = None

    def __new__(cls) -> "StorageManager":
        if cls._instance is None:
            cls._instance = super(StorageManager, cls).__new__(cls)
            cls._instance._init_storage()
        return cls._instance

    def _init_storage(self) -> None:
        self.ensure_storage_directories()

    @staticmethod
    def get_base_storage_dir() -> str:
        return os.environ.get("OPENDATALENS_STORAGE_DIR", BASE_STORAGE_DIR)

    @staticmethod
    def get_projects_dir() -> str:
        explicit = os.environ.get("OPENDATALENS_PROJECTS_DIR")
        if explicit:
            return explicit
        base_env = os.environ.get("OPENDATALENS_STORAGE_DIR")
        if base_env:
            return os.path.join(base_env, "projects")
        return PROJECTS_DIR

    @staticmethod
    def get_shares_dir() -> str:
        explicit = os.environ.get("OPENDATALENS_SHARES_DIR")
        if explicit:
            return explicit
        base_env = os.environ.get("OPENDATALENS_STORAGE_DIR")
        if base_env:
            return os.path.join(base_env, "shares")
        return SHARES_DIR

    @staticmethod
    def get_backups_dir() -> str:
        explicit = os.environ.get("OPENDATALENS_BACKUPS_DIR")
        if explicit:
            return explicit
        base_env = os.environ.get("OPENDATALENS_STORAGE_DIR")
        if base_env:
            return os.path.join(base_env, "backups")
        return BACKUPS_DIR

    @staticmethod
    def get_recovery_incidents_dir() -> str:
        explicit = os.environ.get("OPENDATALENS_RECOVERY_DIR")
        if explicit:
            return explicit
        base_env = os.environ.get("OPENDATALENS_STORAGE_DIR")
        if base_env:
            return os.path.join(base_env, "recovery_incidents")
        return os.path.join(BASE_STORAGE_DIR, "recovery_incidents")

    @staticmethod
    def get_free_disk_bytes(path: str) -> Optional[int]:
        """Returns available disk space in bytes or None if unavailable."""
        try:
            return shutil.disk_usage(path).free
        except Exception:
            return None

    @staticmethod
    def is_render_environment() -> bool:
        """Detects whether the service is executing inside a Render container runtime."""
        return bool(
            os.environ.get("RENDER", "").strip().lower() in ("true", "1", "yes")
            or os.environ.get("RENDER_SERVICE_ID", "").strip()
            or os.environ.get("RENDER_INSTANCE_ID", "").strip()
        )

    def has_separate_dir_overrides(self) -> bool:
        """
        Checks whether projects or shares directories reside outside the base storage root
        or on a different filesystem device (which precludes single-mount atomic swaps).
        """
        base_abs = os.path.abspath(self.get_base_storage_dir())
        dirs_to_check = [
            os.path.abspath(self.get_projects_dir()),
            os.path.abspath(self.get_shares_dir()),
        ]
        try:
            base_dev = os.stat(base_abs).st_dev if os.path.exists(base_abs) else None
        except Exception:
            base_dev = None

        for target in dirs_to_check:
            try:
                if os.path.commonpath([base_abs, target]) != base_abs:
                    return True
                if base_dev is not None and os.path.exists(target) and os.stat(target).st_dev != base_dev:
                    return True
            except ValueError:
                # Different Windows drive letters
                return True
            except Exception:
                return True
        return False

    def classify_storage_mount(self, base_dir: str, writable: bool) -> Dict[str, Any]:
        """
        Truthfully classifies storage durability.
        Never marks an unverified writable directory as a verified persistent volume
        merely because OPENDATALENS_STORAGE_DIR is set.
        """
        base_abs = os.path.abspath(base_dir)
        default_abs = os.path.abspath(DEFAULT_STORAGE_DIR)
        has_custom_path = (
            bool(os.environ.get("OPENDATALENS_STORAGE_DIR", "").strip())
            or base_abs != default_abs
        )
        is_render = self.is_render_environment()
        verified_flag = os.environ.get("OPENDATALENS_VERIFIED_PERSISTENT_STORAGE", "").strip().lower() in (
            "true",
            "1",
            "yes",
        )

        # Optional operator-placed persistence marker created during restart verification
        marker_path = os.path.join(base_abs, ".persistent_volume_verified")
        has_marker = os.path.exists(marker_path)

        if not has_custom_path:
            mount_type = "ephemeral_container"
            durability_verified = False
            if is_render:
                durability_note = (
                    "Running on Render ephemeral container disk (OPENDATALENS_STORAGE_DIR not configured). "
                    "Data will be lost on container restart or redeployment."
                )
            else:
                durability_note = (
                    "Using local container/workspace directory without persistent volume attestation. "
                    "Use backups for durable recovery."
                )
        elif writable and (verified_flag or has_marker):
            mount_type = "verified_persistent"
            durability_verified = True
            durability_note = (
                "Configured storage volume has passed operator restart durability verification."
            )
        else:
            mount_type = "configured_unverified"
            durability_verified = False
            durability_note = (
                "Custom storage path configured and writable, but cross-restart persistence has NOT been "
                "verified on this host. Do not assume survival across Render restarts until tested."
            )

        return {
            "mount_type": mount_type,
            "durability_verified": durability_verified,
            "durability_note": durability_note,
            "configured_custom_dir": has_custom_path,
            "is_render_runtime": is_render,
        }

    def ensure_storage_directories(self) -> None:
        """Ensures all essential storage subdirectories exist."""
        for path in [
            self.get_base_storage_dir(),
            self.get_projects_dir(),
            self.get_shares_dir(),
            self.get_backups_dir(),
            self.get_recovery_incidents_dir(),
        ]:
            try:
                os.makedirs(path, exist_ok=True)
            except Exception as e:
                logger.error(f"Failed to create storage directory {path}: {e}")

    def check_storage_health(self) -> Dict[str, Any]:
        """
        Inspects disk usage, tests read/write permissions, and counts active stored items.
        Returns a structured health report:
          - status: 'healthy' | 'degraded' | 'read_only' | 'full' | 'error'
          - free_mb, total_mb, used_mb, percent_used
          - projects_count, shares_count, backups_count
          - base_dir, writable
        """
        base_dir = self.get_base_storage_dir()
        self.ensure_storage_directories()

        # 1. Probe disk usage
        total_mb = 0.0
        used_mb = 0.0
        free_mb = 0.0
        percent_used = 0.0
        try:
            usage = shutil.disk_usage(base_dir)
            total_mb = round(usage.total / (1024 * 1024), 2)
            used_mb = round(usage.used / (1024 * 1024), 2)
            free_mb = round(usage.free / (1024 * 1024), 2)
            if usage.total > 0:
                percent_used = round((usage.used / usage.total) * 100.0, 1)
        except Exception as e:
            logger.warning(f"Unable to query disk usage for {base_dir}: {e}")

        # 2. Probe write permissions via a canary file
        writable = False
        write_error = None
        canary_path = os.path.join(base_dir, ".health_canary")
        try:
            with open(canary_path, "w", encoding="utf-8") as f:
                f.write("opendatalens_health_check\n")
            if os.path.exists(canary_path):
                writable = True
                os.remove(canary_path)
        except Exception as e:
            writable = False
            write_error = str(e)
            logger.error(f"Write probe failed on storage directory {base_dir}: {e}")
            if os.path.exists(canary_path):
                try:
                    os.remove(canary_path)
                except Exception:
                    pass

        # 3. Count stored assets safely
        projects_count = 0
        shares_count = 0
        backups_count = 0

        projects_dir = self.get_projects_dir()
        if os.path.exists(projects_dir):
            try:
                projects_count = len([f for f in os.listdir(projects_dir) if f.endswith(".odl") or f.endswith(".json")])
            except Exception:
                pass

        shares_dir = self.get_shares_dir()
        if os.path.exists(shares_dir):
            try:
                shares_count = len([f for f in os.listdir(shares_dir) if f.endswith(".json")])
            except Exception:
                pass

        backups_dir = self.get_backups_dir()
        if os.path.exists(backups_dir):
            try:
                backups_count = len([f for f in os.listdir(backups_dir) if f.endswith(".zip")])
            except Exception:
                pass

        # 4. Assess status
        if not writable:
            if write_error and ("No space left" in write_error or "28" in write_error):
                status = "full"
            else:
                status = "read_only"
        elif total_mb > 0 and free_mb <= CRITICAL_DISK_SPACE_THRESHOLD_MB:
            status = "full"
        elif total_mb > 0 and free_mb <= LOW_DISK_SPACE_THRESHOLD_MB:
            status = "degraded"
        else:
            status = "healthy"

        classification = self.classify_storage_mount(base_dir, writable)
        try:
            separate_overrides = self.has_separate_dir_overrides()
        except Exception:
            separate_overrides = False

        return {
            "status": status,
            "base_dir": base_dir,
            "writable": writable,
            "write_error": write_error,
            "disk": {
                "total_mb": total_mb,
                "used_mb": used_mb,
                "free_mb": free_mb,
                "percent_used": percent_used,
            },
            "counts": {
                "projects": projects_count,
                "shares": shares_count,
                "backups": backups_count,
            },
            "mount_type": classification["mount_type"],
            "durability_verified": classification["durability_verified"],
            "durability_note": classification["durability_note"],
            "configured_custom_dir": classification["configured_custom_dir"],
            "is_render_runtime": classification["is_render_runtime"],
            "separate_dir_overrides": separate_overrides,
        }

    @staticmethod
    def atomic_write(filepath: str, data: str | bytes, encoding: str = "utf-8") -> None:
        """
        Atomically writes file using temporary file in destination directory followed by os.replace.
        Guarantees that partially written files are never left behind if an interruption occurs.
        """
        directory = os.path.dirname(filepath)
        os.makedirs(directory, exist_ok=True)

        mode = "wb" if isinstance(data, bytes) else "w"
        temp_kwargs = {"dir": directory, "delete": False, "mode": mode}
        if isinstance(data, str):
            temp_kwargs["encoding"] = encoding

        temp_f = tempfile.NamedTemporaryFile(**temp_kwargs)
        temp_path = temp_f.name
        try:
            temp_f.write(data)
            temp_f.flush()
            os.fsync(temp_f.fileno())
            temp_f.close()
            os.replace(temp_path, filepath)
        except Exception as e:
            temp_f.close()
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except Exception:
                    pass
            raise e


# Global Singleton Instance
storage_manager = StorageManager()
