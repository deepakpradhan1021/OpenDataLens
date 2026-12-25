import { test, expect } from "@playwright/test";

const LIVE_URL = process.env.LIVE_URL || "https://opendatalens-app.vercel.app";

test.describe("OpenDataLens Live Production Audit & Full User Journey", () => {
  test.use({ baseURL: LIVE_URL });

  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("opendatalens_tour_seen", "true");
    });
  });

  test("1. End-to-End User Journey: Curated Dataset -> Quality -> Studio -> Comparison -> Drift -> Reports", async ({ page }) => {
    test.setTimeout(180000);
    const AUDIT_WORKSPACE_ID = `audit_live_class_${Date.now()}`;
    await page.addInitScript((wsId) => {
      if (!window.localStorage.getItem("opendatalens_workspace_id")) {
        window.localStorage.setItem("opendatalens_workspace_id", wsId);
      }
    }, AUDIT_WORKSPACE_ID);

    // --- STEP A: HOMEPAGE ---
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });

    await page.goto("/", { timeout: 60000 });
    await page.waitForLoadState("networkidle").catch(() => {});
    await expect(page).toHaveTitle(/OpenDataLens/i);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Explore Remote Datasets");
    await expect(page.locator("header").getByText("OpenDataLens")).toBeVisible();

    // Verify navigation links
    const isMobile = (page.viewportSize()?.width || 1280) < 1024;
    if (!isMobile) {
      const header = page.locator("header");
      await expect(header.getByRole("link", { name: "Dashboard" })).toBeVisible();
      await expect(header.getByRole("link", { name: "Explorer" })).toBeVisible();
      const moreBtn = header.getByRole("button", { name: /More/i });
      if (await moreBtn.isVisible()) {
        await moreBtn.click();
        await expect(header.getByRole("link", { name: "ML Studio" })).toBeVisible();
        await expect(header.getByRole("link", { name: "Data Drift" })).toBeVisible();
        await page.keyboard.press("Escape");
      } else {
        await expect(header.getByRole("link", { name: "ML Studio" })).toBeVisible();
        await expect(header.getByRole("link", { name: "Data Drift" })).toBeVisible();
      }
    }

    // --- STEP B: INITIAL DASHBOARD (Empty State) ---
    await page.goto("/dashboard");
    await expect(page.getByRole("heading", { name: "Platform Dashboard" })).toBeVisible({ timeout: 30000 });
    await expect(page.getByText(/Your workspace is ready|No Dataset Currently Mounted|Switch Dataset/i).first()).toBeVisible({ timeout: 30000 });
    const goToExpBtn = page.getByRole("link", { name: /Go to Dataset Explorer|Switch Dataset/i }).first();
    await expect(goToExpBtn).toBeVisible();

    // --- STEP C: DATASET EXPLORER (Mount Iris) ---
    await page.goto("/explorer");
    await expect(page.getByRole("heading", { name: "Dataset Discovery" })).toBeVisible({ timeout: 35000 });

    // Wait for curated catalog to load from Render backend
    const irisCard = page.locator("div.rounded-2xl").filter({ hasText: "Iris Flower Dataset" });
    await expect(irisCard).toBeVisible({ timeout: 45000 });

    // Mount Iris dataset
    const mountBtn = irisCard.getByRole("button", { name: /^Mount$|^Reload$/i }).first();
    await mountBtn.click();

    // Confirm active dataset preview table
    await expect(page.getByText(/Active Dataset:\s*iris/i)).toBeVisible({ timeout: 20000 });
    await expect(page.locator("table").first()).toBeVisible();

    // Verify Dashboard now shows active dataset
    await page.goto("/dashboard");
    await expect(page.getByText("Active Dataset")).toBeVisible({ timeout: 15000 });
    await expect(page.getByText("Matrix Dimensions")).toBeVisible();

    // --- STEP D: DATA QUALITY INTELLIGENCE & COPILOT ---
    await page.goto("/quality");
    await expect(page.getByRole("heading", { name: "Data Quality Intelligence" })).toBeVisible({ timeout: 20000 });

    // Check KPI metrics
    await expect(page.getByText("Completeness Score").first()).toBeVisible();
    await expect(page.getByText("Duplicate Rows").first()).toBeVisible();
    await expect(page.getByText("Features Audited").first()).toBeVisible();
    await expect(page.getByText("Memory Footprint").first()).toBeVisible();

    // Check Feature Distribution Inspector
    await expect(page.getByText("Feature Distribution Inspector")).toBeVisible();

    // Test Copilot interaction
    const explainBtn = page.getByRole("button", { name: "Explain my dataset" });
    if (await explainBtn.isVisible()) {
      await explainBtn.click();
      await expect(page.getByText(/Copilot Analysis/i)).toBeVisible({ timeout: 15000 });
    }

    // --- STEP E: ML STUDIO (Classification) ---
    await page.goto("/studio");
    await expect(page.getByRole("heading", { name: "ML Training Studio" })).toBeVisible({ timeout: 20000 });

    // Select Classification
    const classBtn = page.getByRole("button", { name: "Classification" });
    await classBtn.click();

    // Verify Target column selector has options
    await expect(page.getByText("Target Variable (y)")).toBeVisible();

    // Trigger Training Job
    const trainBtn = page.getByRole("button", { name: /Dispatch Parallel Training Job/i });
    await expect(trainBtn).toBeVisible();
    await trainBtn.click();

    // Wait for training completion CTA and navigate to /comparison
    const viewComparisonBtn = page.getByRole("link", { name: /View Comparison/i });
    await expect(viewComparisonBtn).toBeVisible({ timeout: 90000 });
    await viewComparisonBtn.click();
    await page.waitForURL("**/comparison", { timeout: 20000 });
    await expect(page.getByRole("heading", { name: "Model Comparison & Intelligence" })).toBeVisible({ timeout: 20000 });

    // --- STEP F: MODEL COMPARISON & EXPLAINABILITY ---
    await expect(page.getByText("Champion Model Architecture")).toBeVisible();
    await expect(page.getByText("Model Performance Scoreboard")).toBeVisible();
    await expect(page.locator("table").first()).toBeVisible();

    // Test Explainable AI Tab
    const xaiTab = page.getByRole("button", { name: /Explainable AI/i });
    await xaiTab.click();
    await expect(page.getByText("Permutation Feature Importance")).toBeVisible();

    // Test Experiment History Tab
    const expTab = page.getByRole("button", { name: /Experiment History/i });
    await expTab.click();
    await expect(page.getByText("Reproducible Experiment Tracking")).toBeVisible();

    // --- STEP G: DATA DRIFT MONITOR ---
    await page.goto("/drift");
    await expect(page.getByRole("heading", { name: "Data Drift & Stability Monitor" })).toBeVisible({ timeout: 20000 });
    await expect(page.getByText("Mean Dataset PSI")).toBeVisible();
    await expect(page.getByText("Schema Integrity")).toBeVisible();

    // --- STEP H: REPORTS & EXPORT BAY ---
    await page.goto("/reports");
    await expect(page.getByRole("heading", { name: /Analytics Reports|Evaluation Reports/i })).toBeVisible({ timeout: 20000 });
    await expect(page.getByText("Interactive HTML Dossier")).toBeVisible();
    await expect(page.getByText("Machine-Readable JSON")).toBeVisible();
    await expect(page.getByText("GitHub README Summary")).toBeVisible();
    await expect(page.getByText(/Export Serialized Scikit-learn Pipeline/i)).toBeVisible();

    // Verify console is clean of critical application errors
    const appBreakingErrors = consoleErrors.filter(
      (e) => !e.includes("WebGL") && !e.includes("Third-party")
    );
    expect(appBreakingErrors.length).toBe(0);
  });

  test("2. Regression Workflow: Mount Diabetes Dataset -> Train Regression -> Compare R² / MAE / RMSE", async ({ page }) => {
    test.setTimeout(120000);
    const REG_WORKSPACE_ID = `audit_reg_${Date.now()}`;
    await page.addInitScript((wsId) => {
      if (!window.localStorage.getItem("opendatalens_workspace_id")) {
        window.localStorage.setItem("opendatalens_workspace_id", wsId);
      }
    }, REG_WORKSPACE_ID);

    // Explorer: Mount Diabetes Progression Benchmark
    await page.goto("/explorer");
    await expect(page.getByRole("heading", { name: "Dataset Discovery" })).toBeVisible({ timeout: 20000 });

    const diaCard = page.locator("div.rounded-2xl").filter({ hasText: "Diabetes Progression" });
    await expect(diaCard).toBeVisible({ timeout: 45000 });

    const mountDiaBtn = diaCard.getByRole("button", { name: /^Mount$|^Reload$/i }).first();
    await mountDiaBtn.click();

    await expect(page.getByText(/Active Dataset:\s*Diabetes Progression/i)).toBeVisible({ timeout: 25000 });
    await expect(page.locator("table").first()).toBeVisible();

    // ML Studio: Verify Regression problem formulation
    await page.goto("/studio");
    await expect(page.getByRole("heading", { name: "ML Training Studio" })).toBeVisible({ timeout: 20000 });

    const regBtn = page.getByRole("button", { name: "Regression" });
    await regBtn.click();

    // Train regression models
    const trainBtn = page.getByRole("button", { name: /Dispatch Parallel Training Job/i });
    await trainBtn.click();

    const viewCompBtn = page.getByRole("link", { name: /View Comparison/i });
    await expect(viewCompBtn).toBeVisible({ timeout: 60000 });
    await viewCompBtn.click();
    await page.waitForURL("**/comparison", { timeout: 20000 });
    await expect(page.getByRole("heading", { name: "Model Comparison & Intelligence" })).toBeVisible({ timeout: 20000 });

    // Verify scoreboard has regression metrics: R², MAE, RMSE
    await expect(page.locator("table").first()).toBeVisible();
    await expect(page.getByText(/R²|MAE|RMSE|Score/i).first()).toBeVisible();
  });

  test("3. CSV Upload Workflow: Parse valid custom CSV and render dataset matrix", async ({ page }) => {
    test.setTimeout(60000);
    const CSV_WORKSPACE_ID = `audit_csv_upload_${Date.now()}`;
    await page.addInitScript((wsId) => {
      if (!window.localStorage.getItem("opendatalens_workspace_id")) {
        window.localStorage.setItem("opendatalens_workspace_id", wsId);
      }
    }, CSV_WORKSPACE_ID);

    await page.goto("/explorer");
    await expect(page.getByRole("heading", { name: "Dataset Discovery" })).toBeVisible({ timeout: 20000 });

    // Switch to Upload tab
    const uploadTabBtn = page.getByRole("button", { name: /Upload (Custom CSV|File)/i });
    await uploadTabBtn.click();
    await expect(page.getByText(/Upload Custom CSV|Drag & Drop or Upload Dataset/i)).toBeVisible();

    // Upload custom CSV file via fileChooser
    const csvContent = "feature_a,feature_b,feature_c,target\n1.2,3.4,5.6,0\n2.3,4.5,6.7,1\n3.4,5.6,7.8,0\n4.5,6.7,8.9,1\n5.6,7.8,9.0,0\n6.7,8.9,1.2,1\n7.8,9.0,2.3,0\n8.9,1.2,3.4,1\n9.0,2.3,4.5,0\n1.1,2.2,3.3,1\n";
    const fileChooserPromise = page.waitForEvent("filechooser");
    await page.getByText(/Choose File to Upload|Select CSV from Computer/i).click();
    const fileChooser = await fileChooserPromise;
    await fileChooser.setFiles({
      name: "custom_portfolio_data.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(csvContent),
    });

    // Expect preview table to render with the uploaded dataset
    await expect(page.getByText(/Active Dataset:\s*(custom_portfolio_data|Custom Portfolio Data)/i)).toBeVisible({ timeout: 45000 });
    await expect(page.locator("table").first()).toBeVisible();
    await expect(page.getByText("feature_a").first()).toBeVisible();
    await expect(page.getByText("target").first()).toBeVisible();
  });

  test("4. Production SEO, Metadata, Branded 404, Reports/Share Cleanup & Mobile Viewports", async ({ page }) => {
    test.setTimeout(150000);
    const SHARE_WS_ID = `audit_share_${Date.now()}`;
    await page.addInitScript((wsId) => {
      if (!window.localStorage.getItem("opendatalens_workspace_id")) {
        window.localStorage.setItem("opendatalens_workspace_id", wsId);
      }
    }, SHARE_WS_ID);

    // 1. SEO endpoints & favicon
    expect((await page.request.get("/icon.svg")).status()).toBe(200);
    const robotsTxt = await (await page.request.get("/robots.txt")).text();
    expect(robotsTxt).toContain("Disallow: /admin");
    expect((await page.request.get("/sitemap.xml")).status()).toBe(200);

    // 2. Branded 404 check
    const nfRes = await page.goto("/phase10-nonexistent-audit-page");
    expect(nfRes?.status()).toBe(404);
    await expect(page.getByRole("heading", { name: "Page Not Found" })).toBeVisible();

    // 3. Mobile 320x700 & 390x844 layout & Footer Storage Notice
    await page.setViewportSize({ width: 320, height: 700 });
    await page.goto("/", { timeout: 60000 });
    await page.waitForLoadState("networkidle").catch(() => {});
    await expect(page.getByText(/Privacy & Storage Notice/i)).toBeVisible();
    const overflow320 = await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1);
    expect(overflow320).toBe(true);

    // 4. Create & immediately revoke disposable share link to verify clean CRUD + zero stray links
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.goto("/explorer");
    const irisCard = page.locator("div.rounded-2xl").filter({ hasText: "Iris Flower Dataset" });
    await expect(irisCard).toBeVisible({ timeout: 45000 });
    await irisCard.getByRole("button", { name: /^Mount$|^Reload$/i }).first().click();
    await expect(page.getByText(/Active Dataset:\s*iris/i)).toBeVisible({ timeout: 20000 });

    await page.goto("/reports");
    await expect(page.getByRole("heading", { name: /Analytics Reports/i })).toBeVisible({ timeout: 20000 });
    await page.getByRole("button", { name: "Share Analysis" }).click();
    const shareDialog = page.getByRole("dialog", { name: "Share Report Link" });
    await shareDialog.locator('input[placeholder*="Executive"]').fill("Phase10 Live Audit Disposable Share");
    await shareDialog.getByRole("button", { name: "Generate Secure Link" }).click();
    await expect(shareDialog.getByRole("button", { name: /Revoke Link/i })).toBeVisible({ timeout: 15000 });
    await shareDialog.getByRole("button", { name: /Revoke Link/i }).click();
    await expect(shareDialog).toHaveCount(0, { timeout: 15000 });
  });
});
