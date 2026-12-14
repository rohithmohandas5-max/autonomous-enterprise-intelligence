"""Local stand-in for the Gemini generateContent API, used only by load tests (never real quota).

    python loadtest/mock_gemini.py --port 8099 --latency-ms 400 --fail-rate 0.0

Answers every request with a fixed, valid SQL plan after ``--latency-ms``; with ``--fail-rate`` a
share of requests gets HTTP 503 so retries and the circuit breaker can be observed under load.
The API instance under test is pointed at it with GEMINI_BASE_URL=http://127.0.0.1:8099.
"""

from __future__ import annotations

import argparse
import json
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PLAN = {"answerable": True, "reason": "", "approach": "Net sales by region from the fact table.",
        "sql": "SELECT region, ROUND(SUM(net_sales), 2) AS net_sales FROM analytics.fact_sales "
               "WHERE is_revenue_order GROUP BY region ORDER BY net_sales DESC"}
COUNTS = {"ok": 0, "fail": 0}
_lock = threading.Lock()


def make_handler(latency_s: float, fail_rate: float):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("content-length") or 0))
            time.sleep(latency_s)
            fail = random.random() < fail_rate  # noqa: S311 - test traffic shaping
            with _lock:
                COUNTS["fail" if fail else "ok"] += 1
            if fail:
                body = {"error": {"code": 503, "status": "UNAVAILABLE", "message": "mock overload"}}
                self._send(503, body)
                return
            text = json.dumps(PLAN)
            self._send(200, {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
                             "usageMetadata": {"promptTokenCount": 1800, "candidatesTokenCount": 90,
                                               "totalTokenCount": 1890}})

        def do_GET(self):  # noqa: N802
            self._send(200, COUNTS)

        def _send(self, code: int, body: dict):
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):  # quiet
            pass

    return Handler


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8099)
    p.add_argument("--latency-ms", type=int, default=400)
    p.add_argument("--fail-rate", type=float, default=0.0)
    a = p.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(a.latency_ms / 1000, a.fail_rate))
    print(f"mock Gemini on http://127.0.0.1:{a.port} latency={a.latency_ms}ms fail_rate={a.fail_rate}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
