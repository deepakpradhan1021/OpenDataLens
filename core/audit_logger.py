"""
OpenDataLens — Production Audit Logging Engine
Phase 7.4: Secure, Bounded In-Memory Audit Trails for Sensitive Operational & Administrative Events
Designed for Render 512 MB Container Free Tier with Zero External DB Overhead
"""

import os
import copy
import uuid
import logging
import threading
from typing import Dict, List, Optional, Any, Tuple
from collections import deque
from datetime import datetime, timezone
from backend.api.logging_config import mask_session_id, sanitize_dict_fields, sanitize_message_text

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

    def export_events(self) -> List[Dict[str, Any]]:
        """
        Exports all retained audit events in chronological order (oldest first)
        using a deep copy for safe backup serialization.
        """
        with self._lock:
            return copy.deepcopy(list(self._buffer))

    def snapshot_state(self) -> List[Dict[str, Any]]:
        """Captures an exact rollback snapshot of the current audit buffer."""
        with self._lock:
            return copy.deepcopy(list(self._buffer))

    def restore_state(self, snapshot: List[Dict[str, Any]]) -> None:
        """Restores the audit buffer from an earlier rollback snapshot."""
        with self._lock:
            self._buffer = deque(copy.deepcopy(snapshot), maxlen=AUDIT_BUFFER_MAX_SIZE)

    @staticmethod
    def _parse_utc_timestamp(ts_str: str) -> datetime:
        """Parses an ISO-8601 timestamp and normalizes it to UTC."""
        cleaned = ts_str.strip()
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    @classmethod
    def validate_audit_records(cls, records: Any) -> Tuple[bool, str, List[Dict[str, Any]]]:
        """
        Validates an imported list of audit records for structural integrity,
        valid UTC timestamps, outcome values, and privacy/log-injection safety.
        """
        if not isinstance(records, list):
            return False, "Audit trail must be a JSON array of event records.", []

        if len(records) > 5000:
            return False, "Audit trail exceeds maximum allowed record count (5000).", []

        validated: List[Dict[str, Any]] = []
        seen_ids = set()
        for idx, rec in enumerate(records):
            if not isinstance(rec, dict):
                return False, f"Audit record at index {idx} is not a JSON object.", []

            event_id = rec.get("event_id")
            timestamp = rec.get("timestamp")
            event_type = rec.get("event_type")
            actor_category = rec.get("actor_category")
            action = rec.get("action")
            outcome = rec.get("outcome")

            if not isinstance(event_id, str) or not event_id.strip():
                return False, f"Audit record at index {idx} is missing valid 'event_id'.", []
            if not isinstance(timestamp, str) or not timestamp.strip():
                return False, f"Audit record at index {idx} is missing valid 'timestamp'.", []
            try:
                cls._parse_utc_timestamp(timestamp)
            except Exception:
                return False, f"Audit record at index {idx} has invalid ISO-8601 'timestamp'.", []

            if not isinstance(event_type, str) or not event_type.strip():
                return False, f"Audit record at index {idx} is missing valid 'event_type'.", []
            if not isinstance(actor_category, str) or not actor_category.strip():
                return False, f"Audit record at index {idx} is missing valid 'actor_category'.", []
            if not isinstance(action, str) or not action.strip():
                return False, f"Audit record at index {idx} is missing valid 'action'.", []
            if not isinstance(outcome, str) or outcome.lower() not in ("success", "failure"):
                return False, f"Audit record at index {idx} has invalid 'outcome' (must be success or failure).", []

            eid = event_id.strip()
            if eid in seen_ids:
                continue
            seen_ids.add(eid)

            session_ref = rec.get("session_ref")
            if session_ref is not None:
                session_ref = mask_session_id(str(session_ref)) if len(str(session_ref)) > 14 and "..." not in str(session_ref) else sanitize_message_text(str(session_ref))

            metadata = rec.get("metadata")
            clean_meta = sanitize_dict_fields(metadata) if isinstance(metadata, dict) else {}

            validated.append({
                "event_id": eid,
                "timestamp": timestamp.strip(),
                "event_type": sanitize_message_text(event_type.strip()),
                "actor_category": sanitize_message_text(actor_category.strip()),
                "session_ref": session_ref,
                "action": sanitize_message_text(action.strip()),
                "target_resource": sanitize_message_text(str(rec["target_resource"])) if rec.get("target_resource") is not None else None,
                "outcome": outcome.lower(),
                "request_id": sanitize_message_text(str(rec["request_id"])) if rec.get("request_id") is not None else None,
                "metadata": clean_meta,
            })

        return True, "ok", validated

    def restore_events(self, records: Any, preserve_existing: bool = True) -> Dict[str, int]:
        """
        Validates and restores audit records into the bounded buffer,
        preserving chronological ordering and deduplicating by event_id.
        """
        ok, err, validated_records = self.validate_audit_records(records)
        if not ok:
            raise ValueError(f"Invalid audit trail in backup: {err}")

        with self._lock:
            if preserve_existing:
                combined_by_id: Dict[str, Tuple[int, Dict[str, Any]]] = {}
                seq = 0
                for existing in self._buffer:
                    eid = existing.get("event_id")
                    if eid and eid not in combined_by_id:
                        combined_by_id[eid] = (seq, copy.deepcopy(existing))
                        seq += 1
                dedup_skipped = 0
                applied = 0
                for incoming in validated_records:
                    eid = incoming["event_id"]
                    if eid in combined_by_id:
                        dedup_skipped += 1
                    else:
                        combined_by_id[eid] = (seq, incoming)
                        seq += 1
                        applied += 1
                merged_items = list(combined_by_id.values())
            else:
                merged_items = [(idx, rec) for idx, rec in enumerate(validated_records)]
                applied = len(validated_records)
                dedup_skipped = 0

            # Sort chronologically by UTC timestamp, then original insertion sequence on ties
            merged_items.sort(key=lambda item: (self._parse_utc_timestamp(item[1]["timestamp"]), item[0]))
            sorted_records = [item[1] for item in merged_items][-AUDIT_BUFFER_MAX_SIZE:]
            self._buffer = deque(sorted_records, maxlen=AUDIT_BUFFER_MAX_SIZE)

            return {
                "restored_count": applied if preserve_existing else len(sorted_records),
                "deduplicated_skipped": dedup_skipped,
                "total_in_buffer": len(self._buffer),
            }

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
