import { test, expect } from "@playwright/test";

test.describe("Phase 7.5 Disaster Recovery & Storage Resilience", () => {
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
            mount_type: "persistent_volume",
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

    // Login with valid admin key
    await page.fill('input[placeholder="Enter backend admin key..."]', "valid_dr_admin_key_2026");
    await page.click('button:has-text("Unlock Admin Portal")');

    // Wait for Dashboard to render
    await expect(page.getByText("Operational Admin Center")).toBeVisible();

    // Click on Disaster Recovery tab
    await page.click('button:has-text("Disaster Recovery")');

    // Verify Disaster Recovery section is displayed
    await expect(page.getByText("Server Disaster Recovery Engine")).toBeVisible();
    await expect(page.getByText("Storage Mount Status")).toBeVisible();
    await expect(page.getByText("Client IndexedDB Workspaces")).toBeVisible();
  });

  test("should display storage health metrics and available backups inventory", async ({ page }) => {
    await page.goto("/admin");
    await page.fill('input[placeholder="Enter backend admin key..."]', "valid_dr_admin_key_2026");
    await page.click('button:has-text("Unlock Admin Portal")');
    await page.click('button:has-text("Disaster Recovery")');

    // Check storage health display
    await expect(page.getByText("8192 MB")).toBeVisible();
    await expect(page.getByText("4 proj / 2 shares")).toBeVisible();

    // Check backup inventory
    await expect(page.getByText("opendatalens_backup_20261124_093000_a1b2c3d4.odlbkp.zip")).toBeVisible();
    await expect(page.getByRole("table").getByRole("button", { name: "Download" })).toBeVisible();
  });

  test("should trigger backup creation and show confirmation notification", async ({ page }) => {
    await page.goto("/admin");
    await page.fill('input[placeholder="Enter backend admin key..."]', "valid_dr_admin_key_2026");
    await page.click('button:has-text("Unlock Admin Portal")');
    await page.click('button:has-text("Disaster Recovery")');

    // Fill optional note and click create backup
    await page.fill('input[placeholder="e.g. Pre-deployment snapshot, monthly archive..."]', "Automated E2E Test");
    await page.click('button:has-text("Create Backup Snapshot")');

    // Verify success banner appears
    await expect(page.getByText("created successfully")).toBeVisible();
  });
});
