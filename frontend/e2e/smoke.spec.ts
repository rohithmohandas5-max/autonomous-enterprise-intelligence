import { expect, test } from "@playwright/test";

const PAGES: [string, string][] = [
  ["/", "Executive overview"],
  ["/sales", "Sales & revenue"],
  ["/customers", "Customers & retention"],
  ["/products", "Products"],
  ["/marketing", "Marketing"],
  ["/operations", "Operations & inventory"],
  ["/forecasts", "Forecasts"],
  ["/churn", "Churn risk"],
  ["/anomalies", "Anomalies"],
  ["/insights", "Root cause & scenarios"],
  ["/analyst", "AI analyst & SQL"],
  ["/data-quality", "Data quality"],
  ["/reports", "Reports & exports"],
];

for (const [path, title] of PAGES) {
  test(`page ${path} renders without errors`, async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expect(page.getByText("Could not load this data")).toHaveCount(0);
    expect(errors).toEqual([]);
  });
}

test("synthetic data is labelled", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Synthetic data", { exact: true })).toBeVisible();
});

test("clicking a region bar drills down and filters the KPIs", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Net sales by region")).toBeVisible();
  await page.locator(".recharts-bar-rectangle").first().click();
  await expect(page).toHaveURL(/region=/);
  await expect(page.getByRole("button", { name: /Region:/ })).not.toContainText("All");
});

test("SQL workbench runs safe SQL and rejects unsafe SQL", async ({ page }) => {
  await page.goto("/analyst");
  await page.getByRole("radio", { name: "SQL workbench" }).click();
  await page.getByRole("button", { name: /Run/ }).click();
  await expect(page.getByText(/\d+ rows? · \d+ ms/)).toBeVisible();
  await page.getByRole("textbox", { name: "SQL" }).fill("DELETE FROM analytics.fact_sales");
  await page.getByRole("button", { name: /Run/ }).click();
  await expect(page.getByText("Query rejected by the SQL validator")).toBeVisible();
  await page.getByRole("textbox", { name: "SQL" }).fill("SELECT * FROM raw.orders");
  await page.getByRole("button", { name: /Run/ }).click();
  await expect(page.getByText(/Schema 'raw' is not accessible/)).toBeVisible();
});

test("root-cause analysis explains a regional decline", async ({ page, request }) => {
  // The injected event moves with the data's reference date; the API reports where it was placed.
  const dataset = await (await request.get("/api/v1/dataset")).json();
  const ev = dataset.scenario_events.find((e: { id: string }) => e.id === "EU_ELECTRONICS_DISRUPTION");
  await page.goto(`/insights?start=${ev.start}&end=${ev.end}&region=Europe`);
  await page.getByRole("button", { name: "Run analysis" }).click();
  await expect(page.getByText(/Largest region\/category cell: Europe \/ Electronics/)).toBeVisible({ timeout: 30_000 });
});

test("hypothetical scenarios are labelled", async ({ page }) => {
  await page.goto("/insights");
  await page.getByRole("radio", { name: "Scenarios" }).click();
  await page.getByRole("button", { name: "Run scenario" }).first().click();
  await expect(page.getByText("Gross profit change (12m)")).toBeVisible();
  await expect(page.getByText("Hypothetical").first()).toBeVisible();
});
