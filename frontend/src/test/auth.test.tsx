import { StrictMode } from "react";
import { AccountSetup } from "../pages/Account";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { api, csrfToken, UNAUTHORIZED_EVENT } from "../api/client";
import { AuthProvider, roleAtLeast } from "../lib/auth";
import Login from "../pages/Login";

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = "aeip_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
});

describe("roles", () => {
  it("ranks viewer < analyst < admin", () => {
    expect(roleAtLeast("admin", "analyst")).toBe(true);
    expect(roleAtLeast("analyst", "analyst")).toBe(true);
    expect(roleAtLeast("viewer", "analyst")).toBe(false);
    expect(roleAtLeast(undefined, "viewer")).toBe(false);
  });
});

describe("API client", () => {
  it("sends the CSRF token on state-changing requests only", async () => {
    document.cookie = "aeip_csrf=tok%2D123; path=/";
    expect(csrfToken()).toBe("tok-123");
    const fetchMock = vi.fn(async () => json({ ok: true }));
    vi.stubGlobal("fetch", fetchMock);
    await api.get("/kpis");
    await api.post("/ai/sql", { sql: "SELECT 1" });
    const getHeaders = (fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].headers as Record<string, string>;
    const postInit = (fetchMock.mock.calls[1] as unknown as [string, RequestInit])[1];
    expect(getHeaders["X-CSRF-Token"]).toBeUndefined();
    expect((postInit.headers as Record<string, string>)["X-CSRF-Token"]).toBe("tok-123");
    expect(postInit.credentials).toBe("same-origin");
  });

  it("announces an expired session on 401 from a data route", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ detail: { code: "not_authenticated", message: "Sign in" } }, 401)));
    const listener = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, listener);
    await expect(api.get("/kpis")).rejects.toMatchObject({ status: 401, message: "Sign in" });
    expect(listener).toHaveBeenCalledTimes(1);
    window.removeEventListener(UNAUTHORIZED_EVENT, listener);
  });
});

describe("sign-in page", () => {
  function renderLogin() {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={qc}>
        <AuthProvider>
          <MemoryRouter initialEntries={["/login"]}>
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route path="/" element={<p>Dashboard home</p>} />
            </Routes>
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    );
  }

  it("shows the generic error for bad credentials and clears the password", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("/auth/me")
      ? json({ detail: { code: "not_authenticated", message: "Sign in" } }, 401)
      : json({ detail: { code: "invalid_credentials", message: "Invalid e-mail address or password." } }, 401)));
    renderLogin();
    await userEvent.type(await screen.findByLabelText("E-mail"), "a@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "wrong password");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid e-mail address or password.");
    expect(screen.getByLabelText("Password")).toHaveValue("");
  });

  it("signs in and continues to the app", async () => {
    let signedIn = false;
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      const user = { id: 1, email: "a@example.com", display_name: null, role: "viewer", password_change_required: false };
      if (url.includes("/auth/login")) { signedIn = true; return json({ user, csrf_token: "x" }); }
      return signedIn ? json({ user }) : json({ detail: { code: "not_authenticated" } }, 401);
    }));
    renderLogin();
    await userEvent.type(await screen.findByLabelText("E-mail"), "a@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "a long passphrase");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Dashboard home")).toBeInTheDocument();
  });
});

it.each(["invite", "reset"])("retains the %s token across StrictMode effects", (purpose) => {
  window.history.replaceState(null, "", "/account/setup#purpose=" + purpose + "&token=test-token");
  vi.stubGlobal("fetch", vi.fn(async () => json({ min_length: 12, max_length: 128 })));
  render(<StrictMode><QueryClientProvider client={new QueryClient()}><MemoryRouter>
    <AccountSetup />
  </MemoryRouter></QueryClientProvider></StrictMode>);
  expect(screen.queryByText(/link is incomplete/i)).toBeNull();
  expect(screen.getByText(purpose === "reset" ? "Reset your password" : "Set up your account")).toBeTruthy();
  expect(window.location.hash).toBe("");
});
