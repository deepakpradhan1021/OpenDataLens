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

### Tamper-Proof Signature Verification
The manifest is signed using HMAC-SHA256 with the server-side master key (`OPENDATALENS_SECRET_KEY`). When restored, the signature is recomputed using canonical JSON formatting and compared in constant time with `hmac.compare_digest`.

---

## 4. Security & Exploit Mitigations

### 1. Anti-Zip-Slip Path Traversal Protection
All archive members are validated through `validate_safe_zip_entry()`.
- Rejects entries with directory traversal tokens (`..`), leading slashes (`/`), or Windows drive letters (`C:`).
- Guarantees `os.path.commonpath([dest_dir, target_path]) == dest_dir`.
- Exploits attempting to overwrite system files or escape `/storage` are rejected with HTTP 400 before extraction.

### 2. Decompression Bomb & Exhaustion Defenses
- **Compressed limit:** Max 50 MB archive.
- **Uncompressed limit:** Max 250 MB total extraction.
- **Ratio check:** Any archive with an uncompressed-to-compressed ratio $> 20.0$ is aborted immediately.
- **Entry ceiling:** Max 500 member files per archive.

### 3. Atomic Staging Restoration
Restorations are extracted into an isolated, random temporary staging directory. If any JSON record is corrupted or checksum validation fails, the staging directory is unlinked and production storage remains untouched.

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

### Runbook 4: Render Ephemeral Container Cold-Start & Persistent Disk Mount

#### Understanding Render Disk Behavior
On the Render Free Tier, the container filesystem is ephemeral. Container restarts or redeployments re-initialize `/storage` from the baseline.

#### Mounting Persistent Volumes on Render
To persist all projects, shares, and DR backups across container redeployments:
1. In your Render Dashboard, navigate to your OpenDataLens Web Service.
2. Go to **Disks** &rarr; **Add Disk**.
3. Set **Name** to `opendatalens-data`.
4. Set **Mount Path** to `/data`.
5. Under **Environment**, set:
   ```env
   OPENDATALENS_STORAGE_DIR=/data
   ```
6. Deploy. `StorageManager` automatically resolves all project, share, and backup directories inside `/data`, providing persistent durability.

---

### Runbook 5: Browser-Local Multi-Workspace Recovery

For users operating strictly in guest mode without server accounts:
1. Navigate to `/admin` &rarr; **Disaster Recovery** &rarr; **Client IndexedDB Workspaces**.
2. Click **Export All Workspaces (.json)** to generate a client-side recovery file.
3. On another device or in a private window, click **Restore Workspaces JSON** and upload the file.
4. All client workspaces, transformation histories, and model results are restored immediately.
