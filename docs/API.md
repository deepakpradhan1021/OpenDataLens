# OpenDataLens — REST API Reference Manual

The OpenDataLens backend exposes a modular, authenticated REST API built with FastAPI. All endpoints communicate over HTTP/HTTPS with JSON payloads (or `multipart/form-data` for file uploads).

---

## 1. Global Conventions & Authentication

### Base URL
- **Production:** `https://opendatalens.onrender.com/api`
- **Local Development:** `http://localhost:8000/api`
- **Interactive Swagger Documentation:** `http://localhost:8000/docs`

### Session Header (`X-Session-ID`)
Except for public `/api/health` and `/api/share/{token}` endpoints, all requests must provide a workspace session token via the `X-Session-ID` header:
```http
X-Session-ID: <HMAC-SHA256 Signed Session Token or UUIDv4>
```

### Admin Header (`X-Admin-Key`)
Endpoints under `/api/admin/*` require the administrative key configured in `OPENDATALENS_ADMIN_KEY`:
```http
X-Admin-Key: <Secret Administrative Key>
```

---

## 2. Health & Telemetry Endpoints

### `GET /api/health`
Returns live operational health, container memory usage, uptime, and request throughput.
- **Access:** Public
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
  "uptime_seconds": 3600.5,
  "cpu_percent": 3.2,
  "memory_rss_mb": 142.3,
  "requests_total": 850,
  "error_rate_percent": 0.24,
  "latency_percentiles_ms": {
    "min": 1.2,
    "avg": 8.5,
    "p50": 6.1,
    "p90": 18.4,
    "p95": 24.2,
    "p99": 45.0,
    "max": 88.2
  },
  "status_code_distribution": {
    "200": 842,
    "400": 6,
    "500": 2
  },
  "slow_endpoints": [
    { "endpoint": "/api/ml/train", "avg_latency_ms": 1250.0, "calls": 12 }
  ]
}
```

---

## 3. Dataset Ingestion & Management

### `GET /api/datasets/benchmarks`
Returns the authoritative catalog of built-in benchmark datasets.
- **Response `200 OK`:** Array of benchmark definitions (`iris`, `wine_recognition`, `california_housing`, `breast_cancer`, `diabetes`, `titanic_synthetic`).

### `POST /api/datasets/load-curated`
Loads a selected benchmark into the active session memory.
- **Request Body:**
```json
{ "dataset_id": "iris" }
```
- **Response `200 OK`:** `DatasetPreviewResponse` with total rows, columns, memory footprint, and preview records.

### `GET /api/datasets/search-hf`
Searches the Hugging Face Hub for public datasets.
- **Query Parameters:** `q` (string, search query), `limit` (integer, default 10).
- **Response `200 OK`:** Array of Hugging Face dataset summaries with download counts and descriptions.

### `POST /api/datasets/load-hf`
Streams a public dataset from the Hugging Face Hub into session memory.
- **Request Body:**
```json
{ "dataset_id": "scikit-learn/iris", "split": "train", "max_rows": 10000 }
```

### `POST /api/datasets/upload-file`
Uploads and parses a local dataset file up to 25 MB.
- **Content-Type:** `multipart/form-data`
- **Form Fields:** `file` (binary payload), `session_id` (optional string).
- **Supported Extensions:** `.csv`, `.tsv`, `.txt`, `.xlsx`, `.xls`, `.json`, `.jsonl`, `.pdf`, `.sql`.
- **Response `200 OK`:** `DatasetPreviewResponse`.

### `GET /api/datasets/active`
Retrieves preview records and schema metadata for the currently mounted dataset in the workspace session.
- **Query Parameters:** `session_id` (optional).
- **Response `200 OK`:** `DatasetPreviewResponse`.
- **Response `404 Not Found`:** No active dataset mounted in session.

### `POST /api/datasets/clear`
Clears in-memory session data, cancels any running training tasks, and resets session state.
- **Response `200 OK`:** `{"status": "cleared", "session_id": "..."}`

---

## 4. Data Quality & Cleaning Studio

### `POST /api/quality/analyze`
Generates a comprehensive quality audit of the active dataset.
- **Response `200 OK`:**
```json
{
  "completeness_score": 96.5,
  "total_records": 10200,
  "duplicate_rows": 4,
  "columns": [
    {
      "name": "age",
      "type": "float64",
      "missing_count": 12,
      "missing_percentage": 0.12,
      "unique_values": 85,
      "outlier_count_iqr": 6
    }
  ],
  "target_leakage_warnings": [],
  "high_cardinality_warnings": []
}
```

### `POST /api/quality/clean-action`
Applies a reversible transformation to the active dataset.
- **Request Body:**
```json
{
  "action": "impute",
  "column": "age",
  "strategy": "median"
}
```
*Supported Actions: `impute`, `drop_nulls`, `drop_duplicates`, `clip_outliers`, `drop_column`, `sort`, `normalize`, `type_cast`.*

### `POST /api/quality/preview-clean`
Performs a non-destructive dry-run preview of a transformation.
- **Request Body:** Same as `clean-action`.
- **Response `200 OK`:** Diff summary showing affected row count, preview before/after values, without modifying session state.

### `POST /api/quality/undo` and `POST /api/quality/redo`
Reverts or re-applies transformations across the session's 8-checkpoint memory bound.

### `POST /api/quality/checkpoint`
Saves the current state as a user-named checkpoint.
- **Request Body:** `{"name": "Pre-Standardization Baseline"}`

---

## 5. Visual Analytics Studio

### `POST /api/quality/chart-data`
Calculates statistical aggregations, distribution bins, or pairwise correlation matrices for client-side rendering.
- **Request Body:**
```json
{
  "chart_type": "bar",
  "x_column": "category",
  "y_column": "revenue",
  "aggregation": "sum"
}
```
- **Response `200 OK`:** Aggregated category labels, numerical values, and statistical bounds.

---

## 6. Machine Learning Studio & Evaluation

### `POST /api/ml/train`
Starts an asynchronous model training pipeline with strict zero data leakage.
- **Request Body:**
```json
{
  "target_column": "target",
  "task_type": "auto",
  "selected_algorithms": ["random_forest", "gradient_boosting", "logistic_regression"],
  "cv_folds": 5,
  "scaler": "standard"
}
```
- **Response `202 Accepted`:** `{"job_id": "job_1700000000", "status": "running", "stage": "preprocessing"}`

### `GET /api/ml/status/{job_id}`
Returns real-time progress and final scores for an asynchronous training job.
- **Response `200 OK`:**
```json
{
  "job_id": "job_1700000000",
  "status": "completed",
  "progress_percent": 100,
  "stage": "complete",
  "results": {
    "leaderboard": [
      { "rank": 1, "model": "Random Forest", "mean_cv_score": 0.942, "std_cv_score": 0.015 }
    ]
  }
}
```

### `GET /api/ml/export-model/{job_id}`
Downloads the top-performing model serialized in `.joblib` format.

### `GET /api/evaluation/explain`
Calculates permutation feature importance on the held-out validation split.
- **Query Parameters:** `job_id`, `model_name`.
- **Response `200 OK`:** Mean importance scores, standard deviations, and collinearity notices.

---

## 7. On-Demand Data Drift Detection

### `POST /api/drift/analyze`
Executes an on-demand statistical comparison between reference and target dataset partitions.
- **Form Data (or JSON):** `split_ratio` (e.g. `0.5`) or uploaded target file.
- **Response `200 OK`:**
```json
{
  "overall_drift_status": "stable",
  "mean_psi": 0.042,
  "feature_metrics": [
    {
      "feature": "sepal_length",
      "psi": 0.038,
      "ks_statistic": 0.082,
      "p_value": 0.42,
      "drift_detected": false
    }
  ]
}
```

---

## 8. Reports, Sharing & Project Bundles

### `GET /api/reports/html`
Generates a standalone, styled HTML executive audit dossier.

### `GET /api/reports/excel`
Generates a multi-tab `.xlsx` workbook (Overview, Data Dictionary, Quality Audit, Lineage, Leaderboard, Sample Records).

### `GET /api/reports/pdf`
Compiles an executive multi-page publication PDF via ReportLab with `NumberedCanvas`.

### `POST /api/share/create`
Generates a public, read-only share token for published dashboards.
- **Request Body:**
```json
{ "title": "Customer Churn Q4 Audit", "expires_in_hours": 168 }
```
- **Response `200 OK`:** `{"token": "share_abc123", "url": "/share/share_abc123"}`

### `GET /api/share/{token}`
Retrieves public report view without administrative privileges or access to underlying private datasets.
