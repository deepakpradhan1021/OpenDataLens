import { test, expect } from "@playwright/test";

test.describe("Phase 7.5 & 7.5.1 Disaster Recovery & Storage Resilience", () => {
  test.beforeEach(async ({ page }) => {
    // Suppress onboarding tour popup
    await page.addInitScript(() => {
      window.localStorage.setItem("opendatalens_tour_seen", "true");
    });

    // Mock Admin API endpoints
    await page.route("**/api/admin/verify", async (route) => {
      const headers = route.request().headers();
      const adminKey = headers["x-admin-key"];
      if (adminKey === "valid_dr_admin_key_2026") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ status: "authenticated", message: "Admin authorization verified successfully." }),
        });
      } else {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Invalid admin authentication key. Access denied." }),
        });
      }
    });

    await page.route("**/api/admin/telemetry", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          timestamp: new Date().toISOString(),
          uptime_seconds: 7200,
          system: {
            memory_rss_mb: 210.0,
            memory_status: "healthy",
            memory_warning_threshold_mb: 350.0,
            memory_critical_threshold_mb: 450.0,
            cpu_percent: 3.5,
            platform: "linux",
            active_jobs: 0,
            active_sessions: 1,
          },
          requests: {
            total: 50,
            status_distribution: { "2xx": 48, "3xx": 0, "4xx": 2, "5xx": 0 },
            throughput_per_minute: 5.0,
          },
          latency: { count: 50, min_ms: 2.0, avg_ms: 12.0, p50_ms: 10.0, p95_ms: 25.0, p99_ms: 40.0, max_ms: 55.0 },
          slow_endpoints: [],
          events: {},
          limits: { max_upload_size_mb: 25, session_ttl_hours: 24, render_ram_limit_mb: 512 },
        }),
      });
    });

    await page.route("**/api/admin/audit-logs*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "ok",
          events: [],
          total: 0,
          limit: 50,
          offset: 0,
          summary: { total_events: 0, success_count: 0, failure_count: 0, by_type: {}, buffer_max_size: 300 },
        }),
      });
    });

    await page.route("**/api/admin/backup/status", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total_backups: 1,
          signing_configured: true,
          signing_status: "configured",
          backup_enabled: true,
          canonical_secret_env: "OPENDATALENS_SECRET_KEY",
          last_backup: {
            filename: "opendatalens_backup_20261124_093000_a1b2c3d4.odlbkp.zip",
            size_bytes: 524288,
            size_mb: 0.5,
            modified_at: "2026-11-24T09:30:00Z",
          },
          backups_dir: "/app/storage/backups",
          available_backups: [
            {
              filename: "opendatalens_backup_20261124_093000_a1b2c3d4.odlbkp.zip",
              size_bytes: 524288,
              size_mb: 0.5,
              modified_at: "2026-11-24T09:30:00Z",
            },
          ],
          storage_health: {
            status: "healthy",
            base_dir: "/app/storage",
            writable: true,
            disk: { total_mb: 10240.0, used_mb: 2048.0, free_mb: 8192.0, percent_used: 20.0 },
            counts: { projects: 4, shares: 2, backups: 1 },
            mount_type: "configured_unverified",
            durability_verified: false,
            durability_note: "Custom storage path configured and writable, but cross-restart persistence has NOT been verified on this host.",
          },
        }),
      });
    });

    await page.route("**/api/admin/backup/create*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "success",
          backup_id: "e4f5g6h7-1111-2222-3333-444455556666",
          filename: "opendatalens_backup_20261124_093500_e4f5g6h7.odlbkp.zip",
          size_bytes: 614400,
          size_mb: 0.59,
          created_at: new Date().toISOString(),
          counts: { projects: 4, shares: 2, audit_events: 10, total_files: 8 },
        }),
      });
    });
  });

  test("should unlock admin portal and navigate to Disaster Recovery tab", async ({ page }) => {
    await page.goto("/admin");

    await page.fill('input[placeholder="Enter backend admin key..."]', "valid_dr_admin_key_2026");
    await page.click('button:has-text("Unlock Admin Portal")');

    await expect(page.getByText("Operational Admin Center")).toBeVisible();
    await page.click('button:has-text("Disaster Recovery"), button:has-text("Recovery")');

    await expect(page.getByText("Server Disaster Recovery Engine")).toBeVisible();
    await expect(page.getByText("Storage Mount Status")).toBeVisible();
    await expect(page.getByText("Client IndexedDB Workspaces")).toBeVisible();
  });

  test("should display truthful storage durability metrics and backups inventory", async ({ page }) => {
    await page.goto("/admin");
    await page.fill('input[placeholder="Enter backend admin key..."]', "valid_dr_admin_key_2026");
    await page.click('button:has-text("Unlock Admin Portal")');
    await page.click('button:has-text("Disaster Recovery"), button:has-text("Recovery")');

    await expect(page.getByText("configured_unverified")).toBeVisible();
    await expect(page.getByText(/Restart-unverified/i)).toBeVisible();
    await expect(page.getByText("8192 MB")).toBeVisible();
    await expect(page.getByText("4 proj / 2 shares")).toBeVisible();

    await expect(page.getByText("opendatalens_backup_20261124_093000_a1b2c3d4.odlbkp.zip")).toBeVisible();
    await expect(page.getByRole("table").getByRole("button", { name: "Download" })).toBeVisible();
  });

  test("should trigger backup creation and archive download", async ({ page }) => {
    await page.route("**/api/admin/backup/download*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/zip",
        headers: {
          "Content-Disposition": 'attachment; filename="opendatalens_backup_20261124_093000_a1b2c3d4.odlbkp.zip"',
        },
        body: Buffer.from("PK\x05\x06" + "\x00".repeat(18)),
      });
    });

    await page.goto("/admin");
    await page.fill('input[placeholder="Enter backend admin key..."]', "valid_dr_admin_key_2026");
    await page.click('button:has-text("Unlock Admin Portal")');
    await page.click('button:has-text("Disaster Recovery"), button:has-text("Recovery")');

    await page.fill('input[placeholder="e.g. Pre-deployment snapshot, monthly archive..."]', "Automated E2E Test");
    await page.click('button:has-text("Create Backup Snapshot")');
    await expect(page.getByText("created successfully")).toBeVisible();

    const downloadPromise = page.waitForEvent("download");
    await page.getByRole("table").getByRole("button", { name: "Download" }).click();
    const download = await downloadPromise;
    expect(download.suggestedFilename()).toContain("opendatalens_backup_");
  });

  test("should show confirmation prompt and complete full restoration feedback", async ({ page }) => {
    let seenPreserveParam: string | null = null;
    await page.route("**/api/admin/backup/restore*", async (route) => {
      const url = new URL(route.request().url());
      seenPreserveParam = url.searchParams.get("preserve_existing");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "restored",
          backup_id: "bkp-restored-1",
          projects_restored: 3,
          shares_restored: 2,
          audit_events_restored: 14,
          telemetry_restored: true,
          signature_valid: true,
        }),
      });
    });

    await page.goto("/admin");
    await page.fill('input[placeholder="Enter backend admin key..."]', "valid_dr_admin_key_2026");
    await page.click('button:has-text("Unlock Admin Portal")');
    await page.click('button:has-text("Disaster Recovery"), button:has-text("Recovery")');

    // Switch mode to Clean Replace (preserve_existing=false)
    await page.selectOption('select[aria-label="Restoration mode"]', "replace");

    let dialogSeen = false;
    page.once("dialog", async (dialog) => {
      dialogSeen = true;
      expect(dialog.message()).toContain("REPLACE all existing server projects");
      await dialog.accept();
    });

    const fileInput = page.locator('input[type="file"][accept*=".odlbkp.zip"]');
    await fileInput.setInputFiles({
      name: "valid_backup.odlbkp.zip",
      mimeType: "application/zip",
      buffer: Buffer.from("PK\x05\x06" + "\x00".repeat(18)),
    });

    await expect(page.getByText(/3 projects, 2 shares, 14 audit events and telemetry restored/i)).toBeVisible();
    expect(dialogSeen).toBe(true);
    expect(seenPreserveParam).toBe("false");
  });

  test("should display invalid archive and failed restoration feedback cleanly", async ({ page }) => {
    await page.goto("/admin");
    await page.fill('input[placeholder="Enter backend admin key..."]', "valid_dr_admin_key_2026");
    await page.click('button:has-text("Unlock Admin Portal")');
    await page.click('button:has-text("Disaster Recovery"), button:has-text("Recovery")');

    // 1. Invalid archive / untrusted signature feedback (HTTP 400)
    await page.route("**/api/admin/backup/restore*", async (route) => {
      await route.fulfill({
        status: 400,
        contentType: "application/json",
        body: JSON.stringify({
          detail: "Backup restoration rejected: Archive integrity verification failed: invalid, forged, or untrusted HMAC signature.",
        }),
      });
    });

    page.once("dialog", (d) => d.accept());
    const fileInput = page.locator('input[type="file"][accept*=".odlbkp.zip"]');
    await fileInput.setInputFiles({
      name: "forged.odlbkp.zip",
      mimeType: "application/zip",
      buffer: Buffer.from("forged"),
    });
    await expect(page.getByText(/invalid, forged, or untrusted HMAC signature/i)).toBeVisible();

    // 2. Server failure / rollback feedback (HTTP 500)
    await page.unroute("**/api/admin/backup/restore*");
    await page.route("**/api/admin/backup/restore*", async (route) => {
      await route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({
          detail: "Backup restoration failed safely. Any partial changes were rolled back.",
        }),
      });
    });

    page.once("dialog", (d) => d.accept());
    await fileInput.setInputFiles({
      name: "failed_commit.odlbkp.zip",
      mimeType: "application/zip",
      buffer: Buffer.from("zip"),
    });
    await expect(page.getByText(/partial changes were rolled back/i)).toBeVisible();
  });

  test("should show missing signing key warning and disable actions safely", async ({ page }) => {
    await page.unroute("**/api/admin/backup/status");
    await page.route("**/api/admin/backup/status", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total_backups: 0,
          signing_configured: false,
          signing_status: "missing",
          backup_enabled: false,
          canonical_secret_env: "OPENDATALENS_SECRET_KEY",
          last_backup: null,
          backups_dir: "/app/storage/backups",
          available_backups: [],
          storage_health: {
            status: "healthy",
            base_dir: "/app/storage",
            writable: true,
            disk: { total_mb: 10240.0, used_mb: 100.0, free_mb: 10140.0, percent_used: 1.0 },
            counts: { projects: 0, shares: 0, backups: 0 },
            mount_type: "ephemeral_container",
            durability_verified: false,
          },
        }),
      });
    });

    await page.goto("/admin");
    await page.fill('input[placeholder="Enter backend admin key..."]', "valid_dr_admin_key_2026");
    await page.click('button:has-text("Unlock Admin Portal")');
    await page.click('button:has-text("Disaster Recovery"), button:has-text("Recovery")');

    await expect(page.getByText(/Backup Signing Key Not Configured/i)).toBeVisible();
    await expect(page.getByText("OPENDATALENS_SECRET_KEY")).toBeVisible();
    await expect(page.getByRole("button", { name: "Create Backup Snapshot" })).toBeDisabled();
    await expect(page.locator('input[type="file"][accept*=".odlbkp.zip"]')).toBeDisabled();
  });

  test("should render Disaster Recovery cleanly on mobile viewport without horizontal overflow", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/admin");
    await page.fill('input[placeholder="Enter backend admin key..."]', "valid_dr_admin_key_2026");
    await page.click('button:has-text("Unlock Admin Portal")');
    await page.click('button:has-text("Recovery")');

    await expect(page.getByText("Server Disaster Recovery Engine")).toBeVisible();
    const hasOverflow = await page.evaluate(() => {
      return document.documentElement.scrollWidth > window.innerWidth;
    });
    expect(hasOverflow).toBe(false);
  });

  test("should display critical incomplete-rollback alert and support controlled resolution", async ({ page }) => {
    let resolved = false;
    await page.unroute("**/api/admin/backup/status");
    await page.route("**/api/admin/backup/status", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total_backups: 1,
          signing_configured: true,
          signing_status: "configured",
          backup_enabled: true,
          canonical_secret_env: "OPENDATALENS_SECRET_KEY",
          last_backup: {
            filename: "opendatalens_backup_20261124_093000_a1b2c3d4.odlbkp.zip",
            size_bytes: 524288,
            size_mb: 0.5,
            modified_at: "2026-11-24T09:30:00Z",
          },
          available_backups: [],
          unresolved_recovery_incidents: resolved
            ? []
            : [
                {
                  incident_id: "inc_aabbcc112233",
                  recovery_status: "restore_failed_rollback_incomplete",
                  recovery_required: true,
                  rollback_errors_count: 1,
                  next_action: "CRITICAL: Recover from preserved snapshot inc_aabbcc112233.",
                  resolved: false,
                },
              ],
          recovery_required: !resolved,
          latest_restoration: resolved
            ? { recovery_status: "restore_failed_rollback_incomplete", recovery_required: false }
            : { recovery_status: "restore_failed_rollback_incomplete", recovery_required: true },
          storage_health: {
            status: "healthy",
            writable: true,
            disk: { total_mb: 10240.0, used_mb: 200.0, free_mb: 10040.0, percent_used: 2.0 },
            counts: { projects: 2, shares: 1, backups: 1 },
            mount_type: "ephemeral_container",
            durability_verified: false,
          },
        }),
      });
    });

    await page.route("**/api/admin/backup/recovery-incidents/inc_aabbcc112233/resolve*", async (route) => {
      resolved = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "resolved",
          incident_id: "inc_aabbcc112233",
          snapshot_deleted: true,
        }),
      });
    });

    await page.goto("/admin");
    await page.fill('input[placeholder="Enter backend admin key..."]', "valid_dr_admin_key_2026");
    await page.click('button:has-text("Unlock Admin Portal")');
    await page.click('button:has-text("Disaster Recovery"), button:has-text("Recovery")');

    await expect(page.getByText(/Recovery Required — Incomplete Restoration Rollback Detected/i)).toBeVisible();
    await expect(page.getByText(/Incident: inc_aabbcc112233/i)).toBeVisible();

    page.once("dialog", (d) => d.accept());
    await page.click('button:has-text("Confirm Resolved & Cleanup Snapshot")');

    await expect(page.getByText(/Recovery incident 'inc_aabbcc112233' resolved/i)).toBeVisible();
    await expect(page.getByText(/Recovery Required — Incomplete Restoration Rollback Detected/i)).toBeHidden();
  });

  test("should display session secret advisory when SESSION_SECRET is ephemeral or reused", async ({ page }) => {
    await page.unroute("**/api/admin/backup/status");
    await page.route("**/api/admin/backup/status", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total_backups: 0,
          signing_configured: true,
          signing_status: "configured",
          backup_enabled: true,
          session_security: {
            session_secret_configured: false,
            session_secret_strong: false,
            ephemeral_fallback: true,
            key_separation_ok: true,
            status: "ephemeral_unconfigured",
            message: "SESSION_SECRET is unset; running on temporary process-local secret.",
          },
          available_backups: [],
          storage_health: {
            status: "healthy",
            writable: true,
            disk: { total_mb: 10240.0, used_mb: 200.0, free_mb: 10040.0, percent_used: 2.0 },
            counts: { projects: 0, shares: 0, backups: 0 },
            mount_type: "ephemeral_container",
            durability_verified: false,
          },
        }),
      });
    });

    await page.goto("/admin");
    await page.fill('input[placeholder="Enter backend admin key..."]', "valid_dr_admin_key_2026");
    await page.click('button:has-text("Unlock Admin Portal")');
    await page.click('button:has-text("Disaster Recovery"), button:has-text("Recovery")');

    await expect(page.getByText(/Guest Session Secret Advisory/i)).toBeVisible();
    await expect(page.getByText(/ephemeral_unconfigured/i)).toBeVisible();
  });
});
