"""End-to-end smoke test of a running AEIP instance (local or hosted), through its public HTTP API.

    python scripts/smoke_test.py --base-url https://aeip-xxxx.onrender.com
    python scripts/smoke_test.py --base-url http://127.0.0.1:8004 --local-pid-port 8004   # + memory/CPU

Credentials come from the environment, never from arguments:
    SMOKE_ADMIN_EMAIL / SMOKE_ADMIN_PASSWORD        required
    SMOKE_ANALYST_EMAIL / SMOKE_ANALYST_PASSWORD    optional: role checks for analyst
    SMOKE_VIEWER_EMAIL / SMOKE_VIEWER_PASSWORD      optional: role checks for viewer

Checks:
- security headers
- anonymous access refused
- cookie flags (Secure required on https)
- CSRF enforced
- every data route
- RCA and the four scenarios
- the SQL library and guard
- every report type as PDF, downloaded back from the database
- role boundaries
- sign-out

``--ask-gemini`` sends exactly ONE real question to the AI analyst (it uses the free quota); without
it no Gemini call is made. Nothing is created except reports (stored in ops.report_runs) and audit
events. Exit code 0 only if every check passes.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time

import httpx

API = "/api/v1"
GETS = [
    "/health", "/health/ready", "/meta/filters", "/dataset", "/kpis", "/kpis/definitions",
    "/analytics/timeseries?grain=week", "/analytics/breakdown?dimension=category", "/analytics/customers",
    "/analytics/cohorts", "/analytics/customer-flows", "/analytics/products", "/analytics/marketing",
    "/analytics/operations", "/data-quality", "/sql/queries", "/forecasts", "/churn", "/anomalies",
    "/ai/status", "/reports", "/reports/types", "/export/kpis.csv", "/auth/me", "/auth/policy",
]
ANALYST_GETS = ["/ai/usage", "/ai/schema", "/pipeline/runs"]
ADMIN_GETS = ["/admin/users", "/admin/audit?limit=5"]
SCENARIOS = [("pricing", {"price_change_pct": 0.05}), ("marketing", {"spend_change_pct": 0.1}),
             ("demand", {"growth_pct": 0.1}), ("retention", {"churn_reduction_pct": 0.1})]
REPORT_TYPES = ["executive", "monthly_sales", "retention", "forecast", "data_quality", "anomaly"]


class Smoke:
    def __init__(self, base: str, timeout: float):
        self.base = base.rstrip("/")
        self.https = self.base.startswith("https://")
        self.timeout = timeout
        self.results: list[tuple[str, bool, str, float]] = []

    def check(self, name: str, ok: bool, detail: str = "", seconds: float = 0.0) -> bool:
        self.results.append((name, bool(ok), detail, seconds))
        print(f"{'PASS' if ok else 'FAIL'}  {name}{f'  ({detail})' if detail else ''}{f'  {seconds:.2f}s' if seconds else ''}")
        return ok

    def client(self) -> httpx.Client:
        return httpx.Client(base_url=self.base, timeout=self.timeout, follow_redirects=False)

    def login(self, email: str, password: str) -> tuple[httpx.Client, dict]:
        c = self.client()
        r = c.post(API + "/auth/login", json={"email": email, "password": password})
        if r.status_code != 200:
            raise SystemExit(f"Sign-in failed for {email}: HTTP {r.status_code}")
        cookies = {k: v for k, v in r.cookies.items()}
        flags = [h.lower() for h in r.headers.get_list("set-cookie")]
        # Secure cookies are not returned over plain http by clients, so send them explicitly.
        c.headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
        return c, {"csrf": cookies.get("aeip_csrf", ""), "flags": flags, "user": r.json()}


def run(a) -> int:
    s = Smoke(a.base_url, a.timeout)

    # Wake-up: a free host may be asleep (cold start of up to a few minutes).
    t = time.perf_counter()
    for _ in range(int(a.wake_timeout / 5)):
        try:
            if httpx.get(s.base + API + "/health/ready", timeout=30).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        time.sleep(5)
    s.check("service ready (includes any cold start)",
            httpx.get(s.base + API + "/health/ready", timeout=30).status_code == 200, seconds=time.perf_counter() - t)

    anon = s.client()
    home = anon.get("/")
    s.check("web app served from the same origin", home.status_code == 200 and '<div id="root">' in home.text)
    h = {k.lower(): v for k, v in home.headers.items()}
    s.check("security headers (CSP, nosniff, frame, referrer)",
            all(k in h for k in ("content-security-policy", "x-content-type-options", "x-frame-options",
                                 "referrer-policy")))
    if s.https:
        s.check("HSTS on https", "strict-transport-security" in h)
    s.check("API docs not exposed", '<div id="root">' in anon.get("/docs").text or anon.get("/docs").status_code == 404)
    s.check("data refused without a session", anon.get(API + "/kpis").status_code == 401)
    s.check("bad credentials refused",
            anon.post(API + "/auth/login", json={"email": "nobody@example.invalid", "password": "x" * 14}).status_code == 401)

    admin, info = s.login(os.environ["SMOKE_ADMIN_EMAIL"], os.environ["SMOKE_ADMIN_PASSWORD"])
    flags = " ".join(info["flags"])
    s.check("session cookie HttpOnly + SameSite=Strict", "httponly" in flags and "samesite=strict" in flags)
    if s.https:
        s.check("cookies Secure on https", all("secure" in f for f in info["flags"]))
    s.check("signed in as admin", info["user"].get("user", {}).get("role") == "admin")

    for path in GETS + ANALYST_GETS + ADMIN_GETS:
        t = time.perf_counter()
        r = admin.get(API + path)
        s.check(f"GET {path}", r.status_code == 200, f"HTTP {r.status_code}" if r.status_code != 200 else "",
                time.perf_counter() - t)
    s.check("data labelled SYNTHETIC", admin.get(API + "/dataset").json().get("classification") == "SYNTHETIC")

    csrf = {"X-CSRF-Token": info["csrf"]}
    s.check("CSRF enforced (POST without token refused)",
            admin.post(API + "/rca", json={"comparison": "previous_period"}).status_code == 403)
    t = time.perf_counter()
    r = admin.post(API + "/rca", json={"comparison": "previous_period"}, headers=csrf)
    s.check("POST /rca", r.status_code == 200 and bool(r.json().get("summary")), seconds=time.perf_counter() - t)
    for name, body in SCENARIOS:
        r = admin.post(f"{API}/scenarios/{name}", json=body, headers=csrf)
        s.check(f"scenario {name} labelled HYPOTHETICAL",
                r.status_code == 200 and r.json().get("label", "").startswith("HYPOTHETICAL"))

    queries = admin.get(API + "/sql/queries").json()
    ids = [q["id"] for q in queries]
    s.check("SQL library lists analyses", len(ids) >= 40, f"{len(ids)} analyses")
    failed = []
    t = time.perf_counter()
    for qid in ids if a.all_sql else ids[:5]:
        r = admin.post(f"{API}/sql/queries/{qid}/run", json={}, headers=csrf)
        if r.status_code != 200:
            failed.append(f"{qid}:{r.status_code}")
    s.check(f"SQL library analyses run ({'all' if a.all_sql else 'first 5'})", not failed, ", ".join(failed[:5]),
            time.perf_counter() - t)
    r = admin.post(API + "/ai/sql", json={"sql": "DELETE FROM analytics.fact_sales"}, headers=csrf)
    s.check("SQL guard rejects writes", r.status_code == 200 and r.json().get("status") == "rejected")
    r = admin.post(API + "/ai/sql", json={"sql": "SELECT count(*) AS n FROM analytics.fact_sales"}, headers=csrf)
    s.check("SQL workbench runs safe SQL", r.status_code == 200 and r.json().get("status") == "success")

    for rt in REPORT_TYPES if a.all_reports else ["executive", "data_quality"]:
        t = time.perf_counter()
        r = admin.post(API + "/reports", json={"report_type": rt, "file_format": "pdf"}, headers=csrf)
        ok = r.status_code == 200
        if ok:
            dl = admin.get(f"{API}/reports/{r.json()['report_id']}/download")
            ok = dl.status_code == 200 and dl.content[:4] == b"%PDF" and len(dl.content) == r.json()["size_bytes"]
        s.check(f"report {rt} (PDF generated, stored, downloaded)", ok, seconds=time.perf_counter() - t)

    for role in ("analyst", "viewer"):
        email, pw = os.environ.get(f"SMOKE_{role.upper()}_EMAIL"), os.environ.get(f"SMOKE_{role.upper()}_PASSWORD")
        if not (email and pw):
            print(f"SKIP  {role} role checks (SMOKE_{role.upper()}_EMAIL not set)")
            continue
        c, ci = s.login(email, pw)
        hdr = {"X-CSRF-Token": ci["csrf"]}
        s.check(f"{role}: dashboards allowed", c.get(API + "/kpis").status_code == 200)
        s.check(f"{role}: admin pages refused", c.get(API + "/admin/users").status_code == 403)
        s.check(f"{role}: pipeline trigger refused", c.post(API + "/pipeline/runs", json={}, headers=hdr).status_code == 403)
        ai = c.get(API + "/ai/usage").status_code
        s.check(f"{role}: AI analyst {'allowed' if role == 'analyst' else 'refused'}",
                ai == (200 if role == "analyst" else 403))
        c.post(API + "/auth/logout", headers=hdr)

    r = admin.post(API + "/pipeline/runs", json={"steps": ["kpi_snapshot"]}, headers=csrf)
    s.check("pipeline trigger disabled on the hosted app (no owner credentials)",
            r.status_code == 503 and (r.json().get("detail") or {}).get("code") == "pipeline_disabled",
            f"HTTP {r.status_code}")

    if a.ask_gemini:
        t = time.perf_counter()
        r = admin.post(API + "/ai/ask", json={"question": "Which region had the highest net sales in the latest "
                                                          "full month?", "use_cache": False}, headers=csrf)
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        s.check("ONE live Gemini question answered from warehouse data",
                r.status_code == 200 and body.get("status") == "success",
                f"HTTP {r.status_code} {(body.get('detail') or {}).get('code', '') if isinstance(body.get('detail'), dict) else ''}",
                time.perf_counter() - t)
        if r.status_code == 200:
            print("      answer:", str(body.get("answer", ""))[:300])

    s.check("sign-out ends the session", admin.post(API + "/auth/logout", headers=csrf).status_code in (200, 204)
            and admin.get(API + "/kpis").status_code == 401)

    failed = [r for r in s.results if not r[1]]
    print(f"\n{len(s.results) - len(failed)}/{len(s.results)} checks passed")
    return 1 if failed else 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base-url", required=True)
    p.add_argument("--timeout", type=float, default=180, help="per request (cold paths on 0.1 CPU are slow)")
    p.add_argument("--wake-timeout", type=float, default=300)
    p.add_argument("--all-sql", action="store_true", help="run all SQL-library analyses (slow on a free host)")
    p.add_argument("--all-reports", action="store_true", help="generate all six report types")
    p.add_argument("--ask-gemini", action="store_true", help="send ONE real question to Gemini")
    p.add_argument("--local-pid-port", type=int, help="local only: sample RSS/CPU of the server on this port")
    a = p.parse_args()
    if "SMOKE_ADMIN_EMAIL" not in os.environ or "SMOKE_ADMIN_PASSWORD" not in os.environ:
        raise SystemExit("Set SMOKE_ADMIN_EMAIL and SMOKE_ADMIN_PASSWORD in the environment.")

    if not a.local_pid_port:
        return run(a)
    import psutil

    pid = next(c.pid for c in psutil.net_connections("tcp")
               if c.laddr and c.laddr.port == a.local_pid_port and c.status == "LISTEN")
    proc = psutil.Process(pid)
    peak, stop = [proc.memory_info().rss], threading.Event()

    def sample():
        while not stop.is_set():
            peak[0] = max(peak[0], proc.memory_info().rss)
            time.sleep(0.05)

    threading.Thread(target=sample, daemon=True).start()
    cpu0, rss0 = sum(proc.cpu_times()[:2]), proc.memory_info().rss
    rc = run(a)
    stop.set()
    print(f"server RSS: start {rss0 / 2**20:.0f} MB, peak {peak[0] / 2**20:.0f} MB, end "
          f"{proc.memory_info().rss / 2**20:.0f} MB; server CPU {sum(proc.cpu_times()[:2]) - cpu0:.1f}s")
    return rc


if __name__ == "__main__":
    sys.exit(main())
