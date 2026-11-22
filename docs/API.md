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
Returns live operational health, container memory usage, uptime, and request throughput.
- **Access:** Public (Unauthenticated)
- **Response `200 OK`:**
```json
{
  "status": "ok",
  "version": "1.0.0",
  "platform": "OpenDataLens SaaS",
  "timestamp": "2026-11-22T19:00:00Z",
  "uptime_seconds": 3600.5,
  "active_sessions": 4,
  "memory_rss_mb": 142.3,
  "memory_status": "healthy",
  "requests_total": 850,
  "active_jobs": 0
}
```

---

## 3. Administrative Router (`/api/admin`)

Requires `X-Admin-Key` header and valid reverse-proxy peer verification.

### `GET /api/admin/verify`
Validates administrative credentials using constant-time HMAC comparison.
- **Headers:** `X-Admin-Key: <key>`
- **Response `200 OK`:** `{"status": "authorized"}`
- **Response `401 Unauthorized`:** `{"error": "Unauthorized", "detail": "Invalid administrative key."}`
- **Response `429 Too Many Requests`:** `{"error": "TooManyRequests", "detail": "Too many failed attempts. Locked out for 15 minutes."}`

### `GET /api/admin/telemetry`
Returns in-memory operational metrics from the bounded 500-item circular buffer.
- **Headers:** `X-Admin-Key: <key>`
- **Response `200 OK`:**
```json
{
  "current_ram_mb": 168.4,
  "peak_ram_mb": 242.1,
  "buffer_size": 182,
  "max_buffer_size": 500,
  "recent_events": [
    {
      "timestamp": "2026-11-22T18:55:00Z",
      "event_type": "dataset_upload",
      "duration_ms": 142.8,
      "ram_mb": 168.4,
      "status": "success"
    }
  ]
}
```

### `POST /api/admin/reset-circuit-breaker`
Resets the five-failure administrative lockout timer for the verified client IP.

### `POST /api/admin/clear-cache`
Clears stale in-memory datasets and terminated ML job artifacts.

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

Supports 9 tabular file formats with a 25 MB file upload ceiling.

### `POST /api/datasets/upload-file`
Parses and loads a tabular file into the active workspace session.
- **Content-Type:** `multipart/form-data`
- **Supported Formats:** `.csv`, `.tsv`, `.txt`, `.xlsx`, `.xls`, `.json`, `.jsonl`, `.pdf`, `.sql`
- **Headers:** `X-Session-ID: <token>`
- **Form Fields:** `file: <binary>`, `session_id: <string>`
- **Response `200 OK`:**
```json
{
  "session_id": "ws_12345",
  "total_rows": 10200,
  "total_cols": 6,
  "memory_mb": 2.4,
  "columns": [
    { "name": "category", "dtype": "string", "missing_count": 0, "unique_count": 5 }
  ],
  "records": [
    { "category": "Alpha", "amount": 150.0, "status": "Active" }
  ],
  "metadata": { "name": "sales_q4.csv", "format": "CSV", "size_bytes": 1048576 }
}
```

### `GET /api/datasets/mount-curated/{benchmark_id}`
Mounts a pre-curated open benchmark into the active workspace session.
- **Parameters:** `benchmark_id` (`titanic`, `iris`, `california_housing`, `diabetes`, `wine_quality`)

### `GET /api/datasets/hf-search`
Queries the public Hugging Face Hub for datasets matching a search string.
- **Query Parameters:** `q: str`, `limit: int = 9`

### `POST /api/datasets/stream-hf`
Streams tabular rows directly from Hugging Face Hub using the `datasets` Python library.

### `GET /api/datasets/raw-csv`
Downloads the complete active dataset as clean CSV text for client-side IndexedDB persistence.

---

## 6. Data Quality Intelligence Router (`/api/quality`)

### `POST /api/quality/analyze`
Generates comprehensive data quality diagnostics, column semantic types, completeness scores, and suggested cleaning actions.
- **Headers:** `X-Session-ID: <token>`
- **Response `200 OK`:**
```json
{
  "completeness_score": 96.8,
  "total_missing_cells": 42,
  "duplicate_rows": 0,
  "columns": [
    {
      "name": "amount",
      "semantic_type": "continuous_numeric",
      "missing_rate": 0.004,
      "skewness": 1.42,
      "kurtosis": 2.81,
      "suggested_actions": ["Impute missing with median"]
    }
  ]
}
```

### `POST /api/quality/apply-clean`
Applies one of 15 deterministic cleaning transformations and pushes state onto the undo stack.
- **Operations:** `drop_missing`, `impute_mean`, `impute_median`, `impute_mode`, `impute_constant`, `drop_duplicates`, `remove_outliers_iqr`, `remove_outliers_zscore`, `scale_standard`, `scale_minmax`, `scale_robust`, `log_transform`, `encode_onehot`, `encode_ordinal`, `sort_rows`.

### `POST /api/quality/undo` & `POST /api/quality/redo`
Navigates the workspace transformation history stack with full snapshot rollback.

### `POST /api/quality/checkpoint/save` & `POST /api/quality/checkpoint/restore`
Saves and restores named immutable workspace snapshots (`cp_*`).

---

## 7. Machine Learning Studio Router (`/api/ml`)

Executes leak-free scikit-learn training pipelines with strict cross-validation.

### `POST /api/ml/train`
Starts an asynchronous model training pipeline with stratified train/validation splitting.
- **Request Body:**
```json
{
  "target_column": "status",
  "task_type": "auto",
  "selected_algorithms": ["random_forest", "gradient_boosting", "logistic_regression"],
  "cv_folds": 5,
  "scaler": "standard"
}
```
- **Response `202 Accepted`:** `{"job_id": "job_1700000000", "status": "running", "stage": "preprocessing"}`

### `GET /api/ml/status/{job_id}`
Returns real-time training progress, out-of-fold metrics, and model leaderboards.

### `GET /api/ml/export-model/{job_id}`
Downloads the top-performing model serialized in `.joblib` format.

---

## 8. Model Evaluation Router (`/api/evaluation`)

### `GET /api/evaluation/explain`
Calculates permutation feature importance and SHAP summary values on held-out validation data.
- **Query Parameters:** `job_id: str`, `model_name: str`

### `GET /api/evaluation/metrics`
Returns ROC curves, Precision-Recall curves, confusion matrices, and calibration diagnostics.

---

## 9. Data Drift Detection Router (`/api/drift`)

Computes statistical distribution shifts between baseline reference data and target production datasets.

### `POST /api/drift/analyze`
Executes an on-demand statistical audit across continuous and categorical features.
- **Methodology:**
  - **Continuous Features:** Population Stability Index (PSI) and Kolmogorov-Smirnov (KS) two-sample test (`stats.ks_2samp` statistic and p-value).
  - **Categorical Features:** Total Variation Distance (TVD, $0.5 \sum |P - Q|$) and Categorical PSI with Laplace smoothing.
  - **Dataset-wide:** Missing-rate delta and schema shift detection (added/removed columns, dtype mismatches).
- **Response `200 OK`:**
```json
{
  "overall_drift_status": "stable",
  "mean_psi": 0.042,
  "max_tvd": 0.081,
  "feature_metrics": [
    {
      "feature": "amount",
      "type": "numeric",
      "psi": 0.038,
      "ks_statistic": 0.082,
      "p_value": 0.421,
      "drift_detected": false
    },
    {
      "feature": "category",
      "type": "categorical",
      "psi": 0.012,
      "tvd": 0.035,
      "top_shifted_category": "Beta",
      "drift_detected": false
    }
  ]
}
```

---

## 10. AI Analyst Copilot Router (`/api/copilot`)

Provides conversational dataset analysis and structured cleaning action proposals.

### `POST /api/copilot/query`
Sends a natural language query with active dataset context.
- **Request Body:**
```json
{
  "query": "Which column has the highest number of outliers?",
  "session_id": "ws_12345",
  "conversation_history": [
    { "role": "user", "content": "Analyze my dataset" }
  ]
}
```

### `POST /api/copilot/execute-action`
Executes an AI-proposed data cleaning action upon explicit user confirmation.

---

## 11. Projects Management Router (`/api/projects`)

Provides workspace export, import, and persistent storage with guest isolation.

### `POST /api/projects/save`
Saves active workspace metadata, dataset snapshot, and pipeline states into a persistent project.

### `GET /api/projects/list`
Lists saved projects belonging to the active session.

### `POST /api/projects/load`
Restores a saved project into an active workspace session.

### `DELETE /api/projects/delete/{project_id}`
Deletes a saved project.

### `GET /api/projects/export/{project_id}` & `POST /api/projects/import`
Exports and imports complete workspace bundles as compressed `.odl` archive files.

---

## 12. Share & Collaboration Router (`/api/share`)

Enables zero-knowledge public sharing of reports with optional Argon2id password hashing.

### `POST /api/share/create`
Generates a shareable URL token with configurable expiration.
- **Request Body:**
```json
{
  "title": "Customer Churn Q4 Audit",
  "password": "OptionalSecurePassword123!",
  "expires_in_hours": 168
}
```
- **Response `200 OK`:** `{"token": "share_abc123", "url": "/share/share_abc123", "has_password": true}`

### `GET /api/share/{token}`
Retrieves public report data without private dataset exposure or admin access.

### `POST /api/share/verify-password`
Validates access to password-protected shares using Argon2id hash verification.

---

## 13. Reports Router (`/api/reports`)

### `GET /api/reports/html`
Generates a self-contained, responsive HTML executive report dossier.

### `GET /api/reports/excel`
Generates a comprehensive multi-tab `.xlsx` workbook (Overview, Quality Audit, Model Leaderboard, Sample Records).

### `GET /api/reports/pdf`
Compiles an executive multi-page publication PDF with header canvas and page numbers.

### `GET /api/reports/dataset-csv`
Downloads the sanitized, cleaned dataset as formatted CSV text.
