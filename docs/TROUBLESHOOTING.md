# OpenDataLens — Troubleshooting & Operational FAQ

This guide documents practical resolutions for common operational questions, connection behaviors, browser storage constraints, and data ingestion edge cases in OpenDataLens.

---

## 1. Backend Connectivity & Render Free-Tier Spin-Up

### Symptom: API shows "Waking Backend..." or initial requests take ~45–90 seconds
- **Technical Cause:** On Render's free tier, the backend web service spins down into an inactive sleep state after 15 minutes of zero inbound traffic. When a new user arrives, the container boots, loads the Python scientific stack (Pandas, Scikit-Learn, SciPy), and starts the FastAPI service.
- **Application Behavior:** OpenDataLens detects this state through client-side health checks (polling up to 75 seconds). It displays an amber banner: *"Waking up the backend. This may take up to 50 seconds on Render's free tier."*
- **Resolution:**
  - Allow 30–90 seconds for the container to initialize on deep sleep; once warm, health checks respond in under a second and the status badge turns green **API Online**.
  - **Your local data is safe:** Any dataset previously loaded into your browser workspace remains fully accessible via IndexedDB while the backend boots.

---

## 2. Dataset Ingestion & Upload Errors

### Error: "File size exceeds 25 MB limit"
- **Cause:** OpenDataLens enforces a hard 25 MB ceiling on uploaded payloads to preserve in-memory container stability on resource-constrained hosts.
- **Resolution:**
  - Pre-filter or downsample your dataset before uploading.
  - Remove unnecessary raw string or high-resolution text columns.
  - If using CSV, compress numerical precision (e.g. 6 decimal places instead of 16).

### Error: "The selected file is empty (0 bytes)"
- **Cause:** The selected file contains zero bytes on disk.
- **Resolution:** Verify that the file was exported correctly from your spreadsheet or data source and contains rows.

### Error: "Unsupported format"
- **Cause:** The file extension is not among the 9 supported ingestion formats.
- **Supported Formats:**
  - Delimited text: `.csv`, `.tsv`, `.txt`
  - Excel workbooks: `.xlsx`, `.xls`
  - JSON structures: `.json`, `.jsonl`
  - PDF tabular lines: `.pdf`
  - Static SQL DDL/INSERT statements: `.sql`
- **Resolution:** Convert proprietary formats (e.g. `.parquet`, `.feather`, `.dta`, `.sav`, `.sqlite`) to CSV or JSON before uploading.

### Error: "PDF contains no tabular lines or text layer"
- **Cause:** The uploaded PDF is a scanned image, photographed paper document, or contains only narrative paragraphs with no columnar alignment.
- **Resolution:** OpenDataLens uses a structured text-layer extractor. Scanned images require OCR preprocessing before tabular extraction. Upload the dataset as CSV or Excel.

---

## 3. Native Browser Persistence & Storage Quota

### Warning: "Storage quota reached. Dataset available in preview mode."
- **Technical Cause:** Browser vendors allocate a limited quota for origin storage (typically based on available client disk space). When uploading large multi-megabyte datasets repeatedly, IndexedDB may hit this boundary (`QuotaExceededError`).
- **Application Behavior:** OpenDataLens fails gracefully: it preserves dataset preview rows (up to 1,000 rows) and column schemas while omitting the full raw CSV text (`raw_csv_omitted_for_quota: true`).
- **Resolution:**
  1. Click **Options** (top-right navigation) → **Manage Workspaces**.
  2. Delete older, unused workspace snapshots to free browser storage.
  3. Export any important projects as `.json` backups before purging.

### Question: Is local browser persistence the same as cloud synchronization?
- **Answer:** **No.** OpenDataLens persists workspaces in your local browser engine via `IndexedDB` (`OpenDataLensDB`).
  - Workspaces survive page refreshes, tab closures, and offline browser sessions.
  - Workspaces **do not sync across different browsers, private windows, or separate devices**.
  - To transfer work between machines, use **Reports** → **Export Project Backup (.json)** and import it on the target machine.

---

## 4. Offline Functionality & Disconnection

### What works offline?
When disconnected from the network or backend:
- Viewing active dataset schemas, column statistics, and preview records.
- Creating and customizing interactive charts in the **Visual Analytics Studio** (`/visualize`).
- Exporting generated charts as SVG or PNG images.
- Switching between previously cached local workspaces.
- Exporting workspace definitions as JSON files.

### What requires an online connection?
- Training new machine learning models in **ML Studio** (requires the Python Scikit-Learn training engine).
- Streaming remote datasets from the Hugging Face Hub.
- Compiling executive multi-page PDF dossiers via ReportLab.
- Calculating server-side data cleaning actions.

---

## 5. Machine Learning & Model Training Issues

### Error: "Target column not found or invalid"
- **Cause:** The selected target feature was either dropped during cleaning or has only a single unique class.
- **Resolution:**
  - For classification tasks: Ensure the target column contains at least 2 distinct classes (e.g. `0` and `1`).
  - For regression tasks: Ensure the target column is numerical and has a non-zero variance.

### Warning: "High Cardinality Categorical Feature"
- **Cause:** A categorical feature contains hundreds of unique text values (e.g. user IDs, street addresses). One-hot encoding high-cardinality features causes severe memory expansion and dimensionality explosion.
- **Resolution:** In the **Data Quality Studio** (`/quality`), drop identifier columns before starting training.

---

## 6. Model Comparison & Data Drift Interpretation

### Question: What does a high PSI score (> 0.2) in Data Drift mean?
- **Answer:** A Population Stability Index (PSI) exceeding 0.2 indicates significant divergence between your baseline reference dataset and the target dataset.
- **Does this mean my model is broken?** Not necessarily. It means the feature distributions have shifted. You should review the specific drifted features in the drift chart and assess whether the model was trained on representative data.

### Notice: "Insufficient Data (N < 10)"
- **Cause:** One of the dataset partitions contains fewer than 10 records.
- **Resolution:** Statistical tests (KS-test, PSI) cannot compute reliable p-values or bin distributions over minuscule sample sizes. OpenDataLens marks these partitions as `Insufficient Data` rather than reporting a false "Stable" classification.

---

## 7. Recovering from an Inconsistent Browser State

If your browser workspace becomes unresponsive due to corrupted local storage:
1. Open the **Options** menu in the top-right header.
2. Click **Reset Workspace**.
3. Confirm the reset dialog.
4. The application will clear in-memory and local session pointers, generate a fresh cryptographic workspace token, and reload the interface to a clean initial state.

---

## 8. Disaster Recovery, Backup Signing & Persistent Storage

### Error: "Backup creation/restoration is disabled: OPENDATALENS_SECRET_KEY must be configured with at least 32 random bytes" (HTTP 503)
- **Cause:** The server operates fail-closed when `OPENDATALENS_SECRET_KEY` is missing, shorter than 32 random bytes (64 hex chars), low-entropy, or set to an exposed placeholder/legacy string.
- **Resolution:** Generate a cryptographically random secret (`openssl rand -hex 32` or `python -c "import secrets; print(secrets.token_urlsafe(32))"`) and set `OPENDATALENS_SECRET_KEY` in your backend environment variables. The rest of the application remains operational while backups are disabled.

### Error: "Archive integrity verification failed: invalid, forged, or untrusted HMAC signature" (HTTP 400)
- **Cause:** The uploaded archive was modified, signed with a different `OPENDATALENS_SECRET_KEY`, or generated with the legacy insecure fallback key from earlier Phase 7.5 builds.
- **Resolution:** Legacy fallback-signed archives are intentionally rejected with no bypass. Configure a strong `OPENDATALENS_SECRET_KEY` and generate a fresh trusted backup snapshot via `/admin` &rarr; **Disaster Recovery** &rarr; **Create Backup Snapshot**.

### Notice: Storage Mount Status shows `ephemeral_container` or `configured_unverified`
- **Cause:** Either `OPENDATALENS_STORAGE_DIR` is not mounted to a Render Persistent Disk, or cross-restart durability has not yet been verified via an operator restart test.
- **Resolution:** See [docs/DISASTER_RECOVERY.md](DISASTER_RECOVERY.md) Runbook 4 for mounting a persistent disk on Render and running a restart verification test before relying on server-side disk persistence.

### Alert: "Recovery Required — Incomplete Restoration Rollback Detected" (`inc_*`)
- **Cause:** A restoration commit failed AND a secondary filesystem/permission error prevented automated rollback from completing cleanly. OpenDataLens intentionally preserves the pre-restore recovery snapshot on disk instead of deleting it.
- **Resolution:** Check disk capacity & permissions via `/admin` &rarr; **Disaster Recovery**, recover clean state from the preserved incident snapshot or latest valid backup archive, and then click **Confirm Resolved & Cleanup Snapshot** (Runbook 6 in [docs/DISASTER_RECOVERY.md](DISASTER_RECOVERY.md)).
