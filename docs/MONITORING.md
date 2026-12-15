# OpenDataLens — Operational Monitoring & Structured Audit Logging Guide

**Phase 7.4 Architecture Guide**  
**Component:** System Observability, Diagnostic Logging, and Administrative Audit Trails  
**Deployment Target:** Render 512 MB Free Tier Container + Vercel Edge Frontend  

---

## 1. Overview & Architecture Principles

OpenDataLens implements zero-external-dependency operational observability and structured audit logging designed specifically for lightweight container deployments.

### Core Architectural Principles
1. **Zero External Dependency:** Observability requires no external database (PostgreSQL, Redis) or paid SaaS telemetry vendors (Datadog, New Relic).
2. **Strict In-Memory Memory Bounds:** All buffers (latency, rolling throughput, audit events) are bounded ring buffers consuming $< 2.5\text{ MB}$ total RAM, well within Render's 512 MB free tier ceiling.
3. **Privacy-First & Zero Data Leakage:** Raw dataset contents, user passwords, API keys, administrative keys, and session HMAC tokens are strictly scrubbed before logging or audit storage.
4. **Fail-Safe Application Continuity:** Logging or audit tracking failures are isolated in exception guards; failures in observability never crash user workflows.
5. **CWE-117 Protection:** Plaintext log injection attacks are mitigated by sanitizing user-controlled input (neutralizing raw CR/LF characters).

---

## 2. Operational Metrics & Resource Telemetry

Operational monitoring is governed by the singleton `TelemetryCollector` in [`core/telemetry.py`](file:///C:/Users/deepa/.gemini/antigravity/scratch/OpenDataLens/core/telemetry.py).

### 2.1 Metrics Collected
| Metric | Source / Method | Range / Unit | Purpose |
|---|---|---|---|
| **Process RSS Memory** | Linux `/proc/self/status` VmRSS / Windows `psapi` | Megabytes (MB) | Prevents OOM kills; thresholds at 350 MB (Warning) and 450 MB (Critical). |
| **CPU Core Load** | `time.process_time()` / `time.time()` | 0.0% – 100.0% | Measures core CPU consumption over rolling intervals. |
| **Active ML Jobs** | Workload registry counter | Integer $\ge 0$ | Tracks active AutoML training or heavy compute pipelines. |
| **Active Guest Sessions** | `SessionStore.get_active_session_count()` | Integer $\ge 0$ | Tracks concurrent active guest sessions. |
| **Total API Requests** | Status code categorization counters | Integer $\ge 0$ | Cumulative request volume since server start. |
| **Status Distribution** | Incremented in middleware | `2xx`, `3xx`, `4xx`, `5xx` | High-level API health and response status breakdown. |
| **Error Rates** | Calculated from status counters | Percentages (0% – 100%) | Real-time `4xx_percent`, `5xx_percent`, and `total_percent`. |
| **Throughput (RPM)** | 60-second sliding timestamp window | Requests / Minute | Rolling real-time request velocity. |
| **Latency Percentiles** | 500-item circular ring buffer (`deque`) | Min, Avg, p50, p95, p99, Max (ms) | Accurate percentiles without unbounded array growth. |
| **Route-Level Telemetry** | Normalized path templates (`/{id}`) | Count, Avg ms, Max ms, Errors | Identifies slow or failing endpoints without cardinality explosion. |
| **Service Uptime** | `time.time() - start_time` | Seconds | Tracks container longevity and restart frequency. |
| **Last Health Check** | Recorded in `/api/health` | ISO 8601 UTC timestamp | Confirms liveness check status from external monitors. |
| **Storage Health** | `StorageManager.check_storage_health()` | Status, Free MB, Total MB, Mount Classification | Probes write canary, free disk space, and truthful mount durability (`ephemeral_container`, `configured_unverified`, or `verified_persistent`). |
| **Backup Inventory** | `BackupManager.get_backup_status()` | Total Backups, Signing Status, Last Modified | Tracks system DR archive availability and fail-closed `OPENDATALENS_SECRET_KEY` signing readiness. |

---

## 3. Structured Application Logging

Application logging is governed by [`backend/api/logging_config.py`](file:///C:/Users/deepa/.gemini/antigravity/scratch/OpenDataLens/backend/api/logging_config.py).

### 3.1 JSON Format Specification
In production (`ENVIRONMENT=production` or `LOG_FORMAT=json`), all log records are formatted as single-line JSON objects:

```json
{
  "timestamp": "2026-11-23T10:14:22.845120+00:00",
  "level": "INFO",
  "logger": "OpenDataLens",
  "environment": "production",
  "message": "POST /api/datasets/upload-file completed with 200 in 34.20ms",
  "event_name": "http_request_completed",
  "request_id": "8f3e2b1a-4c5d-6e7f-8a9b-0c1d2e3f4a5b",
  "method": "POST",
  "route": "/api/datasets/upload-file",
  "status_code": 200,
  "duration_ms": 34.2,
  "session_ref": "sess_9f8e...3210"
}
```

### 3.2 Secret Scrubbing & Log Injection Mitigation
- **Header & Token Scrubbing:** Regex patterns automatically scrub `Bearer <token>`, `X-Admin-Key: <key>`, `X-Share-Password`, and `X-Session-ID` credentials.
- **Dictionary Sanitization:** Recursive scrubbing redacts dictionary keys containing `password`, `secret`, `admin_key`, `token`, `authorization`, or `cookie`.
- **CWE-117 Neutralization:** Raw CR (`\r`) and LF (`\n`) characters in log messages are replaced with spaces to eliminate log forging.

---

## 4. Structured Audit Logging

Structured audit logging is managed by `AuditLogger` in [`core/audit_logger.py`](file:///C:/Users/deepa/.gemini/antigravity/scratch/OpenDataLens/core/audit_logger.py).

### 4.1 Audited Application Events
| Event Type | Actor Category | Trigger Description | Metadata Stored |
|---|---|---|---|
| `dataset_upload` | `guest_session` | User uploads a dataset file | Filename, rows, columns, byte size |
| `dataset_delete` | `guest_session` | User clears active workspace | Target session ID |
| `project_create` | `guest_session` | User saves project state | Project ID, project name |
| `project_delete` | `guest_session` | User deletes saved project | Target project ID |
| `report_generate` | `guest_session` | User exports PDF or HTML report | Format (`pdf` / `html`), file size |
| `share_create` | `guest_session` | User generates public share link | Token, has_password, expires_in_hours |
| `share_access` | `guest_session` | Public visitor views shared snapshot | Token |
| `share_revoke` | `guest_session` | Owner revokes shared report link | Token |
| `session_start` | `guest_session` | Guest session initialized or validated | Session ID (masked) |
| `session_purge` | `system` | Expired guest sessions pruned | Purged session count |
| `admin_auth_success` | `admin` | Admin successfully verifies secret key | Client IP (resolved securely) |
| `admin_auth_failed` | `admin` | Failed admin login attempt | Client IP, rejection reason |
| `admin_metrics_reset`| `admin` | Admin resets telemetry counters | Action details |
| `admin_audit_clear` | `admin` | Admin prunes audit log buffer | Action details |
| `admin_backup_create`| `admin` | Admin triggers system Disaster Recovery backup | Backup ID, filename, size, counts |
| `admin_backup_restore`| `admin` | Admin restores projects and shares from backup | Backup ID, restored counts, signature validity |

### 4.2 Audit Event Schema
Each audit record contains strictly:
- `event_id`: Unique UUID4 identifier.
- `timestamp`: UTC ISO 8601 string.
- `event_type`: Categorical event type string.
- `actor_category`: `"guest_session"`, `"admin"`, or `"system"`.
- `session_ref`: Truncated session reference (`sess_9f8e...3210`), never raw session token.
- `action`: Human-readable summary of the action.
- `target_resource`: Resource identifier (`dataset_id`, `project_id`, `token`).
- `outcome`: `"success"` or `"failure"`.
- `request_id`: Request correlation ID.
- `metadata`: Sanitized dictionary of safe operational metrics.

---

## 5. Administrative Controls & Security

All administrative telemetry and audit endpoints are protected under the `/api/admin` router:

1. **Authentication:** Requires `X-Admin-Key` header matching `OPENDATALENS_ADMIN_KEY` using constant-time comparison (`hmac.compare_digest`).
2. **Reverse Proxy Trust:** Peer IP resolution validates direct connection peers against `TRUSTED_PROXIES` (loopback by default, Render edge CIDRs when configured). For untrusted direct peers, forwarding headers are discarded to prevent IP spoofing.
3. **Brute-Force Rate Limiting:** 5 consecutive failed administrative access attempts from any client IP trigger an immediate 15-minute lockout (HTTP 429).
4. **Buffer Retention:** The in-memory audit log holds up to 300 records via FIFO eviction (`collections.deque(maxlen=300)`). Administrators can also manually prune the buffer via `POST /api/admin/audit-logs/clear`.

---

## 6. Administrative Dashboard Interface

The frontend Admin Center ([`frontend/src/app/admin/page.tsx`](file:///C:/Users/deepa/.gemini/antigravity/scratch/OpenDataLens/frontend/src/app/admin/page.tsx)) provides:
- **Telemetry Tab:** Real-time RSS memory gauge with healthy/warning/critical thresholds, CPU load, active ML workloads, active guest sessions, rolling throughput per minute, 4xx/5xx/total error rates, API latency percentiles, and slow route table.
- **Audit Logs Tab:** Filterable audit event viewer with live count summary (Total, Successes, Failures), filters for Event Type, Outcome, and Actor Category, pagination controls, and buffer pruning.
- **Disaster Recovery Tab:** Filesystem mount health overview (Status, Free/Total MB, Project/Share counts), signing & validation lifecycle status, incomplete-rollback recovery incident alerts with controlled admin cleanup, full system backup creation with preflight limit enforcement, streaming archive downloads, transactional restore with Merge/Replace modes, and client-side multi-workspace JSON export/restore.
