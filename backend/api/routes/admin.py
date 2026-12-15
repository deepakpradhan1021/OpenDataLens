"""
OpenDataLens — Admin Telemetry & Metrics Router
Phase 7.2: Protected Monitoring Endpoints with Constant-Time Auth & IP Rate Limiting
"""

import os
import ipaddress
import logging
from typing import Dict, Any, Optional, List
from fastapi import APIRouter, Request, HTTPException, status, Header, Query, UploadFile, File
from fastapi.responses import FileResponse
from core.telemetry import telemetry_collector
from core.audit_logger import audit_logger, AuditEventType
from core.storage_manager import storage_manager
from core.backup_manager import backup_manager, BackupConfigurationError, MAX_BACKUP_ARCHIVE_BYTES

logger = logging.getLogger("OpenDataLens.Admin")

router = APIRouter(prefix="/admin", tags=["Admin Telemetry"])

# Fail-closed default: ONLY loopback addresses are trusted by default.
# All other reverse proxy IP ranges (e.g. Render, Cloudflare, AWS ALB) must be explicitly
# declared via the TRUSTED_PROXIES environment variable.
DEFAULT_TRUSTED_PROXIES: List[ipaddress.IPv4Network | ipaddress.IPv6Network] = [
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
]


def _get_trusted_networks() -> List[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """
    Returns the list of trusted proxy networks.
    Always includes loopback (127.0.0.0/8, ::1/128).
    Parses comma-separated networks/IPs from TRUSTED_PROXIES env var.
    Invalid CIDR/IP strings are logged and discarded (fail-closed).
    """
    networks = list(DEFAULT_TRUSTED_PROXIES)
    extra = os.getenv("TRUSTED_PROXIES", "").strip()
    if extra:
        for item in extra.split(","):
            item = item.strip()
            if item:
                try:
                    # strict=False allows CIDRs like 192.168.1.1/24 without host-bit errors
                    networks.append(ipaddress.ip_network(item, strict=False))
                except ValueError:
                    logger.warning(
                        "Invalid network or IP in TRUSTED_PROXIES environment variable: '%s'. "
                        "Discarding entry (fail-closed).",
                        item,
                    )
    return networks


def is_trusted_peer(host: str) -> bool:
    """
    Checks whether the immediate direct connection peer is a trusted reverse proxy.
    Direct peers outside trusted networks are treated as untrusted clients.
    """
    if not host or not isinstance(host, str):
        return False

    # In non-production testing, treat "testclient" as trusted loopback unless in production
    if host == "testclient":
        if os.getenv("ENVIRONMENT", "").lower() == "production":
            return False
        return True

    try:
        ip = ipaddress.ip_address(host)
        trusted = _get_trusted_networks()
        return any(ip in net for net in trusted)
    except ValueError:
        return False


def get_client_ip(request: Request) -> str:
    """
    Resolves client IP securely against IP spoofing with strict reverse-proxy trust validation.

    Security invariants enforced:
    1. Direct peer socket (request.client.host) is inspected first.
    2. If direct peer is NOT in trusted proxy networks, request.client.host is returned directly.
       All client-supplied forwarding headers (X-Forwarded-For, CF-Connecting-IP) are IGNORED.
    3. If direct peer IS a trusted proxy:
       a. If X-Forwarded-For is provided:
          - Every IP in the header is strictly validated with ipaddress.ip_address().
          - If any IP token is malformed, traversal fails closed immediately to peer.
          - Traversed from right to left (downstream to upstream). The first valid IP that is
            NOT in the trusted proxy networks is identified as the real client.
          - If all IPs in the chain are in trusted networks, returns the leftmost valid IP.
       b. If X-Forwarded-For is absent, CF-Connecting-IP is inspected and strictly validated.
          If valid, CF-Connecting-IP is returned; otherwise falls back to peer.
    4. If peer cannot be established, returns '127.0.0.1' (fail-closed).
    """
    peer = request.client.host if (request.client and request.client.host) else "127.0.0.1"

    # Step 1: Check if immediate direct peer is a trusted reverse proxy
    if not is_trusted_peer(peer):
        return peer

    # Step 2: Peer is trusted. Check X-Forwarded-For
    forwarded = request.headers.get("x-forwarded-for")
    if not forwarded:
        # Check CF-Connecting-IP if behind Cloudflare and peer is trusted
        cf_ip = request.headers.get("cf-connecting-ip")
        if cf_ip:
            cf_ip = cf_ip.strip()
            try:
                ipaddress.ip_address(cf_ip)
                return cf_ip
            except ValueError:
                logger.warning("Malformed CF-Connecting-IP header: '%s'. Falling back to peer.", cf_ip)
                return peer
        return peer

    # Step 3: Parse and strictly validate every IP in X-Forwarded-For
    raw_tokens = [tok.strip() for tok in forwarded.split(",") if tok.strip()]
    if not raw_tokens:
        return peer

    trusted_nets = _get_trusted_networks()
    validated_ips: List[ipaddress.IPv4Address | ipaddress.IPv6Address] = []

    for tok in raw_tokens:
        try:
            validated_ips.append(ipaddress.ip_address(tok))
        except ValueError:
            logger.warning(
                "Malformed IP in X-Forwarded-For header: '%s'. Failing closed to peer '%s'.",
                tok,
                peer,
            )
            return peer

    # Step 4: Traverse right-to-left (most recent proxy first)
    for ip_obj in reversed(validated_ips):
        if not any(ip_obj in net for net in trusted_nets):
            return str(ip_obj)

    # All IPs in the chain were trusted proxies; return leftmost valid client IP
    return str(validated_ips[0])


def extract_admin_key(
    request: Request,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Optional[str]:
    """
    Extracts the admin key from either 'X-Admin-Key' or 'Authorization: Bearer <key>'.
    """
    if x_admin_key and x_admin_key.strip():
        return x_admin_key.strip()

    if authorization and authorization.strip():
        parts = authorization.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1].strip()
        elif len(parts) == 1:
            return parts[0].strip()

    return None


def verify_admin_access(request: Request, admin_key: Optional[str]) -> None:
    """
    Validates admin credentials using constant-time comparison and enforces rate limiting.
    Raises HTTPException (503, 429, or 401) on failure.
    """
    client_ip = get_client_ip(request)
    success, reason = telemetry_collector.verify_admin_key(admin_key, client_ip)

    if success:
        return

    # Record failed admin authentication event in audit log
    req_id = request.headers.get("x-request-id") or request.headers.get("X-Request-ID")
    audit_logger.record_event(
        event_type=AuditEventType.ADMIN_AUTH_FAILED,
        actor_category="admin",
        action=f"Failed admin authentication attempt from IP {client_ip} ({reason})",
        target_resource="/api/admin",
        outcome="failure",
        request_id=req_id,
        metadata={"client_ip": client_ip, "reason": reason},
    )

    if reason == "unconfigured":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin telemetry is disabled. OPENDATALENS_ADMIN_KEY is not configured on the server.",
        )

    if reason.startswith("locked:"):
        seconds = reason.split(":")[1]
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed admin authentication attempts. IP locked for {seconds} seconds.",
            headers={"Retry-After": str(seconds)},
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing admin key.",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.get("/verify")
def verify_admin_key_endpoint(
    request: Request,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Dict[str, Any]:
    """
    Quick status check for frontend key verification.
    """
    key = extract_admin_key(request, x_admin_key, authorization)
    verify_admin_access(request, key)
    req_id = request.headers.get("x-request-id") or request.headers.get("X-Request-ID")
    client_ip = get_client_ip(request)
    audit_logger.record_event(
        event_type=AuditEventType.ADMIN_AUTH_SUCCESS,
        actor_category="admin",
        action="Admin session authenticated successfully",
        target_resource="/api/admin/verify",
        outcome="success",
        request_id=req_id,
        metadata={"client_ip": client_ip},
    )
    return {"status": "authenticated", "message": "Admin authorization verified successfully."}


@router.get("/telemetry")
def get_admin_telemetry(
    request: Request,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Dict[str, Any]:
    """
    Returns complete, sanitized production telemetry snapshot.
    Guaranteed zero leakage of dataset contents, session tokens, or API credentials.
    """
    key = extract_admin_key(request, x_admin_key, authorization)
    verify_admin_access(request, key)

    snapshot = telemetry_collector.get_telemetry_snapshot()
    # Also attach audit summary to telemetry snapshot for quick admin dashboard overview
    snapshot["audit_summary"] = audit_logger.get_audit_summary()
    return snapshot


@router.post("/metrics/reset")
def reset_admin_metrics(
    request: Request,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Dict[str, Any]:
    """
    Resets latency ring buffer and throughput counters.
    """
    key = extract_admin_key(request, x_admin_key, authorization)
    verify_admin_access(request, key)

    telemetry_collector.reset_metrics()
    req_id = request.headers.get("x-request-id") or request.headers.get("X-Request-ID")
    audit_logger.record_event(
        event_type=AuditEventType.ADMIN_METRICS_RESET,
        actor_category="admin",
        action="Telemetry metrics and buffers reset by administrator",
        target_resource="/api/admin/metrics/reset",
        outcome="success",
        request_id=req_id,
    )
    return {"status": "reset", "message": "Telemetry metrics and buffers have been successfully reset."}


@router.get("/audit-logs")
def get_admin_audit_logs(
    request: Request,
    event_type: Optional[str] = Query(None, description="Filter by event type"),
    outcome: Optional[str] = Query(None, description="Filter by outcome: success or failure"),
    actor_category: Optional[str] = Query(None, description="Filter by actor: guest_session, admin, system"),
    limit: int = Query(50, ge=1, le=100, description="Page limit (1-100)"),
    offset: int = Query(0, ge=0, description="Page offset"),
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Dict[str, Any]:
    """
    Returns paginated, filterable audit event records.
    Requires valid admin credentials.
    """
    key = extract_admin_key(request, x_admin_key, authorization)
    verify_admin_access(request, key)

    events, total = audit_logger.get_events(
        event_type=event_type,
        outcome=outcome,
        actor_category=actor_category,
        limit=limit,
        offset=offset,
    )
    summary = audit_logger.get_audit_summary()

    return {
        "status": "ok",
        "events": events,
        "total": total,
        "limit": limit,
        "offset": offset,
        "summary": summary,
    }


@router.post("/audit-logs/clear")
def clear_admin_audit_logs(
    request: Request,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Dict[str, Any]:
    """
    Prunes the in-memory audit event buffer.
    Requires valid admin credentials.
    """
    key = extract_admin_key(request, x_admin_key, authorization)
    verify_admin_access(request, key)

    audit_logger.clear_events()
    return {"status": "cleared", "message": "Audit event buffer successfully pruned."}


# -------------------------------------------------------------------------
# Storage & Disaster Recovery Endpoints (Phase 7.5)
# -------------------------------------------------------------------------

@router.get("/storage/health")
def get_admin_storage_health(
    request: Request,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Dict[str, Any]:
    """
    Returns filesystem storage health report, mount status, and capacity metrics.
    Requires valid admin credentials.
    """
    key = extract_admin_key(request, x_admin_key, authorization)
    verify_admin_access(request, key)
    return storage_manager.check_storage_health()


@router.get("/backup/status")
def get_admin_backup_status(
    request: Request,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Dict[str, Any]:
    """
    Returns disaster recovery inventory, backup status, and storage metrics.
    Requires valid admin credentials.
    """
    key = extract_admin_key(request, x_admin_key, authorization)
    verify_admin_access(request, key)

    status_data = backup_manager.get_backup_status()
    status_data["storage_health"] = storage_manager.check_storage_health()
    return status_data


@router.post("/backup/create")
def create_admin_backup(
    request: Request,
    note: str = Query("", max_length=200, description="Optional administrative note or reason for backup"),
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Dict[str, Any]:
    """
    Generates a full system Disaster Recovery archive (.odlbkp.zip) containing projects, shares, audit trail, and telemetry.
    Requires valid admin credentials and configured OPENDATALENS_SECRET_KEY (32+ bytes).
    """
    key = extract_admin_key(request, x_admin_key, authorization)
    verify_admin_access(request, key)

    client_ip = get_client_ip(request)
    try:
        return backup_manager.create_system_backup(actor=f"admin_{client_ip}", note=note)
    except BackupConfigurationError:
        audit_logger.log_event(
            event_type=AuditEventType.ADMIN_BACKUP_CREATE,
            actor=f"admin_{client_ip}",
            outcome="failure",
            details={"reason": "signing_key_unconfigured"},
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Backup creation is disabled: OPENDATALENS_SECRET_KEY must be configured with at least 32 random bytes.",
        )


@router.get("/backup/download")
def download_admin_backup(
    request: Request,
    filename: Optional[str] = Query(None, max_length=200, description="Specific backup filename, or latest if omitted"),
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
):
    """
    Downloads Disaster Recovery archive (.odlbkp.zip).
    Requires valid admin credentials.
    """
    key = extract_admin_key(request, x_admin_key, authorization)
    verify_admin_access(request, key)

    backups_dir = storage_manager.get_backups_dir()
    if filename:
        # Strict single-filename & Zip-Slip defense on requested filename
        if "/" in filename or "\\" in filename or ".." in filename or "\x00" in filename:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid backup filename requested.",
            )
        try:
            safe_path = backup_manager.validate_safe_zip_entry(backups_dir, filename)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid backup filename requested.",
            )
        if not os.path.exists(safe_path) or not safe_path.endswith(".zip"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Requested backup file was not found.",
            )
        download_path = safe_path
        out_filename = os.path.basename(safe_path)
    else:
        latest = backup_manager.get_latest_backup_path()
        if not latest or not os.path.exists(latest):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No disaster recovery backups are currently available to download. Create a backup first."
            )
        download_path = latest
        out_filename = os.path.basename(latest)

    return FileResponse(
        path=download_path,
        media_type="application/zip",
        filename=out_filename,
    )


@router.post("/backup/restore")
async def restore_admin_backup(
    request: Request,
    file: UploadFile = File(...),
    preserve_existing: bool = Query(True, description="Whether to merge or replace existing projects"),
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Dict[str, Any]:
    """
    Transactionally restores system projects, shares, audit logs, and telemetry from an uploaded backup archive.
    Performs streaming upload size caps, HMAC verification, Zip-Slip validation, and rollback protection.
    Requires valid admin credentials.
    """
    key = extract_admin_key(request, x_admin_key, authorization)
    verify_admin_access(request, key)

    client_ip = get_client_ip(request)
    req_id = request.headers.get("x-request-id") or request.headers.get("X-Request-ID")

    try:
        # Bounded streaming upload read to protect Render 512 MB RAM budget
        chunks: List[bytes] = []
        total_read = 0
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > MAX_BACKUP_ARCHIVE_BYTES:
                raise HTTPException(
                    status_code=getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413),
                    detail=f"Uploaded backup archive exceeds maximum allowed size of {MAX_BACKUP_ARCHIVE_BYTES // (1024*1024)} MB.",
                )
            chunks.append(chunk)

        content = b"".join(chunks)
        if not content:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded backup file is empty."
            )

        result = backup_manager.restore_system_backup(
            archive_bytes=content,
            actor=f"admin_{client_ip}",
            preserve_existing=preserve_existing,
        )
        return result
    except HTTPException:
        raise
    except BackupConfigurationError:
        audit_logger.record_event(
            event_type=AuditEventType.ADMIN_BACKUP_RESTORE,
            actor_category="admin",
            action="Backup restoration blocked: signing key not configured",
            target_resource="/api/admin/backup/restore",
            outcome="failure",
            request_id=req_id,
            metadata={"reason": "signing_key_unconfigured"},
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Backup restoration is disabled: OPENDATALENS_SECRET_KEY must be configured with at least 32 random bytes.",
        )
    except ValueError as ve:
        audit_logger.record_event(
            event_type=AuditEventType.ADMIN_BACKUP_RESTORE,
            actor_category="admin",
            action="Backup restoration rejected during security validation",
            target_resource="/api/admin/backup/restore",
            outcome="failure",
            request_id=req_id,
            metadata={"reason": "validation_rejected"},
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(ve),
        )
    except Exception as e:
        logger.error(f"Backup restoration failed unexpectedly: {e}")
        audit_logger.record_event(
            event_type=AuditEventType.ADMIN_BACKUP_RESTORE,
            actor_category="admin",
            action="Backup restoration failed and rolled back",
            target_resource="/api/admin/backup/restore",
            outcome="failure",
            request_id=req_id,
            metadata={"reason": "internal_rollback"},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Backup restoration failed safely. Any partial changes were rolled back.",
        )

