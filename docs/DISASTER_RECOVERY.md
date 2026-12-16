# OpenDataLens — Disaster Recovery & Persistent Storage Runbook

> **Version:** 1.0.0 (Phase 7.5 Production Release)  
> **Classification:** Production Reliability, Storage Resilience & Disaster Recovery

---

## 1. Executive Summary & Recovery Objectives

OpenDataLens employs a **defense-in-depth, dual-layer persistence architecture** designed for zero-cloud database overhead, strict user privacy, and container filesystem resiliency.

- **Client Layer (Browser-Local):** Zero-cloud, instant IndexedDB persistence (`OpenDataLensDB`) for guest sessions, keeping data on the user's device.
- **Server Layer (Container / Mount):** Thread-safe, atomic file persistence (`core/storage_manager.py`) for projects, shares, audit trails, and automated Disaster Recovery (DR) snapshots.

### Operational Recovery Objectives

| Metric | Target | Realized Implementation |
| :--- | :--- | :--- |
| **Recovery Point Objective (RPO)** | Continuous (Client) / Snapshot-based (Server) | Client saves on every transformation; server DR archive contains all active projects, shares, audit logs, and telemetry. |
| **Recovery Time Objective (RTO)** | < 10 seconds | Atomic unpack, staging verification, and replacement takes < 2.5s for typical workspaces. |
| **Max Archive Size** | 50 MB compressed | Enforced at API layer and decompression engine. |
| **Max Uncompressed Ratio** | 20.0x | Strict zip-bomb / memory-exhaustion defense. |
| **Security Verification** | HMAC-SHA256 Signed Manifest | Constant-time comparison ensures tamper detection. |

---

## 2. Disaster Recovery Architecture

```
OpenDataLens Production Environment
│
├── Client-Side Resilience (IndexedDB: OpenDataLensDB)
│   ├── exportAllWorkspacesBackup() -> .json payload
│   └── restoreAllWorkspacesBackup() <- atomic store merge
│
└── Server-Side Resilience (core/storage_manager.py & core/backup_manager.py)
    ├── Storage Directory Structure:
    │   ├── /storage/projects/        <- Saved projects (.json metadata + .parquet/.csv data)
    │   ├── /storage/shares/          <- Argon2id hashed public share snapshots (.json)
    │   └── /storage/backups/         <- Retained DR archives (.odlbkp.zip)
    │
    └── System Backup Archive (.odlbkp.zip):
        ├── projects/*                <- Full project payloads
        ├── shares/*                  <- Active share records
        ├── audit/audit_trail.json    <- In-memory audit trail snapshot
        ├── telemetry/telemetry_snapshot.json <- Operational metrics snapshot
        └── manifest.json             <- Signed catalog with per-file SHA-256 hashes
```

---

## 3. Archive Anatomy & Integrity Verification

Every Disaster Recovery backup is a compressed ZIP archive (`.odlbkp.zip` or `.zip`) with a signed root `manifest.json`.

### `manifest.json` Structure

```json
{
  "manifest": {
    "backup_id": "3b9a1c2d-4e5f-6a7b-8c9d-0e1f2a3b4c5d",
    "created_at": "2026-11-24T10:00:00.000000+00:00",
    "version": "1.0.0",
    "platform": "OpenDataLens SaaS",
    "note": "Pre-deployment production snapshot",
    "counts": {
      "projects": 5,
      "shares": 3,
      "audit_events": 84,
      "total_files": 12
    },
    "files": {
      "projects/abc-123.json": {
        "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "size_bytes": 4096
      },
      "audit/audit_trail.json": {
        "sha256": "4b227777d4dd1fc61c6f884f48641d02b4d121d3fd328cb08b5531fcacdabf8a",
        "size_bytes": 12450
      }
    }
  },
  "signature": "3f98c0b2d6a...<HMAC-SHA256 hex digest>"
}
```

### Tamper-Proof Signature Verification & Signing Configuration
- **Canonical Key Configuration:** Manifests are signed using HMAC-SHA256 with the server master key configured via **`OPENDATALENS_SECRET_KEY`** (`>= 32` random bytes, or 64+ hex characters via `openssl rand -hex 32` / `secrets.token_urlsafe(32)`).
- **Fail-Closed Security:** There is **no hard-coded fallback secret**. If `OPENDATALENS_SECRET_KEY` is missing, weak, low-entropy, or matches known exposed defaults, the application remains operational for analytics while backup creation and restoration fail closed (`HTTP 503`).
- **Legacy Backup Compatibility:** Any archive signed with the publicly exposed pre-7.5.1 default key is treated as **untrusted and rejected** (`HTTP 400`). There is no legacy bypass. After setting a secure `OPENDATALENS_SECRET_KEY`, generate a fresh trusted backup snapshot immediately.
- **Verification:** Signatures are validated with `hmac.compare_digest` and strict manifest schema validation before any archive contents or catalog entries are trusted.

---

## 4. Security, Validation & Transactional Recovery

### 1. Strict Archive Validation & Anti-Zip-Slip Protection
All archive members are validated prior to extraction:
- **Path Safety (`validate_safe_zip_entry`):** Rejects backslashes (`\`), null bytes, leading slashes (`/`), drive colons (`:`), hidden files (`.`), and traversal tokens (`..`), verifying `os.path.commonpath([dest_dir, target_path]) == dest_dir`.
- **Entry & Extension Allowlist:** Only `manifest.json`, `audit/audit_trail.json`, `telemetry/telemetry_snapshot.json`, `projects/<id>.(json|parquet|csv)`, and `shares/<token>.json` are permitted.
- **Archive Integrity:** Rejects duplicate entries, directory entries, encrypted entries, symbolic links, missing manifest files, and unexpected unsigned files not covered by the signed manifest.
- **Per-File Verification:** Validates exact byte length and SHA-256 checksum for every member.

### 2. Streaming Decompression Bomb Defenses
- **Compressed upload limit:** Max 50 MB enforced in chunked streaming reads (HTTP `413` if exceeded).
- **Uncompressed extraction limit:** Max 250 MB total uncompressed size enforced during active stream decompression (preventing spoofed ZIP headers).
- **Ratio check:** Any archive exceeding 20.0x uncompressed-to-compressed ratio (above 64 KB) is aborted immediately.
- **Entry ceiling:** Max 500 member files per archive.

### 3. Complete Component Restoration & Transactional Rollback
- **Restored Components:** Restores **projects and associated datasets** (`.json`, `.parquet`, `.csv`), **share snapshots**, **chronological deduplicated audit log records**, and **versioned operational telemetry** (status distribution, route metrics, latency samples, event counters, and last health check timestamp). Missing optional audit/telemetry files in minimal archives are handled safely.
- **Two Restoration Modes:**
  - `preserve_existing=true` (Merge): Atomically writes archived projects/shares and merges deduplicated audit events and telemetry counters with existing live data.
  - `preserve_existing=false` (Clean Replace): Atomically writes all verified backup payloads, removes stale entries/events not present in the archive, and replaces restored audit/telemetry state.
- **Two-Phase Commit & Rollback:** Staging extracts into an isolated temporary directory and validates all JSON schemas, DataFrames, audit records, and telemetry before live state is touched. Pre-commit disk and singleton snapshots are captured prior to writes; if any step fails, all modified project files, share files, audit events, and telemetry counters roll back cleanly to pre-transaction state.
- **Directory Override Caveat:** If `OPENDATALENS_PROJECTS_DIR` or `OPENDATALENS_SHARES_DIR` point outside `OPENDATALENS_STORAGE_DIR` (separate mount points), single-syscall directory rename cannot be atomic across mounts; two-phase rollback protects integrity and `atomicity_scope` reports `two_phase_rollback_cross_directory`.

---

## 5. Administrative Operational Runbooks

### Runbook 1: Creating an On-Demand Backup Snapshot

#### Option A: Via Admin Portal UI
1. Navigate to `https://opendatalens-app.vercel.app/admin`.
2. Authenticate using your `OPENDATALENS_ADMIN_KEY`.
3. Switch to the **Disaster Recovery** tab.
4. Enter an optional reason/note in the note field.
5. Click **Create Backup Snapshot**.
6. The archive is created on the server and listed in the **Available Backups Inventory**.

#### Option B: Via REST API
```bash
curl -X POST "https://opendatalens.onrender.com/api/admin/backup/create?note=PreReleaseSnapshot" \
  -H "X-Admin-Key: $OPENDATALENS_ADMIN_KEY"
```

---

### Runbook 2: Downloading Disaster Recovery Archives

#### Option A: Via Admin Portal UI
1. In the **Available Backups Inventory** table, click **Download** next to any archive.
2. The browser immediately downloads the `.odlbkp.zip` bundle.

#### Option B: Via REST API
```bash
# Download latest backup
curl -o opendatalens_backup.zip "https://opendatalens.onrender.com/api/admin/backup/download" \
  -H "X-Admin-Key: $OPENDATALENS_ADMIN_KEY"

# Download specific backup by filename
curl -o backup_20261124.zip "https://opendatalens.onrender.com/api/admin/backup/download?filename=opendatalens_backup_20261124_093000_a1b2c3d4.odlbkp.zip" \
  -H "X-Admin-Key: $OPENDATALENS_ADMIN_KEY"
```

---

### Runbook 3: Restoring System State from a Backup

#### Option A: Via Admin Portal UI
1. In the **Disaster Recovery** tab, locate **Restore Server from Backup Archive**.
2. Click **Select Archive File (.odlbkp.zip)** and choose your backup archive.
3. Confirm the modal prompt.
4. The system unpacks into staging, verifies all checksums, atomically updates `/storage`, and logs an `admin_backup_restore` audit event.

#### Option B: Via REST API
```bash
curl -X POST "https://opendatalens.onrender.com/api/admin/backup/restore?preserve_existing=true" \
  -H "X-Admin-Key: $OPENDATALENS_ADMIN_KEY" \
  -F "file=@opendatalens_backup.zip;type=application/zip"
```

---

### Runbook 4: Render Ephemeral Container Cold-Start & Persistent Disk Verification

#### Understanding Render Disk Behavior & Storage Classification
On the Render Free Tier, the container filesystem is ephemeral. Container restarts, spin-downs, or redeployments re-initialize container-local `/storage` from the image baseline.

`StorageManager.check_storage_health()` exposes three truthful durability classifications:
1. **`ephemeral_container`**: Default container/workspace path (`./storage`) or Render runtime without a mounted external volume. Data does **not** survive container restarts.
2. **`configured_unverified`**: `OPENDATALENS_STORAGE_DIR` is configured and writable, **but cross-restart durability has not yet been verified**. Setting an environment variable alone does not guarantee persistent volume mounting.
3. **`verified_persistent`**: Custom mount path is configured, writable, and attested via `OPENDATALENS_VERIFIED_PERSISTENT_STORAGE=true` (or an operator-verified `.persistent_volume_verified` marker) after passing a restart persistence test.

#### Mounting & Verifying a Persistent Volume on Render
Note: Render Persistent Disks require a paid Render instance plan (free tier containers do not support attached disks). Where a persistent disk plan is active:
1. In your Render Dashboard, navigate to your OpenDataLens Web Service.
2. Go to **Disks** &rarr; **Add Disk** (Name: `opendatalens-data`, Mount Path: `/data`).
3. Set `OPENDATALENS_STORAGE_DIR=/data` and `OPENDATALENS_SECRET_KEY=<32+ byte secret>` under **Environment**.
4. Deploy and run the **Operator Restart Verification Procedure**:
   - Create a non-destructive project or backup snapshot on the deployed service (`POST /api/admin/backup/create`).
   - Trigger an approved service restart/redeploy from the Render dashboard.
   - Re-check `GET /api/admin/storage/health` and `GET /api/admin/backup/status` to confirm the saved project/backup survived.
   - Only after confirming survival across restart, set `OPENDATALENS_VERIFIED_PERSISTENT_STORAGE=true`.

> [!NOTE]
> **Production Verification Status:** Live Render Free Tier runs ephemeral container storage (`ephemeral_container`); cross-restart persistent disk verification against production remains **PENDING** until a persistent disk is provisioned and tested by the operator.

---

### Runbook 5: Browser-Local Multi-Workspace Recovery

For users operating strictly in guest mode without server accounts:
1. Navigate to `/admin` &rarr; **Disaster Recovery** &rarr; **Client IndexedDB Workspaces**.
2. Click **Export All Workspaces (.json)** to generate a client-side recovery file.
3. On another device or in a private window, click **Restore Workspaces JSON** and upload the file.
4. All client workspaces, transformation histories, and model results are restored immediately.

---

### Runbook 6: Incomplete Rollback Escalation & Recovery Incident Cleanup

If a transactional restoration fails and a secondary rollback error occurs (`recovery_status: "restore_failed_rollback_incomplete"`, `recovery_required: true`):
1. **Automated Preservation:** OpenDataLens moves the pre-transaction rollback snapshot to `recovery_incidents/<incident_id>/` and refuses to auto-delete it during retention pruning or cleanup.
2. **Admin Visibility:** `/admin` displays a **Recovery Required — Incomplete Restoration Rollback Detected** alert banner with the safe `incident_id` and `next_action`.
3. **Operator Recovery Steps:**
   - Check disk space and directory write permissions on `/api/admin/storage/health`.
   - Restore clean state from the preserved snapshot (`projects/`, `shares/`) or your latest verified `.odlbkp.zip` archive.
   - Once data consistency is confirmed, resolve and clean up the incident via the Admin UI button (**Confirm Resolved & Cleanup Snapshot**) or API:
     ```bash
     curl -X POST "https://opendatalens.onrender.com/api/admin/backup/recovery-incidents/inc_xxxxxxxxxxxx/resolve?cleanup_snapshot=true" \
       -H "X-Admin-Key: $OPENDATALENS_ADMIN_KEY"
     ```

---

## 6. Scheduled Off-Site Encrypted Backup Readiness & Retention

- **Local Retention Policy:** Retains up to **5** recent validated `.odlbkp.zip` archives on backend storage. The newest valid recovery point and any archive currently locked in download/restoration (`protect_archive`) are never pruned. Failed backup creation never deletes previous valid backups.
- **Current Schedule Mode:** `manual_on_demand` (`scheduled_backups_enabled: false`). OpenDataLens does **not** run a background scheduler daemon inside the Render container.
- **Private Encrypted Off-Site Workflow (`.github/workflows/offsite-backup.yml`):** Ready for opt-in activation using **client-side `age` encryption** and private **S3 / Cloudflare R2** object storage (never uploaded to GitHub Repos, Releases, or Actions Artifacts).
  - **Manual Test vs. Scheduled Runs:**
    - **Scheduled (`schedule`):** Strictly inert unless GitHub repository variable `ENABLE_OFFSITE_BACKUP=true` is explicitly set.
    - **Manual (`workflow_dispatch`):** Can be executed manually **while `ENABLE_OFFSITE_BACKUP` remains `false`**, provided the operator enters deliberate confirmation input `confirm_offsite_backup: CONFIRM` and all required destination/signing secrets are configured.
  - **Required Configuration:** Repository variables **`OFFSITE_S3_REGION`** (`auto` for Cloudflare R2, or the actual AWS bucket region e.g. `us-east-1` for AWS S3, applied to every AWS CLI operation via `AWS_DEFAULT_REGION`), optional `OFFSITE_RETENTION_COUNT=14`, and opt-in `ENABLE_OFFSITE_BACKUP=true` (for daily cron only); plus protected secrets `BACKEND_BASE_URL` (`https://`), `OPENDATALENS_ADMIN_KEY`, `BACKUP_AGE_PUBLIC_KEY` (`age1...`), `OFFSITE_S3_BUCKET`, optional `OFFSITE_S3_ENDPOINT` (`https://`), `OFFSITE_ACCESS_KEY_ID`, and `OFFSITE_SECRET_ACCESS_KEY`.
  - **Runner Safety & Independent Keys:** Returns `.odlbkp.zip` filenames are strictly validated (`^opendatalens_backup_[0-9]{8}_[0-9]{6}_[a-f0-9]{8}\.odlbkp\.zip$`), AWS CLI flags/endpoints are array-quoted without shell word-splitting, uploads remain private, and runner temporary files undergo best-effort `shred`/`rm` cleanup (noting shared CI runner disks do not guarantee hardware-level secure erasure, which is why unencrypted archives never leave the runner). Never reuse `SESSION_SECRET`, `OPENDATALENS_SECRET_KEY`, `OPENDATALENS_ADMIN_KEY`, or the `age` private identity key (`age-keygen -o backup-key.txt`). Rotating `OPENDATALENS_SECRET_KEY` invalidates verification of older `.odlbkp.zip` backups unless a transition archive is kept; back up existing data before rotating.
  - **Restoring an Encrypted Off-Site Archive:**
    ```bash
    # 1. Download encrypted archive from your private R2/S3 bucket
    AWS_DEFAULT_REGION="<auto-or-aws-region>" aws s3 cp s3://<PRIVATE_BUCKET>/backups/<ARCHIVE>.odlbkp.zip.age ./ --endpoint-url <ENDPOINT>
    # 2. Decrypt locally with your private age identity key
    age -d -i backup-key.txt -o <ARCHIVE>.odlbkp.zip <ARCHIVE>.odlbkp.zip.age
    # 3. Upload <ARCHIVE>.odlbkp.zip to /admin -> Disaster Recovery or POST /api/admin/backup/restore
    ```
  - **Activation Gate:** Off-site backups must NOT be treated as active (keep `ENABLE_OFFSITE_BACKUP` disabled) until at least one confirmed manual `workflow_dispatch` upload (`confirm_offsite_backup=CONFIRM`), local `age` decryption, and isolated `restore_system_backup` test succeed.

---

## 7. Repeatable Non-Destructive Recovery Drill

Run the automated 10-step isolated drill at any time without touching live data or production storage:

```bash
python scripts/recovery_drill.py
```

This creates an ephemeral temporary directory + ephemeral HMAC key, seeds synthetic projects/datasets/shares/audit/telemetry, executes backup creation -> API download -> offline validation -> simulated wipe -> full restore -> component assertions -> rollback verification, and prints a JSON report.

---

## 8. Production Operations Checklist

- [ ] **Secret Configuration:** Generate 32+ random bytes (`python -c "import secrets; print(secrets.token_hex(32))"`) and set `OPENDATALENS_SECRET_KEY` and `OPENDATALENS_ADMIN_KEY` in Render Environment Variables (never commit to Git).
- [ ] **Storage Configuration:** Verify `/api/admin/storage/health` durability classification (`ephemeral_container` vs `configured_unverified` vs `verified_persistent`). Only set `OPENDATALENS_VERIFIED_PERSISTENT_STORAGE=true` after an operator restart verification test.
- [ ] **Backup Creation:** Run `POST /api/admin/backup/create` (or via Admin UI) and confirm `validated: true`.
- [ ] **Backup Download:** Download the `.odlbkp.zip` archive off-host (`GET /api/admin/backup/download`) prior to deployments.
- [ ] **Backup Validation:** Confirm `last_backup_validation.status == "passed"` and verify zero `last_backup_failure` warnings.
- [ ] **Restoration & Rollback Verification:** Use `preserve_existing=true` (Merge) or `false` (Clean Replace); verify `recovery_status == "restore_succeeded"`. If `recovery_required == true`, follow Runbook 6 before clearing snapshots.
- [ ] **Retention Verification:** Confirm up to 5 validated archives are retained without unbounded growth.
- [ ] **Recovery Drills:** Execute `python scripts/recovery_drill.py` and `pytest tests/test_phase7_5_2_closure_and_drills.py` prior to release freezes.
- [ ] **Deployment & Incident Verification:** Verify Vercel frontend (`200 OK`), Render `/api/health` (`200 OK`), Swagger `/docs`, and `/admin` operational panels; execute rollback via Vercel Instant Rollback / Render Rollback if live verification fails.

---

## 9. Hosting Alternatives, Cost & Future-Readiness Hooks

- **Render Free Tier (Current):** \$0/month, ephemeral container filesystem, 512 MB RAM ceiling, sleeps after 15m inactivity. Best paired with browser-local `IndexedDB` + manual off-host `.odlbkp.zip` downloads.
- **Render Starter + Persistent Disk (Optional Upgrade):** Paid Render Web Service + Persistent Disk (~0.25/GB/month on Starter instance plans) enables cross-restart `verified_persistent` server storage via `OPENDATALENS_STORAGE_DIR=/data`. Requires explicit operator approval to provision paid infrastructure.
- **Future Integration Extension Points:** `StorageManager` provides the storage path & atomic I/O boundary for future S3/R2 object-storage adapters; `backend/api/main.py` already includes dormant hooks for `SENTRY_DSN` and `OTEL_EXPORTER_OTLP_ENDPOINT` if external APM is adopted later.
