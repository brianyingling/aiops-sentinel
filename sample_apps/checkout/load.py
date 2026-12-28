"""Send a steady stream of checkouts and print a running tally.

python load.py                                # 5 requests/s to http://localhost:8081 until Ctrl-C
python load.py --rps 20 --duration 60
docker compose exec checkout-api python load.py --url http://localhost:8000
"""

from __future__ import annotations

import argparse
import random
import time
from collections import Counter

import httpx

SKUS = ["sku-123", "sku-456", "sku-789"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8081", help="checkout-api base URL")
    parser.add_argument("--rps", type=float, default=5.0, help="requests per second")
    parser.add_argument("--duration", type=float, default=0, help="seconds to run; 0 runs until Ctrl-C")
    args = parser.parse_args()

    interval = 1 / args.rps
    deadline = time.monotonic() + args.duration if args.duration else None
    tally: Counter[str] = Counter()
    last_report = time.monotonic()

    with httpx.Client(base_url=args.url, timeout=10) as client:
        try:
            while deadline is None or time.monotonic() < deadline:
                started = time.monotonic()
                order = {"sku": random.choice(SKUS), "quantity": random.randint(1, 5)}
                try:
                    tally[str(client.post("/checkout", json=order).status_code)] += 1
                except httpx.HTTPError as exc:
                    tally[type(exc).__name__] += 1
                if time.monotonic() - last_report >= 5:
                    print(dict(sorted(tally.items())), flush=True)
                    last_report = time.monotonic()
                time.sleep(max(0.0, interval - (time.monotonic() - started)))
        except KeyboardInterrupt:
            pass
    print("total:", dict(sorted(tally.items())))


if __name__ == "__main__":
    main()
