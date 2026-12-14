import { request, type FullConfig } from "@playwright/test";

/** Signs in once through the API and stores the session for every test (E2E_EMAIL / E2E_PASSWORD). */
export default async function globalSetup(config: FullConfig) {
  const baseURL = config.projects[0].use.baseURL as string;
  const email = process.env.E2E_EMAIL;
  const password = process.env.E2E_PASSWORD;
  if (!email || !password) throw new Error("Set E2E_EMAIL and E2E_PASSWORD (an account created with scripts/manage_users.py).");
  const ctx = await request.newContext({ baseURL });
  const res = await ctx.post("/api/v1/auth/login", { data: { email, password } });
  if (!res.ok()) throw new Error(`E2E sign-in failed: HTTP ${res.status()}`);
  await ctx.storageState({ path: STORAGE_STATE });
  await ctx.dispose();
}

export const STORAGE_STATE = "e2e/.auth/state.json";
