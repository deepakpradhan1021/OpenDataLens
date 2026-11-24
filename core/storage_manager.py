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
        return os.environ.get("OPENDATALENS_PROJECTS_DIR", PROJECTS_DIR)

    @staticmethod
    def get_shares_dir() -> str:
        return os.environ.get("OPENDATALENS_SHARES_DIR", SHARES_DIR)

    @staticmethod
    def get_backups_dir() -> str:
        return os.environ.get("OPENDATALENS_BACKUPS_DIR", BACKUPS_DIR)

    def ensure_storage_directories(self) -> None:
        """Ensures all essential storage subdirectories exist."""
        for path in [
            self.get_base_storage_dir(),
            self.get_projects_dir(),
            self.get_shares_dir(),
            self.get_backups_dir(),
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
        elif free_mb <= CRITICAL_DISK_SPACE_THRESHOLD_MB and free_mb > 0:
            status = "full"
        elif free_mb <= LOW_DISK_SPACE_THRESHOLD_MB and free_mb > 0:
            status = "degraded"
        else:
            status = "healthy"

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
            "mount_type": "ephemeral_container" if "render" in os.environ.get("RENDER_SERVICE_ID", "").lower() or not os.environ.get("OPENDATALENS_STORAGE_DIR") else "persistent_volume"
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
