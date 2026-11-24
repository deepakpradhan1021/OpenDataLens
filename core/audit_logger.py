"""
OpenDataLens — Production Audit Logging Engine
Phase 7.4: Secure, Bounded In-Memory Audit Trails for Sensitive Operational & Administrative Events
Designed for Render 512 MB Container Free Tier with Zero External DB Overhead
"""

import os
import uuid
import logging
import threading
from typing import Dict, List, Optional, Any, Tuple
from collections import deque
from datetime import datetime, timezone
from backend.api.logging_config import mask_session_id, sanitize_dict_fields

logger = logging.getLogger("OpenDataLens.Audit")

AUDIT_BUFFER_MAX_SIZE = int(os.getenv("AUDIT_BUFFER_MAX_SIZE", "300"))


class AuditEventType:
    # Dataset Events
    DATASET_UPLOAD = "dataset_upload"
    DATASET_DELETE = "dataset_delete"

    # Project Events
    PROJECT_CREATE = "project_create"
    PROJECT_DELETE = "project_delete"

    # Report Events
    REPORT_GENERATE = "report_generate"

    # Share Events
    SHARE_CREATE = "share_create"
    SHARE_ACCESS = "share_access"
    SHARE_REVOKE = "share_revoke"

    # Session Events
    SESSION_START = "session_start"
    SESSION_PURGE = "session_purge"

    # Administrative Events
    ADMIN_AUTH_SUCCESS = "admin_auth_success"
    ADMIN_AUTH_FAILED = "admin_auth_failed"
    ADMIN_METRICS_RESET = "admin_metrics_reset"
    ADMIN_AUDIT_CLEAR = "admin_audit_clear"
    ADMIN_BACKUP_CREATE = "admin_backup_create"
    ADMIN_BACKUP_RESTORE = "admin_backup_restore"


class AuditLogger:
    """
    In-memory, bounded, thread-safe audit logging engine.
    Maintains an auditable log of security and operational events with strict privacy guarantees.
    Zero raw dataset content or credentials are ever stored.
    """

    _instance: Optional["AuditLogger"] = None
    _lock = threading.Lock()

    def __new__(cls) -> "AuditLogger":
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(AuditLogger, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return

        self._buffer: deque = deque(maxlen=AUDIT_BUFFER_MAX_SIZE)
        self._initialized = True
        logger.info(f"AuditLogger initialized with max buffer size: {AUDIT_BUFFER_MAX_SIZE}")

    def record_event(
        self,
        event_type: str,
        actor_category: str,
        action: str,
        target_resource: Optional[str] = None,
        outcome: str = "success",
        session_id: Optional[str] = None,
        request_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Records an auditable application event with automated sanitization.
        Fails safely (never raises an unhandled exception to the caller).
        """
        try:
            now_iso = datetime.now(timezone.utc).isoformat()
            event_id = str(uuid.uuid4())

            # Mask session identifier to prevent token leakage
            masked_session = mask_session_id(session_id) if session_id else None

            # Sanitize metadata dictionary (removes keys matching passwords, secrets, tokens)
            clean_metadata = sanitize_dict_fields(metadata) if metadata else {}

            event_record = {
                "event_id": event_id,
                "timestamp": now_iso,
                "event_type": str(event_type),
                "actor_category": str(actor_category),  # "guest_session", "admin", "system"
                "session_ref": masked_session,
                "action": str(action),
                "target_resource": str(target_resource) if target_resource else None,
                "outcome": "success" if outcome.lower() == "success" else "failure",
                "request_id": str(request_id) if request_id else None,
                "metadata": clean_metadata,
            }

            with self._lock:
                self._buffer.append(event_record)

            return event_record
        except Exception as exc:
            # Audit logging must NEVER fail-crash normal business logic
            logger.warning(f"Failed to record audit event '{event_type}': {exc}")
            return None

    def log_event(
        self,
        event_type: str,
        actor: str = "admin",
        details: Optional[Dict[str, Any]] = None,
        outcome: str = "success",
        **kwargs
    ) -> Optional[Dict[str, Any]]:
        """Convenience alias for record_event."""
        return self.record_event(
            event_type=event_type,
            actor_category="admin" if "admin" in str(actor).lower() else "system",
            action=f"Event {event_type} triggered by {actor}",
            target_resource=kwargs.get("target_resource", "/api/admin"),
            outcome=outcome,
            metadata=details or {},
        )

    def get_events(
        self,
        event_type: Optional[str] = None,
        outcome: Optional[str] = None,
        actor_category: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """
        Queries and filters audit events with pagination support.
        Returns (records_list, total_matched_count).
        """
        with self._lock:
            # Snapshot buffer in reverse chronological order (newest first)
            events_snapshot = list(reversed(self._buffer))

        # Apply filtering
        filtered = events_snapshot
        if event_type and event_type.strip():
            target_type = event_type.strip().lower()
            filtered = [e for e in filtered if e["event_type"].lower() == target_type]

        if outcome and outcome.strip():
            target_outcome = outcome.strip().lower()
            filtered = [e for e in filtered if e["outcome"].lower() == target_outcome]

        if actor_category and actor_category.strip():
            target_actor = actor_category.strip().lower()
            filtered = [e for e in filtered if e["actor_category"].lower() == target_actor]

        total_count = len(filtered)
        paginated = filtered[offset : offset + max(1, min(100, limit))]

        return paginated, total_count

    def clear_events(self) -> None:
        """
        Prunes all existing audit events and logs a clearing event.
        """
        with self._lock:
            self._buffer.clear()

        # Record the clear action itself as the first post-clear event
        self.record_event(
            event_type=AuditEventType.ADMIN_AUDIT_CLEAR,
            actor_category="admin",
            action="Audit logs buffer cleared by administrator",
            outcome="success",
        )
        logger.info("Audit log buffer cleared by administrator.")

    def get_audit_summary(self) -> Dict[str, Any]:
        """
        Computes summary statistics for quick administrative inspection.
        """
        with self._lock:
            events_snapshot = list(self._buffer)

        total = len(events_snapshot)
        successes = sum(1 for e in events_snapshot if e["outcome"] == "success")
        failures = sum(1 for e in events_snapshot if e["outcome"] == "failure")

        type_counts: Dict[str, int] = {}
        for e in events_snapshot:
            t = e["event_type"]
            type_counts[t] = type_counts.get(t, 0) + 1

        return {
            "total_events": total,
            "success_count": successes,
            "failure_count": failures,
            "by_type": type_counts,
            "buffer_max_size": AUDIT_BUFFER_MAX_SIZE,
        }


# Global Singleton Instance
audit_logger = AuditLogger()
