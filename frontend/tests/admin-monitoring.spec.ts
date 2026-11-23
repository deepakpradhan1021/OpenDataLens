import { test, expect } from "@playwright/test";

test.describe("Phase 7.4 Administrative Monitoring & Audit Portal", () => {
  test.beforeEach(async ({ page }) => {
    // Suppress onboarding tour popup
    await page.addInitScript(() => {
      window.localStorage.setItem("opendatalens_tour_seen", "true");
    });

    // Mock admin API endpoints to test UI behavior deterministically
    await page.route("**/api/admin/verify", async (route) => {
      const headers = route.request().headers();
      const adminKey = headers["x-admin-key"];
      if (adminKey === "valid_test_admin_key_2026") {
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
          uptime_seconds: 3600,
          system: {
            memory_rss_mb: 220.5,
            memory_status: "healthy",
            memory_warning_threshold_mb: 350.0,
            memory_critical_threshold_mb: 450.0,
            cpu_percent: 4.2,
            platform: "linux",
            active_jobs: 0,
            active_sessions: 2,
            last_health_check: new Date().toISOString(),
          },
          requests: {
            total: 142,
            status_distribution: { "2xx": 130, "3xx": 4, "4xx": 6, "5xx": 2 },
            throughput_per_minute: 12.5,
            rolling_requests_per_minute: 14,
            error_rates: { "4xx_percent": 4.23, "5xx_percent": 1.41, "total_percent": 5.63 },
          },
          latency: {
            count: 100,
            min_ms: 2.1,
            avg_ms: 15.4,
            p50_ms: 12.0,
            p95_ms: 35.0,
            p99_ms: 78.0,
            max_ms: 120.0,
          },
          slow_endpoints: [
            { route: "/api/datasets/upload", count: 12, avg_latency_ms: 45.2, max_latency_ms: 120.0, errors: 1 }
          ],
          events: { api_failures: 2, upload_failures: 1 },
          limits: { max_upload_size_mb: 25, session_ttl_hours: 24, render_ram_limit_mb: 512 },
          audit_summary: {
            total_events: 5,
            success_count: 4,
            failure_count: 1,
            by_type: { dataset_upload: 2, session_start: 2, admin_auth_failed: 1 },
            buffer_max_size: 300,
          },
        }),
      });
    });

    await page.route("**/api/admin/audit-logs*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "ok",
          events: [
            {
              event_id: "evt-001",
              timestamp: new Date().toISOString(),
              event_type: "dataset_upload",
              actor_category: "guest_session",
              session_ref: "sess_ab...ef12",
              action: "Uploaded dataset 'customers.csv'",
              target_resource: "ds_cust_01",
              outcome: "success",
              request_id: "req-101",
              metadata: { rows: 250, cols: 8 },
            },
            {
              event_id: "evt-002",
              timestamp: new Date().toISOString(),
              event_type: "admin_auth_failed",
              actor_category: "admin",
              session_ref: null,
              action: "Failed admin authentication attempt from IP 192.168.1.1",
              target_resource: "/api/admin",
              outcome: "failure",
              request_id: "req-102",
              metadata: { reason: "invalid_key" },
            },
          ],
          total: 2,
          limit: 50,
          offset: 0,
          summary: {
            total_events: 2,
            success_count: 1,
            failure_count: 1,
            by_type: { dataset_upload: 1, admin_auth_failed: 1 },
            buffer_max_size: 300,
          },
        }),
      });
    });
  });

  test("1. Admin Portal Gate renders correctly and handles invalid credentials", async ({ page }) => {
    await page.goto("/admin");

    // Check title and input
    await expect(page.getByRole("heading", { name: "Admin Telemetry & Audit Portal" })).toBeVisible();
    const keyInput = page.getByPlaceholder("Enter backend admin key...");
    await expect(keyInput).toBeVisible();

    // Enter wrong key
    await keyInput.fill("wrong_key");
    await page.getByRole("button", { name: "Unlock Admin Portal" }).click();

    // Check error banner
    await expect(page.getByText("Invalid admin authentication key. Access denied.")).toBeVisible();
  });

  test("2. Successful login unlocks operational dashboard and renders enhanced metrics", async ({ page }) => {
    await page.goto("/admin");

    const keyInput = page.getByPlaceholder("Enter backend admin key...");
    await keyInput.fill("valid_test_admin_key_2026");
    await page.getByRole("button", { name: "Unlock Admin Portal" }).click();

    // Should unlock dashboard
    await expect(page.getByText("Operational Admin Center")).toBeVisible();
    await expect(page.getByText("Phase 7.4 Production Telemetry & Structured Audit Logging")).toBeVisible();

    // Check enhanced operational metrics
    await expect(page.getByText("Process RSS Memory")).toBeVisible();
    await expect(page.getByText("220.5")).toBeVisible();
    await expect(page.getByText("Guest Sessions:")).toBeVisible();
    await expect(page.getByText("Total API Requests")).toBeVisible();
    await expect(page.getByText("API Latency Percentiles")).toBeVisible();
    await expect(page.getByText("Slow Endpoint Breakdown")).toBeVisible();
  });

  test("3. Switching to Audit Logs tab displays audit summary and event records", async ({ page }) => {
    await page.goto("/admin");

    const keyInput = page.getByPlaceholder("Enter backend admin key...");
    await keyInput.fill("valid_test_admin_key_2026");
    await page.getByRole("button", { name: "Unlock Admin Portal" }).click();

    // Click Audit Logs tab
    const auditTabBtn = page.getByRole("button", { name: /Audit Logs/i });
    await expect(auditTabBtn).toBeVisible();
    await auditTabBtn.click();

    // Verify Audit Viewer elements
    await expect(page.getByRole("heading", { name: "Structured Audit Event Log" })).toBeVisible();
    await expect(page.getByText("Total Audited Events")).toBeVisible();
    await expect(page.getByText("Filter Audit Records")).toBeVisible();

    // Check table rows
    const auditTable = page.getByRole("table");
    await expect(auditTable.getByText("dataset_upload")).toBeVisible();
    await expect(auditTable.getByText("Uploaded dataset 'customers.csv'")).toBeVisible();
    await expect(auditTable.getByText("admin_auth_failed")).toBeVisible();

    // Lock session
    await page.getByRole("button", { name: "Lock" }).click();
    await expect(page.getByRole("heading", { name: "Admin Telemetry & Audit Portal" })).toBeVisible();
  });
});
