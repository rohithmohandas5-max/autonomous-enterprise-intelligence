"""AEIP load test (Locust). Synthetic data, mocked Gemini; never point it at the real Gemini API.

Each simulated user signs in once (LOADTEST_VIEWER_EMAIL/PASSWORD, LOADTEST_ANALYST_EMAIL/PASSWORD)
and then browses like a person: dashboards for viewers; SQL-library queries, the SQL workbench,
root-cause analysis and AI questions (half repeated, so served from the cache) for analysts.

    locust -f loadtest/locustfile.py --headless -u 50 -r 5 -t 3m --host http://127.0.0.1:8001 --csv out/run
"""

from __future__ import annotations

import os
import random
import uuid

from locust import HttpUser, between, task

DASHBOARD_GETS = [
    "/api/v1/kpis", "/api/v1/meta/filters", "/api/v1/dataset",
    "/api/v1/analytics/timeseries?grain=month", "/api/v1/analytics/timeseries?grain=week&regions=Europe",
    "/api/v1/analytics/breakdown?dimension=region", "/api/v1/analytics/breakdown?dimension=category",
    "/api/v1/analytics/customers", "/api/v1/analytics/cohorts", "/api/v1/analytics/products",
    "/api/v1/analytics/marketing", "/api/v1/analytics/operations", "/api/v1/forecasts", "/api/v1/churn",
    "/api/v1/anomalies", "/api/v1/data-quality",
]
REPEATED_QUESTIONS = ["Which region has the highest net sales?", "Net sales by region",
                      "Show revenue per region", "Which region sells the most?"]


class _Signed(HttpUser):
    abstract = True
    role = "viewer"

    def on_start(self):
        email = os.environ[f"LOADTEST_{self.role.upper()}_EMAIL"]
        password = os.environ[f"LOADTEST_{self.role.upper()}_PASSWORD"]
        r = self.client.post("/api/v1/auth/login", json={"email": email, "password": password}, name="auth/login")
        r.raise_for_status()
        self.csrf = {"X-CSRF-Token": r.json()["csrf_token"]}

    def post(self, path, body, name=None):
        return self.client.post(path, json=body, headers=self.csrf, name=name or path)


class DashboardViewer(_Signed):
    weight = 8
    wait_time = between(1, 4)
    role = "viewer"

    @task(10)
    def dashboard(self):
        path = random.choice(DASHBOARD_GETS)  # noqa: S311
        self.client.get(path, name=path.split("?")[0])

    @task(2)
    def root_cause(self):
        self.post("/api/v1/rca", {"comparison": random.choice(["previous_period", "year_ago"])})  # noqa: S311

    @task(1)
    def scenario(self):
        self.post("/api/v1/scenarios/pricing", {"price_change_pct": 0.05})

    @task(1)
    def health(self):
        self.client.get("/api/v1/health")


class Analyst(_Signed):
    weight = 2
    wait_time = between(2, 6)
    role = "analyst"

    def on_start(self):
        super().on_start()
        self.library = [q["id"] for q in self.client.get("/api/v1/sql/queries", name="/api/v1/sql/queries").json()]

    @task(4)
    def sql_library(self):
        qid = random.choice(self.library)  # noqa: S311
        self.post(f"/api/v1/sql/queries/{qid}/run?max_rows=200", {}, name="/api/v1/sql/queries/[id]/run")

    @task(2)
    def workbench(self):
        self.post("/api/v1/ai/sql", {"sql": "SELECT category, ROUND(SUM(net_sales), 2) AS s FROM analytics.fact_sales "
                                            "GROUP BY 1 ORDER BY 2 DESC"})

    @task(2)
    def ask_repeated(self):
        self.post("/api/v1/ai/ask", {"question": random.choice(REPEATED_QUESTIONS)}, name="ai/ask (repeat)")  # noqa: S311

    @task(1)
    def ask_unique(self):
        self.post("/api/v1/ai/ask", {"question": f"Net sales by region, variant {uuid.uuid4().hex[:8]}"},
                  name="ai/ask (unique)")

    @task(1)
    def dashboard(self):
        self.client.get("/api/v1/kpis", name="/api/v1/kpis")
