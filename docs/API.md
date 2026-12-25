# OpenDataLens — REST API Reference Manual

The OpenDataLens backend exposes a modular, hardened REST API built with FastAPI. All endpoints communicate over HTTP/HTTPS with JSON payloads (or `multipart/form-data` for file ingestion).

---

## 1. Global Conventions & Authentication Architecture

### Base URLs
- **Production API:** `https://opendatalens.onrender.com/api`
- **Local Development:** `http://localhost:8000/api`
- **Interactive Swagger Documentation:** `http://localhost:8000/docs`
- **ReDoc Technical Specification:** `http://localhost:8000/redoc`

### Authentication Scheme Matrix

OpenDataLens employs defense-in-depth authorization tailored to specific router scopes rather than applying a single uniform header across all routes:

| Router Scope | Endpoints | Authentication Header | Description |
| :--- | :--- | :--- | :--- |
| **Public / Diagnostic** | `/api/health`, `/api/sessions/init`, `/docs`, `/redoc` | *None* | Open health checks, Swagger docs, and initial guest session token minting. |
| **Administrative** | `/api/admin/*` | `X-Admin-Key` | Constant-time HMAC comparison with `OPENDATALENS_ADMIN_KEY`. Five-failure lockout with 15-minute cool-down. |
| **Public / Password Share** | `/api/share/{token}` | `X-Share-Password` *(Optional)* | Read-only public shared dashboard views; requires password only if creator enabled Argon2id protection. |
| **Workspace Isolation** | `/api/datasets/*`, `/api/quality/*`, `/api/ml/*`, `/api/evaluation/*`, `/api/drift/*`, `/api/reports/*`, `/api/copilot/*`, `/api/projects/*`, `/api/sessions/validate` | `X-Session-ID` | Cryptographically signed HMAC-SHA256 session token (`<uuid>.<signature>`) or valid UUIDv4. |

### Header Formats

```http
# Workspace Session Token
X-Session-ID: <HMAC-SHA256 Signed Session Token or UUIDv4>

# Administrative Key
X-Admin-Key: <Secret Administrative Key>

# Shared Report Password (if protected)
X-Share-Password: <Optional Plaintext Password>
```

---

## 2. Health Router (`/api/health`)

### `GET /api/health`
Returns live operational health, container memory usage, uptime, request throughput, storage volume health, and backup status.
- **Access:** Public (Unauthenticated)
- **Response Headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `X-XSS-Protection: 1; mode=block`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`
- **Response `200 OK`:**
```json
{
  "status": "ok",
  "version": "1.0.0",
  "platform": "OpenDataLens SaaS",
  "timestamp": "2026-11-24T10:00:00Z",
  "uptime_seconds": 3600.5,
  "active_sessions": 4,
  "memory_rss_mb": 142.3,
  "memory_status": "healthy",
  "requests_total": 850,
  "active_jobs": 0,
  "storage_status": "healthy",
  "storage_free_mb": 8192.0,
  "total_backups": 2
}
```

---

## 3. Administrative Router (`/api/admin`)

Requires `X-Admin-Key` header (or `Authorization: Bearer <key>`) and valid reverse-proxy peer verification (`TRUSTED_PROXIES` enforcement with fail-closed right-to-left traversal).

### `GET /api/admin/verify`
Validates administrative credentials using constant-time HMAC comparison and records an audit event.
- **Headers:** `X-Admin-Key: <key>`
- **Response `200 OK`:** `{"status": "authenticated", "message": "Admin authorization verified successfully."}`
- **Response `401 Unauthorized`:** `{"error": "Unauthorized", "detail": "Invalid or missing admin key."}`
- **Response `429 Too Many Requests`:** `{"error": "TooManyRequests", "detail": "Too many failed admin authentication attempts. IP locked for 900 seconds."}`
- **Response `503 Service Unavailable`:** `{"error": "ServiceUnavailable", "detail": "Admin telemetry is disabled. OPENDATALENS_ADMIN_KEY is not configured on the server."}`

### `GET /api/admin/telemetry`
Returns complete, sanitized production telemetry snapshot including process RSS memory, CPU core load, latency percentiles, throughput, error rates, and audit summary.
- **Headers:** `X-Admin-Key: <key>`
- **Response `200 OK`:**
```json
{
  "timestamp": "2026-11-23T10:00:00.000000+00:00",
  "uptime_seconds": 3600,
  "system": {
    "memory_rss_mb": 223.11,
    "memory_status": "healthy",
    "memory_warning_threshold_mb": 350.0,
    "memory_critical_threshold_mb": 450.0,
    "cpu_percent": 3.5,
    "platform": "linux",
    "active_jobs": 0,
    "active_sessions": 2,
    "last_health_check": "2026-11-23T09:59:45.123456+00:00"
  },
  "requests": {
    "total": 1420,
    "status_distribution": {
      "2xx": 1380,
      "3xx": 10,
      "4xx": 25,
      "5xx": 5
    },
    "throughput_per_minute": 23.67,
    "rolling_requests_per_minute": 28,
    "error_rates": {
      "4xx_percent": 1.76,
      "5xx_percent": 0.35,
      "total_percent": 2.11
    }
  },
  "latency": {
    "count": 500,
    "min_ms": 1.2,
    "avg_ms": 14.8,
    "p50_ms": 11.5,
    "p95_ms": 32.0,
    "p99_ms": 68.5,
    "max_ms": 115.0
  },
  "slow_endpoints": [
    {
      "route": "/api/datasets/upload-file",
      "count": 45,
      "avg_latency_ms": 42.1,
      "max_latency_ms": 115.0,
      "errors": 2
    }
  ],
  "events": {
    "api_failures": 5,
    "upload_failures": 2
  },
  "limits": {
    "max_upload_size_mb": 25,
    "session_ttl_hours": 24,
    "render_ram_limit_mb": 512
  },
  "audit_summary": {
    "total_events": 48,
    "success_count": 45,
    "failure_count": 3,
    "by_type": {
      "dataset_upload": 12,
      "session_start": 28,
      "admin_auth_failed": 3,
      "report_generate": 5
    },
    "buffer_max_size": 300
  }
}
```

### `POST /api/admin/metrics/reset`
Resets the latency circular buffer, status counters, and route-level metrics.
- **Headers:** `X-Admin-Key: <key>`
- **Response `200 OK`:** `{"status": "reset", "message": "Telemetry metrics and buffers have been successfully reset."}`

### `GET /api/admin/audit-logs`
Returns filterable, paginated audit records from the bounded in-memory audit store.
- **Headers:** `X-Admin-Key: <key>`
- **Query Parameters:**
  - `event_type` *(optional)*: Filter by event type (e.g. `dataset_upload`, `admin_auth_failed`, `report_generate`).
  - `outcome` *(optional)*: Filter by outcome (`success` or `failure`).
  - `actor_category` *(optional)*: Filter by actor (`guest_session`, `admin`, `system`).
  - `limit` *(optional, default 50, max 100)*: Maximum records per page.
  - `offset` *(optional, default 0)*: Zero-based record offset.
- **Response `200 OK`:**
```json
{
  "status": "ok",
  "events": [
    {
      "event_id": "c1f7a4e2-6b93-4a11-8e55-3d9a1f72e8bc",
      "timestamp": "2026-11-23T09:55:00.123456+00:00",
      "event_type": "dataset_upload",
      "actor_category": "guest_session",
      "session_ref": "sess_9f8e...3210",
      "action": "Uploaded dataset 'sales_q4.csv'",
      "target_resource": "sales_q4.csv",
      "outcome": "success",
      "request_id": "req-9876-abcd",
      "metadata": {
        "filename": "sales_q4.csv",
        "rows": 1250,
        "cols": 14,
        "size_bytes": 148200
      }
    }
  ],
  "total": 48,
  "limit": 50,
  "offset": 0,
  "summary": {
    "total_events": 48,
    "success_count": 45,
    "failure_count": 3,
    "buffer_max_size": 300
  }
}
```

### `POST /api/admin/audit-logs/clear`
Prunes the in-memory audit log buffer and logs an `admin_audit_clear` event as the initial post-clear entry.
- **Headers:** `X-Admin-Key: <key>`
- **Response `200 OK`:** `{"status": "cleared", "message": "Audit event buffer successfully pruned."}`

### `GET /api/admin/storage/health`
Returns storage directory health, write canary test results, capacity metrics, stored file counts, and truthful mount durability classification (with internal host paths masked).
- **Headers:** `X-Admin-Key: <key>`
- **Response `200 OK`:**
```json
{
  "status": "healthy",
  "base_dir": "custom_storage_mount",
  "writable": true,
  "disk": {
    "total_mb": 10240.0,
    "used_mb": 2048.0,
    "free_mb": 8192.0,
    "percent_used": 20.0
  },
  "counts": {
    "projects": 4,
    "shares": 2,
    "backups": 1
  },
  "mount_type": "configured_unverified",
  "durability_verified": false,
  "durability_note": "Custom storage path configured and writable, but cross-restart persistence has NOT been verified on this host.",
  "configured_custom_dir": true,
  "is_render_runtime": false,
  "separate_dir_overrides": false
}
```

### `GET /api/admin/backup/status`
Returns disaster recovery archive inventory, fail-closed HMAC signing configuration status, validation/failure lifecycle telemetry, unresolved recovery incidents, retention policy limits, and storage health.
- **Headers:** `X-Admin-Key: <key>`
- **Response `200 OK`:**
```json
{
  "total_backups": 1,
  "last_backup": {
    "filename": "opendatalens_backup_20261124_093000_a1b2c3d4.odlbkp.zip",
    "size_bytes": 524288,
    "size_mb": 0.5,
    "modified_at": "2026-11-24T09:30:00Z"
  },
  "available_backups": [ ... ],
  "signing_configured": true,
  "signing_status": "configured",
  "backup_enabled": true,
  "canonical_secret_env": "OPENDATALENS_SECRET_KEY",
  "last_successful_backup": { ... },
  "last_backup_validation": { "status": "passed", "timestamp": "..." },
  "last_backup_failure": null,
  "latest_restoration": { "recovery_status": "restore_succeeded", "recovery_required": false },
  "unresolved_recovery_incidents": [],
  "recovery_required": false,
  "retention_policy": { "max_retained_backups": 5, "protects_latest_valid": true },
  "scheduled_backups_enabled": false,
  "schedule_mode": "manual_on_demand",
  "session_security": {
    "session_secret_configured": true,
    "session_secret_strong": true,
    "ephemeral_fallback": false,
    "key_separation_ok": true,
    "strict_mode": true,
    "status": "configured"
  },
  "storage_health": { ... }
}
```

### `POST /api/admin/backup/create`
Generates a full system Disaster Recovery archive (`.odlbkp.zip`) using preflight safety checks, streaming disk compression, and full self-validation prior to promotion. Fails closed with HTTP `503` if `OPENDATALENS_SECRET_KEY` is missing or weak (< 32 random bytes).
- **Headers:** `X-Admin-Key: <key>`
- **Query Parameters:** `note` *(optional, max 200 chars)*: Administrative reason or label.
- **Response `200 OK`:**
```json
{
  "status": "success",
  "backup_id": "e4f5g6h7-1111-2222-3333-444455556666",
  "filename": "opendatalens_backup_20261124_093500_e4f5g6h7.odlbkp.zip",
  "size_bytes": 614400,
  "size_mb": 0.59,
  "created_at": "2026-11-24T09:35:00Z",
  "validated": true,
  "counts": {
    "projects": 4,
    "shares": 2,
    "audit_events": 10,
    "total_files": 8
  }
}
```
- **Response `400 Bad Request` / `413 Content Too Large`:** Archive creation preflight or compressed limit violated (existing valid backups remain untouched).
- **Response `503 Service Unavailable`:** Signing key missing or insufficient (`OPENDATALENS_SECRET_KEY`).

### `GET /api/admin/backup/download`
Streams the latest Disaster Recovery bundle (or a specific `filename`) as a `.zip` archive in 64 KB chunks while protecting it from concurrent retention pruning. Rejects path traversal tokens with HTTP `400 Bad Request`.
- **Headers:** `X-Admin-Key: <key>`
- **Query Parameters:** `filename` *(optional, max 200 chars)*: Specific backup filename to download.
- **Response `200 OK`:** Binary stream (`Content-Type: application/zip`, `Content-Disposition: attachment; filename=...`).
- **Response `400 Bad Request`:** Invalid or unsafe filename requested.

### `POST /api/admin/backup/restore`
Transactionally restores system projects, datasets, shares, audit logs, and operational telemetry from an uploaded Disaster Recovery archive. Streams upload directly to disk, runs restoration off the asyncio event loop, enforces fail-closed HMAC/checksum/Zip-Slip checks, and returns explicit recovery outcomes.
- **Headers:** `X-Admin-Key: <key>`
- **Form Data:** `file`: `.odlbkp.zip` / `.zip` archive.
- **Query Parameters:** `preserve_existing`: Boolean (default `true`) whether to merge (`true`) or cleanly replace (`false`) existing server state.
- **Response `200 OK`:**
```json
{
  "status": "restored",
  "recovery_status": "restore_succeeded",
  "rollback_status": "not_needed",
  "recovery_required": false,
  "backup_id": "e4f5g6h7-1111-2222-3333-444455556666",
  "created_at": "2026-11-24T09:35:00Z",
  "preserve_existing": true,
  "projects_restored": 4,
  "project_datasets_restored": 3,
  "shares_restored": 2,
  "audit_events_restored": 10,
  "telemetry_restored": true,
  "signature_valid": true,
  "rollback_protected": true,
  "atomicity_scope": "two_phase_rollback"
}
```
- **Response `400 Bad Request`:** Invalid ZIP, forged/untrusted HMAC signature, checksum mismatch, unexpected file, or schema validation failure.
- **Response `413 Content Too Large`:** Archive exceeds 50 MB limit.
- **Response `500 Internal Server Error`:** Commit failed; payload reports explicit `recovery_status` (`"restore_failed_rollback_succeeded"` or `"restore_failed_rollback_incomplete"`), `recovery_required` boolean, `incident_id`, and `next_action`.
- **Response `503 Service Unavailable`:** Signing key missing or insufficient (`OPENDATALENS_SECRET_KEY`).

### `POST /api/admin/backup/recovery-incidents/{incident_id}/resolve`
Controlled administrator endpoint to mark an incomplete-rollback recovery incident resolved and optionally clean up preserved snapshot files.
- **Headers:** `X-Admin-Key: <key>`
- **Query Parameters:** `cleanup_snapshot`: Boolean (default `true`).
- **Response `200 OK`:** `{"status": "resolved", "incident_id": "inc_...", "resolved_at": "...", "snapshot_deleted": true}`

---

## 4. Sessions Router (`/api/sessions`)

Provides guest-first session bootstrapping and cryptographic signature validation.

### `POST /api/sessions/init` / `GET /api/sessions/init`
Issues a new cryptographically signed guest session token, or validates and refreshes an existing token. Sets the `X-Session-ID` header on the HTTP response.
- **Access:** Public (Optional `X-Session-ID` to refresh)
- **Response `200 OK`:**
```json
{
  "status": "success",
  "session_token": "a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d.e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "session_id": "a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d",
  "created_at": 1732300000.0,
  "expires_in": 7200
}
```

### `GET /api/sessions/validate`
Validates whether a client's `X-Session-ID` header carries an authentic, untampered server signature.
- **Headers:** `X-Session-ID: <token>`
- **Response `200 OK`:**
```json
{
  "valid": true,
  "session_id": "a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d",
  "message": "Session token is authentic and verified by server signature."
}
```

---

## 5. Datasets Ingestion Router (`/api/datasets`)

Supports 9 structured data formats with streamed 25 MB upload enforcement (`HTTP 413`).

### `GET /api/datasets/curated` & `POST /api/datasets/load-curated`
Lists curated benchmark datasets and loads one into the active workspace session.

### `GET /api/datasets/search-hf` & `POST /api/datasets/load-hf`
Queries Hugging Face datasets and imports up to paginated Dataset Viewer rows into the workspace.

### `POST /api/datasets/upload-file` (and legacy alias `POST /api/datasets/upload-csv`)
Streams uploaded files in 1 MB chunks (25 MB limit), executes CPU-intensive parsing in a threadpool, and mounts the dataset into the active session.
- **Content-Type:** `multipart/form-data`
- **Supported Formats:** `.csv`, `.tsv`, `.txt`, `.xlsx`, `.xls`, `.json`, `.jsonl`, `.pdf`, `.sql`
- **Headers:** `X-Session-ID: <token>`

### `GET /api/datasets/active`, `POST /api/datasets/clear-workspace`, `POST /api/datasets/chart-data`
Returns active preview metadata (`?allow_empty=true`, `?limit<=500` supported), clears the session dataset, and computes server-side chart aggregations (`bar`, `line`, `area`, `scatter`, `donut`, `pie`, `histogram`, `boxplot`, `heatmap` with keyword filter, min/max numeric filters, and grouped `color_by` series).

---

## 6. Data Quality Intelligence Router (`/api/quality`)

### `GET /api/quality/analysis`
Generates column profiles (`semantic_type`, `missing_rate`, `skewness`, `kurtosis`, `id_candidate`), composite `health_score`, Pearson/Spearman/Cramér's V correlations, and ranked **Automated Statistical Insights** (explicitly distinguishing correlation from causation).
- **Headers:** `X-Session-ID: <token>`

### `GET /api/quality/distribution`
Returns distribution histogram bins and summary statistics for a column.

### `POST /api/quality/clean` & `POST /api/quality/preview-clean`
Previews or applies deterministic cleaning transformations (`drop_missing`, `impute_mean`, `impute_median`, `impute_mode`, `impute_constant`, `drop_duplicates`, `remove_outliers_iqr`, `remove_outliers_zscore`, `scale_standard`, `scale_minmax`, `scale_robust`, `log_transform`, `encode_onehot`, `encode_ordinal`, `sort_rows`, `convert_dtype`, `rename_column`, `drop_columns`, `filter_rows`, `normalize_text`, `group_rare_categories`, `add_missing_indicator`, `extract_datetime_parts`).

### `POST /api/quality/undo`, `POST /api/quality/redo`, `GET /api/quality/history`
Navigates the bounded (8-snapshot) undo/redo stack and returns executed cleaning steps.

### `GET /api/quality/export-pipeline`
Generates a reproducible Python `pandas` cleaning script reflecting the workspace's executed transformation log (`text/x-python`).

### `POST /api/quality/named-checkpoint`, `GET /api/quality/checkpoints`, `POST /api/quality/restore-checkpoint`, `DELETE /api/quality/checkpoints/{name}`
Creates, lists, restores, and deletes named checkpoints (`cp_*`).

---

## 7. Machine Learning Studio Router (`/api/ml`)

Executes leak-free scikit-learn training pipelines with strict cross-validation and concurrency gating (`Semaphore(2)`).

### `GET /api/ml/target-candidates`
Inspects active columns and returns eligible prediction targets with suggested task types and class balance summaries.

### `POST /api/ml/train`
Starts an asynchronous fold-isolated training pipeline (`scikit-learn.pipeline.Pipeline` + `ColumnTransformer`) including `DummyClassifier`/`DummyRegressor` sanity baselines, optional `class_weight="balanced"`, and pre-training guardrail warnings.
- **Request Body:**
```json
{
  "target_column": "status",
  "task_type": "auto",
  "selected_models": ["random_forest", "gradient_boosting", "logistic_regression"],
  "feature_columns": ["age", "tenure", "monthly_spend"],
  "balanced": false
}
```
- **Response `200 OK`:** `{"job_id": "job_...", "status": "queued", "message": "..."}`

### `GET /api/ml/train/status/{job_id}`
Returns real-time training progress, `completed_models`, `total_models`, `available_model_keys`, Dummy baseline comparison metrics, ROC-AUC/PR-AUC/Log Loss metrics, and leaderboard scores.

### `GET /api/ml/experiments` & `GET /api/ml/experiments/export`
Lists session experiment runs and downloads sanitized experiment telemetry JSON.

### `POST /api/ml/cluster`
Runs automated K-Means clustering (`n_clusters` configurable) with 2D PCA projection coordinates and cluster centroid profiles.

### `POST /api/ml/predict`
Runs single-row live inference against a trained session model pipeline with input validation.

---

## 8. Model Evaluation Router (`/api/evaluation`)

### `GET /api/evaluation/comparison`
Returns the latest session model leaderboard (`?allow_empty=true` supported cleanly).

### `GET /api/evaluation/diagnostics/{model_key}`
Returns confusion matrices, ROC/PR curve points, residual summaries, and calibration diagnostics.

### `GET /api/evaluation/explainability`
Computes permutation feature importance and native mapped tree/linear weights on held-out validation splits.

### `POST /api/evaluation/explain-sample`
Computes single-row baseline perturbation feature attributions against validation reference averages.

---

## 9. Data Drift Detection Router (`/api/drift`)

Computes statistical distribution shifts between baseline reference data and target comparison splits or uploaded files.

### `GET /api/drift/analyze`
Executes an on-demand statistical audit across continuous and categorical features on a configurable split ratio (`split_ratio` query parameter).
- **Methodology:**
  - **Continuous Features:** Population Stability Index (PSI) and Kolmogorov-Smirnov (KS) two-sample test (`stats.ks_2samp` statistic and p-value).
  - **Categorical Features:** Total Variation Distance (TVD, $0.5 \sum |P - Q|$) and Categorical PSI with Laplace smoothing.
  - **Dataset-wide:** Missing-rate delta, `insufficient_features_count`, and schema shift checks (added/removed columns, dtype mismatches).

### `POST /api/drift/compare-csv` (and alias `POST /api/drift/compare-file`)
Streams an uploaded target file (`.csv`, `.tsv`, `.xlsx`, `.json`, `.jsonl`, `.pdf`, `.sql`, up to 25 MB) and compares it against the active reference dataset in a threadpool.

---

## 10. AI Analyst Copilot Router (`/api/copilot`)

Provides metadata-first conversational dataset analysis (with optional BYOK `openai`, `groq`, `openrouter`, or `gemini` providers and explicit `byok_warning` surface on fallback) plus human-in-the-loop cleaning action proposals.

### `GET /api/copilot/status` & `POST /api/copilot/query`
Reports configured provider availability and processes natural language dataset queries with aggregate stats, column profiles, and optional opt-in 3 sample rows (`share_sample_rows`).

### `POST /api/copilot/execute-action`
Executes an AI-proposed cleaning action upon explicit user approval, recording a checkpoint on the undo stack.

---

## 11. Projects Management Router (`/api/projects`)

Provides workspace export, import, rename, duplicate, search, and persistent storage with guest isolation.

### `GET /api/projects`, `POST /api/projects/save`, `GET /api/projects/{project_id}`
Lists/searches (`?q=`) session-owned projects (enforces non-empty session ownership, returning `HTTP 401` if omitted, without exposing raw `owner_session_id`), saves project snapshots, and retrieves individual project details.

### `PATCH /api/projects/{project_id}` & `POST /api/projects/{project_id}/duplicate`
Renames a session-owned saved project (`{"name": "..."}`) or duplicates an existing session-owned project cleanly (`PATCH` enabled in CORS policy).

### `POST /api/projects/{project_id}/load` & `DELETE /api/projects/{project_id}`
Restores a saved project into the active workspace or deletes a project owned by the caller.

### `GET /api/projects/{project_id}/bundle` & `POST /api/projects/import`
Exports `.odl` ZIP bundles and imports bundles with streamed 25 MB size limits (`HTTP 413`) and Zip-Slip checks offloaded via threadpool.

---

## 12. Share & Collaboration Router (`/api/share`)

Enables read-only public sharing of reports with optional Argon2id password protection and revocation.

### `POST /api/share/create`
Generates a shareable URL token with configurable expiration (`expires_in_hours`).

### `GET /api/share/{token}` & `POST /api/share/{token}/unlock`
Retrieves sanitized public report data or unlocks a password-protected share via Argon2id hash verification.

### `DELETE /api/share/{token}`
Revokes an active share link owned by the caller's session (requires matching `session_id`; fails closed when omitted on session-owned links).

---

## 13. Reports Router (`/api/reports`)

### `GET /api/reports/pdf`, `GET /api/reports/preview`, `GET /api/reports/html`, `GET /api/reports/json`, `GET /api/reports/markdown`
Compiles multi-section reports (with embedded summary Matplotlib chart in PDF & HTML, Methodology & Limitations section, XML entity safety, and JSON `NaN`/`Inf` safety).

### `GET /api/reports/excel`, `GET /api/reports/csv`, `GET /api/reports/dataset-csv`, `GET /api/reports/model/{model_key}`, `GET /api/reports/project-state`
Exports multi-tab `.xlsx` workbooks and user CSVs (with Excel formula injection neutralization), raw cleaned CSV data for lossless browser IndexedDB offline parsing (`/reports/dataset-csv`), serialized `.joblib` models, and DataFrame-sanitized workspace state JSON.
