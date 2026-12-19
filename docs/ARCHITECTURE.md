# OpenDataLens Architecture & Technical Specification

This document details the architectural design, security boundaries, client-side persistence mechanisms, machine learning pipelines, and operational telemetry of OpenDataLens.

---

## 1. High-Level System Architecture

OpenDataLens operates as a decoupled client-server platform optimized for privacy-first, guest-accessible machine learning workflows:

```mermaid
flowchart TD
    subgraph Client["Browser Client (Next.js 16 App Router)"]
        UI["Modern Emerald UI (Tailwind CSS)"]
        ROUTER["App Router Pages (/explorer, /quality, /visualize, etc.)"]
        IDB["OpenDataLensDB (IndexedDB v1 Storage)"]
        SYNC["WorkspaceSync Engine (Debounced Auto-Save & Mutex)"]
        TOUR["Onboarding Tour & Help Engine"]
    end

    subgraph Server["Backend Microservice (FastAPI on Render)"]
        API["FastAPI REST Endpoints (/api)"]
        SEC["HMAC Security & Proxy Middleware"]
        TELEMETRY["In-Memory Bounded Telemetry Engine"]
        SESSION_STORE["SessionStore (In-Memory Isolation & TTL)"]
        CORE_LOADER["DatasetLoader (Multi-Format Sniffer & Parser)"]
        CORE_CLEAN["DataCleaner (8 Checkpoint In-Memory History)"]
        CORE_CHART["ChartEngine (Statistical Grouping & Moment Estimation)"]
        CORE_ML["MLStudio (Leak-Free Pipeline & CV Trainer)"]
        CORE_EVAL["Evaluator (Leaderboard & Permutation XAI)"]
        CORE_DRIFT["DriftDetector (PSI & 2-Sample KS Test)"]
        CORE_COPILOT["Deterministic Copilot (Action Approval Engine)"]
        CORE_REPORT["ReportGenerator (PDF Canvas & Multi-Tab Excel)"]
    end

    subgraph External["External Services & Public Registries"]
        HF["Hugging Face Datasets API"]
        SKLEARN["Scikit-Learn Built-in Benchmark Catalog"]
    end

    UI --> ROUTER
    ROUTER <--> SYNC
    SYNC <--> IDB
    ROUTER --> TOUR
    ROUTER -->|HTTPS / JSON REST with X-Session-ID| SEC
    SEC --> API
    API --> TELEMETRY
    API --> SESSION_STORE
    API --> CORE_LOADER
    API --> CORE_CLEAN
    API --> CORE_CHART
    API --> CORE_ML
    API --> CORE_EVAL
    API --> CORE_DRIFT
    API --> CORE_COPILOT
    API --> CORE_REPORT
    CORE_LOADER --> HF
    CORE_LOADER --> SKLEARN
```

---

## 2. Frontend & Backend Responsibilities

### Frontend (Next.js 16 App Router)
- **Zero-Registration UX:** Provides instant guest workspace initialization without credential signups.
- **Client-Side Persistence:** Coordinates continuous autosaving of dataset metadata, preview rows, active chart configurations, cleaning history, and model diagnostics to native browser `IndexedDB`.
- **Offline Parity:** Renders interactive data previews, statistical summaries, local charts, and project exports when disconnected from the backend.
- **Responsive Layout:** Adaptive desktop, tablet, and mobile views with zero horizontal scroll and accessible dialogs.
- **Visual Analytics:** Interactive multi-chart visualization (Bar, Line, Area, Scatter, Donut, Histogram, Heatmap) via SVG/Recharts.

### Backend (Python 3.13 FastAPI)
- **Multi-Format Ingestion:** Delimited text (.csv, .tsv), Excel (.xlsx, .xls), JSON (.json, .jsonl), PDF tabular extraction (.pdf), and static SQL dump (.sql) parsing up to 25 MB.
- **Stateless Session Store:** Ephemeral, cryptographically isolated in-memory stores indexed by HMAC-signed UUIDv4 session identifiers with automated TTL eviction.
- **Strict Zero Data Leakage:** Preprocessing transformations (imputation, scaling) fit strictly within cross-validation training folds.
- **Explainable AI (XAI):** Permutation feature importance on held-out validation data with collinearity disclosures.
- **Production Telemetry:** Lightweight in-memory bounded ring buffer ($<2\text{ MB}$ footprint) measuring process RSS memory via Linux `/proc/self/status`, CPU usage, latency percentiles, and endpoint error rates.

---

## 3. Communication & Session Security Protocol

All HTTP requests between the Next.js frontend and FastAPI backend communicate over REST with cryptographic session headers:

```
Client Request Header:
  X-Session-ID: <UUIDv4 or HMAC-SHA256 Token>

Server Response Headers:
  X-Session-ID: <HMAC-SHA256 Verified Session Token>
  X-Session-Created: <ISO8601 Timestamp>
  X-Request-ID: <UUIDv4 Request Tracer>
```

### Session Validation Flow
1. **Initial Mount:** When a user visits OpenDataLens, `api.initializeSession()` checks `localStorage` for `opendatalens_workspace_id`. If absent or raw, it calls `/api/sessions/init` to obtain a cryptographically signed HMAC-SHA256 session token.
2. **Session Verification:** Backend middleware parses incoming `X-Session-ID` headers:
   - Validates HMAC signature with constant-time comparison (`hmac.compare_digest`).
   - Ensures workspace data is partitioned strictly in `SessionStore` (`sessions[session_id]`).
   - Rejects unauthenticated cross-tenant access with HTTP 401/403.
3. **Workspace Reset:** When a user clicks "Reset Workspace", `/api/datasets/clear` cancels any running background training tasks and purges in-memory session artifacts.

---

## 4. Dataset Ingestion & Processing Flow

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Frontend as Frontend (Explorer)
    participant Sync as WorkspaceSync (Client)
    participant IDB as OpenDataLensDB (IndexedDB)
    participant Backend as FastAPI Backend
    participant Store as SessionStore (Server RAM)

    User->>Frontend: Select File (.csv, .xlsx, .json, .pdf, .sql)
    Frontend->>Frontend: Client-Side Signature & Size Validation (<25 MB)
    Frontend->>Backend: POST /api/datasets/upload-file (FormData)
    Backend->>Backend: Static AST / Format Verification (Reject Malicious SQL/Macros)
    Backend->>Store: Cache DataFrame & Infer Schema Types
    Backend-->>Frontend: HTTP 200 (DatasetPreviewResponse, columns, total_rows)
    Frontend->>Sync: saveDatasetSnapshotImmediately()
    Sync->>IDB: Put dataset, columns, metadata & raw_csv in OpenDataLensDB
    Sync-->>Frontend: Save Status -> "Saved Locally"
    Frontend-->>User: Display Discoverable Preview Table
```

### Supported Format Guardrails
1. **Delimited Text (.csv, .tsv, .txt):** Automatic delimiter sniffing (comma, tab, semicolon, pipe) with UTF-8 / Latin-1 fallback decoding.
2. **Excel (.xlsx, .xls):** Loaded via `openpyxl` with `data_only=True` to guarantee zero VBA macro or formula injection execution. Automatically identifies the primary populated worksheet.
3. **Structured JSON (.json, .jsonl):** Parses tabular record arrays, Pandas split dictionaries, nested record objects, and newline-delimited JSON streams.
4. **PDF Tables (.pdf):** Tabular line extraction with whitespace/pipe delimiter heuristics. Narrative documents without tabular lines are safely rejected.
5. **Static SQL Dumps (.sql):** Offline AST parsing of `CREATE TABLE` and `INSERT INTO` statements. Live database execution is strictly barred, and destructive commands (`DROP`, `ALTER`, `GRANT`, `SHUTDOWN`) trigger validation rejection.

---

## 5. Client-Side Persistence Architecture (OpenDataLensDB)

```mermaid
flowchart LR
    subgraph BrowserDatabase["OpenDataLensDB (IndexedDB Schema v1)"]
        W["workspaces (Key: id)"]
        D["datasets (Key: workspace_id)"]
        T["transformations (Key: workspace_id)"]
        V["visualizations (Key: workspace_id)"]
        A["analysis_history (Key: workspace_id)"]
        M["model_results (Key: workspace_id)"]
    end

    subgraph SyncEngine["WorkspaceSync Service"]
        QUEUE["Sequential FIFO Promise Queue"]
        DEBOUNCE["1,000ms Debounce Timer"]
        STATUS["SaveStatus State Machine"]
    end

    SyncEngine --> W
    SyncEngine --> D
    SyncEngine --> T
    SyncEngine --> V
    SyncEngine --> A
    SyncEngine --> M
```

### IndexedDB Object Stores
1. **`workspaces` (Key: `id`):** Workspace name, created timestamp, updated timestamp, active dataset name, row/column counts, and last clean action.
2. **`datasets` (Key: `workspace_id`):** Feature schema names, data types, preview records (up to 1,000 rows), raw CSV text, memory footprint, and quota degradation flags.
3. **`transformations` (Key: `workspace_id`):** Applied transformation action list, 8-checkpoint snapshots, and undo/redo stacks.
4. **`visualizations` (Key: `workspace_id`):** Current chart type, selected X/Y columns, aggregation mode, and saved chart definitions.
5. **`analysis_history` (Key: `workspace_id`):** AI Copilot query history, reasoning explanations, and quality audit cache.
6. **`model_results` (Key: `workspace_id`):** Fitted model identifiers, leaderboard rankings, hyperparameter summaries, and metrics.

### Quota Management & Preview Degradation
- If a dataset exceeds browser storage quota (`QuotaExceededError`), OpenDataLens does not fail silently.
- It catches the quota failure, retains preview records and schema metadata, marks `raw_csv_omitted_for_quota: true`, and informs the user through the Save Status badge.
- Corrupted cache items recover gracefully without unhandled application crashes.

---

## 6. Offline Restoration Workflow

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant App as Browser App (On Mount)
    participant IDB as OpenDataLensDB (IndexedDB)
    participant UI as Page View (Quality/Visualize)

    User->>App: Reload Page / Open Disconnected Browser
    App->>IDB: getWorkspace(workspace_id)
    IDB-->>App: LocalWorkspaceMetadata
    App->>IDB: getDataset(workspace_id)
    IDB-->>App: PersistentDatasetState (columns, records, raw_csv)
    alt Offline Mode Active
        App->>UI: Hydrate preview records & local charts
        UI-->>User: Banner: "Offline Mode — Client-Side Features Active"
    else Online Mode Active
        App->>UI: Restore workspace and verify backend session
        UI-->>User: Banner: "Restored from Local Cache"
    end
```

---

## 7. AI Copilot Architecture & Privacy Guarantees

```mermaid
flowchart TD
    subgraph ClientSide["Client (Browser)"]
        QUERY["User Analysis Query"]
        DIFF["Transformation Diff Preview"]
        APPROVE["User Action Approval"]
    end

    subgraph CopilotEngine["Deterministic AI Engine (FastAPI)"]
        PARSE["Intent Classifier & Query Parser"]
        SCHEMA_AUDIT["Statistical Context Analyzer"]
        ACTION_GEN["Deterministic Action Generator"]
        SAFETY["Prompt Injection & Safety Validator"]
    end

    subgraph DataStore["SessionStore"]
        DATA["Active In-Memory DataFrame"]
    end

    QUERY --> SAFETY
    SAFETY --> PARSE
    DATA --> SCHEMA_AUDIT
    SCHEMA_AUDIT --> PARSE
    PARSE --> ACTION_GEN
    ACTION_GEN --> DIFF
    DIFF --> APPROVE
    APPROVE -->|Execute Approved Transformation| DATA
```

### Privacy & Reversibility Rules
- **No Raw Data Transferred:** The AI Copilot operates over column schemas, data types, missing value percentages, and statistical moments. Raw dataset rows are never transmitted to external third-party endpoints.
- **Action Approval Gate:** Transformations (e.g. drop column, impute values) are never executed silently. The user receives a structured preview diff and must explicitly confirm before execution.
- **1-Click Undo:** Every executed transformation generates a state checkpoint enabling instant reversion.

---

## 8. Leak-Free Machine Learning & Evaluation Workflow

```mermaid
flowchart TD
    subgraph DataIngestion["Input Data"]
        RAW["Preprocessed Dataset"]
        SPLIT["Stratified K-Fold / K-Fold Splitter"]
    end

    subgraph FoldIsolation["Cross-Validation Folds (3, 5, or 10 Folds)"]
        TRAIN_FOLD["Training Split (Fold k)"]
        VAL_FOLD["Held-out Validation Split (Fold k)"]
        TRANSFORMER["ColumnTransformer (Imputers + Scalers)"]
        ESTIMATOR["Classifier / Regressor"]
    end

    subgraph EvaluationStage["Model Evaluation & Diagnostics"]
        METRICS["CV Metrics (Mean ± Std)"]
        CONF_MAT["Confusion Matrix / Residuals"]
        XAI["Permutation Feature Importance"]
        LEADERBOARD["Tournament Leaderboard Ranking"]
    end

    RAW --> SPLIT
    SPLIT --> TRAIN_FOLD
    SPLIT --> VAL_FOLD
    TRAIN_FOLD -->|Fit & Transform| TRANSFORMER
    TRANSFORMER -->|Fit| ESTIMATOR
    VAL_FOLD -->|Transform Only| TRANSFORMER
    TRANSFORMER -->|Predict| ESTIMATOR
    ESTIMATOR --> METRICS
    ESTIMATOR --> CONF_MAT
    VAL_FOLD --> XAI
    METRICS --> LEADERBOARD
```

### Methodological Rigor
1. **Zero Data Leakage:** Preprocessing transformations (`StandardScaler`, `RobustScaler`, `MinMaxScaler`, and missing value imputers) are encapsulated in `scikit-learn.pipeline.Pipeline` objects fit exclusively on training folds.
2. **Permutation Feature Importance:** Calculated exclusively on held-out validation data via `sklearn.inspection.permutation_importance`.
3. **Collinearity Disclosures:** Because correlated features share predictive signal, OpenDataLens presents the pairwise correlation matrix alongside permutation importance so users can detect collinear redundancies.

---

## 9. On-Demand Data Drift Detection

- **Statistical Mechanics:** Calculates the Two-Sample Kolmogorov-Smirnov Test (`scipy.stats.ks_2samp`) for numerical features, Total Variation Distance (TVD) for categorical features, and the Population Stability Index (PSI) across reference and target partitions.
- **PSI Thresholds:**
  - $\text{PSI} < 0.1$: Distribution is **Stable** (no significant shift).
  - $0.1 \le \text{PSI} \le 0.2$: **Moderate Shift** (observable divergence).
  - $\text{PSI} > 0.2$: **Significant Drift** (potential model degradation).
- **On-Demand Audit Boundary:** Drift detection is an on-demand analytical tool for batch comparisons. It is not an asynchronous event-streaming monitoring daemon.
- **Sample Protection:** Features with $N < 10$ records report `Insufficient Data` to prevent misleading stability classifications.

---

## 10. Production Telemetry, Structured Logging & Audit Architecture

```mermaid
flowchart TD
    subgraph ClientReq["Incoming Request / Response Cycle"]
        REQ["API Request with X-Request-ID"]
        MIDDLEWARE["Telemetry & Logging Middleware"]
        REQ --> MIDDLEWARE
    end

    subgraph MonitoringCore["Operational Monitoring & Structured Logging"]
        RING["500-Item Circular Latency Buffer (core/telemetry.py)"]
        RSS["Linux /proc/self/status Process RSS RAM"]
        RPM["Rolling 60s Request Throughput & Error Rates (4xx/5xx %)"]
        JSON_LOG["Structured JSON Formatter (backend/api/logging_config.py)"]
        SCRUB["Credential & Log Injection Redactor (CWE-117)"]
        
        MIDDLEWARE --> RING
        MIDDLEWARE --> RSS
        MIDDLEWARE --> RPM
        MIDDLEWARE --> JSON_LOG
        JSON_LOG --> SCRUB
    end

    subgraph AuditEngine["Structured Audit Logging (core/audit_logger.py)"]
        BUFFER["300-Item Bounded In-Memory Audit Buffer"]
        SCHEMA["Strict Event Schema (Event ID, UTC Time, Actor, Action, Target, Outcome, Request ID)"]
        PRIVACY["Zero Raw Data & Masked Session IDs"]
        
        BUFFER --> SCHEMA
        BUFFER --> PRIVACY
    end

    subgraph AdminSecurity["Admin Guardrails (/api/admin)"]
        HMAC_CMP["Constant-Time Key Compare (hmac.compare_digest)"]
        LOCKOUT["5-Failure Lockout (15 min)"]
        PROXY["Trusted Reverse-Proxy Validation (Render Right-to-Left)"]
    end

    MIDDLEWARE -.->|Lifecycle Mutations| BUFFER
    AdminSecurity -->|Authorized Admin Key| ADMIN_PORTAL["Admin Center (/admin)"]
    MonitoringCore --> ADMIN_PORTAL
    AuditEngine --> ADMIN_PORTAL
```

### Security & Operational Guardrails
1. **Reverse-Proxy Chain Validation:** Resolves client IPs right-to-left through verified proxy CIDRs (Render edge proxies). Untrusted peers injecting fabricated forwarded headers fail closed.
2. **Rate Limiting & Lockout:** 5 consecutive failed administrative access attempts trigger a 15-minute IP lockout and emit an `admin_auth_failed` audit event.
3. **Fail-Closed Configuration:** If `OPENDATALENS_ADMIN_KEY` is not configured, admin endpoints return HTTP 503 Service Unavailable, preventing unauthorized access.
4. **Structured JSON Logging & CWE-117 Protection:** All container log lines are emitted as structured JSON with UTC timestamp, log level, request ID, duration, status, and masked session reference. CR/LF characters are stripped to prevent log injection.
5. **Zero Secret & Zero Raw Dataset Leakage:** Passwords, API keys, admin secrets, and raw dataset contents are scrubbed by automated sanitizers before log or audit persistence. Session IDs are masked (`sess_9f8e...3210`).
6. **Bounded In-Memory Footprint:** Latency ring buffer (500 items), request timestamp deque (2,000 items), and audit log buffer (300 items) consume $<2.5\text{ MB}$ total memory, ensuring absolute safety on Render's 512 MB RAM container.

---

## 12. Storage Resiliency & Disaster Recovery Architecture (Phase 7.5)

Phase 7.5 introduces a comprehensive, production-grade Disaster Recovery (DR) and Storage Resilience engine designed for ephemeral containers (Render) and persistent volume mounts.

```mermaid
flowchart TD
    subgraph StorageManagerCore["StorageManager (core/storage_manager.py)"]
        DIR_RESOLVE["Configurable Base Dir (OPENDATALENS_STORAGE_DIR)"]
        CANARY["Read / Write Canary Health Check"]
        DISK_PROBE["Disk Usage Probe (shutil.disk_usage)"]
        ATOMIC_WRITER["Atomic File Writer (NamedTemporaryFile + os.replace)"]
        ERR_TRANSLATE["Filesystem Error Translation (ENOSPC -> 507, EROFS -> 503)"]
    end

    subgraph BackupManagerCore["Disaster Recovery Engine (core/backup_manager.py)"]
        ZIP_ENGINE["ZIP Deflate Archive Producer (.odlbkp.zip)"]
        MANIFEST_SIGN["HMAC-SHA256 Manifest Signer & Verifier"]
        ZIP_SLIP["Zip-Slip Path Traversal Sanitizer"]
        BOMB_GUARD["Decompression Bomb & Ratio Limiter (< 20.0x, < 250 MB)"]
        ATOMIC_STAGE["Isolated Temporary Staging Extraction"]
        PRUNER["Automatic Retention Pruner (Keep Latest 5)"]
    end

    subgraph SecurityMiddleware["Production Defense-in-Depth Middleware"]
        SEC_HEADERS["SecurityHeadersMiddleware: nosniff, DENY, XSS, Referrer-Policy, Permissions-Policy"]
    end

    StorageManagerCore --> BackupManagerCore
    SecurityMiddleware --> StorageManagerCore
```

### Key Architectural Invariants
1. **Dynamic Storage Pathing & Honest Durability Classification:** Backends target local directories (`/storage`) or custom paths (`/data`) configured via `OPENDATALENS_STORAGE_DIR`. `StorageManager` truthfully classifies mounts as `ephemeral_container`, `configured_unverified` (writable custom directory not yet restart-verified), or `verified_persistent` (only when attested via `OPENDATALENS_VERIFIED_PERSISTENT_STORAGE=true` or verified marker).
2. **Fail-Closed Cryptographic Manifest Verification:** All `.odlbkp.zip` archives contain a versioned `manifest.json` cataloging relative paths, byte lengths, and SHA-256 checksums signed via HMAC-SHA256 using the canonical `OPENDATALENS_SECRET_KEY` (minimum 32 random bytes; zero hard-coded fallbacks). Invalid, missing, or legacy fallback-signed signatures are rejected before any extraction occurs.
3. **Strict Archive & Zip-Slip Defense:** Every archive member is constrained to allowlisted OpenDataLens backup paths (`projects/*.json|parquet|csv`, `shares/*.json`, `audit/audit_trail.json`, `telemetry/telemetry_snapshot.json`), rejects backslashes, symlinks, encrypted entries, duplicates, unexpected unsigned entries, and checks `os.path.commonpath([dest_dir, target]) == dest_dir`.
4. **Streaming Creation Limits & Decompression Bomb Protection:** Both backup creation (`create_system_backup`) and validation/restoration actively stream in 64 KB chunks via temporary disk files (preventing 512 MB Render memory spikes) and enforce identical 50 MB compressed, 250 MB actual uncompressed, 500-entry, 10 MB manifest, and 20.0x compression ratio ceilings. Every created backup passes full self-validation prior to atomic promotion and retention pruning.
5. **Complete Transactional Restoration, Truthful Rollback & Incident Preservation:** Validated archives unpack into an isolated staging directory; projects, datasets, shares, audit events, and telemetry snapshots are schema-validated before live mutation. Pre-commit disk and singleton rollback snapshots revert every modified target automatically on failure. `_rollback_directory` tracks all removal/write/size errors accurately: complete rollbacks emit `restore_failed_rollback_succeeded`, while any secondary rollback error emits `restore_failed_rollback_incomplete`, sets `recovery_required: true`, preserves recovery artifacts inside `recovery_incidents/<incident_id>/`, and awaits controlled administrator resolution. When separate directory overrides (`OPENDATALENS_PROJECTS_DIR` / `OPENDATALENS_SHARES_DIR`) are configured, two-phase rollback protects integrity while reporting `two_phase_rollback_cross_directory`.
6. **Graceful Filesystem Exception Mapping & Offloaded I/O:** Disk exhaustion (`errno.ENOSPC`) maps to HTTP 507 Insufficient Storage with `Retry-After: 60`. Read-only filesystems (`errno.EROFS`) map to HTTP 503 Service Unavailable with `Retry-After: 30`. Heavy archive restoration runs via `run_in_threadpool` off FastAPI's asyncio event loop.

---

## 13. Phase 8 Product Evolution & Guardrails

Building on the frozen Phase 7 security and disaster-recovery foundation:
- **Bounded Session Memory & Concurrency:** `session_store.py` enforces an LRU cap (`MAX_ACTIVE_SESSIONS = 25`) with bounded undo/redo (`MAX_HISTORY_SNAPSHOTS = 8`), and ML training runs behind `threading.Semaphore(2)` to fit Render 512 MB memory limits.
- **Threadpool Offloading & Streaming Limits:** Heavy tabular parsing, multi-format drift comparison, and `.odl` ZIP bundle import stream with chunked 25 MB caps (`HTTP 413`) and execute off the asyncio event loop via `run_in_threadpool`.
- **Expanded Analytics, AI & ML Capabilities:** Ranked Automated Statistical Insights + Python `.py` cleaning pipeline export (`quality_analyzer.py`/`cleaner.py`), Box Plot & grouped `color_by` visualizations (`chart_engine.py`), Dummy sanity baselines + K-Means 2D PCA clustering + live inference + single-row perturbation XAI (`ml_studio.py`/`evaluator.py`), and WCAG 2.2 AA accessible dialogs/controls (`globals.css`, modals, Copilot).
- **Future Extensibility:** [`backend/api/main.py`](file:///C:/Users/deepa/.gemini/antigravity/scratch/OpenDataLens/backend/api/main.py) retains optional hooks for `SENTRY_DSN` and `OTEL_EXPORTER_OTLP_ENDPOINT`, and `StorageManager` encapsulates directory resolution for S3/R2 integration.
