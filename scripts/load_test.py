"""Small read-path load test (standard library only).

    python scripts/load_test.py --base http://localhost:8020 --requests 200 --concurrency 10

Signs in as a demo user, then hits the busiest read endpoints concurrently and prints
p50/p95/max latency and error counts per endpoint. Point it at a server backed by the
browser-test database (see docs/TEST_PLAN.md), never at production.
Exit code 1 if any request failed or any p95 exceeds --p95-budget-ms.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import statistics
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ENDPOINTS = [
    "/api/v1/reports/dashboard",
    "/api/v1/invoices?limit=25",
    "/api/v1/purchase-orders?limit=25",
    "/api/v1/exceptions?limit=25",
    "/api/v1/approvals?limit=25",
    "/api/v1/reports/project-spend",
    "/api/v1/reports/ap-aging",
]


def login(base: str, email: str, password: str) -> urllib.request.OpenerDirector:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    req = urllib.request.Request(
        f"{base}/api/v1/auth/login",
        data=json.dumps({"email": email, "password": password}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener.open(req, timeout=10).read()
    return opener


def timed(opener: urllib.request.OpenerDirector, url: str) -> tuple[float, int]:
    start = time.perf_counter()
    try:
        with opener.open(url, timeout=30) as r:
            r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        status = e.code
    except OSError:
        status = 0
    return (time.perf_counter() - start) * 1000, status


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://localhost:8020")
    p.add_argument("--email", default="frank.finance@abc-construction.example")
    p.add_argument("--password", default="demo-password-2026")
    p.add_argument("--requests", type=int, default=200, help="per endpoint")
    p.add_argument("--concurrency", type=int, default=10)
    p.add_argument("--p95-budget-ms", type=float, default=500)
    a = p.parse_args()

    opener = login(a.base, a.email, a.password)
    print(f"{'endpoint':42} {'n':>5} {'errors':>6} {'p50 ms':>8} {'p95 ms':>8} {'max ms':>8}")
    failed = False
    total_start = time.perf_counter()
    total = 0
    for path in ENDPOINTS:
        url = f"{a.base}{path}"
        with ThreadPoolExecutor(max_workers=a.concurrency) as pool:
            results = list(pool.map(lambda _: timed(opener, url), range(a.requests)))
        lat = sorted(ms for ms, _ in results)
        errors = sum(1 for _, s in results if s != 200)
        p95 = lat[int(len(lat) * 0.95) - 1]
        total += len(results)
        failed |= errors > 0 or p95 > a.p95_budget_ms
        print(
            f"{path:42} {len(lat):5} {errors:6} {statistics.median(lat):8.1f} "
            f"{p95:8.1f} {lat[-1]:8.1f}"
        )
    elapsed = time.perf_counter() - total_start
    print(f"\n{total} requests in {elapsed:.1f} s ({total / elapsed:.0f} req/s), "
          f"concurrency {a.concurrency}, p95 budget {a.p95_budget_ms:.0f} ms")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
