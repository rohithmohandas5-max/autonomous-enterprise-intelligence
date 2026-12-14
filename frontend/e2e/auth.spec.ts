import { expect, test } from "@playwright/test";

test.describe("signed out", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("protected pages redirect to sign-in and bad credentials are refused", async ({ page }) => {
    await page.goto("/sales");
    await expect(page).toHaveURL(/\/login$/);
    await page.getByLabel("E-mail").fill("nobody@example.invalid");
    await page.getByLabel("Password").fill("definitely not valid");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toContainText("Invalid e-mail address or password");
  });

  test("the API refuses data without a session", async ({ request }) => {
    expect((await request.get("/api/v1/kpis")).status()).toBe(401);
    expect((await request.get("/api/v1/health")).status()).toBe(200);
  });
});

test("signed-in user sees their role and can sign out", async ({ browser }) => {
  const ctx = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  const page = await ctx.newPage();
  await page.goto("/login");
  await page.getByLabel("E-mail").fill(process.env.E2E_EMAIL!);
  await page.getByLabel("Password").fill(process.env.E2E_PASSWORD!);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Executive overview" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Administration/ })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/");
  await expect(page).toHaveURL(/\/login$/);
  await ctx.close();
});

test("administration page lists accounts and the audit log", async ({ page }) => {
  await page.goto("/admin");
  await expect(page.getByRole("heading", { level: 1, name: "Administration" })).toBeVisible();
  await expect(page.getByRole("cell", { name: process.env.E2E_EMAIL!, exact: true }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Audit log" })).toBeVisible();
});
