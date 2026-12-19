#!/usr/bin/env python3
"""Checks that a forged CF-Connecting-IP from a non-tunnel source is ignored (stdlib only).

Sends more rate-limited requests (POST /api/jobs) than the per-IP limit, each with a different forged
CF-Connecting-IP. If the header were honoured every request would look like a new client and the rate
limit would never trip; ignoring it, the real peer IP is limited and a 429 must appear.
Afterwards it waits for the rate-limit window to pass so later tests are not affected.

Takes about 65 s. --limit must match the server's CONVERTER_RATE_LIMIT_PER_MINUTE (default 30).

Usage: python scripts/check-realip.py [--base http://127.0.0.1:8080] [--limit 30]
"""
import argparse
import sys
import time
import urllib.error
import urllib.request


def post(url: str, forged_ip: str) -> int:
    req = urllib.request.Request(url, data=b"", method="POST", headers={"CF-Connecting-IP": forged_ip})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8080")
    ap.add_argument("--limit", type=int, default=30, help="CONVERTER_RATE_LIMIT_PER_MINUTE of the server")
    args = ap.parse_args()
    url = args.base.rstrip("/") + "/api/jobs"

    statuses = [post(url, f"203.0.113.{i % 250 + 1}") for i in range(args.limit * 2 + 5)]
    tripped = 429 in statuses
    print(f"{len(statuses)} requests with distinct forged CF-Connecting-IP; 429 seen: {tripped}")
    print("Waiting 65 s for the rate-limit window to reset...")
    time.sleep(65)
    if tripped:
        print("PASS: forged CF-Connecting-IP was ignored (rate limit applied to the real peer).")
        return 0
    print("FAIL: no 429 - the forged header may be changing the client identity.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
