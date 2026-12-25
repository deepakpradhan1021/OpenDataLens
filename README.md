# OpenDataLens — AI-Powered Dataset Explorer & Model Evaluation Platform

<div align="center">

[![Vercel Deployment](https://img.shields.io/badge/Vercel-Live%20App-000000?style=for-the-badge&logo=vercel&logoColor=white)](https://opendatalens-app.vercel.app)
[![Render Backend](https://img.shields.io/badge/Render-Live%20API-46E3B7?style=for-the-badge&logo=render&logoColor=black)](https://opendatalens.onrender.com/docs)
[![Pytest Suite](https://img.shields.io/badge/Pytest-290%20Passed%20(100%25)-10B981?style=for-the-badge&logo=pytest&logoColor=white)](tests/)
[![Playwright E2E](https://img.shields.io/badge/Playwright-68%20Chromium%20%2B%2011%20Mobile%20Passed-45BA4B?style=for-the-badge&logo=playwright&logoColor=white)](frontend/tests/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=for-the-badge)](LICENSE)

**An enterprise-grade, guest-first machine learning workbench and automated dataset evaluation platform.**  
*Discover, profile, transform, visualize, evaluate, explain, and benchmark machine learning models with zero data leakage.*

[**Live Web Application**](https://opendatalens-app.vercel.app) • [**Architecture Specs**](docs/ARCHITECTURE.md) • [**REST API Reference**](docs/API.md) • [**Disaster Recovery**](docs/DISASTER_RECOVERY.md) • [**Monitoring Guide**](docs/MONITORING.md) • [**Developer Guide**](docs/DEVELOPMENT.md) • [**Troubleshooting**](docs/TROUBLESHOOTING.md) • [**Swagger UI**](https://opendatalens.onrender.com/docs)

</div>

---

> [!NOTE]
> **Guest-First & Zero-Cloud Persistence:** OpenDataLens requires zero account creation or subscription fees. Workspaces persist privately in your browser via native **IndexedDB** (`OpenDataLensDB`). Datasets and workflows survive page refreshes, tab restarts, and network disconnects.

---

## 1. Highlights & Core Capabilities

| Capability | Technical Implementation | Highlights |
| :--- | :--- | :--- |
| **Native Browser Persistence** | Native `IndexedDB` (`OpenDataLensDB` v1) with 6 object stores | Automatic debounced background autosave (1,000ms), offline recovery, storage quota tracking, workspace switching, and JSON backup import/export. |
| **Production Telemetry & Monitoring** | Zero-dependency in-memory circular ring buffer (`core/telemetry.py`) | Linux `/proc/self/status` RSS memory tracking, CPU %, latency percentiles (min, avg, p50, p90, p95, p99, max), and constant-time HMAC admin portal (`/admin`). |
| **Disaster Recovery & Storage Resilience** | `StorageManager` & `BackupManager` (`core/storage_manager.py`) | Fail-closed HMAC-SHA256 `.odlbkp.zip` signing (`OPENDATALENS_SECRET_KEY`), Zip-Slip/bomb defenses, transactional two-phase rollback restoration (projects, shares, audit logs, telemetry), truthful storage mount classification, and client multi-workspace JSON recovery. |
| **Responsive Modern Navigation** | Streamlined 5-tab primary nav with "More" dropdown & drawer | 5 core destinations (`Dashboard`, `Explorer`, `Visualize`, `Quality`, `Reports`), child-route highlighting, unified options menu, and mobile drawer. |
| **Multi-Format Ingestion** | `pandas`, `openpyxl`, `pypdf`, and offline AST SQL parser | Delimited text (.csv, .tsv, .txt), Excel (.xlsx, .xls), JSON (.json, .jsonl), PDF tabular lines (.pdf), and static SQL statements (.sql) up to 25 MB. |
| **Data Quality & Cleaning Studio** | `core/cleaner.py` & `core/quality_analyzer.py` | Missing value imputation, deduplication, type casting, outlier removal (IQR/Z-Score), deterministic sorting, text normalization, datetime extraction, rare-category grouping, ranked Statistical Insights (correlation vs causation), `.py` cleaning script export, and bounded 8-snapshot undo/redo. |
| **Interactive Multi-Chart Studio** | Recharts & SVG responsive visualization engine (`/visualize`) | 9 chart architectures (Bar/Grouped Bar, Line, Area, Scatter, Donut, Pie, Continuous-Bin Histogram, Box Plot, and 2D Correlation Heatmap) with saved presets, min/max & keyword filtering, and offline rendering. |
| **Leak-Free Machine Learning** | Stratified K-Fold / K-Fold CV with `ColumnTransformer` | Zero data leakage with `DummyClassifier`/`DummyRegressor` sanity baselines, optional class balancing, pre-training guardrails, K-Means 2D PCA clustering, live What-If inference, and `Semaphore(2)` memory bounds. |
| **Explainable AI (XAI)** | `sklearn.inspection.permutation_importance` & local perturbation | Permutation Feature Importance, native linear/tree feature mapping, single-row perturbation attribution, confusion matrix, ROC/PR metrics, and collinearity disclosure. |
| **On-Demand Data Drift** | Two-sample Kolmogorov-Smirnov (`scipy.stats.ks_2samp`) & PSI | Population Stability Index (PSI), distribution shift charts, and categorical Total Variation Distance (TVD). |
| **Multi-Format Dossier Export** | OpenPyXL multi-sheet workbooks & ReportLab `NumberedCanvas` PDF | 6-sheet Excel audit dossiers, executive publication-ready PDF reports, serialized `.joblib` model binaries, and portable `.odl` zip packages. |
| **Cryptographic Sharing Engine** | URL tokens with optional SHA-256 password & TTL | Public read-only report view (`/share/[token]`), configurable expiration (24h/7d/30d/permanent), instant revocation, zero credential exposure. |
| **Deterministic AI Copilot** | Metadata-first privacy with human-in-the-loop action approval | Conversational data analysis, prompt injection defense, non-destructive preview diffs, and reversible 1-click execution. |

---

## 2. System Architecture

```mermaid
flowchart TD
    subgraph Frontend["Frontend — Next.js 16 App Router (Vercel)"]
        UI["Emerald Responsive UI"]
        IDB["OpenDataLensDB (IndexedDB v1)"]
        SYNC["WorkspaceSync (FIFO Promise Queue)"]
        PAGES["Core Pages (/dashboard, /explorer, /quality, /visualize, etc.)"]
    end

    subgraph Backend["Backend — Python FastAPI Microservice (Render)"]
        API["FastAPI REST Router (/api)"]
        STORE["SessionStore (In-Memory UUID & TTL)"]
        TELEMETRY["In-Memory Telemetry & Latency percentiles"]
        ML_ENGINE["Leak-Free ML Studio & XAI Evaluator"]
        CLEAN_ENGINE["Data Cleaning & Checkpoint Engine"]
    end

    PAGES <--> SYNC
    SYNC <--> IDB
    PAGES -->|REST with X-Session-ID| API
    API --> STORE
    API --> TELEMETRY
    API --> ML_ENGINE
    API --> CLEAN_ENGINE
```

For complete architecture diagrams and sequence workflows, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## 3. Supported File Formats & Ingestion Guardrails

OpenDataLens supports 9 structured data formats with strict client and server guardrails:

| Format | Extensions | Engine | Security & Limits |
| :--- | :--- | :--- | :--- |
| **Delimited Text** | `.csv`, `.tsv`, `.txt` | Pandas | Auto-sniffs comma, tab, semicolon, pipe; auto-encodes UTF-8 / Latin-1; 25 MB max. |
| **Excel Workbooks** | `.xlsx`, `.xls` | OpenPyXL | Loaded with `data_only=True` to prevent macro/formula execution; auto-selects primary sheet. |
| **Structured JSON** | `.json`, `.jsonl` | Python stdlib | Parses record arrays, Pandas split dictionaries, nested tabular keys, and line-delimited streams. |
| **PDF Tables** | `.pdf` | PyPDF | Structured text-layer columnar line extraction; scanned/image PDFs safely rejected. |
| **Static SQL Dumps** | `.sql` | Custom AST | Offline parser for `CREATE TABLE` and `INSERT INTO`; destructive SQL commands (`DROP`, `ALTER`, `GRANT`, `SHUTDOWN`) rejected. |

---

## 4. Workflows & Platform Pages

### 1. Dashboard (`/dashboard`)
Workspace overview, active dataset summary, recent session metrics, and quick navigation.

### 2. Dataset Explorer (`/explorer`)
Drag-and-drop ingestion of 9 formats, live schema and data type inference, search and streaming of public Hugging Face datasets, and instant mounting of 6 curated benchmarks.

### 3. Data Quality Studio (`/quality`)
Comprehensive completeness & health scoring, duplicate detection, Pearson/Spearman/Cramér's V correlations, ranked Automated Statistical Insights, missing-value imputation, text normalization, datetime decomposition, rare-category grouping, outlier clipping, deterministic sorting, reproducible `.py` cleaning pipeline export, and bounded 8-snapshot undo/redo checkpoints.

### 4. Visual Analytics Studio (`/visualize`)
9 interactive chart types (Bar/Grouped Bar, Line, Area, Scatter, Donut, Pie, Continuous-Bin Histogram, Box Plot, 2D Correlation Heatmap) with debounced server filters, saved chart presets (`IndexedDB`), and SVG/PNG exports. Works offline on cached records.

### 5. ML Studio (`/studio`)
Automated model training (Random Forest, Gradient Boosting, Extra Trees, Logistic Regression, Ridge) paired with `DummyClassifier`/`DummyRegressor` sanity baselines, fold-isolated preprocessing, K-Fold cross-validation, K-Means 2D PCA clustering, live single-row inference, and downloadable `.joblib` model binaries.

### 6. Model Comparison (`/comparison`)
Multi-model tournament scoreboard, cross-validation metric comparisons (Accuracy, ROC-AUC, PR-AUC, F1, Log Loss, RMSE, R²), permutation + native weights XAI, single-row perturbation explainability, confusion matrices, and residual diagnostics.

### 7. Data Drift Monitor (`/drift`)
On-demand statistical comparison between dataset partitions or an uploaded target file using the Population Stability Index (PSI), Kolmogorov-Smirnov test, and Total Variation Distance.

### 8. Reports & Project Hub (`/reports`)
Multi-tab Excel workbooks, executive PDF reports with `NumberedCanvas` page counts, JSON project backups, and cryptographic public share links.

### 9. Admin Telemetry Portal (`/admin`)
Real-time container RSS memory gauge, CPU utilization, latency percentiles (min, avg, p50, p90, p95, p99, max), and status code distributions with constant-time HMAC key validation.

---

## 5. Local Development Quickstart

### Prerequisites
- **Python**: 3.10, 3.11, 3.12, or 3.13
- **Node.js**: 18.x, 20.x, or 22.x
- **Git**

### 1. Clone & Setup Backend
```bash
git clone https://github.com/deepakpradhan1021/OpenDataLens.git
cd OpenDataLens

# Create virtual environment
python -m venv .venv

# Activate environment (Windows)
.venv\Scripts\activate
# Activate environment (macOS / Linux)
source .venv/bin/activate

# Install dependencies
pip install -r backend/requirements.txt
pip install pytest pytest-asyncio httpx

# Start backend service
python backend/run_server.py
```
*Backend runs on `http://localhost:8000`. Swagger API docs at `http://localhost:8000/docs`.*

### 2. Setup Frontend
```bash
# In a new terminal
cd OpenDataLens/frontend
npm install
npm run dev
```
*Frontend runs on `http://localhost:3000`.*

For detailed setup instructions, troubleshooting, and environment configuration, see [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

---

## 6. Verification & Automated Test Suites

OpenDataLens enforces quality gates across the entire platform:

### Backend Pytest Suite (290 Tests)
```bash
python -m pytest tests/ -q
```

### Non-Destructive Disaster Recovery Drill
```bash
python scripts/recovery_drill.py
```

### Frontend Playwright Suites (68 Chromium Local Tests across 8 Suites + 11 Mobile Chrome Tests + 3 Live Audit Tests)
```bash
cd frontend

# Onboarding tour, help center & focus accessibility (16 tests)
npx playwright test tests/onboarding-and-help.spec.ts --project=chromium

# Header navigation & responsive viewports across 6 breakpoints (11 tests)
npx playwright test tests/header-navigation.spec.ts --project=chromium

# IndexedDB persistence & offline consistency (10 tests)
npx playwright test tests/offline-consistency.spec.ts --project=chromium

# End-to-end integration flows (11 tests)
npx playwright test tests/e2e.spec.ts --project=chromium

# Phase 8 UX, RetroDock scoping, Explorer search/pagination & WCAG 2.2 AA accessibility (6 tests)
npx playwright test tests/phase8-ux.spec.ts --project=chromium

# Administrative monitoring & audit log portal (3 tests)
npx playwright test tests/admin-monitoring.spec.ts --project=chromium

# Storage durability, backup lifecycle, session key advisory & recovery controls (9 tests Chromium; 9 tests mobile-chrome)
npx playwright test tests/disaster-recovery.spec.ts --project=chromium --project=mobile-chrome

# Phase 9 full 12-journey product completion & mobile overflow suite (2 tests Chromium; 2 tests mobile-chrome)
npx playwright test tests/phase9-full-journey.spec.ts --project=chromium --project=mobile-chrome

# Live production user journey verification against deployed URLs (4 tests)
npx playwright test tests/live-audit.spec.ts --project=chromium
```

### Static Analysis, Dependency Security & Build Verification
```bash
cd frontend
npm audit --omit=dev  # 0 production vulnerabilities
npm audit             # 0 total vulnerabilities (Next.js 16.5.2, React 19.3.1, axios 1.23.0, PostCSS 8.5.35)
npm run lint          # ESLint 9 flat config: 0 warnings, 0 errors
npx tsc --noEmit      # 0 TypeScript type errors
npm run build         # All 16 app, sitemap, robots, icon & OG routes compiled cleanly with Next.js 16.5.2 Turbopack
```

---

## 7. Native Browser Persistence & Offline Parity

OpenDataLens uses native `IndexedDB` (`OpenDataLensDB`) for client-side storage:
- **Workspaces:** Metadata, timestamps, dataset rows, and cleaning history survive browser refreshes and tab restarts.
- **Offline Analytics:** Exploring datasets and rendering interactive charts works seamlessly when disconnected.
- **Storage Quota Degradation:** If browser storage quota is exhausted, OpenDataLens safely degrades to preview mode (`raw_csv_omitted_for_quota: true`) to protect application responsiveness.
- **Privacy Notice:** Browser storage is strictly local to your machine. It does not synchronize across separate devices.

---

## 8. Technical Disclosures & Known Limitations

- **Render Free-Tier Spin-Up & Ephemeral Disk:** The live backend on Render's free tier sleeps after 15 minutes of inactivity (typical cold start 30–90s while booting Scikit-Learn/Pandas; <1s once warm) and uses an ephemeral container filesystem (`ephemeral_container`) unless a Render Persistent Disk is attached and verified via restart testing. Always download signed `.odlbkp.zip` backups and client IndexedDB JSON / `.odl` bundles off-host.
- **Manual On-Demand Backups (Opt-In Off-Site Encryption Ready):** Automated scheduled backups remain disabled by default (`scheduled_backups_enabled: false`). A zero-trust encrypted off-site workflow ([`.github/workflows/offsite-backup.yml`](.github/workflows/offsite-backup.yml)) supports confirmed manual `workflow_dispatch` runs (`CONFIRM` + `OFFSITE_S3_REGION`) while scheduled runs stay inert until `ENABLE_OFFSITE_BACKUP=true` and private S3/R2 + `age` secrets are configured.
- **On-Demand Drift Detection:** The Data Drift engine is an on-demand audit tool for comparing static partitions or uploaded files; it is not a real-time streaming daemon.
- **Collinear Features & Permutation Importance:** Permutation importance measures marginal drop in validation score. In datasets with highly correlated features, predictive weight may be shared between redundant columns.

For troubleshooting steps, maintenance checklists, and disaster recovery runbooks, refer to [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) and [docs/DISASTER_RECOVERY.md](docs/DISASTER_RECOVERY.md).

---

## 9. Release Status & Evolution Summary

- **Phase 7 Baseline (`f312238`, Frozen):** Security hardening, Next.js 16.5.2 / React 19.3.1 upgrade, fail-closed `OPENDATALENS_SECRET_KEY` backups, truthful storage classification (`ephemeral_container` on Render Free Tier), telemetry/audit logging, and opt-in `age`-encrypted off-site backup readiness.
- **Phase 8 Product Evolution (`feat/phase-8-product-evolution`, Phases 8.0–8.9 Complete):**
  - Exploratory intelligence & cleaning (correlations, ranked statistical insights, 6 new cleaning operations, Python script export, paginated/threadpooled multi-format ingestion).
  - Real BYOK + heuristic AI Copilot with safe Markdown table rendering, `byok_warning` transparency, OpenRouter support, and normalized tool aliases.
  - Box Plot & grouped `color_by` charts, multi-format drift comparison, PDF/HTML embedded Matplotlib chart reports, and formula-safe Excel exports.
  - Dummy sanity baselines, imbalance weighting, pre-training guardrails, K-Means + 2D PCA clustering, live What-If inference, and perturbation XAI.
  - Saved project rename/duplicate/search, share link revocation, `/share/*` layout isolation, streamed 25 MB upload bounds, bounded 25-session LRU + `Semaphore(2)` training gate, and WCAG 2.2 AA accessibility upgrades.
- **Phase 9 & Phase 10 Launch (`feat/phase-9-final-product-readiness` -> `main`, `v1.0.0` Production Release):**
  - Session fixation closure (`/api/sessions/init` rejects unsigned existing IDs), `PATCH` CORS support, strict project/share ownership guards, fail-closed share revocation, bounded LRU & redo snapshots, formula-safe `.xlsx`/`.csv` downloads (preserving raw `/reports/dataset-csv`), and ML/Drift/Cleaner edge-case hardening (`290` Pytest tests passed).
  - Studio training completion card fix (`100% Complete` + explicit CTA), Explorer signed-key IndexedDB flush ordering, deep-merge offline sync, SEO (`icon.svg`, `robots.txt`, `sitemap.xml`, OpenGraph image, branded 404 page), truthful footer storage/support disclosures, 5-viewport (`320×700`..`1920×1080`) verification (`68` Chromium + `11` Mobile Chrome Playwright tests passed), and `axios@1.23.0` (`0` vulnerabilities).
- **Operator-Pending Infrastructure Items (Separate from Code):** Enabling paid Render Persistent Disk verification (`OPENDATALENS_VERIFIED_PERSISTENT_STORAGE=true`), configuring independent `SESSION_SECRET` / `OPENDATALENS_SECRET_KEY` / `OPENDATALENS_ADMIN_KEY` if unconfigured in Render Dashboard, and completing an authenticated manual off-site R2/S3 backup upload + restore drill before enabling `ENABLE_OFFSITE_BACKUP`.

---

## 10. License & Contributing

Distributed under the MIT License. See [LICENSE](LICENSE) for details.  
Contributions, bug reports, and suggestions are welcome! Please follow our [PR Guidelines](.github/PULL_REQUEST_TEMPLATE.md).
